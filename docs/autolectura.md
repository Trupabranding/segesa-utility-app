# Autolectura backend intake

The API adds an opt-in personal-link workflow. Set ENABLE_AUTOLECTURA=true only after applying migration 0002_self_reading_intake, verifying Redis, confirming persistent uploads and limiting multipart request bodies at ingress to the configured photo limit plus form overhead. This work does not enable the feature in any deployment.

An administrator issues a link by POSTing meter_id, authoritative account_ref, cycle_ref, opens_at and closes_at to /api/v1/autolectura/links. The API returns the plaintext token only at creation. Send it through a SEGESA-approved channel using the existing /autolectura route. Keep tokens out of logs. The API persists a digest and supports admin revocation.

- POST /api/v1/autolectura/resolve takes the token in JSON and returns only the meter serial and deadline.
- POST /api/v1/autolectura/readings takes multipart token, client-generated submission_id (UUID), reading, latitude, longitude, accuracy (meters) and photo. Reuse the UUID on retry. The response contains a receipt, status and server time. The cap is three submissions per account and cycle across linked meters. New submissions replace only a pending submission for the same point.
- GET /api/v1/autolectura/review lists pending readings. GET /api/v1/autolectura/review/{id}/photo serves private evidence. POST /api/v1/autolectura/review/{id} accepts validated or rejected plus a reason. These endpoints currently require the existing administrator role.

Photos live in the self-readings subdirectory of the configured upload volume. Browser camera freshness and GPS proximity checks, district templates and previous readings, formal reviewer scope, physical sampling, workbook/inspector integration, link notifications, portal identity and meter linking remain follow-up work. The API records reported browser accuracy, which does not independently prove location. SEGESA must supply trusted account/cycle mappings to the administrator issuing links. There is no integration with billing.

Test on disposable PostgreSQL/PostGIS and Redis before rollout, including concurrent retries, revocation, rate limiting, the account-wide submission cap and review races. Cover backup and retention for the photo subdirectory.
