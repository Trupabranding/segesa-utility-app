# Utility Meter Reading Management System

A FastAPI backend for managing utility meters, meter-reading agents, assignments, readings, approvals, regions, reports, files, and role-based access.

## Repositories

- **Backend:** [Trupabranding/utility-meter-backend](https://github.com/Trupabranding/utility-meter-backend)
- **Frontend:** [Trupabranding/volt-voyage-readings-app](https://github.com/Trupabranding/volt-voyage-readings-app) — React, TypeScript, Vite, Tailwind CSS, shadcn/ui

## Overview

The system provides an asynchronous REST API for administrators and managers to maintain users, agents, meters, regions, assignments, and reports. Agents can receive assignments, update their location and status, submit meter readings with optional evidence, and track their work.

The backend is based on a layered Python architecture:

- **API routes:** versioned FastAPI routers under `app/api/v1`
- **Models:** SQLAlchemy entities in `app/models`
- **Schemas:** Pydantic validation and response models in `app/schemas`
- **Authentication:** JWT access and refresh tokens under `app/auth`
- **Configuration:** environment-based settings in `app/config.py`
- **Database:** asynchronous SQLAlchemy and PostgreSQL/PostGIS setup in `app/database.py`

## Technology Stack

- Python and FastAPI
- Uvicorn ASGI server
- PostgreSQL 15
- PostGIS for geospatial storage and queries
- Asynchronous SQLAlchemy 2.0
- GeoAlchemy2
- Pydantic
- JWT authentication with HS256
- bcrypt/passlib password hashing
- Redis caching and pub/sub support
- Docker and Docker Compose
- Swagger/OpenAPI documentation
- pytest and pytest-asyncio

## Features

### Authentication and Authorization

- Email/password login
- Short-lived access tokens and seven-day refresh tokens
- Logout and client-side token invalidation
- Current-user profile endpoint
- RBAC roles: `admin`, `manager`, and `agent`
- Role-specific route dependencies
- bcrypt password hashing

### Users

- List, search, filter, create, view, update, and soft-delete users
- Change passwords for self or authorized administrators
- Role, status, department, phone, and region information
- Permission fields and timestamps

### Agents

- Create and maintain meter-reading agents
- Associate agents with users and regions
- Track workload and maximum assignment capacity
- Update agent GPS location and availability status
- Performance statistics and available-agent queries
- Agent avatar support

### Meters

- Serial number, address, meter type, and priority metadata
- PostgreSQL/PostGIS coordinates
- Meter status and last-reading information
- Estimated reading time and owner metadata
- CRUD operations with assignment safety checks
- Nearby-meter geospatial queries
- Unassigned-meter discovery

### Meter Readings

- Submit meter readings with photos or notes
- Record reading timestamps and GPS location
- View reading history by meter or agent
- Verification workflow for managers and administrators
- Verified status and audit-friendly metadata

### Assignments

- Assign one meter or bulk meters to an agent
- Track estimated and completed times
- Maintain assignment status and completion notes
- Let agents update their own assignment status
- List assignments by agent, meter, or status

### Approvals

- Submit meter or reading approval requests
- Attach meter data and submission notes
- Approve or reject requests with review comments
- Review pending approval queues

### Regions

- Name, description, status, and geospatial boundaries
- Radius and region statistics
- Agent and meter counts
- Regional administration

### Files

- Photo uploads
- Document uploads for authorized management roles
- Public file serving and authorized deletion
- Configurable upload directory

### Reports

- Dashboard counts and operational rates
- Agent performance reporting
- Meter status and assignment summaries
- Reading summaries and verification rates
- Pluggable export reporting

## API Conventions

- API prefix: `/api/v1`
- Interactive Swagger UI: `{{baseUrl}}/docs`
- Health check: `{{baseUrl}}/health`
- Authentication header: `Authorization: Bearer {{accessToken}}`
- Default pagination: `page=1`, `limit=20`, maximum limit `100`
- Standard success response: `{ "success": true, "data": ..., "message": ... }`
- Standard error response: `{ "success": false, "error": ..., "details": ... }`

### Common API Groups

| Group | Prefix | Purpose |
|---|---|---|
| Authentication | `/api/v1/auth` | Login, refresh, logout, and current profile |
| Users | `/api/v1/users` | User administration and password changes |
| Agents | `/api/v1/agents` | Agent profile, location, status, and performance |
| Meters | `/api/v1/meters` | Meter CRUD and nearby/unassigned queries |
| Readings | `/api/v1/readings` | Reading submission, history, and verification |
| Assignments | `/api/v1/assignments` | Agent workload and assignment workflows |
| Approvals | `/api/v1/approvals` | Meter data review and approval |
| Regions | `/api/v1/regions` | Regional configuration and statistics |
| Files | `/api/v1/files` | Photo, document, and file management |
| Reports | `/api/v1/reports` | Dashboards, summaries, and exports |

## Data Model

Key entities include:

- `User` — authentication, role, status, department, region, and permissions
- `Agent` — linked user, location, workload, status, and avatar
- `Meter` — serial number, address, coordinate, type, status, owner, and reading metadata
- `MeterReading` — meter, agent, value, evidence, location, verification, and timestamp
- `MeterAssignment` — meter, agent, status, estimated time, and completion details
- `MeterApprovalRequest` — meter data, submitter, reviewer, notes, and review state
- `Region` — boundary, radius, description, status, and entity statistics
- `AuditLog` — actor, entity, action, previous/new data, IP address, and user agent

Geospatial coordinates use PostGIS `POINT` values with SRID 4326. Nearby-meter queries use `ST_DWithin`.

## Running Locally

### Docker Compose

```bash
docker compose up --build
```

The API is exposed at `http://localhost:8000`, Redis at `localhost:6379`, Swagger UI at `http://localhost:8000/docs`, and the health endpoint at `http://localhost:8000/health`.

Docker Compose starts Redis and the API. PostgreSQL/PostGIS is configured through `DATABASE_URL` and may point to a hosted database or a separately managed local instance.

### Python Environment

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

## Configuration

Environment variables used by the application include:

- `DATABASE_URL`
- `REDIS_URL`
- `SECRET_KEY`
- `ALGORITHM`
- `ACCESS_TOKEN_EXPIRE_MINUTES`
- `REFRESH_TOKEN_EXPIRE_DAYS`
- `UPLOAD_DIR`
- CORS configuration
- Application pagination limits

Use a strong production `SECRET_KEY` and replace development credentials before deployment.

## Repository Layout

```text
app/
├── api/v1/       # Versioned REST route modules
├── auth/         # JWT and RBAC dependencies
├── models/       # SQLAlchemy database models
├── schemas/      # Pydantic request/response schemas
├── config.py     # Environment configuration
├── database.py   # Database initialization
└── main.py       # FastAPI application setup
docs/             # Backend and API documentation
postman/          # Postman collections/import resources
Dockerfile        # API container image
requirements.txt  # Pinned Python dependencies
docker-compose.yml
```

## Project Checklist

### Done

- [x] FastAPI application structure
- [x] Versioned `/api/v1` route organization
- [x] SQLAlchemy and PostgreSQL database integration
- [x] PostGIS and geospatial coordinate support
- [x] JWT access and refresh authentication
- [x] bcrypt password hashing
- [x] Admin, manager, and agent role dependencies
- [x] User CRUD and password-change workflows
- [x] Agent CRUD and location/status operations
- [x] Meter CRUD and nearby/unassigned queries
- [x] Meter reading submission and history
- [x] Reading verification workflow
- [x] Meter assignment and bulk-assignment workflows
- [x] Meter approval request and review workflows
- [x] Region CRUD and aggregate statistics
- [x] Photo and document upload endpoints
- [x] Dashboard and report endpoints
- [x] Redis service integration
- [x] Dockerfile and Docker Compose configuration
- [x] Swagger/OpenAPI documentation
- [x] Postman resources
- [x] Detailed backend design documentation
- [x] Matching React frontend repository linked

### Pending / Needs Verification

- [ ] Add or document a complete local PostgreSQL/PostGIS Compose service
- [ ] Replace embedded development credentials and placeholders with secure environment examples
- [ ] Add an `.env.example` file
- [ ] Add migrations using Alembi or confirm migration strategy
- [ ] Add integration tests for authentication and RBAC
- [ ] Add unit and integration tests for each API domain
- [ ] Add CI workflow for linting and automated tests
- [ ] Add database seed or fixture scripts
- [ ] Implement or verify the full report export formats
- [ ] Implement or verify Redis cache and pub/sub behavior in production
- [ ] Add structured production logging and observability
- [ ] Add rate limiting and security hardening
- [ ] Add API deployment documentation
- [ ] Verify Cloudinary/local file-storage configuration and cleanup behavior
- [ ] Add an explicit license
- [ ] Complete end-to-end backend/frontend integration testing
- [ ] Add frontend/backend environment setup documentation

## Documentation

- [Backend description](docs/Backend_Description.md)
- [Swagger UI](http://localhost:8000/docs)
- [Frontend application](https://github.com/Trupabranding/volt-voyage-readings-app)

## Security Notice

Set `DATABASE_URL` and `SECRET_KEY` through the deployment environment before starting the service. The signing key must contain at least 32 characters and should be randomly generated. Rotate credentials and signing keys from earlier revisions before deploying. Set `TRUSTED_HOSTS` and `CORS_ORIGINS` as JSON arrays for the deployment domains. Set `CORS_ALLOW_CREDENTIALS` only for clients that require it. Use `/health` for liveness and `/ready` for PostgreSQL/PostGIS readiness.

The generic meter approval queue is archived behind `ENABLE_ARCHIVED_APPROVALS=true`. The previous implementation of general document uploads is retained in Git at `d8818ac`; the route reports that uploads are archived. The existing frontend meter approval screen depends on the legacy queue. Keep the flag enabled in deployments that still depend on that screen until the SEGESA workflow is ready.

## License

No license is currently specified by this repository.

Authentication sessions require Redis. Refresh with `POST /api/v1/auth/refresh` and JSON `{"refresh_token":"…"}`, then replace both tokens returned by the server. Logout uses the current bearer access token and invalidates its session. Clients must sign in again after upgrading from the previous token format. Update clients that send refresh tokens as query parameters before rolling out this change.

Tokens require the configured issuer and audience, a valid session identifier, and explicit issue, activation, and expiry times. Access and refresh tokens are validated separately. Access lifetime is capped at 15 minutes and refresh lifetime at seven days. Set distinct `JWT_ISSUER` or `JWT_AUDIENCE` values when environments should reject each other's tokens. Authentication fails closed when Redis cannot confirm the session.
Inspector clients can send an optional `client_reading_id` UUID with a reading. Generate it once when saving locally and reuse it across retries. A retry by the same inspector for the same meter returns the existing reading without changing it. Use the correction workflow for edits. Clients omitting the ID retain the existing create behavior.
Reading evidence is attached at submission and stays with the reading. Inspectors can list and view their own submissions and download their own attached photos. Managers and administrators can review readings and files. Unattached files can be deleted by managers or administrators. Older files without a verifiable uploader prefix are available to review roles.
The archived approval queue records reviewer decisions on snapshots submitted for existing meters. Approving a snapshot records acceptance and its reviewer metadata. Meter and reading records are edited through their respective APIs. A decision can transition only from pending, and a later decision receives HTTP 409.

For structured requests in the archived queue, `meter_data` supports `{"request_type":"meter_address","address":"…"}` and `{"request_type":"reading_verification","reading_id":"…"}`. Approval applies the address or verifies the submitting inspector's reading for that meter in the decision transaction. Rejection leaves live records as they were. Older untyped snapshots retain their historical review behavior.
### Database migrations

For a new PostgreSQL database, provision PostGIS (or use a database role permitted to enable it), then run `alembic upgrade head` before starting the API. Run migrations as a release step. Application startup no longer creates tables.

For a database initialized by earlier versions, back it up and reconcile its schema against the baseline in a disposable copy. Once the schema has been verified to match, register the existing baseline with `alembic stamp 0001_postgis_baseline` before applying subsequent revisions. Stamping records a revision and does not alter application tables.
