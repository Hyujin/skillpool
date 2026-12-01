# SkillPool API reference

FastAPI serves the complete method and schema inventory at `/openapi.json`,
with interactive documentation at `/docs`. Authorization is enforced by
backend dependencies and service checks. Employee denotes any active account
using its own records. Manager requires the current Project Manager role, and
Owner also requires ownership of the manager-created project. Administrators
have account and evaluation administration access and retain employee
self-service. Manager access requires a separately authorized manager identity.
Reviewers must be independently eligible and assigned to the specific
evaluation. Administration alone grants no blanket access to review contents.

## Route inventory

| Method and path | Access | Request | Success response |
|---|---|---|---|
| GET `/` | Public | None | 200 application message |
| POST `/auth/login` | Public | `EmployeeLogin` | 200 `LoginResponse` |
| POST `/auth/activate` | Public, valid single-use code required | Token and password | 204 |
| GET `/auth/me` | Employee | None | 200 `EmployeeResponse` |
| GET / PATCH `/employees/me/profile` | Employee | Read or partial personal details | 200 personal profile |
| GET `/skills` | Employee | None | 200 list of catalog ID, name and category |
| GET `/skills/me` | Employee | None | 200 list shaped like `EmployeeSkillResponse` |
| POST `/skills/me` | Employee | `EmployeeSkillCreate` | 201 `EmployeeSkillResponse` |
| PATCH `/skills/me/{employee_skill_id}` | Employee | `EmployeeSkillUpdate` | 200 `EmployeeSkillResponse` |
| DELETE `/skills/me/{employee_skill_id}` | Employee | None | 204 |
| GET `/certifications/me` | Employee | None | 200 list of `CertificationResponse` |
| POST `/certifications/me` | Employee | `CertificationCreate` | 201 `CertificationResponse` |
| PATCH `/certifications/me/{certification_id}` | Employee | `CertificationUpdate` | 200 `CertificationResponse` |
| DELETE `/certifications/me/{certification_id}` | Employee | None | 204 |
| GET `/projects/me` | Employee | None | 200 list of manually serialized project and assignment records |
| POST `/projects/me` | Employee | `EmployeeProjectCreate` | 201 serialized employee project and self-link |
| PATCH `/projects/me/{project_id}` | Employee | `ProjectUpdate` | 200 serialized project and assignment |
| DELETE `/projects/me/{project_id}` | Employee | None | 204 for owned employee-created project |
| GET `/employees/me/files` | Employee | None | 200 list of `EmployeeFileOut` |
| POST `/employees/me/files` | Employee | Multipart `kind` and `file` | 201 `EmployeeFileOut` |
| GET `/employees/me/files/{file_id}` | Employee | None | 200 file content |
| DELETE `/employees/me/files/{file_id}` | Employee | None | 204 |
| GET `/manager/projects` | Manager | None | 200 owned `ManagerProjectResponse[]` |
| POST `/manager/projects` | Manager | `ManagerProjectInput` | 201 `ManagerProjectResponse` |
| PUT `/manager/projects/{project_id}` | Owner | `ManagerProjectUpdate` | 200 `ManagerProjectResponse` |
| POST `/manager/projects/{project_id}/recommendations` | Owner | `RecommendationRequest` | 200 `RecommendationResponse`, read-only |
| POST `/manager/projects/{project_id}/recommendations/analysis` | Owner | `AnalysisRequest` | 200 `AnalysisResponse`, compatible one-shot analyst |
| POST `/manager/projects/{project_id}/analyst/turns` | Owner | `TurnRequest` | 200 `TurnResponse`, read-only staffing analysis/proposal |
| POST `/manager/projects/{project_id}/recommendations/refinements` | Owner | `ApplyRequest` | 200 `ApplyResponse`, read-only comparison |
| GET `/manager/workforce-calendar`, `/manager/workforce-analytics` | Manager, owned roster scope | Bounded window and filters | 200 authorized summaries |
| GET / POST `/projects/invitations/{id}/messages` | Invitation participants | Read or send a message | 200 thread or message |
| GET / POST `/administration/accounts` and account activation/import subroutes | Active administrator | Directory, provisioning, or scoped import | Account or import results |
| GET `/performance/options`; GET / POST `/performance` | Active account, track and subject eligibility enforced | Options, visible records, or eligible draft creation | 200 or 201 |
| GET `/performance/{id}`; POST `/performance/{id}/actions` | Authorized author or reviewer per action and state | Detail or versioned transition | 200 |
| `/performance/administration/*` | Active administrator and applicable conflict-of-interest checks | Cycle, designation, template, or exception metadata | See OpenAPI per operation |

## Contract details

- `backend/app/shared/schemas.py` defines employee contracts. Login takes email and password and returns employee identity, token and token type. Skill creation requires catalog ID, proficiency (Beginner, Intermediate, Advanced or Expert), and 0–60 years. Updates take proficiency and/or years. ID in the PATCH/DELETE path is the employee-skill row ID.
- Certifications take title, issuing organization, issue date, optional expiry and optional credential ID and URL. Date ordering is checked on create and against the combined update on PATCH. Responses add record ID, owner ID and creation time.
- Employee project create takes name, optional client and description, start date, optional end date, role and optional responsibilities. PATCH edits those fields for an owned employee-created project with a self-link. Lists can show an assigned manager-created project. Use `project_id` for mutations. GET/PATCH return `id=project_id` and `assignment_id`, while POST returns `id=assignment.id` alongside the explicit `project_id`.
- `EmployeeFileOut` in the files router exposes ID, kind, original filename, content type and byte length. Accepted kinds are avatar, resume, certificate and other. JPEG, PNG, WebP and PDF signatures are recognized with a 5 MiB application limit. Avatars require image content.
- Manager project input in `backend/app/modules/manager/router.py` includes name, client, description, required start/end dates, status, work arrangement, location, project technologies, staffing roles, critical periods and optional budget. The nested role supports role, seniority, headcount, optional skill list, optional salary grades and optional budget. Skills have catalog ID, priority and proficiency, with optional minimum years on role skills. Salary-grade planning has minimum, maximum and preferred levels. Budgets represent PHP amount and monthly/total unit. PUT requires positive `version`; responses add project ID, owner and version.
- `RecommendationRequest` requires `expected_version` and `staffing_index`, with allocation (1–100, default 100), limit (1–50, default 10), optional exact-title/issuer certifications and optional `Refinement`. Refinement supports temporary required/preferred skills, preferred seniority and fewer conflicts. Response includes counts, candidate and near-match evidence, capacity, diagnostics, effective weights, warnings, version and two fingerprints.
- `AnalysisRequest` adds the two 64-character fingerprints to recommendation criteria. One-shot `AnalysisResponse` contains available/unavailable status and optional validated assessment, candidate insights, gaps and questions. `TurnRequest` adds a client turn UUID, bounded question, optional conversation/reply IDs and automatic overview parameters. `TurnResponse` contains bound identity, status, summary, details, suggested steps, optional allocation scenario and optional proposal.
- `ApplyRequest` includes active criteria and fingerprints, conversation/proposal/request IDs, confirmed proposal, baseline allocation and baseline fingerprint. `ApplyResponse` returns original and refined recommendation results, active criteria and rank/gap movements. Scope and conflict rules are in `conversation.py`.

Expected errors include 401 for invalid/missing credentials, 403 for inactive accounts or insufficient role, 404 for inaccessible records, 409 for conflicts or stale results, 410 for expired chat, 422 for invalid data or unresolved input constraints, and file-specific 400/413/415 conditions. The API can return FastAPI validation arrays with `loc` paths or error strings/codes. Clients need to handle both shapes.
