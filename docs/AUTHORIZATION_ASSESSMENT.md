# SkillPool authorization assessment and refactoring plan

**APPROVED WITH MANDATORY AMENDMENTS — BEHAVIOR-PRESERVING IMPLEMENTATION**

Scope is source and test inspection on `main` at `c1fb8d1` with the existing
uncommitted HR role enablement. No live data or runtime was used. See the
[endpoint equivalence inventory](AUTHORIZATION_ENDPOINTS.md), the
[development roadmap](SkillPool_Development_Roadmap_Phase4_to_Phase9.md), and
the [HR Workspace roadmap](HR_WORKSPACE_ROADMAP.md).

## HR prerequisite

Implemented in the working tree. Administrators can provision `hr` manually
through the guarded account API. The account uses pending credentials, a
single-use expiring activation code, ordinary login and the active-account
session guard. The React app lands HR at `/hr` and guards direct navigation to
it. Planned navigation is disabled and employee self-service is available.
Managers and administrators use separate role checks. HR has no personnel,
leave approval, reviewer or compensation authority merely by role. Bulk
import retains the employee/manager scope. Existing tests exercise HR
provisioning, activation, role denial, and browser flows. The development seed
requires explicit opt-in and an exact permitted test database on a separate
loopback port, refuses the protected development database, uses standard
provisioning and an exclusive private output file, and is idempotent for the
matching fixture. This assessment did not rerun those tests.
[Role guide](HR_ROLE_ENABLEMENT.md) · [Seed](../backend/app/modules/auth/seed_hr.py) ·
[Account tests](../backend/tests/test_account_administration.py) ·
[Browser tests](../frontend/scripts/batch1-live.test.mjs)

## Baseline enforcement

- **Authentication.** JWT validation establishes employee ID, expiration and
  access-token type. `get_current_employee` reloads the account from
  PostgreSQL and rejects inactive accounts with a structured 403. Missing,
  invalid or deleted-account identities receive 401. The token does not
  assert a role. The current single role is `employees.role`. Fixture
  membership tables are not runtime grants. [JWT](../backend/app/core/security.py) ·
  [Identity dependency](../backend/app/modules/auth/router.py) ·
  [Model](../backend/app/shared/models.py)
- **Operation.** Manager routes use `require_manager`, account administration
  uses `require_administrator`, and PPR has its own `require_admin`,
  `manager_account` and `reviewer_account`. Analyst routes use
  `analysis_owner` and short-lived read-only sessions. PPR reviewer-candidate
  SQL also encodes role and activity checks. Employee endpoints generally
  require an active identity without a role allowlist. [Manager router](../backend/app/modules/manager/router.py) ·
  [Analyst](../backend/app/modules/manager/analyst.py) ·
  [PPR](../backend/app/modules/performance.py)
- **Resource and workflow.** Service queries scope records by current employee,
  project owner and source, invitation participant, assignment consent or PPR
  actor and track. Some SQL also locks the selected record. Version checks,
  date windows, terminal states, consent and audit transactions are business
  rules that must stay effective after authorization. [Project service](../backend/app/modules/manager/service.py) ·
  [Assignment lifecycle](../backend/app/modules/manager/assignment_lifecycle.py) ·
  [Invitation chat](../backend/app/modules/projects/invitation_chat.py)
- **Frontend.** `App.tsx` protects workspace routes, while dashboard and
  workspace components decide navigation and action visibility. `authFetch`
  distinguishes logout on 401 or inactive-account 403 from ordinary
  authorization denials. Backend responses and contextual flags remain
  authoritative. [App](../frontend/src/App.tsx) ·
  [Dashboard](../frontend/src/pages/Dashboard.tsx) ·
  [Session fetch](../frontend/src/api/authFetch.ts)

## Approved permission registry and role matrix

Use `domain.resource.operation` with `self`, `owned` or `participant` where
the scope is important to the contract. Combine operations only when their
role eligibility is the same and their contextual checks remain explicit.
Every role omitted from a grant is denied that permission. The endpoint
inventory provides the existing equivalent and contextual restrictions for
each permission. The proposed mapping makes no intentional access changes.

| Permission | Purpose | Employee | Manager | Administrator | HR | Context that must survive |
| --- | --- | --- | --- | --- | --- | --- |
| `identity.self.read` | Restore own session | Yes | Yes | Yes | Yes | Authenticated current account |
| `profile.self.read`, `profile.self.write` | Read and edit own personal details | Yes | Yes | Yes | Yes | Self plus write allowlist and active-row check |
| `profile.qualifications.manage` | Catalog and own skills and certifications | Yes | Yes | Yes | Yes | Catalog references and employee-row ownership |
| `profile.files.manage` | Private employee files | Yes | Yes | Yes | Yes | Employee owns file; existing format and lifecycle checks |
| `staffing.experience.self` | Own experience and assignment history | Yes | Yes | Yes | Yes | Manager-sourced assignments are read-only to employee |
| `staffing.invitation.respond` | Own invitations and assignment consent | Yes | Yes | Yes | Yes | Recipient, pending terms, dates and versions |
| `staffing.invitation.participate` | Read or send invitation messages | Yes | Yes | Yes | Yes | Recipient or eligible owning, inviting manager |
| `staffing.project.manage` | Create, list and update manager projects | — | Yes | — | — | Manager-created and owned projects |
| `staffing.candidate.evaluate` | Directory, recommendations and analyst | — | Yes | — | — | Existing directory fields, owned project and evidence scope |
| `staffing.invitation.manage` | Send, list and read invitations | — | Yes | — | — | Project ownership and applicable sender/role constraints |
| `staffing.assignment.manage` | Preview, confirm, change and finalize assignments | — | Yes | — | — | Ownership, consent, capacity and lifecycle |
| `staffing.workforce.read` | Staffing calendar, capacity and analytics | — | Yes | — | — | Project ownership or scoped roster; foreign data stays aggregated |
| `accounts.directory.read`, `accounts.provision.manage` | Directory and account provisioning | — | — | Yes | — | Pending renewal, explicit administrator confirmation, sealed import and synthetic restrictions |
| `performance.evaluation.participate` | Options, own and eligible assigned evaluations, author actions | Yes | Yes | Yes | Yes | Subject or assigned eligible reviewer; contextual role, state and confidentiality |
| `performance.track.manage` | Author manager and overall project tracks | — | Yes | — | — | Eligible employment or owned project and period |
| `performance.review.assigned` | Begin review, return, rate, record discussion, finalize and amend | — | Yes | Yes | — | Assigned active reviewer; assignment-bound employee reviews require manager |
| `performance.program.administer` | Cycles, designations, templates, exceptions and reassignment | — | — | Yes | — | Conflict checks; metadata access does not grant ordinary content access |
| `workspace.hr.enter` | HR shell and navigation | — | — | — | Yes | UI capability only until protected HR operations exist |

An active identity with an unrecognized role string currently still reaches
active-account-only operations. Preserve that behavior during equivalence
migration by treating the baseline identity/self-service capability as an
explicit authenticated rule, with no named-role grants for unknown roles.
Default-deny applies to unknown permission keys and all privileged operations.
Default-deny for unknown active roles is a deferred security correction.
It requires separate approval and data reconciliation. Inactive identities
never gain either class of permission. Preserve case handling of existing roles.

## Findings and decision register

| Class | Finding and impact | Recommendation and approval | Regression evidence or required check |
| --- | --- | --- | --- |
| A | Role checks are repeated across manager and account dependencies, PPR helpers and SQL, chat, and React routing. Drift risk is medium. [PPR](../backend/app/modules/performance.py) · [Chat](../backend/app/modules/projects/invitation_chat.py) · [App](../frontend/src/App.tsx) | Replace role-only comparisons incrementally after draft approval. Share normalized role policy with SQL bind parameters where safe. | Manager, account and PPR API tests; enumerate HR and mixed-case cases for each migrated operation. |
| A | `get_record` and evaluation listing encode parallel reviewer-visibility predicates. Manager-owned resource SQL recurs across project, invitation and assignment services. A generic loader can accidentally weaken locks or broaden scopes. [PPR](../backend/app/modules/performance.py) · [Assignments](../backend/app/modules/manager/assignments.py) | Consolidate only equivalent predicates within a domain and keep scope filters inside queries. Approve any changed ownership definition separately. | List/detail parity, named reviewer, discarded/draft visibility, foreign owner, race and lock behavior. |
| B | Analyst rechecks identity and manager role after inference. Replacing that with the initial request permission could disclose data after revocation. High-impact regression risk, no bypass confirmed. [Analyst](../backend/app/modules/manager/analyst.py) · [Conversation](../backend/app/modules/manager/conversation.py) | Keep both checks and isolated read sessions. No policy change required for preservation. | Add table-driven demotion, deactivation and project transfer during long-running requests; confirm no result or side effect escapes. |
| B | Several service operations accept a scoped actor ID and rely on their authorized callers. A new caller could bypass the router. High impact for assignment writes and PPR confidentiality; no exposed bypass identified. [Manager router](../backend/app/modules/manager/router.py) · [PPR actions](../backend/app/modules/performance.py) | Inventory caller trust boundaries before moving checks. Pass explicit authenticated context where needed, never a client-supplied role or actor. Retain service ownership checks. | Include direct API foreign-ID and relationship negatives and service call-site review. |
| C | Unknown active roles retain baseline employee access, while named privileged roles are explicitly checked. Public security impact depends on account data and policy. [Identity dependency](../backend/app/modules/auth/router.py) · [Provisioning validation](../backend/app/modules/auth/accounts.py) | Preserve baseline access initially. Require separate approval before denying these rows or altering provisioning history. | Add unknown-role, mixed-case, missing identity and inactive cases. |
| C | Administrator reviewer candidacy and program powers are independent from manager authority. The metadata endpoint currently returns version/status of unfinished visible-to-administration IDs, and designation history exposes authorized program metadata. [PPR administration](../backend/app/modules/performance.py) | Preserve current access and audit whether metadata requires stricter staff, project or conflict scopes. Changes need policy approval. | Verify admin can obtain only the existing metadata, cannot read unrelated detail, and cannot approve own exceptions or make conflicting reviewer changes. |
| C | Manager directory and recommendations use a broader candidate pool than roster-based analytics. Using one common filter would change eligibility or disclose data. [Invitations](../backend/app/modules/manager/invitations.py) · [Workforce calendar](../backend/app/modules/manager/workforce_calendar.py) | Preserve each published scope. Explicit approval required to change the candidate pool or aggregate disclosure. | Compare directory projection and analytics roster, including foreign scope and small datasets. |
| D | Multi-role grants, configurable authority and sensitive approval systems are deferred. Fixture role links do not confer privileges. [Fixture schema](../backend/dev_seed/verification_schema.sql) | Keep a code-defined registry and one role per account in this refactor. | Verify a fixture membership, job-title change or UI route cannot grant an operation. |

## Implementation and verification gates

1. **Permission foundation.** Add a small code registry and pure evaluator
   under the existing backend authorization boundary. Add a FastAPI dependency
   factory on top of `get_current_employee` and a reusable actor check for
   service contexts. Unit-test every matrix entry and unknown permission,
   mixed-case roles and inactive handling. No production route changes in this
   batch. Preserve existing HTTP error details and headers in adapters.
2. **Existing role migration.** Start with manager and account dependencies,
   then baseline employee operations, analyst and PPR. Migrate in domain
   batches and compare each operation to [the equivalence inventory](AUTHORIZATION_ENDPOINTS.md).
   Authorization of mixed PPR actions stays inside dispatch where the body and
   relationship are known. Keep role/ownership revalidation and locks. Gate on
   all documented operations mapped, no production grant diff, and scoped API
   regression suites passing on disposable PostgreSQL. No migration anticipated.
3. **Frontend alignment.** Centralize workspace presentation checks and reuse
   existing backend contextual flags. Avoid a second authoritative permission
   registry or changing JWT/session shape. Test login landing, direct URL
   denial, hidden and disabled actions, and 401 vs inactive and ordinary 403
   behavior for each relevant role on desktop and mobile.
4. **Security verification.** Compare baseline and proposed responses
   against the same isolated fixtures. Record allowed/denied status, error
   shape, absence of protected fields, and no mutations on denial. Include
   resource substitution, reviewer conflict, expired identity, concurrent
   changes and nonterminal/terminal workflow boundaries. Gate on complete
   backend and frontend suites, browser acceptance, lint and production build.

## Future compatibility and approval

Specialized roles are potential system roles independent from job titles.
Personnel and HR Manager scopes begin with Stage 11, Operations with Stage
12, Compensation/Payroll Readiness with Stage 13, and Performance and
Recruitment handoff with Stage 14. Once each business workflow and its scopes
are approved, add explicit registry grants to new roles using the existing
permission checks. Start generic HR at shell/self-service only, review and
assign specializations explicitly by account, and verify that transitions
grant only approved operations. Avoid automatic migration from job title,
department or current generic HR membership. HR Manager is not a global
override and compensation or case access needs independently reviewed grants.

Defer multiple roles per account, administrator permission visibility and
editing, database-backed grants, custom roles, permission approvals, and
additional separation-of-duties controls. Existing workflow conflict rules
remain enforced. No payroll engine, SkillPull functionality, or specialized
role implementation belongs in the immediate refactor.

The four implementation batches are approved for the 73 protected operations
in the equivalence inventory. Keep grouped grants confined to those operations
and preserve resource ownership, assignment scope, reviewer eligibility,
workflow restrictions, activity rechecks and concurrency controls. Keep
post-inference authorization in analyst requests. `workspace.hr.enter` is
UI-only and does not grant access to any future HR API.

Preserve administrator PPR metadata visibility, reviewer authority, manager
candidate and roster boundaries, and the HTTP denial contract. A material
deviation, grant expansion, policy change or unresolved security ambiguity
requires separate approval before proceeding. Use disposable test databases.
The approval covers implementation only and grants no authority to change
the live database or Git history.

## Equivalence verification

The refactor compares the pre-change snapshot and the refactored application
on the same disposable PostgreSQL schema and fixtures. The comparison covers
all 73 protected operations, including separate PPR action and track variants.
The 85 request variants match across nine identity states for status codes,
Bearer challenges, and denial details. The probes exercise routing, role
checks, missing resources, and invalid input. Domain regression tests and
live browser scenarios cover successful writes, ownership, reviewer
designations, lifecycle, and concurrency separately.

Backend role grants live in [the registry](../backend/app/core/authorization.py).
[Permanent authorization tests](../backend/tests/test_authorization.py) pin
the role matrix, inactive and unknown behavior, and representative HTTP
boundaries. [Frontend workspace selection](../frontend/src/appIdentity.ts) is
presentation-only. No migration is required.
