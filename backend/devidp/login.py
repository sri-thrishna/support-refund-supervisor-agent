"""Headless sign-in: runs the same authorization-code + PKCE flow a browser does. For tests and curl demos."""
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx

from .app import b64url, pkce_challenge

DEFAULT_REDIRECT = "http://localhost:5173/auth/callback"


class LoginFailed(Exception):
    pass


def login(http: httpx.Client, issuer: str, username: str, password: str, *, client_id: str = "support-web",
          redirect_uri: str = DEFAULT_REDIRECT, scope: str = "openid profile email") -> dict:
    """Return the token response ({access_token, id_token, expires_in, ...}) for `username`."""
    verifier = b64url(secrets.token_bytes(32))  # PKCE: secret kept by the client
    state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
    r = http.post(f"{issuer}/authorize", follow_redirects=False, data={
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "scope": scope,
        "state": state, "nonce": nonce, "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256",
        "username": username, "password": password, "action": "login"})
    if r.status_code != 302:
        raise LoginFailed(f"sign-in failed ({r.status_code})")
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    if q.get("state") != state:  # CSRF check: the response must belong to the request we started
        raise LoginFailed("state mismatch")
    if "code" not in q:
        raise LoginFailed(q.get("error_description") or q.get("error", "no code"))
    t = http.post(f"{issuer}/token", data={"grant_type": "authorization_code", "code": q["code"],
                                           "redirect_uri": redirect_uri, "client_id": client_id,
                                           "code_verifier": verifier})
    if t.status_code != 200:
        raise LoginFailed(t.json().get("error_description", t.text))
    return t.json()
