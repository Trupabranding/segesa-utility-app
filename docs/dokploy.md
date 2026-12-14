# Dokploy API deployment

Set the Git source to Trupabranding/segesa-utility-app, branch main. Use Dockerfile build type, root build path, Dockerfile, and domain target port 8000.


Use the [staging environment template](../.env.example) as the starting point for Dokploy runtime variables. Replace the example service hosts and domains, and supply dedicated staging credentials. For local use, copy it to `.env`.

- Provision PostgreSQL with PostGIS and Redis. Configure DATABASE_URL, REDIS_URL and a newly generated SECRET_KEY in the runtime environment. Do not reuse keys from earlier deployments.
- Set TRUSTED_HOSTS and CORS_ORIGINS as JSON arrays using the approved API host and exact web HTTPS origin. Use an internal Redis endpoint.
- Mount a persistent volume at `/app/uploads` or the configured absolute `UPLOAD_DIR`. The API runs as UID/GID `10001:10001`; ensure the existing mounted directory and evidence files are writable or readable as appropriate before switching images. Back it up alongside PostgreSQL, including the `self-readings` subdirectory.
- Review the migration section of the README. Initialize a new database with the release migration step before starting the API. For an existing database, back up and verify the baseline first.
- Use /health for liveness and /ready for PostgreSQL/PostGIS and Redis readiness. Verify Redis-dependent sign-in and logout separately.
- Run Alembic as a release operation. Enable `ENABLE_AUTOLECTURA=true` only after applying the intake migration and meeting the [Autolectura prerequisites](autolectura.md).
- Build segesa-utility-web with `NEXT_PUBLIC_API_BASE_URL` set to the API HTTPS origin plus `/api/v1` for separate domains. Follow the web repository Dokploy guide for same-origin routing.

## Ingress security

- Keep `localhost` and `127.0.0.1` in `TRUSTED_HOSTS` for local health checks; add the exact public API and any internal rewrite host. Do not include schemes, ports or wildcards.
- Set `FORWARDED_ALLOW_IPS` to the verified Traefik peer IP(s), comma-separated. Uvicorn 0.24 requires exact addresses, not CIDRs. The container launcher validates and passes this setting; do not use `*`. Restrict direct access to port 8000 and configure Traefik to trust forwarded headers only from approved upstream proxies. Validate the client IP through both direct API and Next.js rewrite routes before rollout.
- API documentation and OpenAPI are disabled by default. Set `ENABLE_API_DOCS=true` only for controlled development or protected staging.
- The image health check uses loopback `/health`. Check `/ready` separately. The image includes CA certificates and defaults PGSSLROOTCERT to the system CA bundle. For managed PostgreSQL use an asyncpg-compatible URL with `?ssl=verify-full` and a trusted CA. Do not use libpq-only `sslmode` or `channel_binding` URL parameters with asyncpg. Investigate shutdowns using Docker events and deployment history; an unhealthy status alone does not prove a restart.
- Rotate any previously committed database credentials and signing keys that were used. Removing example values does not revoke them.

### Staging domains

Set runtime values exactly as follows (no trailing slash):

```env
TRUSTED_HOSTS=["meter-app.trupabranding.com","localhost","127.0.0.1"]
CORS_ORIGINS=["https://meter-web.trupabranding.com"]
```

Production must use its own domains, database role, Redis credentials and signing key. Never copy staging secrets into production. Verify the proxy trust boundary before changing FORWARDED_ALLOW_IPS. The default trusts loopback only; do not assume a previously observed container IP is permanent.

## Provider-independent security baseline

SEGESA retains its existing DNS provider. Cloudflare and other external WAF services are optional production enhancements, not staging or release prerequisites. Configure HTTPS with certificate renewal, HSTS after HTTPS verification, strict host routing, private backend/data ports, trusted forwarded headers, ingress request limits and access logs in Traefik or the approved equivalent. Restrict staging access using client-approved VPN, IP allowlists or authenticated ingress, accounting for browser CORS and inspector mobile connectivity. Do not impose a browser challenge on API sync endpoints. Keep application authentication, endpoint rate limits and upload authorization independent of ingress. External volumetric DDoS mitigation remains a production infrastructure decision.


## Optional Redis in isolated staging

Set ENABLE_REDIS=false only with JWT_ISSUER=segesa-meter-api-staging and JWT_AUDIENCE=segesa-meter-clients-staging. Run exactly one application process and replica; the default Docker launcher uses one process. Session records and rate limits are kept in a bounded in-memory store, not files or PostgreSQL. Restarts reset counters and invalidate sessions. Switching storage also requires fresh sign-in; do not switch back to an old Redis session namespace without clearing old auth session keys or rotating the staging signing key. Do not expose this mode as production or horizontally scale it. Production requires ENABLE_REDIS=true and a functioning private Redis service. No automatic failover to local storage occurs when Redis is unavailable.
