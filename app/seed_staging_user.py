"""Run manually in the staging API container, never at application startup."""
import asyncio
import os
from getpass import getpass

from sqlalchemy import select
from pydantic import EmailStr, TypeAdapter

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.auth.jwt import get_password_hash, verify_password
from app.models.rbac import Role, UserRoleAssignment
from app.models.user import User, UserStatus


async def seed(email: str, password: str) -> None:
    if (settings.jwt_issuer, settings.jwt_audience) != (
        "segesa-meter-api-staging", "segesa-meter-clients-staging"
    ) or os.environ.get("CONFIRM_STAGING_SEED") != "yes":
        raise SystemExit("Refusing to seed outside explicitly confirmed staging")
    email = str(TypeAdapter(EmailStr).validate_python(email))
    if not 8 <= len(password) or len(password.encode("utf-8")) > 72:
        raise SystemExit("Password must be at least 8 characters and at most 72 UTF-8 bytes")
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing:
            if ("admin" in existing.role_names and existing.status == UserStatus.ACTIVE
                    and verify_password(password, existing.password_hash)):
                print("Staging administrator already exists; no changes made.")
                return
            raise SystemExit("Account already exists with different credentials or access; no changes made.")
        admin_role = (await db.execute(select(Role).where(Role.name == "admin"))).scalar_one()
        user = User(email=email, name="Staging Administrator",
                    password_hash=get_password_hash(password),
                    status=UserStatus.ACTIVE)
        db.add(user)
        await db.flush()
        db.add(UserRoleAssignment(user_id=user.id, role_id=admin_role.id))
        await db.commit()
        print("Staging administrator created.")


async def main() -> None:
    try:
        if (settings.jwt_issuer, settings.jwt_audience) != (
            "segesa-meter-api-staging", "segesa-meter-clients-staging"
        ) or os.environ.get("CONFIRM_STAGING_SEED") != "yes":
            raise SystemExit("Refusing to seed outside explicitly confirmed staging")
        email = os.environ.get("SEED_USER_EMAIL") or input("Staging administrator email: ")
        password = os.environ.get("SEED_USER_PASSWORD") or getpass("Staging password: ")
        await seed(email, password)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
