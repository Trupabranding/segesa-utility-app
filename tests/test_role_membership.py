import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException


def load_module(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-for-role-membership-fixtures")
    return importlib.import_module("app.api.v1.endpoints.users")


def test_add_role_preserves_existing_roles_and_audits(monkeypatch):
    module = load_module(monkeypatch)
    actor = SimpleNamespace(id=uuid4(), role_names=[])
    target = SimpleNamespace(id=uuid4(), role_names=["existing"], credential_version=3)
    role = SimpleNamespace(id=uuid4(), name="reviewer", permissions=[SimpleNamespace(code="readings.review")])
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[target, role]), add=Mock(), commit=AsyncMock())
    monkeypatch.setattr(module, "get_user_permissions", AsyncMock(return_value={"readings.review"}))
    asyncio.run(module.add_user_role(target.id, role.id, actor, db))
    membership, event = [call.args[0] for call in db.add.call_args_list]
    assert membership.user_id == target.id and membership.role_id == role.id
    assert event.old_data == {"roles": ["existing"]}
    assert event.new_data == {"roles": ["existing", "reviewer"]}
    assert target.credential_version == 4
    db.commit.assert_awaited_once()


def test_add_role_rejects_permissions_caller_does_not_hold(monkeypatch):
    module = load_module(monkeypatch)
    actor = SimpleNamespace(id=uuid4(), role_names=[])
    target = SimpleNamespace(id=uuid4(), role_names=[], credential_version=0)
    role = SimpleNamespace(id=uuid4(), name="custom", permissions=[SimpleNamespace(code="roles.manage")])
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[target, role]), add=Mock(), commit=AsyncMock())
    monkeypatch.setattr(module, "get_user_permissions", AsyncMock(return_value={"users.manage"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(module.add_user_role(target.id, role.id, actor, db))
    assert exc.value.status_code == 403
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
