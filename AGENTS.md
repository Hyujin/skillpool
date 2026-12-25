# SkillPool — Codex Agent Instructions

## 1. Project Overview
SkillPool is an employee skill intelligence, project staffing, and workforce recommendation application.

Prioritize correctness, maintainability, security, backward compatibility, and explainable business decisions.

## 2. Technology Stack
- Backend: Python, FastAPI, Pydantic, SQLAlchemy
- Frontend: React, TypeScript
- Database: PostgreSQL
- AI integration: Gemma
- Testing: Use the repository's existing test frameworks and commands.

Inspect configuration files to confirm framework versions, tooling, and additional dependencies. Do not assume technologies are installed.

## 3. Repository Architecture
- `backend/app/modules/manager/`: Manager functionality, project requirements, and recommendations
- `backend/app/modules/manager/recommendations.py`: Deterministic matching engine
- `backend/app/modules/manager/recommendation_repository.py`: Recommendation data retrieval
- `backend/app/modules/manager/analyst.py`: Gemma analyst integration
- `frontend/src/features/manager/`: Manager-facing features
- `frontend/src/components/`: Shared UI components

Follow existing architectural patterns and module boundaries.

## 4. Coding Conventions
- Follow existing project conventions before introducing new ones.
- Use descriptive names and appropriate type annotations.
- Keep functions focused and avoid unnecessary complexity.
- Prefer reusable logic over duplication.
- Preserve established API contracts.
- Handle validation failures and exceptional conditions explicitly.
- Do not introduce new dependencies without justification.

## 5. Matching Engine
- Eligibility, scoring, ranking, and availability calculations remain deterministic Python backend responsibilities.
- Evaluate candidates against the selected staffing role's requirements, not every project-level skill.
- Required skills affect eligibility; preferred skills influence ranking.
- Preserve established seniority, availability, and tie-breaking rules unless changes are explicitly requested.
- Do not silently alter scoring weights or eligibility policies.
- Recommendations are advisory and must not automatically create staffing assignments.

## 6. Gemma AI Integration
- Gemma provides explanations, conversational assistance, and manager preference interpretation.
- Gemma must not independently override eligibility or business rules.
- Validate AI-proposed actions using backend logic.
- Require explicit confirmation before applying consequential changes.
- Do not expose confidential compensation or unauthorized employee information to model prompts.

## 7. Database Management
- Inspect existing tables and relationships before proposing schema changes.
- Prefer existing compatible structures when appropriate.
- Preserve employee records, project histories, and foreign-key relationships.
- Never execute destructive operations, migrations, or production data changes without explicit approval.
- Use transactions and provide rollback procedures for significant data changes.

## 8. Security
- Enforce authorization and project ownership on the backend.
- Never trust frontend validation alone.
- Keep individual employee compensation separate from authorized salary-band estimates.
- Do not expose secrets, credentials, or sensitive information in logs or AI context.

## 9. Frontend Development
- Follow existing React and TypeScript patterns.
- Maintain consistency with established UI components.
- Provide actionable validation feedback.
- Prefer non-blocking warnings for advisory inconsistencies.
- Preserve accessibility and responsive behavior.

## 10. Testing
- Save verification logs under `logs/phase<number>/` for phased work and `logs/` for other runs. Keep the project root free of log files.
- Add or update tests for behavioral changes.
- Test successful paths, edge cases, and validation failures.
- Verify backward compatibility.
- Run relevant backend and frontend tests.
- Report test results accurately, including skipped or unexecuted checks.
- Never claim tests passed unless they were executed.

Before requesting commit or publication authorization for frontend changes, verify the exact candidate in a clean checkout using the Node version and lockfile in `.github/workflows/frontend-tests.yml` (currently Node 22). From `frontend`, run `npm ci`, `npm run lint`, `npm run test:ci`, then `npm run build`. Require zero lint errors and warnings. Record each command, exit status, test totals and any skips. TypeScript and Vite cannot substitute for ESLint. Inspect full job logs on failure or reproduce the workflow locally if logs are unavailable. Annotations alone can omit errors. Run affected authenticated journeys on isolated fixtures. Reuse results only when the relevant candidate and workflow inputs are unchanged.

## 11. Change Management
Before modifying code:
1. Inspect the affected implementation and dependencies.
2. Identify potential regressions and data implications.
3. Choose the smallest maintainable solution.
4. Preserve unrelated files and existing user changes.

After modifying code:
1. Summarize the changes.
2. Identify affected files.
3. Report verification results.
4. Explain unresolved risks or decisions.

## 12. Documentation
Update relevant documentation when architecture, APIs, data contracts, or business rules change.

Keep this file focused on durable engineering principles. Temporary implementation tasks belong in individual Codex requests.
