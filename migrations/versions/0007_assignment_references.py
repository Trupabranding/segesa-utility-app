"""Give meter assignments durable, readable references."""

from alembic import op
import sqlalchemy as sa


revision = "0007_assignment_references"
down_revision = "0006_agent_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SEQUENCE meter_assignment_reference_seq AS bigint START WITH 100001 NO CYCLE")
    op.add_column("meter_assignments", sa.Column("reference_code", sa.String(32), nullable=True))
    op.execute(
        "ALTER TABLE meter_assignments ALTER COLUMN reference_code "
        "SET DEFAULT ('ASG-' || CAST(nextval('meter_assignment_reference_seq') AS text))"
    )
    op.execute("UPDATE meter_assignments SET reference_code = DEFAULT WHERE reference_code IS NULL")
    op.alter_column("meter_assignments", "reference_code", nullable=False)
    op.create_unique_constraint("uq_meter_assignments_reference_code", "meter_assignments", ["reference_code"])
    op.execute("ALTER SEQUENCE meter_assignment_reference_seq OWNED BY meter_assignments.reference_code")


def downgrade():
    op.drop_constraint("uq_meter_assignments_reference_code", "meter_assignments", type_="unique")
    op.drop_column("meter_assignments", "reference_code")
