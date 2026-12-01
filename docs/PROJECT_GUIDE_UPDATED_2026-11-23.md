# SkillPool: project map and navigation guide

> Historical snapshot. For current setup, access rules, and routes, see the
> [README](../README.md) and [API reference](ai-context/API_REFERENCE.md).

**Start here when you want to know where something lives.**

SkillPool is a workforce skills management and AI-assisted project staffing platform.
This guide describes the **current local source code**, including uncommitted work,
as inspected on **18 November 2026**, with a **23 November 2026 documented update** based on independent technical audits and design decisions. It is a navigation guide, not a deployment
procedure or a live database audit.

This revision updates documentation only. It does not assert that later proposed repairs have landed in the repository. Existing source, configuration, assets, and databases were not changed by this documentation task.

## Contents

1. [The one-minute overview](#1-the-one-minute-overview)
2. [Where do I change or investigate something?](#2-where-do-i-change-or-investigate-something)
3. [Annotated file tree](#3-annotated-file-tree)
4. [Pages, screens, and navigation](#4-pages-screens-and-navigation)
5. [How employee recommendations actually work](#5-how-employee-recommendations-actually-work)
6. [What Gemma does](#6-what-gemma-does)
7. [How saving a Manager project works](#7-how-saving-a-manager-project-works)
8. [Database and API map](#8-database-and-api-map)
9. [Configuration, branding, and local services](#9-configuration-branding-and-local-services)
10. [Tests and screenshots](#10-tests-and-screenshots)
11. [Implemented, planned, and inactive files](#11-implemented-planned-and-inactive-files)
12. [A manageable way to navigate future work](#12-a-manageable-way-to-navigate-future-work)
13. [November 23 status and independent audit](#13-november-23-status-and-independent-audit)
14. [Conversational manager analyst architecture](#14-conversational-manager-analyst-architecture)
15. [Approved direction and staged roadmap](#15-approved-direction-and-staged-roadmap)
16. [Alignment and acceptance rules](#16-alignment-and-acceptance-rules)

## 1. The one-minute overview

There are **three routed frontend pages**, **four sections inside a selected Manager
project**, and **two separate recommendation layers**.

| Part | What it does | Main location |
| --- | --- | --- |
| React frontend | Screens, forms, tabs, comparison rows, loading/error states | [`frontend/src/`](frontend/src/) |
| FastAPI backend | Authentication, authorization, validation, persistence, matching, AI orchestration | [`backend/app/`](backend/app/) |
| PostgreSQL | Employee data, projects, requirements, assignments, leave, and other workforce records | Connection: [`database.py`](backend/app/core/database.py) |
| Deterministic matching | Decides eligibility, scores, capacity, and ordering | [`recommendations.py`](backend/app/modules/manager/recommendations.py) |
| Local Gemma analyst | Selects insights from verified matching evidence | [`analyst.py`](backend/app/modules/manager/analyst.py) |

**The recommendation weights are in the backend. Gemma does not calculate them.**

```mermaid
flowchart LR
    UI[React screens] --> Client[Frontend API client]
    Client --> API[FastAPI routes]
    API --> Save[Project persistence service]
    API --> Match[Deterministic matching]
    API --> Analyst[AI analyst orchestration]
    Save --> DB[(PostgreSQL)]
    Match --> Facts[Read-only workforce repository]
    Facts --> DB
    Analyst --> Match
    Analyst --> Gemma[Local Ollama / Gemma]
```

If you only open a few files first, open these:

1. [`frontend/src/App.tsx`](frontend/src/App.tsx): login and actual page routes.
2. [`ManagerWorkspace.tsx`](frontend/src/features/manager/ManagerWorkspace.tsx): Manager page state and project selection.
3. [`ProjectWorkspace.tsx`](frontend/src/features/manager/ProjectWorkspace.tsx): the four project sections.
4. [`recommendations.py`](backend/app/modules/manager/recommendations.py): matching rules and weights.
5. [`service.py`](backend/app/modules/manager/service.py): saving projects and synchronized requirements.
6. [`analyst.py`](backend/app/modules/manager/analyst.py): the boundary between deterministic facts and Gemma.

## 2. Where do I change or investigate something?

Paths in this table are clickable. Function names are useful editor search terms.

| Your question | Start here | Look for |
| --- | --- | --- |
| Where are recommendation weights? | [`recommendations.py`](backend/app/modules/manager/recommendations.py) | `DEFAULT_WEIGHTS`, `policy()` |
| Which employees enter the candidate pool? | [`recommendation_repository.py`](backend/app/modules/manager/recommendation_repository.py) | `FACTS`, employee/employment `WHERE` conditions |
| Why is someone eligible or only a near match? | [`recommendations.py`](backend/app/modules/manager/recommendations.py) | `rank()`, `gaps`, `missing_requirements` |
| How is free capacity calculated? | [`recommendations.py`](backend/app/modules/manager/recommendations.py) | `capacity()` |
| How are candidates sorted? | [`recommendations.py`](backend/app/modules/manager/recommendations.py) | `sort_key`, `eligible.sort`, `near.sort` |
| Where are request limits and validation? | [`recommendation_schemas.py`](backend/app/modules/manager/recommendation_schemas.py) | `RecommendationRequest` |
| Where is the candidate comparison layout? | [`CandidateComparison.tsx`](frontend/src/components/CandidateComparison.tsx) and [its CSS](frontend/src/components/CandidateComparison.css) | Summary rows, warnings, native evidence disclosures |
| Where is Find Suitable Employees? | [`ProjectRecommendations.tsx`](frontend/src/components/ProjectRecommendations.tsx) | `generate()`, criteria controls, collapse state |
| Where is Analyze with Gemma? | [`GemmaAnalysis.tsx`](frontend/src/components/GemmaAnalysis.tsx) | `analyze()`, loading/unavailable/outdated states |
| What facts does Gemma receive? | [`analyst.py`](backend/app/modules/manager/analyst.py) | `build_bundle()`, `messages()` |
| How are invented AI facts rejected? | [`analyst.py`](backend/app/modules/manager/analyst.py) | `model_schema()`, `validate_analysis()` |
| Where is the local model/timeout configured? | [`local_gemma.py`](backend/app/modules/manager/local_gemma.py) | `MODEL`, `chat_local()`, `GEMMA_TIMEOUT_SECONDS` |
| Where are Manager tabs and project metadata? | [`ProjectWorkspace.tsx`](frontend/src/features/manager/ProjectWorkspace.tsx) | `sections`, project header and tab panels |
| Where is the project creation/editing form? | [`ProjectEditor.tsx`](frontend/src/features/manager/ProjectEditor.tsx) | Fields and requirement collections |
| Where are drafts, save conflicts, and reload guards? | [`useProjectEditor.ts`](frontend/src/features/manager/useProjectEditor.ts) | `save()`, `reloadProject()`, `editorSession` |
| Where is project selection/cross-project isolation? | [`ManagerWorkspace.tsx`](frontend/src/features/manager/ManagerWorkspace.tsx) | `selectedProjectId`, `activeSection`, keyed `ProjectWorkspace` |
| Where are frontend Manager API calls and types? | [`managerApi.ts`](frontend/src/api/managerApi.ts) | `managerApi`, `ManagerApiError`, shared interfaces |
| Where are actual backend Manager endpoints? | [`manager/router.py`](backend/app/modules/manager/router.py) | `@router...`, input schemas, `require_manager()` |
| Where does JSON get synchronized to requirement tables? | [`manager/service.py`](backend/app/modules/manager/service.py) | `persist()`, `synchronize()`, `reconcile()` |
| Where is stale-save protection enforced in PostgreSQL? | [`manager/service.py`](backend/app/modules/manager/service.py) | Conditional `update(Project)` and `Project.version` |
| Where are Employee dashboard panels? | [`Dashboard.tsx`](frontend/src/pages/Dashboard.tsx) | Profile, skills, certifications, experience components |
| Where are login, role routing, and logout? | [`App.tsx`](frontend/src/App.tsx) | `Portal`, `handleLogin`, `handleLogout`, routes |
| Where is the SkillPool name/session compatibility? | [`appIdentity.ts`](frontend/src/appIdentity.ts) | `APP_NAME`, `APP_DESCRIPTION`, token helpers |
| Where is the database connection? | [`database.py`](backend/app/core/database.py) | `DATABASE_URL`, `engine`, `SessionLocal` |
| Where are SQLAlchemy table mappings? | [`models.py`](backend/app/shared/models.py) | Model classes and `__tablename__` |
| Where are screenshots generated? | [`capture.mjs`](frontend/scripts/screenshots/capture.mjs) | Scenario list, viewports, capture and gallery generation |

`frontend/src/api/` is browser-side request code. `backend/app/modules/*/router.py`
is server-side endpoint code. They are different ends of the same HTTP request.

## 3. Annotated file tree

The tree omits dependency folders, Python caches, individual uploads, generated
build files, and individual screenshots. Those are not places to implement features.

```text
fastapi-chatbot/                        Current checkout folder; application is SkillPool
|-- PROJECT_GUIDE.md                    This navigation guide
|-- README.md                           Project introduction and local setup
|-- REBRAND.md                          Branding changes and retained legacy identifiers
|-- TESTING.md                          Existing testing instructions
|-- SkillPool_Development_Roadmap_Phase4_to_Phase9.md
|                                       Future work, not a list of implemented features
|-- .env                                Local secrets; do not copy into documentation
|-- .env.example                        Safe configuration example
|-- compose.yaml                        PostgreSQL 17 service; retained resource names
|-- .github/workflows/
|   |-- backend-tests.yml               Backend pytest CI
|   `-- frontend-tests.yml              Frontend tests, lint, TypeScript/build CI
|
|-- backend/
|   |-- requirements.txt                Python dependencies
|   |-- init_db.py                      Data-changing table initialization utility
|   |-- MANAGER.md                      Manager API/persistence documentation
|   |-- RECOMMENDATIONS.md              Deterministic matching documentation
|   |-- GEMMA_ANALYST.md                 Local analyst contract and safeguards
|   |-- app/
|   |   |-- main.py                     FastAPI entry point and router registration
|   |   |-- core/
|   |   |   |-- database.py             PostgreSQL engine and session configuration
|   |   |   `-- security.py             JWT creation and verification
|   |   |-- shared/
|   |   |   |-- models.py               Shared SQLAlchemy models
|   |   |   `-- schemas.py              Shared Employee/self-service API schemas
|   |   `-- modules/
|   |       |-- auth/router.py          Register, login, current user, get_db dependency
|   |       |-- skills/router.py        Catalog and employee skill CRUD
|   |       |-- certifications/router.py
|   |       |                           Employee certification CRUD
|   |       |-- projects/router.py      Employee-reported project experience CRUD
|   |       |-- files/
|   |       |   |-- router.py           File/avatar upload, listing, download, deletion
|   |       |   |-- cleanup.py          File-maintenance utility
|   |       |   `-- uploads/            Runtime file storage; not UI assets
|   |       `-- manager/
|   |           |-- router.py          Manager authorization, inputs, and endpoints
|   |           |-- service.py         Transactional project/requirement persistence
|   |           |-- recommendation_repository.py
|   |           |                       Allowlisted workforce SELECT snapshot
|   |           |-- recommendations.py Eligibility, capacity, scoring, ranking
|   |           |-- recommendation_schemas.py
|   |           |                       Matching request/response validation
|   |           |-- analyst.py         Safe evidence bundle and AI orchestration
|   |           |-- analyst_schemas.py Strict model-output and analyst API schemas
|   |           `-- local_gemma.py     Loopback Ollama transport and inference limits
|   |-- migrations/
|   |   |-- 001_project_version.sql     Project version/default/positive constraint
|   |   `-- 002_manager_requirement_projections.sql
|   |                                   Requirement tables/columns and width compatibility
|   |-- dev_seed/
|   |   |-- README.md                   Seeder contract and historical verification notes
|   |   |-- dataset.py                  Fictional dataset definitions
|   |   |-- seeder.py                   Explicitly authorized transactional seeding CLI
|   |   |-- validation.py               Dataset consistency checks
|   |   `-- verification_schema.sql     Disposable verification schema fixture
|   `-- tests/
|       |-- conftest.py                 Database target and isolated test fixtures
|       |-- test_auth.py                Authentication
|       |-- test_database.py            Isolation/rollback
|       |-- test_skills.py              Employee skills
|       |-- test_certifications.py      Employee certifications
|       |-- test_projects.py            Employee project experience
|       |-- test_files.py               File endpoints/privacy
|       |-- test_file_cleanup.py        File-maintenance safety
|       |-- test_manager.py             Manager CRUD, validation, projections
|       |-- test_manager_concurrency.py Versioning and independent connections
|       |-- test_manager_projection_migration.py
|       |                               Disposable migration verification
|       |-- test_recommendations.py     Matching, capacity, access, privacy
|       |-- test_analyst.py             Model validation, failures, stale facts
|       `-- test_dev_seed.py            Disposable seeding/rollback/idempotency tests
|
`-- frontend/
    |-- package.json                    Development, test, build, screenshot commands
    |-- index.html                      Browser title, description, favicon reference
    |-- public/favicon.svg              SkillPool icon
    |-- vite.config.ts                  Frontend build/dev server configuration
    |-- vitest.config.ts                Vitest/jsdom setup
    |-- eslint.config.js                Lint configuration
    |-- tsconfig*.json                  TypeScript configuration
    |-- src/
    |   |-- main.tsx                    Mounts React
    |   |-- App.tsx                     Login and protected routes
    |   |-- App.css                     Login/Employee dashboard/shared employee forms
    |   |-- index.css                   Basic global sizing/reset
    |   |-- appIdentity.ts              SkillPool constants and session compatibility
    |   |-- api/
    |   |   |-- authFetch.ts            Authenticated requests and session expiry
    |   |   `-- managerApi.ts           Typed Manager API client/error normalization
    |   |-- pages/
    |   |   |-- Dashboard.tsx           Routed Employee dashboard
    |   |   |-- ManagerDashboard.tsx    Protected Manager entry point
    |   |   |-- ManagerDashboard.css    Manager layout, tabs, forms, state styles
    |   |   `-- SkillsPage.tsx          Existing full-page skills component, not routed
    |   |-- features/manager/
    |   |   |-- ManagerWorkspace.tsx    Collection loading, selection, section state
    |   |   |-- ProjectList.tsx         Search/filter/project overview cards
    |   |   |-- ProjectWorkspace.tsx    Selected project header and four tabs
    |   |   |-- ProjectEditor.tsx       Project form markup
    |   |   `-- useProjectEditor.ts     Draft/save/reload/concurrency state
    |   |-- components/
    |   |   |-- EmployeeProfile.tsx     Profile panel
    |   |   |-- AvatarUpload.tsx        Avatar loading/upload UI
    |   |   |-- SkillsOverview.tsx      Skills panel and add/edit/delete dialogs
    |   |   |-- CertificationsOverview.tsx
    |   |   |                           Certifications panel and dialogs
    |   |   |-- ProjectExperienceOverview.tsx
    |   |   |                           Employee project history and dialogs
    |   |   |-- ProjectRecommendations.tsx
    |   |   |                           Staffing controls, requests, result state
    |   |   |-- CandidateComparison.tsx Desktop comparison/mobile cards/full evidence
    |   |   |-- CandidateComparison.css Comparison-specific styling
    |   |   |-- GemmaAnalysis.tsx        Analyst request and result presentation
    |   |   `-- Certifications.tsx      Empty, inactive file
    |   |-- test/setup.ts               Shared frontend test setup
    |   |-- **/*.test.ts[x]             Tests next to the feature they protect
    |   `-- assets/                     Local assets; several are unused
    |-- scripts/screenshots/
    |   |-- capture.mjs                 Playwright runner and HTML index
    |   |-- fixtures.mjs                Fictional UI-state responses
    |   |-- safety.mjs                  Live-read allowlist and pseudonymization
    |   |-- safety.test.mjs             Screenshot safety tests
    |   |-- demo-login.py               Private demo login/credential helper
    |   `-- README.md                   Screenshot usage and safety details
    `-- screenshots/                    Generated, Git-ignored visual-review artifacts
        |-- index.html                  Current browsable screenshot gallery
        `-- run-*/                      PNGs, per-run index, manifest.json
```

## 4. Pages, screens, and navigation

### Actual browser routes

The route declarations are in [`App.tsx`](frontend/src/App.tsx).

| URL | What opens | Access |
| --- | --- | --- |
| `/login` | SkillPool login form, implemented inside `App.tsx` | Signed-out visitors; authenticated users redirect to their home |
| `/dashboard` | `pages/Dashboard.tsx` | Authenticated users, including managers viewing their employee profile |
| `/manager` | `pages/ManagerDashboard.tsx` | Manager/Admin; employees redirect to `/dashboard` |
| Other paths | Redirect according to session/role | No additional feature page is defined by the wildcard |

There is no active `/skills` page route and no individual project-detail URL.
The file `SkillsPage.tsx` exists, but `App.tsx` does not wire it to a route.

### Employee dashboard

`Dashboard.tsx` composes four panels: `EmployeeProfile`, `SkillsOverview`,
`CertificationsOverview`, and `ProjectExperienceOverview`. `AvatarUpload` is used
inside the profile. Add/edit/delete dialogs belong to these components; they are
not separate pages. Employee project experience is distinct from Manager planning.

### Manager workspace

```text
ManagerDashboard
  -> ManagerWorkspace
       -> ProjectList                    No selected project
       -> ProjectEditor                  Creating a new project
       -> ProjectWorkspace               Selected project; keyed by project ID
            -> Overview                  Saved description and project facts
            -> Requirements              Saved requirements or ProjectEditor
            -> Staffing                  ProjectRecommendations + CandidateComparison
            -> AI Analyst                GemmaAnalysis through ProjectRecommendations
```

`ManagerWorkspace` owns the selected project and section. `ProjectWorkspace`
owns the layout. `useProjectEditor` owns the draft/save lifecycle.

Staffing and AI request controllers remain mounted when changing sections, so
tab switches preserve results and expanded evidence. Switching projects remounts
the keyed workspace, preventing results from another project leaking into it.
The Staffing collapse control hides content without discarding it.

The Manager frontend retrieves projects through **`GET /manager/projects`** and
selects the desired project from that collection. There is no backend
`GET /manager/projects/{id}` endpoint to substitute casually.

## 5. How employee recommendations actually work

### Follow the request

```text
Find Suitable Employees
  -> ProjectRecommendations.generate()
  -> managerApi.recommend()
  -> POST /manager/projects/{id}/recommendations
  -> manager/router.py: project_recommendations()
  -> recommendations.py: recommend()
  -> recommendation_repository.py: load_facts()
  -> recommendations.py: rank(), including capacity()
  -> eligible candidates + near matches + explanations + fingerprints
  -> CandidateComparison renders the existing backend order
```

This request is on demand. Saving a project does not automatically run matching.
The endpoint uses POST to carry criteria, but **does not save recommendations,
create assignments, or change employee allocations**.

### A. Who enters the pool?

The SQL in `recommendation_repository.py` selects active employee accounts with
ACTIVE employment, or missing employment records that need confirmation. Known
non-ACTIVE employment is excluded at this query boundary. Missing employment can
remain a near match; it is not assumed eligible.

This query does not restrict candidates to accounts whose login role is
`employee`; an active Manager account with appropriate workforce records can
also enter the pool. Authentication roles and staffing eligibility are separate.

Only allowlisted staffing fields are retrieved. Salary, private contact details,
birth dates, addresses, medical information, and leave reasons are not selected.
Assignments and leave are retrieved as scheduling facts rather than private notes.

### B. Eligibility is checked before a high score can be useful

In `rank()`, unmet conditions become `missing_requirements`:

- Known employment/hire/separation dates must cover the project period.
- Required seniority must be met.
- Work arrangement must be compatible. Non-remote office/location matching is
  case-insensitive against a known active office's city, code, or name, not fuzzy
  geographic matching.
- Mandatory skills for the selected role must meet the requested proficiency and
  any role-specific minimum years. Project technologies remain overview data.
  For legacy projects with unmapped project skills, a manager must review and
  save the selected role before matching.
- Explicitly requested certifications must match title/issuer and remain valid
  throughout the project.
- Availability declarations and calculated minimum capacity must support the request.
- Unknown overlapping scheduling data can require confirmation.

Employees already linked to the same project are skipped, rather than suggested
for another assignment to it. Completed/Cancelled projects cannot request matching.

**No gaps -> eligible. Any gaps -> near match.** A high technical fit score does
not override this classification. Missing PPR ratings are not used as negative
evidence; PPR is not part of this scoring engine.

### C. Where the weights live

Open [`recommendations.py`](backend/app/modules/manager/recommendations.py):

```python
DEFAULT_WEIGHTS = {"skills": 60, "experience": 20, "seniority": 15, "certifications": 5}
```

`policy()` reads supported environment overrides:

| Setting | Default | Meaning |
| --- | --- | --- |
| `MATCH_WEIGHT_SKILLS` | 60 | Relative weight of recorded skill proficiency |
| `MATCH_WEIGHT_EXPERIENCE` | 20 | Relative weight of recorded skill experience |
| `MATCH_WEIGHT_SENIORITY` | 15 | Relative weight of seniority |
| `MATCH_WEIGHT_CERTIFICATIONS` | 5 | Relative weight of explicitly required certifications |
| `MATCH_EXPERIENCE_TARGET_YEARS` | 5 | Experience scoring benchmark when a skill has no explicit minimum |

These settings are already supported by the code; this guide does not add them
to `.env` or change their values.

Absent criteria are removed and the remaining weights are renormalized. For
example, with skills and a specific seniority but no required certifications,
the weights become approximately **63.16% / 21.05% / 15.79%**. With skills but
seniority `Any` and no certifications, they become **75% skills / 25% experience**.

Within the skill and experience components, mandatory skills carry weight **2**
and secondary skills weight **1**. This is separate from the outer 60/20/15/5 weights.

The component calculations are also in `rank()`:

- Proficiency uses Beginner=1, Intermediate=2, Advanced=3, Expert=4; the recorded
  level/requested level ratio is capped at 1.
- Experience compares recorded years against a stored minimum, or the five-year
  benchmark, capped at 1. Missing recorded years do not become invented experience.
- Seniority compares the recorded level with the requested level, capped at 1.
- Certification score is the proportion of explicitly required certificates matched.
- Final technical fit is `100 * weighted sum of applicable components`.

Minimum experience is currently read from
`project_skill_requirements.min_years_experience`; the Manager editor does not
offer a minimum-experience input. The five-year fallback is a scoring benchmark,
not an automatic five-year hard eligibility requirement.

The frontend displays backend scores; it does not recalculate or re-sort them.
Refresh matching and AI results after changing scoring configuration.

### D. Capacity is a date-range calculation

`capacity()` examines weekdays across the entire project period:

1. Add valid overlapping ACTIVE assignment allocations for each working day.
2. Calculate remaining percentage capacity for each day.
3. Approved leave makes capacity zero on those days.
4. Unknown/invalid overlapping assignment facts are treated conservatively and flagged.
5. Return minimum and average capacity, leave-day counts, and important-period warnings.

Pending leave creates warnings; it does not reduce daily capacity in the same way
as approved leave. An old availability declaration produces a freshness warning.
Holidays, individual shift schedules, and a full workforce calendar are not modeled.

### E. Ranking and result limits

- Eligible: technical fit descending, then minimum capacity descending, then employee ID.
- Near matches: fewer unmet requirements first, followed by the same score/capacity/ID order.
- `limit` applies separately to the eligible and near-match lists; counts describe
  the full evaluated pool. The current UI requests 10 per list.
- Gemma uses at most 10 candidates from the combined returned shortlist, taking
  eligible candidates first.

Important limitations: project skills apply across staffing roles; job-title
equivalence is not inferred. Separate role requests are independent shortlists,
not an optimized combined team or reservation of available capacity.

## 6. What Gemma does

The independent AI path is:

```text
Analyze with Gemma
  -> GemmaAnalysis.tsx
  -> managerApi.analyze()
  -> POST /manager/projects/{id}/recommendations/analysis
  -> analyst.py: authorize, snapshot, build_bundle
  -> local_gemma.py: Ollama /api/chat
  -> analyst.py: validate_analysis, recheck current facts
  -> structured assessment, strengths/cautions, gaps, clarification questions
```

The request includes the expected project version and matching criteria, plus
`workforce_fingerprint` and `criteria_fingerprint` from matching. Changed project,
workforce, or criteria facts produce HTTP 409 rather than silently using stale data.

Gemma receives pseudonyms such as `C01`, controlled numeric/enum evidence, and
allowed evidence references. It does not receive employee names/emails, project
or client names/descriptions, private HR fields, or arbitrary employee-entered prose.

The model selects from permitted evidence. The server validates candidate IDs,
reference ownership, output shape, and allowed assessments/questions, and renders
approved evidence into the response. Gemma cannot change eligibility, rankings,
scores, capacity, assignments, or allocations.

The relevant files were deliberately separate in the November 18 baseline. See Section 14 for the newer conversational architecture:

| File | Responsibility |
| --- | --- |
| [`analyst.py`](backend/app/modules/manager/analyst.py) | Orchestration, pseudonymous bundle, validation, freshness rechecks |
| [`analyst_schemas.py`](backend/app/modules/manager/analyst_schemas.py) | Strict AI selection schema and public analyst response |
| [`local_gemma.py`](backend/app/modules/manager/local_gemma.py) | Fixed loopback transport, model, timeout, token/input/output/concurrency limits |
| [`GemmaAnalysis.tsx`](frontend/src/components/GemmaAnalysis.tsx) | Display and request lifecycle only |

The configured model is `gemma3:4b`, contacted at `127.0.0.1:11434` (reconfirmed in the November 23 audit). The default
inference timeout is 60 seconds (`GEMMA_TIMEOUT_SECONDS`, supported range 1-120).
No proxy, external redirect, cloud fallback, or automatic retry is used. A slot
limits inference to one active call per API worker, not a global cross-process queue.

Database read transactions are closed before inference. Authorization and facts
are checked again afterward. Model failure/timeout/invalid output returns the
unavailable state and preserves deterministic results. AI is never automatic on save.

## 7. How saving a Manager project works

### Frontend responsibilities

[`ProjectEditor.tsx`](frontend/src/features/manager/ProjectEditor.tsx) contains the
form. [`useProjectEditor.ts`](frontend/src/features/manager/useProjectEditor.ts)
contains the behavior:

- Capture the project's version when opening the editor.
- Confirm before discarding a dirty draft.
- Block a second save and switching editors during a pending save.
- Include the captured version on updates; omit it on creation.
- Preserve drafts on HTTP 409; reload only with confirmation.
- Ignore responses belonging to an older/unmounted editor session.

Do not move this logic into CSS or bypass it when adding a new action button.

### Backend responsibilities and sources of truth

`manager/router.py` validates/authorizes requests and delegates writes to
`service.persist()`. That service owns the transaction.

| Data | Authoritative representation |
| --- | --- |
| Project identity, creator, name/client/description, dates, version | Core `projects` columns |
| Manager-editable planning requirements, including planning status/arrangement/location | `manager_project_briefs.details` JSON |
| Normalized skill/staffing/critical-period rows and extended project planning fields | Synchronized projections of the Manager brief |
| Employee assignments, allocations, invitations | Independent records; not changed by a Manager planning save |

On update, an owner-scoped atomic conditional PostgreSQL UPDATE claims the current
version and increments it. A stale request gets HTTP 409 before child requirements
are changed. Project columns, brief JSON, and normalized projections commit or
roll back together, including across separate application processes.

`synchronize()` maps the planning fields. `reconcile()` matches existing requirement
rows and preserves IDs/normalized-only metadata when matching is unambiguous.
Omitted collections are preserved; explicit empty arrays mean intentional clearing.
Ambiguous duplicates/replacements are rejected rather than guessed.

These safeguards are why a project editor change can involve a form, hook, request
schema, persistence service, model, and tests even though it appears to be one screen.

## 8. Database and API map

### Where database definitions live

[`shared/models.py`](backend/app/shared/models.py) currently maps these 12 tables:

| Area | ORM-mapped tables |
| --- | --- |
| Identity and skills | `employees`, `skills`, `employee_skills` |
| Employee attachments/certifications | `employee_files`, `certifications` |
| Projects/history/planning | `projects`, `employee_projects`, `manager_project_briefs` |
| Locations and requirement projections | `office_locations`, `project_skill_requirements`, `project_staffing_requirements`, `project_critical_periods` |

Core connections: employees link to skills through `employee_skills`; employees
link to projects through `employee_projects`; Manager planning has a brief and
requirement rows tied to a project. `projects.created_by` determines Manager ownership.
The project `source` distinguishes Manager planning from employee-created history.

The workforce repository also reads extended tables such as `employee_employment`,
`employee_availability`, `job_titles`, and `leave_requests` directly through SQL.
**The ORM file is not a complete inventory of the extended database.** Running
`Base.metadata.create_all()` alone is not a complete workforce-dataset installation.

Authentication/Manager permission currently uses `employees.role`. The presence
of extended role/reference tables does not mean they drive the current login policy.

### Endpoint groups

Registration is in [`app/main.py`](backend/app/main.py); each module's `router.py`
contains its routes. Local interactive API documentation is normally at
`http://127.0.0.1:8000/docs`, with the contract at `/openapi.json`.

| Area | Endpoints | Main server file |
| --- | --- | --- |
| Authentication | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` | [`auth/router.py`](backend/app/modules/auth/router.py) |
| Skill catalog and employee skills | `GET /skills`; GET/POST `/skills/me`; PATCH/DELETE `/skills/me/{employee_skill_id}` | [`skills/router.py`](backend/app/modules/skills/router.py) |
| Employee certifications | GET/POST `/certifications/me`; PATCH/DELETE `/certifications/me/{certification_id}` | [`certifications/router.py`](backend/app/modules/certifications/router.py) |
| Employee project experience | GET/POST `/projects/me`; PATCH/DELETE `/projects/me/{project_id}` | [`projects/router.py`](backend/app/modules/projects/router.py) |
| Employee files/avatar | GET/POST `/employees/me/files`; GET/DELETE `/employees/me/files/{file_id}` | [`files/router.py`](backend/app/modules/files/router.py) |
| Manager project collection | GET/POST `/manager/projects` | [`manager/router.py`](backend/app/modules/manager/router.py) |
| Manager project update | `PUT /manager/projects/{project_id}` | Same Manager router; transaction in `service.py` |
| Matching | `POST /manager/projects/{project_id}/recommendations` | Manager router -> `recommendations.py` |
| AI analyst | `POST /manager/projects/{project_id}/recommendations/analysis` | Manager router -> `analyst.py` |

Manager and Admin roles pass the Manager role check, but these project endpoints
remain owner-scoped. Being Admin is not an automatic all-project visibility bypass.

### Data-changing utilities are separate from reading the app

- `backend/init_db.py`: creates missing ORM tables if explicitly executed.
- `backend/migrations/001_project_version.sql`: project version schema support.
- `backend/migrations/002_manager_requirement_projections.sql`: projection schema compatibility.
- `backend/dev_seed/seeder.py`: explicit seeding CLI with target/confirmation safeguards.
- `backend/app/modules/files/cleanup.py`: file maintenance; inspect its contract before executing it.

Do not run these utilities to refresh a screen, generate documentation, or repair
a recommendation that only needs new criteria. No such commands ran for this guide.

## 9. Configuration, branding, and local services

| Setting or service | Source/location |
| --- | --- |
| Display name, description, browser token adapter | [`appIdentity.ts`](frontend/src/appIdentity.ts) |
| Browser title, metadata, icon reference | [`frontend/index.html`](frontend/index.html) |
| Favicon | [`frontend/public/favicon.svg`](frontend/public/favicon.svg) |
| API name/description/CORS/router registration | [`backend/app/main.py`](backend/app/main.py) |
| PostgreSQL target | [`backend/app/core/database.py`](backend/app/core/database.py) |
| JWT configuration | [`backend/app/core/security.py`](backend/app/core/security.py) |
| Local secret values | Root `.env`; safe key examples in [`.env.example`](.env.example) |
| PostgreSQL container/volume | [`compose.yaml`](compose.yaml) |
| npm commands | [`frontend/package.json`](frontend/package.json) |
| Matching policy environment settings | `recommendations.py: policy()` |
| Model and inference limits | `local_gemma.py` |

The configured local addresses are frontend `5173`, backend `8000`, PostgreSQL
`5433`, and Ollama `11434`. These are configuration references, not a claim that
every service was contacted or is running during this documentation request.

The application is SkillPool, while the development database remains `teyvatcore`
and the dedicated test database remains `teyvatcore_test`. Compose resource names,
seed ownership markers, and credential fallbacks also retain audited legacy
identifiers. See [REBRAND.md](REBRAND.md) before changing any of them.

Frontend styling is split by responsibility:

- `src/App.css`: login, Employee dashboard, employee dialogs/forms, avatar styles.
- `src/pages/ManagerDashboard.css`: Manager workspace, tabs, editor, criteria, analyst states.
- `src/components/CandidateComparison.css`: comparison rows, mobile cards, evidence sections.
- `src/index.css`: small global reset/sizing rules.

The mobile employee overflow fix is in `App.css`: a `minmax(0, 1fr)` mobile grid
column and wrapping `.dashboard-panel .skills-item-header` rows.

## 10. Tests and screenshots

### Which tests protect which behavior?

| Behavior | Test file(s) |
| --- | --- |
| Manager project validation, ownership, synchronized requirements, rollback | [`test_manager.py`](backend/tests/test_manager.py) |
| Version conflicts and independent PostgreSQL connections | [`test_manager_concurrency.py`](backend/tests/test_manager_concurrency.py) |
| Projection migration | [`test_manager_projection_migration.py`](backend/tests/test_manager_projection_migration.py) |
| Weights, eligibility, capacity, privacy, matching order | [`test_recommendations.py`](backend/tests/test_recommendations.py) |
| AI grounding, malformed output, stale facts, transport failures | [`test_analyst.py`](backend/tests/test_analyst.py) |
| Demo dataset consistency/idempotency/rollback | [`test_dev_seed.py`](backend/tests/test_dev_seed.py) |
| Employee self-service/backend auth/files | Other `backend/tests/test_*.py` files in the tree |
| Session compatibility | [`appIdentity.test.ts`](frontend/src/appIdentity.test.ts) |
| Login and role-based routing | [`App.manager.test.tsx`](frontend/src/App.manager.test.tsx) |
| Project creation/editing, drafts, save/reload conflicts | [`ManagerDashboard.test.tsx`](frontend/src/pages/ManagerDashboard.test.tsx) |
| Selection, tab state, cross-project late responses | [`ManagerWorkspace.test.tsx`](frontend/src/features/manager/ManagerWorkspace.test.tsx) |
| API error normalization and request contracts | [`managerApi.test.ts`](frontend/src/api/managerApi.test.ts) |
| Recommendation request lifecycle and stale results | [`ProjectRecommendations.test.tsx`](frontend/src/components/ProjectRecommendations.test.tsx) |
| Missing evidence, preserved rank, comparison/disclosures | [`CandidateComparison.test.tsx`](frontend/src/components/CandidateComparison.test.tsx) |
| AI loading/cancellation/error/stale responses | [`GemmaAnalysis.test.tsx`](frontend/src/components/GemmaAnalysis.test.tsx) |

Frontend tests use Vitest/Testing Library with mocked API responses. They do not
require PostgreSQL. Normal commands from `frontend` are `npm test`, `npm run lint`,
and `npm run build`. The last command performs TypeScript checking and Vite build.

Backend fixtures are in `backend/tests/conftest.py`. They use `teyvatcore_test`
and support `TEST_POSTGRES_PORT`. Optional PostgreSQL tests require
`TEST_DISPOSABLE_POSTGRES=1`; seed-verification integration also requires
`SEED_VERIFICATION_FRESH=1`. These flags belong to a fresh disposable test server,
not an instruction to modify an existing database. Do not run bare pytest against
port 5433 just because a generic example exists in an older document. Read the
target safeguards in [TESTING.md](TESTING.md) and `conftest.py` first.

### Screenshots are visual evidence, not all live data

From `frontend`, `npm run screenshots` runs the separate Playwright tooling.
`npm run screenshots:check` runs its Node safety tests. The current runner has
38 scenarios at 1440px, 768px, and 390px: 114 captures on a fully successful run.

- `capture.mjs`: scenario list, widths, state readiness, capture, manifests, gallery.
- `fixtures.mjs`: fictional recommendations, analysis, dialogs, empty/error/loading states.
- `safety.mjs`: allowlisted real reads and screenshot-facing pseudonymization.
- `demo-login.py`: private credential lookup/login helper; do not run it directly to print a token.
- [`screenshots/index.html`](frontend/screenshots/index.html): latest local gallery.
- `screenshots/run-*/manifest.json`: captured/skipped/failed states and overflow measurements.

The runner authenticates with the authorized demo login and captures sanitized
read-only snapshots. Recommendation/Gemma/transient state screenshots use labeled
fixtures. It blocks live mutations and does not exercise actual save completion.
Old run folders are retained; inspect the latest index for current visual review.
See the [screenshot README](frontend/scripts/screenshots/README.md) for exact prerequisites.

### GitHub Actions

`backend-tests.yml` runs backend pytest against its CI PostgreSQL service.
`frontend-tests.yml` runs lint, Vitest, TypeScript checking, and Vite build.
The current workflows do not automatically run the local screenshot runner, real
Gemma inference, or all opt-in disposable migration/seed tests.

## 11. Implemented, planned, and inactive files

### Implemented now

- Login/JWT sessions and Manager/Admin versus Employee route protection.
- Employee profile/avatar, skills, certifications, and self-reported project experience.
- Owner-scoped Manager project planning, requirement synchronization, optimistic concurrency.
- On-demand deterministic recommendations, capacity estimates, eligible/near-match comparison.
- On-demand local Gemma analyst with strict evidence validation and stale-fact checks.
- Responsive project workspace, evidence disclosures, Staffing collapse control.
- Automated frontend/backend regression coverage and screenshot review tooling.

### Roadmap, not current functionality

[`SkillPool_Development_Roadmap_Phase4_to_Phase9.md`](SkillPool_Development_Roadmap_Phase4_to_Phase9.md)
describes proposed team composition, Manager assignment management, workforce
calendar, analytics, production-readiness work, and portfolio presentation.
Existing assignment/leave/attendance tables do not mean those Manager screens or
workflows already exist. There is no Manager recommendation-to-assignment action yet.

Some earlier documents reuse the word "Phase" or "Stage": matching Phase 1,
Gemma Phase 2, and Manager UX Stages 1-3 describe different workstreams. Navigate
by feature/file responsibility rather than assuming all numbering is one sequence.

### Existing files that are not active features

- `pages/SkillsPage.tsx`: a component exists, but no route imports it.
- `components/Certifications.tsx`: empty; the active panel is `CertificationsOverview.tsx`.
- `frontend/Avatar.css`: outside `src`; no import from the current source was found.
- `backend/tests/test_skills.py.bak`: backup file, not the active pytest test module.
- `frontend/src/assets/hero.png`, `paicat.png`, `react.svg`, `vite.svg`: no imports
  from the inspected current frontend source; do not confuse their presence with a UI feature.
- `.venv/`, `node_modules/`, `dist/`, caches, uploads, and screenshot runs are
  environments/runtime/generated content, not additional application layers.

Nothing in this list was deleted, moved, or cleaned up while generating the guide.

### How to use the existing documentation

| Document | Purpose |
| --- | --- |
| [`README.md`](README.md) | Project introduction and local orientation |
| This guide | Current architecture and where to navigate |
| [`backend/MANAGER.md`](backend/MANAGER.md) | Manager contract and persistence details |
| [`backend/RECOMMENDATIONS.md`](backend/RECOMMENDATIONS.md) | Matching policy/integration details |
| [`backend/GEMMA_ANALYST.md`](backend/GEMMA_ANALYST.md) | Analyst privacy, schema, and failure behavior |
| [`TESTING.md`](TESTING.md) | Testing details; apply disposable-database safeguards |
| [`backend/dev_seed/README.md`](backend/dev_seed/README.md) | Seeder contract and earlier run reports |
| [`frontend/scripts/screenshots/README.md`](frontend/scripts/screenshots/README.md) | Visual capture tooling |
| [`REBRAND.md`](REBRAND.md) | Compatibility identifiers, rebrand file list, future rename plans |
| Roadmap document | Proposed future work |

Earlier implementation reports can contain historical wording such as "not yet
seeded" or past test/record counts. They are not live status dashboards. This guide
does not inspect the database or rerun tests to refresh those numbers.

## 12. A manageable way to navigate future work

For each change, identify the relevant layer before expanding the scope:

1. **Appearance only:** start at the owning component and its scoped CSS.
2. **New user interaction:** inspect the component, state owner/hook, and frontend tests.
3. **New data on an existing screen:** check `managerApi.ts`, the backend response
   schema, and the repository/query before designing a new endpoint.
4. **Different matching behavior:** inspect `policy()`, `rank()`, or `capacity()`
   and `test_recommendations.py`; changing Gemma prompts will not change rankings.
5. **Different AI explanation:** inspect the evidence bundle, strict schema,
   validation, and `test_analyst.py`; preserve deterministic authority.
6. **Changed project persistence:** inspect `service.py`, version guards,
   projections, rollback tests, and whether a separate migration is needed.

Most everyday Manager work is concentrated in **`frontend/src/features/manager/`**,
the three recommendation/analyst comparison components, and
**`backend/app/modules/manager/`**. You do not need to understand every file in
the repository to make a focused change in one of those areas.

---

## 13. November 23 status and independent audit

**Evidence boundary.** Sections 1–12 preserve the November 18 navigation baseline; they are not a fresh November 23 repository inventory. This section incorporates the independent November 23 audit, technical handoff, and architectural assessment. All repository claims below are **as last observed in those reports**, not a claim that the latest Codex implementation has been inspected. The roadmap file named in Section 11 was not independently supplied for this revision; its detailed milestones remain authoritative only after direct inspection.

### Status snapshot

| Topic | Evidence-backed status as of the supplied reports | Interpretation |
| --- | --- | --- |
| Core SkillPool purpose | Employee skills, manager project planning, deterministic matching, local evidence-grounded AI | **Aligned** with original product |
| Manager conversational analyst | Multi-turn operation selection, candidate references, comparisons, history, retrieval and fallbacks are present in the audited working tree | **Implemented in progress**, not acceptance-ready |
| Local model | Ollama `gemma3:4b`; November 23 audit references `backend/app/modules/ai/ollama.py` | **Observed configuration**, not an assurance of all runtime environments |
| Manager interface | `AnalystChat.tsx`, `ProjectRecommendations.tsx`, `ManagerWorkspace.tsx` and related styling modified for a wider two-column workspace | **Observed uncommitted UI work**; verify current tree |
| Employee interface | `EmployeeProfile.tsx`, `Dashboard.tsx`, and new dashboard CSS/tests modified or added | **Observed uncommitted UI work**; verify current tree |
| Execution-integrity repair | Five original P0 repros clarified after a patch, but 12 of 29 probes still produced materially wrong answers and 3 over-rejected valid requests | **NO-GO** for untouched evaluation in last independent review |
| Shared validation design | Request-local `RequestIntent` and `ValidatedExecution` with deferred rendering (Alternative B) | **Recommended design**; implementation and acceptance **unverified** |
| Phase 3B grounded response generation | Explicitly off in the focused audits | **Do not enable** as part of current repair |
| Dependency manifest | Audit found `backend/requirements.txt` deleted while CI and README still referenced it; copy under `docs/backend/` did not satisfy those paths | **Reproducibility blocker** until corrected and tested |
| Stage 4 Team Composition | Next product delivery stage; preserve all subjects and scenario/cohort scope | **Active planning direction**, not completed |
| Stage 5 Assignment Management | Not authorized as a consequence of advisory results | **Deferred** pending reliability and write-safety design |

### Independent test evidence and limits

- The latest 29-probe independent review used fictional staffing evidence, a real FastAPI turn endpoint, controlled model selections, and substituted authorization. **Five original cases and nine new cases behaved correctly; 12 new cases produced materially wrong `answered` outputs and three over-rejected valid requests.** Incorrect `answered` outputs also replaced active verified conversation context.
- In that review, **192 focused conversation tests passed**, one live-Gemma test was skipped, and **14 AI-service tests passed**. A **649-passed/36-skipped full backend run was Codex-reported**, not independently rerun by the reviewer. The reserved untouched live-Gemma holdout was not used.
- Earlier reports included **184 passing focused conversation tests**, a historical **636-passed/36-skipped** full backend result, and historical benchmark scores. Do not mix runs or present them as a current acceptance result.
- The reproduced problems are **operation relevance, complete subject binding, and cohort fidelity within authorized fictional data**. The probes **did not establish an authorization bypass**. Real PostgreSQL isolation and live-model generalization were not established by the stubbed probes.

### Known failure classes

1. **Wrong operation:** translation or archive requests can trigger staffing qualifications/ranking; meeting-time or internet-bandwidth requests can trigger staffing capacity.
2. **Cohort widening:** qualifiers such as *below Senior*, *junior employees*, or leading exclusions may be dropped, causing full-pool statistics to be returned.
3. **Lost subjects:** multi-sentence and possessive comparisons can silently reduce a two-person request to one candidate.
4. **Over-rejection:** valid unfamiliar ranking, qualifications, or numeric capacity-threshold requests can be incorrectly clarified.
5. **Context contamination:** a materially wrong `answered` result can become the next verified conversational anchor.
6. **Scenario carryover:** an explicit new employee lookup may inherit an earlier hypothetical allocation; the intended reset/reuse policy still requires an explicit decision.
7. **Old retry receipts:** cached answers created before a new execution guard may need draining or version fencing before claiming complete enforcement.

These are not reasons to discard deterministic matching. They are reasons to enforce **the user's complete objective and scope before any fact-bearing response**.

## 14. Conversational manager analyst architecture

### Current audited navigation map

| Responsibility | November 23 audited location |
| --- | --- |
| Manager turn endpoint and authorization | `backend/app/modules/manager/router.py` |
| Turn orchestration, model-selected operations, deterministic dispatch, response commit | `backend/app/modules/manager/conversation.py` |
| Request wording and candidate/context extraction | `backend/app/modules/manager/conversation_context.py` |
| Prior turns, ordinals, historical references | `backend/app/modules/manager/conversation_history.py` |
| Offered operation keys and local-model interpretation | `backend/app/modules/manager/intent_interpreter.py` |
| Bounded cohort and candidate retrieval | `backend/app/modules/manager/retrieval.py` |
| Candidate projection and request/response contracts | `backend/app/modules/manager/recommendation_schemas.py` |
| Deterministic matching, eligibility, capacity and rank | `backend/app/modules/manager/recommendations.py` |
| Local Ollama transport | `backend/app/modules/ai/ollama.py` |
| Grounded response-generation flag | `backend/app/modules/manager/grounded_response.py` |
| Conversation regression tests | `backend/tests/test_conversation_context.py`, `backend/tests/test_analyst.py` |
| AI transport/boundary tests | `backend/tests/test_ai_service.py` |
| Manager conversational frontend | `frontend/src/components/AnalystChat.tsx` |
| Manager recommendations and analyst layout | `frontend/src/components/ProjectRecommendations.tsx`, `frontend/src/features/manager/ManagerWorkspace.tsx` |

The November 18 `GemmaAnalysis.tsx` and `local_gemma.py` descriptions remain useful historical navigation but **must not be treated as an exhaustive November 23 map**. Confirm which components and transports are actually imported in the latest checkout before editing.

### Non-negotiable authority boundary

- **Gemma:** interprets a question and selects from Python-offered operations or bounded evidence references. It does **not** authorize access, invent candidates, calculate capacity, decide eligibility, or change rankings.
- **Python:** resolves authorized identities and evaluated cohorts, validates complete intent, enforces project access and evidence freshness, computes ranking and capacity, and renders verified facts.
- **Conversation state:** stores only validated subject, objective, cohort, scenario, claim and source-message bindings. A rejected, ambiguous, or unsupported request must not overwrite the last verified answer.
- **Privacy:** the structured analyst bundle uses bounded evidence; the newer interpreter receives the manager's verbatim question, which may include names typed by the manager. Do not claim that all free text is redacted or that all conversational paths use the older pseudonymous-only payload.
- **No assignment side effects:** recommendation and conversation endpoints remain advisory. No staffing answer should create an assignment or change an allocation.

### Proposed execution contract — design, not verified implementation

Use **Alternative B: shared manager-side execution validation with deferred rendering**. Existing routes may propose operations, but they cannot render factual staffing output until the common validator approves the complete request.

```text
User question / typed request
  -> parse complete objective, including multiple objectives
  -> collect every explicit name, alias, pronoun, ordinal and reply reference
  -> preserve full cohort restrictions and exclusions
  -> identify saved or explicit scenario and verified prior context
  -> deterministic route or existing Gemma operation proposal
  -> shared Python validate_execution(...)
       -> approved ValidatedExecution OR targeted clarification
  -> existing deterministic/evidence renderer
  -> authorization and freshness recheck
  -> verify output matches approved bindings
  -> commit only verified conversational context
```

The proposed request-local `RequestIntent` distinguishes supported, unsupported and unresolved parts of the **objective**, **ordered subject set**, **cohort/exclusions**, **scenario**, and **prior context**. `ValidatedExecution` records the authorized operation and complete approved bindings. These are internal contracts; **no public API, database schema, or persistence change is authorized merely by documenting them**.

Apply the same boundary across deterministic, model-assisted, historical, typed-retrieval, legacy-evidence, and factual fallback routes. Check any `unavailable` response that includes factual scenario data; an `answered`-only gate is insufficient. Automatic and one-shot analysis have fixed request-mode objectives; confirmed refinement already has its own typed confirmation boundary. Preserve those distinctions.

**Clarify instead of silently partially answering.** If a required subject, exclusion, scenario, or sub-objective cannot be represented, request that specific missing detail while retaining verified context. A future explicit partial-answer contract would require separate approval.

### Repair scope and explicit non-goals

The approved *direction* is a **small shared validator** and route adapters, reusing existing operation keys, `AnalyticalContext`, `PendingQuestion`, retrieval, renderers, and matching calculations. Do not introduce a second inference call, change recommendation weights, broaden workforce access, rewrite all routing, add persistence, change public contracts, or enable Phase 3B as a shortcut. Treat the handling of historical scenarios and pre-repair cached receipts as decisions to settle before rollout.

## 15. Approved direction and staged roadmap

### Product north star

SkillPool should evolve into a **role-aware, multi-domain enterprise AI assistant** that helps employees develop relevant skills, managers plan staffing, and authorized executives understand workforce capabilities and trends. This is **one user-facing assistant experience with modular, permission-scoped domain capabilities**, not one unrestricted model with direct database access and not three unrelated chatbots.

The architecture vision is **approved for planning**. It does **not** mean that employee or executive AI features have already been implemented or that the current manager analyst should be rewritten immediately.

| User role | Future assistant questions | Required evidence and boundaries |
| --- | --- | --- |
| Employee | “Which skills should I learn next, given my profile and project demand?” | Authorized own profile, verified skills, appropriately aggregated demand, explainable gaps; distinguish historical demand from forecasts |
| Manager | “Who meets this role, how do these candidates compare, and what staffing constraints matter?” | Authorized projects, deterministic recommendations, complete subject/cohort/scenario binding |
| Executive | “Where are our capability shortages and what workforce investments should we prioritize?” | Authorized aggregated workforce evidence, clearly labeled metrics, privacy controls, no unsupported prediction |

### Delivery order

1. **P0 stabilization — immediate acceptance blocker.** Finish and independently verify the shared execution boundary; cover the exposed 29 probes and adjacent valid cases; preserve verified context on rejection; resolve the backend dependency-manifest path; run a clean install and full backend suite on the exact candidate revision. Keep the untouched holdout reserved until the gate passes.
2. **Stage 4 — Team Composition.** Continue read-only composition design while P0 work proceeds. Implement evidence-backed multi-person composition only after the shared guard reliably preserves all candidates, cohort, allocation scenario, and complete objectives. Do not turn separate role shortlists into claimed optimized teams without an approved algorithm.
3. **Reusable assistant foundation — controlled evolution.** Once the manager analyst is stable, identify and extract the smallest reusable conversation, execution-validation, evidence, and authorization contracts. Avoid a premature cross-domain rewrite.
4. **Employee upskilling domain — next AI expansion.** Add role-appropriate guidance grounded in employee skill records and authorized company demand, with clear explanations and no invented job opportunities.
5. **Stage 5 — Assignment Management.** Design explicit confirmation, write authorization, concurrency, capacity revalidation, rollback, and auditability before enabling assignment-changing actions. Its precise sequencing against employee AI expansion should be reconciled with the repository's authoritative Phase 4–9 roadmap; neither is silently declared shipped.
6. **Later roadmap — workforce calendar, analytics, executive intelligence, production readiness, and portfolio presentation.** Preserve the existing Phase 4–9 roadmap's sequencing unless a separately reviewed decision changes it. Executive intelligence needs an approved aggregation and privacy model.

**Roadmap governance:** distinguish **current implementation**, **accepted implementation**, **approved design**, **proposed future capability**, and **deferred work** in every handoff. A proposal is not evidence of a completed feature.

## 16. Alignment and acceptance rules

### Before Codex or a reviewer declares a task complete

1. State which product goal and roadmap stage the task serves. Identify any scope expansion separately.
2. Cite the exact current repository files and revision inspected. Do not confuse a November 18 guide snapshot, a November 23 uncommitted audit, and the present checkout.
3. Report **observed**, **changed**, **tested**, and **proposed** separately. Do not claim implementation from a design memo or passing unit tests alone.
4. For conversation changes, verify the **complete requested operation, all subjects, cohort and exclusions, scenario, prior context, authorization, freshness, final response, and stored context**. A valid staffing fact answering the wrong question is a failure.
5. Run both negative and nearby valid endpoint regressions. Cover deterministic, model, historical, legacy, retrieval, fallback, and retry paths. Count actual inference calls, not only route labels.
6. Do not spend an untouched benchmark to debug exposed failures. After regression and full-suite gates pass, obtain explicit approval before evaluating the reserved set.
7. Verify clean-checkout dependency installation and existing CI paths, particularly `backend/requirements.txt`; never treat a working virtual environment as proof of reproducibility.
8. Preserve the Python/Gemma authority split, project ownership, privacy projections, recommendation math, public API contracts, and Phase 3B-off state unless a separately scoped change is approved.
9. Treat AI suggestions and staffing analyses as **read-only** until explicit write workflows are authorized and independently validated.
10. The independent reviewer should challenge both Codex's implementation and **this guide**. If current repository evidence contradicts this document, report the discrepancy and propose a dated correction rather than silently changing the product direction.

### Open decisions — do not silently assume answers

- Whether a new explicitly named employee resets a prior hypothetical allocation to saved criteria, or can inherit it only through an explicit reference.
- Whether compound requests with one unsupported part always clarify (recommended initially) or use a separately designed partial-answer response.
- How to fence or expire cached retry receipts created before the shared validation contract.
- Whether to stage the dependency manifest, frontend work, and conversation repair as separate acceptance checkpoints.
- How the employee-assistant expansion fits alongside the existing Stage 5 and Phase 4–9 sequence after inspecting the authoritative roadmap.

### Source record for this dated update

- Original `PROJECT_GUIDE.md`, inspected November 18, 2026 (Sections 1–12 retained as historical navigation baseline).
- November 23 operation execution and context-binding audit.
- November 23 P0 independent audit and technical handoff.
- November 23 independent 29-probe **NO-GO** report.
- November 23 Alternative B read-only architectural assessment.
- November 23 product discussion establishing the unified, role-aware assistant as the target vision.

**Document maintenance rule:** update the dated status and architectural sections when a checkpoint is independently verified; do not silently rewrite historical audit results as current facts.
