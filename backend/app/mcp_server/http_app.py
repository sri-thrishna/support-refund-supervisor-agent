"""Streamable HTTP deployment of the MCP server: bearer-token auth, scopes, Host/Origin checks."""
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from .. import adapters
from ..config import settings
from .security import StaticTokenVerifier, parse_tokens
from .server import build_server


def build_http_app(host: str = "127.0.0.1", tokens_spec: str | None = None, **server_kw) -> Starlette:
    tokens = parse_tokens(settings.mcp_tokens if tokens_spec is None else tokens_spec)
    if not tokens:
        raise SystemExit("Refusing to start the HTTP MCP server without MCP_TOKENS (no anonymous access).")
    public = settings.mcp_public_url.rstrip("/")
    mcp = build_server(
        auth=AuthSettings(issuer_url=public, resource_server_url=f"{public}/mcp", validate_token_resource=True),
        token_verifier=StaticTokenVerifier(tokens), **server_kw)

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> JSONResponse:  # unauthenticated liveness probe; reveals no data
        return JSONResponse({"status": "ok", "backends": adapters.describe()})

    return mcp.streamable_http_app(
        host=host,
        stateless_http=True,  # no server-side session state: any replica can serve any request
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=list(settings.mcp_allowed_hosts), allowed_origins=list(settings.mcp_allowed_origins)),
    )
