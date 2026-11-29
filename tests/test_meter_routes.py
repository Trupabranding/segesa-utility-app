import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx


def test_static_meter_routes_dispatch_to_their_handlers(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-meter-routes-only")
    main = importlib.import_module("app.main")
    dependencies = importlib.import_module("app.auth.dependencies")
    database = importlib.import_module("app.database")
    executed = []

    async def execute(query):
        executed.append(str(query))
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=list))

    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, lambda: SimpleNamespace(execute=AsyncMock(side_effect=execute)))
    monkeypatch.setitem(main.app.dependency_overrides, dependencies.require_manager_or_admin, lambda: object())

    async def exercise():
        async with httpx.AsyncClient(app=main.app, base_url="http://testserver") as client:
            nearby = await client.get("/api/v1/meters/nearby", params={"lat": 1, "lng": 2})
            unassigned = await client.get("/api/v1/meters/unassigned")
            assert nearby.status_code == unassigned.status_code == 200
            assert nearby.json()["data"] == unassigned.json()["data"] == []

    asyncio.run(exercise())
    assert len(executed) == 2
    assert "ST_DWithin" in executed[0]
    assert "meter_assignments" in executed[1]
