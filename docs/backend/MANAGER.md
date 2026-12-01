# Manager workspace

The initial manager workspace at `/manager` supports owner-scoped project briefs,
skill requirements, staffing headcounts, work arrangement, and important periods.
Managers retain their employee dashboard at `/dashboard`.

## Local setup

From `backend`, with the existing environment configured, run:

```powershell
.\.venv\Scripts\python.exe init_db.py
```

On an empty database this creates the mapped application tables, including
normalized project requirements. It does not upgrade existing tables. Existing
installations must apply migrations 001 (if needed) and 002 before deploying the
synchronizing backend. Do not run init_db.py as a migration substitute.

Use an account whose existing `employees.role` is `manager` or `admin`
(case-insensitive). Registration continues to create employee accounts only.
Role changes must be made through trusted database administration; no account
is promoted automatically. Sign in with that account to land on `/manager`.

## API

- `GET /manager/projects`: list the authenticated manager's project briefs.
- `POST /manager/projects`: create a project and planning brief atomically.
- `PUT /manager/projects/{id}`: update an owned project brief; omitted requirement collections are preserved.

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

All routes require an active Project Manager account. Other managers' projects
return 404 on update and are absent from listings. Systems Administrator
access alone does not grant access to manager routes. Saving a brief creates
no employee assignment.
Use Completed or Cancelled status to close a brief; deletion is not exposed.

This version uses the existing single role field. Managers can use all employee
self-service APIs, but normalized multiple role memberships are future work.
Staffing figures describe requested headcount, not actual assigned capacity.
Employee search, assignment/invitation workflows, matching scores, PPR, and leave
approvals are not included in this first iteration.

## Synchronized requirements

Manager brief JSON is authoritative for editable planning values. Project core
columns remain authoritative for identity, dates, creator, and version. The
normalized requirements and extended project columns are projections, written
in the same transaction as the brief and version. GET remains read-only and
uses core columns plus JSON, preserving its response contract and array order.

PUT preserves omitted `skills`, `staffing`, and `critical_periods`; an explicit
empty array removes that collection. Preserved milestones are revalidated
against changed project dates. Duplicate role names or milestone labels, and
ambiguous replacements, return 422 with no persisted changes. Skill IDs are
unique. Existing requirement IDs and normalized-only minimum experience/notes
are preserved for unchanged natural keys and a single unambiguous positional
rename. Multiple simultaneous renames require separate saves. Explicit removal
of a requirement also removes its metadata; consider this before clearing a
collection. No employee assignments, allocations, availability, or invitations
are changed by project planning saves.

Mapping: Draft/Planning -> INCOMING, Active -> ACTIVE, Completed -> COMPLETED,
Cancelled -> CANCELLED. Work arrangements are uppercase. Skill mandatory maps
to MANDATORY (legacy REQUIRED is recognized through the authoritative JSON),
secondary to PREFERRED. Seniority maps to JUNIOR/MID/SENIOR/LEAD or NULL for Any.
Period importance maps to IMPORTANT/CRITICAL. A compatible existing office FK
is retained when its city matches the location text case-insensitively; otherwise
it is cleared. Free text never selects or creates an office. Creator remains
the authorization owner; manager_id projects that ownership.

The atomic version claim occurs before any child writes and holds the project
row lock until commit. All future normalized-requirement writers must use the
same project-version protocol. A failed synchronization restores core columns,
all children, JSON, and version. Read endpoints do not repair legacy records;
missing briefs remain excluded. An explicit user save synchronizes its project,
but no bulk legacy reconciliation runs at startup or in migrations. Missing JSON
collections with existing normalized rows require explicit resolution instead
of silent clearing.

## Migration 002 rollout

`migrations/002_manager_requirement_projections.sql` adds missing office/project
projection schema and requirement tables, and widens staffing role names and
milestone labels to at least 150 characters. It preserves populated tables,
IDs, metadata, versions, and brief JSON. It inserts no requirement data and
performs no legacy JSON backfill. It is transactional, repeatable, and uses a
five-second lock timeout. Unexpected column types/missing required columns or
relationships fail and roll back instead of coercing data. Existing arbitrary
custom schemas still require an explicit schema review before migration.

1. Pause Manager/application writes and verify the exact target with
   `SELECT current_database()`. Inventory existing schema and legacy drift.
2. Create and verify a full pg_dump backup outside the repository. Rehearse its
   restore and migration on an isolated PostgreSQL 17 server first.
3. Apply 001 only if version is absent; never rerun 001 on a migrated database.
4. With an explicit development target and ON_ERROR_STOP, apply 002:

   ```text
   psql -h 127.0.0.1 -p 5433 -U portal_user -d teyvatcore -v ON_ERROR_STOP=1 -f migrations/002_manager_requirement_projections.sql
   ```

5. Verify column widths, constraints, original row counts/contents, versions,
   and unchanged JSON, then deploy the backend and perform read-only checks.
   If a compatibility problem appears, stop writes and investigate; do not
   reset the database or run an automatic reconciliation.

Neither existing local database is migrated by the implementation/test work.
Use only a fresh disposable PostgreSQL instance for verification. From backend,
set POSTGRES_PASSWORD to that container's password, TEST_POSTGRES_PORT to its
separate loopback port, TEST_DISPOSABLE_POSTGRES=1 and SEED_VERIFICATION_FRESH=1;
then run `python -B -m pytest -q -p no:cacheprovider`. These opt-in tests create
new uniquely named databases inside that disposable instance. Never use ports
5432/5433 for disposable tests or run the suite against development.
Project briefs accept an optional `budget` at project and staffing-role level
with a decimal `amount`, PHP `currency`, and `unit` of `monthly` or `total`.
Roles can also record `salary_grades` with optional minimum, maximum, and
preferred levels from 8 through 15. These are planning fields stored in the
existing brief. Older clients may omit them on update, and sending null
explicitly clears them. Recommendations continue to use the existing matching
criteria.
