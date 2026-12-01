# Authorization endpoint equivalence inventory

**APPROVED WITH MANDATORY AMENDMENTS — AUTHORIZATION EQUIVALENCE**

Source snapshot is `c1fb8d1` plus the existing HR changes. See the
[approved registry and plan](AUTHORIZATION_ASSESSMENT.md). The 73 protected HTTP
operations below are grouped where they share an authorization boundary.
Methods and paths are relative to the prefix shown for each table. All callers
must be active and authenticated unless explicitly stated. **All** means
Employee, Manager, Administrator and HR, plus the existing baseline behavior
for unknown active roles described in the assessment. **M** is Project Manager
only, **A** is Systems Administrator only. Any role outside the listed path is
denied. No row proposes an access change.

Unknown active roles retain their existing baseline only for this refactor.
Future default-deny for unknown roles is subject to separate approval.
Grouped permissions authorize only the documented operations.
`workspace.hr.enter` remains presentation-only.

Preserve existing 401 responses and Bearer challenges, inactive-account 403
codes, ordinary role denials, scoped 404s, validation and conflict responses.
Preserve existing dependency ordering where observable. Do not convert every
relationship denial to 403 or reveal whether a hidden resource exists.

## Identity and employee self-service

Existing authentication is `get_current_employee` in the
[auth router](../backend/app/modules/auth/router.py). The owning modules
apply the resource restrictions. Tests named below live under
[`backend/tests`](../backend/tests).

| Operation | Existing enforcement and roles | Proposed permission | Preserve and verify |
| --- | --- | --- | --- |
| GET `/auth/me` | Auth dependency, All | `identity.self.read` | Own current identity only. Preserve invalid/deleted/inactive distinctions. `test_auth.py`; add unknown-role compatibility. |
| GET / PATCH `/employees/me/profile` | [Profile router](../backend/app/modules/profile.py), All, actor ID only. PATCH uses a field allowlist and locks/rechecks activity. | GET `profile.self.read`; PATCH `profile.self.write` | No role, employment or compensation field changes. Keep atomicity and no-store. `test_profile.py`; add complete role matrix. |
| GET `/skills`; GET / POST `/skills/me`; PATCH / DELETE `/skills/me/{employee_skill_id}` | [Skills router](../backend/app/modules/skills/router.py), All. Shared catalog read; owned skill mapping on employee writes. | `profile.qualifications.manage` | Cross-employee IDs denied. Preserve catalog, uniqueness and field policy. `test_skills.py`; add equivalent deny cases for HR and unknown baseline. |
| GET / POST `/certifications/me`; PATCH / DELETE `/certifications/me/{certification_id}` | [Certification router](../backend/app/modules/certifications/router.py), All, own records only. | `profile.qualifications.manage` | Deny foreign certificates and preserve date checks. `test_certifications.py`; add foreign-ID parity. |
| GET / POST `/employees/me/files`; GET / DELETE `/employees/me/files/{file_id}` | [Files router](../backend/app/modules/files/router.py), All, employee ownership. | `profile.files.manage` | Preserve metadata/file access boundary, type/size checks and replacement behavior. `test_files.py`; verify denied bytes and side effects. |

## Project Experience and invitation participants

Prefix `/projects`. The [projects router](../backend/app/modules/projects/router.py)
gets the current employee and passes identity or actor to the relevant service.
Neither employee endpoints nor the message endpoint grants manager-project authority.

| Operation | Existing enforcement and roles | Proposed permission | Preserve and verify |
| --- | --- | --- | --- |
| GET / POST `/me`; PATCH / DELETE `/me/{project_id}` | All. GET filters employee links; POST makes employee-sourced history; writes require employee ownership, self-link and employee source. | `staffing.experience.self` | Employee can see linked manager assignments but cannot edit those projects. Keep source predicates. `test_projects.py`; add cross-source deny parity. |
| GET `/me/invitations`; PATCH `/me/invitations/{invitation_id}` | All, recipient-scoped list and response in [Invitations](../backend/app/modules/manager/invitations.py). | `staffing.invitation.respond` | Recipient only; preserve expiry and available transitions. `test_manager_invitations.py`; foreign recipient and terminal retry. |
| POST `/me/invitations/{invitation_id}/assignment-dates`; GET `/me/assignment-changes`; POST `/me/assignment-changes/{change_id}/response` | All. [Assignment consent](../backend/app/modules/manager/assignments.py) and [change lifecycle](../backend/app/modules/manager/assignment_lifecycle.py) require the recipient or assigned employee. | `staffing.invitation.respond` | Keep consent tied to applicable proposal, actor and state. A recipient response cannot create an assignment by itself. `test_manager_invitations.py`, `test_assignment_regression.py`; stale and foreign change cases. |
| GET / POST `/invitations/{invitation_id}/messages` | All at entry. [Chat](../backend/app/modules/projects/invitation_chat.py) permits the recipient or active Manager who is both inviter and owner of the manager-sourced project. | `staffing.invitation.participate` | No blanket sender access. Preserve completed-thread reads, pending-only writes and idempotency. `test_manager_invitations.py`; cross-participant, demoted inviter and changed owner cases. |

## Manager operations

Prefix `/manager`. All below are **M**. The
[manager router](../backend/app/modules/manager/router.py) uses
`require_manager` except the three analyst operations, which use
`analysis_owner`. Owning services authorize resource access.

| Operation | Existing enforcement and context | Proposed permission | Preserve and verify |
| --- | --- | --- | --- |
| GET / POST `/projects`; PUT `/projects/{project_id}` | Manager scope and [project service](../backend/app/modules/manager/service.py). List/update manager-sourced owned projects, create with authenticated owner, update by version. | `staffing.project.manage` | Preserve stranded and foreign project denial and write atomicity. `test_manager.py`, `test_manager_concurrency.py`. |
| POST `/projects/{project_id}/recommendations`; GET `/employees` | Owned project and saved role/version for recommendations. [Directory](../backend/app/modules/manager/invitations.py) exposes a bounded eligible candidate projection without a project parameter. | `staffing.candidate.evaluate` | Avoid collapsing directory into owned roster or expanding fields. `test_recommendations.py`, `test_manager_invitations.py`; compare field projection by role. |
| POST `/projects/{project_id}/recommendations/analysis`; POST `/projects/{project_id}/analyst/turns`; POST `/projects/{project_id}/recommendations/refinements` | [Analyst](../backend/app/modules/manager/analyst.py) and [conversation](../backend/app/modules/manager/conversation.py). Authenticate separately, bind owned evidence and conversation/proposal context, reauthorize after external work where applicable. | `staffing.candidate.evaluate` | Never expose stale or foreign conversational evidence. `test_analyst.py`, `test_conversation_context.py`, `test_conversation_multiworker.py`; retain post-inference revocation checks. |
| GET / POST `/projects/{project_id}/invitations`; GET `/invitations`; POST `/invitations/{invitation_id}/read` | [Invitations](../backend/app/modules/manager/invitations.py) and [chat](../backend/app/modules/projects/invitation_chat.py). Scope project list/create by owner and manager source; inbox and marking read also respect the sending relationship. | `staffing.invitation.manage` | Foreign invitation invisible; preserve version, staffing role, duplicates and cursor rules. `test_manager_invitations.py`; verify denied cursor operation leaves state untouched. |
| GET `/projects/{project_id}/staffing-progress`; GET `/projects/{project_id}/assignment-candidates`; POST `/invitations/{invitation_id}/assignment-preview`; PUT `/invitations/{invitation_id}/assignment-proposal`; POST `/invitations/{invitation_id}/assignment`; GET `/projects/{project_id}/assignments`; POST `/assignments/{assignment_id}/changes`; POST `/assignments/{assignment_id}/finalize` | [Assignment service](../backend/app/modules/manager/assignments.py) and [lifecycle](../backend/app/modules/manager/assignment_lifecycle.py). Owner and source scoping, sender relation where applicable, and state/consent checks under locks for writes. | `staffing.assignment.manage` | Preserve no creation before acceptance and date consent, capacity and concurrency, version checks and terminal history. `test_manager_invitations.py`, `test_assignment_regression.py`; add all-role foreign assignment and proposal substitution cases. |
| GET `/projects/{project_id}/staffing-calendar`; GET `/workforce-calendar`; GET `/workforce-analytics` | [Calendar](../backend/app/modules/manager/workforce_calendar.py) and [analytics](../backend/app/modules/manager/workforce_analytics.py). Project timeline uses owner scope. Workforce views use owned roster in window, with scoped drill-down and aggregate treatment of other commitments. | `staffing.workforce.read` | Do not expand roster by filtering, paging or drilling down. Preserve bounded windows and private fields. `test_assignment_regression.py`; add explicit HR and Administrator denial for all three. |

## Account Administration

Prefix `/administration/accounts`. All operations require **A** through
`require_administrator` in the [auth router](../backend/app/modules/auth/router.py).
The [administration router](../backend/app/modules/auth/administration.py)
and [import service](../backend/app/modules/auth/imports.py) add these constraints.

| Operation | Existing restrictions | Proposed permission | Preserve and verify |
| --- | --- | --- | --- |
| GET root | Search and pagination of permitted identity/status fields, no password or token digest. | `accounts.directory.read` | No Manager/HR/Employee directory access. `test_account_administration.py`; verify response fields. |
| POST root; POST `/{employee_id}/activation` | Manual role validation and explicit Administrator confirmation. Renewal requires pending credential and activation row. | `accounts.provision.manage` | Do not permit account takeover or renew activated accounts. Preserve activation secrets only in intended no-store responses. `test_account_administration.py`; active-target and non-A negatives. |
| GET `/import/template`; GET `/synthetic`; POST `/import/preview`; POST `/import/confirm` | Synthetic export/import development gates, role limits, and actor/file/approved-row binding with revalidation. | `accounts.provision.manage` | Keep authorization on template and preview as well as confirm. Preserve HR/Admin bulk restrictions and atomicity. `test_account_administration.py`; add endpoint-complete role denial checks. |

## Performance evaluations

Prefix `/performance`. [Performance module](../backend/app/modules/performance.py)
implements all operations below. Role checks, relationship predicates, and
state restrictions have independent meanings.

| Operation | Existing enforcement and roles | Proposed permission | Preserve and verify |
| --- | --- | --- | --- |
| GET `/options`; GET root; GET `/{evaluation_id}` | All at entry. Options reflect eligibility and actor role. List/detail are subject-scoped or visible to active assigned reviewer with Manager or Administrator role, with Manager-only review of assignment-bound employee PPR. Reviewer cannot see drafts; ordinary views exclude discarded records. | `performance.evaluation.participate` | Keep list/detail parity, narrow reviewer visibility, fiscal eligibility, and Administrator exclusion from unrelated content. `test_performance.py`; extend role, relationship, state and list/detail matrix. |
| POST root | All for eligible employee-track self-evaluation. M for manager/project tracks. Employment/assignment or owned project, appropriate dates/cycle, reviewer, and duplicate checks. | `performance.evaluation.participate`; add `performance.track.manage` for manager/project | Keep recurring, assignment-bound and project distinctions. `test_performance.py`; HR and A track negatives and existing concurrency tests. |
| POST `/{evaluation_id}/actions` — save, submit, respond, discard | All at entry, subject only. Response/submit/saves state- and window-bound. Discard locks own original, never-submitted draft and checks version. | `performance.evaluation.participate` | Preserve scoped 404 and conflict results; no reviewer discard, no discarded history rewrite. `test_performance.py` including race, stale, returned and finalized cases. |
| Same POST — begin_review, return, review, discussion, finalize, amend | M or A only as independently eligible assigned reviewer, never author. Assignment-bound employee PPR restricted to M. Each action also enforces its stage and workflow. | `performance.review.assigned` | Preserve counterremarks, waiver, rating justification, exceptions and immutable finalization. `test_performance.py`; add role-change and assignment-bound administrator negatives. |
| Same POST — reassign | A, independent review change, role-appropriate replacement, expected version and eligible state. | `performance.program.administer` | Keep admin access scoped to the action, not ordinary detail. Preserve audit and conflict guard. `test_performance.py`; verify former reviewer loses access. |
| GET / PUT `/administration/cycles`; POST `/administration/evaluations/{evaluation_id}/fiscal-deadline-exception`; POST `/administration/evaluations/{evaluation_id}/early-annual-approval` | A via `require_admin`. Cycle scope/dates/reason; deadline and annual exceptions require eligible record and prohibit self-approval. | `performance.program.administer` | Preserve workflow checks and append-only exceptions. `test_performance.py`; compare denial and unchanged audit for self. |
| GET `/administration/{scope}/{target_id}/reviewer-history`; PUT `/administration/projects/{project_id}/reviewer`; PUT `/administration/individuals/{subject_id}/reviewer` | A. History is scoped to subject/project and cursor. Writes require eligible reviewer, applicable subject/project and conflict guards with history. | `performance.program.administer` | Preserve independent changes, limited metadata, atomic history and concurrency. `test_performance.py`; generalize history denials across roles. |
| GET / POST `/administration/templates/{track}`; GET `/administration/evaluations/{evaluation_id}/metadata`; POST `/administration/evaluations/{evaluation_id}/correct-reviewer-authority` | A. Template versions; metadata limited to unfinished, non-discarded record state/version; correction requires draft, expected version, exact identity and verified fallback provenance with conflict guard. | `performance.program.administer` | Preserve metadata-only exposure, audit immutability and transactional correction. `test_performance.py`; negative tests for unrelated content and mismatched provenance. |

## Public routes, UI, and operator entry points

- Public login and activation retain credential and single-use-token
  validation. Health and framework documentation do not grant protected
  operations. Authenticated workspace presentation is guarded in [App](../frontend/src/App.tsx).
  The HR shell maps to `workspace.hr.enter` as UI-only capability. There is
  no business API behind it. Existing tests include
  [route and session regression](../frontend/src/App.manager.test.tsx) and
  [disposable browser acceptance](../frontend/scripts/batch1-live.test.mjs).
- [Administrator bootstrap](../backend/app/modules/auth/bootstrap.py) and
  [HR seeding](../backend/app/modules/auth/seed_hr.py) are operator-only
  commands with environment and database guards. They do not accept an
  application role grant as an alternative to these guards. Preserve target
  protection, conflict handling and idempotence with `test_account_administration.py`.
- Manager write services and PPR action dispatch are covered by the above
  operation rows. Keep scope and locks at the resource boundary. A pure
  permission evaluator does not replace domain SQL, activity rechecks, or
  state validation.
