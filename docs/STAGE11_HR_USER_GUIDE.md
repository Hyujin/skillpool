# HR workspace and business process guide

Start with **Personnel** for a specific person. Search by display name or intake reference and narrow by department or account linkage. The directory contains HR personnel in the departments you are authorized to see. An application account or an older staffing record alone does not create a personnel entry. If someone is missing, clear the filters and confirm scope and linkage before creating a record.

## Where to work

| Area | Purpose |
|---|---|
| Overview | See authorized departments, unit and personnel previews, and shortcuts to work queues. |
| Personnel | Create a pre-employment record or open a profile. Overview summarizes the person. Manage employment contains dated actions and audit detail. Official identity contains legal revisions. Onboarding tracks account setup. History combines visible employment changes by date. |
| Organization | Choose a department to view units. Open the creation or edit control only for the unit you intend to change. |
| Onboarding | Find linked or unlinked personnel and open the checklist. Linking alone does not establish employment eligibility. |
| Requests & Approvals | Choose identity, classification, reporting or reconciliation. Review the person, evidence, dates and your relationship to the request. |
| Inbox | Read private reporting notices, decisions and downstream review tasks. This is not a general email inbox. |
| Future modules | The disabled entries describe future work. |

## Lifecycle

```mermaid
flowchart TD
  A[Personnel intake] --> B[Verify official legal identity]
  B --> C[Start employment]
  B --> D[Verify work identity and hand off]
  D --> E{Administrator review}
  E -->|Return| D
  E -->|Approve| F[Link existing or provision new account]
  F --> G[Activate credentials if needed]
  C --> H[Active employment from start date]
  H --> I[Change position, department or manager]
  H --> J[Propose classification change]
  J --> K[Independent HR decision]
  H --> L[Resignation notice or end employment]
  L --> M[Separated from effective date]
  M --> N[Rehire under same personnel identity]
  N --> O[Administrator reactivation review]
  N --> H
  G --> P[Check account, role and employment at sign-in]
  H --> P
  O --> P
```

Account setup and employment have separate dates and controls. The diagram shows related workstreams, not a mandatory sequence for every hire. Check the actual record and prerequisites. All business dates use Asia/Manila.

## New hire

1. HR checks for an existing person and chooses **Create pre-employment record**. Record the intake name and authorized department. The issued intake reference identifies the personnel file. It is separate from the employee number.
2. Open **Official identity**. Record or edit the legal name and verify it against appropriate evidence. A changed revision can invalidate prior verification. The account display name and verified legal name can differ.
3. Open **Onboarding**. Correct intake details if necessary. Verify the work email and identity, then submit the handoff. Resolve a returned handoff with fresh verification. Do not approve a superseded handoff.
4. The Administrator reviews the account handoff, checks for existing accounts, and links or provisions only a confirmed match. Return ambiguous cases. Protect activation codes. HR should never request a password or activation secret.
5. HR chooses **Manage employment → Start employment**. Confirm the real start date, classification, department, position and optional unit. Employment can be scheduled. Verify the assigned employee number when available. Activation alone does not grant access before employment.
6. Check the profile, employee self-service and any employment authority or staffing follow-up. Confirm HR authority only after validating the source records. A missing value or restricted history is not proof that an event never happened.

## Changes during employment

- **Movement.** Choose **Change department or position**. Check the existing placement, destination, unit, title and effective date. The new placement changes authorized visibility and staffing reads. A transfer can remove your own access. It does not rewrite project membership.
- **Classification.** Open **Change employment classification**. Select a distinct classification and a date today or later, after the last classification start and before separation. Record the justification. The requester sees the pending change. A different authorized HR officer opens **Requests & Approvals → Classification → Awaiting my review**, checks the record and approves or rejects. Approval takes effect on the specified date. A stale or expired proposal needs reassessment.
- **Reporting.** Open **Change reporting manager** and verify the eligible manager, effective date and reason. Check the resulting assignment. A hierarchy cycle or invalid employment interval is blocked. End a relationship explicitly when appropriate. Do not use a prospective assignment to repair the past.

## Separation and return

**Record resignation notice** captures the received date and schedules separation. **End employment** records a separation directly. Review category, justification, the first day no longer employed and any reporting dependencies before confirming. A last employed day of 30 June means a separation date of 1 July. Check project handovers with the responsible managers. Account access ends at the effective boundary even if the account is still marked active.

For a returning worker, use **Rehire** on the existing personnel record after separation becomes effective. Verify identity again as required. Start a new employment period with the correct placement and classification. Keep the prior employee number and history. An independent Administrator reviews reactivation for the new period. A prior session does not authorize the new period.

## Corrections, evidence and independent decisions

**History** shows the latest effective dates first. Scheduled entries are future changes, current entries span today, completed entries are past events or closed intervals and corrected entries record amendments. Historical corrections normally use the recording date. Reporting corrections identify the affected interval. Use **Manage employment → Employment history** to inspect the underlying records, change the history view and page through evidence. A correction fixes inaccurate facts. A movement records a genuine change.

- For an incorrect start, placement, initial classification, separation date or category, choose the original entry and its correction action. Verify the original and replacement facts, include the requested justification and confirm. The original remains auditable. These direct correction paths have their own validation rules.
- Employees request legal identity corrections through their official record. Scoped HR reviews the proposed and current revisions under **Identity corrections**. Reload on version conflict.
- For one employee, choose **Personnel > employee name > History > Reporting history**. The link in **Manage employment** opens the same view. Verify the name, number and employment status before opening **Request a reporting correction** under the original assignment.
- For the general queue, open **Requests & Approvals > Reporting corrections**. Filter by responsibility and status. Use **Inbox** for personal history, decisions and downstream reviews. Other workspaces open **Reporting corrections** from their notification strip. Visible evidence and actions depend on the signed-in account.
- An employee or scoped HR officer may request a historical reporting correction for part of an existing assignment. Supply the manager's work email, affected dates, reason and available evidence reference. A different scoped HR officer must decide. Neither the employee nor either manager can approve. Administrator access alone is insufficient. For example, if HR A proposes a change from manager M to N, HR B must have the required scope and must not be the subject, M or N. Both managers receive the decision without private evidence.

## Read the onboarding checklist

1. Check **Official identity** for a current, verified legal record when prompted. Then verify the work identity in **Onboarding**.
2. Submit the account handoff. The checklist explains when the request is blocked or waiting for Administrator review. If returned, address the reason and verify the work identity again.
3. The Administrator provisions or links the account. For a newly provisioned account, the account holder uses the secure activation code to set a password.
4. Check **Employment commencement** and **Application access** separately. If the backend determines that the activated account will be eligible at its scheduled commencement, the checklist shows the date. Eligibility is evaluated again at sign-in. For a rehire that requires reactivation, the Administrator must authorize the current episode.

See the [Administrator guide](STAGE11_ADMINISTRATOR_GUIDE.md) for provisioning, linkage and reactivation.
- Use **Reconciliation exceptions** for discrepant employment authority, corrected history and unresolved assignment follow-up. Recording a review does not itself correct a record. If permissions change or a version conflict occurs, reload and compare before submitting again.

## Business consequences and glossary

**Placement** means department, optional unit and position for a dated interval. **Employment period** means one uninterrupted spell of employment. **Classification** describes terms such as regular or contractual. **Scope** means the departments the operator is authorized to access. **Handoff** is the HR request for Administrator account action. **Reconciliation** confirms which employment evidence governs downstream decisions. **PPR** means the performance evaluation workflow.

Reporting history influences future individual reviewer selection at period end, subject to explicit reviewer precedence. It does not automatically reassign existing reviews or reopen final evaluations. Authorized reviewers record manual outcomes for affected open reviews. Staffing signals cover overlapping active assignments and unresolved invitations linked to either affected manager as project owner or inviter. Historical decisions remain intact. Project allocation describes scheduled capacity, not billable utilization.

**For HR specialist validation:** confirm the preferred terminology for local classifications, acceptable verification evidence, separation categories, notice handling and handover ownership. Confirm that working-day capacity reflects actual schedules. The consolidation introduces no new approval powers or allocation rules.
