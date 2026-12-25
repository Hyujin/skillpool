# Stage 11 HR workspace consolidation

**Historical checkpoint.** The [final local acceptance matrix](STAGE11_UX_ACCEPTANCE.md) supersedes the results and open gates below. See the [decision register](STAGE11_BUSINESS_DECISIONS.md) for approved reporting corrections and the [development guide](STAGE11_DEVELOPMENT.md) for database policy. Evidence paths refer to private local files excluded from Git.

## Follow-up audit of reporting routes

The employment link and legacy reporting bookmarks bypassed the shared shell. The route review also covered HR section aliases, notices, dashboard, administration, manager and public entry points. Login and activation retain the public themed layout. All authenticated destinations now use WorkspaceShell.

| Entry | Destination |
|---|---|
| HR employment link or /reporting-history?record_id=3 | Personnel profile with History → Reporting history selected. Directory state survives the in-app link. Older profile links using tab=reporting also work. |
| HR /reporting-history | Requests & Approvals with Reporting corrections selected |
| HR notification | Inbox with personal history, decisions and review tasks |
| Other eligible accounts | Reporting inside a role-specific shell. Personnel parameters are ignored and only the signed-in account's authorized results are requested. |
| Identity and exception aliases | Existing Requests & Approvals tabs |

For GET /reporting-corrections with record_id, the personnel check runs before returning data. Notices and downstream tasks now also filter on that personnel ID. Previously only the assignment history used the filter. The existing visibility and action checks still apply. No migration or decision changes. Cards page in groups of ten after filtering in the browser. Large lists still load in one response.

The local comparison gallery (`frontend/screenshots/hr37/index.html`) includes development screenshots and a populated fictional approval journey. Logs under logs/phase36 include feverified37.log (89 passed), compat37.log (12 passed), build37.log (TypeScript and Vite passed with a bundle size warning), browserafter37.log (13 routes at each of two viewport/theme settings) and browserpopulated37.log (approval and redaction with role-specific captures). The older reporting suite requires the 030 baseline. At 033 its unlinked outsider receives an earlier eligibility denial (403 instead of 404). Correction tests provision their own 033 schema. The browser approval journey ran at 033.

The [HR user guide](STAGE11_HR_USER_GUIDE.md) covers the lifecycle, roles and procedures. The local screenshot gallery (`frontend/screenshots/hr36/index.html`) contains fictional development records and is excluded from Git. Open it on the verification workstation.

## Audit and navigation

| Finding | Implemented change |
|---|---|
| Overview, personnel and organization competed with specialist queues. Reporting corrections were a separate destination. | Workspace groups Overview, Personnel and Organization. Operations groups Onboarding, Requests & Approvals and Inbox. Future modules are disabled. Employee Workspace remains available. |
| Record and employment views had different headings and separate back paths. | A shared profile header and URL-based Overview, Manage employment, Official identity, Onboarding and History navigation retain directory filters. The management view refreshes current placement and status from its employment response. |
| Placement editing, identity changes, verification, assignment and classification forms competed for space. | Read-only summaries, disclosure controls and selected action forms. Existing confirmations, conflict handling, evidence and role checks remain in effect. |
| HR needed to know a record before finding pending classification work. | Added a scoped, paginated classification queue with department, status and responsibility filters. Identity corrections, reporting and reconciliation retain their existing authorization and data sources. |
| Account creation could be confused with starting work. | The checklist separates verification, submission, Administrator action, account linkage, activation and employment. An account can be active while employment makes access ineligible. |
| History was divided across selectors and forms. | Combined timeline and recent activity use scoped events, placements, classification periods, reporting and correction data. Detailed evidence and original-record corrections remain in Manage employment. |
| Raw account numbers, unstyled multiline fields, wrapping controls and deep scroll positions made records hard to scan. | Own actions use the signed-in name. Other actor names are not inferred or fetched from an unrestricted directory. Audit references remain available. Shared theme variables, responsive layouts and route scroll reset preserve the shell. |

## Directory diagnosis

On the verified local development instance, 162 accounts coexisted with two HR personnel records. Both records were linked and visible to the inspected HR operator. Of the 160 accounts without an HR personnel link, 155 had legacy employment rows. The directory starts from hr_personnel, applies effective placement department scope and exposes intake fields only when authorized. Paging and user filters apply afterward. An account is not an HR personnel file. Current results are consistent with these rules. No scope changes, fabricated links or development data imports were made.

## Contracts and boundaries

- Existing /hr section links remain supported. The record uses tab=identity, onboarding, reporting or history and the separate employment section preserves existing deep links. The requests section supports identity, classification, reporting and exceptions using the type parameter. /reporting-history remains available to other workspaces.
- GET /hr/classification-requests uses HR personnel read permission. It checks current department, episode placement history and corrected departments. The subject is excluded. Query options include department_id, before, status (pending, approved, rejected, stale or all) and view (all, mine or review). Each page returns at most 20 summaries and a cursor. A record link opens the existing decision flow, which rechecks authority and versions. The queue omits reasons and evidence.
- The employment summary exposes can_manage to hide self-service mutations on an HR user's own employment. The optional timeline=true flag on episode history enriches only the existing authorized page with classification periods and resignation notice dates. Reporting notices identify the requester to themselves through submitted_by_me. No new messaging service, migration, approval power or staffing policy was introduced.
- The history panel merges authorized pages in memory. The recent preview uses effective dates and excludes future changes. Older records with many periods can require several reads. A failed read displays a retry instead of presenting incomplete history as exhaustive. Reporting corrections use the affected start date. The original evidence remains in the detailed views.
- The Inbox uses reporting notices and manual tasks. Other workflows remain in their own authorized queues. Filters vary by API. The Onboarding index reuses the personnel directory and account linkage filter. It is not a global checklist completion report. Preview and directory counts must not be interpreted as total headcount.

## File inventory for this review

- Backend HR modules in backend/app/modules/hr include personnel.py, scope.py, employment.py and reporting_corrections.py. Coverage was extended in backend/tests/test_hr_classification_transitions.py.
- Frontend pages include HRWorkspace.tsx and HRWorkspace.css. Files in frontend/src/features/hr include HRFoundation.tsx, EmploymentLifecycle.tsx, OfficialIdentity.tsx, Onboarding.tsx, ReportingCorrections.tsx, employmentPresentation.ts, HRActor.tsx and Timeline.tsx. Corresponding changes cover HRFoundation.test.tsx, EmploymentLifecycle.test.tsx and Onboarding.test.tsx.
- Browser scripts in frontend/scripts include stage11-employment-live.test.mjs, stage11-reporting-live.test.mjs, stage11-onboarding-live.test.mjs, stage11-offboarding-live.test.mjs, stage11-hr-live.test.mjs and stage11-reconciliation-live.test.mjs.
- Documentation includes this audit, STAGE11_HR_USER_GUIDE.md and the HR workflow reference. Evidence is in logs/phase36 and frontend/screenshots/hr36.

## Verification environments

Read-only local application verification used the development HR operator in teyvatcore, including the screenshots. Browser journeys with writes used isolated fixtures. The earlier-schema onboarding, employment and offboarding journeys exercise compatibility at 030. The approval journey uses 033. The activation-only login in the 030 handoff fixture predates employment access enforcement. The 033 implementation still requires eligible employment and separate reactivation where applicable.

No Stage 12 work, rebuild, commit, push or deployment was performed.

## Acceptance evidence

The following logs are local to logs/phase36.

- backend36.log recorded 1,195 passes and 36 skips covering 34 development seed checks, live Gemma and Windows symlink privileges. After timeline and scope changes, timeline.log recorded 40 affected tests passing.
- frontendverified.log recorded 213 of 214 passing. The manager project brief test exceeded five seconds in the suite, file and individual runs. Its assertions passed with a diagnostic 15-second limit in managerdiagnostic.log. The repository timeout and manager test remain unchanged. TypeScript and the production build passed in buildverified.log.
- browserlife.log, browseronb2.log, browseroff2.log and browserapproval.log cover intake, verification, activation, placement, transfer, corrections, notice, staffing handover, separation, rehire, review, scope restrictions, independent approval and privacy across the fixtures above. The standalone HR and reconciliation scripts were updated but were not run separately.
- browserreview.log covers 11 desktop light and 11 mobile dark views, drawer navigation, scroll reset and directory retry after a simulated failure. The gallery includes six baseline screenshots and 22 revised views.

Recommend HR user acceptance testing. Keep automated sign-off open until the default frontend suite passes. Seek specialist confirmation of the terms, evidence, notice, handover and capacity assumptions in the guide before formal business sign-off.
