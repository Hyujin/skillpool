# Manager workspace

The initial manager workspace at `/manager` supports owner-scoped project briefs,
skill requirements, staffing headcounts, work arrangement, and important periods.
Managers retain their employee dashboard at `/dashboard`.

## Local setup

From `backend`, with the existing environment configured, run:

```powershell
.\.venv\Scripts\python.exe init_db.py
```

This creates the new `manager_project_briefs` table without altering existing
tables. Planning details are validated by Pydantic and stored as a JSON brief
linked to a manager-created project. This initial storage is separate from the
unintegrated HR/staffing SQL scripts; those scripts are not required here.

Use an account whose existing `employees.role` is `manager` or `admin`
(case-insensitive). Registration continues to create employee accounts only.
Role changes must be made through trusted database administration; no account
is promoted automatically. Sign in with that account to land on `/manager`.

## API

- `GET /manager/projects`: list the authenticated manager's project briefs.
- `POST /manager/projects`: create a project and planning brief atomically.
- `PUT /manager/projects/{id}`: replace a complete owned project brief.

## Versioned updates and existing installations

Manager responses include a positive integer `version`. POST does not accept a
client-supplied version; new projects start at 1. PUT requires the version read
when opening the project. A successful PUT advances it by one, including when
only brief details change. A stale version returns 409 with
`detail.code = project_version_conflict`; missing or invalid versions return 422.
Both project fields and brief details are committed with the version change in
one transaction. Employee endpoints keep their existing request/response contract.

Existing databases need `migrations/001_project_version.sql` before the updated
backend can serve project queries. `init_db.py` creates fresh tables but does not
add columns to existing tables. This migration has NOT been applied to the
development database as part of this change.

After taking and verifying a backup, pause Manager writes and apply the migration
to the intended database with an explicit connection:

```text
psql -h <host> -p <port> -U <user> -d <database> -v ON_ERROR_STOP=1 -f migrations/001_project_version.sql
```

Supply the password interactively or through your normal secret handling. The
migration adds a NOT NULL integer column with a default of 1 and a positive-value
constraint. Existing IDs, fields, relationships, and brief JSON are preserved.
It uses a five-second lock timeout and one transaction. A duplicate application
fails instead of resetting existing versions. Schedule around active traffic;
constraint validation may scan the projects table. Do not drop/recreate tables
or run this migration automatically at application startup.

Restart every API worker with the version-aware backend and deploy the matching
frontend before resuming writes. Old clients without a version must reload; old
workers must not remain available to bypass the protocol. If application rollback
is needed, retain the additive column and keep Manager writes paused until all
writers again enforce version checks.

The editor preserves a conflicted draft and offers a confirmed reload of the
latest project. It never automatically retries with a newer version. Cancel or
switching editors continues to guard unsaved changes; late saves and reloads are
ignored after their editor session has ended.

All routes require an active manager/admin account. Other managers' projects
return 404 on update and are absent from listings. Admins currently manage only
their own briefs too. No employee assignment is created when saving a brief.
Use Completed or Cancelled status to close a brief; deletion is not exposed.

This version uses the existing single role field. Managers can use all employee
self-service APIs, but normalized multiple role memberships are future work.
Staffing figures describe requested headcount, not actual assigned capacity.
Employee search, assignment/invitation workflows, matching scores, PPR, and leave
approvals are not included in this first iteration.
