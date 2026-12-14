"""Introduce database-backed RBAC tables and migrate user roles."""
import uuid
import sqlalchemy as sa
from alembic import op

revision = "0005_rbac_roles_permissions"
down_revision = "0004_account_lifecycle"
branch_labels = None
depends_on = None

SYSTEM_ROLES = [
    ("admin", "Administrator", "System administration and access management"),
    ("manager", "Manager", "Operational supervision"),
    ("agent", "Inspector", "Field meter reading and assigned work"),
]

PERMISSIONS = [
    ("users.view", "View staff users"),
    ("users.manage", "Update or deactivate staff users"),
    ("users.invite", "Provision or invite staff accounts and manage tokens"),
    ("roles.manage", "Create and manage authorization roles"),
    ("permissions.manage", "Manage role permission grants"),
    ("agents.manage", "Manage field agent profiles and regions"),
    ("meters.view", "View meters"),
    ("meters.create", "Register new meters"),
    ("meters.assign", "Assign meters to inspectors"),
    ("readings.submit", "Submit field meter readings"),
    ("readings.review", "Review, verify, or approve meter readings"),
    ("autolectura.review", "Manage and review public self-readings"),
    ("reports.view", "View operational reports"),
    ("configurations.manage", "Manage system security configuration"),
]

ROLE_GRANTS = {
    "admin": [code for code, _ in PERMISSIONS if code != "readings.submit"],
    "manager": [
        "users.view",
        "agents.manage",
        "meters.view",
        "meters.create",
        "meters.assign",
        "readings.review",
        "reports.view",
    ],
    "agent": [
        "meters.view",
        "meters.create",
        "readings.submit",
    ],
}


def upgrade():
    roles_tbl = op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(255)),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_roles_name", "roles", ["name"], unique=True)

    perms_tbl = op.create_table(
        "permissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_permissions_code", "permissions", ["code"], unique=True)

    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    role_perms_tbl = op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("permission_id", sa.Uuid(), sa.ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    role_ids = {name: uuid.uuid4() for name, _, _ in SYSTEM_ROLES}
    op.bulk_insert(
        roles_tbl,
        [
            {"id": role_ids[name], "name": name, "display_name": display, "description": desc, "is_system": True}
            for name, display, desc in SYSTEM_ROLES
        ],
    )

    perm_ids = {code: uuid.uuid4() for code, _ in PERMISSIONS}
    op.bulk_insert(
        perms_tbl,
        [{"id": perm_ids[code], "code": code, "description": desc} for code, desc in PERMISSIONS],
    )

    grant_rows = [
        {"role_id": role_ids[role_name], "permission_id": perm_ids[perm_code]}
        for role_name, perm_codes in ROLE_GRANTS.items()
        for perm_code in perm_codes
    ]
    op.bulk_insert(role_perms_tbl, grant_rows)

    # Migrate existing users.role values into user_roles before dropping legacy columns.
    op.execute(
        sa.text(
            "INSERT INTO user_roles (user_id, role_id) "
            "SELECT u.id, r.id FROM users u "
            "JOIN roles r ON r.name = LOWER(u.role::text) "
            "ON CONFLICT DO NOTHING"
        )
    )

    op.drop_column("users", "permissions")
    op.drop_column("users", "role")
    op.execute(sa.text("DROP TYPE IF EXISTS userrole"))


def downgrade():
    userrole = sa.Enum("ADMIN", "MANAGER", "AGENT", name="userrole")
    userrole.create(op.get_bind(), checkfirst=True)
    op.add_column("users", sa.Column("role", userrole, nullable=False, server_default="AGENT"))
    op.add_column("users", sa.Column("permissions", sa.JSON()))
    op.execute(
        sa.text(
            "UPDATE users u SET role = CASE "
            "WHEN EXISTS (SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = u.id AND r.name = 'admin') THEN 'ADMIN'::userrole "
            "WHEN EXISTS (SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = u.id AND r.name = 'manager') THEN 'MANAGER'::userrole "
            "ELSE 'AGENT'::userrole END"
        )
    )
    op.drop_table("role_permissions")
    op.drop_table("user_roles")
    op.drop_index("ix_permissions_code", table_name="permissions")
    op.drop_table("permissions")
    op.drop_index("ix_roles_name", table_name="roles")
    op.drop_table("roles")
