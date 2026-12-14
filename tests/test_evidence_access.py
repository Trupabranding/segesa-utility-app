import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_inspector_cannot_fetch_another_upload(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-evidence-only")
    files = importlib.import_module("app.api.v1.endpoints.files")
    monkeypatch.setattr(files, "get_user_permissions", AsyncMock(return_value={"readings.submit"}))
    user = SimpleNamespace(id=uuid4())
    db = AsyncMock()
    with pytest.raises(HTTPException) as exc:
        await files.get_file(f"{uuid4().hex}-{uuid4()}.jpg", user, db)
    assert exc.value.status_code == 404
    db.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_attached_evidence_cannot_be_deleted(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-evidence-only")
    files = importlib.import_module("app.api.v1.endpoints.files")
    db = AsyncMock()
    db.scalar.return_value = uuid4()
    with pytest.raises(HTTPException) as exc:
        await files.delete_file("evidence.jpg", object(), db)
    assert exc.value.status_code == 409
    assert "pg_advisory_xact_lock" in str(db.execute.await_args.args[0])
