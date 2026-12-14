import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql


@pytest.mark.asyncio
@pytest.mark.parametrize("updated, exists, error", [(True, True, None), (False, True, 409), (False, False, 404)])
async def test_approval_only_commits_if_pending(monkeypatch, updated, exists, error):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-approval-only")
    approvals = importlib.import_module("app.api.v1.endpoints.approvals")
    request_id = uuid4()
    reviewer = SimpleNamespace(id=uuid4())
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: SimpleNamespace(meter_data={}) if updated else None)
    db.scalar.return_value = request_id if exists else None

    if error is None:
        await approvals.approve_request(request_id, "reviewed", reviewer, db)
        db.commit.assert_awaited_once()
    else:
        with pytest.raises(HTTPException) as response:
            await approvals.reject_request(request_id, "reviewed", reviewer, db)
        assert response.value.status_code == error
        db.commit.assert_not_awaited()

    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "WHERE meter_approval_requests.id =" in str(statement)
    assert "AND meter_approval_requests.status =" in str(statement)
    assert "RETURNING meter_approval_requests.id" in str(statement)
    assert approvals.ApprovalStatus.PENDING in statement.params.values()


@pytest.mark.asyncio
@pytest.mark.parametrize("matches", [True, False])
async def test_reading_approval_commits_only_matching_live_change(monkeypatch, matches):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-approval-only")
    approvals = importlib.import_module("app.api.v1.endpoints.approvals")
    reading_id = uuid4()
    request = SimpleNamespace(
        meter_data={"request_type": "reading_verification", "reading_id": str(reading_id)},
        meter_id=uuid4(), agent_profile_id=uuid4(),
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: request)
    db.scalar.return_value = reading_id if matches else None
    args = (uuid4(), "reviewed", SimpleNamespace(id=uuid4()), db)
    if matches:
        await approvals.approve_request(*args)
        db.commit.assert_awaited_once()
    else:
        with pytest.raises(HTTPException) as exc:
            await approvals.approve_request(*args)
        assert exc.value.status_code == 422
        db.commit.assert_not_awaited()
    statement = db.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
    assert {reading_id, request.meter_id, request.agent_profile_id} <= set(statement.params.values())
