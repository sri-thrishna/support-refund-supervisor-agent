"""Run the MCP server.

    python -m app.mcp_server                     # stdio (Claude Desktop / Claude Code launch it)
    python -m app.mcp_server --transport http    # Streamable HTTP on :8001/mcp, bearer-token auth

stdout carries the stdio protocol, so all logging goes to stderr.
"""
import argparse
import logging
import sys

from .. import db


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.mcp_server")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8001)
    a = ap.parse_args()

    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db.init_db()

    if a.transport == "stdio":
        from .server import build_server
        build_server().run("stdio")
        return

    import uvicorn

    from .http_app import build_http_app
    uvicorn.run(build_http_app(host=a.host), host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
