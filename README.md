# SkillPool

**Workforce skills management and AI-assisted project staffing platform**

SkillPool is an independent, non-commercial portfolio project built with FastAPI,
SQLAlchemy, PostgreSQL 17, React, TypeScript, and Vite.

The [local development database guide](docs/STAGE11_DEVELOPMENT.md) covers
the current Stage 11 schema, operator access and test isolation.
[Stage 11 is accepted and closed for local development](docs/STAGE11_UX_ACCEPTANCE.md).
The [design system](docs/DESIGN_SYSTEM.md) is the authoritative frontend
reference. Reuse its shared components and document the reason for any deviation.

Employees maintain professional skills, certifications, and project experience.
Managers plan projects and staffing requirements, compare deterministic workforce
recommendations, and optionally request evidence-validated analysis from local
Ollama `gemma3:4b`. Recommendations never create assignments automatically.

## Local development

Prerequisites are Git, Python 3.12, Node.js 22, and Docker with Compose or
PostgreSQL 17 with the `psql` client.

```powershell
git clone https://github.com/Hyujin/skillpool.git
cd skillpool
python -m venv backend/.venv
./backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
```

1. Copy `.env.example` to `.env` and configure your existing database password
   and a private JWT secret. For a fresh database, generate both values.
   Start PostgreSQL with `docker compose up -d db` and check readiness with
   `docker compose ps db`. Compose publishes only `127.0.0.1:5433`.
2. Follow [Database provisioning](#database-provisioning) and
   [Initial access](#initial-access) for a fresh database. Use the upgrade
   procedure below for an existing database.
3. The Compose example uses the memory conversation store and skips optional 003. From `backend`, run
   `./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app`.
   Restart an existing backend started without reload after changing API schemas.
4. From `frontend`, run `npm ci` and `npm run dev`. Open `http://127.0.0.1:5173`.

Vite forwards same-origin `/api/` requests to the local FastAPI listener at
`127.0.0.1:8000`. For Dev Tunnels, forward the Vite port and, if Vite rejects
the forwarded host, set `__VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS` to your exact
tunnel hostname before starting Vite. The tunnel serves the frontend and
proxied API together. Keep tunnel access restricted to intended users.

For a separately hosted API, set `VITE_API_BASE_URL` in the frontend
environment before starting Vite or building. Use an HTTPS API URL for an
HTTPS frontend and configure `SKILLPOOL_CORS_TRUSTED_ORIGINS` with the exact
frontend origin on FastAPI. Restart both processes after changing settings.

The existing development database remains `teyvatcore` on `127.0.0.1:5433`.
Users, credentials, volumes, and records are preserved. Compose resource names
also remain compatible. Do not initialize, migrate, or reseed an existing
installation merely to change branding. See [the rebrand plan](docs/REBRAND.md).

The existing fictional demo login remains `demo.employee001@example.com` with
its separately configured password. Passwords are not included in this repository.

## Database provisioning

Before writes, verify the actual endpoint, database name, PostgreSQL system identifier and volume. The existing local `teyvatcore` is already at 033. Do not replay these migrations there.

**Fresh database.** Start PostgreSQL 17 with an empty SkillPool database. Point
the application's database settings and your `psql` connection at that same
database. Use a migration role with the required DDL and temporary-table privileges. The Compose example uses the memory conversation store and skips optional 003. From `backend`, run `python init_db.py` to create the core ORM
tables. The current ORM already creates `projects.version`, so skip 001 on
this path. Then apply the following SQL files using `psql -v ON_ERROR_STOP=1`
and the intended database connection:

| Order | Migration | When required |
| --- | --- | --- |
| 001 | `backend/migrations/001_project_version.sql` | One-time upgrade of older core schemas that lack `projects.version` |
| 002 | `backend/migrations/002_manager_requirement_projections.sql` | Required for manager project projections and office locations |
| 003 | `backend/migrations/003_analyst_conversation_store.sql` | One-time installation before setting `SKILLPOOL_CONVERSATION_STORE=postgres` |
| 004 | `backend/migrations/004_workforce_schema.sql` | Required for recommendations and the Manager AI Analyst, including the default memory store |
| 005 | `backend/migrations/005_manager_invitations.sql` | Required for manager invitation creation after the workforce schema |
| 006 | `backend/migrations/006_invitation_messages.sql` | Adds conversation storage after migration 005 |
| 007 | `backend/migrations/007_invitation_read_cursors.sql` | Adds manager inbox read cursors after migration 006 |
| 008 | `backend/migrations/008_assignment_confirmation.sql` | Adds assignment provenance and explicit employee date consent |
| 009 | `backend/migrations/009_assignment_lifecycle.sql` | Adds terminal assignment metadata and employee-approved change history |
| 010 | `backend/migrations/010_performance_evaluations.sql` | Adds Stage 10 evaluations, templates, reviewer designations, and audit history |
| 011 | `backend/migrations/011_ppr_review_cycles.sql` | Adds explicit review-cycle controls and immutable cycle history after 010 |
| 012 | `backend/migrations/012_ppr_reviewer_authority.sql` | Expands reviewer authority values after 010 and 011, without rewriting reviews |
| 013 | `backend/migrations/013_account_activation.sql` | Adds single-use activation metadata for administrator-provisioned accounts |
| 014 | `backend/migrations/014_ppr_reviewer_designation_history.sql` | Adds append-only designation history using the PPR tables and trigger function from 010 |
| 015 | `backend/migrations/015_employee_self_service_profile.sql` | Creates or extends personal profiles independently of 014 |
| 016 | `backend/migrations/016_ppr_draft_discard.sql` | Adds audited discard using the PPR status check, uniqueness index, and trigger from 010 |
| 017 | `backend/migrations/017_hr_foundation.sql` | Adds department-scoped HR intake, unit references, employment episode reads, and append-only mutation audit. Requires 004. See [Stage 11 setup](docs/STAGE11_HR_IMPLEMENTATION_PLAN.md#mission-1-operator-notes). |
| 018 | `backend/migrations/018_hr_onboarding.sql` | Adds onboarding verification, account handoffs, and append-only events. Requires 017, with 013 required for issuing activation grants. |
| 019 | `backend/migrations/019_hr_employment_lifecycle.sql` | Extends 017 episodes, adds effective-dated placement and immutable lifecycle events, and keeps account and staffing data intact. |
| 020 | `backend/migrations/020_hr_intake_reference.sql` | Adds automatic HR intake references with a PostgreSQL sequence and collision reservations. Preserves existing references. |
| 021 | `backend/migrations/021_hr_employment_authority.sql` | Adds immutable, explicit HR employment reconciliation after verified account linkage. Requires 019. |
| 022 | `backend/migrations/022_hr_project_offboarding.sql` | Adds immutable resignation notice and project handover records. Requires 019. |
| 023 | `backend/migrations/023_hr_employment_corrections.sql` | Adds an immutable correction history and permits an audited correction to a closed episode’s separation date. Requires 019. |
| 024 | `backend/migrations/024_hr_historical_corrections.sql` | Adds audited commencement, placement and separation-category corrections. Requires 023. |
| 025 | `backend/migrations/025_hr_reconciliation_exception_reviews.sql` | Adds immutable review acknowledgements for scoped reconciliation exceptions. Apply after 021–024. |
| 026 | `backend/migrations/026_hr_official_identity.sql` | Adds append-only official legal-name revisions and verification evidence for HR personnel. Requires 017–018. Creates no identity records for existing personnel or accounts. |
| 027 | `backend/migrations/027_hr_employee_numbers.sql` | Reserves existing legacy employee numbers case-insensitively and enables immutable HR numbers at first commencement. Apply after 026. Stops if existing legacy values collide case-insensitively. |
| 028 | `backend/migrations/028_hr_identity_corrections.sql` | Adds version-bound employee legal-name requests and immutable decision history. Apply after 027. Existing personnel and account records are preserved. |
| 029 | `backend/migrations/029_hr_classification_corrections.sql` | Adds audited corrections to employment classification history. |
| 030 | `backend/migrations/030_hr_reporting_assignments.sql` | Adds dated reporting assignments and their end records. |
| 031 | `backend/migrations/031_employment_access.sql` | Enforces employment eligibility and checks existing manager coverage. |
| 032 | `backend/migrations/032_hr_classification_transitions.sql` | Adds independently reviewed classification transitions. |
| 033 | `backend/migrations/033_hr_reporting_corrections.sql` | Adds historical reporting corrections and downstream manual reviews. This is the accepted local baseline. |

For a fresh Compose database, run the following from the repository root.
Use a separate disposable PostgreSQL service and explicit connection settings
when a development database already exists.

```powershell
Push-Location backend
./.venv/Scripts/python.exe init_db.py
if ($LASTEXITCODE) { throw 'ORM initialization failed' }
Pop-Location
foreach ($migration in (Get-ChildItem backend/migrations/*.sql | Sort-Object Name)) {
    if ($migration.Name -match '^00[13]_') { continue }
    Get-Content -Raw -LiteralPath $migration.FullName |
        docker compose exec -T db psql -X -U portal_user -d teyvatcore -v ON_ERROR_STOP=1
    if ($LASTEXITCODE) { throw "Migration failed: $($migration.Name)" }
}
```

For a separate PostgreSQL service, set `SKILLPOOL_POSTGRES_HOST`,
`SKILLPOOL_POSTGRES_PORT`, `SKILLPOOL_POSTGRES_DATABASE`,
`SKILLPOOL_POSTGRES_USER`, and `POSTGRES_PASSWORD` before initialization.
Apply the same files using `psql -h HOST -p PORT -U USER -d NAME
-v ON_ERROR_STOP=1 -f FILE` against that same verified database.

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

### Initial access

An empty schema has no users or workforce reference data. Load an approved
skill catalog and, where applicable, offices, departments, job titles, leave
types and salary bands before using staffing features. Record actual employment,
assignments and availability separately. For example, on a disposable instance
one can insert `skills(name, category)` with values `('Python', 'Engineering')`
and `leave_types(code, name, is_paid)` with values
`('VL', 'Vacation Leave', true)`. Import real reference data from the
installation's approved source. See [demo fixtures](backend/dev_seed/README.md)
for isolated demo data.

Follow [Account administration](docs/ACCOUNT_ADMINISTRATION.md#local-administrator-initialization)
to bootstrap the initial local administrator against the exact database name.
On the 033 schema, creating the initial technical administrator requires explicit operator approval and `SKILLPOOL_BOOTSTRAP_TECHNICAL=1` for the bootstrap process.

For workforce onboarding, follow the [HR guide](docs/STAGE11_HR_USER_GUIDE.md) and [Administrator guide](docs/STAGE11_ADMINISTRATOR_GUIDE.md). Deliver activation codes privately. Activation alone does not grant application access. The account must be active and employment must qualify on the sign-in date. Employee
self-service includes profile editing, skills, certifications and project
experience. Managers can staff owned projects and use capacity and analytics.
Performance supports individual and overall project reviews with separate
reviewer authorities and audit histories.

### Troubleshooting and deployment

- If sign-in reports a network error, check the Vite `/api/` proxy and
  FastAPI's loopback listener. Check the exact frontend origin and HTTPS
  API URL when hosting them separately.
- If personal details or draft discard are unavailable, verify migrations
  015 and 016 on the API's configured database. Only the author's original,
  never-submitted drafts show **Discard draft**.
- For optional AI, run Ollama locally with `gemma3:4b` on port 11434.
  Deterministic matching works independently. See the
  [AI integration notes](docs/backend/GEMMA_ANALYST.md).
- See [architecture](docs/ai-context/ARCHITECTURE.md),
  [deployment guidance](docs/DEPLOYMENT.md), and the
  [roadmap](docs/SkillPool_Development_Roadmap_Phase4_to_Phase9.md) for
  deployment limits and future HR and ATS work.

### Manager employee invitations

Managers can invite candidates from Staffing or look up employees through
**Employee Search** above the Staffing controls. The manager-only directory at `GET /manager/employees`
returns employee names, IDs, and recorded job titles and seniority. `POST /manager/projects/{project_id}/invitations`
validates project ownership and the saved project version and staffing role.
The request records a pending invitation without creating an assignment or
adjusting capacity. Migration 005 retains legacy invitations and adds
role-specific duplicate protection for new pending invitations.

Employees can open **Project Invitations / Inbox** to view their own
invitations via `GET /projects/me/invitations`. The inbox shows up to 100
invitations, prioritizing those awaiting a response.
`PATCH /projects/me/invitations/{invitation_id}` records an `ACCEPTED` or
`DECLINED` response and its timestamp. Acceptance does not create a staffing
assignment or reserve capacity.

Managers open **Sent Invitations** in the selected project's Staffing
workspace. `GET /manager/projects/{project_id}/invitations` lists invitations
sent by that project's owner. The inviting manager and recipient can read and
reply through `GET` and `POST /projects/invitations/{invitation_id}/messages`.
Retries reuse a client message ID. Only pending invitations accept new
messages. Responses keep the conversation available for reading.

The manager-wide inbox uses `GET /manager/invitations` with a status filter,
employee or project search, and pages of 25. Opening a conversation records
the latest employee reply actually loaded through
`POST /manager/invitations/{invitation_id}/read`. Existing employee replies
start unread. Opening an employee inbox or sending a manager reply does not
advance the manager's cursor.

`GET /manager/projects/{project_id}/staffing-progress` uses the saved staffing
brief for headcount. Within each saved role, only the latest invitation per
employee is counted. Removed roles and expired or canceled invitations do
not contribute to progress. Remaining positions are calculated per role and
clamped at zero. Confirmed assignments are the distinct employees with active
assignment records, counted separately from accepted invitations.

### Confirming an assignment

Staffing Progress lists accepted invitations at
`GET /manager/projects/{project_id}/assignment-candidates`. Managers can check
availability through `POST /manager/invitations/{id}/assignment-preview` and
request consent using `PUT /manager/invitations/{id}/assignment-proposal`.
Employees explicitly confirm the proposed dates from their invitation inbox
through `POST /projects/me/invitations/{id}/assignment-dates`.

`POST /manager/invitations/{id}/assignment` rechecks the saved project version,
accepted terms, employee consent, and capacity under project and employee
locks. The original role and allocation carry over. Changing the proposed
dates or saved project version requires fresh consent. Confirmed assignments
appear in Staffing Progress and Employee Project Experience.

### Managing a confirmed assignment

Staffing Progress lists project assignments through
`GET /manager/projects/{id}/assignments`. Managers request edits with
`POST /manager/assignments/{id}/changes`. Employees review the original and
proposed terms through `GET /projects/me/assignment-changes` and respond via
`POST /projects/me/assignment-changes/{id}/response`. Current terms and
capacity remain effective until approval. Edits apply prospectively and
retain the original terms in change history.

`POST /manager/assignments/{id}/finalize` records completion or cancellation.
Both actions release capacity starting on the action date in Manila. Early
completion retains the last effective day before release. Cancellation before
work begins has no effective end date. Both preserve scheduled terms and
invitation provenance. Terminal states cannot be reopened in this phase.

### Owned-project staffing timeline

The project **Timeline** tab uses
`GET /manager/projects/{id}/staffing-calendar?start=YYYY-MM-DD&end=YYYY-MM-DD`.
The endpoint accepts inclusive windows of up to 92 calendar days and checks
project ownership. The UI pages in 28-day windows, marks weekends, and shows
an assignment list on narrow screens. Active assignments use their scheduled
dates. Terminal assignments plot only verified effective dates. Incomplete
records can appear as details without a bar or with an interval whose allocation
is unavailable. Run the responsive browser check
with `npm run test:timeline:browser` from `frontend`.

### Workforce capacity

The manager workspace's **Workforce Capacity** view uses
`GET /manager/workforce-calendar` with inclusive `start` and `end` dates (up to
92 days), `granularity` (`day`, `week`, or `month`), and an optional `cursor`,
`q`, `role` (job title), or `employee_id` (drill-down). The API scopes every
request to employees with an active confirmed assignment on a manager-owned
project that overlaps that window. The employee drill-down returns assignment
details for owned projects and aggregated booked capacity for other projects.
Leave is represented by approved and pending day counts.

The calendar aggregates the same weekday capacity inputs used for staffing.
Page averages weight each applicable employee-working-day equally. Remaining
capacity requires an active account and verified active employment. Existing
bookings remain visible for authorized roster members with unavailable staffing
capacity. Unknown capacity and periods with no applicable working days have
unavailable percentages.

Historical booked allocation requires assignment confirmation provenance and a
complete chain of accepted changes. The calendar applies each change on its
Manila resolution date and stops terminal allocations at the recorded effective
end. A historical bucket with incomplete workload evidence has unavailable
booked allocation. Historical free capacity remains unavailable because current
employment and availability snapshots cannot verify past staffing eligibility.
Historical workload does not expand the active owned-project roster scope.

### Workforce analytics

The manager workspace's **Analytics** view uses
`GET /manager/workforce-analytics?start=YYYY-MM-DD&end=YYYY-MM-DD`. It accepts
inclusive windows up to 92 days in Asia/Manila and returns aggregate data for
the full owned-project roster in that window, independent of calendar pages.
An optional `project_id` narrows the roster and demand to a single owned
project. Capacity still includes all commitments for those roster employees.
The dashboard defaults to the next 30 days and also provides 7-day, 90-day,
and custom windows. Summary percentages use the full window's employee-working-days.

| Report | Definition |
| --- | --- |
| Skills distribution | Distinct roster employees per recorded skill. Skill records are current snapshots. Missing records are reported separately. |
| Certification coverage | The share of roster employees with a recorded issue and expiration range covering the snapshot date. This checks recorded dates only. A missing expiration leaves validity uncertain. Multiple credentials count once per employee. |
| Utilization | Mean confirmed allocation per applicable employee-working-day, including commitments on other projects. Historical allocations use the calendar's verified evidence rules. A week with unknown booking evidence has unavailable utilization. |
| Available capacity | Average and minimum remaining capacity from the same weekday, employment, and leave rules as the calendar. A week with any unverified applicable day has unavailable free capacity. Historical free capacity remains unavailable. |
| Demand versus supply | For each mandatory skill, sum planned role headcounts on open owned projects overlapping the current or future part of the window. Supply counts roster employees who record the skill and have verified positive free capacity on every weekday in the selected window. Employees with uncertain capacity are counted separately when they could otherwise cover the window. |

Demand uses current project plans, including drafts. Incomplete plans are
flagged and past plans are unavailable. Employees and positions can appear
under multiple skills, and planned positions include filled seats. Supply is
unavailable for an empty roster. The report does not match candidates to roles or estimate staffing
shortfalls from these unlike counts. It emits no employee identities,
credential details, leave reasons, or foreign project information. In small
authorized rosters, aggregate values can still reveal an individual contribution,
especially when someone compares overlapping windows.

## Verification and documentation

- For frontend commit and publication approval, follow the [complete frontend CI sequence](frontend/README.md) on the candidate revision.
- Backend: use a fresh disposable PostgreSQL 17 container; see [TESTING.md](TESTING.md).
- Visual review: `npm run screenshots` from `frontend`; see the
  [Playwright instructions](frontend/scripts/screenshots/README.md).
- [Manager workspace and concurrency](docs/backend/MANAGER.md)
- [Deterministic recommendations](docs/backend/RECOMMENDATIONS.md)
- [Local Gemma analyst](docs/backend/GEMMA_ANALYST.md)
- [Demo dataset documentation](backend/dev_seed/README.md)

The intended GitHub repository name is `skillpool`. No repository or remote is
renamed automatically. See [REBRAND.md](docs/REBRAND.md) for approval-gated steps.
