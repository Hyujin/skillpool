# SkillPool

**Workforce skills management and AI-assisted project staffing platform**

SkillPool is an independent, non-commercial portfolio project built with FastAPI,
SQLAlchemy, PostgreSQL 17, React, TypeScript, and Vite.

Employees maintain professional skills, certifications, and project experience.
Managers plan projects and staffing requirements, compare deterministic workforce
recommendations, and optionally request evidence-validated analysis from local
Ollama `gemma3:4b`. Recommendations never create assignments automatically.

## Local development

1. Copy `.env.example` to `.env` and configure your existing database password
   and a private JWT secret. Do not commit credentials.
2. Install `backend/requirements.txt` in `backend/.venv`. From `backend`, run
   `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app`.
   Restart an existing backend started without reload after changing API schemas.
3. From `frontend`, run `npm ci` and `npm run dev`. Open `http://127.0.0.1:5173`.

The existing development database remains `teyvatcore` on `127.0.0.1:5433`.
Users, credentials, volumes, and records are preserved. Compose resource names
also remain compatible. Do not initialize, migrate, or reseed an existing
installation merely to change branding. See [the rebrand plan](REBRAND.md).

The existing fictional demo login remains `demo.employee001@example.com` with
its separately configured password. Passwords are not included in this repository.

## Database provisioning

**Fresh database.** Start PostgreSQL 17 with an empty SkillPool database. Point
the application's database settings and your `psql` connection at that same
database. Use a migration role with the required DDL and temporary-table privileges. From `backend`, run `python init_db.py` to create the core ORM
tables. The current ORM already creates `projects.version`, so skip 001 on
this path. Then apply the following SQL files using `psql -v ON_ERROR_STOP=1`
and the intended database connection:

| Order | Migration | When required |
| --- | --- | --- |
| 001 | `backend/migrations/001_project_version.sql` | One-time upgrade of older core schemas that lack `projects.version` |
| 002 | `backend/migrations/002_manager_requirement_projections.sql` | Required for manager project projections and office locations |
| 003 | `backend/migrations/003_analyst_conversation_store.sql` | One-time installation before setting `SKILLPOOL_CONVERSATION_STORE=postgres` |
| 004 | `backend/migrations/004_workforce_schema.sql` | Required for recommendations and the Manager AI Analyst, including the default memory store |

004 requires the projection schema supplied by 002 and works with either
conversation store. It creates only
schema. Populate workforce reference data and facts through the approved data
source for the installation. Historical SQL, the development seeder, and
`backend/dev_seed/verification_schema.sql` are separate from this installation
sequence.

**Existing database.** Verify the target database, take a restorable backup,
and pause application writes to the affected tables. Rehearse on a copy of
the intended schema. Confirm
whether 001 and 003 have already been applied before running either one-time
script. Apply the outstanding migrations in order. 004 preserves compatible
legacy tables, assignment values, and both supported assignment-status
defaults. Its new default is `UNKNOWN` so the staffing engine treats an
unverified assignment as uncertain instead of assigning it a known status.
It checks the required types, nullability, defaults, identity definitions,
validated keys and checks, and named indexes before committing. Unrecognized
constraints on managed fields require review.

If validation or locking fails, stop on the SQL error and roll back the failed
transaction if the session is still open. Inspect the reported object and
rehearse an explicitly reviewed reconciliation before retrying. 004 supports
reapplication against a compatible schema. For rollback after a successful
application, use a reviewed restore or backward-compatible application
rollback. Preserve the additive objects and any new workforce records unless
the rollback plan explicitly accounts for them.

## Verification and documentation

- Frontend: `npm test`, `npm run lint`, and `npm run build` from `frontend`.
- Backend: use a fresh disposable PostgreSQL 17 container; see [TESTING.md](TESTING.md).
- Visual review: `npm run screenshots` from `frontend`; see the
  [Playwright instructions](frontend/scripts/screenshots/README.md).
- [Manager workspace and concurrency](backend/MANAGER.md)
- [Deterministic recommendations](backend/RECOMMENDATIONS.md)
- [Local Gemma analyst](backend/GEMMA_ANALYST.md)
- [Demo dataset documentation](backend/dev_seed/README.md)

The intended GitHub repository name is `skillpool`. No repository or remote is
renamed automatically. See [REBRAND.md](REBRAND.md) for approval-gated steps.
