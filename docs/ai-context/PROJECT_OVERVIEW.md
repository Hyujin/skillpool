# SkillPool project overview

## Purpose and requirements

SkillPool is a personal, noncommercial portfolio application for workforce skills and advisory project staffing. Employees maintain their own skills, proficiency, skill-specific experience, certifications, project experience and avatar. Managers plan projects and evaluate an internal workforce against a specific staffing role. Deterministic rules govern eligibility and ranking. Local AI can explain evidence or propose temporary refinements after a manager confirms them.

The current data model distinguishes employee-entered professional claims from employment, scheduling and project-planning records. A recommendation is an advisory shortlist for one role and date range. It does not reserve capacity, invite employees, or staff a project. See the root [license](../../LICENSE) for transfer restrictions.

## Source-inspected status

| Area | Status | Evidence and boundary |
|---|---|---|
| Login and routing | Implemented | Password verification, expiring bearer JWT, session restoration, employee dashboard and manager workspace. A development registration API is public and there is no registration form in the SPA. |
| Employee self-service | Implemented | Skills, certifications, project experience and avatar use authenticated APIs. The profile component displays account identity and role. |
| Expanded employee profile | Partial | Extended employment, availability and profile tables appear in SQL. The active SPA provides no general profile or employment editor. |
| Manager project planning | Implemented | Owned project list and editor, projected requirements, optimistic version checks, role-specific skills and separate project technologies. Optional salary grades are planning fields. |
| Worker discovery | Implemented for project staffing | Searches operate on the selected saved role. The current Manager flow does not expose a general employee-directory search. |
| Staffing recommendations | Implemented | Eligibility, capacity, scores, eligible and near-match lists, and diagnostics. Runtime depends on the extended PostgreSQL schema and actual workforce data. |
| Local AI and temporary scenarios | Implemented in source | Chat, grounded answers, a compatible one-shot API, automatic overview, scenario previews, proposals and confirmed temporary ranking. Real inference depends on Ollama and local resources. |
| Salary and budget | Partial | Role grades and budget metadata have schema support. Budget controls are absent from the active editor, which carries saved metadata through updates. No live grade ranking, cost calculation or employee compensation display. |
| Team building and assignment management | Planned | The roadmap describes teams, role conflict resolution, invitations and allocation management. The employee experience records are not a manager staffing workflow. |
| Leave and HR | Partial schema, planned workflows | Recommendation reads availability and leave evidence. The source has no registered HR or leave workflow. |
| Deployment and runtime health | Requires verification | Local configuration, Compose database, test definitions and CI exist. This audit did not run or contact services. |

## Current user journeys

1. An employee signs in and lands on `/dashboard`. The dashboard loads their own data through authenticated, owner-scoped endpoints.
2. A Project Manager signs in and lands on `/manager`. Systems Administrators land on `/administration` and retain employee self-service. The project list loads owned manager briefs and the shared skill catalog. The manager opens a workspace, creates or edits a brief, then selects a staffing role and allocation.
3. Staffing returns eligible candidates separately from near matches. The manager can inspect technical skill, capacity and eligibility evidence, use Gemma in the Staffing panel, confirm a temporary refinement, compare it with the baseline or reset.

See [architecture](ARCHITECTURE.md), [API reference](API_REFERENCE.md), [structure](PROJECT_STRUCTURE.md), [status](DEVELOPMENT_STATUS.md) and [standalone handoff](TECHNICAL_HANDOFF.md). These are source-based findings for the working tree inspected on November 19, 2026.
