"""Glue between FastAPI and the graph: runs threads, registers/decides approvals."""
import uuid

from langgraph.types import Command

from . import db
from .graph import build_graph, make_checkpointer

_graph = None


def graph():
    global _graph
    if _graph is None:
        _graph = build_graph(make_checkpointer())
    return _graph


def _cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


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
    }
    if pending:
        out["message"] = "Your request needs manager approval. We'll follow up once it's reviewed."
        out["approval"] = db.one("SELECT * FROM approvals WHERE thread_id=?", thread_id)
    return out


def submit(customer_id: str, message: str) -> dict:
    thread_id = f"req-{uuid.uuid4().hex[:12]}"
    result = graph().invoke({"thread_id": thread_id, "customer_id": customer_id, "message": message}, _cfg(thread_id))
    for intr in result.get("__interrupt__", []):
        p = intr.value
        db.execute(
            "INSERT OR REPLACE INTO approvals (thread_id,customer_id,action,order_id,amount,reason,flags,status,created_at) "
            "VALUES (?,?,?,?,?,?,?,'pending',?)", thread_id, p["customer_id"], p["action"], p["order_id"],
            p["amount"], p["reason"], db.jdump(p["flags"]), db.iso(db.now()))
    return _view(thread_id)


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
    graph().invoke(Command(resume={"approved": approved, "manager": manager, "note": note}), _cfg(thread_id))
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
