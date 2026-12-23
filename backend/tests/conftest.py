import os
import tempfile

_d = tempfile.mkdtemp()
os.environ["DOMO_DEVELOPER_TOKEN"] = ""          # force deterministic offline mode
os.environ["DB_PATH"] = os.path.join(_d, "s.db")
os.environ["CHECKPOINT_DB_PATH"] = os.path.join(_d, "c.db")
# SSO: an in-process dev IdP (no network). The API trusts it like it would trust Entra/Okta.
os.environ.update(OIDC_ISSUER="http://idp.test", DEVIDP_ISSUER="http://idp.test", OIDC_AUDIENCE="support-api",
                  DEVIDP_AUDIENCE="support-api", OIDC_CLIENT_ID="support-web", DEVIDP_CLIENT_ID="support-web",
                  OIDC_JWKS_URI="", OIDC_ROLES_CLAIM="roles", DEVIDP_PASSWORD="devpass")
os.environ["MCP_STDIO_SCOPES"] = "orders:read history:read refunds:request"  # in-process MCP tests act as a trusted local client
os.environ["MCP_WRITE_RATE_PER_MIN"] = "1000"
# Pin these (load_dotenv never overrides set vars) so a developer's .env can't point tests at real services.
os.environ.update(ORDERS_BACKEND="sqlite", HISTORY_BACKEND="sqlite", PAYMENTS_BACKEND="sqlite",
                  MCP_TOKENS="", MCP_ENABLED_TOOLS="", MCP_ALLOW_WRITE="false", FAULT_INJECT="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app  # noqa: E402
from devidp.app import create_app as create_idp  # noqa: E402
from devidp.login import login  # noqa: E402

ISSUER = "http://idp.test"


@pytest.fixture(scope="session")
def idp():
    """The dev IdP, served in-process. TestClient is an httpx.Client, so the API's verifier can use it directly."""
    http = TestClient(create_idp(), base_url=ISSUER)
    auth.use_verifier(auth.OIDCVerifier(ISSUER, "support-api", http=http))
    yield http
    auth.use_verifier(None)


@pytest.fixture(scope="session")
def tokens(idp):
    """Real access tokens, obtained through the full authorization-code + PKCE flow."""
    return {u: login(idp, ISSUER, u, "devpass")["access_token"] for u in ("sam", "dana", "riley")}


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def client(tokens):
    """Signed in as dana (support.agent + support.manager) unless a test overrides the header."""
    with TestClient(app, headers=bearer(tokens["dana"])) as c:
        yield c


@pytest.fixture
def anon(client):
    """No Authorization header at all."""
    return TestClient(app)
