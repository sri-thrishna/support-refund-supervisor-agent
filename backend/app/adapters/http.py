"""Shared HTTP plumbing for external adapters: timeouts, bounded retries, a circuit breaker, clean errors.

Every vendor call goes through `call()`, so all adapters get the same failure behaviour:
- a hard timeout (HTTP_TIMEOUT_S) so a slow vendor can never hang a tool call,
- retries only on transient statuses (429 / 5xx / network errors), honouring Retry-After,
- a per-service circuit breaker that fails fast after repeated failures,
- vendor errors converted to ExternalServiceError with no raw payload or secret in the message.
"""
import logging
import threading
import time

import httpx

from ..config import settings

log = logging.getLogger("adapters.http")

TRANSIENT = {408, 425, 429, 500, 502, 503, 504}


class ExternalServiceError(Exception):
    """A vendor call failed. `transient` says whether retrying later could help."""

    def __init__(self, service: str, message: str, *, status: int | None = None, transient: bool = False):
        super().__init__(f"{service}: {message}")
        self.service, self.status, self.transient = service, status, transient


class CircuitBreaker:
    """Opens after `threshold` consecutive failures and rejects calls for `cooldown` seconds."""

    def __init__(self, name: str, threshold: int | None = None, cooldown: float | None = None):
        self.name = name
        self.threshold = threshold or settings.breaker_threshold
        self.cooldown = cooldown if cooldown is not None else settings.breaker_cooldown_s
        self._failures = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if time.monotonic() - self._opened_at >= self.cooldown:  # half-open: let one call probe
                self._opened_at = None
                self._failures = self.threshold - 1
                return True
            return False

    def success(self) -> None:
        with self._lock:
            self._failures, self._opened_at = 0, None

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold and self._opened_at is None:
                self._opened_at = time.monotonic()
                log.warning("circuit %s opened after %d failures", self.name, self._failures)


_breakers: dict[str, CircuitBreaker] = {}


def breaker(service: str) -> CircuitBreaker:
    return _breakers.setdefault(service, CircuitBreaker(service))


def reset_breakers() -> None:  # tests
    _breakers.clear()


def call(service: str, client: httpx.Client, method: str, url: str, **kw) -> httpx.Response:
    """Send one request with retries + breaker. Returns a 2xx response or raises ExternalServiceError."""
    br = breaker(service)
    if not br.allow():
        raise ExternalServiceError(service, "circuit open, failing fast", transient=True)
    attempts = settings.http_retries + 1
    last: ExternalServiceError | None = None
    for i in range(attempts):
        try:
            r = client.request(method, url, timeout=settings.http_timeout_s, **kw)
        except httpx.HTTPError as e:  # timeouts, DNS, connection resets
            last = ExternalServiceError(service, f"network error ({type(e).__name__})", transient=True)
        else:
            if r.is_success:
                br.success()
                return r
            if r.status_code not in TRANSIENT:  # 4xx: our request is wrong; retrying will not help
                br.success()  # the service is up; don't trip the breaker on our own bad input
                raise ExternalServiceError(service, f"HTTP {r.status_code}", status=r.status_code)
            last = ExternalServiceError(service, f"HTTP {r.status_code}", status=r.status_code, transient=True)
            if i < attempts - 1:
                time.sleep(_retry_after(r, i))
                continue
        if i < attempts - 1:
            time.sleep(0.2 * 2 ** i)
    br.failure()
    assert last is not None
    raise last


def _retry_after(r: httpx.Response, attempt: int) -> float:
    try:
        return min(float(r.headers.get("Retry-After", "")), 5.0)
    except ValueError:
        return 0.2 * 2 ** attempt
