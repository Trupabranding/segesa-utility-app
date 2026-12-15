import asyncio
import importlib
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from geoalchemy2.shape import from_shape
from shapely.geometry import Point


def setup_application(monkeypatch, codes):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-field-staff-routes-only")
    main = importlib.import_module("app.main")
    dependencies = importlib.import_module("app.auth.dependencies")
    database = importlib.import_module("app.database")
    monkeypatch.setitem(main.app.dependency_overrides, dependencies.get_current_user, lambda: SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(dependencies, "get_user_permissions", AsyncMock(return_value=codes))
    return main.app, database


def test_both_route_names_enforce_the_same_permission(monkeypatch):
    app, database = setup_application(monkeypatch, {"users.view"})
    db = SimpleNamespace(execute=AsyncMock())
    monkeypatch.setitem(app.dependency_overrides, database.get_db, lambda: db)

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            for prefix in ("agents", "field-staff"):
                response = await client.get(f"/api/v1/{prefix}/")
                assert response.status_code == 403

    asyncio.run(exercise())
    db.execute.assert_not_called()


def test_field_staff_update_uses_existing_profile_and_preserves_coordinates(monkeypatch):
    app, database = setup_application(monkeypatch, {"agents.manage"})
    profile = SimpleNamespace(
        id=uuid4(), user_id=uuid4(), location_id=None, max_load=10, status="available",
        location=from_shape(Point(8.77, 3.75), srid=4326),
        avatar_url=None, created_at=datetime.now(timezone.utc), updated_at=None,
    )
    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: profile)),
        scalar=AsyncMock(return_value=2), commit=AsyncMock(), refresh=AsyncMock(),
    )
    monkeypatch.setitem(app.dependency_overrides, database.get_db, lambda: db)

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            for prefix in ("agents", "field-staff"):
                response = await client.put(
                    f"/api/v1/{prefix}/{profile.id}", json={"max_load": 12, "current_load": 50}
                )
                assert response.status_code == 200, response.text
                data = response.json()["data"]
                assert data["id"] == str(profile.id)
                assert data["max_load"] == 12 and data["current_load"] == 2
                assert data["location"] == {"latitude": 3.75, "longitude": 8.77}

    asyncio.run(exercise())
    assert db.commit.await_count == 2
