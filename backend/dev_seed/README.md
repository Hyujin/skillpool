# Extended fictional employee dataset

Implementation and verification only. **The development database has not been
populated by this task. Obtain explicit approval before executing the development
command below.** Neither the seeder nor its tests contact existing databases on
port 5433 during disposable verification.

## Run contract and safety

Run from `backend` using the existing Python environment. No additional packages
are required. The seeder requires explicit host, port, database, user, `--apply`,
and an exact `--confirm-database` match. Passwords come only from environment
variables; no password is printed or written to source files.

- `TEYVATCORE_SEED_DB_PASSWORD`: database authentication password.
- `TEYVATCORE_DEMO_PASSWORD`: 12–128 character demonstration login password,
  different from the database password. All fictional accounts use it, with
  independent Argon2id salts. Do not use real account passwords.

Only loopback `127.0.0.1` targets are accepted. Verification database names must
be `teyvatcore_seed_verification` or that name plus `_` and a 32-character lowercase
hex identifier, on a port other than 5432/5433. `teyvatcore` additionally requires
`--allow-development` and port 5433. **`teyvatcore_test` is always rejected by the
seeder**, including when `--allow-development` is set. Production/other names and
non-loopback hosts are refused. Do not forward production PostgreSQL into these
allowed local endpoints.

The connected database name and PostgreSQL major version 17 are checked before
data writes. All required tables and audited columns must already exist,
including `projects.version` and its constraint. There is no automatic schema
creation, migration, sequence reset, UPDATE, DELETE, TRUNCATE, or database reset.

One SERIALIZABLE transaction contains the seed, validation, and commit. A
transaction-scoped advisory lock prevents two copies of this namespace running
at once. Any collision, invalid row, schema mismatch, SQL error, or failed
validation rolls back the transaction. PostgreSQL may consume sequence values
on a failed insertion; that is normal and the seeder never resets those values.

## Namespace and reruns

Dataset version: `teyvatcore-demo-v1`.

- Emails: `demo.employee001@example.com` through `demo.employee100@example.com`.
- Employee numbers: `DEMO-001` through `DEMO-100`.
- Names and project descriptions visibly carry `[DEMO:v1]`; project names use
  that prefix. Certification IDs use `DEMO-V1-CERT-...`.
- Existing offices, roles, salary grades, skills, departments, titles, and leave
  types are reused by their natural keys. Existing catalog values are preserved.
- The complete reserved identity namespace must be absent or consistent with
  the completed dataset. Partial/colliding namespaces are refused.
- Existing demo rows are compared against managed fields. The password must
  verify before existing accounts can be reused. Conflicting manual edits cause
  rollback rather than replacement. This is an immutable fixture, not a data
  repair or ongoing synchronization tool.
- A successful rerun inserts zero rows, changes zero rows, and does not advance
  sequences. It reports inserted/reused counts separately for each table.
- Non-demo records are neither adopted nor modified. No file metadata is created.

Generate a new reviewed dataset version for future scenarios rather than editing
the fixed reference date and overwriting existing demo data.

## Dataset

The fixed reference date is **November 17, 2026**, in UTC+08:00. Pure generation
uses fixed random seeds. Names, dates, relationships, and values are deterministic;
password salts and returned database IDs intentionally are not.

| Data | Verified demo rows |
| --- | ---: |
| Employees, profiles, employment, availability | 100 each |
| Role memberships | 112 |
| Employee skills | 500 (five per person) |
| Fictional certifications | 50 |
| Projects | 112: 12 manager-owned plus 100 individual historical projects |
| Manager briefs | 12 |
| Assignments | 170: 70 current plus 100 historical |
| Project skill requirements | 36 |
| Project staffing requirements | 53 |
| Critical periods | 24 |
| Leave balances | 300, only VL/SL/EL for 2026 |
| Leave requests | 60 |
| Approval-history entries | 80 |
| Attendance | 2,000 |

Verified on a fresh PostgreSQL 17.11 container on loopback port 55440. Both CLI
runs targeted only `teyvatcore_seed_verification`; the second run inserted zero
rows and reported every requested record as reused. Integration tests separately
confirmed byte-for-byte row equality, unchanged sequence values on rerun, and
preservation of existing non-demo records/catalog rows. Final full disposable
backend run: **322 passed, 0 failed, 1 skipped** (Windows symlink privilege).
This includes all **50 seeder tests passing**, plus the optional migration and
independent-process Manager concurrency tests. The disposable container was
removed after verification. Neither existing database on port 5433 was accessed.

Locations are Taguig 50, Cebu 30, Davao 20. Roles are employee 88, manager 8,
HR 3, admin 1. Employment statuses are ACTIVE 88, ON_LEAVE 6, SUSPENDED 2,
SEPARATED 4. Suspended and separated logins are disabled. All accounts also have
the EMPLOYEE membership; privileged accounts receive their corresponding role.
The legacy lowercase `employees.role` remains authoritative for current APIs.

Job families: backend 24, frontend 18, QA 14, platform 10, data 10, business
analysis 8, design 6, delivery management 6, HR 3, and systems administration 1.
The reporting hierarchy is acyclic and includes a top-level manager with no
manager. Eight manager accounts own the 12 delivery projects. Returned database
IDs are used everywhere; existing catalog/employee/project IDs are never assumed.

Capacity means **remaining available capacity**: 45 fully allocated people at 0%,
25 partially allocated at 50%, 18 bench at 100%, and 12 unavailable at 0%.
Unavailable employees have no current assignments. Historical assignments fall
between hire and separation dates. No PPR ratings or compensation are invented.

Annual demonstration entitlements are VL 10–15 days, SL 8–15, EL 2–5. Opening
balances hold those annual amounts; earned and adjusted amounts are zero.
Only approved paid leave consumes balances. Four LWOP requests have no LWOP
balance rows. These are simulation values, not company policy. Existing reference
catalog flags such as `leave_types.is_paid` are not modified. VL/SL/EL must be
paid and LWOP must be unpaid. If a legacy catalog flags LWOP as paid, the seeder
refuses and rolls back; that pre-existing inconsistency needs a separately
approved correction. The verification fixture inserts correct flags only into
its newly created disposable databases.

Thirty requests are approved, 12 await their manager, eight await HR, eight are
rejected, and two canceled. Approval history follows reporting-manager endorsement
then HR approval. Rejections may occur at either stage. No one self-approves.
Approved current leave explains all six ON_LEAVE employment statuses.

Each person receives 20 attendance rows ending no later than the reference date
or separation date. For 20 people, two weekday rows are replaced with weekend
REST_DAY rows. November 2 is a **simulation calendar holiday**, not a declaration
of an official holiday policy. Approved working-day leave is ON_LEAVE, never
PRESENT. Suspended employees have no PRESENT records in the simulation window;
no underlying suspension-date column exists. Valid clocks are recorded only for
PRESENT. No real personal addresses, phone numbers, credential URLs, or files
are fabricated. Issuers are realistic organizations, but every certification
title and credential ID explicitly identify a fictional demonstration record.

## Project representations

`dataset.py` is the seed specification. Its normalized project fields and
requirement rows are the canonical database projection for this fixture. The
Manager JSON brief is derived from exactly the same specification in the same
transaction, and validation checks parity before committing.

Mappings: JSON `mandatory` → SQL `MANDATORY`; `secondary` → `PREFERRED`;
`Mid-level` → `MID`; `Any` → NULL; work arrangements → uppercase; `Active` →
`ACTIVE`; `Planning` → `INCOMING`. Locations resolve through office catalog IDs.
All project versions start at 1. There are no hidden JSON-only requirements.

**Application limitation:** current Manager editing updates its JSON brief, not
the legacy normalized requirement/status columns. Runtime edits can therefore
diverge after seeding; the immutable seeder will refuse a conflicting rerun.
Application-level dual-write integration needs separate implementation. Do not
claim this seeder fixes that application limitation.

## Disposable verification

Do not use either existing database on port 5433. First check that the container
name and port are free. Provision only a new PostgreSQL 17 container, without
volumes, using `--tmpfs /var/lib/postgresql/data:rw` and a loopback mapping such
as 55440. Its `teyvatcore_test` database is used only by existing regression
fixtures in this NEW container, not by the seeder.

From `backend`, after verifying the container identity and fresh database:

```powershell
$env:TEST_POSTGRES_PORT = '55440'
$env:POSTGRES_PASSWORD = '<password-of-new-disposable-server>'
$env:TEST_DISPOSABLE_POSTGRES = '1'
$env:SEED_VERIFICATION_FRESH = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
.\.venv\Scripts\python.exe -B -m pytest tests/test_dev_seed.py -q -s -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
```

The integration fixture creates only uniquely named NEW
`teyvatcore_seed_verification_<hex>` databases on that disposable server. It checks
that each is empty, creates core model tables, and applies
`verification_schema.sql` only there. That SQL file is a static test fixture for
the previously audited extended schema, not an application migration and not a
seeder runtime dependency. It contains no real employee records. The tests leave
new databases in the container; stop only that container to reclaim them. No
existing database is dropped or reset. Integration tests skip without the fresh
container opt-in; pure safety tests always run. GitHub Actions is unchanged.

Tests verify complete row/sequence equality across two seed runs, existing-row
preservation, returned-ID references, distributions, dates, balance math, approval
order, JSON/normalized parity, attendance/capacity consistency, collision refusal,
schema refusal, and rollback after actual inserts. Negative validation tests
temporarily corrupt rows only in disposable transactions and always roll back.

## Eventual development command — NOT executed; approval still required

Back up the intended database first, stop other writers, and run from `backend`
in a temporary shell so credentials do not remain in your normal environment:

```powershell
$env:TEYVATCORE_SEED_DB_PASSWORD = '<existing-development-database-password>'
$env:TEYVATCORE_DEMO_PASSWORD = '<choose-a-separate-strong-demo-login-password>'
.\.venv\Scripts\python.exe -B -m dev_seed.seeder --host 127.0.0.1 --port 5433 --database teyvatcore --user portal_user --apply --confirm-database teyvatcore --allow-development
```

This prints a detailed JSON report, never credentials. Use the chosen demo login
password with `demo.employee001@example.com` (manager) or another active account.
The command does not execute migrations, create application tables, or repair a
conflicting namespace. Review any refusal before taking further action.
