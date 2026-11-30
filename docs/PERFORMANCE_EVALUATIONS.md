# Stage 10 performance evaluations

Open **Performance** in the manager or employee workspace. Each evaluation has
an author, a designated reviewer, a period, and a fixed template version.
Employee, manager, and project evaluations keep independent scores. SkillPool's
legacy assignment PPR fields, recommendations, and analytics retain their
existing behavior.

## Tracks and periods

| Track | Author | Reviewer | Eligible periods |
|---|---|---|---|
| Employee | Employee | Administrator-designated reviewer, or the reporting manager when there is no designation. The project owner reviews a post-project assessment. | Q1–Q3, full-year Q4, or a personal assignment with a recorded completion and valid effective dates. A confirmed assignment with recorded dates that ended on a completed manager-owned project can also qualify. |
| Manager | Manager or administrator | Designated Line Manager | Q1–Q3 or full-year Q4 |
| Project | Manager who owns the project | Area Head of Delivery explicitly designated for the project | Q1–Q3, full-year Q4 clipped to the project's dates, or a separate assessment after recorded project completion |

Periods use inclusive calendar dates in Asia/Manila. Recurring cycles start
closed and can be opened by a performance administrator once the quarter begins.
Q4 can open on October 1 and represents the whole calendar year.
Individual recurring reviews require a recorded employment
overlap. Project recurring reviews require a project overlap, so a partial-year
project reports on the part of the year it was scheduled to run. Recurring
reviews can be submitted after their assessment period ends. Annual review
submission and finalization wait until January 1, even when a project ended
earlier, unless an administrator documents an exception on that evaluation.
A historical
review records the reviewer designation at creation. The system cannot infer
earlier reporting relationships from the current employment record.

Review the full year's evidence for annual assessments. Consult earlier
quarterly evaluations where their evidence is relevant. The system does not
average quarterly scores into an annual score. The subject, track, and period
uniquely identify an original evaluation. An amendment is a subsequent version
of that same evaluation.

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
   and links back to the unchanged original.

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

## Administration and API

In **Performance administration**, select a year and quarter or a post-project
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
