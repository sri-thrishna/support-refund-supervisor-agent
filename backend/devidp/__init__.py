"""A tiny OpenID Connect provider for local development and tests. NOT for production.

It stands in for the client's real identity provider (Entra ID, Okta, Keycloak, Auth0...).
It speaks just enough standard OIDC for the app to be IdP-agnostic:
  - discovery      GET  /.well-known/openid-configuration
  - signing keys   GET  /jwks
  - sign-in        GET/POST /authorize   (authorization code flow, PKCE S256 required)
  - token          POST /token           (grant_type=authorization_code)
  - user info      GET  /userinfo
Swap it for a real IdP by changing OIDC_* settings in the API; no code changes.
"""
