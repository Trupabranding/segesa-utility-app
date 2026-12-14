import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql


@pytest.fixture
def assignments(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-assignments-only")
    return importlib.import_module("app.api.v1.endpoints.assignments")


@pytest.mark.asyncio
async def test_bulk_rejects_over_capacity_without_writes(assignments, monkeypatch):
    ids = [uuid4(), uuid4()]
    agent = SimpleNamespace(id=uuid4(), current_load=1, max_load=2)
    db = SimpleNamespace(
        scalars=AsyncMock(side_effect=[ids, [], SimpleNamespace(all=lambda: [agent])]),
        add=Mock(), commit=AsyncMock(),
    )
    monkeypatch.setattr(assignments, "active_loads", AsyncMock(return_value={agent.id: 2}))
    request = assignments.BulkAssignmentRequest(meter_ids=ids, agent_id=agent.id)
    with pytest.raises(HTTPException) as exc:
        await assignments.bulk_assign(request, object(), db)
    assert exc.value.status_code == 409
    assert agent.current_load == 1
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
    for call in (db.scalars.await_args_list[0], db.scalars.await_args_list[2]):
        assert "FOR UPDATE" in str(call.args[0].compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_completion_only_releases_capacity_once(assignments):
    status = assignments.AssignmentStatus
    agent = SimpleNamespace(id=uuid4(), current_load=2)
    assignment = SimpleNamespace(agent_profile_id=agent.id, status=status.IN_PROGRESS)
    db = SimpleNamespace(scalar=AsyncMock(return_value=agent))
    await assignments.change_status(db, assignment, status.COMPLETED)
    completed_at = assignment.completed_at
    await assignments.change_status(db, assignment, status.COMPLETED)
    assert assignment.completed_at is completed_at
    with pytest.raises(HTTPException) as exc:
        await assignments.change_status(db, assignment, status.IN_PROGRESS)
    assert exc.value.status_code == 409
