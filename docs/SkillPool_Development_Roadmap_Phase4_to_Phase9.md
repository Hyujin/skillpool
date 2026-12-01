# SkillPool — Development Roadmap

## Stage 4 — Team Composition

Implemented candidate recommendations, manager-owned invitations, employee
responses, invitation chat and staffing progress. Collective team proposal
optimization remains future work. Invitations do not reserve capacity.

## Stage 5 — Assignment Management

Implemented explicit assignment confirmation, capacity checks, changes with
employee consent, completion and cancellation with retained history.

## Stage 6 — Workforce Planning Calendar

Implemented the owned-project timeline and roster-scoped workforce capacity.
Historical coverage depends on complete assignment evidence. Broader
company-wide workforce visibility remains future work.

## Stage 7 — Workforce Analytics

Implemented skills distribution, utilization, available capacity, recorded
certification coverage, and demand-versus-supply reporting for authorized
rosters. Demand and supply counts do not prove feasible role coverage.

## Stage 8 — Production Readiness

Authorization, auditing, and local regression tests are implemented for the
current workflows. Public deployment, operational monitoring, rate limiting,
and recovery verification remain deployment work. See [deployment guidance](DEPLOYMENT.md).

## Stage 9 — Portfolio Presentation

Polish the README, architecture diagrams, screenshots, demo instructions, API documentation, and deployment experience so recruiters can evaluate the system quickly.

## Stage 10 — Performance Evaluations

Implemented the employee, manager, and project tracks, including fiscal
windows, legacy cycle controls, role-specific reviewers, and audited draft
discard. See the linked workflow for exact scope and access.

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
