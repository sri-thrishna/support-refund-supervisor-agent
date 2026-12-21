"""A minimal MCP client (the "host" side) that connects to the support MCP server and calls every tool.

    python mcp_client_demo.py                                  # launches the server over stdio
    python mcp_client_demo.py --url http://127.0.0.1:8001/mcp --token <bearer>   # Streamable HTTP
"""
import argparse
import asyncio
import json
import os
import sys

import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client


def connect(url: str | None, token: str | None) -> Client:
    if url:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return Client(streamable_http_client(url, http_client=httpx2.AsyncClient(headers=headers)))
    here = os.path.dirname(os.path.abspath(__file__))
    return Client(StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"], cwd=here,
                                        env={**os.environ, "MCP_ALLOW_WRITE": "true",
                                             "MCP_STDIO_SCOPES": "orders:read history:read refunds:request"}))


def show(title: str, result) -> None:
    print(f"\n== {title} {'(error)' if result.is_error else ''}")
    print(json.dumps(result.structured_content, indent=2) if result.structured_content else result.content[0].text)


async def main(url: str | None, token: str | None) -> None:
    async with connect(url, token) as c:
        tools = (await c.list_tools()).tools
        print("Tools:", ", ".join(f"{t.name}{' [read-only]' if t.annotations and t.annotations.read_only_hint else ' [write]'}"
                                  for t in tools))
        show("get_order_status C-002 / ORD-1003", await c.call_tool("get_order_status", {"customer_id": "C-002", "order_id": "ORD-1003"}))
        show("get_order_status C-001 / ORD-1003 (not theirs)",
             await c.call_tool("get_order_status", {"customer_id": "C-001", "order_id": "ORD-1003"}))
        show("get_customer_history C-001", await c.call_tool("get_customer_history", {"customer_id": "C-001", "limit": 5}))
        if any(t.name == "request_refund" for t in tools):
            show("request_refund C-001 / ORD-1001", await c.call_tool(
                "request_refund", {"customer_id": "C-001", "order_id": "ORD-1001", "reason": "Left earcup crackles at high volume"}))
            print("\nApprove or reject it in the web app (Approvals page) or via POST /approvals/<request_id>/decision.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--token", default=os.getenv("MCP_DEMO_TOKEN"))
    a = ap.parse_args()
    asyncio.run(main(a.url, a.token))
