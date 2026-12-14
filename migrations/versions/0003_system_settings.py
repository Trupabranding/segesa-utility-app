"""Add typed system policy singleton."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0003_system_settings"
down_revision = "0002_self_reading_intake"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('credential_version', sa.Integer(), nullable=False, server_default='0'))
    table = op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_system_settings_singleton"),
    )
    op.bulk_insert(table, [{"id": 1, "value": {}, "version": 1}])


def downgrade():
    op.drop_table("system_settings")
    op.drop_column("users", "credential_version")
