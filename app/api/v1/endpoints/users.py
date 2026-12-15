from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, func, select, or_
from typing import Optional
from uuid import UUID
from starlette.concurrency import run_in_threadpool
from app.database import get_db
from app.auth.dependencies import get_current_user, get_user_permissions, require_permission
from app.auth.jwt import get_password_hash, verify_password
from app.models.agent_profile import AgentProfile
from app.models.audit_log import AuditLog
from app.models.rbac import Role, UserRoleAssignment
from app.models.user import User, UserStatus
from app.schemas.user import UserCreate, UserUpdate, UserResponse, UserListResponse, PasswordChange
from app.schemas.common import ResponseModel, PaginationParams, PaginationResponse

router = APIRouter()


@router.get("/", response_model=ResponseModel[PaginationResponse[UserListResponse]])
async def get_users(
    pagination: PaginationParams = Depends(),
    search: Optional[str] = Query(None, description="Search by name or email"),
    role: Optional[str] = Query(None, description="Filter by role"),
    status_filter: Optional[UserStatus] = Query(None, alias="status", description="Filter by status"),
    current_user: User = Depends(require_permission("users.view")),
    db: AsyncSession = Depends(get_db)
):
    """Get paginated list of users with optional filtering."""
    query = select(User)
    
    # Apply filters
    if search:
        query = query.where(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%")
            )
        )
    
    if role:
        query = (
            query.join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .where(Role.name == role)
        )
    
    if status_filter:
        query = query.where(User.status == status_filter)
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()
    
    # Apply pagination
    query = query.order_by(User.name, User.id).offset((pagination.page - 1) * pagination.limit).limit(pagination.limit)
    
    result = await db.execute(query)
    users = result.scalars().all()
    
    # Calculate pagination info
    pages = (total + pagination.limit - 1) // pagination.limit
    has_next = pagination.page < pages
    has_prev = pagination.page > 1
    
    return ResponseModel(
        data=PaginationResponse(
            items=[
                UserListResponse(
                    id=user.id,
                    email=user.email,
                    name=user.name,
                    role=user.primary_role,
                    roles=user.role_names,
                    status=user.status,
                    department=user.department,
                    region=user.region,
                    created_at=user.created_at
                ) for user in users
            ],
            total=total,
            page=pagination.page,
            limit=pagination.limit,
            pages=pages,
            has_next=has_next,
            has_prev=has_prev
        )
    )


@router.get("/{user_id}", response_model=ResponseModel[UserResponse])
async def get_user(
    user_id: UUID,
    current_user: User = Depends(require_permission("users.view")),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific user by ID."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    perms = sorted(await get_user_permissions(user.id, db))
    return ResponseModel(
        data=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.primary_role,
            roles=user.role_names,
            status=user.status,
            phone=user.phone,
            department=user.department,
            region=user.region,
            permissions=perms,
            created_at=user.created_at,
            updated_at=user.updated_at,
            last_login=user.last_login
        )
    )


@router.put("/{user_id}", response_model=ResponseModel[UserResponse])
async def update_user(
    user_id: UUID,
    user_update: UserUpdate,
    current_user: User = Depends(require_permission("users.manage")),
    db: AsyncSession = Depends(get_db)
):
    """Update a user (admin only)."""
    result = await db.execute(select(User).where(User.id == user_id).with_for_update())
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    update_data = user_update.model_dump(exclude_unset=True)
    requested_roles = update_data.pop("roles", None)
    requested_role = update_data.pop("role", None)
    target_roles = (
        sorted(set(requested_roles))
        if requested_roles is not None
        else ([requested_role] if requested_role is not None else sorted(user.role_names))
    )
    current_roles = sorted(user.role_names)
    account_status = update_data.get("status", user.status)

    if "admin" in current_roles and (target_roles != current_roles or account_status != user.status):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access cannot be changed from staff management",
        )

    if "admin" in target_roles and "admin" not in current_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator roles cannot be assigned from staff management",
        )

    if "agent" in target_roles and "agent" not in current_roles:
        agent_result = await db.execute(select(AgentProfile.id).where(AgentProfile.user_id == user.id))
        if agent_result.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Create an inspector profile before assigning the inspector role",
            )

    if target_roles != current_roles:
        role_rows = (await db.execute(select(Role).where(Role.name.in_(target_roles)))).scalars().all() if target_roles else []
        if len(role_rows) != len(target_roles):
            raise HTTPException(status_code=400, detail="Unknown role")
        await db.execute(delete(UserRoleAssignment).where(UserRoleAssignment.user_id == user.id))
        for role_row in role_rows:
            db.add(UserRoleAssignment(user_id=user.id, role_id=role_row.id))

    if target_roles != current_roles or account_status != user.status:
        user.credential_version += 1

    for field, value in update_data.items():
        setattr(user, field, value)
    
    await db.commit()
    await db.refresh(user)
    perms = sorted(await get_user_permissions(user.id, db))
    
    return ResponseModel(
        data=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.primary_role,
            roles=user.role_names,
            status=user.status,
            phone=user.phone,
            department=user.department,
            region=user.region,
            permissions=perms,
            created_at=user.created_at,
            updated_at=user.updated_at,
            last_login=user.last_login
        ),
        message="User updated successfully"
    )


@router.put("/{user_id}/roles/{role_id}", response_model=ResponseModel)
async def add_user_role(
    user_id: UUID,
    role_id: UUID,
    current_user: User = Depends(require_permission("users.view", "users.manage", "roles.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Add one authorized role without replacing the user's other roles."""
    if current_user.id == user_id:
        raise HTTPException(403, "Cannot change your own roles")
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(404, "User not found")
    role = await db.scalar(select(Role).where(Role.id == role_id).with_for_update())
    if role is None:
        raise HTTPException(404, "Role not found")

    old_names = sorted(user.role_names)
    if role.name == "admin" or "admin" in old_names:
        raise HTTPException(403, "Administrator roles are protected")
    if role.name in old_names:
        return ResponseModel(message="Role already assigned")

    grants = {permission.code for permission in role.permissions}
    caller_permissions = await get_user_permissions(current_user.id, db)
    # Default administrators provision inspectors but do not submit readings themselves.
    grantable = caller_permissions | ({"readings.submit"} if "admin" in current_user.role_names else set())
    if not grants.issubset(grantable):
        raise HTTPException(403, "Cannot assign permissions you do not hold")
    if role.name == "agent" or "readings.submit" in grants:
        profile_id = await db.scalar(select(AgentProfile.id).where(AgentProfile.user_id == user_id))
        if profile_id is None:
            raise HTTPException(409, "Create a field profile before assigning a reading role")

    db.add(UserRoleAssignment(user_id=user_id, role_id=role_id))
    user.credential_version += 1
    db.add(AuditLog(
        user_id=current_user.id,
        entity_type="user",
        entity_id=user_id,
        action="add_role",
        old_data={"roles": old_names},
        new_data={"roles": sorted([*old_names, role.name])},
    ))
    await db.commit()
    return ResponseModel(message="Role assigned")


@router.delete("/{user_id}", response_model=ResponseModel)
async def delete_user(
    user_id: UUID,
    current_user: User = Depends(require_permission("users.manage")),
    db: AsyncSession = Depends(get_db)
):
    """Soft delete a user (admin only)."""
    if current_user.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete your own account"
        )
    
    result = await db.execute(select(User).where(User.id == user_id).with_for_update())
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    if "admin" in user.role_names:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access cannot be changed from staff management",
        )

    # Soft delete by setting status to inactive
    user.status = UserStatus.INACTIVE
    user.credential_version += 1
    await db.commit()
    
    return ResponseModel(message="User deleted successfully")


@router.post("/{user_id}/change-password", response_model=ResponseModel)
async def change_password(
    user_id: UUID,
    password_change: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Change own password; administrator-assisted recovery is separate."""
    # Check if user can change this password
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Can only change your own password"
        )
    
    result = await db.execute(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    user = result.scalar_one_or_none()
    
    if not user or user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Verify current password (only for own account)
    if current_user.id == user_id:
        if not await run_in_threadpool(verify_password, password_change.current_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect"
            )
    
    # Update password
    user.password_hash = await run_in_threadpool(get_password_hash, password_change.new_password)
    user.credential_version += 1
    await db.commit()
    
    return ResponseModel(message="Password changed successfully")
