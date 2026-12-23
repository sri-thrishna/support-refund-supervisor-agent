"""SSO for the API: validate OIDC access tokens (authentication), then check app roles (authorization).

The API never sees a password. The browser signs in at the identity provider (authorization code + PKCE)
and sends `Authorization: Bearer <access token>`. We check that token's signature against the IdP's
published keys (JWKS) and its iss / aud / exp claims, then map its roles claim onto what the user may do.
"""
import logging
import threading
import time
from dataclasses import dataclass
from typing import Annotated

import httpx
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

log = logging.getLogger("auth")

ALGORITHMS = ["RS256", "ES256"]  # asymmetric only: never accept "none" or HS256 (key-confusion attacks)
JWKS_REFRESH_MIN_S = 60  # an unknown `kid` refetches the keys at most this often (key rotation without DoS)


class InvalidToken(Exception):
    """The caller's fault: 401."""


class IdpUnavailable(Exception):
    """We could not fetch the IdP's keys: 503, not 401 (the token may be fine)."""


@dataclass(frozen=True)
class Principal:
    sub: str
    username: str
    name: str
    email: str
    roles: frozenset[str]

    @property
    def can_handle_support(self) -> bool:
        return settings.role_agent in self.roles

    @property
    def can_approve(self) -> bool:
        return settings.role_manager in self.roles

    def public(self) -> dict:
        return {"sub": self.sub, "username": self.username, "name": self.name, "email": self.email,
                "roles": sorted(self.roles), "can_handle_support": self.can_handle_support,
                "can_approve": self.can_approve}


def _claim(claims: dict, path: str):
    """Read a dotted claim path, e.g. `realm_access.roles`."""
    cur = claims
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


class OIDCVerifier:
    def __init__(self, issuer: str, audience: str, *, jwks_uri: str = "", http: httpx.Client | None = None,
                 roles_claim: str = "roles", leeway: int = 30):
        self.issuer, self.audience, self.roles_claim, self.leeway = issuer, audience, roles_claim, leeway
        self._jwks_uri = jwks_uri
        self._http = http or httpx.Client(timeout=settings.http_timeout_s)
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0
        self._lock = threading.Lock()

    def _get(self, url: str) -> dict:
        try:
            r = self._http.get(url)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.error("IdP fetch failed: %s %s", url, type(e).__name__)
            raise IdpUnavailable from e

    def _discover_jwks_uri(self) -> str:
        if not self._jwks_uri:
            doc = self._get(f"{self.issuer}/.well-known/openid-configuration")
            if doc.get("issuer") != self.issuer:  # OIDC Discovery: the doc must name the issuer we trust
                log.error("discovery issuer mismatch: %r != %r", doc.get("issuer"), self.issuer)
                raise IdpUnavailable("issuer mismatch")
            self._jwks_uri = doc["jwks_uri"]
        return self._jwks_uri

    def _key(self, kid: str | None) -> jwt.PyJWK:
        with self._lock:
            if kid in self._keys:
                return self._keys[kid]
            if self._keys and time.monotonic() - self._fetched_at < JWKS_REFRESH_MIN_S:
                raise InvalidToken("unknown signing key")  # throttled: random kids can't make us hammer the IdP
            jwks = self._get(self._discover_jwks_uri())
            self._keys = {k["kid"]: jwt.PyJWK(k) for k in jwks.get("keys", [])
                          if k.get("kid") and k.get("use", "sig") == "sig"}
            self._fetched_at = time.monotonic()
            if kid not in self._keys:
                raise InvalidToken("unknown signing key")
            return self._keys[kid]

    def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)  # only used to pick the key; nothing trusted yet
        except jwt.PyJWTError as e:
            raise InvalidToken("malformed token") from e
        if header.get("alg") not in ALGORITHMS:
            raise InvalidToken("unsupported algorithm")
        key = self._key(header.get("kid"))
        try:
            claims = jwt.decode(token, key, algorithms=ALGORITHMS, audience=self.audience, issuer=self.issuer,
                                leeway=self.leeway, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except jwt.ExpiredSignatureError as e:
            raise InvalidToken("token expired") from e
        except jwt.PyJWTError as e:
            raise InvalidToken("invalid token") from e
        roles = _claim(claims, self.roles_claim) or []
        if isinstance(roles, str):
            roles = roles.split()
        return Principal(sub=claims["sub"], username=claims.get("preferred_username") or claims["sub"],
                         name=claims.get("name", ""), email=claims.get("email", ""),
                         roles=frozenset(r for r in roles if isinstance(r, str)))


_verifier: OIDCVerifier | None = None


def verifier() -> OIDCVerifier:
    global _verifier
    if _verifier is None:
        _verifier = OIDCVerifier(settings.oidc_issuer, settings.oidc_audience, jwks_uri=settings.oidc_jwks_uri,
                                 roles_claim=settings.oidc_roles_claim, leeway=settings.oidc_leeway_s)
    return _verifier


def use_verifier(v: OIDCVerifier | None) -> None:
    """Swap the verifier (tests point it at an in-process IdP)."""
    global _verifier
    _verifier = v


# ---------- FastAPI dependencies ----------

_bearer = HTTPBearer(auto_error=False)


def current_user(creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> Principal:
    if creds is None:  # no header, or not a Bearer scheme
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verifier().verify(creds.credentials)
    except InvalidToken as e:
        raise HTTPException(401, f"Invalid credentials: {e}",
                            headers={"WWW-Authenticate": f'Bearer error="invalid_token", error_description="{e}"'}) from None
    except IdpUnavailable:
        raise HTTPException(503, "Identity provider unavailable, try again shortly") from None


CurrentUser = Annotated[Principal, Depends(current_user)]


def require_agent(user: CurrentUser) -> Principal:
    if not user.can_handle_support:
        raise HTTPException(403, f"Your account is missing the '{settings.role_agent}' role")
    return user


def require_manager(user: CurrentUser) -> Principal:
    if not user.can_approve:
        raise HTTPException(403, f"Your account is missing the '{settings.role_manager}' role")
    return user


Agent = Annotated[Principal, Depends(require_agent)]
Manager = Annotated[Principal, Depends(require_manager)]
