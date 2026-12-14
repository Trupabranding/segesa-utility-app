# Staff authentication architecture

Public registration is prohibited. Existing administrator provisioning remains restricted to authorized staff. Do not enable just-in-time account creation through SSO.

## Account lifecycle
- Administrator issues an invitation for an explicitly authorized role. Store only a SHA-256 digest of a cryptographically random 256-bit token, with purpose, expiry, issuer and consumption timestamp. Consume in the same PostgreSQL transaction as account activation. Prevent duplicate activation, role escalation and reactivation of suspended users.
- Recovery requests return identical responses for existing and nonexistent addresses. Deliver links only to verified registered addresses using configured transactional email. Apply per-account and peer rate limits. Never log tokens. Use URL fragments or equivalent protected handoff, no-referrer and no third-party assets on token-bearing screens.
- Reset and change password invalidate existing sessions. Use a database-backed credential generation checked during login, refresh and protected requests; serialize password updates and token consumption.
- Preserve the current local login and staged administrator bootstrap.

## OIDC SSO
- Use a configured organization-controlled OIDC issuer (Microsoft Entra ID is the initial candidate, not an assumption about SEGESA's tenant).
- Authorization code flow with PKCE S256, state and nonce, exact redirect URI, short-lived one-time server-side transaction. Validate issuer, audience, signature, expiry and nonce using trusted discovery/JWKS. Do not accept arbitrary issuer URLs from browser input.
- Bind accounts to immutable issuer + subject after an authenticated enrollment or administrator-approved provisioning process; never silently link on matching email. Enforce allowed tenant, active account and local roles. No automatic registration.
- Complete the local session exchange using a short-lived single-use code or secure cookie, never JWTs in URLs.
- Require provider MFA assurance or an additional local challenge before issuing a full application session. Do not infer assurance from email or provider name.

## MFA
- TOTP enrollment requires recent reauthentication; protect secrets with dedicated encryption keys and confirm a valid code before activating.
- Login first factor issues a short-lived, scoped challenge, not an API access token. Rate limit challenges; reject replayed TOTP time steps atomically. Recovery codes are random, hashed and consumed once.
- Provide verified recovery procedures, audit events and session revocation on enrollment/reset/disable. Require MFA for privileged accounts after enrollment and recovery readiness have been tested. Consider WebAuthn/passkeys next.
- Never accept an MFA flag supplied by the browser as proof.

## Frontend contracts and implementation status
- Implemented: POST /auth/recovery/request, POST /auth/recovery/confirm
- Implemented: POST /auth/invitations (administrator), POST /auth/invitations/accept
- GET /auth/capabilities and GET /auth/sso/providers (empty until SSO exists). Pending: GET /auth/sso/start, GET /auth/sso/callback, POST /auth/sso/exchange
- Pending: POST /auth/mfa/enroll, POST /auth/mfa/confirm, POST /auth/mfa/verify, POST /auth/mfa/recovery

Enable screens only when the corresponding server capabilities are available. Required infrastructure: approved email sender, verified recipient policy, identity provider tenant/client configuration, secret storage and trusted HTTPS callbacks. Integration tests must cover expiry, concurrency, replay, enumeration, authorization, SSO state/nonce/PKCE and MFA bypass attempts.


## Local review of account lifecycle

Migration 0004_account_lifecycle adds email_verified_at and account_tokens.
Use a disposable PostgreSQL/PostGIS database. Set ENABLE_API_DOCS=true locally.
SMTP uses implicit TLS with certificate verification (port 465 by default);
configure AUTH_SMTP_HOST, AUTH_SMTP_USERNAME, AUTH_SMTP_PASSWORD,
AUTH_EMAIL_FROM and AUTH_WEB_ORIGIN (exact HTTPS origin in CORS_ORIGINS).
Transport credentials are environment secrets for now, not mutable settings.
After confirming delivery and frontend fragment-token handling, enable the two
policies through the administrator configuration API. Configuration presence
does not prove SMTP delivery. Email tasks run in-process after the response;
there is no durable outbox or automatic retry in this iteration.

Invitation body: email, name, role (manager or agent). Acceptance creates a
new active account and, for agents, an offline agent profile. Existing accounts
are never reactivated. Recovery is limited to active accounts with verified
email; all legacy accounts start unverified, and must be verified through a
separately approved process before recovery can be used. Token confirmation
body: token, new_password. No tokens are returned in API responses.
Both operations expire and consume tokens transactionally, and a credential
version change invalidates prior recovery tokens and authentication sessions.
Keep public registration disabled. Do not expose SSO/MFA until fully implemented.

For local integration testing, use a controlled TLS SMTP test server and HTTPS
frontend origin, not actual staff addresses. Review concurrent consumption,
reissue, delivery failure, and account enumeration before enabling on staging.


### Existing staff and local development

Authenticated staff can request verification at POST /auth/email/verification/request,
confirm with POST /auth/email/verification/confirm (token body, same signed-in
account), and check GET /auth/email/verification/status. Verification tokens
expire after 30 minutes. The frontend must implement /verify-email and retain
the fragment token safely while signing in if needed. Admins can POST
/auth/invitations/resend or /auth/invitations/revoke with an email body.
Resend requires a pending unexpired invitation; revoked invitations require
a fresh issuance. Local testing may set APP_ENV=local and AUTH_WEB_ORIGIN=http://localhost:3000
with that origin in CORS_ORIGINS. Remote origins always require HTTPS.
SMTP TLS is unchanged. Never use real recipients in local testing.
