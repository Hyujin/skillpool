# Stage 11 implementation and acceptance plan

**Closed for local development on December 25, 2026.** The product owner accepted the authorized HR foundation, employment lifecycle through migration 033, Administrator integration, historical reporting corrections, shared dialogs, semantic statuses and cross-workspace visual harmonization.

The [final acceptance matrix](STAGE11_UX_ACCEPTANCE.md) supersedes earlier open gates for local development. The [design system](DESIGN_SYSTEM.md) governs future frontend work. The [development guide](STAGE11_DEVELOPMENT.md) governs local database use. The mission notes below preserve earlier constraints and verification milestones. Unimplemented proposals remain outside this acceptance. No production, Git or Stage 12 authorization follows from closure.

## Targeted employment lifecycle completion

### Phase 2B.6 historical reporting and acceptance

The [decision register](STAGE11_BUSINESS_DECISIONS.md) supersedes the 2B.5 reporting deferral. Apply 033 only after 032 in a separately authorized rollout. Verify the four empty ledgers and compare effective assignments to the original timeline before enabling requests. The [acceptance matrix](STAGE11_PHASE_2B6_ACCEPTANCE.md) records verification and remaining release gates. Earlier mission notes below describe their original milestones.

### Phase 2B.4 employment-based access

Migration 031 activates the shared login and authenticated-request decision in
`employment_authority.py` and `skillpool_account_access(integer,date)`. The
business date uses Asia/Manila. Employment intervals include commencement and
exclude separation. Account activity and existing role permissions remain
independent requirements for every role, including HR and Administrator.
Credentials can be activated before commencement without granting workspace access.

When HR episodes exist, they take precedence over legacy dates even before
staffing reconciliation. A historical episode alone grants no access. Without
episodes, a dated ACTIVE or ON_LEAVE legacy employment record can establish
access under Decision B. Existing staffing restrictions still apply. A linked
prospect without qualifying employment is ineligible. An account with neither
workforce evidence nor explicit technical authorization is unclassified and
blocked. No accounts are automatically exempted.

Administrators inspect `GET /administration/accounts/{id}/employment-access`.
An independent administrator can POST to `/reactivation` or
`/technical-authorization` under the same account path with confirmation and a
reason. Reactivation checks the current episode, employment version, verified
identity, activated credentials and explicit consent to restore disabled activity.
The grant is append-only and valid only for that episode. Earlier tokens cannot
resume a reactivated session. Technical authorization is restricted to reviewed
non-workforce accounts. The existing first-admin bootstrap additionally requires
`SKILLPOOL_BOOTSTRAP_TECHNICAL=1` for an empty installation.

Before separation, scoped HR can inspect `/{episode_id}/separation-dependencies`
under the personnel employment endpoint and record a prospective end or
withdrawal at `/{episode_id}/reporting/{assignment_id}/end`. Prior evidence
remains available. Explicitly ended relationships prevent legacy reviewer fallback.

#### Rollout prerequisites

1. Inventory accounts without qualifying employment, current rehires, disabled
   accounts and reporting intervals that extend into a manager's separation.
   Verify an eligible administrator will remain available. Resolve unknown
   identities through independent review. Preserve legacy records.
2. Back up the target and rehearse recovery. Obtain separate target authorization.
   Apply 029, 030 and 031 in order after 028. Migration 031 is transactional
   one-time DDL. Duplicate execution is rejected. Incompatible reporting intervals
   abort the transaction. Investigate the data before retrying.
3. Coordinate the application cutover with the schema change. Before 031, the
   application retains prior access behavior. Verify login, expired employment
   sessions, rehire grants and manager dependencies before allowing traffic.
   If acceptance fails, restrict traffic and reconcile against the backup in a
   separate environment. An older application can bypass the new access checks.

Phase 2B.3 adds migration 030 after 029. Reporting assignments are immutable, effective-dated records attached to a linked employee's employment episode. Scoped HR records a reason and the reviewed employment version. Effective dates must be prospective and follow the last recorded assignment. The manager must hold an active manager account, have qualifying employment for the entire assignment interval, and be within the HR actor's organizational scope. HR also needs scope over the subject episode and previous manager's recorded department. The schema derives exclusive end dates from the next assignment or episode end. Employment and reporting mutations serialize on a transaction advisory lock, and database guards reject overlapping cycle paths and changes to employment boundaries that would invalidate reporting records. Complete an appropriate prospective reassignment before separating a manager whose reports would otherwise lose coverage.

Individual PPR resolution uses the evaluation period end date. An eligible explicit designation takes precedence, followed by the effective official HR manager. An invalid explicit designation can fall through to a valid official HR assignment. When no official assignment applies, existing designation failure and manager-track legacy restrictions remain in force. A recorded but ineligible official manager blocks legacy fallback. Project-specific reviewer authority and stored evaluation reviewer identities remain governed by existing PPR rules. No legacy reporting data is backfilled. From 033, new lookups include independently approved corrections.

Migration 029 extends the existing historical correction workflow with employment episode classification. The versioned classification correction requires current personnel scope and write access to all departments in the episode's current and audited placement history. It records the original and corrected episode, actor, reason, timestamp, and reviewed version in the existing immutable correction history. The database requires the matching audit entry in the same transaction. The correction updates classification only. Effective dates, placements, account linkage, employee numbers, project assignments, and PPR evidence retain their existing rules.

The Employment page offers classification correction when the API reports migration 029 is available and marks future placements in history using the API's business date. Deploy the migration through the normal versioned process after separate target authorization. The schema change preserves existing records and performs no backfill.

## Official record self-view and employee correction requests

Migration 028 adds requests linked to the authenticated employee, HR personnel record, and reviewed legal-name revision. The Employee workspace shows only the approved self-view fields from the linked HR record. A legacy account receives an empty state. HR can review within current and intake department scope using existing personnel grants. One request may be pending per person. Approval requires the same legal-name revision, rejects the subject as reviewer, and commits the legal-name revision, verification invalidation and decision together. A stale request can be rejected and replaced. Account identity, employee numbers and employment authority are independent of this workflow.

## New-hire official identity

Phase 2B.2 requires a verified current official legal identity revision before commencement or same-identity rehire. The employment service checks the latest evidence under the personnel row lock shared by identity mutations, before creating an episode, placement, employee-number claim or lifecycle event. The employment summary exposes prerequisite status without returning identity values; detailed failure status remains subject to intake scope. A blocked start returns HTTP 409 with code `official_identity_verification_required`. Existing employment history is unaffected. The prerequisite depends on migration 026 and introduces no new schema.

Migration 026 adds append-only legal-name revisions and verification decisions to existing HR personnel. It creates no personnel, identity, or verification rows. Intake may include `official_identity`. The scoped `/hr/personnel/{record_id}/official-identity` endpoint reads current facts and paginated revisions and accepts versioned corrections. Its `/verification` subroute records an outcome for the reviewed revision. Reads require current and intake department scope. Writes recheck both grants and forbid self-editing.

Legal-name fields preserve the documented full representation and optional components. A material edit or a new official verification decision increments the personnel version. Any pending handoff using an older version becomes ineligible for approval. When official identity exists, HR records its current successful verification before verifying the work identity for onboarding. The Administrator handoff uses its existing projection, and completed links and account identity remain intact.

Migration 027 reserves existing legacy numbers without modifying their rows. At first commencement the same transaction records the episode, placement, employee number, and audit event. HR numbers are `EMP-` plus a non-recycling sequence padded to at least six digits. A normalized primary key arbitrates legacy writes and HR allocations. Failed transactions roll back the assignment and may leave sequence gaps. Rehire preserves the original number, and prior commencements receive no backfill. Scoped personnel and employment detail responses expose only HR-issued numbers.

## Mission 4 employment authority

The backend HR package (`backend/app/modules/hr/`) contains personnel, onboarding, employment (including authority confirmation), department scope, and reconciliation exceptions. The shared `employment_authority.py` module owns the employment queries and capability checks consumed by HR, Staffing, and Performance. Manager-owned handover endpoints and their response projection remain in the Manager package.

Administrator-approved account linkage establishes identity. The legacy employment record remains authoritative until scoped HR separately confirms the employment dates on the Employment page. Confirmation requires the latest classified episode and permissions for each department represented in that episode. The action stores its actor, timestamp and reviewed employment version in the append-only reconciliation table and increments the employment version in the same transaction.

Apply migration 021 after 019 and 020 using the established versioned procedure. The migration creates no reconciliation records for existing employees. Once HR authority is confirmed, an inclusive staffing or PPR date range must fit within an applicable HR episode. The stored separation date is exclusive. A review spanning a gap is ineligible for new creation. Existing evaluation records and staffing commitments are retained.

Migration 022 adds resignation notices and project handovers. Recording a notice schedules the effective separation in the same transaction. Other separation categories create handovers without a fabricated notice date. Managers see versioned handover progress for their own projects and can close assignments through the existing assignment action. Manager responses contain the effective end date and assignment information. HR reasons and notice receipt dates stay in the HR workflow. Scoped HR sees progress counts where the episode history is visible.

The Administrator handoff offers an exact-email discovery check and distinguishes ambiguous, already linked, mismatched and ineligible verified-email matches. The discovery result includes only a match state. The finalized link still requires a current verified handoff and separate Administrator confirmation. An existing PPR outside a confirmed HR interval displays a review indicator to users with existing evaluation access. The indicator does not change the workflow or disclose underlying HR dates.

Migration 023 supports corrections to the first day no longer employed on an already closed or scheduled-to-close episode. HR needs current-personnel scope and every department represented in the affected episode. The previous and corrected dates, reason, actor, timestamp and version are preserved. The database still rejects episode overlap and preserves the original separation event. Managers with an existing handover see the corrected date and a review flag. A correction does not alter assignment terms or evaluation outcomes.

Migration 024 uses a separate immutable history for commencement, organizational placement, and separation category. A commencement correction requires explicit verification of the initial department, applicable unit, job title and placement date. The first placement and commencement dates must match. Existing transfer order is preserved, PostgreSQL checks episode overlap, and a deferred constraint verifies the final placement chronology. Current and original department grants are enforced before correction. Original lifecycle events remain in the audit history, and separation-category corrections preserve the original event with a separate effective category correction.

Migration 025 adds the HR Reconciliation exceptions workspace. The queue derives discrepancies from current scope and the source records. HR can record a versioned review acknowledgement with a reason. An unresolved assignment or conflicting employment state stays visible until the authorized source workflow resolves it. A new employment version makes a prior acknowledgement stale. Assignment and PPR views show a review flag only within their existing authorization boundaries and omit underlying HR history. The review queue carries no PPR identifiers, content, or evaluation counts.

## Automatic intake references

Apply migration 020 after 019 through the versioned SQL procedure before deploying the new intake form. Creation uses the existing `POST /hr/personnel` contract with `prospect_name` and `department_id`. Unit and job title remain optional. The response includes `intake_reference`. Older clients may supply a valid explicit reference outside the generated format. The API reserves that format uniformly so callers cannot use creation errors to probe for a reference in another department.

PostgreSQL allocates a noncycling sequence value and uses the Asia/Manila calendar year to form references such as `HR-2026-000001`. A reservation table prevents generated values from colliding across departments, including with historical references in that format. Migration 020 registers existing values without rewriting personnel rows. Sequence gaps are expected after collisions and rollbacks. References stay fixed through onboarding, employment, separation and rehire. Creating a personnel record does not create a login.

## Mission 3 implementation status

Mission 3 extends the existing HR employment episodes with classification, effective-dated placements, and append-only lifecycle events. A separate employment version preserves onboarding verification across employment changes. Apply migration 019 after 017 and 018 through the documented versioned `psql -X -v ON_ERROR_STOP=1` procedure, after separate target authorization and a verified backup. The migration is transactional and performs no legacy reconciliation. If it fails, PostgreSQL rolls back the migration transaction. If an application rollback is needed after a successful rollout, preserve the new history tables and disable the new workflow through the preceding application release.

The HR personnel detail links to the Employment view. Commencement may record an official past date or schedule a future date. Separation uses the first day no longer employed, so a prior episode and rehire can share a boundary under half-open ranges. Transfers and separation require dates on or after the Asia/Manila business date and follow any recorded placements. Scheduled changes take effect by date, with no worker or status rewrite. Rehire requires a prior episode already separated as of the business date. Mission 3 never changes application accounts, project assignments, or PPR records.

Personnel access follows the effective placement. An approved transfer requires authority over its source and destination and changes access when it takes effect. Without a current episode the workspace uses the scheduled placement, the last separated placement, or the intake department when no placement is recorded. Historical grants are unnecessary for current-employment actions. Intake identifiers and onboarding records also require the intake department grant. An actor who loses current scope receives the same absence response as for an unknown record.

History filters by department before pagination. Placements omit onward dates when the next placement is restricted. Events referencing an ungranted placement are omitted, and actor IDs and free-text reasons are withheld from events in partially visible episodes. Whole-episode history is shown only when all its placements are visible. Current summaries can omit the whole-episode start, classification or end when the corresponding placement is restricted. Employment write versions are opaque tokens, and the directory reports employment independently of account linkage. Placement snapshots retain their recorded names. Employment history displays the last employed day and placement history explicitly labels the exclusive end.

Separation follow-up exposes a potential staffing conflict as a boolean and does not reveal project identity. Existing staffing and recurring PPR continue to read `employee_employment`; publishing HR facts to that legacy snapshot, accounting for gaps between episodes in PPR eligibility, and legacy reconciliation require separate review.

The API base is `/hr/personnel/{record_id}/employment`. GET returns dated status, the selected episode and placement, the current employment version, and follow-up flags. GET `/history` pages episodes, placements or events by an exclusive `before` cursor. POST `/commence`, `/rehire`, `/{episode_id}/move`, and `/{episode_id}/separate` require the expected employment version and an effective date. The service uses existing HR personnel permissions and rechecks department grants under transaction locks.

The normal CI suite discovers the lifecycle API tests. A dedicated CI step enables the independent-connection races on the job's disposable PostgreSQL service. To reproduce browser acceptance, clone a freshly bootstrapped disposable test database as `teyvatcore_m3_browser` on a separate loopback port. Set the API database variables, `TEST_DISPOSABLE_POSTGRES=1`, a private fixture password in `STAGE11_BROWSER_PASSWORD`, and `STAGE11_EMPLOYMENT_CLOCK` to a writable temporary file containing `2026-12-04`. Run `python -m tests.stage11_employment_browser` from the backend and start Vite on 55171 with the API on 55180. Then run `node --test scripts/stage11-employment-live.test.mjs` with the usual acceptance URL variables and the same password and clock path. The test clock runs only in the disposable browser process and is restored at the end of the test.

Mission 3 verification on disposable PostgreSQL recorded 1,168 backend passes and two unrelated skips for live Gemma and Windows symlink privileges. All 163 frontend tests passed. The browser scenario verified commencement, transfer, scheduled separation becoming effective, rehire on the same identity, history continuity, and denial of Manager access.

Final scope-policy verification passed 1,168 backend tests with the same two skips, 43 focused backend regressions, 165 frontend tests, and three disposable browser journeys covering lifecycle, onboarding, and intake. Destination-only access and source-only denial were verified across the transfer boundary.

## HR Workspace stabilization

The stabilization pass adds a scoped HR Overview with bounded personnel and unit previews, directory filters backed by the existing query parameters, and clearer intake, organization and onboarding states. Overview does not infer full-roster totals, recency, or department-wide verification and handoff totals from paginated data. Record-level onboarding continues to show verification, handoff, linkage and account activation separately from employment history.

## Mission 2 implementation status

Mission 2 delivers verification, administrator handoff and secure account linkage from Batch 2. Apply 018 after 017, with 013 required for issuing activation grants. Preserve existing department grant provisioning. On a separately authorized rollout use the normal versioned procedure and verify a recoverable backup. Keep HR and Administrator access separate. Employment writes, snapshot publication, employee correction requests, historical reconciliation, and a dedicated employee-facing onboarding view remain future work.

For the Mission 2 live browser test, use the same isolated UI and API ports described below, with migration 018 applied to a fresh disposable browser database. In addition to the fictional HR account, provision `stage11-admin@example.com` as an administrator and `stage11-other@example.com` as HR in a different granted department. Run `node --test scripts/stage11-onboarding-live.test.mjs` using the existing acceptance environment variables.

## Mission 1 implementation status

Mission 1 delivers the safe directory, intake and HR-local unit parts of batches 1–3. Verification and approval, account handoff, employment or transfer writes, projection, employee corrections, audit reads and reconciliation remain future work. Sensitive collection and lifecycle policy proposals remain pending.

### Mission 1 operator notes

Apply migration 017 after migration 004 in the normal versioned migration sequence, with a verified backup and separate authorization for any existing environment. Before enabling access, an authorized database operator must verify the intended active HR identity and department, then explicitly add that actor/department pair to hr_scope_grants. No grants, accounts, units, personnel or episodes are automatically seeded. Revoke access by removing the grant through the same controlled process. An HR account without a grant has an empty directory. Existing employee rows remain unchanged.

For local browser acceptance use a fresh disposable PostgreSQL database initialized with python -m tests.bootstrap_database. Configure an isolated API on 127.0.0.1:55180 trusting the exact UI origin 127.0.0.1:55171, and Vite with VITE_API_BASE_URL pointing at that API. Provision fictional stage11-hr@example.com and stage11-manager@example.com accounts in the fixture, supply their disposable shared password through STAGE11_BROWSER_PASSWORD, and assign the HR identity to Browser Department. Run node --test scripts/stage11-hr-live.test.mjs with SKILLPOOL_ACCEPTANCE_UI and SKILLPOOL_ACCEPTANCE_API set to those origins. Keep credentials outside the repository.

This is a proposed sequence. See [requirements and decisions](STAGE11_HR_REQUIREMENTS.md), [architecture](STAGE11_HR_ARCHITECTURE.md), [workflows](STAGE11_HR_WORKFLOWS.md) and [security gates](STAGE11_HR_SECURITY.md). The accepted authorization-refactor baseline reported 1,137 backend tests passed, 1 skipped, 150 frontend tests passed, 73 mapped operations and 765 HTTP equivalence comparisons. Those are prior results.

| Batch | Dependencies and delivery | Verification, risks and rollback |
|---|---|---|
| 1. Schema, scopes and directory | Approve scope model and minimum fields. Add personnel, revisions, audit, scopes and receipts; central registry gates and strict directory/detail DTOs; wire scoped directory and record shell; document migrations and demo scopes. | Fresh install and upgrade on disposable PostgreSQL with optional 003 absent and a compatibility run with it installed. Validate scopes, duplicate IDs, indexing, empty/no-scope behavior and audit guards. Disable routes on rollback and preserve new records; do not remove applied tables containing data. |
| 2. Onboarding and administrator handoff | Batch 1 and handoff policy. Add typed workflow requests, verification and audited account linkage. Reuse provisioning and activation. Add onboarding checklist and administrator handoff panel; write inventory/reconciliation runbook. | Verify no-account prospect, collision resolution, approved handoff, activation and retry after staged failure via actual browser/API on disposable fixtures. Turn off new handoffs on rollback; retain existing issued accounts and audit events. |
| 3. Employment and organizational history | Batch 2 and effective-date/separation policy. Add episodes, state events, dated organization assignment/catalog history and transactional projection; build lifecycle and organization views and document explicit effective-day operation. | Two-connection tests for overlap and graph changes, historical reports, PPR/assignment preservation and active eligibility boundaries. Before rollout test feature disable with projection retained; document how to pause publication while keeping reads coherent. |
| 4. Corrections and historical access | Batch 3 and field/retention policy. Add employee self-view and typed requests, scoped queue, history UI and authorized audit reads. No new schema beyond workflow/history needs; document redaction and data subject handling. | Check ownership, duplicate requests, independent approval, access revocation, rollback on audit failure, responder secrecy and retention controls. Disable new requests while keeping approved records and prior decisions available to authorized actors. |
| 5. Reconciliation and release gate | Prior batches, explicit backfill authorization, mapping verification and operational readiness. Implement a dry-run/resumable import procedure; prepare role/access check, backup recovery and privacy runbooks. No Stage 12–14 dependency. | Restore-test, compare IDs, counts and values null-safely; reconcile unknowns without fabricated history. Run complete regressions, browser acceptance and dataset-scale queries. Stop publication on discrepancies; preserve approvals and restore using the approved recovery plan if needed. |

## Verification contract

- **Unit:** validate Unicode/mononym and field limits, normalized number, completeness, dates including leap day and month/quarter boundary, unknown record handling, allowed transitions and field selection. Verify rejected fields cannot leak through validation errors.
- **API:** real FastAPI authentication for employee, manager, admin, HR in/out of scope, revoked HR, unknown active and inactive identities. Cover route contract, stable cursor under filters, direct IDs, actor spoofing, idempotency and scope at decision time. Compare existing protected operation mapping and behavior to baseline. Test missing migrations and optional 003 without writing to development.
- **PostgreSQL:** versioned clean and upgraded database, rollback after an injected audit failure, concurrent link/replacement/rehire/transfer and permission revocation with independent connections, range overlap, self/cyclic reporting, original PPR/assignment provenance, in-place legacy compatibility and a restore rehearsal. Check query plans on a synthetic workforce several times current size; forbid per-row directory joins and unbounded scans.
- **Frontend and browser:** reuse the existing Vitest and browser acceptance pattern. Cover keyboard focus, mobile and desktop, dark/light, failed auth/session recovery, paging and filter races, submission conflicts, self corrections, and admin handoff without code disclosure to HR. Run TypeScript, lint and build as part of implementation acceptance.
- **Cross-module:** test recommendation, calendars, assignment consent/confirmation, invitations, profile, authentication and PPR before/after enrollment; exact matched results for unaffected legacy records. Test separated account behavior and review fallback as explicit policy cases.
- **Release blockers:** any unauthorized discovery, audit omission, non-atomic changes, invalid effective interval, data loss, missing migration dependency, activation bypass, or change in approved existing authorization. No live migration without separate authorization and verified backup.

Existing test anchors include [account administration](../backend/tests/test_account_administration.py), [profile](../backend/tests/test_profile.py), [assignment regression](../backend/tests/test_assignment_regression.py), [PPR](../backend/tests/test_performance.py), [authorization](../backend/tests/test_authorization.py), [workspace routing](../frontend/src/App.manager.test.tsx) and [identity helpers](../frontend/src/appIdentity.test.ts). Stage 11 implementation should extend these contracts with real disposable PostgreSQL and browser evidence.
