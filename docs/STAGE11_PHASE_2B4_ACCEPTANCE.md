# Stage 11 Phase 2B.4 acceptance review

**Historical checkpoint.** The [final local acceptance matrix](STAGE11_UX_ACCEPTANCE.md) supersedes the results and open gates below. See the [decision register](STAGE11_BUSINESS_DECISIONS.md) for approved reporting corrections and the [development guide](STAGE11_DEVELOPMENT.md) for database policy. Evidence paths refer to private local files excluded from Git.

## Scope and decision

Resume point was the concurrent rehire test and frontend session-expiry changes. All 42 existing paths were retained. The only application behavior changed during this review was the exclusive legacy reporting end date in migration 031. A new test reproduced an extra day of graph membership under the previous inclusive boundary. The corrected graph stops using the legacy edge when access ends.

Recommend accepting Phase 2B.4 for independent review. The recommendation applies to the reviewed working tree. No target rollout is authorized. See [the implementation plan](STAGE11_HR_IMPLEMENTATION_PLAN.md) for API contracts and rollout prerequisites.

## Enforcement and verification

| Scenario | Expected behavior and evidence |
| --- | --- |
| Active workforce | Login and authenticated requests check account activity and Manila employment dates before role permissions. The reporting browser verified HR and Manager access. |
| Awaiting commencement | Activation alone grants no application access. The handoff test verifies provisioning, activation, denied login, commencement, official employee number and self-view. |
| Separation | The midnight test checked one microsecond before, at and after the effective boundary with login and an existing JWT. HR, Administrator, Manager and Employee roles were denied when separated. |
| Rehire | A different administrator must confirm the exact episode and version. Disabled accounts need explicit restoration. Tests cover duplicate grants, stale tokens, a second rehire, preserved numbers and rollback on rejected audit writes. |
| Legacy | A qualifying legacy record allows access without new onboarding. HR episode history takes precedence over a stale active legacy record. Unknown accounts fail closed. Technical authorization is explicit and workforce evidence supersedes it. |
| Staffing and PPR | Strict tests checked invitation and recommendation visibility, reporting dependencies, historical manager resolution and no fallback after an explicit end. Existing workflow suites cover assignment consent and historical evaluations on their prior schema. |
| Concurrency | Two administrators racing for one grant produce one success and one conflict. Other tests race authorization with separation, disablement and rehire. |

### Migration 031

The PostgreSQL 17.11 rehearsal used the ORM baseline followed by repository migrations through 028, then 029, 030 and 031. Migration 031 depends on the hierarchy introduced by 030. Migration 029 remains in the ordered upgrade path. The upgrade test compared rows in every pre-existing public table, including employment history, and verified no automatic grants or assignment ends. Duplicate installation fails with SQLSTATE 42P07 and rolls back. This migration is single-use. An incompatible legacy reporting interval aborted installation without changing the tested history or leaving the new technical authorization table.

### Test results

| Final check | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Fresh backend suite | 1181 | 0 | 36 |
| Migration 031 focused tests, also included above | 13 | 0 | 0 |
| Backend cases with concurrent in their name, included above | 19 | 0 | 0 |
| Frontend Vitest | 207 | 0 | 0 |
| Authenticated Chrome journey | 1 | 0 | 0 |

TypeScript and Vite production build passed via `npm run build`. Git whitespace validation passed. Backend skips were 34 opt-in seed checks, one live Gemma case and one Windows symlink privilege check. Local JUnit results are in `backend/test-results/clean24.xml`, `backend/test-results/strict24.xml` and `frontend/test-results/frontend.xml`.

Earlier full runs recorded 1177 passed, 1 failed, 36 skipped and 1178 passed, 2 failed, 36 skipped respectively. The initial frontend attempt reported 24 passing tests and 11 worker errors. The final results supersede these attempts.

The broad suite uses the repository CI boundary of 030. Individual upgrade tests build separate databases, including strict 031 fixtures. The entire historical suite was not run against a globally enforced 031 schema. Earlier attempts encountered a repository-local activation file refusal, committed fixture collisions when reusing a database, and frontend worker startup timeouts. The final runs used an external temporary directory, a fresh database and two Vitest workers. No assertions or safety checks were relaxed.

The authenticated Chrome journey used the reporting browser fixture on a fresh 031 database with `STAGE11_ACCESS_ACCEPTANCE=1`. It covered scoped HR assignment and reassignment, manager denial on the HR endpoint, blocked rehire login, administrator confirmation and successful manager login. It did not exercise every workspace in Chrome.

### Protected database

Before and after testing, Docker reported `teyvatcore_db` (ID prefix `a15dfef3f770`) exited, started 2026-12-18 18:36:01 UTC and stopped 2026-12-20 14:01:09 UTC. It stayed offline. No live row or schema comparison was performed. Disposable instances used loopback ports 55492–55494 with independent storage and were stopped after testing. Migrations 026–028 have no Git diff. HEAD stayed at `9a557cb`. No commit, push, deployment or protected migration was performed.

## Original Stage 11 mission

| Capability | Assessment | Evidence or remaining work |
| --- | --- | --- |
| Commencement | Complete | Current verified identity, duplicate and concurrent writes, original number issuance and handoff covered. |
| Employment movements | Incomplete | Department, unit, position and manager changes are effective-dated. Classification correction cannot record a genuine prospective change such as probationary to regular. |
| Separation | Complete | Scheduled closure, effective access loss, reporting dependency resolution and retained project and performance history are covered. Existing assignment follow-up remains a human workflow. |
| Rehire | Complete | Same identity and original employee number, distinct episodes and episode-bound access authorization. |
| Historical corrections | Incomplete | Commencement, placement, separation and classification have audited paths. A missing initial placement cannot be repaired through commencement correction when the original start date is already correct. Historical reporting-date correction is intentionally deferred pending independent approval. |
| Staffing | Complete for access enforcement | Search and invitation visibility exclude ineligible employees. Assignment checks require coverage. No automatic assignment deletion. |
| PPR | Complete for access enforcement | Period-end reporting authority, ended relationships, reviewer authorization and existing history regressions covered. |
| Cross-workspace consistency | Incomplete | Access and handoff checks passed. Employee official records expose placement, while manager staffing facts still source job title from legacy employment. Universal movement propagation has not been established. |

Overall Stage 11 remains open. No later phase was started.

## Working-tree inventory

The following paths were present on resumption. M denotes a tracked modification and ?? an untracked file. This review extended `031_employment_access.sql`, `test_employment_access.py`, both reporting browser files and the implementation plan. This report is the only additional source-controlled workspace path proposed by the review.

```text
 M .github/workflows/backend-tests.yml
 M .github/workflows/hr-browser-tests.yml
 M .gitignore
 M backend/app/core/security.py
 M backend/app/main.py
 M backend/app/modules/auth/administration.py
 M backend/app/modules/auth/bootstrap.py
 M backend/app/modules/auth/router.py
 M backend/app/modules/employment_authority.py
 M backend/app/modules/hr/employment.py
 M backend/app/modules/hr/official_identity.py
 M backend/app/modules/manager/assignments.py
 M backend/app/modules/manager/recommendation_repository.py
 M backend/app/modules/manager/workforce_calendar.py
 M backend/app/modules/performance/eligibility.py
 M backend/app/modules/performance/workflow.py
 M backend/tests/bootstrap_database.py
 M backend/tests/test_hr_employee_numbers.py
 M backend/tests/test_hr_employment.py
 M backend/tests/test_hr_employment_authority.py
 M backend/tests/test_hr_historical_corrections.py
 M backend/tests/test_hr_identity_correction_requests.py
 M backend/tests/test_hr_project_offboarding.py
 M docs/STAGE11_HR_IMPLEMENTATION_PLAN.md
 M frontend/scripts/stage11-employment-live.test.mjs
 M frontend/scripts/stage11-reconciliation-live.test.mjs
 M frontend/src/App.manager.test.tsx
 M frontend/src/App.tsx
 M frontend/src/api/authFetch.ts
 M frontend/src/features/administration/AccountAdministration.tsx
 M frontend/src/features/hr/EmploymentLifecycle.test.tsx
 M frontend/src/features/hr/EmploymentLifecycle.tsx
?? backend/app/modules/hr/reporting.py
?? backend/migrations/029_hr_classification_corrections.sql
?? backend/migrations/030_hr_reporting_assignments.sql
?? backend/migrations/031_employment_access.sql
?? backend/tests/stage11_reporting_browser.py
?? backend/tests/test_employment_access.py
?? backend/tests/test_hr_employment_classification.py
?? backend/tests/test_hr_reporting.py
?? frontend/scripts/stage11-reporting-live.test.mjs
?? frontend/src/features/administration/AccountAdministration.test.tsx
?? docs/STAGE11_PHASE_2B4_ACCEPTANCE.md
```
