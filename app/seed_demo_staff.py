"""Manually create synthetic staff accounts in an isolated SEGESA environment."""
import asyncio
import os
from getpass import getpass

from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.auth.jwt import get_password_hash
from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.agent_profile import AgentProfile, AgentStatus
from app.models.rbac import Role, UserRoleAssignment
from app.models.user import User, UserStatus

DEMO_STAFF = (
    ("admin", "DEMO Administrator", "segesa-demo-admin@example.com"),
    ("manager", "DEMO Manager", "segesa-demo-manager@example.com"),
    ("agent", "DEMO Inspector", "segesa-demo-inspector@example.com"),
)


def ensure_safe(config, environ) -> None:
    db = make_url(config.database_url).database
    if (
        config.app_env not in {"local", "staging"}
        or (config.jwt_issuer, config.jwt_audience)
        != ("segesa-meter-api-staging", "segesa-meter-clients-staging")
        or environ.get("CONFIRM_STAGING_SEED") != "yes"
        or not db
        or environ.get("CONFIRM_DEMO_DB") != db
    ):
        raise SystemExit("Refusing to seed: confirm an isolated local/staging database and staging JWT settings.")


def validate_password(password: str) -> None:
    if len(password) < 12 or len(password.encode("utf-8")) > 72 or "\x00" in password:
        raise SystemExit("Use between 12 characters and 72 UTF-8 bytes, without null characters.")


def demo_password(environ) -> str:
    password = environ.get("DEMO_STAFF_PASSWORD") or getpass("One password for new demo staff: ")
    validate_password(password)
    return password


async def seed() -> None:
    ensure_safe(settings, os.environ)
    async with AsyncSessionLocal() as db:
        existing = {}
        roles = {}
        for key, name, email in DEMO_STAFF:
            role = await db.scalar(select(Role).where(Role.name == key, Role.is_system.is_(True)))
            if role is None:
                raise SystemExit(f"Default role {key} is missing; no accounts created.")
            roles[key] = role
            user = await db.scalar(select(User).where(func.lower(User.email) == email))
            if user is not None:
                if user.email != email or user.name != name or user.status != UserStatus.ACTIVE or set(user.role_names) != {key}:
                    raise SystemExit(f"Account conflict for {email}; no accounts changed.")
                if key == "agent" and not await db.scalar(select(AgentProfile.id).where(AgentProfile.user_id == user.id)):
                    raise SystemExit(f"Missing Inspector profile for {email}; no accounts changed.")
                existing[key] = user
        missing = [(key, name, email) for key, name, email in DEMO_STAFF if key not in existing]
        pending = []
        if missing:
            password = demo_password(os.environ)
            pending = [(key, name, email, get_password_hash(password)) for key, name, email in missing]
            del password
        for key, name, email, password_hash in pending:
            user = User(name=name, email=email, password_hash=password_hash, status=UserStatus.ACTIVE)
            db.add(user)
            await db.flush()
            db.add(UserRoleAssignment(user_id=user.id, role_id=roles[key].id))
            if key == "agent":
                db.add(AgentProfile(user_id=user.id, status=AgentStatus.OFFLINE))
        if pending:
            await db.commit()
        for key, _, email in DEMO_STAFF:
            print(f"{email}: {'already present; unchanged' if key in existing else 'created'}")


async def main() -> None:
    try:
        await seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
