
import pytest
from fastapi.testclient import TestClient

from app.main import app
import app.routes.scans as scans_module


@pytest.fixture
def client(tmp_path, monkeypatch):
    """
    Create a test client and use a temporary
    directory for uploaded files.

    This prevents tests from writing files
    into the real project uploads directory.
    """

    monkeypatch.setattr(
        scans_module,
        "UPLOAD_DIR",
        tmp_path
    )

    with TestClient(app) as test_client:
        yield test_client
