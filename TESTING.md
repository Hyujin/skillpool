# Automated tests

## Backend: Employee and Manager APIs

From `backend`, use the configured Python environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest tests/test_manager.py -q
```

Use a fresh disposable PostgreSQL instance on a separate loopback port.
The shared fixtures require database `teyvatcore_test` and environment settings (`POSTGRES_PASSWORD`,
`JWT_SECRET_KEY`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`). They create
missing tables in the test database and roll back each test's data. File tests
use temporary upload storage. Do not point tests at the development database.

For CI-equivalent verification, start with an empty `teyvatcore_test` database.
Set `TEST_POSTGRES_PORT` and `SKILLPOOL_POSTGRES_PORT` to the disposable
service's port and set `SKILLPOOL_POSTGRES_DATABASE=teyvatcore_test`. Run
`python -m tests.bootstrap_database` once before pytest. The bootstrap creates
the current ORM baseline, which already includes migration 001, then applies
the remaining numbered migrations in order. It refuses a nonempty database.

For the version migration and independent-process tests, use a new disposable
PostgreSQL 17 server on a separate port, with a `teyvatcore_test` database. Set
`TEST_POSTGRES_PORT` to that port and `POSTGRES_PASSWORD` to its test password.
The default port remains 5433 for existing CI configuration. Existing test
databases also need the version migration; prefer a fresh disposable instance
when validating this change rather than modifying an existing local database.

Opt in to the migration and independent-process tests with
`TEST_DISPOSABLE_POSTGRES=1`. They refuse the normal ports 5432/5433 and require
loopback access. These tests commit uniquely named records and create a unique
`teyvatcore_migration_<random>` database on that disposable server. They never
drop or reset a database. Reclaim their data by stopping the disposable container.

Example, from `backend` after provisioning a fresh disposable server on 55439:

```powershell
$env:TEST_POSTGRES_PORT = '55439'
$env:SKILLPOOL_POSTGRES_PORT = $env:TEST_POSTGRES_PORT
$env:SKILLPOOL_POSTGRES_DATABASE = 'teyvatcore_test'
$env:POSTGRES_PASSWORD = '<disposable-server-password>'
$env:TEST_DISPOSABLE_POSTGRES = '1'
.\.venv\Scripts\python.exe -m tests.bootstrap_database
.\.venv\Scripts\python.exe -m pytest -q
```

`test_manager_concurrency.py` tests the actual SQL migration against the prior
schema and uses two independent API worker processes/connections to race a
versioned update. Exactly one request must succeed; the other must return 409.
These two tests are skipped without the explicit disposable-server opt-in.

`backend/tests/test_manager.py` covers:

- Unauthenticated/invalid-token access, employee and HR denial, inactive accounts,
  supported manager/admin role spelling, and retained employee self-service access.
- Owned-project listing, creation, replacement, and isolation from other managers,
  admins, and employee-created project history.
- Project dates, required text, field lengths, status, work arrangement/location,
  catalog skill IDs and duplicates, priorities, proficiency, role seniority,
  headcount, and milestone dates/importance.
- Invalid updates preserving the saved brief, commit failures rolling back both
  project and brief changes, and no automatic staffing assignment on creation.
- Missing/invalid project identifiers, listing order, minimal draft defaults,
  same-day milestones, and CORS support for authenticated PUT requests.

## Frontend: Manager workflows and role routing

From `frontend`:

```powershell
npm ci
npm test
npm run test:watch
npm run test:ci
npm run lint
npm run build
```

Vitest and React Testing Library run against jsdom. Manager component tests mock
the API boundary; route tests mock dashboard content while exercising the actual
login/session and route-selection logic. These tests do not need a running API,
a database, or demo account credentials.

- `src/pages/ManagerDashboard.test.tsx`: loading, summaries, empty states, search
  and status filters, full project creation, editing/removing requirements,
  cancellation, validation errors and retry, initial-load recovery, disabled
  controls during save, required-field validation, and sign-out.
  It also covers update versions, conflict draft preservation, confirmed reload,
  failed reloads, no automatic retries, and late save/reload responses.
- `src/App.manager.test.tsx`: Manager route access, restored manager/admin
  sessions, employee redirection, expired-session cleanup, and login routing for
  both employees and managers.

These commands cover frontend component and integration tests. The browser
tests below exercise responsive layouts or isolated real HTTP workflows.
On an existing Windows checkout, if ESLint reports `EPERM` for a local
`.pytest_cache`, use `npm run lint -- --ignore-pattern .pytest_cache`.

### Live Stage 7 analytics acceptance

Use a fresh disposable loopback PostgreSQL instance with an empty
`teyvatcore_test` database on a port other than 5432 or 5433. Initialize it
with `python -m tests.bootstrap_database`. The Stage 7 fixture initializes
the vacation-leave reference row it needs. Configure the API's
`SKILLPOOL_POSTGRES_*` connection settings, `POSTGRES_PASSWORD`, and test JWT
settings. Set `TEST_DISPOSABLE_POSTGRES=1` and a randomly generated
`SKILLPOOL_ACCEPTANCE_PASSWORD`, then run `python -m tests.stage7_browser_seed`
from `backend`. The seed requires an empty employee table.

Start FastAPI and a built frontend preview on separate unused loopback ports.
Set `SKILLPOOL_ACCEPTANCE_API` and `SKILLPOOL_ACCEPTANCE_UI` to those origins.
From `frontend`, run `node --test scripts/stage7-live.test.mjs`. Set
`SCREENSHOT_BROWSER_CHANNEL=msedge` to use Edge. Playwright forwards the
frontend's fixed API origin to the isolated live server. Login, data, and
authorization responses all come from FastAPI and PostgreSQL.

### Live Stage 10 performance acceptance

Use the same full test bootstrap on a separate empty disposable database and run
`python -m tests.stage10_browser_seed` instead of the Stage 7 seed, then run
`node --test scripts/stage10-live.test.mjs` from `frontend`. This exercises
employee, manager, and project evaluations with separate accounts and a live API.
Run `python -m pytest tests/test_performance.py -q` for authorization, scoring,
and transitions. Enable the disposable PostgreSQL opt-in for the migration and
two-connection concurrency tests.

### Live Batch 1 account administration acceptance

Use a fresh disposable PostgreSQL instance and apply the full CI bootstrap.
Configure the local development bootstrap as described in
[Account administration](docs/ACCOUNT_ADMINISTRATION.md). Set its email to
`batch1-admin@example.com` and use the generated
`SKILLPOOL_ACCEPTANCE_PASSWORD` for bootstrap. Run the bootstrap command against
`teyvatcore_test`. Start FastAPI and the Vite preview on separate loopback ports,
export `SKILLPOOL_ACCEPTANCE_API` and `SKILLPOOL_ACCEPTANCE_UI`, and run
`node --test scripts/batch1-live.test.mjs` from `frontend`.
Use `TEST_DISPOSABLE_POSTGRES=1` on the isolated port for bootstrap, import,
activation concurrency and migration tests.

## GitHub Actions

Both workflows run on pushes and pull requests targeting `main`:

- `.github/workflows/backend-tests.yml` starts PostgreSQL 17 and runs the entire
  pytest suite, including Employee and Manager tests discovered by filename.
- `.github/workflows/frontend-tests.yml` installs the locked dependencies, runs
  ESLint, frontend tests, and the TypeScript/production build.

Both upload JUnit XML reports as `backend-test-results` or
`frontend-test-results` artifacts even when tests fail. Reports are ignored by
Git. New backend `test_*.py` files and frontend `src/**/*.test.ts(x)` files are
discovered automatically; no per-module CI command is needed.
