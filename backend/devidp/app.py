"""Dev OIDC provider: authorization code + PKCE, RS256-signed JWTs. Local development and tests only."""
import base64
import hashlib
import hmac
import html
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

log = logging.getLogger("devidp")

CODE_TTL_S = 60  # authorization codes are short-lived and single-use


@dataclass(frozen=True)
class User:
    username: str
    name: str
    email: str
    roles: tuple[str, ...]

    @property
    def sub(self) -> str:  # stable, opaque subject id (never reuse usernames as ids in a real IdP)
        return "u-" + hashlib.sha256(self.username.encode()).hexdigest()[:16]


# Test staff directory. Roles are what the IdP admin would assign to app roles / groups.
DEFAULT_USERS = (
    User("sam", "Sam Agent", "sam@example.test", ("support.agent",)),
    User("dana", "Dana Manager", "dana@example.test", ("support.agent", "support.manager")),
    User("riley", "Riley NoAccess", "riley@example.test", ()),  # signs in fine, but has no app role
)


@dataclass
class IdpConfig:
    issuer: str = os.getenv("DEVIDP_ISSUER", "http://localhost:9000")
    audience: str = os.getenv("DEVIDP_AUDIENCE", "support-api")  # the API the access token is for
    client_id: str = os.getenv("DEVIDP_CLIENT_ID", "support-web")  # public SPA client (no secret)
    redirect_uris: tuple[str, ...] = tuple(u.strip() for u in os.getenv(
        "DEVIDP_REDIRECT_URIS",
        "http://localhost:5173/auth/callback,http://127.0.0.1:5173/auth/callback,http://localhost:8080/auth/callback",
    ).split(",") if u.strip())
    password: str = os.getenv("DEVIDP_PASSWORD", "devpass")  # one shared password for every test user
    token_ttl_s: int = int(os.getenv("DEVIDP_TOKEN_TTL_S", "3600"))
    users: tuple[User, ...] = DEFAULT_USERS

    @property
    def origins(self) -> list[str]:  # browser origins of the registered redirect URIs, for CORS
        return sorted({f"{p.scheme}://{p.netloc}" for p in map(urlsplit, self.redirect_uris)})


@dataclass
class _Code:
    user: User
    client_id: str
    redirect_uri: str
    code_challenge: str
    nonce: str | None
    scope: str
    expires: float


@dataclass
class _State:
    key: rsa.RSAPrivateKey = field(default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048))
    kid: str = field(default_factory=lambda: secrets.token_hex(8))
    codes: dict[str, _Code] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def pkce_challenge(verifier: str) -> str:
    return b64url(hashlib.sha256(verifier.encode()).digest())


def create_app(cfg: IdpConfig | None = None) -> FastAPI:
    cfg = cfg or IdpConfig()
    st = _State()  # a fresh signing key per process: restarting the IdP invalidates old tokens
    users = {u.username: u for u in cfg.users}
    app = FastAPI(title="Dev OIDC provider (NOT for production)", docs_url=None, redoc_url=None)
    # The SPA calls discovery, jwks, token and userinfo from the browser.
    app.add_middleware(CORSMiddleware, allow_origins=cfg.origins, allow_methods=["GET", "POST"],
                       allow_headers=["Authorization", "Content-Type"])
    app.state.cfg = cfg

    def sign(claims: dict, typ: str) -> str:
        return jwt.encode(claims, st.key, algorithm="RS256", headers={"kid": st.kid, "typ": typ})

    def oauth_error(error: str, desc: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": error, "error_description": desc}, status,
                            headers={"Cache-Control": "no-store"})

    @app.get("/.well-known/openid-configuration")
    def discovery():
        i = cfg.issuer
        return {
            "issuer": i,
            "authorization_endpoint": f"{i}/authorize",
            "token_endpoint": f"{i}/token",
            "jwks_uri": f"{i}/jwks",
            "userinfo_endpoint": f"{i}/userinfo",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": ["openid", "profile", "email"],
            "claims_supported": ["sub", "name", "preferred_username", "email", "roles"],
        }

    @app.get("/jwks")
    def jwks():
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(st.key.public_key(), as_dict=True)
        return {"keys": [{**jwk, "kid": st.kid, "use": "sig", "alg": "RS256"}]}

    def check_client(p: dict) -> str | None:
        """Errors that must NOT be redirected (unknown client / redirect URI): show them on the page instead."""
        if p.get("client_id") != cfg.client_id:
            return "Unknown client_id."
        if p.get("redirect_uri") not in cfg.redirect_uris:  # exact match: no prefix or wildcard matching
            return "redirect_uri is not registered for this client."
        return None

    def check_request(p: dict) -> str | None:
        """Errors that ARE sent back to the (now trusted) redirect_uri."""
        if p.get("response_type") != "code":
            return "Only response_type=code is supported."
        if "openid" not in p.get("scope", "").split():
            return "scope must include openid."
        if p.get("code_challenge_method") != "S256" or len(p.get("code_challenge", "")) < 43:
            return "PKCE with code_challenge_method=S256 is required."
        if not p.get("state"):
            return "state is required."
        return None

    def back(p: dict, **params) -> RedirectResponse:
        return RedirectResponse(f"{p['redirect_uri']}?{urlencode({**params, 'state': p.get('state', '')})}", 302)

    PARAMS = ("response_type", "client_id", "redirect_uri", "scope", "state", "nonce",
              "code_challenge", "code_challenge_method")

    @app.get("/authorize", response_class=HTMLResponse)
    def authorize(request: Request):
        p = {k: request.query_params.get(k, "") for k in PARAMS}
        if err := check_client(p):
            return HTMLResponse(_page(f"<p class=err>{html.escape(err)}</p>"), 400)
        if err := check_request(p):
            return back(p, error="invalid_request", error_description=err)
        return HTMLResponse(_login_form(p, cfg))

    @app.post("/authorize")
    async def authorize_submit(request: Request):
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        p = {k: form.get(k, "") for k in PARAMS}
        if err := check_client(p):
            return HTMLResponse(_page(f"<p class=err>{html.escape(err)}</p>"), 400)
        if err := check_request(p):
            return back(p, error="invalid_request", error_description=err)
        if form.get("action") == "cancel":
            return back(p, error="access_denied", error_description="The user cancelled sign-in.")
        user = users.get(form.get("username", ""))
        # compare_digest: constant-time, so response timing doesn't leak how much of the password matched
        if not user or not hmac.compare_digest(form.get("password", "").encode(), cfg.password.encode()):
            return HTMLResponse(_login_form(p, cfg, error="Wrong username or password."), 401)
        code = secrets.token_urlsafe(32)
        with st.lock:
            st.codes[code] = _Code(user, p["client_id"], p["redirect_uri"], p["code_challenge"],
                                   p["nonce"] or None, p["scope"], time.time() + CODE_TTL_S)
        log.info("devidp: %s signed in", user.username)
        return back(p, code=code)

    @app.post("/token")
    async def token(request: Request):
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        if form.get("grant_type") != "authorization_code":
            return oauth_error("unsupported_grant_type", "Only authorization_code is supported.")
        with st.lock:  # pop = single use; a replayed code finds nothing
            c = st.codes.pop(form.get("code", ""), None)
        if c is None or c.expires < time.time():
            return oauth_error("invalid_grant", "Code is invalid, expired or already used.")
        if form.get("client_id") != c.client_id or form.get("redirect_uri") != c.redirect_uri:
            return oauth_error("invalid_grant", "client_id or redirect_uri does not match the authorization request.")
        verifier = form.get("code_verifier", "")
        if not hmac.compare_digest(pkce_challenge(verifier), c.code_challenge):
            return oauth_error("invalid_grant", "PKCE verification failed.")

        now = int(time.time())
        u = c.user
        profile = {"name": u.name, "preferred_username": u.username, "email": u.email}
        access = sign({
            "iss": cfg.issuer, "sub": u.sub, "aud": cfg.audience, "azp": c.client_id,
            "iat": now, "nbf": now, "exp": now + cfg.token_ttl_s, "jti": secrets.token_hex(12),
            "scope": c.scope, "roles": list(u.roles), **profile,
        }, "at+jwt")  # RFC 9068 access-token type
        id_token = sign({
            "iss": cfg.issuer, "sub": u.sub, "aud": c.client_id, "azp": c.client_id,
            "iat": now, "auth_time": now, "exp": now + cfg.token_ttl_s,
            **({"nonce": c.nonce} if c.nonce else {}), **profile,
        }, "JWT")
        return JSONResponse({"access_token": access, "id_token": id_token, "token_type": "Bearer",
                             "expires_in": cfg.token_ttl_s, "scope": c.scope},
                            headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @app.get("/userinfo")
    def userinfo(request: Request):
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return JSONResponse({"error": "invalid_token"}, 401, headers={"WWW-Authenticate": "Bearer"})
        try:
            claims = jwt.decode(auth[7:], st.key.public_key(), algorithms=["RS256"],
                                audience=cfg.audience, issuer=cfg.issuer)
        except jwt.PyJWTError:
            return JSONResponse({"error": "invalid_token"}, 401, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})
        return {k: claims[k] for k in ("sub", "name", "preferred_username", "email", "roles") if k in claims}

    return app


# ---------- HTML (every reflected value is escaped) ----------

_CSS = """
body { font-family: system-ui, sans-serif; background: #f4f6fb; display: grid; place-items: center; min-height: 100vh; margin: 0 }
main { background: #fff; border: 1px solid #dde3ee; border-radius: 12px; padding: 1.5rem 1.75rem; width: min(380px, 90vw) }
h1 { font-size: 1.15rem; margin: 0 0 .25rem }
.dev { background: #fff1db; color: #8a4600; font-size: .78rem; padding: .4rem .6rem; border-radius: 6px }
label { display: grid; gap: .25rem; margin: .75rem 0; font-size: .88rem }
input { font: inherit; padding: .5rem; border: 1px solid #cfd6e4; border-radius: 8px }
.row { display: flex; gap: .5rem; justify-content: flex-end; margin-top: 1rem }
button { font: inherit; font-weight: 600; padding: .5rem 1rem; border-radius: 8px; border: 1px solid #cfd6e4; background: #fff; cursor: pointer }
button.primary { background: #3b5bdb; color: #fff; border-color: #3b5bdb }
.err { color: #a61e4d }
table { font-size: .8rem; width: 100%; margin-top: 1rem; border-collapse: collapse }
td, th { text-align: left; padding: .2rem .3rem; border-top: 1px solid #eef1f6 }
"""


def _page(body: str) -> str:
    return ("<!doctype html><html lang=en><head><meta charset=utf-8><title>Dev identity provider</title>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'><style>{_CSS}</style></head>"
            f"<body><main>{body}</main></body></html>")


def _login_form(p: dict, cfg: IdpConfig, error: str = "") -> str:
    hidden = "".join(f'<input type=hidden name="{k}" value="{html.escape(v)}">' for k, v in p.items())
    rows = "".join(f"<tr><td>{html.escape(u.username)}</td><td>{html.escape(', '.join(u.roles) or '(none)')}</td></tr>"
                   for u in cfg.users)
    err = f'<p class=err role=alert>{html.escape(error)}</p>' if error else ""
    return _page(f"""<h1>Sign in</h1><p class=dev>Development identity provider. Test accounts only.</p>{err}
<form method=post action=/authorize>{hidden}
<label>Username<input name=username autocomplete=username autofocus required></label>
<label>Password<input name=password type=password autocomplete=current-password required></label>
<div class=row><button name=action value=cancel formnovalidate>Cancel</button>
<button class=primary name=action value=login>Sign in</button></div></form>
<table><tr><th>Test user</th><th>Roles</th></tr>{rows}</table>
<p style="font-size:.8rem;color:#5b6475">Password for every test user: set by DEVIDP_PASSWORD (default <code>devpass</code>).</p>""")


app = create_app()
