**DRAFT — PENDING INDEPENDENT REVIEW AND APPROVAL**

# Stage 11 HR architecture and API contract

## Mission 2 implementation status

Mission 2 adds migration 018 for verification snapshots, versioned handoffs and append-only workflow events. Mission 1 scope and one-to-one identity constraints still apply. Scoped HR routes under /hr/personnel/{record_id}/onboarding provide status, history and identity correction, verification, submit and cancel actions. Administrator routes under /administration/account-handoffs provide the pending queue, detail, return/reject, link and provision. Pending decisions are serialized on the personnel and handoff rows. Existing-account linkage also locks the target account and rechecks eligibility. Provisioning uses the account service without its standalone route commit so account, activation grant, link and event are committed together.

## Mission 1 implementation status

Migration 017 implements department scopes, HR-local units, personnel, read-only episode date ranges and append-only audit. It reuses departments and job titles without changing them. The optional employee FK preserves identity continuity; there is no linking or backfill API. Employment episode ranges use a two-expression GiST exclusion constraint and require no extension. No snapshot is published. Actual routes are GET/POST /hr/personnel, GET/PATCH /hr/personnel/{record_id}, GET /hr/organization, GET/POST /hr/organization/units and PATCH /hr/organization/units/{unit_id}. Directory and unit lists use bounded ID cursor pagination; mutations use row locks, optimistic versions and atomic audit. Duplicate references or unit names return 409.

See [field ownership](STAGE11_HR_REQUIREMENTS.md), [workflow rules](STAGE11_HR_WORKFLOWS.md), [security](STAGE11_HR_SECURITY.md) and [delivery gates](STAGE11_HR_IMPLEMENTATION_PLAN.md).

## Model and compatibility

Keep existing employee IDs for accounts, profiles, skills, certifications, assignments, invitations and PPR. Use an HR personnel ID before provisioning and an optional unique employee link afterward. Link against an explicit administrator-confirmed identity; matching work email can suggest a candidate but cannot link or merge automatically. Link an existing account once or provision through the existing secure service within the link transaction. The HR-facing response reveals link and activation status only.

```mermaid
erDiagram
  EMPLOYEES o|--o| HR_PERSONNEL : links
  EMPLOYEES ||--o| EMPLOYEE_PROFILES : owns
  EMPLOYEES ||--o| EMPLOYEE_PROJECTS : staffs
  HR_PERSONNEL ||--o{ HR_EMPLOYMENT_EPISODES : has
  HR_EMPLOYMENT_EPISODES ||--o{ HR_EMPLOYMENT_EVENTS : records
  HR_EMPLOYMENT_EPISODES ||--o{ HR_ORG_ASSIGNMENTS : holds
  HR_PERSONNEL ||--o{ HR_PERSONNEL_REVISIONS : verifies
```

For enrolled records approved HR data is authoritative. Publish a compatibility projection to existing `employee_employment` within the transaction, preserving salary, preferences and other fields Stage 11 does not own. Existing read paths and historical records remain intact. Unenrolled rows keep their existing behavior. An effective-date activation worker would add an operational dependency. Initial delivery instead permits present-day publication, with future plans visibly pending explicit execution once due. Do not materialize future or retrospective facts as current. Prevent active staffing/recommendation decisions from reading stale projections on the effective day by limiting Stage 11 execution to explicit effective-today actions; no unattended scheduled transitions. Use `Asia/Manila` business dates subject to approval, UTC audit timestamps, and half-open effective ranges internally. Preserve each legacy consumer's inclusive end boundary in the projection adapter after checking its date comparisons.

## Proposed relational schema

IDs are generated bigint except FKs to current integer employee and directory IDs. `actor_id` targets `employees.id`. All fields are required unless marked nullable. Operational tables carry `version bigint` and `updated_at timestamptz` on mutable rows. References restrict deletion. No hard-delete API; regulated disposal requires separate controlled policy.

| Table | Columns and keys | Integrity and queries |
|---|---|---|
| `hr_personnel` | PK id, nullable unique employee_id FK, nullable canonical employee_number varchar(40), scope_department_id FK, onboarding_state text, version, created_by actor, created_at and updated_at timestamptz | Unique normalized non-null number; scope/state/id index. Scope exists before organizational assignment. |
| `hr_personnel_revisions` | PK id, personnel_id FK, legal given and family varchar(120) nullable individually, middle varchar(120) and suffix varchar(30) nullable, effective_from date, verified_by actor, recorded_at timestamptz, nullable supersedes_id self-FK | Require at least one name; unique personnel/revision, one successor per revision; index personnel/effective_from/recorded_at. Append replacements with same effective date and explicit supersession. |
| `hr_employment_episodes` | PK id, personnel FK, employment_type text, starts_on date, nullable ends_before/regularized_on date, version, timestamps | Positive duration and valid regularization; proposed PostgreSQL range exclusion per person with vetted btree_gist availability, else serialize overlap validation on the locked personnel row and enforce single writer. Index personnel/start. |
| `hr_employment_events` | PK id, episode FK, effective_on date, from/to status text, reason_code text, nullable evidence_ref text and supersedes_id FK, actor and independent approver FKs, recorded_at timestamptz | Append only; unique supersession; order by effective date and revision chain. Employment state derives from approved events. |
| `hr_org_assignments` | PK id, episode FK, department/title FKs, nullable office FK and supervisor_personnel_id FK, work_arrangement and seniority text, starts_on and nullable ends_before date, actor and approver FKs, recorded_at timestamptz, nullable supersedes_id FK | At most one effective current primary assignment per person. Serialize graph changes and verify no overlapping primary ranges, no self or indirect reporting cycle on any affected dates. Index episode/date, department/date and supervisor/date. Preserve superseded facts; re-use departments, job_titles and office_locations. |
| `hr_org_history` | PK id, department or title FK (exactly one), operation text, previous/new parent FK nullable for department, approved name and active state, effective_on date, actor/approver, recorded_at | Preserve department hierarchy and labels on change; effective-today publication and no destructive catalog operations while referenced. Index object and date. |
| `hr_scope_grants` | Composite PK actor_id and department_id, granted_by actor, granted_at timestamptz, nullable revoked_at | Explicit direct department scope, no inheritance initially. Existing role must also qualify. Scope administration is a separately approved access-management procedure, not a configurable permission engine. |
| `hr_change_requests` | PK id, personnel FK, operation and state text, requester actor, nullable decider actor, expected_target_version bigint, typed bounded proposal jsonb, reason_code, nullable result_code, created_at and decided_at nullable on decision | Shared approval infrastructure for employee corrections and HR proposals. Strict discriminated DTOs, no arbitrary field names or document blobs; partial uniqueness for one open request per subject/operation; index subject/state/id. Protect payload as personnel data. |
| `hr_audit_events` | PK id, personnel FK nullable for catalog, actor FK, action/object type text, object ID, outcome text, correlation UUID, recorded_at timestamptz, bounded metadata jsonb | Indexed target/date and actor/date, append-only. Allowlist changed field names, versions and reason codes. No raw field values. |
| `hr_operation_receipts` | Composite PK actor, operation and idempotency UUID, request digest bytea, result reference, created_at timestamptz | Persist atomically with writes; hash canonical input with server-side secret, return original reference on exact retry after reauthorization, reject key reuse with different input. Purge after approved retry window. |

Reconciliation starts with a read-only inventory and explicitly approved mapping; detect case-insensitive account collisions, employee-number collisions, inconsistent dates, unknown hire dates, missing managers and cycles before writing. Link only verified facts with provenance. Import unknown history as unknown. Each verified import writes an audit event and is resumable. Migrations 004, 013 and 015 are dependencies; preserve 009–012, 014–016 behavior and keep optional 003 independent. No migrations are created here.

## Proposed FastAPI contract

Current routers are registered in [main.py](../backend/app/main.py). The table below preserves the original design proposal. The mission status sections above identify the routes actually implemented so far. Permission shorthand uses the `hr.` namespace. Proposed `self` operations resolve from authenticated identity.

| Method and route | Grant and scope | Request → response / key checks |
|---|---|---|
| GET /hr/personnel | personnel.directory, scoped | q, state, department, cursor, limit 1–50 → approved work-summary page; filter scope first, stable ID keyset, no private-field search |
| POST /hr/personnel | personnel.create, scoped initial department | legal name and scope with idempotency key → 201 record/ETag; verify duplicate candidates without disclosing out-of-scope identities |
| GET /hr/personnel/{id} | personnel.read, scoped | record and verification metadata → 200/ETag; field allowlist |
| POST /hr/personnel/{id}/proposals | personnel.change, scoped | typed personnel edit, onboarding verification or cancellation proposal with expected version → 201 request; no arbitrary patch |
| POST /hr/personnel/{id}/account-link | accounts.provision.manage, verified handoff only | verified handoff ID and link/provision mode → 201 link receipt; only administrator who can access the handoff sees minimal work identity and any newly issued activation code through the existing secure flow |
| GET /hr/personnel/{id}/employment | personnel.read, scoped | optional bounded as-of/history cursor → 200 episodes, events, and organizational assignments; omit restricted separation evidence by default |
| POST /hr/personnel/{id}/employment/proposals | employment.manage, scoped | start, suspend, resume, separate, correct or rehire with typed dates, reason and version → 201 request |
| GET /hr/organization | organization.read, scoped | kind, as-of, cursor/limit → 200 catalog slice; no out-of-scope subordinate counts |
| POST /hr/organization/proposals | organization.manage, scoped | typed catalog or effective assignment proposal, version and date → 201 request; transfer requires both scope checks |
| GET /hr/self/personnel | personnel.self.read, linked self | 200 approved self fields, or 404 if no linked published record |
| GET/POST /hr/self/corrections | correction.self, linked self | paginated own requests or allowlisted field changes/expected version → 200/201; never edits canonical fields directly |
| GET /hr/requests | correction.review, scoped | state, operation, cursor/limit → 200 work queue; withhold request payload outside field grant |
| POST /hr/requests/{id}/decision | correction.review plus domain authority, scoped | approve/reject, reason code, request and target versions → 200 decision and new version; two different actors and neither subject |
| GET /hr/personnel/{id}/audit | audit.read, scoped | action/date/cursor → 200 redacted immutable event page; log audit access |

Use existing bearer/session dependencies. Return 401 under existing authentication contract, 403 for missing grants, 404 for out-of-scope or missing resources, 409 for stale versions, duplicate or invalid transitions, 422 for malformed inputs and 503 for unavailable required schema. Require explicit expected versions on all mutations of existing records, idempotency keys for create/decision/link, and recheck scope and actor after acquiring locks. Lock actor, authorization scope and personnel/current state in a stable order; two-party approval compares the original target version and reevaluates all invariants. Domain update, snapshot projection, audit and receipt commit together. Bind cursors to filters and use current scope on every page.

## Integration ownership

| Classification | Impact |
|---|---|
| Required | Account handoff and ID link, HR personnel scope, effective employment projection, own corrections and directory/catalog receipts |
| Compatibility only | Existing profile editing, skills/certifications, staffing and invitations/consent, owned roster reporting, project history, PPR and audit. Existing records, permissions and scores stay unchanged. |
| Separate business approval | Automatic account restriction, assignment termination or invitation withdrawal, ownership changes on separation, new PPR reviewer policy or episode-aware calculations |
| Deferred | Leave and attendance operations, compensation and payroll, data export, Gemma/analyst access, ATS, configurable roles and HR analytics |
