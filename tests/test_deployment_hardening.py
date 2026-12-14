import importlib
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

@pytest.fixture
def deployment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost/test")
    monkeypatch.setenv("SECRET_KEY", "test-only-key-not-for-any-deployment-123456")
    monkeypatch.setenv("ENABLE_API_DOCS", "false")
    return importlib.import_module("app.main")



@pytest.mark.parametrize("hosts", [[], ["*"], [""]])
def test_invalid_host_allowlist(hosts, deployment):
    Settings = type(deployment.settings)
    with pytest.raises(ValueError, match="explicit"):
        Settings(database_url="postgresql://test:test@localhost/test",
                 secret_key="test-only-key-not-for-any-deployment-123456",
                 trusted_hosts=hosts)


def test_liveness_accepts_loopback_and_rejects_unknown_host(deployment):
    app = deployment.app
    with TestClient(app) as client:
        assert client.get("/health", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert client.get("/health", headers={"Host": "untrusted.invalid"}).status_code == 400


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_documentation_disabled_by_default(path, deployment):
    app = deployment.app
    with TestClient(app) as client:
        assert client.get(path).status_code == 404


@pytest.mark.parametrize("field,value", [
    ("trusted_hosts", ["meter-app.trupabranding.com/"]),
    ("trusted_hosts", ["https://meter-app.trupabranding.com"]),
    ("trusted_hosts", ["meter-app.trupabranding.com:443"]),
    ("cors_origins", ["https://meter-web.trupabranding.com/"]),
    ("cors_origins", ["https://meter-web.trupabranding.com/path"]),
])
def test_malformed_ingress_settings_rejected(field, value, deployment):
    Settings = type(deployment.settings)
    with pytest.raises(ValueError):
        Settings(database_url="postgresql://test:test@localhost/test",
                 secret_key="test-only-key-not-for-any-deployment-123456",
                 **{field: value})


def test_valid_ingress_settings(deployment):
    Settings = type(deployment.settings)
    config = Settings(database_url="postgresql://test:test@localhost/test",
                      secret_key="test-only-key-not-for-any-deployment-123456",
                      trusted_hosts=["meter-app.trupabranding.com", "localhost", "127.0.0.1"],
                      cors_origins=["https://meter-web.trupabranding.com"])
    assert config.trusted_hosts[0] == "meter-app.trupabranding.com"
    assert config.cors_origins == ["https://meter-web.trupabranding.com"]

@pytest.mark.parametrize("value", ["*", "10.0.0.0/24", "", "127.0.0.1, *", "proxy"])
def test_invalid_proxy_trust(value, deployment):
    with pytest.raises(ValueError, match="FORWARDED_ALLOW_IPS"):
        type(deployment.settings)(forwarded_allow_ips=value)


def test_valid_proxy_trust(deployment):
    assert type(deployment.settings)(forwarded_allow_ips="127.0.0.1,10.0.1.8").forwarded_allow_ips == "127.0.0.1,10.0.1.8"


@pytest.mark.asyncio
@pytest.mark.parametrize("redis_available", [True, False])
async def test_readiness_checks_redis(deployment, monkeypatch, redis_available):
    from contextlib import asynccontextmanager
    from redis.exceptions import ConnectionError

    @asynccontextmanager
    async def connect():
        yield SimpleNamespace(execute=AsyncMock())

    monkeypatch.setattr(deployment.engine, "connect", connect)
    ping = AsyncMock(return_value=True) if redis_available else AsyncMock(side_effect=ConnectionError("unavailable"))
    monkeypatch.setattr(deployment.redis, "ping", ping)
    result = await deployment.readiness_check()
    if redis_available:
        assert result == {"status": "ready"}
    else:
        assert result.status_code == 503
    ping.assert_awaited_once()
