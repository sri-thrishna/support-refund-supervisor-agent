"""Error handling for the agent graph: fault injection, bounded retries, and a safe-failure wrapper.

Three layers keep the agent from looping or crashing:
  1. Node level  - `safe_node` retries transient errors (bounded) and converts the rest into an `error` state.
  2. Graph level - routers send any state with `error` straight to `remember`, so the thread ends cleanly.
  3. Run level   - `recursion_limit` (MAX_STEPS) is a hard cap on graph steps; the service handles the overflow.
"""
import functools
import logging
import sqlite3
import threading
import time

import httpx
from langgraph.errors import GraphBubbleUp  # raised by interrupt(); must pass through untouched

from .config import settings

log = logging.getLogger("agent.resilience")

SAFE_ERROR_REPLY = ("Sorry, something went wrong while processing your request. "
                    "It has been passed to our team and we'll follow up with you.")
STEP_LIMIT_REPLY = ("Sorry, we couldn't finish processing your request automatically. "
                    "It has been passed to our team and we'll follow up with you.")


class TransientError(Exception):
    """A failure worth retrying (timeout, 5xx, locked db)."""


_TRANSIENT = (TransientError, httpx.TransportError, sqlite3.OperationalError)

# --- fault injection (for testing recovery) -------------------------------------------------------
# FAULT_INJECT="execute=1,classify=always" -> execute fails once, classify fails every time.
_faults: dict[str, int] = {}
_lock = threading.Lock()


def set_faults(spec: str | dict[str, int] | None) -> None:
    """Replace the active faults. Count N = fail the next N calls; -1 = fail forever."""
    parsed: dict[str, int] = {}
    if isinstance(spec, str):
        for part in filter(None, (p.strip() for p in spec.split(","))):
            node, _, n = part.partition("=")
            parsed[node.strip()] = -1 if n.strip() in ("", "always") else int(n)
    elif spec:
        parsed = dict(spec)
    with _lock:
        _faults.clear()
        _faults.update(parsed)


def _maybe_fail(node: str) -> None:
    with _lock:
        n = _faults.get(node, 0)
        if n == 0:
            return
        if n > 0:
            _faults[node] = n - 1
    raise TransientError(f"injected fault in '{node}'")


set_faults(settings.fault_inject)

# --- node wrapper ---------------------------------------------------------------------------------


def error_state(message: str, node: str) -> dict:
    return {"error": f"{node}: {message}", "outcome": "error", "response": SAFE_ERROR_REPLY}


def safe_node(fn):
    """Retry transient failures up to NODE_RETRIES times, then end the request with a safe reply.

    Retrying is safe because nodes are idempotent: everything before `interrupt` is read-only and
    `issue_refund` / `issue_replacement` return the existing record on a second call.
    """
    name = fn.__name__

    @functools.wraps(fn)
    def wrapper(state):
        if state.get("error"):  # an earlier node already failed; do not run more work
            return {}
        attempts = settings.node_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                _maybe_fail(name)
                return fn(state)
            except GraphBubbleUp:
                raise
            except _TRANSIENT as e:
                log.warning("node=%s attempt=%d/%d transient error: %s", name, attempt, attempts, e)
                if attempt < attempts:
                    time.sleep(settings.retry_backoff_s * attempt)
                    continue
                return error_state(f"gave up after {attempts} attempts ({e})", name)
            except Exception as e:  # noqa: BLE001 - last line of defence; never crash the request
                log.exception("node=%s failed", name)
                return error_state(f"{type(e).__name__}: {e}", name)

    return wrapper


def or_error(router):
    """Wrap a conditional-edge router so a failed state skips ahead to `remember`."""
    @functools.wraps(router)
    def wrapped(state):
        return "remember" if state.get("error") else router(state)

    return wrapped
