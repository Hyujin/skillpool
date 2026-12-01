# SkillPool architecture

## Processes and entry points

The backend is a modular FastAPI monolith. `backend/app/main.py` creates the app, registers authentication, administration, profiles, skills, files, certifications, projects, manager and performance routers, and configures exact trusted CORS origins. GET `/` returns an application message. It does not probe PostgreSQL or Ollama. Requests use SQLAlchemy synchronous sessions and psycopg. `backend/app/core/database.py` constructs the engine and `SessionLocal`. `backend/app/modules/auth/router.py:get_db` yields an ordinary request session. Mutating handlers or services own commits and rollbacks. Analyst operations use separate short-lived read-only PostgreSQL sessions.

`frontend/src/main.tsx` mounts React. `frontend/src/App.tsx:Portal` holds authentication state and routes sign-in, activation, Employee, Manager and Administration workspaces. Managers default to Manager Workspace and administrators default to Administration. Both retain employee self-service. Project tabs cover Overview, Requirements, Staffing, Staffing Progress and Timeline. Separate manager views cover the inbox, capacity, analytics, and performance.

## Authentication and request flow

1. `App.tsx:handleLogin` calls POST `/auth/login`. `login_employee` normalizes email and verifies a stored password hash with pwdlib. Inactive accounts are rejected. Administrators provision accounts for single-use activation. Activation codes are stored as digests.
2. `backend/app/core/security.py:create_access_token` signs a JWT containing `sub`, `exp` and `type=access`. `decode_access_token` validates the configured algorithm, required claims and positive employee ID. The token supplies identity. The current account lookup supplies role and activity.
3. `frontend/src/appIdentity.ts` stores the access token in sessionStorage and migrates the legacy token key. `App.tsx` validates it with GET `/auth/me` at startup. `frontend/src/api/authFetch.ts` injects Bearer authorization and clears the session on 401 or the inactive-account error. Ordinary 403 responses preserve the session. Logout clears browser state.
4. `get_current_employee` checks the token and active account for protected endpoints. Manager APIs require the Project Manager role. Administrator privilege alone grants no manager access. Manager project operations also enforce ownership and manager source. Employee endpoints filter by current employee or employee-created ownership.
5. `managerApi.ts` wraps `authFetch` with typed payloads, structured validation issues and error codes. Employee components generally implement fetch and form state locally. React state and refs hold selection, draft, edit conflict, recommendation and chat state. No separate global state library is configured.

## Data model and boundaries

| Model or schema | Relationships and use |
|---|---|
| `Employee`, `Skill`, `EmployeeSkill` | Unique employee email and catalog identity. Employee-to-skill many-to-many through a unique employee/skill row with proficiency and recorded years. |
| `Certification`, `EmployeeFile` | Many records belong to one employee. Certification stores issuer and dates; file metadata refers to generated disk filenames. File download resolves ownership before disk response. |
| `Project`, `EmployeeProject` | Shared project table distinguishes employee and manager sources. Employee-to-project link stores a role and responsibilities. Extended SQL adds assignment dates, status and allocation. Employee history creates a project and self-link; manager planning saves a brief without staffing it. |
| `ManagerProjectBrief` | One brief per project through a primary-key foreign key. A JSON planning document preserves status, role skill lists and optional planning metadata. `Project.version` is the optimistic concurrency field. |
| `OfficeLocation`, `ProjectSkillRequirement`, `ProjectStaffingRequirement`, `ProjectCriticalPeriod` | Normalized planning projections. Skill projection links to catalog; the staffing projection holds role, seniority and headcount. Role-specific skill lists live in the brief. |
| Profile, activation and performance migrations | Personal details, expiring activation records, role-scoped evaluations, review cycles, and append-only histories are separate from assignment planning. |
| Extended workforce SQL | Employment and availability are keyed by employee; employment refers to office, title, department and optional grade. Assignments and leave provide calendar evidence. SQL also describes profiles, app roles, salary bands, compensation, invitations, approvals and attendance. Their existence in SQL does not imply an active API. |

The ORM in `backend/app/shared/models.py` primarily defines columns and foreign keys. Queries use explicit joins. `service.persist` claims the version, validates and reconciles projections through `synchronize` and `reconcile`, persists JSON and projections in one transaction, and rejects stale writes with 409. Employee history and manager planning have distinct ownership and API contracts.

## Staffing and AI data flow

`ProjectRecommendations.generate` submits saved version, selected role index, allocation and limit. `recommend` verifies ownership/version, `recommendation_repository.load_facts` builds an allowlisted PostgreSQL snapshot, and `rank` applies role eligibility, date-range capacity and ranking. Ineligible employees in the evaluated pool become near matches with explicit hard gaps. Result fingerprints bind project and workforce evidence and normalized criteria. Aggregate eligibility diagnostics come from the full evaluated pool before limit truncation.

`AnalystChat` requests an asynchronous overview per evidence identity, then submits manager turns. `conversation.turn` validates the current evidence, resolves intent and rechecks authorization and snapshot identity before returning. Aggregate blocker and sourcing answers are rendered directly. Other analyzed turns call the typed `AIService` with pseudonymous evidence and a structured output contract. The AI module owns provider transport, timeouts, concurrency, and parsing. The manager module checks selected references and renders facts. `refinements.propose` constrains model output to recognized operations. `apply_refinement` requires confirmation and compares baseline and revised ranking on one snapshot. These operations are read-only. Dependencies flow from manager to AI.

The [HR Workspace roadmap](../HR_WORKSPACE_ROADMAP.md) defines proposed
Stages 11–14 and their boundaries with existing identity, staffing and PPR.

## Configuration and deployment

Compose defines only PostgreSQL 17 with a named persistent volume and loopback host port 5433. Legacy resource names are intentional. Uvicorn and Vite run separately on loopback 8000 and 5173. Vite development requests use a same-origin /api proxy to FastAPI. Separate or built deployments use VITE_API_BASE_URL and exact backend origins via SKILLPOOL_CORS_TRUSTED_ORIGINS. See [deployment guidance](../DEPLOYMENT.md). Runtime uploads live under backend/app/modules/files/uploads and require private persistent storage alongside PostgreSQL. `.env.example` documents PostgreSQL and JWT settings by name. No values from the local environment were collected. The local Ollama process is external to Compose. The backend targets loopback port 11434, fixed model `gemma3:4b`, and structured output with no cloud fallback.

Schema artifacts include core ORM metadata, incremental SQL in `backend/migrations/`, historical extended SQL under docs/database where present, and a disposable seed verification schema. `backend/init_db.py` only calls ORM `create_all`. Follow the [ordered migration and reference-data procedure](../../README.md#database-provisioning) for full application initialization. CI defines Python 3.12 and Node 22. See the [status report](DEVELOPMENT_STATUS.md) for deployment and schema risks.
