"""Orders from a Supabase (free tier) Postgres table, read through the PostgREST API.

Use the anon key with a row-level-security policy that only allows SELECT on `orders`
(see backend/integrations/supabase_schema.sql), so this key can never write.
"""
import re

import httpx

from ..config import settings
from .http import ExternalServiceError, call

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
COLUMNS = "id,customer_id,item,amount,status,ordered_at,delivered_at,tracking"


class SupabaseOrders:
    name = "supabase"

    def __init__(self, url: str | None = None, key: str | None = None, client: httpx.Client | None = None):
        url, key = url or settings.supabase_url, key or settings.supabase_key
        if not url or not key:
            raise RuntimeError("ORDERS_BACKEND=supabase needs SUPABASE_URL and SUPABASE_KEY")
        self.base = url.rstrip("/") + "/rest/v1/orders"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}"}
        self.client = client or httpx.Client()

    def _select(self, **filters: str) -> list[dict]:
        for v in filters.values():  # PostgREST filter values go into the query string; keep them boring
            if not _ID.match(v):
                return []
        params = {"select": COLUMNS, **{k: f"eq.{v}" for k, v in filters.items()}, "order": "ordered_at.desc"}
        r = call("supabase", self.client, "GET", self.base, params=params, headers=self.headers)
        try:
            data = r.json()
        except ValueError as e:
            raise ExternalServiceError("supabase", "invalid JSON") from e
        return [_normalise(o) for o in data]

    def get(self, order_id: str) -> dict | None:
        rows = self._select(id=order_id)
        return rows[0] if rows else None

    def for_customer(self, customer_id: str) -> list[dict]:
        return self._select(customer_id=customer_id)


def _normalise(o: dict) -> dict:
    """Postgres returns numeric as number/str and timestamps with 'Z'/offsets; match the SQLite shape."""
    o = dict(o)
    o["amount"] = float(o["amount"])
    for k in ("ordered_at", "delivered_at"):
        if o.get(k):
            o[k] = str(o[k]).replace("Z", "+00:00")
    return o
