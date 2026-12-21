"""Ports & adapters: business code depends on these small interfaces, never on a vendor SDK.

    ORDERS_BACKEND   = sqlite | supabase   -> orders()
    HISTORY_BACKEND  = sqlite | github     -> history()
    PAYMENTS_BACKEND = sqlite | stripe     -> payments()

Reads from an external source fall back to SQLite when the vendor is down (circuit open,
timeout, 5xx), so the agent and MCP tools keep answering. Payments never fall back:
a refund must happen at the configured provider or not at all.
"""
import logging
from functools import cache
from typing import Protocol

from ..config import settings
from .http import ExternalServiceError
from .sqlite import LocalLedgerPayments, SqliteHistory, SqliteOrders

log = logging.getLogger("adapters")


class OrdersSource(Protocol):
    name: str
    def get(self, order_id: str) -> dict | None: ...
    def for_customer(self, customer_id: str) -> list[dict]: ...


class HistorySource(Protocol):
    name: str
    def recent(self, customer_id: str, limit: int) -> list[dict]: ...


class PaymentGateway(Protocol):
    name: str
    def refund(self, order: dict, idempotency_key: str) -> dict: ...


class _ReadFallback:
    """Try the primary source; on an external failure, log it and serve from SQLite."""

    def __init__(self, primary, fallback):
        self.primary, self.fallback = primary, fallback
        self.name = primary.name
        self.last_source = primary.name

    def __getattr__(self, method):
        def run(*args, **kw):
            try:
                out = getattr(self.primary, method)(*args, **kw)
                self.last_source = self.primary.name
                return out
            except ExternalServiceError as e:
                log.warning("%s.%s failed (%s); serving from sqlite", self.primary.name, method, e)
                self.last_source = f"{self.fallback.name} (fallback)"
                return getattr(self.fallback, method)(*args, **kw)
        return run


@cache
def orders() -> OrdersSource:
    if settings.orders_backend == "supabase":
        from .supabase import SupabaseOrders
        return _ReadFallback(SupabaseOrders(), SqliteOrders())  # type: ignore[return-value]
    return SqliteOrders()


@cache
def history() -> HistorySource:
    if settings.history_backend == "github":
        from .github import GitHubHistory
        return _ReadFallback(GitHubHistory(), SqliteHistory())  # type: ignore[return-value]
    return SqliteHistory()


@cache
def payments() -> PaymentGateway:
    if settings.payments_backend == "stripe":
        from .stripe import StripePayments
        return StripePayments()
    return LocalLedgerPayments()


def describe() -> dict:
    return {"orders": settings.orders_backend, "history": settings.history_backend, "payments": settings.payments_backend}
