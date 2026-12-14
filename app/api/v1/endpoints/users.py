from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, or_
from typing import Optional
from uuid import UUID
from starlette.concurrency import run_in_threadpool
from app.database import get_db
from app.auth.dependencies import get_current_user, require_admin, require_manager_or_admin
from app.auth.jwt import get_password_hash, verify_password
from app.models.agent import Agent
from app.models.user import User, UserRole, UserStatus
from app.schemas.user import UserCreate, UserUpdate, UserResponse, UserListResponse, PasswordChange
from app.schemas.common import ResponseModel, PaginationParams, PaginationResponse

router = APIRouter()


@router.get("/", response_model=ResponseModel[PaginationResponse[UserListResponse]])
async def get_users(
    pagination: PaginationParams = Depends(),
    search: Optional[str] = Query(None, description="Search by name or email"),
    role: Optional[UserRole] = Query(None, description="Filter by role"),
    status_filter: Optional[UserStatus] = Query(None, alias="status", description="Filter by status"),
    current_user: User = Depends(require_manager_or_admin),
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
        query = query.where(User.role == role)
    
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
                    role=user.role,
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
    current_user: User = Depends(require_manager_or_admin),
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
    
    return ResponseModel(
        data=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            status=user.status,
            phone=user.phone,
            department=user.department,
            region=user.region,
            permissions=user.permissions,
            created_at=user.created_at,
            updated_at=user.updated_at,
            last_login=user.last_login
        )
    )


@router.put("/{user_id}", response_model=ResponseModel[UserResponse])
async def update_user(
    user_id: str,
    user_update: UserUpdate,
    current_user: User = Depends(require_admin),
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
    role = update_data.get("role", user.role)
    account_status = update_data.get("status", user.status)

    if user.role == UserRole.ADMIN and (role != user.role or account_status != user.status):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access cannot be changed from staff management",
        )

    if role == UserRole.ADMIN and user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator roles cannot be assigned from staff management",
        )

    if role == UserRole.AGENT and role != user.role:
        agent_result = await db.execute(select(Agent.id).where(Agent.user_id == user.id))
        if agent_result.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Create an inspector profile before assigning the inspector role",
            )

    if role != user.role or account_status != user.status:
        user.credential_version += 1

    for field, value in update_data.items():
        setattr(user, field, value)
    
    await db.commit()
    await db.refresh(user)
    
    return ResponseModel(
        data=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            status=user.status,
            phone=user.phone,
            department=user.department,
            region=user.region,
            permissions=user.permissions,
            created_at=user.created_at,
            updated_at=user.updated_at,
            last_login=user.last_login
        ),
        message="User updated successfully"
    )


@router.delete("/{user_id}", response_model=ResponseModel)
async def delete_user(
    user_id: str,
    current_user: User = Depends(require_admin),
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
    
    if user.role == UserRole.ADMIN:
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
