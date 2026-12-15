from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_user_permissions, require_permission
from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.rbac import Permission, Role, RolePermission
from app.models.user import User

roles_router = APIRouter()
permissions_router = APIRouter()


class RoleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    display_name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    permissions: list[str] = Field(default_factory=list, max_length=100)


class RolePermissionsUpdate(BaseModel):
    permissions: List[str] = Field(default_factory=list)


def _serialize_role(role: Role) -> dict:
    return {
        "id": str(role.id),
        "name": role.name,
        "display_name": role.display_name,
        "description": role.description,
        "is_system": role.is_system,
        "permissions": sorted(p.code for p in (role.permissions or [])),
    }


@roles_router.get("/")
async def list_roles(
    _: User = Depends(require_permission("roles.manage")),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(Role).order_by(Role.name.asc()))).scalars().all()
    return {"items": [_serialize_role(r) for r in rows]}


@roles_router.post("/", status_code=201)
async def create_role(
    payload: RoleCreate,
    admin: User = Depends(require_permission("roles.manage")),
    db: AsyncSession = Depends(get_db),
):
    existing = (await db.execute(select(Role).where(Role.name == payload.name))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(409, "Role already exists")
    requested = set(payload.permissions)
    permissions = []
    if requested:
        caller_grants = await get_user_permissions(admin.id, db)
        if "permissions.manage" not in caller_grants or not requested.issubset(caller_grants):
            raise HTTPException(403, "Cannot grant permissions you do not hold")
        permissions = (await db.scalars(select(Permission).where(Permission.code.in_(requested)))).all()
        if {permission.code for permission in permissions} != requested:
            raise HTTPException(400, "Unknown permission")
    role = Role(
        name=payload.name,
        display_name=payload.display_name.strip(),
        description=payload.description,
        is_system=False,
    )
    db.add(role)
    await db.flush()
    for permission in permissions:
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    db.add(
        AuditLog(
            user_id=admin.id,
            entity_type="role",
            entity_id=role.id,
            action="create",
            new_data={"name": role.name, "permissions": sorted(requested)},
        )
    )
    await db.commit()
    await db.refresh(role)
    return _serialize_role(role)


@roles_router.put("/{role_id}/permissions")
async def update_role_permissions(
    role_id: UUID,
    payload: RolePermissionsUpdate,
    admin: User = Depends(require_permission("permissions.manage")),
    db: AsyncSession = Depends(get_db),
):
    role = (await db.execute(select(Role).where(Role.id == role_id).with_for_update())).scalar_one_or_none()
    if role is None:
        raise HTTPException(404, "Role not found")

    requested = sorted(set(payload.permissions))
    perms = (await db.execute(select(Permission).where(Permission.code.in_(requested)))).scalars().all() if requested else []
    found_codes = {p.code for p in perms}
    missing = [code for code in requested if code not in found_codes]
    if missing:
        raise HTTPException(400, f"Unknown permissions: {', '.join(missing)}")

    old_codes = sorted(p.code for p in (role.permissions or []))
    caller_perms = await get_user_permissions(admin.id, db)
    added_codes = set(requested) - set(old_codes)
    if not added_codes.issubset(caller_perms):
        raise HTTPException(403, "Cannot grant permissions you do not hold")
    if role.name == "admin" and not {"roles.manage", "permissions.manage", "users.manage"}.issubset(requested):
        raise HTTPException(403, "Cannot remove core administrative permissions from admin role")
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for perm in perms:
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    db.add(
        AuditLog(
            user_id=admin.id,
            entity_type="role",
            entity_id=role.id,
            action="update_permissions",
            old_data={"permissions": old_codes},
            new_data={"permissions": requested},
        )
    )
    await db.commit()
    await db.refresh(role)
    return _serialize_role(role)


@permissions_router.get("/")
async def list_permissions(
    _: User = Depends(require_permission("permissions.manage")),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(Permission).order_by(Permission.code.asc()))).scalars().all()
    return {
        "items": [
            {"id": str(p.id), "code": p.code, "description": p.description}
            for p in rows
        ]
    }
