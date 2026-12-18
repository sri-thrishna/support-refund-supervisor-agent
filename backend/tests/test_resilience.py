"""Failure injection: the agent must recover from transient errors and stop cleanly on persistent ones."""
import pytest

from app import db, llm, resilience
from app.config import settings
from app.llm import IntentResult
from tests.test_flow import H, ask


@pytest.fixture(autouse=True)
def fast_clean(monkeypatch):
    object.__setattr__(settings, "retry_backoff_s", 0.0)
    yield
    resilience.set_faults(None)
    object.__setattr__(settings, "max_steps", 25)


def test_transient_failure_recovers(client):
    resilience.set_faults({"classify": 1})  # fails once, retry succeeds
    r = ask(client, "C-002", "Where is my order ORD-1003?")
    assert r["outcome"] == "answered" and r["error"] is None


def test_persistent_failure_ends_gracefully(client):
    resilience.set_faults({"classify": -1})
    r = ask(client, "C-002", "Where is my order ORD-1003?")
    assert r["status"] == "completed" and r["outcome"] == "error"
    assert "passed to our team" in r["response"] and "gave up after 3 attempts" in r["error"]
    mem = client.get("/customers/C-002/memory").json()
    assert mem["history"][0]["outcome"] == "error"  # failure is remembered


def test_failure_after_approval_then_single_refund(client):
    r = ask(client, "C-003", "Please refund ORD-1005")  # frequent-refund flag -> needs approval
    assert r["status"] == "awaiting_approval"
    resilience.set_faults({"execute": -1})
    d = client.post(f"/approvals/{r['thread_id']}/decision", headers=H, json={"approved": True, "manager": "dana"}).json()
    assert d["status"] == "completed" and d["outcome"] == "error"
    assert db.one("SELECT 1 FROM refunds WHERE order_id='ORD-1005'") is None  # nothing half-done
    resilience.set_faults(None)
    r2 = ask(client, "C-003", "Please refund ORD-1005")
    d2 = client.post(f"/approvals/{r2['thread_id']}/decision", headers=H, json={"approved": True, "manager": "dana"}).json()
    assert d2["outcome"] == "refund_issued"
    assert db.one("SELECT COUNT(*) n FROM refunds WHERE order_id='ORD-1005'")["n"] == 1


def test_step_limit_enforced(client):
    object.__setattr__(settings, "max_steps", 3)
    r = ask(client, "C-002", "Where is my order ORD-1003?")
    assert r["outcome"] == "step_limit" and "passed to our team" in r["response"]


def test_loop_detected_on_unfixable_order(client, monkeypatch):
    calls = []

    def stubborn(message, history, hint=""):
        calls.append(hint)
        return IntentResult(intent="refund", order_id="ORD-9999", reason=message)

    monkeypatch.setattr(llm, "classify", stubborn)
    r = ask(client, "C-002", "refund ORD-9999")
    assert len(calls) == 2 and calls[0] == "" and "does not exist" in calls[1]  # one retry, then loop detected
    assert "Which order" in r["response"]


def test_self_correction_succeeds(client, monkeypatch):
    def fixer(message, history, hint=""):
        return IntentResult(intent="order_status", order_id="ORD-1003" if hint else "ORD-9999", reason=message)

    monkeypatch.setattr(llm, "classify", fixer)
    r = ask(client, "C-002", "where is my desk")
    assert r["outcome"] == "answered" and r["order_id"] == "ORD-1003"


def test_fault_spec_parsing():
    resilience.set_faults("execute=2, classify=always")
    assert resilience._faults == {"execute": 2, "classify": -1}
