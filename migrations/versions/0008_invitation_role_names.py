"""Allow invitation tokens to reference configured role names."""

from alembic import op
import sqlalchemy as sa

revision = "0008_invitation_role_names"
down_revision = "0007_assignment_references"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("account_tokens", "role", existing_type=sa.String(16), type_=sa.String(64))


def downgrade():
    # PostgreSQL refuses to narrow when long role names already exist.
    # Do not silently truncate an invitation's role.
    op.alter_column("account_tokens", "role", existing_type=sa.String(64), type_=sa.String(16))
