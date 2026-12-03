"""Store personal links and customer reading evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0002_self_reading_intake"
down_revision = "0001_postgis_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "self_reading_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("meter_id", sa.Uuid(), sa.ForeignKey("meters.id"), nullable=False),
        sa.Column("account_ref", sa.String(100), nullable=False),
        sa.Column("cycle_ref", sa.String(100), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False, unique=True),
        sa.Column("opens_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("issued_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("account_ref", "cycle_ref", "meter_id", name="uq_self_reading_link_scope"),
        sa.CheckConstraint("opens_at < closes_at", name="ck_self_reading_window"),
    )
    op.create_table(
        "self_readings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("link_id", sa.Uuid(), sa.ForeignKey("self_reading_links.id"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("reading", sa.Numeric(16, 4), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("accuracy", sa.Float(), nullable=False),
        sa.Column("photo_filename", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("review_reason", sa.String(500)),
        sa.UniqueConstraint("link_id", "submission_id", name="uq_self_reading_submission"),
    )
    op.create_index("ix_self_reading_review_queue", "self_readings", ["status", "received_at"])


def downgrade():
    op.drop_index("ix_self_reading_review_queue", table_name="self_readings")
    op.drop_table("self_readings")
    op.drop_table("self_reading_links")
