from sqlalchemy import Column, String, Integer, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from app.database import Base


class AccountToken(Base):
    __tablename__ = "account_tokens"
    digest = Column(String(64), primary_key=True)
    purpose = Column(String(16), nullable=False)
    email = Column(String(255), nullable=False)
    name = Column(String(255))
    role = Column(String(16))
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    issued_by = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    credential_version = Column(Integer)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at = Column(DateTime(timezone=True))
    delivery_status = Column(String(16), nullable=False, server_default="pending")
    delivery_attempts = Column(Integer, nullable=False, server_default="0")
    last_delivery_error = Column(String(128))
    delivered_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
