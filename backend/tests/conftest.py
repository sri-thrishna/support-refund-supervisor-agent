import os
import tempfile

_d = tempfile.mkdtemp()
os.environ["DOMO_DEVELOPER_TOKEN"] = ""          # force deterministic offline mode
os.environ["DB_PATH"] = os.path.join(_d, "s.db")
os.environ["CHECKPOINT_DB_PATH"] = os.path.join(_d, "c.db")
os.environ["MANAGER_TOKEN"] = "t"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
