"""SQLite storage: business data, long-term customer memory, approval queue."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, name TEXT, email TEXT, tier TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, customer_id TEXT, item TEXT, amount REAL,
    status TEXT, ordered_at TEXT, delivered_at TEXT, tracking TEXT);
CREATE TABLE IF NOT EXISTS refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT UNIQUE, customer_id TEXT,
    amount REAL, approved_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS replacements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT UNIQUE, customer_id TEXT,
    approved_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS interactions (   -- long-term memory
    id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT, thread_id TEXT,
    intent TEXT, order_id TEXT, summary TEXT, outcome TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS approvals (
    thread_id TEXT PRIMARY KEY, customer_id TEXT, action TEXT, order_id TEXT,
    amount REAL, reason TEXT, flags TEXT, status TEXT, decided_by TEXT,
    note TEXT, created_at TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS mcp_calls (      -- audit log of every MCP tool call
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, principal TEXT, transport TEXT, tool TEXT,
    args_sha256 TEXT, outcome TEXT, error TEXT, latency_ms INTEGER);
CREATE INDEX IF NOT EXISTS idx_mcp_calls_principal ON mcp_calls (principal, tool, ts);
"""

# Columns added after the first release; applied in place so existing databases keep working.
MIGRATIONS = [
    ("refunds", "provider", "TEXT DEFAULT 'sqlite'"),      # which payment backend issued it
    ("refunds", "provider_ref", "TEXT"),                     # e.g. Stripe refund id re_...
    ("refunds", "provider_status", "TEXT DEFAULT 'succeeded'"),  # updated by the Stripe webhook
]


def now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


@contextmanager
def conn():
    os.makedirs(os.path.dirname(settings.db_path) or ".", exist_ok=True)
    c = sqlite3.connect(settings.db_path, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def rows(sql: str, *args) -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(sql: str, *args) -> dict | None:
    r = rows(sql, *args)
    return r[0] if r else None


def execute(sql: str, *args) -> None:
    with conn() as c:
        c.execute(sql, args)


def init_db(seed: bool = True) -> None:
    with conn() as c:
        # WAL lets the API process and the MCP server process share the file safely.
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for table, col, decl in MIGRATIONS:
            if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        empty = c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0
    if seed and empty:
        _seed()


def _seed() -> None:
    d = lambda days: iso(now() - timedelta(days=days))  # noqa: E731
    with conn() as c:
        c.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", [
            ("C-001", "Alice Johnson", "alice@example.com", "gold", ""),
            ("C-002", "Bob Smith", "bob@example.com", "standard", ""),
            ("C-003", "Carol Diaz", "carol@example.com", "standard", ""),
        ])
        c.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", [
            ("ORD-1001", "C-001", "Wireless Headphones", 129.99, "delivered", d(8), d(5), "TRK1001"),
            ("ORD-1002", "C-001", "Phone Case", 35.00, "delivered", d(50), d(45), "TRK1002"),
            ("ORD-1003", "C-002", "Standing Desk", 399.00, "shipped", d(3), None, "TRK1003"),
            ("ORD-1004", "C-002", "USB-C Cable", 19.99, "delivered", d(6), d(3), "TRK1004"),
            ("ORD-1005", "C-003", "Mechanical Keyboard", 89.00, "delivered", d(12), d(9), "TRK1005"),
            ("ORD-1006", "C-003", "Mouse Pad", 15.00, "delivered", d(40), d(35), "TRK1006"),
            ("ORD-1007", "C-003", "Webcam", 60.00, "delivered", d(30), d(25), "TRK1007"),
            ("ORD-1008", "C-003", "Monitor Arm", 75.00, "delivered", d(60), d(55), "TRK1008"),
            ("ORD-1009", "C-003", "Laptop Stand", 45.00, "delivered", d(22), d(20), "TRK1009"),
        ])
        # Carol has 3 recent refunds -> triggers the "frequent refunds" risk flag.
        c.executemany("INSERT INTO refunds (order_id,customer_id,amount,approved_by,created_at) VALUES (?,?,?,?,?)", [
            ("ORD-1006", "C-003", 15.00, "auto", d(30)),
            ("ORD-1007", "C-003", 60.00, "manager:dana", d(20)),
            ("ORD-1008", "C-003", 75.00, "manager:dana", d(10)),
        ])
        c.execute(
            "INSERT INTO interactions (customer_id,thread_id,intent,order_id,summary,outcome,created_at) "
            "VALUES ('C-001','seed','complaint','ORD-1001','Left earcup crackles at high volume','logged',?)", (d(2),))


def jdump(v) -> str:
    return json.dumps(v)
