# SkillPool HR Workspace roadmap

**Stage 11 is approved and closed for local development as of December 25, 2026.** The [overall roadmap](SkillPool_Development_Roadmap_Phase4_to_Phase9.md), [final acceptance matrix](STAGE11_UX_ACCEPTANCE.md) and [decision register](STAGE11_BUSINESS_DECISIONS.md) govern the delivered scope. Use the [design system](DESIGN_SYSTEM.md) for frontend changes. Stages 12–14 remain future proposals.

The original capability assessment below describes source at `c1fb8d1`. It preserves planning context. Proposals outside the authorized scope remain deferred.

## Existing capability and gap matrix

| Capability | Current implementation and source of truth | Required extension | Stage | Dependencies |
| --- | --- | --- | --- | --- |
| Identity, access and activation | **Implemented.** `employees.id` connects records and JWT identity. The same row currently stores email, password hash, role and account activity. Administration provisions pending accounts and issues activation codes. Roles are employee, manager and admin. [Employee model](../backend/app/shared/models.py) · [Account service](../backend/app/modules/auth/accounts.py) | Make provisioning attach to an existing HR-created identity through a controlled, retry-safe handoff. Introduce scoped HR permissions. | 11 | Existing identity, Administration, activation |
| Personal profile and personnel data | **Implemented for self-service.** The profile API has a write allowlist and can change the account display name. Migration 015 extends `employee_profiles`. Official personnel data and statutory identifiers have no HR workspace. [Profile API](../backend/app/modules/profile.py) · [Migration 015](../backend/migrations/015_employee_self_service_profile.sql) | Define official name and field ownership alongside current self-service. Establish restricted identifier collection and later compensation-domain access. | 11, 13 | Identity, privacy, existing profile contract |
| Employment and organization | **Partial.** Migration 004 supplies `employee_employment`, employee number, dates, status, employment type, reporting manager, department, job title and grade references. Migration 002 supplies offices. Staffing and PPR read employment. Controlled synthetic import can populate some facts. [Migration 004](../backend/migrations/004_workforce_schema.sql) · [Migration 002](../backend/migrations/002_manager_requirement_projections.sql) · [PPR](../backend/app/modules/performance/) | Add official master-data stewardship, position and classification policy, effective-dated changes, approvals, separation, and headcount. | 11 | Existing organization references, staffing and reviewer fallback |
| Leave | **Partial.** Numbered schema includes leave types and requests, including pending, approved, rejected and canceled states. Staffing and calendar consume leave. The dashboard shows a placeholder. Balances and approval tables appear in the disposable fixture, which does not establish a production workflow. [Migration 004](../backend/migrations/004_workforce_schema.sql) · [Capacity consumer](../backend/app/modules/manager/workforce_calendar.py) · [Dashboard](../frontend/src/pages/Dashboard.tsx) · [Fixture schema](../backend/dev_seed/verification_schema.sql) | Extend existing requests with configurable policy, accrual, balances, approval authority and reconciliation. | 12 | Stage 11 organization and approver scope, staffing availability |
| Attendance, schedules and employee services | **Schema evidence or planned.** Attendance structures exist in the fixture. The registered application routers do not expose an attendance, leave-management, overtime or generic HR service workflow. [Fixture schema](../backend/dev_seed/verification_schema.sql) · [Router registration](../backend/app/main.py) | Add schedules, holidays, attendance and corrections, overtime, employee requests, notifications and approval history. | 12 | Stage 11 identity and reporting hierarchy, Stage 12 policy |
| Employee documents and 201 files | **Partial.** Employee-scoped uploads and downloads exist. They do not provide official personnel document custody or HR case access. [File handlers](../backend/app/modules/files/router.py) | Reuse suitable storage controls and add separate custody, access, retention and audit for HR records. | 12 | Stage 11 scope, private storage and lifecycle |
| Compensation, benefits and payroll inputs | **Partial modeling.** Salary grades are in migration 004 and staffing has planning-grade and budget fields. Salary bands and employee compensation appear in the fixture. Stage 3 salary review code is separate from live staffing. [Migration 004](../backend/migrations/004_workforce_schema.sql) · [Manager contracts](../backend/app/modules/manager/router.py) · [Fixture schema](../backend/dev_seed/verification_schema.sql) · [Salary review draft](../backend/stage3_salary_review/budget.py) | Establish governed bands, individual pay and benefits, effective-dated history and approved payroll input output. Validate compatibility before reusing legacy tables. | 13 | Stages 11–12, restricted compensation permissions |
| Performance, skills and workforce intelligence | **Implemented in existing scopes.** PPR has employee, manager and project tracks, reviewer and cycle controls, audit history and locking. Manager analytics uses the owned roster. Skills and certifications are employee-scoped. [PPR workflow](PERFORMANCE_EVALUATIONS.md) · [Analytics](../backend/app/modules/manager/workforce_analytics.py) · [API inventory](ai-context/API_REFERENCE.md) | Add separately authorized HR oversight, development plans, headcount, turnover and tenure reporting, and succession foundations. | 14 | Stages 11–13 as applicable, PPR, skills, staffing, analytics |
| Employee relations and ATS | **Planned.** Existing workspaces have neither an HR case workflow nor a SkillPull handoff. [Existing roadmap](SkillPool_Development_Roadmap_Phase4_to_Phase9.md) | Add independently restricted cases and specify an external hiring handoff. | 14 | Stage 11 onboarding identity, Stage 12 restricted documents |

## Architecture and ownership

Retain the modular FastAPI application, React workspace shell and PostgreSQL
identity. The proposed HR service boundaries below describe responsibilities,
with endpoints, table shapes and the permission representation deferred to
stage design. Existing workspace and actor checks remain in force.

```mermaid
flowchart LR
    ATS[Future SkillPull ATS] -->|Approved hire handoff| HR[HR Workspace]
    HR -->|Official employment and organization| ID[Canonical employee identity]
    Admin[Administration] -->|Provision and activate| ID
    Employee[Employee Workspace] -->|Self-service and requests| ID
    ID -->|Scoped employment and availability facts| Manager[Manager Workspace]
    ID -->|Subject and eligibility facts| PPR[Existing PPR]
    HR -->|Scoped program oversight| PPR
    HR --> Pay[Restricted compensation]
    HR --> Cases[Restricted employee relations]
```

| Authority | Owns | Boundary |
| --- | --- | --- |
| HR personnel operations | Official identifiers, employment and organization history | Record and person scope. An employment decision must not silently grant application roles. |
| Account Administration | Login provisioning, credential lifecycle and access grants | Employee ID is the handoff key. Preserve activation's single-use and replay protections. Account activity and employment status are separately governed. |
| Employee | Existing editable profile and own requests | Resolve display versus official name without silently changing the current profile contract. Official fields, approval results and history require distinct permissions. |
| Manager or delegated approver | Assigned approval tasks and existing owned-project staffing | Reporting hierarchy and project ownership have distinct meanings. Only staffing-relevant leave and employment facts cross into the manager planning scope. |
| Compensation specialist and approver | Individual pay, benefits and controlled payroll inputs | Separate permissions for reading amounts, changing them, approving them and exporting them. Grade and band metadata carries no implied access to actual pay. |
| PPR participants and program operators | Existing evaluation actions and separately approved program oversight | Preserve assigned reviewer, author, conflict, visibility, designation and finalized-history rules. Program reporting starts with authorized metadata or aggregates. |
| Employee relations assignee | Scoped case records and evidence | Separate case access, restricted attachments and disclosure logs. General HR access grants no case access. |

### Integration and privacy requirements

- Allocate or link one canonical employee ID per person. The current employee
  row requires account fields, so Stage 11 must explicitly choose between an
  inactive pre-activation row with a pending credential or an additive account
  separation that preserves identity and existing token relationships.
- Use effective dates plus recorded timestamps and actors. Preserve original
  facts when correcting history. Protect approval and audit writes atomically
  with optimistic version checks or transactional locks where appropriate.
  Resolve existing overlaps and unknown legacy fields before backfilling.
- Enforce permissions at API and service boundaries, including queries,
  downloads and exports. Inspect each installation before proposing additive
  migrations. A fixture, schema comment or legacy table is evidence for
  compatibility review, not proof of an operational contract.
- Limit statutory identifiers and documents to justified collection and
  authorized use. Mask sensitive fields, protect storage and transport, audit
  sensitive reads and exports, and keep raw values out of general logs, AI
  prompts and staffing APIs. Plan retention, deletion, legal holds and
  correction procedures by record class. Obtain employer and privacy/legal
  approval for lawful basis, notices, required identifiers, retention,
  cross-border processing and response obligations. This is planning,
  not a legal compliance determination.
  [Philippine National Privacy Commission implementing rules](https://privacy.gov.ph/implementing-rules-regulations-data-privacy-act-2012/)

## Stage 11 — HR Foundation & Employee Lifecycle

HR becomes the steward of official employee master data. Bundle onboarding
and provisioning coordination, personnel and statutory identifiers, departments,
positions and classifications, reporting hierarchy, employment types and dates,
probation, regularization, contract renewals, promotions, transfers, separation,
and scoped HR headcount and history.

**Onboarding.** HR records or links the person after duplicate reconciliation,
creates an employment record with approved start terms, and requests account
provisioning. An authorized administrator verifies identity, email and access
role, then issues or renews a pending activation. The employee activates
privately. Proposed onboarding checkpoints are recorded, provisioning requested,
activation pending, and activated. Expiry, duplicate email and conflicting
employee numbers must leave the existing identity intact. Retried handoffs
must return to the same employee record. Log identity links, provisioning
decisions, status changes and actors without retaining activation codes.

**Employment changes and separation.** HR proposes a dated change with reason
and approval where required. Once approved, it takes effect at the authorized
date. Record previous terms and scope, support auditable corrections, and
reject impossible dates, hierarchy cycles and conflicting changes. Separation
coordinates with account suspension and project handover under explicit policy.
Open assignments, requests or reviews require an authorized disposition.
Preserve those records and their existing workflows. The HR dashboard counts
official employment as of a date using approved headcount definitions.

**Completion outcome.** HR can maintain official records, onboard, change
employment and separate a worker from the workspace without manual SQL.
Employee edits remain limited to permitted self-service. Stage 12 owns
operational workflows. Stage 13 owns individual pay.

## Stage 12 — HR Operations & Employee Services

Bundle leave policy, balances and accruals, attendance and timekeeping, work
schedules, holidays, overtime, personnel documents, service requests and
notifications. Build on migration 004 leave records and established staffing
status semantics.

**Leave and service requests.** An employee submits a request and sees its
state. The configured approver routes it through applicable manager and HR
checks, followed by approval, rejection or policy-permitted cancellation.
Resolve overlaps, insufficient balances, holidays, part-day and retroactive
requests explicitly. Record balance effects, decisions and reversals together.
Retries and concurrent approvals must not deduct twice. Publish only approved
planning facts and permitted pending warnings to staffing. Notification
delivery can retry without repeating a decision or leaking sensitive details.

**Attendance, overtime and documents.** Employees or approved input sources
submit attendance against effective schedules. Authorized approvers handle
exceptions, overtime and corrections with reasons. Preserve source entries
and correction history. Govern HR document classification, review, access,
retention and disposal separately from self-service files. Service request
categories, approval delegates and exceptional routing are policy inputs.

**Completion outcome.** Employees can submit and monitor routine services.
Approvers and HR can manage policies, review timelines and reconcile exceptions.
Payroll calculations and advanced workforce monitoring are outside this stage.

## Stage 13 — Compensation, Benefits & Payroll Readiness

Bundle compensation structures, salary grades and bands, individual base pay,
currency and frequency, allowances, benefits enrollment, statutory identifier
administration and validated payroll inputs. Keep planning grades and bands
separate from employee amounts.

**Compensation change.** A scoped specialist proposes a dated change with reason
and currency/frequency. An authorized approver verifies policy and effective
periods. Approved terms become effective on the agreed date and retain prior
amounts in history. Handle concurrent and retroactive changes, exceptions
outside bands, and enrollment on hire, transfer or separation. Audit proposal,
approval, access and export. For a payroll cutoff, generate a restricted,
versioned input extract with validation errors and reconciliation counts.
Approve corrected exports explicitly.

**Completion outcome.** Authorized specialists can maintain and reconcile pay,
allowances and enrollment and prepare approved inputs. Full payroll processing,
automated withholding and statutory contributions, payslips, bank disbursement,
accounting and general-ledger integration are deferred.

## Stage 14 — Strategic HR Management & Workforce Intelligence

Bundle PPR oversight, training and development, independently confidential
employee relations, workforce planning, turnover, tenure and organizational
analytics, succession foundations and SkillPull handoff readiness.

**PPR and development.** Authorized HR program operators monitor cycle and
completion metrics and route exceptions through existing authorized roles.
Reviewers and authors retain the existing workflow, including final locking.
Link development plans to permitted skills and approved evaluation evidence.
Track plan ownership and progress. Provide effective-date and cohort rules for
organizational reporting, with small-group protection and scoped exports.
Employee relations cases use separately assigned handlers, restricted evidence,
decisions and closure history. Restrict succession assessments as personnel data.

**Recruitment handoff.** SkillPull remains a separate planned application.
The proposed contract starts with an authenticated, authorized hire-approved
handoff containing a stable external hire ID, minimum candidate identity and
contact needed for reconciliation, approved role and start information,
source and schema version. SkillPool validates and stages it for HR review.
HR confirms a match or creates the canonical identity through Stage 11.
Acknowledge accepted, held for reconciliation or rejected outcomes with a
correlation ID. Treat replay idempotently, quarantine conflicting payloads,
and audit decisions without copying CVs, interview notes or candidate history.
Confirm consent or other lawful basis, permitted fields and correction or
withdrawal behavior before implementing transport. Stage 14 defines readiness
and the contract. Full ATS implementation and live integration are later work.

**Completion outcome.** Authorized HR users can oversee programs and workforce
health through consistent records without a second performance or staffing
system. Advanced learning management and advanced AI-assisted HR
recommendations remain deferred, along with full recruitment and payroll.

## Implementation readiness matrix

| Stage | Dependencies and reuse | Proposed major components | Decisions to confirm | Security and privacy | Acceptance and exclusions |
| --- | --- | --- | --- | --- | --- |
| 11 | Identity, activation, profile allowlist, workforce schema, staffing and PPR readers | Personnel workspace, organization registry, lifecycle and history service, dashboard | Identity before login, ID reconciliation, responsibility split, approval and separation policy | Scoped HR access, official field allowlists, identifier masking and audit | Onboard before activation, retry without duplicate, process promotion and separation, preserve existing consumers. Leave and pay workflows deferred. |
| 12 | Stage 11 approver scope, leave storage and capacity, file handling | Policy and balance engine, requests, attendance and schedules, 201 custody, notifications | Accrual, carryover, holidays, delegates, attendance source and corrections, document retention | Protect reasons, documents and attendance. Restrict notifications and downloads. | Requests and corrections flow through configured approvals. Balances reconcile under retries, and approved leave reaches existing planning. Payroll deferred. |
| 13 | Stage 11 master data, approved Stage 12 inputs, existing grade vocabulary | Pay history, bands, benefits and controlled export | Currency and pay frequency, approval thresholds, retroactivity and export formats | Separate pay read/write/approve/export rights. Prevent leakage to manager planning, AI and general logs. | Preserve dated amounts, reject conflicting changes and reconcile authorized exports. Payroll execution and external financial integrations deferred. |
| 14 | Stage 11 dated organization, existing PPR and assignments, skills and analytics, Stage 12 documents, Stage 13 only for authorized pay metrics | Program oversight, development plans, cases, organizational analytics, succession and ATS contract | HR metadata visibility, metrics/cohort definitions, succession and case access, allowed handoff fields | Independent case isolation, small-cohort controls, minimum external data | Preserve PPR reviewer and locking rules, verify historical metrics and case denial, validate contract retries. No separate PPR engine, live ATS, advanced LMS or AI. |

Every stage requires backend and frontend tests, disposable PostgreSQL
integration and upgrade rehearsal, authorization and confidentiality tests,
and browser acceptance for authorized actors and denied access. Verify
concurrent decisions, stale requests, rollback and audit preservation where
applicable. Keep existing employee, manager, Administration and PPR workflows
in the regression gate.

## Original Stage 11 planning questions

1. Which HR roles and organization scopes may read, write, approve or export
   each personnel field, and who can grant those permissions or act as delegate?
2. How is a person represented before they have a work email or login? Which
   identifiers are authoritative, who resolves duplicates and how are rehires linked?
3. Which profile fields are self-managed or officially controlled, including
   display versus legal name? Which Philippine identifiers are necessary, when
   may they be recorded, and what masking, retention and correction rules apply?
4. Which lifecycle transitions and approval thresholds apply to probation,
   regularization, contract renewal, promotion, transfers and corrections?
   Which effective-date and backdating rules govern overlapping changes?
5. When does separation affect sign-in, active assignments, pending invitations,
   open reviews and access to retained records? Who authorizes each consequence?
6. Which organization scopes, worker categories and as-of rules define headcount?
   Establish import and reconciliation rules for existing missing employment and
   reporting relationships before any backfill.
