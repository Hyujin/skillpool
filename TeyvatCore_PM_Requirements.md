# TeyvatCore — Project Context and Roadmap
**Discussion date:** November 12, 2026  
**Status:** Working design notes; proposed features are not necessarily implemented.

## Purpose and scope
TeyvatCore is a portfolio application for employee skills, certifications, project history, staffing, and project–employee matching. Build incrementally, **not** as a full enterprise HR platform. First enrich employee profiles, then develop a manager-facing project and staffing experience, and eventually add minimal HR leave administration.

**Stack:** FastAPI, SQLAlchemy, Pydantic backend; React and TypeScript frontend.

## Existing functionality and known code
- Employee technical skills: searchable catalog; authenticated add, edit, delete and listing; proficiency levels Beginner, Intermediate, Advanced, Expert; years of experience.
- Certifications: authenticated CRUD API (`/certifications/me` and `/certifications/me/{certification_id}`).
- Existing project and project-assignment schemas include names, clients, dates, roles and responsibilities; further staffing requirements are planned.
- Known inconsistency: `SkillsOverview.tsx` add validation limits experience to 60 years, but edit validation allows 999.9. Align frontend and backend validation before release.

## Employee profile — proposed additions
- Location (city/region), preferred location, remote/hybrid/onsite preference, willingness to relocate.
- Job title, seniority, department, reporting manager, employment status.
- Bench status, earliest available date, current project assignments and allocation percentage.
- Project-specific performance history (PPR), including employee role, responsibilities and project technologies.
- Leave calendar: planned and unplanned leave, pending/approved status, dates and leave balances.
- Existing skills, proficiency, experience, certifications and project history remain core inputs.

Avoid putting everything in the `employees` table. Use related entities for project assignments, PPR, leave requests, balances and attendance.

## Manager-facing project creation — proposed
Manager creates a project with:
- Project name, client, description, start and end dates, budget (if useful).
- Required technologies and skill priorities (mandatory vs secondary).
- Staffing needs by role and seniority; headcount.
- Work arrangement, location and other hard requirements.
- Important or critical periods (e.g. onboarding, milestone delivery, testing, deployment).

## Staffing recommendation engine — agreed design
Start with an **explainable, deterministic weighted matching algorithm**, not an inaccurately labeled AI system.
1. Apply hard filters: eligible employment status, project availability/start date, and any non-negotiable location/work constraints.
2. Rank by weighted skill coverage, proficiency, relevant experience, certifications and seniority fit.
3. Include historical **PPR = Project Performance Rating**. Store PPR on the **employee's project assignment**, not on the project. It is one overall assignment rating, **not a skill-by-skill rating**.
4. Low PPR can create a *small bounded adjustment* to matching contributions for skills used on that past project, capped at **0.5 points on a 5-point proficiency scale**, with proportional impact and a cumulative cap. Positive PPR may modestly help. Do not change persisted employee proficiency. A low overall PPR does not prove which skills were weak; external factors may have affected it.
5. Show separate technical suitability and project-period availability/capacity, plus plain-language reasons for ranking.

### Leave-aware matching
- Only leave overlapping the **proposed project's dates** affects project-specific availability.
- Both number of overlapping workdays **and timing** matter. Managers can mark normal, important and critical project periods; illustrative importance weights: 1, 1.5, 2 (not finalized).
- Leave overlapping onboarding/deployment may cause more operational disruption than the same number of days in a normal week.
- Approved leave = confirmed scheduling conflict; pending leave = potential conflict.
- Example: five approved leave days in a 60-workday project mean ~91.7% scheduled capacity before other assignments; critical-week conflicts may warrant a stronger availability adjustment.
- Do not alter permanent skill proficiency or PPR because of leave. Do not use legitimate sick-leave utilization as a reliability penalty. Show VL/SL utilization descriptively with privacy controls.
- Distinguish leave **category** (vacation, sick, emergency) from **planning status** (planned/unplanned); sick leave need not be categorized as unplanned merely because it was unexpected. Distinguish approved emergency leave from unauthorized absence.
- Calculate capacity from working days, approved leave and other project allocation; avoid double-counting overlaps.

## Roles and approval workflow — proposed
Three dashboards/permission sets: **Employee**, **Manager**, **HR**. One backend with role-based access control. Roles can coexist: a manager can also submit their own leave as an employee.
1. Employee files leave.
2. Employee's designated **reporting manager** reviews and endorses or rejects.
3. HR is final approver and manages leave balances; approved leave is then finalized and balance adjusted.
4. Maintain approval history (actor, action, timestamp, remarks).
5. Project manager may differ from reporting manager; project managers should see relevant scheduling conflicts, not private medical details.
6. Keep HR scope minimal; this is not a full payroll/HRIS system.

## Implementation order
**Phase 1 — Employee profile foundations:** location, work arrangement, seniority, reporting manager and availability. Ensure schema, API, and React UI are consistent.

**Phase 2 — Project experience:** historical employee assignments, technology associations and assignment-level PPR.

**Phase 3 — Leave/capacity basics:** employee leave calendar, request status, approved/pending overlap calculation and simple manager/HR approval path.

**Phase 4 — Manager project form:** required skills, staffing levels, constraints, critical project periods.

**Phase 5 — Recommendation prototype:** hard filters, weighted technical scoring, bounded PPR influence, time-sensitive leave conflicts and explainable rankings.

## Design principles / decisions to revisit
- Do not build all modules simultaneously; demonstrate a usable end-to-end staffing flow with seeded data first.
- Distinguish user-entered profile claims from manager/HR-verified employment and performance information.
- Access controls must be enforced in FastAPI, not only hidden in React.
- Pending versus approved leave and manager-defined critical periods need clear rules.
- Future genuine AI could assist with semantic skill/experience matching or grounded explanations; deterministic matching alone is not AI.
- Exact scoring coefficients, PPR scale, approval exceptions and data retention remain to be decided.

## Reference files discussed
- `SkillsOverview.tsx`: employee skills React UI.
- `certifications.py`: certification CRUD API.
- Previously discussed Pydantic schemas: Employee, EmployeeSkill, Certification, Project and ProjectAssignment.

**Next recommended task:** design and implement the employee profile extensions (location, work mode, seniority, availability), then update the employee dashboard before starting manager/HR dashboards.
