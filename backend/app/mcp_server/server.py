"""MCP server: two read tools and one approved write tool over the support system.

    get_order_status      read    scope orders:read      order status, tracking, refund state
    get_customer_history  read    scope history:read     customer profile summary + recent cases
    request_refund        write   scope refunds:request  files a refund request; a manager must approve

The server holds no business logic. It validates input, checks the caller's scope, and calls the
same deterministic code the chat agent uses (app.tools / app.service), so policy lives in one place.
"""
import json
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from .. import adapters, db, service, tools
from ..config import settings
from .security import RateLimiter, audited

CustomerId = Annotated[str, Field(pattern=r"^C-\d{3,6}$", description="Customer id, e.g. C-001")]
OrderId = Annotated[str, Field(pattern=r"^ORD-\d{3,8}$", description="Order id, e.g. ORD-1001")]

INSTRUCTIONS = """Customer-support tools for an e-commerce store.
Read tools are safe to call freely. request_refund never moves money: it files a request that a human
manager approves or rejects in the Approvals queue. Check progress with get_order_status (refund_request)."""

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


# ---------- output schemas (sent to clients as each tool's outputSchema) ----------

class RefundInfo(BaseModel):
    status: str = Field(description="succeeded | pending | failed (provider status)")
    amount: float
    approved_by: str
    created_at: str


class RefundRequestInfo(BaseModel):
    request_id: str
    status: Literal["pending", "approved", "rejected"]
    created_at: str


class OrderStatus(BaseModel):
    order_id: str
    item: str
    status: str
    amount: float
    currency: str = "USD"
    tracking: str | None
    ordered_at: str | None
    delivered_at: str | None
    refund: RefundInfo | None = Field(description="Set when a refund has been issued")
    refund_request: RefundRequestInfo | None = Field(description="Latest refund request filed for this order")
    source: str = Field(description="Backend that served the order data")


class Interaction(BaseModel):
    intent: str
    order_id: str | None
    summary: str
    outcome: str
    created_at: str


class CustomerHistory(BaseModel):
    customer_id: str
    name: str
    tier: str
    refunds_last_90d: int
    interactions: list[Interaction]
    source: str


class RefundRequestResult(BaseModel):
    request_id: str
    status: Literal["pending_approval", "denied", "failed"]
    message: str
    flags: list[str] = []
    duplicate: bool = Field(description="True if an identical request was already pending")


# ---------- helpers ----------

def _owned_order(customer_id: str, order_id: str) -> dict:
    order = tools.get_order(order_id)
    if not order or order["customer_id"] != customer_id:
        # Same answer for "doesn't exist" and "someone else's": no order enumeration across customers.
        raise ToolError(f"No order {order_id} found for customer {customer_id}.")
    return order


def _source(port) -> str:
    return getattr(port, "last_source", port.name)


def build_server(*, allow_write: bool | None = None, enabled_tools: tuple[str, ...] | None = None,
                 auth=None, token_verifier=None) -> MCPServer:
    allow_write = settings.mcp_allow_write if allow_write is None else allow_write
    enabled = set(enabled_tools if enabled_tools is not None else settings.mcp_enabled_tools)
    limiter = RateLimiter(settings.mcp_write_rate_per_min)
    mcp = MCPServer("support-agent", title="Customer Support Tools", version="1.0.0", instructions=INSTRUCTIONS,
                    auth=auth, token_verifier=token_verifier)

    def exposed(name: str) -> bool:
        return not enabled or name in enabled

    if exposed("get_order_status"):
        @mcp.tool(title="Get order status", annotations=READ)
        def get_order_status(customer_id: CustomerId, order_id: OrderId) -> OrderStatus:
            """Look up one of a customer's orders: delivery status, tracking number, and refund state.

            Only returns orders that belong to the given customer.
            """
            with audited("get_order_status", {"customer_id": customer_id, "order_id": order_id}, "orders:read"):
                o = _owned_order(customer_id, order_id)
                r = db.one("SELECT amount,approved_by,created_at,provider_status FROM refunds WHERE order_id=?", order_id)
                a = db.one("SELECT thread_id,status,created_at FROM approvals WHERE order_id=? AND action='refund' "
                           "ORDER BY created_at DESC LIMIT 1", order_id)
                return OrderStatus(
                    order_id=o["id"], item=o["item"], status=o["status"], amount=o["amount"], tracking=o["tracking"],
                    ordered_at=o["ordered_at"], delivered_at=o["delivered_at"],
                    refund=RefundInfo(status=r["provider_status"] or "succeeded", amount=r["amount"],
                                      approved_by=r["approved_by"], created_at=r["created_at"]) if r else None,
                    refund_request=RefundRequestInfo(request_id=a["thread_id"], status=a["status"],
                                                     created_at=a["created_at"]) if a else None,
                    source=_source(adapters.orders()))

    if exposed("get_customer_history"):
        @mcp.tool(title="Get customer history", annotations=READ)
        def get_customer_history(customer_id: CustomerId,
                                 limit: Annotated[int, Field(ge=1, le=20, description="Max cases to return")] = 10) -> CustomerHistory:
            """Summarise a customer: tier, refunds in the last 90 days, and their most recent support cases.

            Contact details (email) are deliberately not returned.
            """
            with audited("get_customer_history", {"customer_id": customer_id, "limit": limit}, "history:read"):
                c = tools.get_customer(customer_id)
                if not c:
                    raise ToolError(f"No customer {customer_id}.")
                rows = tools.ticket_history(customer_id, limit)
                return CustomerHistory(
                    customer_id=c["id"], name=c["name"], tier=c["tier"],
                    refunds_last_90d=tools.recent_refund_count(customer_id),
                    interactions=[Interaction(intent=h.get("intent") or "unknown", order_id=h.get("order_id"),
                                              summary=h.get("summary") or "", outcome=h.get("outcome") or "",
                                              created_at=h.get("created_at") or "") for h in rows],
                    source=_source(adapters.history()))

    if allow_write and exposed("request_refund"):
        @mcp.tool(title="Request a refund (needs manager approval)", annotations=WRITE)
        def request_refund(customer_id: CustomerId, order_id: OrderId,
                           reason: Annotated[str, Field(min_length=5, max_length=500, description="Why the customer wants a refund")]
                           ) -> RefundRequestResult:
            """File a refund request for a customer's order. This does NOT issue the refund.

            The request is checked against refund policy first. If it is eligible, it waits for a human
            manager to approve it; nothing is paid until then. Calling again for the same pending order
            returns the existing request instead of creating a new one.
            """
            with audited("request_refund", {"customer_id": customer_id, "order_id": order_id}, "refunds:request") as p:
                limiter.check(p.name)
                _owned_order(customer_id, order_id)
                v = service.request_action(customer_id, "refund", order_id, reason, requested_by=p.name)
                if v["status"] == "awaiting_approval":
                    flags = json.loads(v["approval"]["flags"]) if v.get("approval") else []
                    return RefundRequestResult(
                        request_id=v["thread_id"], status="pending_approval", flags=flags, duplicate=v["duplicate"],
                        message="Refund request filed and waiting for manager approval. No money has moved yet.")
                if v.get("outcome") == "denied":
                    return RefundRequestResult(request_id=v["thread_id"], status="denied", duplicate=False,
                                               message=v.get("response") or "Refund denied by policy.")
                return RefundRequestResult(request_id=v["thread_id"], status="failed", duplicate=False,
                                           message="The request could not be processed. It was logged for the support team.")

    return mcp
