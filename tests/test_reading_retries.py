import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("same_agent", [True, False])
async def test_existing_reading_id_is_scoped_to_its_inspector(monkeypatch, same_agent):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-reading-retries")
    readings = importlib.import_module("app.api.v1.endpoints.readings")
    meter, agent, reading_id = uuid4(), uuid4(), uuid4()
    existing = SimpleNamespace(meter_id=meter, agent_profile_id=agent if same_agent else uuid4())
    db = SimpleNamespace(get=AsyncMock(return_value=existing))
    monkeypatch.setattr(readings, "reading_response", lambda row, message: row)

    if same_agent:
        assert await readings.replay_reading(db, reading_id, meter, agent) is existing
    else:
        with pytest.raises(readings.HTTPException) as exc:
            await readings.replay_reading(db, reading_id, meter, agent)
        assert exc.value.status_code == 409
