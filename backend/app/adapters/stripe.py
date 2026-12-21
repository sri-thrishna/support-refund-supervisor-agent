"""Refunds through Stripe (free in test mode). Only called after policy + human approval.

Each order maps to a Stripe PaymentIntent tagged `metadata.order_id` (created by
backend/integrations/stripe_seed.py). Refunds carry an Idempotency-Key, so a retry after
a timeout returns the same refund instead of paying out twice.
"""
import hashlib
import hmac
import time

import httpx

from ..config import settings
from .http import ExternalServiceError, call

API = "https://api.stripe.com/v1"


def assert_test_key(key: str) -> None:
    if "_live_" in key and not settings.allow_live_payments:
        raise RuntimeError("Refusing a live Stripe key. Use sk_test_... or set ALLOW_LIVE_PAYMENTS=true deliberately.")


class StripePayments:
    name = "stripe"

    def __init__(self, key: str | None = None, client: httpx.Client | None = None):
        key = key or settings.stripe_secret_key
        if not key:
            raise RuntimeError("PAYMENTS_BACKEND=stripe needs STRIPE_SECRET_KEY")
        assert_test_key(key)
        self.headers = {"Authorization": f"Bearer {key}"}
        self.client = client or httpx.Client()

    def _payment_intent(self, order_id: str) -> str:
        r = call("stripe", self.client, "GET", f"{API}/payment_intents/search",
                 params={"query": f"metadata['order_id']:'{order_id}' AND status:'succeeded'", "limit": 1}, headers=self.headers)
        data = r.json().get("data", [])
        if not data:
            raise ExternalServiceError("stripe", f"no succeeded payment found for {order_id}")
        return data[0]["id"]

    def refund(self, order: dict, idempotency_key: str) -> dict:
        pi = self._payment_intent(order["id"])
        r = call("stripe", self.client, "POST", f"{API}/refunds",
                 data={"payment_intent": pi, "amount": int(round(order["amount"] * 100)),
                       "reason": "requested_by_customer", "metadata[order_id]": order["id"]},
                 headers={**self.headers, "Idempotency-Key": idempotency_key})
        body = r.json()
        return {"provider": self.name, "provider_ref": body["id"], "provider_status": body.get("status", "pending")}


def verify_webhook(payload: bytes, sig_header: str, secret: str, tolerance_s: int = 300) -> bool:
    """Stripe signature scheme: HMAC-SHA256 over f"{t}.{payload}", compared in constant time."""
    try:
        parts = dict(p.split("=", 1) for p in sig_header.split(",") if "=" in p)
        ts = int(parts["t"])
    except (KeyError, ValueError):
        return False
    if abs(time.time() - ts) > tolerance_s:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    sigs = [v for k, v in (p.split("=", 1) for p in sig_header.split(",") if "=" in p) if k == "v1"]
    return any(hmac.compare_digest(expected, s) for s in sigs)
