# SkillPool repository map

Paths are relative to the repository root. This inventory covers the application, operational artifacts, tests and design context. Generated dependencies, caches, virtual environments, assets produced by builds, uploads, screenshots, test results and database backups are excluded from handoff content.

## Backend

| Path | Responsibility |
|---|---|
| `backend/app/main.py` | FastAPI initialization, router registration, CORS and root status. |
| `backend/app/core/database.py` | Dotenv loading, SQLAlchemy engine, psycopg URL and session factory. |
| `backend/app/core/security.py` | JWT encoding and decoding. Active-account and role checks live in auth and manager routers. |
| `backend/app/shared/models.py` | Declarative models for employee, skills, certifications, files, projects, brief and planning projections. |
| `backend/app/shared/schemas.py` | Employee API schemas and some historical project DTOs. Check each router for its actual imports and response shape. |
| `backend/app/modules/auth/router.py` | Public registration and login, current user, password verification and DB dependency. |
| `backend/app/modules/{skills,certifications,projects}/router.py` | Skills catalog, self-service CRUD and employee project history. |
| `backend/app/modules/files/{router,cleanup}.py` | Owner-scoped files and avatars, storage lifecycle, orphan scan/cleanup utility. |
| `backend/app/modules/manager/router.py` | Manager authorization, project schemas, planning API and routes for recommendations, analysis, chat and apply. |
| `backend/app/modules/manager/service.py` | Atomic brief save, optimistic versioning, projection synchronization and reconciliation of legacy data. |
| `backend/app/modules/manager/{recommendations,recommendation_repository,recommendation_schemas}.py` | Ranking and capacity, allowlisted workforce SQL, and typed criteria/evidence/diagnostics. |
| `backend/app/modules/manager/{analyst,analyst_schemas}.py` | One-shot compatibility, reusable evidence bundle, and staffing validation. |
| `backend/app/modules/ai/{contracts,service,ollama}.py` | Typed inference boundary, structured output parsing, concurrency control, and loopback transport. |
| `backend/app/modules/manager/{conversation,conversation_context,refinements}.py` | Turn lifecycle and expiry, context and intent resolution, deterministic aggregate and candidate follow-ups, bounded proposals and confirmed comparison. |
| `backend/init_db.py` | Development helper for core ORM tables. It can write and is not an end-to-end migration runner. |
| `backend/migrations/001_project_version.sql` | Adds optimistic project versioning for existing installations. |
| `backend/migrations/002_manager_requirement_projections.sql` | Adds or checks normalized manager projections and supporting fields. |
| `backend/dev_seed/` | Fictional dataset plan, explicit seed CLI, schema preflight, validation and disposable verification SQL. Kept separate from the application startup. |
| `backend/stage3_salary_review/` | Draft grade/band SQL and pure cost policy for review, with its own tests. The employee-level audit artifact is excluded from this handoff. The draft is separate from the active API. |
| `backend/tests/` | Pytest auth, DB, employee CRUD, files/cleanup, manager CRUD/versioning/projections/concurrency, ranking, analyst, chat and seeder coverage. `conftest.py` sets test sessions and file isolation. |
| `backend/requirements.txt`, `backend/pytest.ini` | Pinned Python dependencies and test configuration. |

## Frontend

| Path | Responsibility |
|---|---|
| `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx` | HTML entry, React mount, auth state, protected routes. |
| `frontend/src/appIdentity.ts`, `frontend/src/api/authFetch.ts` | Branding, browser token compatibility and authenticated request wrapper. |
| `frontend/src/api/managerApi.ts` | Typed manager API functions, requests and error mapping. |
| `frontend/src/pages/Dashboard.tsx` | Employee dashboard, composing `EmployeeProfile`, `AvatarUpload`, `SkillsOverview`, `CertificationsOverview` and `ProjectExperienceOverview` from `frontend/src/components/`. |
| `frontend/src/pages/ManagerDashboard.tsx` | Manager entry point and workspace styling integration. |
| `frontend/src/features/manager/{ManagerWorkspace,ProjectList,ProjectWorkspace}.tsx` | Project collection, selection, filtering and Overview/Requirements/Staffing navigation. |
| `frontend/src/features/manager/{ProjectEditor,ProjectEditorSection}.tsx`, `frontend/src/features/manager/useProjectEditor.ts` | Form sections and role cards, validation placement, skill consistency, drafts, save and reload conflict handling. |
| `frontend/src/components/{ProjectRecommendations,CandidateComparison}.tsx` | Staffing criteria, baseline and refined shortlists, summary, reset and expandable evidence. |
| `frontend/src/components/{AnalystChat,RefinementProposal}.tsx` | Automatic analysis, compact conversation, scoped requests, confirmation/edit/cancel proposal UI. |
| `frontend/src/components/GemmaAnalysis.tsx` | One-shot presentation retained in source and tested separately. The active Staffing panel uses `AnalystChat`. |
| `frontend/src/pages/SkillsPage.tsx`, `frontend/src/components/Certifications.tsx` | Standalone skills page is absent from registered routes, and `Certifications.tsx` is empty. Current functionality is on the employee dashboard. |
| `frontend/src/**/*test.*`, `frontend/src/test/setup.ts` | Vitest, jsdom and React Testing Library. API requests are commonly mocked. |
| `frontend/scripts/screenshots/` | Playwright capture, fixture data, request filtering, safety tests and local authentication helper. |
| `frontend/{package.json,package-lock.json,vite.config.ts,vitest.config.ts,eslint.config.js}` and `tsconfig*.json` | Dependencies, dev/build, tests, lint and TypeScript options. CSS is maintained in global, manager and candidate files. |

## Root and operations

- `compose.yaml` provides PostgreSQL only. `.env.example` names settings. Keep local environment files out of the handoff.
- `.github/workflows/{backend-tests,frontend-tests}.yml` define CI. `TESTING.md` documents disposable test database boundaries and existing commands.
- `teyvatcore_schema.sql` and `teyvatcore_merge_day4.sql` are historical extended-schema and merge artifacts. Review prerequisites and intent before any use.
- `README.md`, `AGENTS.md`, `PROJECT_GUIDE.md`, `REBRAND.md`, and `backend/{MANAGER,RECOMMENDATIONS,GEMMA_ANALYST}.md` describe workflows, architecture and history. Some older descriptions predate the current Staffing integration.
- `SkillPool_Development_Roadmap_Phase4_to_Phase9.md`, `TeyvatCore_PM_Requirements.md`, and `TEYVATCORE_CONTEXT.md` preserve proposals and historical context. Treat registered routes and callers as authority for current features.
- `LICENSE` defines personal-use and transfer terms. The workspace already contains local changes, including untracked sources. Do not revert them or assume a Git revision contains the complete current application.
