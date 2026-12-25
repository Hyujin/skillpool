# Stage 11 Phase 2B.5 review

**Historical checkpoint.** The [final local acceptance matrix](STAGE11_UX_ACCEPTANCE.md) supersedes the results and open gates below. See the [decision register](STAGE11_BUSINESS_DECISIONS.md) for approved reporting corrections and the [development guide](STAGE11_DEVELOPMENT.md) for database policy. Evidence paths refer to private local files excluded from Git.

## Decision

Recommend acceptance of the implemented Phase 2B.5 scope subject to independent review. The product owner explicitly deferred historical reporting corrections. Overall Stage 11 remains open.

## Initial audit and implementation

The prior [acceptance report](STAGE11_PHASE_2B4_ACCEPTANCE.md) identified four gaps. The 43 existing changed or untracked paths were preserved.

**A. Classification transitions — implemented.** The initial audit found episode-level classification corrections but no transition matrix. The product owner approved any distinct pair in the existing vocabulary, effective today or later with independent scoped HR approval. No automatic regularization occurs.

Migration 032 adds append-only proposals and decisions. A view derives periods from the original classification and approved changes, ending each period at the next start or exclusive episode end. The initial episode value remains available for historical correction. The employment summary resolves the effective classification. The employee official record shows previous, current and scheduled periods across episodes, without HR reasons or reviewer details.

Under `/hr/personnel/{record_id}/employment/{episode_id}`, POST `/classification-requests` with version, classification, effective_on and reason. POST `/classification-requests/{request_id}/decision` with the reviewer's current version and approved boolean. Both return a 201 episode receipt. HR sees the pending request on the employment page. Scoped HR may reject or approve a different user's proposal. The subject cannot mutate their own record.

Implementation decisions follow the existing version and date conventions. Only an active episode with a known baseline can transition. Dates must follow the last classification start to preserve a positive period and precede separation. Only one current proposal can be pending. A changed employment version or a missed effective date invalidates the proposal and allows resubmission. Separation cannot silently erase an approved future change. The new API requires migration 032. No changes were made to the account access decision, employee number or original employment start.

**B. Historical placement — implemented.** Existing placements already support scoped, reasoned corrections. The commencement correction path required a date change to add a missing initial placement. Episode history now includes `initial_placement_missing` when applicable. HR can select **Repair missing initial placement** and confirm department, optional unit, job title and reason. The read-only effective date is the original start.

`POST /hr/personnel/{record_id}/employment/{episode_id}/initial-placement-correction` accepts the same versioned placement payload as the existing placement correction. It returns HTTP 201 with the episode and updated version. It uses existing HR write authorization, self-edit prohibition, current and historical department checks, intake and destination scope, and transaction locks. Invalid dates or blank reasons return 422. Stale versions and duplicate placements return 409. The inserted row and immutable placement correction share a transaction. The audit records the absent original, intake department and inserted snapshot. No commencement, movement, employee number, grant, staffing or evaluation record is rewritten.

**C. Historical reporting — intentionally deferred.** Existing reporting assignments and endings are prospective. The [draft workflows](STAGE11_HR_WORKFLOWS.md) propose scoped HR initiation and independent approval. Final requester eligibility, reviewer eligibility, conflict exclusions and authority over past PPR determinations await formal governance. The product owner requires future corrections to flag affected open reviews and staffing records for manual review, preserving original references and completed PPR decisions. No retroactive API, approval workflow, automatic flagging or historical rewrite was introduced.

**D. Current organizational facts — implemented for the observed mismatch.** The employee official record and HR Personnel already resolve dated placements. The manager invitation directory, recommendation facts and workforce calendar previously read the legacy job title. They now use the latest effective placement in the current episode as of the Manila business date. An active episode with no effective placement returns an unknown title. Without a current episode or placement schema the previous legacy lookup remains available, subject to existing eligibility checks. The calendar's title filter uses the same expression. Scoring weights, eligibility rules, role permissions, PPR period-end reviewer selection and administrative account gates remain unchanged. Staffing assignments retain their recorded role.

## Verification

| Final suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Backend | 1,186 | 0 | 36 |
| Employment access and classification integration subset | 18 | 0 | 0 |
| Backend test names containing concurrent, included above | 20 | 0 | 0 |
| Frontend | 209 | 0 | 0 |
| Authenticated Chrome journey | 1 | 0 | 0 |

The broad suite uses the repository CI baseline through 030, with isolated upgrade fixtures for 031 and 032. The historical suite was not globally switched to 032. Focused counts overlap the broad run.

The 032 tests verify independent review, self-approval denial, employee, administrator and out-of-scope denial, same-day and scheduled transitions, a probationary-to-regular change, immutable decisions, concurrent review, stale proposals, unchanged account and number records, separation boundaries and rehire continuity. A previous episode cannot authorize a new episode. Changing classification did not reactivate a rehired account. The placement race produced a single success and a single conflict. A forced audit failure rolled back the inserted placement. A dated movement updated the roster filter while preserving the original assignment.

The Chrome journey used separate HR, HR reviewer, manager and administrator sessions. It exercised missing placement repair, directory lookup, independent approval, reporting assignments, manager denial, reactivation and subsequent login. Employee history was exercised through FastAPI and React tests. TypeScript and Vite passed via `npm run build`.

On disposable PostgreSQL 17.11 the ordered upgrade succeeded. A separate collision at view creation rolled back both classification tables. After renaming the injected fixture view, reinstallation succeeded with zero proposals, zero decisions and one baseline period per original episode. The migration tests also compared pre-existing placements, episodes, number claims and account grants.

The first roster regression run failed 13 cases because a public-schema check incorrectly enabled placement SQL in isolated legacy schemas. The fix checks the active search path. An initial TypeScript error for a nullable date was corrected. The first rehire test used the prior episode URL, which the API correctly denied. It now verifies that denial and the valid episode path.

An intermediate suite reported 1,184 passed, two failed and 36 skipped. It had loaded the earlier rehire helper and a separate multiworker recovery test missed its expected synchronization boundary. Both passed in the final fresh run without loosening the assertions. The skips were 34 opt-in seed tests, one live Gemma test and one Windows symlink privilege check. Local JUnit results are in `backend/test-results/verified25.xml` and `frontend/test-results/frontend.xml`.

### Database and workspace safeguards

Before and after testing, Docker showed `teyvatcore_db` (ID prefix `a15dfef3f770`) exited with unchanged times, last started 2026-12-18 18:36:01 UTC and stopped 2026-12-20 14:01:09 UTC. It stayed offline, so there was no live schema or row comparison. All new PostgreSQL instances used separate disposable storage on loopback ports 55504 through 55509 and were stopped. The recovery backup was not accessed. Migrations 026–028 have no Git diff. Existing 029–031 files were left unchanged. HEAD remained `9a557cb`. Unrelated workspace changes were left intact.

## Inventory for this phase

- `backend/app/modules/hr/employment.py` — missing-placement indicator and repair action.
- `backend/app/modules/employment_authority.py` — shared effective job title expression.
- `backend/app/modules/manager/invitations.py`, `recommendation_repository.py` and `workforce_calendar.py` — manager reads.
- `frontend/src/features/hr/EmploymentLifecycle.tsx` and `EmploymentLifecycle.test.tsx` — repair form and UI regression.
- `backend/tests/test_employment_access.py` — strict placement, authorization, concurrency, rollback and staffing coverage.
- `backend/tests/stage11_reporting_browser.py` and `frontend/scripts/stage11-reporting-live.test.mjs` — optional authenticated placement journey enabled by `STAGE11_PLACEMENT_ACCEPTANCE=1` on the reporting fixture. The 032 run also set `STAGE11_ACCESS_ACCEPTANCE=1` and `STAGE11_CLASSIFICATION_ACCEPTANCE=1`.
- `docs/STAGE11_PHASE_2B5_REVIEW.md` — this review.
- `backend/app/modules/hr/classifications.py`, `backend/app/modules/hr/correction_requests.py`, and the employment module above — classification timelines, proposals and independent decisions.
- `frontend/src/features/hr/ClassificationHistory.tsx`, `IdentityCorrections.tsx`, `IdentityCorrections.test.tsx` and the employment UI above — classification history, proposals and reviews.
- `backend/migrations/032_hr_classification_transitions.sql`, `.gitignore`, `.github/workflows/backend-tests.yml` and `backend/tests/test_hr_classification_transitions.py` — migration and automated acceptance.

Migration 032 is the only new migration for this phase. Placement repair uses migration 024. Rehearse 029 through 032 in order on a separate copy and obtain target authorization before any persistent rollout. The new migration is transactional, has no backfill and is intended for one-time installation. If installation fails, roll back that transaction and investigate. After deployment, an older application would misrepresent approved transitions. Restrict writes and reconcile against a separate recovery copy before any rollback. No protected migration, restore, persistent data modification, commit, push or deployment was performed.

## Stage 11 reconciliation

Commencement, separation, rehire, employment access and existing PPR authority remain covered by regression tests. Department, unit, job-title and prospective reporting movements remain supported. Prospective classifications and employee history are implemented. Missing and inaccurate placement correction paths are covered. Retroactive reporting is deferred by product decision. Current staffing title consistency is addressed. Full lifecycle acceptance remains open pending reporting governance and subsequent verification.
