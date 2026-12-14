from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.dependencies import require_permission
from app.auth.account_delivery import email_available
from app.database import get_db
from app.models.user import User
from app.models.audit_log import AuditLog
from app.models.system_settings import SystemSettings
from app.schemas.system_settings import SecurityPolicy, SettingsUpdate

router = APIRouter(dependencies=[Depends(require_permission("configurations.manage"))])


def snapshot(row):
    return {"version": row.version, "policy": SecurityPolicy.model_validate(row.value).model_dump(),
            "capabilities": {"password_recovery": email_available(), "staff_invitations": email_available(), "sso": False, "mfa": False},
            "public_registration": False}


@router.get("")
async def read_settings(response: Response, db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    row = await db.get(SystemSettings, 1)
    if row is None:
        raise HTTPException(503, "Configuration not initialized")
    return snapshot(row)


@router.put("")
async def update_settings(payload: SettingsUpdate, response: Response,
                          user: User = Depends(require_permission("configurations.manage")), db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    row = (await db.execute(select(SystemSettings).where(SystemSettings.id == 1).with_for_update())).scalar_one_or_none()
    if row is None:
        raise HTTPException(503, "Configuration not initialized")
    if row.version != payload.version:
        raise HTTPException(409, "Configuration changed; reload before saving")
    old = SecurityPolicy.model_validate(row.value).model_dump()
    new = payload.policy.model_dump()
    if (payload.policy.password_recovery or payload.policy.staff_invitations) and not email_available():
        raise HTTPException(422, "Account email delivery is not configured")
    if old != new:
        row.value = new
        row.version += 1
        row.updated_by = user.id
        db.add(AuditLog(user_id=user.id, entity_type="system_settings", action="update", old_data=old, new_data=new))
        await db.commit()
        await db.refresh(row)
    return snapshot(row)
