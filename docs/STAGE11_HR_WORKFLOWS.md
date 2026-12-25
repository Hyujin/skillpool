**Stage 11 closed for local development.** See the [accepted scope and limitations](STAGE11_UX_ACCEPTANCE.md). Earlier mission notes and policy proposals retain their historical context. Closure does not approve deferred proposals or certify production readiness.

# Stage 11 HR workflows

Use the [workspace guide](STAGE11_HR_USER_GUIDE.md) for onboarding, changes, corrections and approvals. The [consolidation audit](STAGE11_HR_CONSOLIDATION.md) documents scope, navigation and verification.

## Correcting a past reporting relationship

From reporting history select the original assignment, enter the proposed manager's work email, first and last affected days, reason and any evidence reference. The requester can withdraw an undecided request. Independent HR reviews the version and decides. A stale request requires fresh review of the source history. Approval updates historical lookups. Authorized reviewers open the workspace notice, inspect the linked workflow and record a disposition. Any change to the underlying workflow requires its own ordinary authorization. See the [decision register](STAGE11_BUSINESS_DECISIONS.md).

## Mission 2 implementation status

Mission 2 path is verified intake → pending handoff → linked, returned, rejected or cancelled. A return preserves the old decision and requires fresh verification before a new submission. Cancellation is limited to pending requests. Rejection is terminal. Linking requires an active unlinked Employee account with a unique matching normalized work email and name, plus an explicit administrator identity attestation. A conflict can be returned to HR. Account activation and employment remain separate; employment transitions and review of broader evidence remain deferred.

## Mission 1 implementation status

The Personnel and Organization links are active in Mission 1. A scoped HR operator creates an intake record, sees it in the directory and opens an account-free detail view. Unit and job title edits are separate from employment. HR can create, rename or deactivate HR-local units without moving personnel or changing existing project ownership. Episode history displays stored dates or an explicit empty state. Verification, activation handoff, transfers across departments, separation and rehire remain deferred.

See the [API contract](STAGE11_HR_ARCHITECTURE.md) and [approval decisions](STAGE11_HR_REQUIREMENTS.md). All transitions below are proposals.

## Onboarding and employment

```mermaid
stateDiagram-v2
  [*] --> Prospect
  Prospect --> Onboarding: Start checklist
  Onboarding --> Verified: Independent verification
  Prospect --> Cancelled: Approved cancellation
  Onboarding --> Cancelled: Approved cancellation
  Verified --> Cancelled: Cancel before first episode
  Verified --> Active: Approve effective start
  Active --> Suspended: Approve suspension
  Suspended --> Active: Approve resumption
  Active --> Separated: Approve separation
  Suspended --> Separated: Approve separation
  Separated --> Active: Open a new verified episode
```

The first four nodes are onboarding states; Active, Suspended and Separated describe employment. Leave remains an independent domain; preserve legacy ON_LEAVE until specifically reconciled. Rehire is a new episode rather than a persisted employment status. Account activity is separate. Conceptual rehire arrow creates a record; a separated episode remains terminal.

| Transition | Authority and prerequisites | Effective dates, evidence and effects | Recovery and audit |
|---|---|---|---|
| Create prospect / start onboarding | Scoped HR; minimum name and scope; duplicate reconciliation | No employment or login required; checklist distinguishes unknown from verified | Audited creation and checklist event; resolve uncertain duplicates before verification |
| Verify | Second scoped HR; independent of proposer and subject; required identity and planned employment/organization checked | Record verification time and opaque evidence reference; no automatic login | Return to onboarding with reason if facts need correction; preserve earlier verification |
| Link or provision account | Admin with approved verified handoff; explicit existing identity choice or collision-free provision | Existing authorization, token issuance and activation; role determination remains administrator-owned; link does not activate employment | Abort account/link transaction on conflict; resolve mistakes through reviewed identity reconciliation; record handoff and receipt, never token |
| Activate employment | Scoped HR proposal and independently approved start; verified type, start and primary assignment, unique number if mandatory, account may remain pending | Execute on effective date in initial scope; writes episode and projection; optional self-service account activation follows existing flow | Correct via approved revision with provenance; never synthesize a missing date |
| Suspend / resume | Scoped employment authority and independent approval; episode active or suspended as appropriate | Effective today; require reason code/evidence reference, publish status only | Reversal is a separate approved event; existing account and staffing records unchanged |
| Separate | Scoped employment authority and independent approval; outstanding assignments, invitations, owned projects and review obligations identified where visible to the workflow | Effective today, record boundary and approved reason. Queue named owners for manual follow-up; preserve existing access until separate authorized action | Correct date/status only by superseding event after impact review; preserve historical records |
| Cancel onboarding | Scoped HR and independent approval; no started episode | Allowed from prospect through verified; if linked, route account review separately | Audit reason; no deletion, token mutation or implicit account disable |
| Transfer, promotion, reporting or office change | HR scope over source and destination, independent approval, valid references and reporting graph | Effective today; close prior primary slice and publish new one; do not reassign projects or reviewers | Superseding correction when necessary; show before/after organization references in authorized timeline |
| Backdated correction | Scoped HR proposal and independent approval, trusted evidence | Reject overlap, inverted intervals and corrections that create unresolved downstream eligibility conflicts; require explicit impact approval before allowing such cases | Append correction and preserve transaction time and prior facts; existing PPR and assignments retain their original references |
| Rehire | Verified same person, previous episode closed and no overlap, independent approval | New episode and primary assignment; retain number and identity. Account reactivation follows separately approved account procedure | Audit new episode and previous reference; do not copy former manager or reviewer as the new default |

Repeat or out-of-order transitions return a conflict and preserve state. A late execution must be replanned or submitted as a backdated correction. Activation requests for the wrong or cancelled handoff are rejected. Existing legacy login activations retain their contract; no HR verification check is added globally to activation.

## Rehire options

- **One person with multiple episodes** preserves skills, certifications, assignments and evaluation IDs. Recommend this design with identity proof, distinct new dates and explicit account reactivation. Historical manager and review records stay associated with the original period; record retention considers the person's entire history.
- **New account and employee row for each hire** isolates account access by employment episode but fragments skills and PPR, duplicates identity and requires a private authoritative person mapping anyway. Reserve for explicitly approved exceptional identity reconciliation, with no automatic merging.

## Workspace and employee journeys

Reuse [HRWorkspace](../frontend/src/pages/HRWorkspace.tsx), [WorkspaceShell](../frontend/src/components/WorkspaceShell.tsx), the app’s session/API conventions and accessible dialog patterns already used in administration. Keep role/permission routing separate from record authorization. Enable Employee Lifecycle entries incrementally as their APIs land. HR Operations & Services, Compensation & Benefits and Strategic HR remain Coming Soon.

- Overview surfaces scoped onboarding and pending decisions, with no counts outside scope. Directory offers search, scoped filters, pagination, accessible rows and a mobile stacked view. Clear stale results on scope/filter changes and separate loading, empty and failure.
- Record view groups verified identity, employment timeline, organizational history, and audit only with its separate permission. Display unknown dates explicitly. Offer link/transfer/separation previews with consequences, scoped confirmation, keyboard focus return and attributable feedback.
- Onboarding shows a checklist, blockers, draft context, verification and handoff status. The administrator gets a minimal handoff panel. Reveal activation codes only through the existing administrator provisioning flow.
- Employee Workspace adds a read-only personnel view and correction request status. HR gets a review queue with redacted comparisons; conflict errors reload current facts without silently overwriting input. Denied, inactive-session and obsolete-request states are explicit. Direct API responses enforce the same field rules as the UI.
