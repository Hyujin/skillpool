**Stage 11 closed for local development.** See the [accepted scope and limitations](STAGE11_UX_ACCEPTANCE.md). Earlier mission notes and policy proposals retain their historical context. Closure does not approve deferred proposals or certify production readiness.

# Stage 11 HR security and privacy assessment

## Phase 2B.6

Reporting decisions recheck scope, conflicts of interest and record version under transaction locks. An administrator role alone grants no HR decision power. Both affected managers receive redacted decisions even if their roles change. Task visibility follows project ownership or PPR permissions. Task resolution records a separate outcome and grants no access to HR evidence. See [recipient rules](STAGE11_BUSINESS_DECISIONS.md).

## Mission 2 implementation status

Mission 2 grants hr.onboarding.verify and hr.handoff.manage to scoped HR, with hr.handoff.review and hr.handoff.decide reserved for administrators. Approvals also require the existing account provisioning permission. Administrator queue and detail are limited to pending handoffs and expose no unrelated personnel directory. Only the successful administrator provision response contains the one-time activation code and it is marked no-store. HR receives account state, never credentials. Audit records contain actor, target, operation and timestamp. Return/rejection use bounded reason codes, and evidence references never enter the audit payload.

## Mission 1 implementation status

Mission 1 grants only hr.personnel.read, hr.personnel.write and hr.organization.write to active HR accounts. All record queries filter by explicit department scope. Mutations lock and recheck the account and grant; personnel self-edit is denied. Organizational options include only granted departments and shared active job-title references. The API omits credentials, contacts, private profile fields and raw audit access. Mutation events contain actor, target, operation, field names and timestamp. There is no application grant-management endpoint.

## Proposed authorization

Add explicit code-defined grants and server-side scoped dependencies. `workspace.hr.enter` remains UI-only. Preserve the [approved existing contract](AUTHORIZATION_ASSESSMENT.md), including unknown-role baseline access.

| Grants | Initial actor and checks |
|---|---|
| `hr.personnel.directory/read/create/change` (separate full keys under `hr.personnel.*`) | HR with explicit department scope. Self records are read through the self grant; HR staff may never approve changes to their own record. |
| `hr.employment.manage`, `hr.organization.read`, `hr.organization.manage` | Scoped HR; dual scope for transfers. HR organizational supervision never grants Project Manager authority or PPR reviewer eligibility. |
| `hr.personnel.self.read`, `hr.correction.self` | Explicit Employee, Manager, Administrator and HR roles for own linked record only; no new grants for unknown roles. |
| `hr.correction.review` | Scoped HR with corresponding domain grant. Actor is neither subject nor proposer. Recheck authority within write transaction. |
| `hr.audit.read` | Proposed separate grant and explicit audit scope. Keep disabled until an audit operator is assigned and policy approved. |
| `hr.identifier.read`, `hr.identifier.write` | Reserved, ungranted and no routes for Stage 11. |
| Existing account grants | Administrator retains provisioning, with minimal verified handoff data. No HR personnel access from administrator role. |

The role model stays single-role and code-defined. Future HR Personnel, HR Manager and HR Operations roles need a separate approved design. Operation permission, scope, field projection and transition authorization are independent checks.

## Privacy and audit

Apply transparency, legitimate purpose, proportionality, documented lawful basis and stronger review for sensitive information. Reserve purpose, disclosure, access/correction, retention, disposal, breach handling and processor arrangements for approval by the organization's privacy lead and legal advisers. The Act distinguishes sensitive information and provides access/correction rights and security obligations. [Republic Act 10173, sections 3, 11–13, 16 and 20](https://privacy.gov.ph/Data-Privacy-Act/), [NPC implementing rules](https://privacy.gov.ph/implementing-rules-regulations-data-privacy-act-2012/).

Use field allowlists for each response, access scope before filtering and projection, no raw rejected input in validation errors, no personnel data in request logs, analytics or Gemma, and no exports at launch. Future exports require separate authorization, approved templates, expiring delivery and audit. For future identifiers, never reveal raw values by default; use encrypted storage with separately managed keys and audited field-specific disclosure. Emergency contacts need a collection notice and tightly limited use. Employee views show verified current values and correction status; broader requests follow the organization's privacy process.

Audit create, identity link, correction request and decision, verification, employment transition, organization change and any approved sensitive view. Use authenticated actor, scope, target, action, timestamp, correlation ID, affected field names, outcome and controlled reason codes. No raw names, private identifiers, contact info, evidence, free-text reason or token in audit payloads. Protect change-request payloads and histories as personnel data. Append-only database grants and guards protect updates/deletes, with restricted maintenance and oversight. Fail sensitive read or mutation when its required audit cannot be recorded. Encrypt backups and isolate access; verify restoration and disposal policy for backup copies and keys. Never use live HR datasets in disposable CI.

## Threat and edge-case acceptance matrix

| Case | Expected safeguard and proof |
|---|---|
| Duplicate personnel | Canonical employee-number and employee-link uniqueness; parallel creation/link, Unicode names and same-name people tested |
| Prospect without account | Independent personnel ID; no subject login or project visibility until account exists; directory permission test |
| Account activation before verification | No unverified HR handoff can issue/link; existing independent account activation does not publish employment; exercise both paths |
| Separated employee with active account | Show explicit follow-up without changing account access, assignments or ownership; verify snapshot staffing implications |
| Rehire | Existing person/link, distinct nonoverlapping episode, retained assignment/PPR history; simultaneous rehire test |
| Transfer with active project | Require source and target scope, preserve assignments, do not reveal other-manager data; effective-date test |
| Manager departure | Show HR follow-up for reports; reject invalid new supervisor, preserve existing project ownership/PPR reviewer; admin follow-up test |
| Concurrent personnel edits | Locks and versions prevent lost updates, duplicate decisions and incompatible graph changes; two connections |
| Backdated correction | Require evidence and impact review, preserve old facts; check overlap, boundaries and PPR history |
| Unauthorized statutory access | No identifier schema/routes or fields in Stage 11; test DTO rejection and serialization |
| Employee edits HR-owned fields | Canonical update denied; typed self correction only; test extra fields and forged actor |
| Cross-employee substitution | Self identity derived from session, scoped queries return 404 outside boundary; test ID, search, cursor and count leakage |
| HR demoted midrequest | Lock/recheck actor and scope before commit; two connections with revocation and pending write |
| Failed onboarding | Account link, receipt and activation issue atomic; simulate failure before commit and retry |
| Incomplete personnel | Unknown is visible, and incomplete prerequisites prevent approval; test missing dates and verified-state gate |
| Stale frontend grants | Backend denial authoritative; session refresh/correct routing, stale list cleared on denial; browser tests |
| Audit insertion failure | Roll back domain, projection and receipt; DB trigger failure test and retry |
| Unauthorized export | No route or bulk response bypass; test limits, pagination, role checks and logging |

## Existing risks to carry forward

- **High design risk — false staffing or PPR facts.** The existing employment row supports only one date span and current reporting manager. Replacing history or treating unknown dates as verified could change eligibility. Keep episode adoption separate from historical PPR behavior and test projection boundaries. [Existing schema](../backend/migrations/004_workforce_schema.sql), [PPR service](../backend/app/modules/performance/).
- **Medium existing exposure surface — account activation credentials.** Provisioning deliberately returns a usable credential to an authorized administrator. Expiry and digest storage mitigate replay/storage risk; adding HR handoff payloads, logs or a second report would widen exposure. No new defect confirmed from this design review. [Provisioning](../backend/app/modules/auth/accounts.py).
- **Medium compatibility risk — active unknown roles retain current baseline.** Keep legacy behavior intact and grant no new HR API permission to unknown roles. Default-deny remains a separate decision. [Registry](../backend/app/core/authorization.py).
