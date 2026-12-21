"""Who is calling, what they may do, and a record of everything they did.

- Principals: HTTP callers authenticate with a bearer token from MCP_TOKENS; each token carries
  scopes. stdio callers are a local process the user launched, so they get MCP_STDIO_SCOPES.
- Scopes gate each tool (least privilege): orders:read, history:read, refunds:request.
- A per-principal rate limit caps write-tool calls.
- Every call lands in the `mcp_calls` audit table: who, which tool, a hash of the arguments
  (not the arguments: they can hold customer text), outcome and latency.
"""
import hashlib
import hmac
import json
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from .. import db
from ..adapters.http import ExternalServiceError
from ..config import settings

log = logging.getLogger("mcp.audit")

SCOPES = ("orders:read", "history:read", "refunds:request")


@dataclass(frozen=True)
class Principal:
    name: str
    transport: str
    scopes: frozenset[str]


def parse_tokens(spec: str) -> dict[str, tuple[str, frozenset[str]]]:
    """'bot:tok1:orders:read+history:read;ops:tok2:refunds:request' -> {token: (name, scopes)}."""
    out: dict[str, tuple[str, frozenset[str]]] = {}
    for entry in filter(None, (e.strip() for e in spec.split(";"))):
        name, token, scopes = entry.split(":", 2)
        granted = frozenset(s for s in scopes.split("+") if s)
        unknown = granted - set(SCOPES)
        if unknown:
            raise ValueError(f"MCP_TOKENS: unknown scope(s) {sorted(unknown)} for {name}")
        if len(token) < 16:
            raise ValueError(f"MCP_TOKENS: token for {name} is too short (min 16 chars)")
        out[token] = (name, granted)
    return out


class StaticTokenVerifier:
    """Bearer tokens from configuration, compared in constant time.

    Swap for a JWT/OAuth verifier (same TokenVerifier protocol) when an identity provider exists.
    """

    def __init__(self, tokens: dict[str, tuple[str, frozenset[str]]]):
        self._tokens = tokens

    async def verify_token(self, token: str) -> AccessToken | None:
        for known, (name, scopes) in self._tokens.items():
            if hmac.compare_digest(known.encode(), token.encode()):
                return AccessToken(token="<redacted>", client_id=name, scopes=sorted(scopes),
                                   resource=settings.mcp_public_url.rstrip("/") + "/mcp")
        return None


def current_principal() -> Principal:
    tok = get_access_token()
    if tok is None:  # no HTTP auth context: stdio or in-process
        return Principal("stdio", "stdio", frozenset(settings.mcp_stdio_scopes))
    return Principal(tok.client_id, "http", frozenset(tok.scopes))


class RateLimiter:
    """Sliding one-minute window per principal."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                raise ToolError(f"Rate limit: at most {self.per_minute} requests per minute. Try again shortly.")
            q.append(now)


def _args_hash(args: dict) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


@contextmanager
def audited(tool: str, args: dict, scope: str):
    """Authorise, run, and audit one tool call. Maps failures to safe ToolError messages."""
    p = current_principal()
    start = time.perf_counter()
    outcome, error = "ok", None
    try:
        if scope not in p.scopes:
            raise ToolError(f"Not authorised: this client lacks the '{scope}' scope.")
        yield p
    except ToolError as e:
        outcome, error = "refused", str(e)
        raise
    except ExternalServiceError as e:
        outcome, error = "upstream_error", str(e)
        raise ToolError("A backing service is temporarily unavailable. Please try again later.") from e
    except Exception as e:
        outcome, error = "error", type(e).__name__  # details stay in server logs, never in the response
        log.exception("tool %s crashed", tool)
        raise ToolError("Internal error. The request was not completed.") from e
    finally:
        ms = int((time.perf_counter() - start) * 1000)
        try:
            db.execute("INSERT INTO mcp_calls (ts,principal,transport,tool,args_sha256,outcome,error,latency_ms) VALUES (?,?,?,?,?,?,?,?)",
                       db.iso(db.now()), p.name, p.transport, tool, _args_hash(args), outcome, (error or "")[:300], ms)
        except Exception:  # noqa: BLE001 - auditing must never break the call itself
            log.exception("audit write failed")
        log.info("tool=%s principal=%s outcome=%s ms=%d", tool, p.name, outcome, ms)
