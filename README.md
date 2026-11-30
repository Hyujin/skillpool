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
| 005 | `backend/migrations/005_manager_invitations.sql` | Required for manager invitation creation after the workforce schema |
| 006 | `backend/migrations/006_invitation_messages.sql` | Adds conversation storage after migration 005 |
| 007 | `backend/migrations/007_invitation_read_cursors.sql` | Adds manager inbox read cursors after migration 006 |
| 008 | `backend/migrations/008_assignment_confirmation.sql` | Adds assignment provenance and explicit employee date consent |
| 009 | `backend/migrations/009_assignment_lifecycle.sql` | Adds terminal assignment metadata and employee-approved change history |
| 010 | `backend/migrations/010_performance_evaluations.sql` | Adds Stage 10 evaluations, templates, reviewer designations, and audit history |
| 011 | `backend/migrations/011_ppr_review_cycles.sql` | Adds explicit review-cycle controls and immutable cycle history after 010 |
| 012 | `backend/migrations/012_ppr_reviewer_authority.sql` | Expands reviewer authority values after 010 and 011, without rewriting reviews |
| 013 | `backend/migrations/013_account_activation.sql` | Adds single-use activation metadata for administrator-provisioned accounts |

See [Account administration](docs/ACCOUNT_ADMINISTRATION.md) for local
administrator initialization, provisioning, activation, and file imports.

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
