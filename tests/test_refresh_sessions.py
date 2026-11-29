import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_refresh_rotation_and_logout(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-refresh-sessions")
    sessions = importlib.import_module("app.auth.sessions")
    cache = {}

    async def set_value(key, value, *, ex):
        cache[key] = value

    async def rotate(script, count, key, supplied, replacement, expiry):
        assert script == sessions.ROTATE and count == 1 and expiry > 0
        if cache.get(key) != supplied:
            return 0
        cache[key] = replacement
        return 1

    async def delete(key):
        cache.pop(key, None)

    monkeypatch.setattr(sessions, "redis", SimpleNamespace(
        set=set_value, eval=rotate, delete=delete,
        exists=AsyncMock(side_effect=lambda key: key in cache),
    ))
    sid, original = await sessions.create_session()
    replacement = await sessions.rotate_session(sid, original)
    assert replacement != original
    with pytest.raises(HTTPException) as rejected:
        await sessions.rotate_session(sid, original)
    assert rejected.value.status_code == 401
    await sessions.revoke_session(sid)
    assert not await sessions.session_exists(sid)
    with pytest.raises(HTTPException) as rejected:
        await sessions.rotate_session(sid, replacement)
    assert rejected.value.status_code == 401


def test_refresh_credential_is_only_in_request_body(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-refresh-sessions")
    app = importlib.import_module("app.main").app
    operation = app.openapi()["paths"]["/api/v1/auth/refresh"]["post"]
    assert "application/json" in operation["requestBody"]["content"]
    assert not operation.get("parameters")


@pytest.mark.parametrize("invalid_claim", ["iss", "aud", "sub", "sid", "jti", "iat", "nbf", "exp", "role"])
def test_refresh_rejects_invalid_claims(monkeypatch, invalid_claim):
    from uuid import uuid4

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-refresh-sessions")
    tokens = importlib.import_module("app.auth.jwt")
    data = {
        "sub": str(uuid4()), "sid": uuid4().hex, "jti": uuid4().hex,
        "email": "inspector@example.test", "role": "agent",
    }
    refresh = tokens.create_refresh_token(data)
    assert tokens.verify_refresh_token(refresh).refresh_id == data["jti"]
    assert tokens.verify_access_token(refresh) is None
    access_data = {name: value for name, value in data.items() if name != "jti"}
    access = tokens.create_access_token(access_data)
    assert tokens.verify_access_token(access).session_id == data["sid"]
    assert tokens.verify_refresh_token(access) is None

    claims = tokens.jwt.get_unverified_claims(refresh)
    claims[invalid_claim] = "invalid"
    malformed = tokens.jwt.encode(claims, tokens.settings.secret_key, algorithm=tokens.settings.algorithm)
    assert tokens.verify_refresh_token(malformed) is None
