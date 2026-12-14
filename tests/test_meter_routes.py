import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx


def test_static_meter_routes_dispatch_to_their_handlers(monkeypatch):
    from uuid import uuid4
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
    monkeypatch.setitem(main.app.dependency_overrides, dependencies.get_current_user, lambda: SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(dependencies, "get_user_permissions", AsyncMock(return_value={"meters.assign", "meters.view"}))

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


def test_reading_pagination_counts_filtered_rows_before_applying_page(monkeypatch):
    from uuid import uuid4

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-meter-routes-only")
    main = importlib.import_module("app.main")
    dependencies = importlib.import_module("app.auth.dependencies")
    readings = importlib.import_module("app.api.v1.endpoints.readings")
    database = importlib.import_module("app.database")
    executed = []

    async def execute(query):
        executed.append(query)
        return SimpleNamespace(scalar_one=lambda: 5, scalars=lambda: SimpleNamespace(all=list))

    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, lambda: SimpleNamespace(execute=execute))
    monkeypatch.setitem(main.app.dependency_overrides, dependencies.get_current_user, lambda: SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(readings, "get_user_permissions", AsyncMock(return_value={"readings.review"}))

    async def exercise():
        async with httpx.AsyncClient(app=main.app, base_url="http://testserver") as client:
            response = await client.get("/api/v1/readings/", params={
                "meter_id": str(uuid4()), "verified": "true", "page": 4, "limit": 2
            })
            assert response.status_code == 200
            page = response.json()["data"]
            assert page["items"] == []
            assert (page["total"], page["pages"], page["page"]) == (5, 3, 4)
            assert page["has_prev"] and not page["has_next"]

    asyncio.run(exercise())
    count, page = (str(query) for query in executed)
    assert "count(*)" in count.lower()
    assert "LIMIT" not in count and "OFFSET" not in count
    assert "LIMIT" in page and "OFFSET" in page
    for predicate in ("meter_readings.meter_id =", "meter_readings.verified = true"):
        assert predicate in count and predicate in page
