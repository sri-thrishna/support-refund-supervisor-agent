"""Glue between FastAPI and the graph: runs threads, registers/decides approvals."""
import logging
import threading
import uuid

from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from . import db, tools
from .config import settings
from .graph import build_graph, make_checkpointer
from .resilience import SAFE_ERROR_REPLY, STEP_LIMIT_REPLY

log = logging.getLogger("agent.service")

_graph = None


def graph():
    global _graph
    if _graph is None:
        _graph = build_graph(make_checkpointer())
    return _graph


def _cfg(thread_id: str) -> dict:
    # recursion_limit is the hard cap on graph steps; exceeding it raises GraphRecursionError.
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": settings.max_steps}


def _run(thread_id: str, graph_input) -> dict:
    """Invoke the graph; on a step-limit overrun or unexpected crash, close the thread with a safe reply."""
    try:
        return graph().invoke(graph_input, _cfg(thread_id))
    except GraphRecursionError:
        log.error("thread=%s exceeded %d steps", thread_id, settings.max_steps)
        return _fail(thread_id, "step_limit", f"exceeded {settings.max_steps} steps", STEP_LIMIT_REPLY)
    except Exception as e:  # noqa: BLE001
        log.exception("thread=%s crashed", thread_id)
        return _fail(thread_id, "error", f"{type(e).__name__}: {e}", SAFE_ERROR_REPLY)


def _fail(thread_id: str, outcome: str, error: str, reply: str) -> dict:
    """Finish a broken thread: write a terminal state (as if `remember` ran) and record it in memory."""
    v = graph().get_state(_cfg(thread_id)).values
    patch = {"outcome": outcome, "error": error, "response": reply}
    graph().update_state(_cfg(thread_id), patch, as_node="remember")
    if v.get("customer"):
        tools.remember(v["customer_id"], thread_id, v.get("intent") or "unknown", v.get("order_id"),
                       f"{outcome}: {error}"[:200], outcome)
    return {**v, **patch}


def _view(thread_id: str, result: dict | None = None) -> dict:
    snap = graph().get_state(_cfg(thread_id))
    v = snap.values
    if not v:
        raise KeyError(thread_id)
    pending = bool(snap.next)
    out = {
        "thread_id": thread_id,
        "status": "awaiting_approval" if pending else "completed",
        "intent": v.get("intent"), "order_id": v.get("order_id"), "outcome": v.get("outcome"),
        "response": None if pending else v.get("response"),
        "error": v.get("error"),
    }
    if pending:
        out["message"] = "Your request needs manager approval. We'll follow up once it's reviewed."
        out["approval"] = db.one("SELECT * FROM approvals WHERE thread_id=?", thread_id)
    return out


def submit(customer_id: str, message: str) -> dict:
    thread_id = f"req-{uuid.uuid4().hex[:12]}"
    result = _run(thread_id, {"thread_id": thread_id, "customer_id": customer_id, "message": message})
    _register_approvals(thread_id, result)
    return _view(thread_id)


_request_lock = threading.Lock()


def request_action(customer_id: str, action: str, order_id: str, reason: str, requested_by: str) -> dict:
    """Structured entry point for external agents (MCP). Never executes: eligible requests wait for a manager.

    Idempotent per (order, action): while a request is pending, asking again returns the same one.
    """
    with _request_lock:
        dup = db.one("SELECT thread_id FROM approvals WHERE order_id=? AND action=? AND customer_id=? AND status='pending'",
                     order_id, action, customer_id)
        if dup:
            return {**_view(dup["thread_id"]), "duplicate": True}
        thread_id = f"mcp-{uuid.uuid4().hex[:12]}"
        result = _run(thread_id, {
            "thread_id": thread_id, "customer_id": customer_id, "channel": "mcp", "intent": action,
            "order_id": order_id, "reason": f"[via MCP by {requested_by}] {reason}"[:300],
            "message": f"{action} request for {order_id} via MCP"})
        _register_approvals(thread_id, result)
        return {**_view(thread_id), "duplicate": False}


def _register_approvals(thread_id: str, result: dict) -> None:
    for intr in result.get("__interrupt__", []):
        p = intr.value
        db.execute(
            "INSERT OR REPLACE INTO approvals (thread_id,customer_id,action,order_id,amount,reason,flags,status,created_at) "
            "VALUES (?,?,?,?,?,?,?,'pending',?)", thread_id, p["customer_id"], p["action"], p["order_id"],
            p["amount"], p["reason"], db.jdump(p["flags"]), db.iso(db.now()))


def get_request(thread_id: str) -> dict:
    return _view(thread_id)


def pending_approvals(status: str = "pending") -> list[dict]:
    return db.rows("SELECT * FROM approvals WHERE status=? ORDER BY created_at", status)


class NotPending(Exception):
    pass


def decide(thread_id: str, approved: bool, manager: str, note: str = "") -> dict:
    row = db.one("SELECT * FROM approvals WHERE thread_id=?", thread_id)
    if not row:
        raise KeyError(thread_id)
    if row["status"] != "pending":
        raise NotPending(thread_id)
    # Claim first so concurrent double-clicks can't both resume the graph.
    with db.conn() as c:
        cur = c.execute("UPDATE approvals SET status=?,decided_by=?,note=?,decided_at=? WHERE thread_id=? AND status='pending'",
                        ("approved" if approved else "rejected", manager, note, db.iso(db.now()), thread_id))
        if cur.rowcount == 0:
            raise NotPending(thread_id)
    _run(thread_id, Command(resume={"approved": approved, "manager": manager, "note": note}))
    return _view(thread_id)


def customer_memory(customer_id: str) -> dict | None:
    from . import tools
    c = tools.get_customer(customer_id)
    if not c:
        return None
    return {"customer": c, "orders": tools.customer_orders(customer_id),
            "history": tools.customer_history(customer_id, 50),
            "refunds_last_90d": tools.recent_refund_count(customer_id)}


def list_customers() -> list[dict]:
    return db.rows("SELECT id, name, tier FROM customers ORDER BY id")
