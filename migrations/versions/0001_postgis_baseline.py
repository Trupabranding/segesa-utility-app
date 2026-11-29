"""Baseline schema for the existing meter-reading backend."""

from alembic import op

revision = "0001_postgis_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    op.execute("CREATE TYPE userrole AS ENUM ('ADMIN', 'MANAGER', 'AGENT')")
    op.execute("CREATE TYPE userstatus AS ENUM ('ACTIVE', 'INACTIVE', 'SUSPENDED')")
    op.execute("CREATE TYPE agentstatus AS ENUM ('AVAILABLE', 'BUSY', 'OFFLINE', 'ON_BREAK')")
    op.execute("CREATE TYPE regionstatus AS ENUM ('ACTIVE', 'INACTIVE', 'MAINTENANCE')")
    op.execute("CREATE TYPE metertype AS ENUM ('electric', 'water', 'gas', 'heat', 'analog', 'digital')")
    op.execute("CREATE TYPE meterpriority AS ENUM ('low', 'medium', 'high', 'critical')")
    op.execute("CREATE TYPE meterstatus AS ENUM ('active', 'inactive', 'maintenance', 'out_of_service')")
    op.execute("CREATE TYPE assignmentstatus AS ENUM ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED', 'OVERDUE')")
    op.execute("CREATE TYPE approvalstatus AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'UNDER_REVIEW')")
    op.execute("""CREATE TABLE users (
	id UUID NOT NULL,
	email VARCHAR(255) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	name VARCHAR(255) NOT NULL,
	role userrole NOT NULL,
	status userstatus NOT NULL,
	phone VARCHAR(20),
	department VARCHAR(100),
	region VARCHAR(100),
	permissions JSON,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	last_login TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id)
)""")
    op.execute('CREATE UNIQUE INDEX ix_users_email ON users (email)')
    op.execute("""CREATE TABLE regions (
	id UUID NOT NULL,
	name VARCHAR(255) NOT NULL,
	description TEXT,
	coordinates geography(POINT,4326),
	radius FLOAT,
	agent_count INTEGER,
	meter_count INTEGER,
	status regionstatus NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	PRIMARY KEY (id)
)""")
    op.execute('CREATE INDEX idx_regions_coordinates ON regions USING gist (coordinates)')
    op.execute('CREATE UNIQUE INDEX ix_regions_name ON regions (name)')
    op.execute("""CREATE TABLE meters (
	id UUID NOT NULL,
	serial_number VARCHAR(255) NOT NULL,
	address TEXT NOT NULL,
	location_id VARCHAR(100),
	meter_type metertype NOT NULL,
	priority meterpriority NOT NULL,
	status meterstatus NOT NULL,
	last_reading VARCHAR(100),
	estimated_time INTEGER,
	coordinates geography(POINT,4326),
	owner VARCHAR(255),
	meter_metadata JSON,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	PRIMARY KEY (id)
)""")
    op.execute('CREATE UNIQUE INDEX ix_meters_serial_number ON meters (serial_number)')
    op.execute('CREATE INDEX idx_meters_coordinates ON meters USING gist (coordinates)')
    op.execute("""CREATE TABLE agents (
	id UUID NOT NULL,
	user_id UUID NOT NULL,
	location_id VARCHAR(100),
	current_load INTEGER,
	max_load INTEGER,
	status agentstatus NOT NULL,
	location geography(POINT,4326),
	avatar_url VARCHAR(500),
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	PRIMARY KEY (id),
	UNIQUE (user_id),
	FOREIGN KEY(user_id) REFERENCES users (id)
)""")
    op.execute('CREATE INDEX idx_agents_location ON agents USING gist (location)')
    op.execute("""CREATE TABLE audit_logs (
	id UUID NOT NULL,
	user_id UUID,
	entity_type VARCHAR(100) NOT NULL,
	entity_id UUID,
	action VARCHAR(100) NOT NULL,
	old_data JSON,
	new_data JSON,
	ip_address VARCHAR(45),
	user_agent VARCHAR(500),
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id)
)""")
    op.execute("""CREATE TABLE meter_readings (
	id UUID NOT NULL,
	meter_id UUID NOT NULL,
	agent_id UUID NOT NULL,
	reading_value FLOAT NOT NULL,
	photo_url VARCHAR(500),
	notes TEXT,
	location geography(POINT,4326),
	verified BOOLEAN,
	reading_timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	PRIMARY KEY (id),
	FOREIGN KEY(meter_id) REFERENCES meters (id),
	FOREIGN KEY(agent_id) REFERENCES agents (id)
)""")
    op.execute('CREATE INDEX idx_meter_readings_location ON meter_readings USING gist (location)')
    op.execute("""CREATE TABLE meter_assignments (
	id UUID NOT NULL,
	meter_id UUID NOT NULL,
	agent_id UUID NOT NULL,
	status assignmentstatus NOT NULL,
	estimated_time INTEGER,
	assigned_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	completed_at TIMESTAMP WITH TIME ZONE,
	completion_notes TEXT,
	PRIMARY KEY (id),
	FOREIGN KEY(meter_id) REFERENCES meters (id),
	FOREIGN KEY(agent_id) REFERENCES agents (id)
)""")
    op.execute("""CREATE TABLE meter_approval_requests (
	id UUID NOT NULL,
	meter_id UUID NOT NULL,
	agent_id UUID NOT NULL,
	reviewer_id UUID,
	meter_data JSON NOT NULL,
	status approvalstatus NOT NULL,
	submission_notes TEXT,
	review_notes TEXT,
	submitted_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
	reviewed_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(meter_id) REFERENCES meters (id),
	FOREIGN KEY(agent_id) REFERENCES agents (id),
	FOREIGN KEY(reviewer_id) REFERENCES users (id)
)""")


def downgrade():
    op.drop_table("meter_approval_requests")
    op.drop_table("meter_assignments")
    op.drop_table("meter_readings")
    op.drop_table("audit_logs")
    op.drop_table("agents")
    op.drop_table("meters")
    op.drop_table("regions")
    op.drop_table("users")
    op.execute("DROP TYPE approvalstatus")
    op.execute("DROP TYPE assignmentstatus")
    op.execute("DROP TYPE meterstatus")
    op.execute("DROP TYPE meterpriority")
    op.execute("DROP TYPE metertype")
    op.execute("DROP TYPE regionstatus")
    op.execute("DROP TYPE agentstatus")
    op.execute("DROP TYPE userstatus")
    op.execute("DROP TYPE userrole")
