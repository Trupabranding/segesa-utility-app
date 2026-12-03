import importlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Response


@pytest.fixture
def intake(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-self-reading-only")
    return importlib.import_module("app.api.v1.endpoints.self_readings")


@pytest.mark.asyncio
async def test_link_requires_open_window(intake):
    current_time = datetime.now(timezone.utc)
    expired = SimpleNamespace(opens_at=current_time - timedelta(hours=2), closes_at=current_time)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        one_or_none=lambda: (expired, "serial"),
    )))
    with pytest.raises(HTTPException) as error:
        await intake.resolve(db, "a" * 64)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_rate_limit_rejects_excess_traffic(intake, monkeypatch):
    monkeypatch.setattr(intake, "redis", SimpleNamespace(eval=AsyncMock(return_value=61)))
    request = SimpleNamespace(client=SimpleNamespace(host="203.0.113.10"))
    with pytest.raises(HTTPException) as error:
        await intake.throttle(request, "a" * 64)
    assert error.value.status_code == 429


@pytest.mark.asyncio
async def test_resolve_returns_only_public_meter_fields(intake, monkeypatch):
    from secrets import token_urlsafe

    token = token_urlsafe(32)
    closes_at = datetime.now(timezone.utc) + timedelta(days=1)
    lookup = AsyncMock(return_value=(SimpleNamespace(closes_at=closes_at), "serial-123"))
    monkeypatch.setattr(intake, "resolve", lookup)
    monkeypatch.setattr(intake, "throttle", AsyncMock())
    response = Response()
    result = await intake.resolve_link(intake.ResolveLink(token=token), None, response, None)
    assert result == {"meter_serial": "serial-123", "closes_at": closes_at}
    assert response.headers["cache-control"] == "no-store"
    lookup.assert_awaited_once_with(None, intake.digest(token))
