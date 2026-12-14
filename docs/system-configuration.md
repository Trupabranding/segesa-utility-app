# System configuration

The administration page is /admin/configurations. Personal preferences remain at /settings.
GET and PUT /api/v1/configurations require an active administrator. PUT accepts a version and a complete typed policy; concurrent stale writes receive 409. Writes and audit entries commit together.

Run alembic upgrade head before deploying the frontend. Migration 0003 creates and seeds one system_settings row. No new environment variables or Redis cache are needed for the configuration foundation. Account lifecycle email transport is configured separately; see authentication-roadmap.md.

Public registration is prohibited and is not a mutable setting. Recovery and invitations can be enabled only when transactional email configuration is present. SSO and MFA remain unavailable. Expiration and role settings can be prepared now but are not enforced by unfinished services. Existing admin-only staff creation remains available.

Integration credentials are not accepted by this API. Add write-only encrypted credentials and recent reauthentication before enabling email or identity provider configuration. Do not store encryption root keys in the database. Configuration audit entries currently contain only non-secret typed policy fields.

Tests: pytest tests/test_system_settings.py. Verify migration, administrator GET/PUT, non-admin denial, audit records, stale update conflicts and frontend build before production deployment.
