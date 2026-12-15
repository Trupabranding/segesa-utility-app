from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator, StringConstraints
from typing import Annotated
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.account_delivery import deliver_and_record, email_available
from app.auth.dependencies import get_current_user, get_user_permissions, require_permission
from app.auth.jwt import get_password_hash
from app.auth.local_store import LocalStore
from app.auth.sessions import redis
from app.database import get_db, AsyncSessionLocal
from app.models.account_token import AccountToken
from app.models.agent_profile import AgentProfile, AgentStatus
from app.models.audit_log import AuditLog
from app.models.rbac import Role, UserRoleAssignment
from app.models.system_settings import SystemSettings
from app.models.user import User, UserStatus
from app.schemas.system_settings import SecurityPolicy

router = APIRouter()
BUDGET = """
local attempts = redis.call('INCR', KEYS[1])
if attempts == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return attempts
"""
GENERIC = {"success": True, "message": "If eligible, instructions will be sent."}


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=255)


class InvitationRequest(RecoveryRequest):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    role: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")

    @field_validator("role")
    @classmethod
    def reject_administrator_role(cls, role):
        if role == "admin":
            raise ValueError("The administrator role cannot be assigned by invitation")
        return role


class AccountTokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr

    @field_validator("token")
    @classmethod
    def valid_token(cls, value):
        import re
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value.get_secret_value()):
            raise ValueError("Invalid account token")
        return value


class CompleteAccount(AccountTokenInput):
    new_password: SecretStr

    @field_validator("new_password")
    @classmethod
    def valid_password(cls, value):
        raw = value.get_secret_value()
        if len(raw) < 12 or len(raw.encode("utf-8")) > 72 or "\x00" in raw:
            raise ValueError("Password must have at least 12 characters and at most 72 UTF-8 bytes")
        return value


def now():
    return datetime.now(timezone.utc)


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


async def policy(db):
    row = await db.get(SystemSettings, 1)
    if row is None:
        raise HTTPException(503, "Configuration not initialized")
    return SecurityPolicy.model_validate(row.value)


async def require_feature(db, feature):
    if not email_available() or not getattr(await policy(db), feature):
        raise HTTPException(503, "Account service unavailable")


async def throttle(request, purpose, identity):
    peer = request.client.host if request.client else "unknown"
    try:
        for scope, value, maximum, window in (
            ("peer", peer, 60, 60), ("account", identity, 5, 900)
        ):
            key = f"seg:auth:{purpose}:{scope}:{digest(value)}"
            if isinstance(redis, LocalStore):
                count, _ = await redis.increment(key, window)
            else:
                count = await redis.eval(BUDGET, 1, key, window)
            if count > maximum:
                raise HTTPException(429, "Try again later", headers={"Retry-After": str(window)})
    except RedisError as exc:
        raise HTTPException(503, "Account service unavailable") from exc


async def lock_email(db, email):
    # All invitation issuance/acceptance and recovery operations serialize by address.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:email, 0))"), {"email": email})


async def matching_users(db, email):
    return (await db.execute(select(User).where(func.lower(User.email) == email)
                             .with_for_update())).scalars().all()


async def revoke_tokens(db, email, purpose, timestamp):
    await db.execute(update(AccountToken).where(AccountToken.email == email,
                    AccountToken.purpose == purpose, AccountToken.consumed_at.is_(None))
                    .values(consumed_at=timestamp))


async def issue(db, email, purpose, lifetime, **kwargs):
    token = token_urlsafe(32)
    timestamp = now()
    await revoke_tokens(db, email, purpose, timestamp)
    db.add(AccountToken(digest=digest(token), email=email, purpose=purpose,
                        expires_at=timestamp + lifetime, **kwargs))
    return token


async def send_recovery(email):
    # Identical HTTP response for every address; no lookup or SMTP in response path.
    async with AsyncSessionLocal() as db:
        try:
            await require_feature(db, "password_recovery")
            await lock_email(db, email)
            users = await matching_users(db, email)
            if len(users) != 1:
                return
            user = users[0]
            if user.status != UserStatus.ACTIVE or user.email_verified_at is None:
                return
            settings = await policy(db)
            token = await issue(db, email, "recovery",
                                timedelta(minutes=settings.password_reset_expiry_minutes),
                                user_id=user.id, credential_version=user.credential_version)
            await db.commit()
            await deliver_and_record(digest(token), user.email, "recovery", token)
        except Exception:
            await db.rollback()
            # Do not log email, tokens, password data or SQL arguments.
            import logging
            logging.getLogger(__name__).warning("Recovery processing failed")


@router.post("/recovery/request", status_code=202)
async def recovery_request(payload: RecoveryRequest, request: Request, response: Response,
                           background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    no_store(response)
    await require_feature(db, "password_recovery")
    email = str(payload.email).lower()
    await throttle(request, "recovery-request", email)
    background.add_task(send_recovery, email)
    return GENERIC


def invitation_grants(issuer: User, permissions: set[str]) -> set[str]:
    return permissions | ({"readings.submit"} if "admin" in issuer.role_names else set())


def can_invite_role(role: Role, grants: set[str]) -> bool:
    return role.name != "admin" and {permission.code for permission in role.permissions}.issubset(grants)


async def validate_invitation_role(db, issuer, name):
    role = await db.scalar(select(Role).where(Role.name == name).with_for_update())
    if role is None:
        raise HTTPException(404, "Role not found")
    grants = invitation_grants(issuer, await get_user_permissions(issuer.id, db))
    if not can_invite_role(role, grants):
        raise HTTPException(403, "This role cannot be assigned by invitation")
    return role


@router.get("/invitations/roles")
async def list_invitation_roles(response: Response, issuer: User = Depends(require_permission("users.invite")),
                                db: AsyncSession = Depends(get_db)):
    no_store(response)
    await require_feature(db, "staff_invitations")
    grants = invitation_grants(issuer, await get_user_permissions(issuer.id, db))
    roles = (await db.scalars(select(Role).order_by(Role.display_name, Role.name))).all()
    return {"items": [{"name": role.name, "display_name": role.display_name}
                      for role in roles if can_invite_role(role, grants)]}


@router.post("/invitations", status_code=202)
async def invite(payload: InvitationRequest, request: Request, response: Response,
                 background: BackgroundTasks, admin: User = Depends(require_permission("users.invite")),
                 db: AsyncSession = Depends(get_db)):
    no_store(response)
    await require_feature(db, "staff_invitations")
    email = str(payload.email).lower()
    await throttle(request, "invitation", str(admin.id))
    await lock_email(db, email)
    if await matching_users(db, email):
        raise HTTPException(409, "Account already exists")
    await validate_invitation_role(db, admin, payload.role)
    settings = await policy(db)
    token = await issue(db, email, "invitation", timedelta(hours=settings.invitation_expiry_hours),
                        name=payload.name.strip(), role=payload.role, issued_by=admin.id)
    db.add(AuditLog(user_id=admin.id, entity_type="account_invitation", action="issue",
                    new_data={"role": payload.role}))
    await db.commit()
    background.add_task(deliver_and_record, digest(token), email, "invitation", token)
    return {"success": True, "message": "Invitation accepted for delivery"}


def invalid():
    return HTTPException(400, "Invalid or expired account token")


async def consume(payload, request, response, db, purpose):
    no_store(response)
    await require_feature(db, "password_recovery" if purpose == "recovery" else "staff_invitations")
    token_digest = digest(payload.token.get_secret_value())
    await throttle(request, purpose + "-confirm", token_digest)
    initial = await db.get(AccountToken, token_digest)
    if initial is None or initial.purpose != purpose:
        raise invalid()
    await lock_email(db, initial.email)
    users = await matching_users(db, initial.email)
    token = (await db.execute(select(AccountToken).where(AccountToken.digest == token_digest)
                              .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    timestamp = now()
    if token is None or token.purpose != purpose or token.consumed_at is not None or token.expires_at <= timestamp:
        raise invalid()
    if purpose == "recovery":
        if len(users) != 1:
            raise invalid()
        user = users[0]
        if (user.id != token.user_id or user.status != UserStatus.ACTIVE
                or user.email_verified_at is None or user.credential_version != token.credential_version):
            raise invalid()
    else:
        if users or not token.role or not token.name:
            raise invalid()
        issuer = await db.get(User, token.issued_by)
        if issuer is None or issuer.status != UserStatus.ACTIVE:
            raise invalid()
        issuer_perms = await get_user_permissions(issuer.id, db)
        if "users.invite" not in issuer_perms:
            raise invalid()
        role_row = await db.scalar(select(Role).where(Role.name == token.role).with_for_update())
        if role_row is None or not can_invite_role(role_row, invitation_grants(issuer, issuer_perms)):
            raise invalid()
        user = User(email=token.email, name=token.name,
                    status=UserStatus.ACTIVE, email_verified_at=timestamp, credential_version=0)
        db.add(user)
    user.password_hash = await run_in_threadpool(get_password_hash, payload.new_password.get_secret_value())
    user.credential_version += 1
    token.consumed_at = timestamp
    try:
        await db.flush()
        if purpose == "invitation":
            db.add(UserRoleAssignment(user_id=user.id, role_id=role_row.id))
            if token.role == "agent" or any(p.code == "readings.submit" for p in role_row.permissions):
                db.add(AgentProfile(user_id=user.id, status=AgentStatus.OFFLINE))
        db.add(AuditLog(user_id=user.id, entity_type="user", entity_id=user.id,
                        action="password_reset" if purpose == "recovery" else "invitation_accept"))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise invalid() from exc
    return {"success": True, "message": "Account credentials updated"}


@router.post("/recovery/confirm")
async def recovery_confirm(payload: CompleteAccount, request: Request, response: Response,
                           db: AsyncSession = Depends(get_db)):
    return await consume(payload, request, response, db, "recovery")


@router.post("/invitations/accept")
async def accept_invitation(payload: CompleteAccount, request: Request, response: Response,
                            db: AsyncSession = Depends(get_db)):
    return await consume(payload, request, response, db, "invitation")


@router.get("/capabilities")
async def capabilities(response: Response, db: AsyncSession = Depends(get_db)):
    no_store(response)
    current = await policy(db)
    available = email_available()
    return {"email_verification": available,
            "password_recovery": available and current.password_recovery,
            "staff_invitations": available and current.staff_invitations,
            "sso": False, "mfa": False, "public_registration": False}


@router.get("/sso/providers")
async def sso_providers(response: Response):
    """No providers are advertised until validated OIDC is implemented."""
    no_store(response)
    return {"providers": []}


@router.get("/email/verification/status")
async def verification_status(response: Response, user: User = Depends(get_current_user)):
    no_store(response)
    return {"verified": user.email_verified_at is not None}


@router.post("/email/verification/request", status_code=202)
async def verification_request(request: Request, response: Response,
                               background: BackgroundTasks,
                               user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    no_store(response)
    if not email_available():
        raise HTTPException(503, "Account service unavailable")
    email = user.email.lower()
    await throttle(request, "email-verification", str(user.id))
    await lock_email(db, email)
    users = await matching_users(db, email)
    if len(users) != 1 or users[0].id != user.id or users[0].status != UserStatus.ACTIVE:
        raise HTTPException(409, "Account verification unavailable")
    account = users[0]
    if account.email_verified_at is not None:
        return GENERIC
    token = await issue(db, email, "verification", timedelta(minutes=30),
                        user_id=account.id, credential_version=account.credential_version)
    recipient = account.email
    await db.commit()
    background.add_task(deliver_and_record, digest(token), recipient, "verification", token)
    return GENERIC


@router.post("/email/verification/confirm")
async def verification_confirm(payload: AccountTokenInput, request: Request,
                               response: Response, user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    no_store(response)
    token_digest = digest(payload.token.get_secret_value())
    await throttle(request, "email-verification-confirm", str(user.id))
    email = user.email.lower()
    await lock_email(db, email)
    users = await matching_users(db, email)
    token = (await db.execute(select(AccountToken).where(AccountToken.digest == token_digest)
                              .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    timestamp = now()
    if (len(users) != 1 or users[0].id != user.id or token is None
            or token.purpose != "verification" or token.user_id != user.id
            or token.email != email or token.consumed_at is not None
            or token.expires_at <= timestamp or users[0].status != UserStatus.ACTIVE
            or users[0].credential_version != token.credential_version):
        raise invalid()
    users[0].email_verified_at = timestamp
    token.consumed_at = timestamp
    db.add(AuditLog(user_id=user.id, entity_type="user", entity_id=user.id,
                    action="email_verified"))
    await db.commit()
    return {"verified": True}


@router.post("/invitations/resend", status_code=202)
async def resend_invitation(payload: RecoveryRequest, request: Request, response: Response,
                            background: BackgroundTasks, admin: User = Depends(require_permission("users.invite")),
                            db: AsyncSession = Depends(get_db)):
    no_store(response)
    await require_feature(db, "staff_invitations")
    email = str(payload.email).lower()
    await throttle(request, "invitation", str(admin.id))
    await lock_email(db, email)
    if await matching_users(db, email):
        raise HTTPException(409, "Account already exists")
    previous = (await db.execute(select(AccountToken).where(
        AccountToken.email == email, AccountToken.purpose == "invitation",
        AccountToken.consumed_at.is_(None), AccountToken.expires_at > now()
    ).order_by(AccountToken.created_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
    if previous is None or not previous.role:
        raise HTTPException(404, "Pending invitation not found")
    await validate_invitation_role(db, admin, previous.role)
    settings = await policy(db)
    token = await issue(db, email, "invitation", timedelta(hours=settings.invitation_expiry_hours),
                        name=previous.name, role=previous.role, issued_by=admin.id)
    db.add(AuditLog(user_id=admin.id, entity_type="account_invitation", action="resend"))
    await db.commit()
    background.add_task(deliver_and_record, digest(token), email, "invitation", token)
    return {"success": True, "message": "Invitation accepted for delivery"}


@router.post("/invitations/revoke")
async def revoke_invitation(payload: RecoveryRequest, request: Request, response: Response,
                            admin: User = Depends(require_permission("users.invite")), db: AsyncSession = Depends(get_db)):
    no_store(response)
    email = str(payload.email).lower()
    await throttle(request, "invitation-revoke", str(admin.id))
    await lock_email(db, email)
    await revoke_tokens(db, email, "invitation", now())
    db.add(AuditLog(user_id=admin.id, entity_type="account_invitation", action="revoke"))
    await db.commit()
    return {"success": True, "message": "Pending invitations revoked"}


async def cleanup_expired_tokens(
    db: AsyncSession,
    retention_days: int = 7,
    current_time: datetime | None = None,
) -> int:
    """Delete expired account tokens past the configured retention window."""
    cutoff = (current_time or now()) - timedelta(days=retention_days)
    result = await db.execute(delete(AccountToken).where(AccountToken.expires_at <= cutoff))
    return result.rowcount or 0


@router.post("/tokens/cleanup")
async def cleanup_tokens(
    request: Request,
    response: Response,
    retention_days: int = Query(default=7, ge=0, le=365),
    admin: User = Depends(require_permission("users.invite")),
    db: AsyncSession = Depends(get_db),
):
    no_store(response)
    await throttle(request, "token-cleanup", str(admin.id))
    deleted = await cleanup_expired_tokens(db, retention_days=retention_days)
    db.add(AuditLog(user_id=admin.id, entity_type="account_token", action="cleanup",
                    new_data={"deleted": deleted, "retention_days": retention_days}))
    await db.commit()
    return {"deleted": deleted}
