# Stage 10 performance evaluations

Open **Performance** in the manager or employee workspace. Each evaluation has
an author, a designated reviewer, a period, and a fixed template version.
Employee, manager, and project evaluations keep independent scores. SkillPool's
legacy assignment PPR fields, recommendations, and analytics retain their
existing behavior.

## Role and workspace access

| Application role | Employee Workspace and personal reviews | Manager Workspace and owned-project operations | Administration and PPR exceptions |
|---|---|---|---|
| Employee | Yes | ? | ? |
| Project Manager | Yes | Yes, subject to project ownership | ? |
| Systems Administrator | Yes | ? | Yes |

SkillPool stores one application role per account. Designation as a reviewer
provides access to the assigned review under its existing disclosure rules.
It does not route the reviewer into another workspace. Administrative access
provides exception and metadata actions without access to confidential ratings,
comments, or evidence solely through the administrator role. Administrators
cannot designate or reassign themselves as reviewers. Reviewer changes for
an administrator's own evaluation or reporting designation require an
independent administrator. An administrator who owns the project or is the
current reviewer also cannot change that evaluation's reviewer assignment.

## Tracks and periods

| Track | Author | Reviewer |
|---|---|---|
| Personal employee | Any eligible workforce member, including managers and administrators | Administrator-designated reviewer, then reporting manager |
| Project contribution | Workforce member with a qualifying overlapping or completed assignment | Authorized Project Manager responsible for the project |
| Manager | Project Manager | Designated Line Manager |
| Overall project | Project Manager who owns the project | Designated Area Head of Delivery |

Personal evaluations need recorded employment overlapping the applicable
fiscal quarter. The assignment contribution review has its own assignment
and fiscal-period identity. Overall project ratings have a separate project
identity. Post-project reviews retain their existing recorded-completion checks
and independently managed review window.

### Automatic fiscal schedule

Business dates are inclusive and use Asia/Manila. The fiscal year is named
for its starting April. Q1 is Apr?Jun, Q2 Jul?Sep, Q3 Oct?Dec, and Q4 Jan?Mar
of the following calendar year. Q4 is the annual record for the three recurring
tracks. Its evidence covers the fiscal year, clipped to project dates for an
overall project review. Assignment contributions cover the verified assignment
interval within the quarter. Annual ratings are assessed independently.

| Stage | Inclusive dates relative to quarter-end |
|---|---|
| Normal self-evaluation deadline | Day ?30 (submission compliance milestone) |
| Begin review and record discussion | Days ?29 through ?16 (14 days) |
| Counterremarks, reviewer responses and final approval | Days ?15 through ?2 (14 days) |
| Closeout | Days ?1 and 0. Late reviews can still finish before the cycle closes at the end of day 0 |

Authors can start, edit, and submit during the full fiscal cycle. The
server records a submission after day ?30 as late, retaining the original
deadline and an immutable submission timestamp. Late reviews can complete
all remaining steps through the last day without administrative intervention.
The assigned reviewer records the assessment and a completed discussion or
a reasoned waiver. The author then records counterremarks or acknowledges
the assessment, even if ratings did not change. Fresh reviewer ratings or
a revised discussion require a new author response before final approval.
Final approval locks the review immediately.

After quarter-end, incomplete records retain their workflow state, show as
overdue, and require a scoped, audited phase exception before further action.
An extension preserves the original compliance deadline. SkillPool never
automatically submits or finalizes a review.

New fiscal records use `FY2026-Q3`-style keys to preserve the meaning of
historical calendar-year keys. The existing API accepts `calendar: "fiscal"`
for fiscal drafts. The Performance workspace sends it for automatic periods.
Existing calendar-year and post-project records keep their original deadlines,
manual-cycle behavior, template, and audit history.

While the equivalent fiscal quarter is active, new April–June and
July–September recurring reviews use fiscal Q1 and Q2, respectively.
A manually reopened calendar-year period can be used for historical backfill
after the equivalent fiscal quarter closes, provided neither key already has
an original review for the same track and subject or overall project.
January–March legacy Q1 remains distinct from fiscal Q4, which records a full
fiscal year. Calendar-year annual, fiscal annual, assignment contribution,
and post-project reviews retain their separate identities. This comparison
uses cycle identity rather than project-clipped evidence dates. Creation
checks both equivalent keys under a transaction-scoped lock; the existing
unique index continues to protect duplicate requests with the same key.
Previously recorded reviews and their history are preserved.

## Review and scoring

1. Save a draft, then submit criterion ratings, supporting evidence and overall
   comments. A reviewer can begin the review or return it with a reason.
2. Enter reviewer ratings and written feedback. Changes to a rating, including
   adding or removing N/A, each require an explanation. An unchanged review
   moves directly to final review.
3. The author acknowledges or rebuts an adjustment in writing. The reviewer
   cannot skip this step. An employee review also requires the reviewer to
   record a completed one-on-one or select **No one-on-one meeting required**
   and provide a reason. The assigned reviewer authorizes the waiver. The
   employee can see the reason, and the audit history retains the reviewer,
   timestamp, and later changes. Recording a meeting in its place withdraws the
   waiver. A waiver satisfies only the discussion requirement. Project reviewers
   may record a Line Manager consultation. Manager reviews can proceed without
   a meeting.
   A reviewer can reconsider the proposed rating after an author response.
   A renewed adjustment opens another response round before finalization.
4. The reviewer records the final decision. The evaluation is locked, with the
   final score and timestamp written atomically. A reviewer can start an
   amendment with a reason. It goes through a fresh author and reviewer cycle
   and links back to the unchanged original for legacy and post-project evaluations.
   Fiscal windows support corrections before approval. A post-lock fiscal amendment
   workflow has not been introduced.

| Rating | Behavioral anchor |
|---:|---|
| 1 | Evidence shows consistent or material unmet expectations, taking context and support into account. |
| 2 | Some commitments were met, with recurring gaps that needed significant support. |
| 3 | Evidence shows the agreed expectations were generally met. |
| 4 | Evidence shows meaningful contributions above agreed expectations. |
| 5 | Evidence shows sustained contributions substantially above expectations and demonstrable impact. |

Rate each criterion from 1–5 or select Not Applicable with written justification.
The weighted result is the sum of each applicable rating times its weight,
divided by the sum of applicable weights. Scores round half up to two decimal
places. At least one criterion must be applicable. Administrators publish new
template versions with unique criteria and positive weights totaling 100.
Existing assessments retain their original template.

Use verified metrics where they exist and identify estimates and unavailable
data in the evidence. Assess defects with attributable evidence and context.
Assess reliability through commitments, communication and handovers. Approved
leave never changes a rating automatically. Distinguish verified cost savings
from estimates and consider what the evaluated person could control.

## Discarding an abandoned draft

Authors can discard their own original, never-submitted drafts from **My
evaluations**, even after the review window closes. The action requires
confirmation and the draft's current version. Returned submissions,
amendments, and evaluations belonging to someone else cannot be discarded.
An eligible replacement still follows the ordinary review-cycle rules.

Migration 016 adds the terminal `DISCARDED` state and excludes it from the
active uniqueness index and reviewer queue. The discard and its audit event
commit together. The draft, saved evidence, and prior audit events remain in
PostgreSQL, and the evaluation is hidden from ordinary lists and detail
views. Existing fiscal and legacy period-equivalence rules still apply to
active evaluations. Apply migration 016 before enabling discard on an
existing installation.

## Administration and API

Reviewer designations are prospective defaults. Individual designations apply
to recurring employee and manager-track reviews. Project designations apply
to recurring and post-completion overall project reviews. Each applies to
all periods for its subject. A designation does not change the reviewer on
an existing evaluation.

Migration 014 records every new designation and actual replacement in
`ppr_reviewer_designation_history`. Events include the scope of the
designation, target ID, original and replacement reviewer IDs, administrator,
timestamp, and action. Repeating the active reviewer is a no-op. The change
and its history commit together. Existing designations are preserved without
synthetic history. Their first recorded replacement captures the previous
reviewer. Reassignment on an existing evaluation still uses that evaluation's
own audit log.

Administrators can read designation history at
`GET /performance/administration/individuals/{subject_id}/reviewer-history`
or `GET /performance/administration/projects/{project_id}/reviewer-history`.
Results are newest first, accept `limit` (1–100, default 50) and `before_id`,
and return `events` and `next_before_id`. The response contains designation
metadata only. Apply migration 014 before using the designation write or
history endpoints. Existing evaluation views and active designation lookup
remain available during that rollout.

In **Performance administration**, an administrator can extend one phase for
an existing, unfinished fiscal evaluation. Enter the evaluation ID, phase,
new deadline, and reason. The extension may reopen an expired phase for that
evaluation only. The audit event records the actor, time, reason, original
deadline, previous deadline, and revised deadline. Self-approval is forbidden.
An extension cannot grant reviewer access or unlock a finalized evaluation.
A phase exception requires an existing review. A new fiscal review can be created late through quarter-end without an exception.

For a legacy cycle, select a calendar year and quarter or a post-project
cycle by project ID. Enter a reason and choose **Open cycle** or **Close cycle**.
Historical cycles require the same explicit approval and reason as current cycles.
An open post-project cycle still requires a recorded eligible assignment or
completed project. Closing a cycle stops new drafts. Existing evaluations and
amendments follow their usual permissions and workflow.

To authorize early annual review, enter the evaluation ID and a documented
reason under **Early annual review exception**. The audit history records the
administrator approving the exception. An administrator cannot approve their
own evaluation. Reviewer authority, required discussions, and author responses
still apply.

Performance administrators can designate project or quarterly reviewers,
publish templates, and reassign an open evaluation with a reason. Reassignment
revokes the former reviewer's access and restarts the submitted review. Author
evidence and historical audit events remain available to the authorized
participants. Administration exposes limited state metadata for reassignment.
Evaluation contents require author or reviewer access. Draft contents are
author-only, and reviewers need an active manager or administrator account.

Recurring employee reviews cover the employee across projects. An inactive
designated reviewer must be replaced before opening a new review. Reassigning
a recurring employee review records an evaluation-specific designation.
For manager and project reviews, update the Line Manager or Area Head
designation first, then reassign the evaluation. Post-project employee
reassignment requires the responsible project's current owner.
Reviewer authority describes how the reviewer was selected. Permissions
are checked against the reviewer account and evaluation state.

`GET /performance/options` lists eligible source records. `GET /performance`
lists the caller's assessments and assigned reviews.
`POST /performance` creates a draft and `GET /performance/{id}` retrieves it.
`POST /performance/{id}/actions` applies a versioned workflow action.
Administration operations and payloads are documented in FastAPI's OpenAPI
schema under **Performance evaluations**.

Migration `010_performance_evaluations.sql` creates the templates,
designations, evaluations and audit tables, together with access indexes and
immutability triggers. It adds no columns to existing tables and has no backfill.
It is transactional and the default template insert is retry-safe. Apply using
the versioned migration procedure. On a failed application the transaction
rolls back. Once evaluations exist, retain their schema and audit history if the
feature is taken out of service.

Migration `011_ppr_review_cycles.sql` adds the cycle state and immutable cycle
history tables. It creates no open cycles and updates no existing evaluations.
Apply it after 010 and before deploying the cycle-aware application.
If 011 is missing, the API returns HTTP 503 for cycle-dependent operations.
The workspace displays the prerequisite and keeps existing evaluation history
available to authorized users.

Migration `012_ppr_reviewer_authority.sql` expands the authority constraint
to support administrator designation and reporting-manager fallback labels.
It preserves existing evaluation and audit rows. Apply it before using
the updated draft creation and reassignment endpoints.

The administrator-only `POST /performance/administration/evaluations/{id}/correct-reviewer-authority`
accepts `version`, `subject_id`, `reviewer_id`, and `reason`. It corrects only
legacy recurring employee drafts labeled `project_manager` whose original
reporting-manager fallback can still be verified. It records the old and new
authority in a new audit event, preserves all earlier events, and increments
the draft version in the same transaction.
