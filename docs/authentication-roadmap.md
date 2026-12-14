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

## Frontend contracts (proposed, not yet implemented)
- POST /auth/recovery/request, POST /auth/recovery/confirm
- POST /auth/invitations (administrator), POST /auth/invitations/accept
- GET /auth/sso/providers, GET /auth/sso/start, GET /auth/sso/callback, POST /auth/sso/exchange
- POST /auth/mfa/enroll, POST /auth/mfa/confirm, POST /auth/mfa/verify, POST /auth/mfa/recovery

Enable screens only when the corresponding server capabilities are available. Required infrastructure: approved email sender, verified recipient policy, identity provider tenant/client configuration, secret storage and trusted HTTPS callbacks. Integration tests must cover expiry, concurrency, replay, enumeration, authorization, SSO state/nonce/PKCE and MFA bypass attempts.
