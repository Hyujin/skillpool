**Stage 11 closed for local development.** See the [accepted scope and limitations](STAGE11_UX_ACCEPTANCE.md). Earlier mission notes and policy proposals retain their historical context. Closure does not approve deferred proposals or certify production readiness.

# Stage 11 HR requirements

The [lifecycle traceability matrix](STAGE11_PHASE_2B6_ACCEPTANCE.md) covers implementation through 2B.6. The [decision register](STAGE11_BUSINESS_DECISIONS.md) records the approved scope of historical reporting changes and disclosure rules.

## Mission 2 implementation status

Mission 2 implements explicit name and work-email verification with a selected method and optional opaque evidence reference. Approved-record verification requires that reference. Handoff decisions are administrator-owned. Pre-start account activation is allowed through the existing workflow and leaves employment untouched. No new employment access policy was adopted.

## Mission 1 implementation status

Scoped pre-employment intake requires a full name and a department. Names may repeat. SkillPool generates an immutable intake reference when the caller omits one. Existing references and the department-level uniqueness contract for explicit legacy inputs outside the generated format are preserved. The intake reference is separate from the proposed employee number and is never used for recruitment identifiers. Only unit and job title are editable in the intake detail form. Formal legal-name verification and corrections remain proposals.

Stage 11 covers personnel records, onboarding, employment episodes, organizational assignment and employee corrections. Leave administration, payroll, compensation, employee relations, strategic analytics and SkillPull recruiting remain separate. The [HR roadmap](HR_WORKSPACE_ROADMAP.md) supplies the stage boundaries. See the [architecture](STAGE11_HR_ARCHITECTURE.md), [workflows](STAGE11_HR_WORKFLOWS.md), [security assessment](STAGE11_HR_SECURITY.md) and [implementation plan](STAGE11_HR_IMPLEMENTATION_PLAN.md).

## Confirmed baseline

- Account provisioning inserts an inactive employee row and issues a digest-backed activation grant. Activation locks the account, consumes the grant and sets the password and activity independently of employment. Ordinary provisioning does not create employment. Synthetic provisioning can create employment, availability and skill records. [Account service](../backend/app/modules/auth/accounts.py) and [migration 013](../backend/migrations/013_account_activation.sql).
- The code-defined registry grants active-account self-service, including baseline access for unknown active roles. Manager and administrator grants are explicit. HR has employee self-service and UI workspace entry; the shell has no HR business screens. [Registry](../backend/app/core/authorization.py), [identity helper](../frontend/src/appIdentity.ts), [HR workspace](../frontend/src/pages/HRWorkspace.tsx) and [authorization contract](AUTHORIZATION_ENDPOINTS.md).
- The employee profile PATCH follows a self-service field schema. Profile storage also contains private legacy fields. Table presence alone does not establish a public read or write contract. [Profile API](../backend/app/modules/profile.py) and [migration 015](../backend/migrations/015_employee_self_service_profile.sql).
- Migration 004 creates a one-row employment snapshot with nullable hire and reporting facts, departments, titles, availability and leave rows. Assignment confirmation checks an active account, ACTIVE employment and hire/date bounds. Recommendations and calendar consume employment facts under their own existing rules. Recurring PPR reads employment overlap and reporting-manager fallback; post-project review has assignment-specific provenance. [Workforce schema](../backend/migrations/004_workforce_schema.sql), [confirmation](../backend/app/modules/manager/assignments.py), [recommendations](../backend/app/modules/manager/recommendation_repository.py), [calendar](../backend/app/modules/manager/workforce_calendar.py) and [PPR service](../backend/app/modules/performance/).

## Field ownership and access proposal

Employee self-service is subject-only. HR in this table means a scoped actor with the appropriate operation and field grant; administrators and project managers retain their current views. Names and work facts already exposed by existing staffing contracts retain those contracts. Verification and approval below govern the new HR flows.

| Field and purpose | Authority and existence | Read / write / correction | Validation, history and sensitivity |
|---|---|---|---|
| Work email, display name, role, credential and account activity | Existing employee identity | Existing account operations; employee requests work-email/display-name correction separately; HR sees only linked work identity and activation state | Preserve current email normalization and uniqueness. No credential, token or role mutation through HR. Account audit and lifecycle stay separate. Restricted identity metadata |
| Legal given, middle, family and suffix components for personnel identification | New effective revisions; no trusted legal name inferred from display name | HR and self; HR creates/updates with independent verification; self proposes correction | Unicode, optional middle/suffix, approved support for mononyms; no unique name rule; preserve verified revisions. Restricted |
| Preferred name and professional summary | Existing profile | Self via existing profile controls; no HR override or second column | Keep existing length rules and visibility; no new HR history; personal |
| DOB for identity verification | Existing private profile column, no new copy | Preserve existing exposure; defer HR collection and verification until purpose and field grant approved | Calendar date, no future dates; no uniqueness or duplicate matching solely by DOB. Sensitive |
| Personal email, mobile, address lines, locality, province, region, postal code, country | Existing profile columns | Existing self-service contract; defer HR access and mandatory collection | Reuse existing validation; any later verified-history requirement needs a purpose and retention decision. Restricted |
| Emergency contact name and phone | Existing profile columns | Preserve existing exposure; defer expanded access | Collect minimum for a defined emergency use case; no bulk export. Third-party personal data |
| Employee number | Existing snapshot has unique nullable number; new personnel-level canonical number after reconciliation | Scoped HR and self; HR issues, self requests correction; independent review of replacements | Normalize under approved issuing rule; never reassign to another person; retain change history; restricted |
| Employment type, hire and regularization dates, separation date, effective status | Existing snapshot; authoritative episode and state history once enrolled | Scoped HR and self; HR proposes and independently approves consequential changes; self requests corrections | Existing type vocabulary initially; date ordering, nonoverlap, never infer dates, retain episode and transition history; restricted |
| Department, title, reporting manager, office, work arrangement, seniority | Existing references/facts in snapshot; authoritative dated organizational assignments for enrolled records | Scoped HR and self; HR proposes changes, reviewer checks reporting and date rules; self requests correction | Active reference on effective date, no self/cyclic reporting, allowed seniority/arrangement; retain history; internal with restricted access by scope |
| Separation category and evidence reference | New restricted transition metadata | HR only; self sees effective date/status, subject access to other data through policy; HR approval | Controlled reason code and opaque evidence reference; no evidence uploads or unrestricted notes in Stage 11; sensitive |
| Verification, completeness, actor, effective dates and correction reasons | New workflow metadata | Scoped HR; self sees own published data and correction status; system writes attribution | Derived completeness with explicit unknown values, controlled reasons, immutable event history; restricted |
| SSS, PhilHealth, Pag-IBIG and TIN | Deferred, no Stage 11 payload or storage | Future independently authorized field grant, self correction through dedicated flow | Confirm agency rules before validation; encrypt, mask, audit access and prohibit raw logs; sensitive |
| Salary grade, staffing mobility preferences, availability and leave | Existing separate domains | Existing access only | Preserve untouched during HR snapshot publication; future HR operations and compensation require separate policy |

## Approval decisions

1. Confirm HR record boundaries and initial account assignments. Draft uses explicit organizational scopes and distinct HR approvers, with no default global scope.
2. Approve HR-verified onboarding handoff to Administrators, including who may issue activation before employment begins and whether pre-start self-service is desired.
3. Decide whether separation requires coordinated account suspension and ownership transfer, who approves it, and what separated employees may access. Draft defaults to explicit handoff with no automatic account change.
4. Approve employee-number ownership and normalization, legal-name verification evidence, date/time policy, approval thresholds and backdated correction rules.
5. Determine what evidence is authoritative for existing accounts, missing hire dates and prior employment episodes. Unverified legacy rows remain legacy.
6. Decide how PPR handles a quarter spanning multiple employment episodes and organizational managers without current reviewer eligibility. Adoption of episode-aware PPR requires separate approval.
7. Approve legal basis, field access, employee correction/access processes, incident response and retention with the organization's privacy lead. Defer sensitive identifier and emergency-access expansion.
