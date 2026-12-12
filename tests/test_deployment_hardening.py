import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# No live credentials or database access are needed for these checks.
with patch.dict(os.environ, {
    "DATABASE_URL": "postgresql://test:test@localhost/test",
    "SECRET_KEY": "test-only-key-not-for-any-deployment-123456",
    "TRUSTED_HOSTS": '["localhost","127.0.0.1","testserver"]',
    "ENABLE_API_DOCS": "false",
}):
    from app.config import Settings
    from app.main import app


@pytest.mark.parametrize("hosts", [[], ["*"], [""]])
def test_invalid_host_allowlist(hosts):
    with pytest.raises(ValueError, match="explicit"):
        Settings(database_url="postgresql://test:test@localhost/test",
                 secret_key="test-only-key-not-for-any-deployment-123456",
                 trusted_hosts=hosts)


def test_liveness_accepts_loopback_and_rejects_unknown_host():
    with TestClient(app) as client:
        assert client.get("/health", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert client.get("/health", headers={"Host": "untrusted.invalid"}).status_code == 400


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_documentation_disabled_by_default(path):
    with TestClient(app) as client:
        assert client.get(path).status_code == 404
