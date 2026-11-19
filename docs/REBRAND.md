# SkillPool rebrand inventory and rollout

Display name: **SkillPool**. Technical identifier and intended repository name:
`skillpool`. Description: **Workforce skills management and AI-assisted project
staffing platform**. Independent, non-commercial portfolio project.

## Active branding

Frontend headers, login, browser metadata, API title/description, package name,
workflow display names, source documentation, disposable test labels, favicon,
and screenshot gallery now use SkillPool. JWT format, secret, roles, endpoints,
and authorization rules remain compatible. Sessions use `skillpool_access_token`;
the compatibility adapter reads and removes `teyvatcore_access_token`. Logout and
failed authentication clear both keys.

## Intentionally retained internal identifiers

| Identifier | Reason |
| --- | --- |
| `teyvatcore` | Development connection, Compose database/health check, and documented migration targets. No database rename or migration was executed. |
| `teyvatcore_test` | Test guards, CI database, and disposable test setup. The existing local test database was not touched. |
| `teyvatcore_*` disposable database prefixes | Preserve audited migration, concurrency, analyst, and seed-verification safety guards. |
| Compose project `teyvatcore`, container `teyvatcore_db`, associated `postgres_data` volume identity | Changing project names can select a new volume. No deployment was recreated. |
| `teyvatcore-demo-v1`, `[DEMO:v1]`, demo emails, employee identities and project histories | Stored ownership/idempotency markers. Rewriting them could duplicate or alter existing records. |
| `TEYVATCORE_SEED_DB_PASSWORD`, `TEYVATCORE_DEMO_PASSWORD` | Existing operational seeder secret inputs remain compatible. |
| `TeyvatCore/teyvatcore-demo-v1/shared-login` | Windows Credential Manager fallback. The preferred screenshot target is `SkillPool/shared-demo-login`; no secret was copied or changed. |
| Ignored `TEYVATCORE_CONTEXT.md`, `TeyvatCore_PM_Requirements.md` | Preserve private local documents and existing exclusions. |

Pre-existing deletions of `frontend/src/assets/paimon.jpg` and `paimon1.jpg` were
preserved. The unreferenced local `frontend/src/assets/paicat.png` was not deleted
or overwritten; it is not imported by the application or included in the
production bundle. Active screens do not use themed artwork. Old ignored
screenshots and Git history remain historical artifacts; new screenshots and
the current gallery use SkillPool.

## Database rename: optional separate maintenance

A database rename is **not necessary** for the portfolio. Branding works while
internal connections retain compatibility. No database SQL is needed here.

If explicitly approved later:

1. Inventory connection strings, Compose settings, health checks, backup jobs,
   services, maintenance tools, and test guards. Keep the local test database separate.
2. Pause writers and create a complete `pg_dump` outside Git. Restore it into a
   new isolated PostgreSQL 17 server and verify schema, data, constraints,
   sequences, project versions, and brief JSON.
3. Rehearse renaming the restored copy to `skillpool`, using an administrative
   connection, and update application connections/pools. Preserve users and volumes.
4. Obtain separate approval for the real maintenance window. Verify identity,
   idle sessions, and backup validity before executing any rename. Coordinate
   configuration changes atomically; never recreate or reseed the database.
5. Validate login and read-only application flows. Keep a rollback plan that
   reverses the rename/configuration and retains the verified backup.

Do not run a migration, reconciliation, seed, or Compose project rename for branding.

## GitHub rename: approval required

Current remote: `git@github.com:Hyujin/fastapi-chatbot.git`.
Intended remote: `git@github.com:Hyujin/skillpool.git`.
Neither the repository nor local Git configuration was changed.

GitHub CLI was not found on PATH or at standard Windows installation locations.
Authentication, rename permission, repository visibility, and target-name
availability therefore remain unverified. No visibility or history change is needed.
Unauthenticated GitHub API lookups for both repository names returned HTTP 404;
this does not establish whether either name is private or available.

After explicit approval, an administrator can rename the repository in GitHub
Settings > General > Repository name, preserving visibility. Alternatively, with
an authenticated GitHub CLI and suitable repository permission:

```sh
gh auth status
gh repo view Hyujin/fastapi-chatbot --json nameWithOwner,url,visibility,viewerPermission
gh repo rename skillpool --repo Hyujin/fastapi-chatbot --yes
git remote set-url origin git@github.com:Hyujin/skillpool.git
git remote -v
gh repo view Hyujin/skillpool --json nameWithOwner,url,visibility
git ls-remote origin HEAD
```

Check target-name availability before renaming; review links, Actions, branch
protection and integrations afterward. These are future instructions, not
commands executed during the rebrand. No push or history rewrite is involved.

## Local verification results

- Full backend suite, including optional migration/concurrency/seed tests, ran
  only in a task-owned PostgreSQL 17 tmpfs container on port 55451:
  **431 passed, 0 failed, 1 skipped** (Windows symlink privilege unavailable).
- Frontend: **91 passed**; screenshot safety: **3 passed**. ESLint, TypeScript,
  Vite production build, and whitespace checks passed.
- Playwright: **114 captures, 0 failures, 0 skipped, 0 horizontal-overflow
  warnings**, at 1440px, 768px, and 390px. Login, both dashboards, Manager
  sections, creation/editing, comparison and analyst states were captured.
  Recommendation and AI screenshots use explicitly labeled fixtures. Separately,
  a bounded live read-only recommendation request returned HTTP 200 (92 near
  matches, response limited to three), and local Gemma analysis returned HTTP
  200 with validated analysis available in 23,297 ms.
- Existing demo authentication and six allowlisted live GET snapshots succeeded.
  Initial enforced read-only development verification found 28 tables and 4,059
  records. The final check found 4,060 records: critical-period row 25 belongs
  to project 6, whose version is now 4. Backend logs show two concurrent
  `PUT /manager/projects/6` requests. The agent did not issue those requests;
  its bounded live staffing verification used project 15. No reconciliation
  or reversal was attempted. Database immutability cannot be asserted in the
  presence of that concurrent client activity.
  The running API exposes the SkillPool title and both recommendation endpoints.
- Existing database identities, Git remote, credentials, and deployment
  resource names were preserved. No agent-issued requests modified development
  or existing test records. No existing
  database migrations, seeding, or reconciliation ran. Test writes and SQL
  migration tests were confined to disposable PostgreSQL.
- Unauthenticated GitHub metadata lookups returned 404 for both repository names;
  permission, visibility, and target availability remain unverified.

The checkout folder `fastapi-chatbot` is unchanged to preserve local tooling and
running process paths. Pre-existing working-tree changes, including local assets
and documentation, were preserved. Generated historical screenshot runs were
not deleted; `frontend/screenshots/index.html` points to the new SkillPool run.

## Files edited for this rebrand

This list distinguishes rebrand edits from the already-uncommitted feature work.
Some files contain both earlier changes and the new branding edits.

- `.env.example`
- `.github/workflows/backend-tests.yml`
- `.github/workflows/frontend-tests.yml`
- `.gitignore`
- `README.md`
- `REBRAND.md`
- `compose.yaml`
- `backend/app/core/database.py`
- `backend/app/core/security.py`
- `backend/app/main.py`
- `backend/app/modules/auth/router.py`
- `backend/app/modules/certifications/router.py`
- `backend/app/modules/files/cleanup.py`
- `backend/app/modules/files/router.py`
- `backend/app/modules/projects/router.py`
- `backend/app/modules/skills/router.py`
- `backend/app/shared/models.py`
- `backend/app/shared/schemas.py`
- `backend/init_db.py`
- `backend/tests/test_auth.py`
- `backend/tests/test_database.py`
- `backend/tests/test_projects.py`
- `frontend/Avatar.css`
- `frontend/README.md`
- `frontend/index.html`
- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/public/favicon.svg`
- `frontend/src/App.manager.test.tsx`
- `frontend/src/App.tsx`
- `frontend/src/appIdentity.ts`
- `frontend/src/appIdentity.test.ts`
- `frontend/src/api/authFetch.ts`
- `frontend/src/components/AvatarUpload.tsx`
- `frontend/src/components/CertificationsOverview.tsx`
- `frontend/src/components/EmployeeProfile.tsx`
- `frontend/src/components/ProjectExperienceOverview.tsx`
- `frontend/src/components/SkillsOverview.tsx`
- `frontend/src/features/manager/ManagerWorkspace.tsx`
- `frontend/src/pages/Dashboard.tsx`
- `frontend/src/pages/SkillsPage.tsx`
- `frontend/scripts/screenshots/capture.mjs`
- `frontend/scripts/screenshots/demo-login.py`
- `frontend/scripts/screenshots/README.md`
