**# TeyvatCore — Master Project Documentation**



\> **\*\*Development handoff · Session 2026-11-10 · Version 2.0\*\***  

\> **\*\*Status:\*\*** Local development / functional employee skills MVP  

\> **\*\*Source of truth:\*\*** Running repository and database take precedence over this document.



**\*\*Purpose.\*\*** Preserve the technical decisions, code contracts, tests, UI iterations, defects, and future product direction discussed during the November 10, 2026 development session, so work can continue in a fresh conversation without relying on chat history.



**## Quick navigation**



\- [Executive handoff]\(#executive-handoff)

\- [Detailed development log]\(#detailed-development-log)

\- [Technical reference and code contracts]\(#technical-reference-and-code-contracts)

\- [Quality assurance checklist]\(#quality-assurance-checklist)

\- [Design and product decisions]\(#design-and-product-decisions)

\- [Known gaps and next-session playbook]\(#known-gaps-and-next-session-playbook)

\- [Original session summary]\(#original-session-summary)



**## Executive handoff**



\| Area | State at end of session | Next action |

\|:--|:--|:--|

\| Login / JWT | Working in browser; re-login needed after expiry | Inspect production-safe auth handling later |

\| Skills catalog | \`GET /skills\` returns catalog | Expand catalog only when needed |

\| My Skills | GET/POST/PATCH/DELETE tested; add/edit/delete popups | Remove duplicated proficiency badge if still present |

\| My Profile | Polished card with initials avatar and role badge | No urgent changes |

\| Certifications | Styled placeholder only | Design schema and implement CRUD |

\| Project Experience | Styled placeholder only | Design schema and implement CRUD |

\| Manager interface | Concept only | Implement authorization and employee directory |

\| AI recommendations | Concept only | Build transparent ranking first, then grounded explanations |

\| Deployment | Local development | Validate Docker/production architecture later |



**\*\*Session outcome:\*\*** Skills CRUD works through React and FastAPI, including duplicate prevention and delete confirmation. The manager-side staffing product was scoped conceptually; it is **\*\*not\*\*** built yet.



**---**



**## Detailed development log**



**### 2026-11-10 — Chronological record**



\| Order | Work or observation | Result / implication |

\|---:|:--|:--|

\| 1 | Validated \`GET /skills\` and \`GET /skills/me\` in Swagger | Both returned HTTP 200 |

\| 2 | Inspected employee Pydantic schema definitions | \`EmployeeCreate\`, \`EmployeeResponse\`, \`EmployeeLogin\`, \`LoginResponse\` were shared |

\| 3 | Queried PostgreSQL \`skills\` table | Five initial catalog records: Python, Java, React, PostgreSQL, Docker |

\| 4 | Authorized Swagger and POSTed an employee skill | HTTP 201; Python, Advanced, 3.5 years, employee-skill id 1 in example |

\| 5 | Repeated an existing skill registration | HTTP 409 Conflict confirmed duplicate protection |

\| 6 | PATCHed employee skill by employee-skill record id | HTTP 200; proficiency updated to Expert in test |

\| 7 | GET \`/skills/me\` after PATCH | HTTP 200; changed value reflected |

\| 8 | Added and tested DELETE route | HTTP 204 with empty body; no delete response schema required |

\| 9 | Wired My Skills panel to FastAPI | React fetches authorized catalog and employee skills |

\| 10 | Iterated dashboard visual design | Kept \`App.css\`; added consistent cards, headers and popups |

\| 11 | Added Add Skill popup | Technical skill, proficiency, experience hidden until button clicked |

\| 12 | Modernized My Profile | Avatar initials, role badge, aligned account details |

\| 13 | Built Edit Skill popup | Prefilled fields, PATCH request, local state update |

\| 14 | Debugged Edit Skill network failure | Network showed CORS/preflight 400; CORS methods/origins discussed, user logged in again and confirmed success |

\| 15 | Built Delete Skill confirmation | DELETE request and local list removal; fixed out-of-scope \`skill\` reference |

\| 16 | Verified filtering after deletion | Already-registered skills absent from Add dropdown; deleted skills eligible again |

\| 17 | Reviewed final dashboard screenshot | Docker and Java visible; duplicate proficiency display noted |

\| 18 | Discussed product commercialization | Single-company MVP first; self-hosted or SaaS only as future options |

\| 19 | Planned next session | Approx. 3 hours on Nov 11; **\*\*no reminder scheduled\*\*** |



**### Important scope distinctions**



\- **\*\*Demonstrated in Swagger:\*\*** GET catalog, GET mine, POST success/duplicate, PATCH, DELETE.

\- **\*\*Demonstrated in browser:\*\*** Login, skills display, add, edit after reauthentication/CORS work, delete, profile display, duplicate dropdown filtering.

\- **\*\*Discussed, not proven from code:\*\*** Database uniqueness constraint, exact Docker setup, complete auth implementation, migrations, authorization granularity, production security.

\- **\*\*Discussed, not implemented:\*\*** Certification storage, project history, manager directory, AI staffing engine, multi-tenant isolation.



**---**



**## Technical reference and code contracts**



**### 1. Authentication and employee schemas (shared verbatim in conversation)**



The shared \`schemas.py\` excerpt defined:



\`\`\`python

from pydantic import BaseModel, EmailStr, Field, ConfigDict



class EmployeeCreate(BaseModel):

    email: EmailStr

    full_name: str = Field(min_length=1, max_length=150)

    password: str = Field(min_length=12, max_length=128)



class EmployeeResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: int

    email: EmailStr

    full_name: str

    role: str

    is_active: bool



class EmployeeLogin(BaseModel):

    email: EmailStr

    password: str



class LoginResponse(BaseModel):

    message: str

    employee: EmployeeResponse

    access_token: str

    token_type: str = "bearer"

\`\`\`



The project uses \`sessionStorage.getItem("teyvatcore_access_token")\` for the browser's bearer token in the skills component. **\*\*This documents the current implementation, not a recommendation for production token storage.\*\*** Login routes, password hashing algorithm, JWT signing settings, and token lifetime were not provided in full and must be checked in source.



**### 2. Skills type contracts (from shared \`SkillsOverview\.tsx\`)**



\`\`\`typescript

interface EmployeeSkill {

  id: number;              // employee-specific skill registration ID

  skill_id: number;        // catalog skill ID

  name: string;

  category: string;

  proficiency: string;     // UI: Beginner | Intermediate | Advanced | Expert

  years_experience: number;

}



interface CatalogSkill {

  id: number;

  name: string;

  category: string;

}

\`\`\`



**\*\*Critical identifier rule:\*\*** PATCH and DELETE take \`EmployeeSkill.id\` in the URL, **\*\*not\*\*** \`EmployeeSkill.skill_id\`. The latter is used when creating a registration (\`POST\` payload) and when excluding already-registered catalog entries.



**### 3. Request flow and frontend state**



\`\`\`text

React login -> authenticated Employee object + bearer token

    |

    v

Dashboard.tsx

    |-- EmployeeProfile(employee)

    |-- SkillsOverview()

    |     |-- GET /skills       -> catalog[]

    |     |-- GET /skills/me    -> employeeSkills[]

    |     |-- POST /skills/me   -> append created employee skill

    |     |-- PATCH /skills/me/{employee_skill_id} -> replace updated item

    |     \`-- DELETE /skills/me/{employee_skill_id} -> filter removed item

    |-- Certifications placeholder

    \`-- Project Experience placeholder

\`\`\`



The shared component uses \`useEffect\` with \`AbortController\` and \`Promise.all\` for its initial reads. It checks HTTP 401 for expired sessions, uses \`response.ok\` for other failures, updates local \`skills\` state after mutations, and displays \`error\` / \`message\` feedback. It does **\*\*not\*\*** yet establish automatic token refresh or an application-wide API client.



**### 4. Skills form rules**



\| Field | Current frontend behavior | Notes |

\|:--|:--|:--|

\| Technical skill | Dropdown from \`catalog\` excluding registered IDs | Add only; not edited in Edit popup |

\| Proficiency | Beginner, Intermediate, Advanced, Expert | Backend accepted test values; check backend enum/validation in source |

\| Years experience | Numeric input, min 0, max 999.9, step 0.1 | Arrow keys increment by 0.1; acceptable behavior |

\| Add | POST, then append new response item | 201 expected |

\| Edit | PATCH, then replace matching response item | 200 expected |

\| Delete | Confirmation dialog, DELETE, then remove item | 204 expected, no JSON parsing |



**### 5. Files and code organization**



\| File | Responsibility | Evidence |

\|:--|:--|:--|

\| \`frontend/src/App.tsx\` | Employee type / application flow | Imported in shared components; complete source not inspected |

\| \`frontend/src/pages/Dashboard.tsx\` | Header, welcome, grid, component composition | User pasted full source |

\| \`frontend/src/components/EmployeeProfile.tsx\` | Profile card | User pasted initial version; revised version supplied in chat |

\| \`frontend/src/components/SkillsOverview\.tsx\` | Skills catalog and CRUD UI | Multiple versions pasted, including Add/Edit/Delete version |

\| \`frontend/src/App.css\` | Shared login/dashboard/profile/skills styling | User pasted earlier CSS; later incremental additions discussed |

\| \`backend/.../schemas.py\` | Pydantic employee validation | User pasted excerpt; exact path not established |

\| Backend FastAPI entrypoint (\`main.py\`) | FastAPI app, middleware, routers | Discussed, exact file content not shared |

\| PostgreSQL database \`teyvatcore\` | Persistent skills and employee records | User queried catalog in \`psql\` |



**\*\*Do not infer a complete backend tree or migrations from this record.\*\*** Before modifying backend code, request or inspect the actual files.



**### 6. UI style system and decisions**



\- Dashboard page: pale gray background, white cards, dark slate text, blue accents, subtle borders/shadows.

\- Desktop: two-column grid; narrow screens: one column (original CSS breakpoint 650px).

\- Profile: initials circle, employee role badge, identity section, three detail rows.

\- Skills: list cards with skill name, category, experience, proficiency, per-item Edit/Delete.

\- Add/Edit/Delete dialogs: overlay; fields appear only after the action; Cancel/Close; disabled actions during saving/deleting.

\- Certification/Project Experience: coherent styled empty states, **\*\*not functioning buttons or persistence\*\***.

\- The user strongly preferred a popup over an always-visible Add Skill form.

\- A previous CSS replacement removed required styles. **\*\*Append scoped rules; do not overwrite the entire stylesheet.\*\***

\- At 110% browser zoom, layout appeared larger; this was not necessarily a CSS defect.



**### 7. Error-to-fix mapping**



\| Symptom | Observed evidence | Resolution / diagnostic rule |

\|:--|:--|:--|

\| Skills card says no skills | Initial placeholder / no fetched data | Wire authorized GET \`/skills/me\`; inspect token and response |

\| Entire dashboard looks broken | \`App.css\` replaced wholesale | Restore original stylesheet, append scoped styles |

\| PATCH \`Failed to fetch\` | Network: CORS error, preflight HTTP 400 | Inspect existing CORS middleware; allow actual frontend origin, PATCH/DELETE and headers; retest |

\| Session expired | 401/session message | Re-login; distinguish from CORS |

\| Delete button TS error \~line 386 | \`skill\` referenced outside \`skills.map\` | Move Delete button inside mapped skill's actions |

\| Duplicate registration | POST returned 409 | Maintain backend protection + frontend dropdown filtering |

\| DELETE returns empty body | HTTP 204 | Treat as success; do not call \`response.json()\` |

\| Proficiency appears twice | Final screenshot | Inspect current JSX/CSS for duplicated badge; do not assume duplicate DB rows |



**### 8. Reference SQL and HTTP examples**



\`\`\`sql

\-- Executed during the session

SELECT id, name, category

FROM skills

ORDER BY id;

\`\`\`



\`\`\`http

GET    /skills

GET    /skills/me

POST   /skills/me

PATCH  /skills/me/{employee_skill_id}

DELETE /skills/me/{employee_skill_id}

Authorization: Bearer \<access_token>

\`\`\`



\`\`\`json

// POST request body (illustrative of the implemented contract)

{"skill_id": 2, "proficiency": "Intermediate", "years_experience": 2}

\`\`\`



\`\`\`json

// PATCH request body

{"proficiency": "Advanced", "years_experience": 3.5}

\`\`\`



**### 9. Data model: what is known vs what needs verification**



**\*\*Known:\*\*** There is a \`skills\` catalog with integer IDs and \`name\`, \`category\` columns; employee-specific skills are returned with \`id\`, \`skill_id\`, proficiency and years of experience; employees have at least \`id\`, \`email\`, \`full_name\`, \`role\`, \`is_active\` in response schema.



**\*\*Unknown until repository inspection:\*\*** SQLAlchemy table names/relations, migration mechanism, cascade deletion, unique constraints, indexing, audit fields, employee roles beyond \`employee\`, exact manager authorization, and deployment database settings. The API's 409 response proves a duplicate check exists somewhere, **\*\*not necessarily\*\*** a database-level unique constraint.



**---**



**## Quality assurance checklist**



Use this as a regression checklist after modifying Skills or auth. Tick items only after actually testing them in the new session.



\- [x] Swagger \`GET /skills\` returned 200 on Nov 10.

\- [x] Swagger \`GET /skills/me\` returned 200 on Nov 10.

\- [x] Swagger \`POST /skills/me\` returned 201 on Nov 10.

\- [x] Duplicate POST returned 409 on Nov 10.

\- [x] Swagger PATCH returned 200 and GET reflected the change on Nov 10.

\- [x] Swagger DELETE returned 204 with empty body on Nov 10.

\- [x] Browser Edit saved after troubleshooting; user reported working on Nov 10.

\- [x] Browser Delete worked after fixing the misplaced button on Nov 10.

\- [x] Add Skill filters already-registered catalog skills on Nov 10.

\- [ ] Verify the proficiency badge appears only once after cleanup.

\- [ ] Recheck Add/Edit/Delete on current source after any JSX refactor.

\- [ ] Verify behavior for missing/expired token and backend downtime.

\- [ ] Verify invalid/negative/too-large years are rejected by backend as well as UI.

\- [ ] Confirm manager cannot read/write unauthorized employee records.

\- [ ] Confirm unique \`(employee_id, skill_id)\` database constraint, if intended.

\- [ ] Add automated backend tests and frontend component/API tests.

\- [ ] Verify keyboard focus, Escape handling, and focus return for modals.



**---**



**## Design and product decisions**



**### Product positioning**



TeyvatCore is a prospective **\*\*employee skill inventory and staffing decision-support product\*\***. The goal is to reduce manual searching across spreadsheets and resumes when forming project teams. Two proposed deployment models were discussed: **\*\*company-hosted\*\*** and **\*\*multi-tenant SaaS\*\***. Neither has been implemented or validated commercially.



**### Recommended AI architecture**



1\. **\*\*Retrieve\*\*** authorized employees and verified profile facts from PostgreSQL.

2\. **\*\*Filter\*\*** hard requirements (e.g., essential skill, staffing location, availability **\*\*only if recorded\*\***).

3\. **\*\*Rank\*\*** candidates using an explainable, configurable score (skill overlap, proficiency, experience, relevant projects).

4\. **\*\*Explain\*\*** results with AI using only the retrieved candidate facts, explicitly identifying gaps and unknowns.

5\. **\*\*Review\*\*** recommendations by a manager; AI should not silently assign staff or claim certainty.



**\*\*Important limitations:\*\*** Self-reported proficiency is not proof of competence. A project deadline does not prove an employee's availability. Staffing recommendations can have fairness and privacy consequences; avoid irrelevant sensitive personal attributes and require role/company scoping and auditability.



**### Proposed future data domains (not implemented)**



\| Domain | Candidate fields / behavior | Stage |

\|:--|:--|:--|

\| Certifications | Title, issuer, issued date, expiry, credential ID/URL, optional verification | Next module |

\| Project Experience | Project title, role, dates, description, technologies, contributions/outcomes | Later module |

\| Staffing requirements | Project name, description, required skills, minimum proficiency, headcount, start/deadline | Manager MVP |

\| Availability | Assignments, allocation %, start/end, time off, capacity | Later / must be sourced |

\| Ranking | Evidence-backed score, matched skills, missing skills, reasons | After manager search |

\| Organization boundary | Company ID, membership, scoped RBAC, tenant isolation | Before multi-company use |



**---**



**## Known gaps and next-session playbook**



**### Known gaps**



1\. The final source version and exact CSS should be checked in the repository; the chat contains intermediate copies.

2\. A screenshot showed duplicated proficiency text, but the precise current JSX/CSS cause was not independently verified.

3\. The precise CORS middleware currently deployed is unverified; a preflight issue was diagnosed and the user subsequently confirmed editing worked.

4\. Certification, Project Experience, manager screens and AI matching are not implemented.

5\. Docker, migrations, tests, deployment and production security details were not fully inspected.



**### Suggested next 3-hour session (Nov 11, 2026)**



\| Timebox | Task | Acceptance criterion |

\|:--|:--|:--|

\| 0–15 min | Open repo, start services, review latest code | Login/dashboard loads; baseline CRUD intact |

\| 15–30 min | Fix duplicate proficiency badge | One badge per skill; Edit/Delete still work |

\| 30–60 min | Design Certifications schema and API contract | Agreed fields, validation and ownership rules |

\| 60–120 min | Implement backend model/router/tests | Authenticated create/list/update/delete works in Swagger |

\| 120–170 min | Implement Certifications card and popup | Browser CRUD works and persists after refresh |

\| 170–180 min | Run regression, update this document | Tests noted; next task recorded |



*\*This is a suggested agenda, not a guarantee of completion or a scheduled reminder.\**



**### Exact resume prompt for a new chat**



\> Continue my TeyvatCore project from \`TEYVATCORE_CONTEXT.md\`. Use the current repository files as the source of truth. Our employee-side React dashboard and FastAPI/PostgreSQL Skills CRUD were tested on November 10, 2026. Keep the existing modal UX and code markers; don't replace \`App.css\` wholesale. First inspect current \`SkillsOverview\.tsx\` to fix duplicated proficiency display if still present, then build Certifications incrementally (backend schema, router, tests, React popup). The future product is an AI-assisted manager staffing portal, but the manager features are not yet implemented. Give file-specific changes in small, testable steps.



**### Update template for future sessions**



\`\`\`markdown

**## YYYY-MM-DD — Development session**



**\*\*Goal:\*\***

**\*\*Files changed:\*\***

**\*\*API/schema changes:\*\***

**\*\*Tests actually performed:\*\***

**\*\*Observed failures and fixes:\*\***

**\*\*Known open issues:\*\***

**\*\*Next action:\*\***

\`\`\`



**---**



**## Original session summary**



The following is the original first-pass handoff, retained to preserve its chronology and additional details. Where wording differs, use the more explicit evidence and caveats in the updated sections above.



**### First-pass context log**



**\*\*Last updated:\*\*** 2026-11-10 (Philippines time)  

**\*\*Project:\*\*** TeyvatCore  

**\*\*Purpose:\*\*** Employee skills repository and, eventually, AI-assisted project staffing / talent matching platform.  

**\*\*Status:\*\*** Active local development; employee Skills CRUD demonstrated end-to-end.  

**\*\*Use:\*\*** Read this file at the start of a future development session. Update it after each session; use the actual source code as the authority for exact implementation.



\> **\*\*Evidence convention:\*\*** **\*\*Confirmed\*\*** means observed in the user's test, screenshot, SQL output, or shared code. **\*\*Planned\*\*** means discussed but not yet implemented. **\*\*Verify\*\*** means exact source or configuration was not fully available in this conversation. This document is a handoff, not a substitute for the repository.



**## 1. Product vision**



TeyvatCore is intended to be a central employee talent repository. Employees maintain skills, proficiency, experience, certificates, and project histories. Managers search a company-wide talent pool to staff projects. The longer-term differentiator is AI-assisted recommendations: managers submit project descriptions, required skills, deadlines, and staffing needs; the system ranks likely candidates and explains strengths and gaps.



Potential delivery models (future, not implemented): company-hosted deployment or multi-tenant SaaS. First target: a reliable **\*\*single-company\*\*** system.



**## 2. Technology and local setup**



\| Layer | Known technology / configuration | Status |

\| --- | --- | --- |

\| Frontend | React + TypeScript + Vite (\`frontend/\`) | Confirmed |

\| Frontend dev URL | \`http\://localhost:5173\` (dashboard at \`/dashboard\`) | Confirmed |

\| Styling | \`frontend/src/App.css\`, plus \`index.css\` in source tree | Confirmed |

\| Backend | Python + FastAPI (\`backend/\`) | Confirmed |

\| API local URL | \`http\://127.0.0.1:8000\` | Confirmed |

\| API docs | \`http\://127.0.0.1:8000/docs\` | Confirmed |

\| Database | PostgreSQL, \`teyvatcore\` database | Confirmed |

\| Authentication | Login, bearer JWT used by React requests | Confirmed from code and testing |

\| Token storage | \`sessionStorage\` key \`teyvatcore_access_token\` | Confirmed |

\| Docker | Part of intended/current development stack; exact deployment and compose setup | Verify |



**### Known frontend tree**



\`\`\`text

frontend/

├── public/

│   ├── favicon.svg

│   └── icons.svg

├── src/

│   ├── assets/

│   │   ├── hero.png

│   │   ├── react.svg

│   │   └── vite.svg

│   ├── components/

│   │   ├── EmployeeProfile.tsx

│   │   └── SkillsOverview\.tsx

│   ├── pages/

│   │   └── Dashboard.tsx  (confirmed from shared source)

│   ├── App.css

│   ├── App.tsx

│   ├── index.css

│   └── main.tsx

├── package.json

├── package-lock.json

├── tsconfig.json

├── tsconfig.app.json

├── tsconfig.node.json

└── vite.config.ts

\`\`\`



Backend folder structure and full schemas/models were **\*\*not\*\*** comprehensively supplied; inspect repository before modifying them.



**## 3. Product roles and screens**



**### Employee side — implemented / partially implemented**



\- Login and logout; successful login routes to employee dashboard. **\*\*Confirmed\*\***.

\- Dashboard welcome text uses authenticated employee's \`full_name\`. **\*\*Confirmed\*\***.

\- My Profile card shows full name, email, role, initials avatar, role badge. **\*\*Confirmed\*\***.

\- My Skills card loads registered skills, shows proficiency and years, and supports Add / Edit / Delete with modal dialogs. **\*\*Confirmed\*\***.

\- Certifications and Project Experience are **\*\*styled placeholders\*\***, not working modules. **\*\*Confirmed\*\***.



**### Manager side — planned**



\- Manager authentication and role-aware access.

\- View/search/filter employees and their declared skills, certifications, project histories.

\- Enter project description, required technologies, staffing counts, target dates/deadline.

\- Rank candidates, explain matches and gaps, support human manager's final choice.

\- Eventually use actual availability / capacity / existing assignments; a deadline alone does not establish availability.



**## 4. Database: skills catalog**



A PostgreSQL query was run:



\`\`\`sql

SELECT id, name, category

FROM skills

ORDER BY id;

\`\`\`



Observed catalog at that point:



\| id | name | category |

\| ---: | --- | --- |

\| 1 | Python | Backend Development |

\| 2 | Java | Backend Development |

\| 3 | React | Frontend Development |

\| 4 | PostgreSQL | Database |

\| 5 | Docker | DevOps |



**\*\*Important:\*\*** This is a snapshot, not a guarantee of current records. Employee-specific registrations are separate from catalog entries. \`EmployeeSkill.id\` identifies the **\*\*employee skill record\*\*** used by PATCH/DELETE; \`EmployeeSkill.skill_id\` identifies the catalog skill. Do not confuse them.



**## 5. API endpoints and demonstrated behavior**



\| Method | Path | Purpose | Observed result |

\| --- | --- | --- | --- |

\| GET | \`/skills\` | List skills catalog | 200; Python, Java, React, PostgreSQL, Docker observed |

\| GET | \`/skills/me\` | List logged-in employee's registered skills | 200 |

\| POST | \`/skills/me\` | Register employee skill | 201 on success; 409 on duplicate |

\| PATCH | \`/skills/me/{employee_skill_id}\` | Update registered proficiency / years | 200, persisted after refresh in React |

\| DELETE | \`/skills/me/{employee_skill_id}\` | Remove registered skill | 204, empty response; React deletion later reported working |



Auth is required for employee-specific endpoints. Swagger authorization and browser login may need repeating after session/token expiry.



**### Observed payloads / shapes**



\`GET /skills\` catalog item:



\`\`\`json

{"id": 2, "name": "Java", "category": "Backend Development"}

\`\`\`



Employee skill response:



\`\`\`json

{

  "id": 1,

  "skill_id": 1,

  "name": "Python",

  "category": "Backend Development",

  "proficiency": "Advanced",

  "years_experience": 3.5

}

\`\`\`



\`POST /skills/me\` request uses:



\`\`\`json

{"skill_id": 2, "proficiency": "Intermediate", "years_experience": 2}

\`\`\`



\`PATCH /skills/me/{employee_skill_id}\` request uses:



\`\`\`json

{"proficiency": "Advanced", "years_experience": 3.5}

\`\`\`



\`DELETE\` is expected to return **\*\*204 No Content\*\***, so the frontend should not parse a JSON body from a successful delete.



**### Duplicate skill protection**



\- Backend returned **\*\*409 Conflict\*\*** when trying to register an already-owned skill. **\*\*Confirmed\*\***.

\- Frontend filters the catalog to exclude employee skills already registered, so duplicate choices disappear from Add Skill. After deletion they can reappear. **\*\*Confirmed\*\***.



**## 6. React components and integration**



**### \`src/pages/Dashboard.tsx\`**



Shared structure:



\- \`DashboardProps\`: \`employee: Employee\`, \`onLogout: () => void\`.

\- \`\<main className="dashboard-page">\` with branded header and Sign Out button.

\- Welcome heading and descriptive subtitle.

\- \`\<div className="dashboard-grid">\` with:

  - \`\<EmployeeProfile employee={employee} />\`

  - \`\<SkillsOverview />\`

  - Certifications placeholder

  - Project Experience placeholder



**### \`src/components/EmployeeProfile.tsx\`**



Modernized from plain \`\<p>\` tags to:



\- \`profile-section-header\` with role badge.

\- \`profile-identity\` with circular initials avatar and name/email.

\- \`profile-details\` rows for Full Name, Email Address, Account Role.

\- Props still read from \`Employee\` type in \`../App\`.

\- CSS classes appended to \`App.css\`; existing styles retained.



**### \`src/components/SkillsOverview\.tsx\`**



Latest demonstrated version includes:



\- \`EmployeeSkill\` interface: \`id\`, \`skill_id\`, \`name\`, \`category\`, \`proficiency\`, \`years_experience\`.

\- \`CatalogSkill\` interface: \`id\`, \`name\`, \`category\`.

\- \`useEffect\` loads \`/skills/me\` and \`/skills\` with bearer token, \`Promise.all\`, \`AbortController\`.

\- State for \`skills\`, \`catalog\`, \`loading\`, \`saving\`, \`error\`, \`message\`, add/edit/delete modals and their form fields.

\- Add form fields: technical skill dropdown, proficiency (\`Beginner\`, \`Intermediate\`, \`Advanced\`, \`Expert\`), years of experience (\`min=0\`, \`max=999.9\`, \`step=0.1\`).

\- Edit popup pre-fills proficiency and years, PATCHes the **\*\*employee skill record id\*\***, then replaces the updated item in local React state.

\- Delete popup confirms before sending DELETE, removes item from local state on success, and permits the catalog item to appear again in Add Skill.

\- Edit/Delete buttons should be **\*\*inside\*\*** the \`skills.map((skill) => ...)\` loop, in each skill's \`skills-item-actions\`. A prior error occurred because a Delete button was mistakenly placed in the top panel header and referenced \`skill\` out of scope. This was fixed.



**\*\*UI issue to fix next:\*\*** Latest screenshot shows the proficiency badge **\*\*twice\*\*** for each skill (e.g., \`Intermediate\` twice beside Docker and Java). Remove one duplicated \`\<span className="skills-proficiency">\` in the current source; do not alter the backend.



**### CSS / UI design**



\- CSS is primarily in \`frontend/src/App.css\`; **\*\*append\*\*** new CSS blocks instead of replacing the whole file. Earlier replacing the entire CSS destroyed dashboard styling; restoring/appending fixed it.

\- Light gray page background, white rounded panels, subtle borders/shadows, blue primary buttons and proficiency badges.

\- Two-column dashboard grid on desktop; one column under approximately 650px.

\- Add/Edit/Delete use modal overlays, with Cancel and save/confirm buttons.

\- Consistent header, panel and empty-state styling.

\- Browser screenshot at one point showed **\*\*110% zoom\*\***, not a UI defect.



**## 7. Debugging history and solutions**



**### Entire dashboard became unstyled**



**\*\*Cause:\*\*** The entire \`App.css\` was replaced by a partial new CSS snippet.  

**\*\*Resolution:\*\*** Preserve existing CSS and append only new blocks.  

**\*\*Rule:\*\*** Never advise replacing \`App.css\` unless providing a verified full replacement.



**### PATCH Edit Skill failed with \`Failed to fetch\`**



**\*\*Observed:\*\*** Browser DevTools Network showed \`CORS error\`, preflight request HTTP **\*\*400\*\***, originating from \`SkillsOverview\.tsx\`. Swagger showed PATCH route existed.  

**\*\*Cause:\*\*** Backend CORS/preflight configuration was blocking PATCH.  

**\*\*Resolution discussed:\*\*** Update the **\*\*existing\*\*** FastAPI \`CORSMiddleware\` (do not add duplicate middleware) to allow frontend origins \`http\://localhost:5173\` and \`http\://127.0.0.1:5173\`, and HTTP methods GET, POST, PATCH, DELETE, OPTIONS; allow required headers. User subsequently logged in again and confirmed Edit works.  

**\*\*Verify:\*\*** Inspect actual backend \`main.py\` to see final exact CORS settings; the conversation does not independently establish precisely which change solved the issue.



**### Session expiry**



**\*\*Observed:\*\*** UI showed “Your session has expired. Please log in again.” User reauthenticated and subsequent Edit worked.  

**\*\*Rule:\*\*** Distinguish expired JWT/401 from CORS and backend validation errors. Do not assume all \`Failed to fetch\` errors are authentication errors.



**### Delete button caused TypeScript error near line 386**



**\*\*Cause:\*\*** A Delete button in the top-level \`skills-panel-header\` called \`setDeletingSkill(skill)\` where \`skill\` was not in scope.  

**\*\*Fix:\*\*** Remove misplaced header Delete button and put one inside the mapped skill item beside Edit. User confirmed deletion works.



**### Duplicate registrations**



Backend rejected duplicate skill with 409, and frontend filtered registered catalog skills from Add Skill. Both were tested.



**## 8. Latest observed dashboard state (2026-11-10)**



Latest screenshot at \`localhost:5173/dashboard\` showed:



\- Logged-in sample employee: **\*\*Paimon\*\***, \`paimon\@teyvat.com\`, role \`employee\`.

\- **\*\*Docker\*\*** — Intermediate, **\*\*1.5 years\*\***.

\- **\*\*Java\*\*** — Intermediate, **\*\*3 years\*\***.

\- Each skill has Edit and Delete controls; proficiency badge currently duplicated visually.

\- Certifications: “Coming soon”, “No certifications yet”.

\- Project Experience: “Coming soon”, “No projects yet”.



These are **\*\*sample/test data\*\***, not production records. Data can change after editing or deletion.



**## 9. AI-powered manager staffing feature — proposed architecture**



**### Intended workflow**



1\. Employees maintain skills, certifications, project histories and (eventually) availability.

2\. Manager submits a project name, description, required skills/proficiency, staffing count, deadline and optional constraints.

3\. Backend queries employees in the manager's authorized company/organization.

4\. Deterministic matching engine scores candidates based on **\*\*recorded\*\*** evidence: skill overlap, proficiency, years, relevant projects and verified availability when implemented.

5\. AI produces readable explanations, caveats and gaps based on the retrieved evidence; it should **\*\*not invent\*\*** skills or claim availability that has not been recorded.

6\. Manager reviews and makes the final staffing decision.



**### Recommended phased implementation+**



\- **\*\*Phase A:\*\*** Single-company employee profiles, complete skills CRUD (mostly done), certifications and project experience.

\- **\*\*Phase B:\*\*** Manager role and authorization, employee search/filter, project requirements entry.

\- **\*\*Phase C:\*\*** Transparent ranking algorithm with configurable weights, candidate shortlists, human review.

\- **\*\*Phase D:\*\*** AI-generated recommendation summaries grounded in stored data; test hallucinations, fairness, access control and explainability.

\- **\*\*Phase E:\*\*** Employee availability/capacity and assignments, audit trails, enterprise integrations.

\- **\*\*Phase F:\*\*** Security hardening and deployment options; possible multi-company tenancy / SaaS only after isolation and authorization are robust.



**### Nonfunctional requirements for real companies**



\- Proper employee/manager/admin role-based authorization enforced **\*\*on the backend\*\***, not just hidden UI.

\- Restrict employee information to authorized company and manager scopes.

\- Strong password/token practices, HTTPS in deployment, secure secrets, appropriate session handling.

\- Audit logs, backup/recovery, validation, migration process and test coverage.

\- Data privacy and retention controls; self-reported vs verified skills clearly distinguished.

\- Human oversight of recommendations; transparent ranking and bias checks.

\- No claims that system is enterprise-ready at present.



**## 10. Next development session: recommended order**



1\. **\*\*Small UI cleanup:\*\*** Remove extra proficiency badge per skill; confirm Edit/Delete still work.

2\. **\*\*Certifications module:\*\*** Agree on data model (certificate name, issuer, issue date, expiration date, credential ID/URL, optional verification), add migration/model/schema/API endpoints and tests, then React card and modal CRUD.

3\. **\*\*Project Experience module:\*\*** Define project name, role, dates, description, technologies, contribution, optional outcomes; backend and UI.

4\. **\*\*Manager role / screens:\*\*** Establish backend permissions and company-scoped employee directory.

5\. **\*\*Matching MVP:\*\*** Project requirements input, deterministic candidate ranking, then AI explanations.



**\*\*Next session duration discussed:\*\*** approximately 3 hours on **\*\*2026-11-11\*\***; this is a plan, **\*\*not a scheduled reminder\*\***.



**## 11. Development conventions and collaboration preferences**



\- Work in **\*\*small, testable increments\*\***; ask for the current exact file before providing line-specific patches if the code may have changed.

\- User prefers direct, practical instructions: identify file, insertion point, code, and test.

\- Maintain module headers and revision history where used; code sections have markers like \`SKILL-005\`, \`SKILL-010\`, \`SKILL-014\`, \`DASH-001\`, \`PROFILE-001\`.

\- Do not assume line numbers stay stable after edits or formatting.

\- Preserve working features and existing CSS; avoid unnecessary wholesale rewrites.

\- Test in Swagger and in React; verify persistence after refresh.

\- For HTTP failures, inspect DevTools Network status, preflight, response and backend logs rather than guessing.



**## 12. What to verify from the live repository next time**



\- Full current \`SkillsOverview\.tsx\`, including duplicated proficiency markup and final Delete button location.

\- Full current \`App.css\`, especially skills modal/button classes and profile styles.

\- Actual FastAPI app entrypoint and CORS middleware configuration.

\- Authentication implementation, JWT expiry and login/logout behavior.

\- Database models, migrations, constraints and indexes; whether skills uniqueness is enforced at database level.

\- API routing prefix, dependency-based authorization and test coverage.

\- Docker/containerization files and deployment approach.



**## 13. Session handoff prompt**



\> We are continuing **\*\*TeyvatCore\*\***, a React/TypeScript + FastAPI + PostgreSQL employee skills portal, moving toward an AI-assisted manager staffing system. Read \`TEYVATCORE_CONTEXT.md\` first. Employee dashboard and skills CRUD (GET catalog, GET mine, POST, PATCH, DELETE) have been tested in the browser; Add/Edit/Delete are modal-based. The most recent screenshot shows duplicate proficiency badges on each skill; fix that first without breaking CRUD. Then begin the Certifications backend/data model and frontend UI in small steps. Ask for current source files before exact edits. Preserve existing \`App.css\` and code marker/revision conventions.



**---**



**\*\*Maintenance note:\*\*** At the end of each development session, append a dated entry with changes, tests performed, outstanding defects and next action. If this document conflicts with actual code, trust the current code and update this document.



**## 14. 2026-11-10 — Development session (evening): profile picture upload**



**\*\*Goal:\*\*** Let an employee upload a profile picture that persists and shows on the dashboard.



**\*\*Files changed:\*\***

\- \`backend/models.py\`: added \`EmployeeFile\` (MODEL-005)

\- \`backend/init_db.py\`: imports \`EmployeeFile\`, table created via \`create_all\`

\- \`backend/files.py\` (new): upload, list, download, delete endpoints

\- \`backend/main.py\`: registers \`files_router\` imported from \`files\`

\- \`frontend/src/api/authFetch.ts\` (new): adds bearer token, handles 401

\- \`frontend/src/components/AvatarUpload.tsx\` and \`AvatarUpload.css\` (new): clickable circular avatar

\- \`frontend/src/components/EmployeeProfile.tsx\`: initials circle replaced by \`\<AvatarUpload />\`

\- \`.gitignore\`: \`backend/uploads/\` should be added (verify it was)



**\*\*API/schema changes:\*\***

\- Table \`employee_files\`: id, employee_id (FK, cascade), kind (avatar/resume/certificate/other), original_filename, storage_key (unique), content_type, size_bytes, uploaded_at

\- Partial unique index \`uq_employee_avatar\`: one avatar per employee

\- \`POST /employees/me/files\` (multipart: \`kind\`, \`file\`), \`GET /employees/me/files\`, \`GET /employees/me/files/{id}\`, \`DELETE /employees/me/files/{id}\`

\- Rules: JPEG/PNG/WebP/PDF only, checked from file bytes; 5 MB max; random storage names; every query filters by the logged-in employee; new avatar replaces the old one

\- Files live on disk in \`backend/uploads/\`; the database stores only metadata



**\*\*Tests actually performed:\*\***

\- Swagger upload returned 201, and the replace-avatar, fake-file (415), download, and delete checks passed

\- Browser: avatar circle displays in the profile card after the stylesheet fix

\- Not yet confirmed: reload persistence, error messages for bad files in the browser



**\*\*Observed failures and fixes:\*\***

\- \`main.py\` imported \`files_router\` from \`skills\` -> backend failed to start -> dashboard hung on "Verifying your session"; fixed by importing from \`files\`

\- \`kind\` left as Swagger's placeholder \`string\` -> 400

\- \`.webp\` rejected -> added WebP to \`detect_content_type\`

\- Avatar block pasted into the wrong file, then global CSS not applied -> moved styles into \`AvatarUpload.css\` imported by the component



**\*\*Known open issues:\*\***

\- \`LOGIN_PATH\` in \`authFetch.ts\` is still the placeholder \`"/login"\`

\- \`SkillsOverview\.tsx\` still has its own token and 401 handling; should move to \`authFetch\`

\- "1 years of experience" wording

\- Dashboard can hang on "Verifying your session" if the backend is down

\- Local disk storage will not survive typical cloud redeploys; object storage (S3/Azure Blob) later



**\*\*Next action:\*\*** Move \`SkillsOverview\.tsx\` to \`authFetch\`, then Certifications.
---

## 15. 2026-11-11 — Development session: Certifications and Project Experience

**Status:** Employee dashboard now includes functional Skills, Certifications, and Project Experience modules. The November 10 descriptions of Certifications and Project Experience as placeholders are historical snapshots, not current status. **Source of truth:** the running repository, FastAPI routes, and PostgreSQL database.

### Employee dashboard — current handoff

| Module | Confirmed progress | Follow-up |
| --- | --- | --- |
| Authentication / profile | Login/JWT and employee profile working; avatar upload implemented in prior session | Review expiry, backend-down handling, and avatar persistence if not already verified |
| My Skills | GET/POST/PATCH/DELETE and modal flows previously tested | Check previously observed duplicate proficiency badge and remaining cleanup |
| Certifications | Backend integration and React Add/Edit functionality developed during Nov 11 session | Inspect current source to establish exact API/schema and confirm whether Delete is implemented and tested; do not assume complete CRUD without verification |
| Project Experience | GET, POST, PATCH, DELETE connected to React; Add/Edit/Delete flows exercised | Verify authorization for manager-assigned projects with backend tests |
| Manager interface | Not implemented | Next major milestone: role-aware manager project management and employee directory |
| AI staffing | Planned only | Start with authorized search and transparent matching before AI explanations |

### Project Experience — confirmed frontend contract

- Component: `frontend/src/components/ProjectExperienceOverview.tsx`.
- Authenticated requests use `frontend/src/api/authFetch.ts`.
- `GET /projects/me` retrieves employee-visible project experience.
- `POST /projects/me` creates employee-submitted project experience; frontend reloads canonical GET data after success.
- `PATCH /projects/me/{project_id}` edits employee-created project experience. User confirmed the change persisted after refreshing.
- `DELETE /projects/me/{project_id}` deletes employee-created project experience. User confirmed deletion through a confirmation modal and that the deleted project stayed absent after refresh (2026-11-11).
- The frontend `ProjectExperience` response includes distinct `id`, `project_id`, and `assignment_id` fields. The DELETE handler uses `project_id`; do not substitute `assignment_id`.
- `source` is `"employee" | "manager"`. Edit/Delete controls are shown only for employee-created projects. **Backend enforcement must be independently verified**; hiding buttons or checking source in React is not a security boundary.
- Delete state: `deletingProject: ProjectExperience | null`, `isDeleting: boolean`; confirmation calls `handleDeleteProject()`. After success, frontend removes matching project IDs from local state. DELETE 204 responses should not be parsed as JSON.
- Relevant frontend markers: `PROJUI-012` (delete state), `PROJUI-013` (DELETE handler), `PROJUI-014` (Delete button), `PROJUI-015` (confirmation dialog). Existing Add/Edit markers and implementation should be preserved.

### Certifications — progress and verification boundary

- Certifications is no longer merely a styled placeholder: employee-facing creation and editing were developed and connected to the backend during this session.
- **Do not infer exact certification route names, schema fields, DELETE behavior, or HTTP status codes from this handoff.** Inspect current backend routes and `frontend/src/components/CertificationsOverview.tsx` before documenting them as verified.
- Continue to validate changes with browser reload and Swagger/HTTP checks, distinguishing completed behavior from untested behavior.

### Tests actually reported on 2026-11-11

- [x] Project Experience Edit persists after browser refresh.
- [x] Project Experience Delete confirmation modal opens.
- [x] Project Experience deletion succeeds and remains deleted after refresh.
- [x] Project Experience Delete button is scoped to employee-created entries in React.
- [ ] Backend tests that employee cannot edit/delete manager-assigned projects.
- [ ] Automated regression tests for project and certification CRUD.
- [ ] Confirm exact certification API contract and outstanding CRUD operations from repository.
- [ ] Recheck modal keyboard accessibility, error handling, and focus behavior.

### Collaboration and next-session instructions

- Work in **small, testable steps**; request the current file when exact source may have changed.
- Give the file path, insertion point, code marker, and immediate test for each step.
- Preserve existing `App.css` and shared modal styling; append scoped changes rather than replacing the stylesheet.
- Verify backend authorization separately from frontend visibility rules.
- Prefer Git commits after a working milestone; never commit `.env`, JWTs, passwords, local uploaded files, or database dumps containing personal data.

**Next action:** Inspect the latest repository after the Nov 11 commit, verify any incomplete Certifications CRUD, then begin manager authorization and Manager Project Management incrementally. Do not rebuild employee Project Experience CRUD.

**Resume prompt:** Continue TeyvatCore from `teyvatcore_context.md`. The November 11 session completed employee Project Experience GET/POST/PATCH/DELETE in React/FastAPI; Edit and Delete persistence after refresh were confirmed. Certifications Add/Edit was developed; inspect current source for exact remaining work. The next milestone is manager role-based authorization and project management. Use existing code markers and small, testable changes, and do not overwrite `App.css`.
