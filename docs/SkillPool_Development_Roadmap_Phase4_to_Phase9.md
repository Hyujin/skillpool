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

- Assigned reviewers assess quarterly and annual employee reviews. The responsible Project Manager reviews post-project employee contributions.
- Reviewers score applicable criteria, record written feedback, and retain finalized reviews in the employee's evaluation history.
- Employees can view their own finalized reviews. Drafts and access to other employees' reviews are restricted by role and review permissions.

### Project Performance Evaluation

- Project Managers author overall project evaluations for eligible periods or after completion. The assigned Area Head of Delivery reviews the project assessment.
- The workflow records the assessment and its history. Finalized evaluations remain available according to their permissions.

Individual reviews and project evaluations have separate scores and historical records. Neither score automatically determines or substitutes for the other.

See [Stage 10 performance evaluations](PERFORMANCE_EVALUATIONS.md) for the
workflow, reviewer authorities, manager reviews, fiscal and legacy periods, and
scoring rules.

## Stage 11 — HR Foundation & Employee Lifecycle

**Approved and closed for local development on December 25, 2026.** The product owner accepted the authorized lifecycle work through migration 033 and the consolidated experience across workspaces. See the [final matrix](STAGE11_UX_ACCEPTANCE.md), [implementation record](STAGE11_HR_IMPLEMENTATION_PLAN.md) and [authoritative design system](DESIGN_SYSTEM.md). This decision covers local development only.

## Stages 12–14 — Future HR scope

HR operations and employee services, compensation and payroll readiness, and strategic workforce intelligence remain roadmap proposals. The [HR Workspace roadmap](HR_WORKSPACE_ROADMAP.md) records their original scope and dependencies. Stage 12 has not started.

## Future Roadmap Items

- **SkillPull ATS integration.** A separate integration with the SkillPull applicant tracking system to support recruitment and hiring handoffs.
- **Full payroll and advanced HR capabilities.** Payroll processing, statutory
  calculations, payslips, banking/accounting integrations, advanced learning
  management and advanced AI-assisted HR recommendations are deferred beyond
  Stages 11–14.
