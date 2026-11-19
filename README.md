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
