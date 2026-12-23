"""Enterprise SSO: login works, unauthenticated requests are blocked, roles are enforced, forged tokens fail."""
import base64
import contextlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app import auth
from devidp.app import IdpConfig, b64url, create_app, pkce_challenge
from devidp.login import LoginFailed, login
from tests.conftest import ISSUER, bearer
from tests.test_flow import ask

REDIRECT = "http://localhost:5173/auth/callback"

PROTECTED = [  # (method, path) of every route that needs a signed-in user
    ("GET", "/me"),
    ("GET", "/customers"),
    ("GET", "/customers/C-001/memory"),
    ("POST", "/support/requests"),
    ("GET", "/support/requests/req-x"),
    ("GET", "/approvals"),
    ("POST", "/approvals/req-x/decision"),
]


@contextlib.contextmanager
def trusting(verifier: auth.OIDCVerifier):
    """Temporarily make the API trust a different verifier."""
    old = auth.verifier()
    auth.use_verifier(verifier)
    try:
        yield
    finally:
        auth.use_verifier(old)


# ---------- Capstone criterion 1: login works ----------

def test_login_flow_returns_tokens_the_api_accepts(client, idp, anon):
    t = login(idp, ISSUER, "dana", "devpass")
    assert t["token_type"] == "Bearer" and t["expires_in"] > 0 and t["id_token"]
    me = anon.get("/me", headers=bearer(t["access_token"]))
    assert me.status_code == 200
    body = me.json()
    assert body["username"] == "dana" and body["name"] == "Dana Manager"
    assert body["roles"] == ["support.agent", "support.manager"]
    assert body["can_handle_support"] is True and body["can_approve"] is True


def test_signed_in_agent_can_use_the_support_api(anon, tokens):
    r = anon.post("/support/requests", headers=bearer(tokens["sam"]),
                  json={"customer_id": "C-002", "message": "Where is ORD-1003?"})
    assert r.status_code == 200 and "shipped" in r.json()["response"]


def test_id_token_carries_the_nonce(idp):
    """The SPA checks this nonce to make sure the id_token was minted for its own sign-in."""
    verifier = b64url(b"v" * 32)
    r = idp.post("/authorize", follow_redirects=False, data={
        "response_type": "code", "client_id": "support-web", "redirect_uri": REDIRECT, "scope": "openid",
        "state": "s1", "nonce": "n-123", "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256",
        "username": "sam", "password": "devpass", "action": "login"})
    code = parse_qs(urlsplit(r.headers["location"]).query)["code"][0]
    t = idp.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                                 "client_id": "support-web", "code_verifier": verifier}).json()
    id_claims = jwt.decode(t["id_token"], options={"verify_signature": False})
    assert id_claims["nonce"] == "n-123" and id_claims["aud"] == "support-web"


# ---------- Capstone criterion 2: unauthenticated requests are blocked ----------

@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_no_token_is_rejected(anon, method, path):
    r = anon.request(method, path, json={"customer_id": "C-001", "message": "hi", "approved": True})
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.parametrize("header", ["Bearer not-a-jwt", "Basic ZGFuYTpkZXZwYXNz", "Bearer ", "dana"])
def test_bad_credentials_are_rejected(anon, header):
    assert anon.get("/customers", headers={"Authorization": header}).status_code == 401


def test_public_routes_stay_open(anon):
    assert anon.get("/health").status_code == 200
    cfg = anon.get("/auth/config").json()
    assert cfg == {"issuer": ISSUER, "client_id": "support-web", "scope": "openid profile email",
                   "audience": "support-api"}


def test_tampered_token_is_rejected(anon, tokens):
    head, payload, sig = tokens["sam"].split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["roles"] = ["support.agent", "support.manager"]  # try to self-promote
    forged = f"{head}.{b64url(json.dumps(claims).encode())}.{sig}"
    assert anon.get("/approvals", headers=bearer(forged)).status_code == 401


def test_token_from_an_untrusted_issuer_is_rejected(anon):
    rogue = TestClient(create_app(IdpConfig(issuer=ISSUER, audience="support-api")), base_url=ISSUER)
    token = login(rogue, ISSUER, "dana", "devpass")["access_token"]  # same claims, different signing key
    r = anon.get("/me", headers=bearer(token))
    assert r.status_code == 401 and "unknown signing key" in r.json()["detail"]


def test_alg_none_and_hs256_key_confusion_are_rejected(anon, idp):
    claims = {"iss": ISSUER, "aud": "support-api", "sub": "x", "iat": 0, "exp": 9_999_999_999, "roles": ["support.manager"]}
    none_tok = jwt.encode(claims, None, algorithm="none")
    pub = json.dumps(idp.get("/jwks").json()["keys"][0])  # the attacker knows the public key
    hs_tok = jwt.encode(claims, pub.encode() * 2, algorithm="HS256", headers={"kid": idp.get("/jwks").json()["keys"][0]["kid"]})
    for tok in (none_tok, hs_tok):
        assert anon.get("/approvals", headers=bearer(tok)).status_code == 401


def test_id_token_cannot_be_used_as_access_token(anon, idp):
    """Wrong audience: the id_token is for the SPA (aud=support-web), not the API."""
    id_token = login(idp, ISSUER, "dana", "devpass")["id_token"]
    assert anon.get("/me", headers=bearer(id_token)).status_code == 401


def test_expired_token_is_rejected(anon):
    cfg = IdpConfig(issuer="http://old.test", audience="support-api", token_ttl_s=-120)  # beyond the 30 s leeway
    old_idp = TestClient(create_app(cfg), base_url="http://old.test")
    token = login(old_idp, "http://old.test", "dana", "devpass")["access_token"]
    with trusting(auth.OIDCVerifier("http://old.test", "support-api", http=old_idp)):
        r = anon.get("/me", headers=bearer(token))
    assert r.status_code == 401 and "expired" in r.json()["detail"]


def test_idp_outage_is_503_not_401(anon, tokens):
    def down(request):
        raise httpx.ConnectError("idp down")
    with trusting(auth.OIDCVerifier(ISSUER, "support-api", http=httpx.Client(transport=httpx.MockTransport(down)))):
        r = anon.get("/me", headers=bearer(tokens["dana"]))
    assert r.status_code == 503


def test_discovery_with_a_different_issuer_is_not_trusted(anon, tokens):
    def lying(request):
        return httpx.Response(200, json={"issuer": "http://evil.test", "jwks_uri": "http://evil.test/jwks"})
    with trusting(auth.OIDCVerifier(ISSUER, "support-api", http=httpx.Client(transport=httpx.MockTransport(lying)))):
        assert anon.get("/me", headers=bearer(tokens["dana"])).status_code == 503


# ---------- Authorization: authenticated is not the same as allowed ----------

def test_user_without_roles_is_signed_in_but_forbidden(anon, tokens):
    h = bearer(tokens["riley"])
    me = anon.get("/me", headers=h).json()
    assert me["username"] == "riley" and me["roles"] == [] and me["can_handle_support"] is False
    assert anon.get("/customers", headers=h).status_code == 403
    assert anon.get("/approvals", headers=h).status_code == 403


def test_agent_cannot_approve(anon, tokens):
    h = bearer(tokens["sam"])
    assert anon.get("/customers", headers=h).status_code == 200
    r = anon.get("/approvals", headers=h)
    assert r.status_code == 403 and "support.manager" in r.json()["detail"]


def test_decider_identity_comes_from_the_token_not_the_body(client, tokens):
    r = ask(client, "C-001", "I want a refund for ORD-1001, earcup crackles")
    if r["status"] != "awaiting_approval":
        pytest.skip("ORD-1001 already refunded by another test")
    d = client.post(f"/approvals/{r['thread_id']}/decision", headers=bearer(tokens["dana"]),
                    json={"approved": False, "manager": "mallory", "note": "need photos"})
    assert d.status_code == 200
    rows = client.get("/approvals?status=rejected").json()
    assert next(a for a in rows if a["thread_id"] == r["thread_id"])["decided_by"] == "dana"


# ---------- The dev IdP follows the protocol rules a real one does ----------

def _authorize(idp, verifier="v" * 43, **over):
    data = {"response_type": "code", "client_id": "support-web", "redirect_uri": REDIRECT, "scope": "openid",
            "state": "s", "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256",
            "username": "sam", "password": "devpass", "action": "login", **over}
    return idp.post("/authorize", data=data, follow_redirects=False)


def _code(r):
    return parse_qs(urlsplit(r.headers["location"]).query)["code"][0]


def _token(idp, code, verifier="v" * 43, redirect=REDIRECT):
    return idp.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                    "client_id": "support-web", "code_verifier": verifier})


def test_wrong_password_is_refused(idp):
    with pytest.raises(LoginFailed):
        login(idp, ISSUER, "dana", "wrong")


def test_unregistered_redirect_uri_is_never_redirected_to(idp):
    r = _authorize(idp, redirect_uri="https://evil.example/cb")
    assert r.status_code == 400 and "location" not in r.headers


def test_pkce_is_required_and_checked(idp):
    no_pkce = _authorize(idp, code_challenge="", code_challenge_method="")
    assert "error=invalid_request" in no_pkce.headers["location"]
    code = _code(_authorize(idp))
    assert _token(idp, code, verifier="w" * 43).json()["error"] == "invalid_grant"  # stolen code, no verifier


def test_code_is_single_use_and_bound_to_redirect_uri(idp):
    code = _code(_authorize(idp))
    assert _token(idp, code, redirect="http://127.0.0.1:5173/auth/callback").status_code == 400
    code = _code(_authorize(idp))
    assert _token(idp, code).status_code == 200
    assert _token(idp, code).json()["error"] == "invalid_grant"  # replay


def test_cancel_returns_access_denied_with_state(idp):
    r = _authorize(idp, action="cancel", state="keep-me")
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["error"] == ["access_denied"] and q["state"] == ["keep-me"]


def test_login_page_escapes_reflected_input(idp):
    r = idp.get("/authorize", params={"response_type": "code", "client_id": "support-web", "redirect_uri": REDIRECT,
                                      "scope": "openid", "state": '"><script>alert(1)</script>',
                                      "code_challenge": "c" * 43, "code_challenge_method": "S256"})
    assert r.status_code == 200 and "<script>alert(1)" not in r.text
