"""External adapters against recorded/mocked vendor responses (no network, no accounts needed)."""
import hashlib
import hmac
import json
import time

import httpx
import pytest

from app.adapters import _ReadFallback
from app.adapters.github import GitHubHistory
from app.adapters.http import CircuitBreaker, ExternalServiceError, call, reset_breakers
from app.adapters.sqlite import SqliteOrders
from app.adapters.stripe import StripePayments, assert_test_key, verify_webhook
from app.adapters.supabase import SupabaseOrders


@pytest.fixture(autouse=True)
def _fresh_breakers():
    reset_breakers()
    yield
    reset_breakers()


def mock(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---- Supabase ----

def test_supabase_get_order_normalises_types():
    seen = {}

    def h(req: httpx.Request):
        seen["params"] = dict(req.url.params)
        return httpx.Response(200, json=[{"id": "ORD-1001", "customer_id": "C-001", "item": "Headphones", "amount": "129.99",
                                          "status": "delivered", "ordered_at": "2026-12-10T10:00:00Z",
                                          "delivered_at": "2026-12-12T10:00:00Z", "tracking": "TRK1"}])
    o = SupabaseOrders("https://x.supabase.co", "anon", client=mock(h)).get("ORD-1001")
    assert seen["params"]["id"] == "eq.ORD-1001"
    assert o["amount"] == 129.99 and o["delivered_at"].endswith("+00:00")


def test_supabase_rejects_odd_ids_without_calling():
    def h(req):
        raise AssertionError("must not be called")
    assert SupabaseOrders("https://x.supabase.co", "anon", client=mock(h)).get("ORD-1,id.neq.0") is None


def test_supabase_outage_falls_back_to_sqlite(client):
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        return httpx.Response(503)
    orders = _ReadFallback(SupabaseOrders("https://x.supabase.co", "anon", client=mock(h)), SqliteOrders())
    o = orders.get("ORD-1003")
    assert o["item"] == "Standing Desk" and orders.last_source == "sqlite (fallback)"
    assert calls["n"] == 3  # 1 try + HTTP_RETRIES (2)


# ---- GitHub Issues ----

def test_github_history_maps_issue_labels():
    def h(req: httpx.Request):
        assert req.url.params["labels"] == "customer:C-001"
        assert req.headers["Authorization"] == "Bearer ghp_x"
        return httpx.Response(200, json=[
            {"title": "Earcup crackles", "state": "open", "created_at": "2026-12-01T00:00:00Z", "html_url": "u",
             "labels": [{"name": "customer:C-001"}, {"name": "intent:complaint"}, {"name": "order:ORD-1001"}]},
            {"title": "a PR", "pull_request": {}, "labels": []}])
    rows = GitHubHistory("ghp_x", "acme/support", client=mock(h)).recent("C-001", 10)
    assert rows == [{"intent": "complaint", "order_id": "ORD-1001", "summary": "Earcup crackles", "outcome": "open",
                     "created_at": "2026-12-01T00:00:00Z", "ticket_url": "u"}]


# ---- Stripe ----

def test_stripe_refund_sends_idempotency_key_and_amount():
    sent = []

    def h(req: httpx.Request):
        sent.append(req)
        if req.url.path.endswith("/payment_intents/search"):
            return httpx.Response(200, json={"data": [{"id": "pi_123"}]})
        return httpx.Response(200, json={"id": "re_456", "status": "succeeded"})
    out = StripePayments("sk_test_x", client=mock(h)).refund({"id": "ORD-1001", "amount": 129.99}, "refund:ORD-1001")
    assert out == {"provider": "stripe", "provider_ref": "re_456", "provider_status": "succeeded"}
    refund_req = sent[-1]
    assert refund_req.headers["Idempotency-Key"] == "refund:ORD-1001"
    assert refund_req.headers["Authorization"] == "Bearer sk_test_x"
    body = dict(x.split("=") for x in refund_req.content.decode().split("&"))
    assert body["payment_intent"] == "pi_123" and body["amount"] == "12999"


def test_stripe_card_error_is_not_retried():
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        return httpx.Response(402, json={"error": {"message": "secret detail"}})
    with pytest.raises(ExternalServiceError) as e:
        StripePayments("sk_test_x", client=mock(h)).refund({"id": "ORD-1", "amount": 1}, "k")
    assert calls["n"] == 1 and "secret detail" not in str(e.value)


def test_live_key_refused():
    with pytest.raises(RuntimeError):
        assert_test_key("sk_live_abc")


def test_webhook_signature():
    secret, body, ts = "whsec_x", b'{"type":"refund.updated"}', int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert verify_webhook(body, f"t={ts},v1={sig}", secret)
    assert not verify_webhook(body, f"t={ts},v1={'0' * 64}", secret)
    assert not verify_webhook(body, f"t={ts - 3600},v1={sig}", secret)  # replayed / stale


def test_webhook_endpoint_updates_refund_status(client, monkeypatch):
    from app import db
    from app.config import settings
    object.__setattr__(settings, "stripe_webhook_secret", "whsec_test")
    try:
        db.execute("INSERT OR IGNORE INTO refunds (order_id,customer_id,amount,approved_by,created_at,provider,provider_ref,provider_status) "
                   "VALUES ('ORD-WH','C-001',1,'auto','2026-12-01','stripe','re_wh','pending')")
        body = json.dumps({"type": "refund.updated", "data": {"object": {"id": "re_wh", "status": "succeeded"}}}).encode()
        ts = int(time.time())
        sig = hmac.new(b"whsec_test", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        assert client.post("/webhooks/stripe", content=body, headers={"Stripe-Signature": f"t={ts},v1=bad"}).status_code == 400
        assert client.post("/webhooks/stripe", content=body, headers={"Stripe-Signature": f"t={ts},v1={sig}"}).status_code == 200
        assert db.one("SELECT provider_status FROM refunds WHERE provider_ref='re_wh'")["provider_status"] == "succeeded"
    finally:
        object.__setattr__(settings, "stripe_webhook_secret", "")


# ---- circuit breaker ----

def test_breaker_opens_and_fails_fast():
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        return httpx.Response(500)
    c = mock(h)
    for _ in range(3):  # BREAKER_THRESHOLD default
        with pytest.raises(ExternalServiceError):
            call("svc", c, "GET", "https://svc/x")
    n = calls["n"]
    with pytest.raises(ExternalServiceError, match="circuit open"):
        call("svc", c, "GET", "https://svc/x")
    assert calls["n"] == n  # no request sent while open


def test_breaker_half_opens_after_cooldown():
    b = CircuitBreaker("x", threshold=1, cooldown=0)
    b.failure()
    assert b.allow()  # cooldown elapsed -> one probe allowed
