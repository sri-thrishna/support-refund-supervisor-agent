import os
import tempfile

_d = tempfile.mkdtemp()
os.environ["DOMO_DEVELOPER_TOKEN"] = ""          # force deterministic offline mode
os.environ["DB_PATH"] = os.path.join(_d, "s.db")
os.environ["CHECKPOINT_DB_PATH"] = os.path.join(_d, "c.db")
os.environ["MANAGER_TOKEN"] = "t"
os.environ["MCP_STDIO_SCOPES"] = "orders:read history:read refunds:request"  # in-process MCP tests act as a trusted local client
os.environ["MCP_WRITE_RATE_PER_MIN"] = "1000"
# Pin these (load_dotenv never overrides set vars) so a developer's .env can't point tests at real services.
os.environ.update(ORDERS_BACKEND="sqlite", HISTORY_BACKEND="sqlite", PAYMENTS_BACKEND="sqlite",
                  MCP_TOKENS="", MCP_ENABLED_TOOLS="", MCP_ALLOW_WRITE="false", FAULT_INJECT="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
