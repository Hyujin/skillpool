# Stage 11 lifecycle traceability and acceptance

**Historical checkpoint.** The [final local acceptance matrix](STAGE11_UX_ACCEPTANCE.md) supersedes the results and open gates below. See the [decision register](STAGE11_BUSINESS_DECISIONS.md) for approved reporting corrections and the [development guide](STAGE11_DEVELOPMENT.md) for database policy. Evidence paths refer to private local files excluded from Git.

This review covers the existing 2B.1 through 2B.5 baseline and the [2B.6 decisions](STAGE11_BUSINESS_DECISIONS.md). Test names below refer to backend/tests unless specified.

| Requirement | Implemented behavior | Regression evidence |
|---|---|---|
| Personnel identity and numbering | Verified identity, employee number claims and independent corrections | test_hr_official_identity, test_hr_employee_numbers, test_hr_identity_correction_requests |
| Onboarding | Verified version and scoped HR handoff to Administrator for account linkage | test_hr_onboarding |
| Commencement | Episode start and initial placement, including repair | test_hr_employment, test_employment_access |
| Classification | Historical baseline correction and independently approved dated transitions | test_hr_employment_classification, test_hr_classification_transitions |
| Department and position | Dated placements, scoped transfers and effective workforce reads | test_hr_historical_corrections, test_employment_access, Chrome |
| Reporting hierarchy | Prospective assignments and interval-aware historical cycle checks | test_hr_reporting, test_hr_reporting_corrections |
| Separation and access | Exclusive end, login and authenticated request checks, independent reactivation | test_employment_access, test_hr_project_offboarding, Chrome |
| Rehire | Separate episode, prior reporting history bounded by separation | test_hr_reporting_corrections, test_hr_employment |
| Historical corrections | Preserve original evidence, reject stale or conflicting requests and support withdrawal | test_hr_historical_corrections, test_hr_reporting_corrections |
| Staffing | Preserve existing membership and flag overlapping manager-linked open work | test_atomic_manual_reviews_and_competing_approvals |
| PPR | Preserve existing evaluations, use corrected period-end authority for new lookups | test_self_submission_scope_and_immutable_interval, test_atomic_manual_reviews_and_competing_approvals |
| Cross-workspace privacy | Private shell notices and redacted manager decisions | ReportingCorrections.test.tsx, stage11-reporting-live.test.mjs |
| Authorization, audit and concurrency | Scoped decision, conflict exclusions, immutable evidence, one winning transaction | test_hr_reporting_corrections |
| Migration and recovery | Fresh bootstrap, ordered upgrade and failed migration retry on disposable PostgreSQL 17 | phase33-final-bootstrap.log, bootstrap26.log, rehearsal.log |

## Preservation and failure evidence

The integration fixture compares full snapshots of evaluations, PPR audit events, assignments, invitations and original reporting assignments before and after approval and manual outcomes. It includes finalized and out-of-period evaluations, completed staffing, declined invitations, unrelated owners and dates outside the interval. Exactly one open evaluation, one active assignment and one unresolved invitation receive review tasks. A forced invitation-task failure rolls back the decision and all tasks. Two simultaneous approvals return 201 and 409. Duplicate outcomes return 409.

Migration 033 follows 032. It adds four append-only tables for requests, decisions, review tasks and outcomes, two views and supporting functions and guards. On PostgreSQL 17.11 a deliberately conflicting view aborted installation. Both request and task tables were absent after rollback. Renaming the fixture view allowed the full script to succeed. On deployment failure stop writes, verify rollback and resolve the cause before retry. For failure after commit preserve evidence and use an approved forward fix or separately authorized verified backup restore. Do not drop ledgers.

## Verification at the acceptance gate

Recommend Stage 11 functional acceptance. No blocking defect was observed. Local evidence is under logs/phase33.

| Check | Result | Files |
|---|---|---|
| Backend | 1,192 passed including all six correction tests, 36 skipped, zero failures | backend26.log and backend26.xml |
| Frontend | 212 passed across 17 files, zero skips or failures | frontend26.log and frontend26.xml |
| TypeScript and production build | Both passed with a Vite warning for a chunk over 500 kB | build26.log |
| Authenticated Chrome | One passed, zero skipped. Enabled placement, classification, access and correction checks. Employee submission, HR approval and manager redaction used separate sessions and a disposable reporting clock. Both manager responses were also checked by API tests. | browser26.log |

The 36 skips comprise 34 fresh-container development seed checks requiring opt-in, one opt-in local Gemma check and one Windows symlink check lacking privilege. The manual review and preservation evidence comes from PostgreSQL integration tests.

The protected container a15dfef3f770 remained exited with unchanged start and finish times of 2026-12-18 18:36:01 UTC and 2026-12-20 14:01:09 UTC. See protected-after.log. No live row comparison was performed. The recovery backup was left untouched. All three disposable containers were stopped. Migrations 026 through 028 have no Git diff. HEAD remained 9a557cb.

## Phase inventory

- Integration files include .gitignore, .github/workflows/backend-tests.yml, backend/migrations/033_hr_reporting_corrections.sql, backend/app/main.py and backend/app/shared/schemas.py.
- Under backend/app/modules the affected files are auth/router.py, employment_authority.py, hr/employment.py, hr/reporting.py, hr/reporting_corrections.py, hr/reporting_reviews.py and performance/workflow.py.
- Backend verification uses tests/test_hr_reporting_corrections.py and tests/stage11_reporting_browser.py.
- Frontend files include scripts/stage11-reporting-live.test.mjs, src/App.tsx, src/components/WorkspaceShell.tsx and src/features/hr/EmploymentLifecycle.tsx, ReportingCorrections.tsx, ReportingCorrections.css and ReportingCorrections.test.tsx.
- Documentation includes the Stage 11 HR plan, requirements, architecture, security, workflows, business decision register and this matrix. Earlier phase reviews remain historical records.

## Boundaries

No legacy manager history is invented. Notices refresh in the application. Review tasks require a human disposition. Separate Stage 12 through 14 work is outside this gate. Production migration, backup restoration and deployment require independent authorization. The disposable failure test establishes transactional rollback only.
