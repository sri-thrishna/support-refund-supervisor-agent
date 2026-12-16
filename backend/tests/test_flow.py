H = {"X-Manager-Token": "t"}


def ask(client, cid, msg):
    r = client.post("/support/requests", json={"customer_id": cid, "message": msg})
    assert r.status_code == 200, r.text
    return r.json()


def test_order_status(client):
    r = ask(client, "C-002", "Where is my order ORD-1003?")
    assert r["status"] == "completed" and "shipped" in r["response"]


def test_cannot_see_other_customers_order(client):
    r = ask(client, "C-001", "Where is ORD-1003?")
    assert "order number" in r["response"]


def test_small_refund_auto_approved(client):
    r = ask(client, "C-002", "Refund ORD-1004 please, it's damaged")
    assert r["status"] == "completed" and r["outcome"] == "refund_issued"


def test_out_of_window_denied(client):
    r = ask(client, "C-001", "I want a refund for ORD-1002")
    assert r["outcome"] == "denied" and "window" in r["response"]


def test_large_refund_needs_approval_then_approved(client):
    r = ask(client, "C-001", "I want a refund for ORD-1001, left earcup crackles")
    assert r["status"] == "awaiting_approval" and r["response"] is None
    assert any(a["thread_id"] == r["thread_id"] for a in client.get("/approvals", headers=H).json())
    d = client.post(f"/approvals/{r['thread_id']}/decision", headers=H, json={"approved": True, "manager": "dana"}).json()
    assert d["status"] == "completed" and d["outcome"] == "refund_issued"
    # second decision rejected, and refund is not duplicated
    assert client.post(f"/approvals/{r['thread_id']}/decision", headers=H,
                       json={"approved": True, "manager": "dana"}).status_code == 409
    again = ask(client, "C-001", "Refund ORD-1001 again")
    assert again["outcome"] == "denied"


def test_rejection_path(client):
    r = ask(client, "C-003", "Please refund ORD-1005")
    assert r["status"] == "awaiting_approval"  # frequent-refund flag
    d = client.post(f"/approvals/{r['thread_id']}/decision", headers=H,
                    json={"approved": False, "manager": "dana", "note": "too many recent refunds"}).json()
    assert d["outcome"] == "rejected_by_manager" and "too many recent refunds" in d["response"]


def test_approval_requires_token(client):
    assert client.get("/approvals").status_code == 401


def test_memory_and_followup(client):
    ask(client, "C-003", "My keyboard ORD-1005 has broken keys, terrible quality")
    r = ask(client, "C-003", "Following up on my earlier complaint")
    assert "earlier" in r["response"] and "ORD-1005" in r["response"]
    mem = client.get("/customers/C-003/memory").json()
    assert any(h["intent"] == "complaint" for h in mem["history"])


def test_unknown_customer(client):
    assert "couldn't find" in ask(client, "C-999", "hi")["response"]


def test_domo_ai_generation(monkeypatch):
    import dataclasses

    from app import llm
    calls = {}

    class R:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"output": 'ok {"intent": "refund", "order_id": "ORD-1001", "reason": "broken"}'}]}

    def fake_post(url, headers, json, timeout):
        calls.update(url=url, headers=headers, body=json)
        return R()

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    monkeypatch.setattr(llm, "settings", dataclasses.replace(
        llm.settings, domo_instance="acme", domo_developer_token="tok", domo_ai_model=""))
    res = llm.classify("refund please", [])
    assert res.intent == "refund" and res.order_id == "ORD-1001"
    assert calls["url"] == "https://acme.domo.com/api/ai/v1/text/generation"
    assert calls["headers"] == {"X-DOMO-Developer-Token": "tok"}


def test_list_customers_and_cors(client):
    assert [c["id"] for c in client.get("/customers").json()] == ["C-001", "C-002", "C-003"]
    r = client.options("/approvals", headers={"Origin": "http://localhost:5173",
                                              "Access-Control-Request-Method": "GET",
                                              "Access-Control-Request-Headers": "x-manager-token"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"
