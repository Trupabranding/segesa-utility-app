# Dokploy API deployment

Set the Git source to Trupabranding/segesa-utility-app, branch main. Use Dockerfile build type, root build path, Dockerfile, and domain target port 8000.


Use the [staging environment template](../.env.example) as the starting point for Dokploy runtime variables. Replace the example service hosts and domains, and supply dedicated staging credentials. For local use, copy it to `.env`.

- Provision PostgreSQL with PostGIS and Redis. Configure DATABASE_URL, REDIS_URL and a newly generated SECRET_KEY in the runtime environment. Do not reuse keys from earlier deployments.
- Set TRUSTED_HOSTS and CORS_ORIGINS as JSON arrays using the approved API host and exact web HTTPS origin. Use an internal Redis endpoint.
- Mount a persistent volume at `/app/uploads` or the configured absolute `UPLOAD_DIR`. The API runs as UID/GID `10001:10001`; ensure the existing mounted directory and evidence files are writable or readable as appropriate before switching images. Back it up alongside PostgreSQL, including the `self-readings` subdirectory.
- Review the migration section of the README. Initialize a new database with the release migration step before starting the API. For an existing database, back up and verify the baseline first.
- Use /health for liveness and /ready for PostgreSQL/PostGIS readiness. Verify Redis-dependent sign-in and logout separately.
- Run Alembic as a release operation. Enable `ENABLE_AUTOLECTURA=true` only after applying the intake migration and meeting the [Autolectura prerequisites](autolectura.md).
- Build segesa-utility-web with `NEXT_PUBLIC_API_BASE_URL` set to the API HTTPS origin plus `/api/v1` for separate domains. Follow the web repository Dokploy guide for same-origin routing.
