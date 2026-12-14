from typing import Optional
from uuid import UUID
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import verify_access_token
from app.auth.sessions import session_exists
from app.database import get_db
from app.models.agent_profile import AgentProfile
from app.models.rbac import Permission, RolePermission, UserRoleAssignment
from app.models.user import User, UserStatus
from app.schemas.user import TokenData

security = HTTPBearer()
optional_security = HTTPBearer(auto_error=False)


async def get_access_claims(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> TokenData:
    token_data = verify_access_token(credentials.credentials)
    if token_data is None or not token_data.session_id or not await session_exists(token_data.session_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token_data


async def get_current_user(
    token_data: TokenData = Depends(get_access_claims),
    db: AsyncSession = Depends(get_db),
) -> User:
    result = await db.execute(select(User).where(User.id == token_data.user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if user.status != UserStatus.ACTIVE or user.credential_version != token_data.credential_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is not active",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_user_permissions(user_id: UUID, db: AsyncSession) -> set[str]:
    result = await db.execute(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRoleAssignment, UserRoleAssignment.role_id == RolePermission.role_id)
        .where(UserRoleAssignment.user_id == user_id)
    )
    return set(result.scalars().all())


def require_permission(*required_permissions: str):
    """Dependency enforcing that the authenticated user holds all required DB permissions."""
    async def permission_checker(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        user_perms = await get_user_permissions(current_user.id, db)
        if not all(code in user_perms for code in required_permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Missing required permission",
            )
        return current_user

    return permission_checker


def require_any_permission(*candidate_permissions: str):
    """Dependency enforcing that the authenticated user holds at least one listed permission."""
    async def permission_checker(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        user_perms = await get_user_permissions(current_user.id, db)
        if not any(code in user_perms for code in candidate_permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Missing required permission",
            )
        return current_user

    return permission_checker


async def get_current_agent(
    current_user: User = Depends(require_permission("readings.submit")),
    db: AsyncSession = Depends(get_db),
) -> AgentProfile:
    """Get the current user's operational agent profile."""
    result = await db.execute(select(AgentProfile).where(AgentProfile.user_id == current_user.id))
    agent = result.scalar_one_or_none()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent profile not found",
        )
    return agent


async def get_optional_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(optional_security),
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    if credentials is None:
        return None
    try:
        token_data = await get_access_claims(credentials)
        return await get_current_user(token_data, db)
    except HTTPException:
        return None
