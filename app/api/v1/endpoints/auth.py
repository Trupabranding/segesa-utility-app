from fastapi import APIRouter, Depends, HTTPException, Response, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, text
from datetime import datetime
from hashlib import sha256
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from app.database import get_db
from app.auth.jwt import verify_password, get_password_hash, create_access_token, create_refresh_token, verify_refresh_token
from app.auth.dependencies import get_current_user, get_user_permissions, require_permission, get_access_claims
from app.auth.local_store import LocalStore
from app.auth.sessions import create_session, rotate_session, revoke_session, redis
from app.config import settings
from app.models.rbac import Role, UserRoleAssignment
from app.models.user import User, UserStatus
from app.schemas.user import UserLogin, UserCreate, Token, UserResponse, RefreshRequest, TokenData
from app.schemas.common import ResponseModel

router = APIRouter()

# Atomic fixed-window attempt budgets. Fail closed if Redis is unavailable.
LOGIN_LIMIT = """
local attempts = redis.call('INCR', KEYS[1])
if attempts == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {attempts, redis.call('TTL', KEYS[1])}
"""

async def limit_login(request: Request, email: str) -> None:
    peer = request.client.host if request.client else "unknown"
    # Per-account protection remains effective behind a shared proxy.
    for scope, value, maximum, window in (
        ("peer", peer, 300, 60),
        ("account", email.casefold(), 5, 900),
    ):
        digest = sha256(value.encode()).hexdigest()
        try:
            budget_key = f"seg:auth:login:{scope}:{digest}"
            if isinstance(redis, LocalStore):
                attempts, remaining = await redis.increment(budget_key, window)
            else:
                attempts, remaining = await redis.eval(LOGIN_LIMIT, 1, budget_key, window)
        except RedisError as exc:
            raise HTTPException(status_code=503, detail="Session service unavailable") from exc
        if attempts > maximum:
            raise HTTPException(status_code=429, detail="Too many login attempts",
                                headers={"Retry-After": str(max(1, remaining))})



@router.post("/login", response_model=ResponseModel[Token])
async def login(
    user_credentials: UserLogin,
    response: Response,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Authenticate user and return access/refresh tokens."""
    await limit_login(request, user_credentials.email)
    # Find user by email
    result = await db.execute(select(User).where(User.email == user_credentials.email).with_for_update())
    user = result.scalar_one_or_none()
    
    if not user or not await run_in_threadpool(verify_password, user_credentials.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )
    
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is not active"
        )
    
    # Update last login
    user.last_login = datetime.utcnow()
    await db.commit()
    
    # Create tokens
    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "cv": user.credential_version
    }
    
    session_id, refresh_id = await create_session()
    token_data["sid"] = session_id
    access_token = create_access_token(token_data)
    refresh_token = create_refresh_token({**token_data, "jti": refresh_id})
    response.headers["Cache-Control"] = "no-store"
    
    return ResponseModel(
        data=Token(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.access_token_expire_minutes * 60
        ),
        message="Login successful"
    )


@router.post("/register", response_model=ResponseModel[UserResponse])
async def register(
    user_data: UserCreate,
    current_user: User = Depends(require_permission("users.invite")),
    db: AsyncSession = Depends(get_db)
):
    """Provision a staff account (admin only; no public signup)."""
    if user_data.role == "admin":
        raise HTTPException(status_code=403, detail="Administrator accounts require controlled provisioning")
    role_row = (await db.execute(select(Role).where(Role.name == user_data.role))).scalar_one_or_none()
    if role_row is None:
        raise HTTPException(status_code=400, detail="Unknown role")
    # Share the invitation email lock to prevent case-variant duplicate provisioning.
    email = str(user_data.email).lower()
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:email, 0))"), {"email": email})
    result = await db.execute(select(User).where(func.lower(User.email) == email))
    existing_user = result.scalars().first()
    
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # Create new user
    hashed_password = get_password_hash(user_data.password)
    new_user = User(
        email=email,
        password_hash=hashed_password,
        name=user_data.name,
        phone=user_data.phone,
        department=user_data.department,
        region=user_data.region
    )
    
    db.add(new_user)
    await db.flush()
    db.add(UserRoleAssignment(user_id=new_user.id, role_id=role_row.id))
    await db.commit()
    await db.refresh(new_user)
    perms = sorted(await get_user_permissions(new_user.id, db))
    
    return ResponseModel(
        data=UserResponse(
            id=new_user.id,
            email=new_user.email,
            name=new_user.name,
            role=new_user.primary_role,
            roles=new_user.role_names,
            status=new_user.status,
            phone=new_user.phone,
            department=new_user.department,
            region=new_user.region,
            permissions=perms,
            created_at=new_user.created_at,
            updated_at=new_user.updated_at,
            last_login=new_user.last_login
        ),
        message="User registered successfully"
    )


@router.post("/refresh", response_model=ResponseModel[Token])
async def refresh_token(
    request: RefreshRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    """Refresh access token using refresh token."""
    token_data = verify_refresh_token(request.refresh_token)
    
    if not token_data or not token_data.session_id or not token_data.refresh_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token"
        )
    
    # Get user from database
    result = await db.execute(select(User).where(User.id == token_data.user_id))
    user = result.scalar_one_or_none()
    
    if not user or user.status != UserStatus.ACTIVE or user.credential_version != token_data.credential_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive"
        )
    
    # Create new tokens
    token_data_dict = {
        "sub": str(user.id),
        "email": user.email,
        "cv": user.credential_version
    }
    
    replacement = await rotate_session(token_data.session_id, token_data.refresh_id)
    token_data_dict["sid"] = token_data.session_id
    new_access_token = create_access_token(token_data_dict)
    new_refresh_token = create_refresh_token({**token_data_dict, "jti": replacement})
    response.headers["Cache-Control"] = "no-store"
    
    return ResponseModel(
        data=Token(
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            expires_in=settings.access_token_expire_minutes * 60
        ),
        message="Token refreshed successfully"
    )


@router.post("/logout", response_model=ResponseModel)
async def logout(claims: TokenData = Depends(get_access_claims)):
    await revoke_session(claims.session_id)
    return ResponseModel(message="Logout successful")


@router.get("/me", response_model=ResponseModel[UserResponse])
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user information."""
    perms = sorted(await get_user_permissions(current_user.id, db))
    return ResponseModel(
        data=UserResponse(
            id=current_user.id,
            email=current_user.email,
            name=current_user.name,
            role=current_user.primary_role,
            roles=current_user.role_names,
            status=current_user.status,
            phone=current_user.phone,
            department=current_user.department,
            region=current_user.region,
            permissions=perms,
            created_at=current_user.created_at,
            updated_at=current_user.updated_at,
            last_login=current_user.last_login
        )
    )
