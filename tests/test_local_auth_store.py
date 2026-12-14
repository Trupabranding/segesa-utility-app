import importlib
import asyncio

import pytest
from redis.exceptions import RedisError


@pytest.mark.asyncio
async def test_local_store_atomic_rotation_and_expiry(monkeypatch):
    module = importlib.import_module("app.auth.local_store")
    clock = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    store = module.LocalStore()
    await store.set("session", "old", ex=10)
    results = await asyncio.gather(
        store.rotate("session", "old", "new-a", 10),
        store.rotate("session", "old", "new-b", 10),
    )
    assert sorted(results) == [0, 1]
    assert await store.exists("session")
    clock[0] += 11
    assert not await store.exists("session")
    assert not await store.rotate("session", "new-a", "another", 10)


@pytest.mark.asyncio
async def test_local_store_rate_limits_and_capacity(monkeypatch):
    module = importlib.import_module("app.auth.local_store")
    clock = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    store = module.LocalStore(capacity=1)
    assert (await store.increment("budget", 60))[0] == 1
    assert (await store.increment("budget", 60))[0] == 2
    with pytest.raises(RedisError):
        await store.increment("other", 60)
    clock[0] += 61
    assert (await store.increment("other", 60))[0] == 1
    assert await store.delete("other") == 1
    assert not await store.exists("other")


def test_local_mode_requires_staging_identity(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-not-for-deployment-123456789")
    Settings = importlib.import_module("app.config").Settings
    with pytest.raises(ValueError):
        Settings(enable_redis=False, jwt_issuer="segesa-meter-api", jwt_audience="segesa-meter-clients")
    config = Settings(enable_redis=False, jwt_issuer="segesa-meter-api-staging",
                      jwt_audience="segesa-meter-clients-staging")
    assert config.enable_redis is False
