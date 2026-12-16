"""Deterministic business tools. The LLM never moves money directly."""
from datetime import datetime, timedelta

from . import db
from .config import settings


def get_order(order_id: str | None) -> dict | None:
    return db.one("SELECT * FROM orders WHERE id=?", order_id) if order_id else None


def get_customer(customer_id: str) -> dict | None:
    return db.one("SELECT * FROM customers WHERE id=?", customer_id)


def customer_orders(customer_id: str) -> list[dict]:
    return db.rows("SELECT * FROM orders WHERE customer_id=? ORDER BY ordered_at DESC", customer_id)


def customer_history(customer_id: str, limit: int = 10) -> list[dict]:
    """Long-term memory: past interactions, newest first."""
    return db.rows(
        "SELECT intent,order_id,summary,outcome,created_at FROM interactions "
        "WHERE customer_id=? ORDER BY id DESC LIMIT ?", customer_id, limit)


def recent_refund_count(customer_id: str, days: int = 90) -> int:
    cutoff = db.iso(db.now() - timedelta(days=days))
    r = db.one("SELECT COUNT(*) n FROM refunds WHERE customer_id=? AND created_at>=?", customer_id, cutoff)
    return r["n"]


def check_eligibility(order: dict | None, customer_id: str, action: str) -> dict:
    """Policy check for 'refund' or 'replacement'. Returns eligibility, flags, approval need."""
    problems: list[str] = []
    flags: list[str] = []
    if not order:
        return {"eligible": False, "problems": ["Order not found."], "flags": [], "needs_approval": False}
    if order["customer_id"] != customer_id:
        problems.append("Order does not belong to this customer.")
    if order["status"] != "delivered":
        problems.append(f"Order is not delivered yet (status: {order['status']}).")
    elif order["delivered_at"]:
        age = (db.now() - datetime.fromisoformat(order["delivered_at"])).days
        if age > settings.refund_window_days:
            problems.append(f"Outside the {settings.refund_window_days}-day window (delivered {age} days ago).")
    if db.one("SELECT 1 FROM refunds WHERE order_id=?", order["id"]):
        problems.append("Order was already refunded.")
    if action == "replacement" and db.one("SELECT 1 FROM replacements WHERE order_id=?", order["id"]):
        problems.append("A replacement was already issued for this order.")

    if recent_refund_count(customer_id) >= 3:
        flags.append("frequent_refunds")
    if order["amount"] > settings.auto_refund_limit:
        flags.append("above_auto_limit")
    eligible = not problems
    return {"eligible": eligible, "problems": problems, "flags": flags,
            "needs_approval": eligible and bool(flags)}


def issue_refund(order: dict, approved_by: str) -> dict:
    existing = db.one("SELECT * FROM refunds WHERE order_id=?", order["id"])
    if existing:  # idempotent: never refund twice
        return existing
    db.execute("INSERT INTO refunds (order_id,customer_id,amount,approved_by,created_at) VALUES (?,?,?,?,?)",
               order["id"], order["customer_id"], order["amount"], approved_by, db.iso(db.now()))
    return db.one("SELECT * FROM refunds WHERE order_id=?", order["id"])


def issue_replacement(order: dict, approved_by: str) -> dict:
    existing = db.one("SELECT * FROM replacements WHERE order_id=?", order["id"])
    if existing:
        return existing
    db.execute("INSERT INTO replacements (order_id,customer_id,approved_by,created_at) VALUES (?,?,?,?)",
               order["id"], order["customer_id"], approved_by, db.iso(db.now()))
    return db.one("SELECT * FROM replacements WHERE order_id=?", order["id"])


def remember(customer_id: str, thread_id: str, intent: str, order_id: str | None,
             summary: str, outcome: str) -> None:
    db.execute(
        "INSERT INTO interactions (customer_id,thread_id,intent,order_id,summary,outcome,created_at) "
        "VALUES (?,?,?,?,?,?,?)", customer_id, thread_id, intent, order_id, summary, outcome, db.iso(db.now()))
