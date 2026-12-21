"""MCP server: tool contracts, correct data, access boundaries, and the approved-write flow."""
import socket
import threading
import time

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app import db
from app.mcp_server.http_app import build_http_app
from app.mcp_server.security import parse_tokens
from app.mcp_server.server import build_server

H = {"X-Manager-Token": "t"}
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def server(client):  # `client` (FastAPI) fixture initialises the database
    return build_server(allow_write=True)


async def test_lists_three_tools_with_schemas_and_annotations(server):
    async with Client(server) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == {"get_order_status", "get_customer_history", "request_refund"}
    assert tools["get_order_status"].annotations.read_only_hint is True
    assert tools["get_customer_history"].annotations.read_only_hint is True
    assert tools["request_refund"].annotations.read_only_hint is False
    assert tools["get_order_status"].output_schema["properties"]["status"]
    assert tools["get_customer_history"].input_schema["properties"]["limit"]["maximum"] == 20


async def test_write_tool_hidden_unless_enabled(client):
    async with Client(build_server(allow_write=False)) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert names == {"get_order_status", "get_customer_history"}


async def test_tool_allowlist(client):
    async with Client(build_server(allow_write=True, enabled_tools=("get_order_status",))) as c:
        assert {t.name for t in (await c.list_tools()).tools} == {"get_order_status"}


async def test_get_order_status_returns_correct_data(server):
    async with Client(server) as c:
        r = await c.call_tool("get_order_status", {"customer_id": "C-002", "order_id": "ORD-1003"})
    assert not r.is_error
    o = r.structured_content
    assert (o["order_id"], o["item"], o["status"], o["amount"], o["tracking"]) == ("ORD-1003", "Standing Desk", "shipped", 399.0, "TRK1003")
    assert o["delivered_at"] is None and o["source"] == "sqlite"


async def test_cannot_read_another_customers_order(server):
    async with Client(server) as c:
        other = await c.call_tool("get_order_status", {"customer_id": "C-001", "order_id": "ORD-1003"})
        missing = await c.call_tool("get_order_status", {"customer_id": "C-001", "order_id": "ORD-9999"})
    assert other.is_error and missing.is_error
    # identical wording: a caller can't tell "exists but not yours" from "doesn't exist"
    assert other.content[0].text.replace("ORD-1003", "X") == missing.content[0].text.replace("ORD-9999", "X")


async def test_input_validation(server):
    async with Client(server) as c:
        bad_id = await c.call_tool("get_order_status", {"customer_id": "C-001", "order_id": "1; DROP TABLE orders"})
        bad_limit = await c.call_tool("get_customer_history", {"customer_id": "C-001", "limit": 500})
    assert bad_id.is_error and bad_limit.is_error


async def test_get_customer_history(server):
    async with Client(server) as c:
        r = await c.call_tool("get_customer_history", {"customer_id": "C-003", "limit": 5})
    h = r.structured_content
    assert h["name"] == "Carol Diaz" and h["refunds_last_90d"] == 3
    assert "email" not in h  # data minimisation
    assert len(h["interactions"]) <= 5


async def test_request_refund_waits_for_manager_then_executes(server, client):
    args = {"customer_id": "C-002", "order_id": "ORD-1004", "reason": "Cable stopped charging"}
    # make sure the chat tests haven't already refunded it (order of tests is not guaranteed)
    db.execute("DELETE FROM refunds WHERE order_id='ORD-1004'")
    db.execute("DELETE FROM approvals WHERE order_id='ORD-1004'")
    async with Client(server) as c:
        r = (await c.call_tool("request_refund", args)).structured_content
        # $19.99 is under the auto limit, yet an MCP request still needs a human
        assert r["status"] == "pending_approval" and "agent_request" in r["flags"] and r["duplicate"] is False
        assert db.one("SELECT 1 FROM refunds WHERE order_id='ORD-1004'") is None  # no money moved

        again = (await c.call_tool("request_refund", args)).structured_content
        assert again["duplicate"] is True and again["request_id"] == r["request_id"]

        status = (await c.call_tool("get_order_status", {"customer_id": "C-002", "order_id": "ORD-1004"})).structured_content
        assert status["refund_request"]["status"] == "pending" and status["refund"] is None

        # the manager approves through the existing API / Approvals UI
        assert any(a["thread_id"] == r["request_id"] for a in client.get("/approvals", headers=H).json())
        d = client.post(f"/approvals/{r['request_id']}/decision", headers=H, json={"approved": True, "manager": "dana"}).json()
        assert d["outcome"] == "refund_issued"

        status = (await c.call_tool("get_order_status", {"customer_id": "C-002", "order_id": "ORD-1004"})).structured_content
        assert status["refund"]["approved_by"] == "manager:dana" and status["refund_request"]["status"] == "approved"
        assert len(db.rows("SELECT 1 FROM refunds WHERE order_id='ORD-1004'")) == 1


async def test_request_refund_denied_by_policy(server):
    async with Client(server) as c:
        r = (await c.call_tool("request_refund", {"customer_id": "C-001", "order_id": "ORD-1002", "reason": "Arrived scratched"})).structured_content
    assert r["status"] == "denied" and "window" in r["message"]


async def test_every_call_is_audited(server):
    before = db.one("SELECT COUNT(*) n FROM mcp_calls")["n"]
    async with Client(server) as c:
        await c.call_tool("get_order_status", {"customer_id": "C-001", "order_id": "ORD-1003"})
    row = db.one("SELECT * FROM mcp_calls ORDER BY id DESC LIMIT 1")
    assert db.one("SELECT COUNT(*) n FROM mcp_calls")["n"] == before + 1
    assert row["tool"] == "get_order_status" and row["outcome"] == "refused" and row["principal"] == "stdio"
    assert len(row["args_sha256"]) == 64  # arguments are stored only as a hash


def test_parse_tokens_rejects_unknown_scope_and_short_token():
    with pytest.raises(ValueError):
        parse_tokens("bot:abcdefghijklmnopqrstuvwxyz:orders:write")
    with pytest.raises(ValueError):
        parse_tokens("bot:short:orders:read")


# ---------- Streamable HTTP: real socket, bearer auth, scopes ----------

READER = "reader-token-0123456789"
WRITER = "writer-token-0123456789"


@pytest.fixture(scope="module")
def http_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    from app.config import settings
    object.__setattr__(settings, "mcp_allowed_hosts", (f"127.0.0.1:{port}",))  # Host-header allowlist for this port
    app = build_http_app(tokens_spec=f"reader:{READER}:orders:read+history:read;writer:{WRITER}:orders:read+refunds:request",
                         allow_write=True)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(5)


def _client(url: str, token: str | None) -> Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return Client(streamable_http_client(f"{url}/mcp", http_client=httpx2.AsyncClient(headers=headers)))


async def test_http_requires_token(client, http_url):
    async with httpx2.AsyncClient() as h:
        r = await h.post(f"{http_url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                         headers={"Accept": "application/json, text/event-stream"})
        assert r.status_code == 401
        assert (await h.get(f"{http_url}/healthz")).status_code == 200


async def test_http_reader_can_read_but_not_write(client, http_url):
    async with _client(http_url, READER) as c:
        ok = await c.call_tool("get_order_status", {"customer_id": "C-002", "order_id": "ORD-1003"})
        assert not ok.is_error and ok.structured_content["status"] == "shipped"
        denied = await c.call_tool("request_refund", {"customer_id": "C-001", "order_id": "ORD-1001", "reason": "Earcup crackles"})
        assert denied.is_error and "refunds:request" in denied.content[0].text
    row = db.one("SELECT principal,transport,outcome FROM mcp_calls WHERE tool='request_refund' ORDER BY id DESC LIMIT 1")
    assert row == {"principal": "reader", "transport": "http", "outcome": "refused"}


async def test_http_writer_lacks_history_scope(client, http_url):
    async with _client(http_url, WRITER) as c:
        r = await c.call_tool("get_customer_history", {"customer_id": "C-001"})
    assert r.is_error and "history:read" in r.content[0].text


async def test_http_rejects_foreign_origin(client, http_url):
    async with httpx2.AsyncClient() as h:
        r = await h.post(f"{http_url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                         headers={"Authorization": f"Bearer {READER}", "Origin": "https://evil.example",
                                  "Accept": "application/json, text/event-stream"})
    assert r.status_code in (400, 403)
