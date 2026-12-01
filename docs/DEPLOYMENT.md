# Deployment guidance

The local FastAPI, PostgreSQL and Vite flows have been verified. This is a
deployment design for review. A public hosting installation has yet to be
validated.

- Build the React frontend with `npm ci` and `npm run build`. Set
  `VITE_API_BASE_URL` before building to the HTTPS API base URL, or to a
  same-origin prefix such as `/api` when a reverse proxy strips that prefix.
  Serve `frontend/dist` with SPA history fallback for routes like `/activate`.
  Vite's development proxy is local tooling. Never put secrets in Vite settings.
- Run FastAPI behind an HTTPS reverse proxy with request-size limits and
  per-client and per-account login and activation rate limits. Confirm the
  trusted-proxy configuration before relying on client IPs. Restrict API docs
  at the proxy if required. GET `/` checks process liveness only. Establish
  separate PostgreSQL readiness monitoring.
- Set `SKILLPOOL_POSTGRES_HOST`, `SKILLPOOL_POSTGRES_PORT`,
  `SKILLPOOL_POSTGRES_DATABASE`, `SKILLPOOL_POSTGRES_USER`, `POSTGRES_PASSWORD`,
  `JWT_SECRET_KEY`, `JWT_ALGORITHM`, and `ACCESS_TOKEN_EXPIRE_MINUTES` in the
  API service. Provide generated secrets through the hosting secret store and
  provision network access to PostgreSQL privately. Set
  `SKILLPOOL_CORS_TRUSTED_ORIGINS` only for exact trusted cross-origin frontend
  origins, including any nondefault port. Keep authentication enabled in
  addition to CORS.
- Use persistent PostgreSQL storage and tested backups. Follow the
  [migration sequence](../README.md#database-provisioning) before deploying
  dependent application code. Review and provision approved reference data and
  the initial administrator privately through an authorized operator procedure.
  The development bootstrap is restricted to an explicitly approved
  development environment and a loopback database. Production account
  provisioning and secret rotation procedures require deployment validation.
- Persist the protected upload directory at
  `backend/app/modules/files/uploads/`. Back it up with the database and verify
  restore consistency between file content and metadata. API replicas must see
  the same files. Serve downloads through the authenticated file handlers.
- Ollama and `gemma3:4b` are optional. The integration currently expects
  loopback port 11434 on the API host. Budget memory, CPU or GPU capacity,
  inference time and concurrency before enabling it. Use the memory
  conversation store unless migration 003 is applied and PostgreSQL-backed
  conversations are explicitly selected. Keep Ollama on a private interface.
