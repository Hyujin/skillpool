# Development status and technical findings

> Historical source assessment from November 2026. For current installation,
> authorization, and release guidance, see the [README](../../README.md),
> [API reference](API_REFERENCE.md), and [deployment guide](../DEPLOYMENT.md).

## Evidence standard

This assessment used source inspection on November 19, 2026. “Implemented” means an active path was traced in source. No imports, tests, processes, HTTP requests, migrations or database reads were run. Test definitions and historical documentation establish intended coverage, while environment state and real behavior remain unverified.

## Implemented, partial and planned

- **Implemented in source:** JWT login and account lookup, employee skill and certification CRUD, self-entered experience, owned uploads/avatar, manager project editor and versioned saves, role-specific workforce ranking, capacity evidence, diagnostics, local analyst chat, hypothetical allocation and temporary refinement confirmation.
- **Partial:** Rich employee profile and HR domain are represented in SQL beyond the active profile UI. Salary-grade/budget planning metadata is supported, while the audited salary-band code is a standalone draft and grade/budget calculations are outside live ranking. Availability and leave are read by recommendations, with no active management workflow. CI covers default tests, with separate opt-in suites for extended PostgreSQL scenarios.
- **Planned:** Team composition across multiple roles, assignment/invitation workflows, workforce calendar, workforce analytics and production hardening. A dedicated HR permission/workflow is described in legacy requirements and requires implementation.
- **Runtime unknown:** Active database schema and version, availability data quality, actual CI status, supported OS/browser/storage assumptions, whether Ollama and the expected model are installed, latency, and relevance on realistic data. No current live record counts or environment values are asserted.

## Confirmed source findings

1. **Provisioning gap.** `backend/init_db.py` creates ORM metadata. `recommendation_repository.py:FACTS` also queries employee employment, availability, leave and extended assignment columns. The ORM and the two incremental manager migrations alone do not provision those dependencies. Existing schema SQL and disposable fixtures have different purposes and some different defaults. A clean database initialized through the helper alone cannot satisfy the complete recommendation query.
2. **Project response identity drift.** GET/PATCH employee history use project ID as `id`, while POST uses assignment ID. Responses all provide `project_id`; the SPA uses it for edits/deletes and rereads the list. Other clients can still misuse `id`. Several project and skills handlers return manually serialized dictionaries, limiting the contract OpenAPI can describe.
3. **Public development registration.** `register_employee` is documented as development-only but is registered unconditionally and creates active employee accounts without authorization. Login and authorization are separate and functional in source, but deployment needs an explicit enrollment policy.
4. **Local deployment coupling.** At the time of this assessment the frontend hardcoded the backend origin. The current Vite proxy and separate-origin configuration are described in the [README](../../README.md#local-development).
5. **Coverage and artifact drift.** Default CI does not enable disposable-only test gates. `SkillsPage.tsx` is unrouted, `Certifications.tsx` is empty, and `GemmaAnalysis.tsx` is a legacy presentation alongside the compatible API. Older guides can still refer to a separate Analyst tab or retired certification controls. No clear broken import was confirmed from source; import and build resolution need execution in a later authorized check.
6. **Separate role representations.** Live authorization reads `employees.role`; schema artifacts also contain normalized `app_roles` and `employee_app_roles`. Changing the normalized mapping alone does not change app access. This is a documented architectural boundary and a potential administrative mismatch.

## Risks requiring runtime checks or policy decisions

- **Security and authorization:** Public account creation and the absence of source-level login throttling deserve review before network exposure. A concurrent duplicate registration could reach a unique-constraint error after the preliminary check. SessionStorage is accessible to script on the origin. The design uses access-token expiration and current account checks, with no server logout, refresh, or explicit token revocation path. Project ownership limits manager context, while matching considers the active internal workforce rather than only direct reports. Confirm that this visibility matches business policy.
- **Data consistency:** Compare schema defaults, constraints and missing links in a disposable installation and through authorized read-only inspection of an existing instance. Employee-created experience does not collect full scheduling allocation inputs. In an extended schema, incomplete dated assignments may produce conservative scheduling gaps. That depends on the active schema and records.
- **Ops and scale:** Local files and DB metadata have separate failure modes. Plan storage durability, backup/reconciliation and cleanup. The recommendation query assembles a broad workforce snapshot and chat can recompute it around inference. Benchmark data volume, query plans, latency and fingerprint invalidation. Conversations and inference admission are per process; multiple workers require an explicit shared-state strategy.
- **Analyst quality:** Intent and skill interpretation are bounded. The backend renders factual wording, and model selection can be unavailable or unhelpful. Verify representative questions against a real shortlist and distinguish a verified blocker from an advisory warning. Client checks and structured output improve reliability but do not establish answer quality by themselves.

## Recommended next development task

Make clean-install schema provisioning reproducible before adding assignment or HR workflows. Inventory required tables and columns, define which SQL is canonical, establish an additive installation path, and test it on a separate disposable PostgreSQL instance. Smoke-test manager create/edit, deterministic recommendation and a stale-evidence request against that schema. Keep the development database and its data outside this exercise. Follow with employee project identity contract cleanup and a deployment-safe account enrollment policy.

See `TESTING.md` and the named test files for commands to use only in a separately authorized execution task. Historical test counts are not audit results.
