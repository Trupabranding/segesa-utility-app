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
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: request_id if updated else None)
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
