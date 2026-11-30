# SkillPool — Development Roadmap

## Stage 4 — Team Composition

**Priority:** Next priority

Allow managers to assemble a proposed team from recommended employees, validate collective skill coverage, and detect overlapping allocations. Keep proposals separate from actual assignments.

## Stage 5 — Assignment Management

Let authorized managers confirm assignments, change allocations, remove employees from projects, and see the effect on availability. This is where transactional validation and concurrency protection become especially important.

## Stage 6 — Workforce Planning Calendar

A desktop-first timeline showing assignments, approved leave, utilization, and staffing gaps across project periods.

## Stage 7 — Workforce Analytics

Skills distribution, employee utilization, available capacity, certification coverage, and demand-versus-supply reporting.

## Stage 8 — Production Readiness

Review role-based permissions, audit logs, secrets management, input validation, deployment configuration, and end-to-end tests for assignment workflows.

## Stage 9 — Portfolio Presentation

Polish the README, architecture diagrams, screenshots, demo instructions, API documentation, and deployment experience so recruiters can evaluate the system quickly.

## Stage 10 — Performance Evaluations

**Dependency:** Stage 5 assignment management provides the assignment history for individual reviews after project completion. Quarterly individual reviews follow their own review cycle.

### Individual Performance Evaluation

- Authorized managers conduct quarterly employee reviews and post-project reviews of each employee's contribution.
- Managers score technical contribution, quality of work, collaboration, reliability, and delivery. They record written feedback and retain finalized reviews in the employee's evaluation history.
- Employees can view their own finalized reviews. Drafts and access to other employees' reviews are restricted by role and review permissions.

### Project Performance Evaluation

- Authorized managers record an overall project score after completion, assessing delivery against scope, schedule, quality, objectives, and outcomes.
- Managers document their assessment and lessons learned. Finalized evaluations are retained in the project's evaluation history.

Individual reviews and project evaluations have separate scores and historical records. Neither score automatically determines or substitutes for the other.

See [Stage 10 performance evaluations](PERFORMANCE_EVALUATIONS.md) for the
workflow, reviewer authorities, manager reviews, annual Q4 periods, and
scoring rules.

## Future Roadmap Items

- **SkillPool HR interface.** A dedicated interface for authorized HR staff to manage employee records and HR workflows within SkillPool.
- **SkillPull ATS integration.** A separate integration with the SkillPull applicant tracking system to support recruitment and hiring handoffs.
