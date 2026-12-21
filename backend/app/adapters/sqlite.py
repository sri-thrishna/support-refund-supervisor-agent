"""Default, offline adapters backed by the local SQLite database."""
import uuid

from .. import db


class SqliteOrders:
    name = "sqlite"

    def get(self, order_id: str) -> dict | None:
        return db.one("SELECT * FROM orders WHERE id=?", order_id)

    def for_customer(self, customer_id: str) -> list[dict]:
        return db.rows("SELECT * FROM orders WHERE customer_id=? ORDER BY ordered_at DESC", customer_id)


class SqliteHistory:
    name = "sqlite"

    def recent(self, customer_id: str, limit: int) -> list[dict]:
        return db.rows(
            "SELECT intent,order_id,summary,outcome,created_at FROM interactions "
            "WHERE customer_id=? ORDER BY id DESC LIMIT ?", customer_id, limit)


class LocalLedgerPayments:
    """No real money: the refund is just the row that `tools.issue_refund` writes."""
    name = "sqlite"

    def refund(self, order: dict, idempotency_key: str) -> dict:
        return {"provider": self.name, "provider_ref": f"local_{uuid.uuid5(uuid.NAMESPACE_URL, idempotency_key).hex[:16]}",
                "provider_status": "succeeded"}
