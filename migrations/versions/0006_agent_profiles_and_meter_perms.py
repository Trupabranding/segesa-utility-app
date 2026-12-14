"""Refactor agents to agent_profiles and split meter edit/delete permissions."""
import uuid
import sqlalchemy as sa
from alembic import op

revision = "0006_agent_profiles"
down_revision = "0005_rbac_roles_permissions"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = [
    ("meters.edit", "Edit meter details"),
    ("meters.delete", "Delete meters"),
]


def upgrade():
    op.rename_table("agents", "agent_profiles")
    op.execute(sa.text("ALTER INDEX IF EXISTS idx_agents_location RENAME TO idx_agent_profiles_location"))
    op.execute(sa.text("ALTER TABLE roles DROP CONSTRAINT IF EXISTS roles_name_key"))
    op.execute(sa.text("ALTER TABLE permissions DROP CONSTRAINT IF EXISTS permissions_code_key"))
    op.drop_column("agent_profiles", "current_load")
    op.alter_column("meter_assignments", "agent_id", new_column_name="agent_profile_id")
    op.alter_column("meter_readings", "agent_id", new_column_name="agent_profile_id")
    op.alter_column("meter_approval_requests", "agent_id", new_column_name="agent_profile_id")

    perms_tbl = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("description", sa.String()),
    )
    perm_ids = {code: uuid.uuid4() for code, _ in NEW_PERMISSIONS}
    op.bulk_insert(
        perms_tbl,
        [{"id": perm_ids[code], "code": code, "description": desc} for code, desc in NEW_PERMISSIONS],
    )
    for code, pid in perm_ids.items():
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission_id) "
                "SELECT id, :pid FROM roles WHERE name IN ('admin', 'manager') "
                "ON CONFLICT DO NOTHING"
            ).bindparams(pid=pid)
        )


def downgrade():
    op.execute(
        sa.text("DELETE FROM permissions WHERE code IN ('meters.edit', 'meters.delete')")
    )
    op.alter_column("meter_approval_requests", "agent_profile_id", new_column_name="agent_id")
    op.alter_column("meter_readings", "agent_profile_id", new_column_name="agent_id")
    op.alter_column("meter_assignments", "agent_profile_id", new_column_name="agent_id")
    op.add_column("agent_profiles", sa.Column("current_load", sa.Integer(), server_default="0"))
    op.execute(sa.text("ALTER INDEX IF EXISTS idx_agent_profiles_location RENAME TO idx_agents_location"))
    op.rename_table("agent_profiles", "agents")
