# Assignment API cutover

All paths are under /api/v1. No database migration is required.

1. Release the API first. Old paths and the legacy profile-ID selector stay available.
2. Release the web client using GET /assignments?user_id=…, GET /assignments/me, and
   user_id for single and bulk assignment writes. Do not submit both ID kinds.
   Bulk requests without either selector still auto-allocate.
3. Verify assignment selection, workload, single and bulk allocation, user assignment
   settings, and field reports as a supervisor, and assignment list/status with an
   inspector account in staging. Verify old callers still work during rollout.
4. Retire legacy paths in a separate PR only after checking deployed client versions
   and usage for /agents, /assignments/agent, the report alias, and agent_id writes.

Existing authorization remains authoritative; the user UUID does not grant access.
