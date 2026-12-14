from sqlalchemy import Column, String, DateTime, Enum, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
import uuid
import enum


class UserStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    email_verified_at = Column(DateTime(timezone=True))
    credential_version = Column(Integer, nullable=False, default=0, server_default='0')
    name = Column(String(255), nullable=False)
    status = Column(Enum(UserStatus), nullable=False, default=UserStatus.ACTIVE)
    phone = Column(String(20))
    department = Column(String(100))
    region = Column(String(100))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    last_login = Column(DateTime(timezone=True))

    roles = relationship("Role", secondary="user_roles", lazy="selectin")

    @property
    def role_names(self) -> list[str]:
        return [r.name for r in (self.roles or [])]

    @property
    def primary_role(self) -> str:
        names = self.role_names
        for candidate in ("admin", "manager", "agent"):
            if candidate in names:
                return candidate
        return names[0] if names else "agent"

    def __repr__(self):
        return f"<User(id={self.id}, email='{self.email}', roles={self.role_names})>"
