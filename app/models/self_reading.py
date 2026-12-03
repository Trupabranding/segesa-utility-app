from sqlalchemy import (
    CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Numeric,
    String, UniqueConstraint, Uuid,
)

from app.database import Base


class SelfReadingLink(Base):
    __tablename__ = "self_reading_links"
    __table_args__ = (
        UniqueConstraint("account_ref", "cycle_ref", "meter_id", name="uq_self_reading_link_scope"),
        CheckConstraint("opens_at < closes_at", name="ck_self_reading_window"),
    )

    id = Column(Uuid, primary_key=True)
    meter_id = Column(Uuid, ForeignKey("meters.id"), nullable=False)
    account_ref = Column(String(100), nullable=False)
    cycle_ref = Column(String(100), nullable=False)
    token_digest = Column(String(64), nullable=False, unique=True)
    opens_at = Column(DateTime(timezone=True), nullable=False)
    closes_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))
    issued_by = Column(Uuid, ForeignKey("users.id"), nullable=False)


class SelfReading(Base):
    __tablename__ = "self_readings"
    __table_args__ = (
        UniqueConstraint("link_id", "submission_id", name="uq_self_reading_submission"),
        Index("ix_self_reading_review_queue", "status", "received_at"),
    )

    id = Column(Uuid, primary_key=True)
    link_id = Column(Uuid, ForeignKey("self_reading_links.id"), nullable=False)
    submission_id = Column(Uuid, nullable=False)
    reading = Column(Numeric(16, 4), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    accuracy = Column(Float, nullable=False)
    photo_filename = Column(String(128), nullable=False)
    status = Column(String(24), nullable=False)
    received_at = Column(DateTime(timezone=True), nullable=False)
    reviewed_at = Column(DateTime(timezone=True))
    reviewed_by = Column(Uuid, ForeignKey("users.id"))
    review_reason = Column(String(500))
