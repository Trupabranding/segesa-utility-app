"""Focused RBAC authorization and schema tests (lightweight TDD)."""
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException
import pytest


@pytest.fixture
def rbac_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-only-for-rbac-tests-12345678")
    return True


def test_user_model_has_no_legacy_role_or_permissions_columns(rbac_env):
    from app.models.user import User
    from app.models.rbac import Permission, Role, RolePermission, UserRoleAssignment

    from app.models.agent_profile import AgentProfile

    column_names = {col.name for col in User.__table__.columns}
    assert "role" not in column_names
    assert "permissions" not in column_names
    assert Role.__tablename__ == "roles"
    assert Permission.__tablename__ == "permissions"
    assert UserRoleAssignment.__tablename__ == "user_roles"
    assert RolePermission.__tablename__ == "role_permissions"
    assert AgentProfile.__tablename__ == "agent_profiles"
    assert "current_load" not in {col.name for col in AgentProfile.__table__.columns}


def test_jwt_token_data_excludes_role_claim(rbac_env):
    from app.auth.jwt import create_access_token, verify_token

    token = create_access_token(
        data={
            "sub": str(uuid4()),
            "email": "staff@example.com",
            "sid": uuid4().hex,
            "cv": 0,
        }
    )
    data = verify_token(token, "access")
    assert data is not None
    assert not hasattr(data, "role")


@pytest.mark.asyncio
async def test_require_permission_enforces_database_permissions(rbac_env, monkeypatch):
    from app.auth import dependencies as deps

    user = SimpleNamespace(id=uuid4(), email="staff@example.com", status="active", credential_version=0)
    db = SimpleNamespace()

    monkeypatch.setattr(deps, "get_user_permissions", AsyncMock(return_value={"meters.view", "readings.submit"}))

    allowed = deps.require_permission("meters.view")
    assert await allowed(current_user=user, db=db) is user

    denied = deps.require_permission("users.invite")
    with pytest.raises(HTTPException) as exc:
        await denied(current_user=user, db=db)
    assert exc.value.status_code == 403


def test_rbac_routes_registered(rbac_env):
    main = importlib.import_module("app.main")
    paths = main.app.openapi()["paths"]
    assert "get" in paths["/api/v1/roles/"]
    assert "post" in paths["/api/v1/roles/"]
    assert "get" in paths["/api/v1/permissions/"]
    assert "put" in paths["/api/v1/roles/{role_id}/permissions"]


@pytest.mark.asyncio
async def test_rbac_blocks_privilege_escalation_and_admin_lockout(rbac_env, monkeypatch):
    from app.api.v1.endpoints import rbac

    role = SimpleNamespace(
        id=uuid4(),
        name="admin",
        display_name="Administrator",
        description="desc",
        is_system=True,
        permissions=[SimpleNamespace(code="roles.manage"), SimpleNamespace(code="permissions.manage"), SimpleNamespace(code="users.manage")],
    )
    perm_objs = [
        SimpleNamespace(id=uuid4(), code="roles.manage"),
        SimpleNamespace(id=uuid4(), code="permissions.manage"),
        SimpleNamespace(id=uuid4(), code="users.manage"),
        SimpleNamespace(id=uuid4(), code="meters.delete"),
    ]
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=[
            SimpleNamespace(scalar_one_or_none=lambda: role),
            SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: perm_objs)),
            SimpleNamespace(scalar_one_or_none=lambda: role),
            SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: perm_objs[:1])),
        ]),
        commit=AsyncMock(),
    )
    caller = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(rbac, "get_user_permissions", AsyncMock(return_value={"roles.manage", "permissions.manage", "users.manage"}))

    with pytest.raises(HTTPException) as esc:
        await rbac.update_role_permissions(
            role.id,
            rbac.RolePermissionsUpdate(permissions=["roles.manage", "permissions.manage", "users.manage", "meters.delete"]),
            caller,
            db,
        )
    assert esc.value.status_code == 403

    with pytest.raises(HTTPException) as lockout:
        await rbac.update_role_permissions(
            role.id,
            rbac.RolePermissionsUpdate(permissions=["roles.manage"]),
            caller,
            db,
        )
    assert lockout.value.status_code == 403
