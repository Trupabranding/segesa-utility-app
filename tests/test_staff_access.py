import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError


def load_staff_module(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-staff-access")
    return importlib.import_module("app.api.v1.endpoints.users")


def test_manager_cannot_manage_staff_access(monkeypatch):
    users = load_staff_module(monkeypatch)
    with pytest.raises(HTTPException) as rejected:
        users.require_admin(SimpleNamespace(role=users.UserRole.MANAGER))
    assert rejected.value.status_code == 403


def test_role_and_status_reject_explicit_null(monkeypatch):
    users = load_staff_module(monkeypatch)
    assert users.UserUpdate().model_dump(exclude_unset=True) == {}
    for field in ("role", "status"):
        with pytest.raises(ValidationError):
            users.UserUpdate(**{field: None})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("original_role", "new_access", "expected"),
    [
        ("admin", {"status": "suspended"}, 403),
        ("manager", {"role": "admin"}, 403),
        ("manager", {"role": "agent"}, 409),
    ],
)
async def test_restricted_access_changes_never_commit(
    monkeypatch, original_role, new_access, expected
):
    users = load_staff_module(monkeypatch)
    user = SimpleNamespace(
        id=uuid4(), role=users.UserRole(original_role), status=users.UserStatus.ACTIVE
    )
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=[
            SimpleNamespace(scalar_one_or_none=lambda: user),
            SimpleNamespace(scalar_one_or_none=lambda: None),
        ]),
        commit=AsyncMock(),
    )
    with pytest.raises(HTTPException) as rejected:
        await users.update_user(
            str(user.id),
            users.UserUpdate(**new_access),
            SimpleNamespace(role=users.UserRole.ADMIN),
            db,
        )
    assert rejected.value.status_code == expected
    db.commit.assert_not_awaited()
