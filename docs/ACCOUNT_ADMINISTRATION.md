# Account administration

An active Systems Administrator lands in **Administration** after signing in and can switch to their Employee Workspace. Manager Workspace and manager APIs require the separately assigned Project Manager role.
The account list supports name/email search and paging. It distinguishes
pending activation, active, and inactive accounts. The application supports
employee, manager, administrator, and HR provisioning. HR accounts land in a
limited workspace shell and retain employee self-service. The HR role itself
grants no personnel-data access or approval authority. See
[HR role enablement](HR_ROLE_ENABLEMENT.md).

There is no self-registration route. The account endpoints use the current
active administrator role from PostgreSQL. Creating another administrator
requires manual provisioning with an explicit **Grant administrator access**
confirmation. Bulk import supports employee and manager roles.

## Local administrator initialization

Initialize a fresh database with the ORM baseline and the applicable ordered
migrations through 016 using the [installation sequence](../README.md#database-provisioning).
Account activation migration 013 depends on the
`employees` table and adds only `account_activations`. It creates no
accounts and changes no existing credentials. Migration 003 remains optional
for memory-mode installations. For a local upgrade, use the reviewed backup
and versioned SQL procedure with explicit database authorization.

For an explicitly authorized local initialization, configure the intended
loopback database and set these process variables:

- `SKILLPOOL_ENVIRONMENT=development`
- `SKILLPOOL_BOOTSTRAP_ADMIN=1`
- `SKILLPOOL_BOOTSTRAP_ADMIN_NAME` and `SKILLPOOL_BOOTSTRAP_ADMIN_EMAIL`
- `SKILLPOOL_BOOTSTRAP_ADMIN_PASSWORD` from a private source, 12–128 characters

From `backend`, run `python -m app.modules.auth.bootstrap --expect-database NAME`
after schema initialization and before starting the local application. This
explicit initialization step refuses other environments, a non-loopback
target, a mismatched database, and missing schema. Repeated runs preserve the
existing active administrator's password and role. A conflicting identity
stops initialization. Unset the bootstrap flag and password afterward.
The protected `teyvatcore` database also requires the exact, separately
authorized setting `SKILLPOOL_BOOTSTRAP_PROTECTED_DATABASE=teyvatcore`.
Ordinary FastAPI startup performs no initialization, migration, or seeding.

## Manual account creation and activation

Enter the name, work email, role, and whether the account should be enabled
after activation. Names are trimmed and email uniqueness is case-insensitive
across provisioning operations. An account starts pending with no usable
password. Backend email validation accepts internationalized mailbox
addresses consistently for provisioning, import, and sign-in.
Share its individual code privately with the intended recipient.
They open **Activate your account** from sign-in, paste the code, and choose a
12–128 character password. The code expires in 48 hours. PostgreSQL stores
only its digest and consumes it atomically with the password update.
If the code is lost or expired, use **Renew code** on the pending account.
Renewing invalidates the previous code. An account created as inactive stays
inactive after the user sets a password.

SkillPool sends no email. Transfer only an individual recipient's code over
an authorized private channel. Treat the downloaded activation report as
credentials, restrict access, and delete it after distribution.

## Bulk import

Download the CSV template, or save the same columns as a single-sheet XLSX:

| Column | Requirement |
|---|---|
| `full_name` | Required. Nonempty after trimming, up to 150 characters. |
| `email` | Required. Valid work email, up to 255 characters. |
| `role` | Optional. Defaults to `employee`. Accepts `employee` or `manager`. |
| `is_active` | Optional. Defaults to `true`. Use `true` or `false`. This controls sign-in after activation. |

Use plain values and keep passwords out of the file. Imports accept UTF-8 CSV
or a single XLSX worksheet, up to 1,000 data rows and 2 MiB. Formula-like values,
spreadsheet formulas, macro entries, external workbook links and unsafe
archive paths are rejected. Exported error reports escape formula-like cells.

Preview displays row outcomes and counts without writing. Confirming seals
the exact file, format, administrator, import policy, and canonical rows
approved in preview for 15 minutes. The server revalidates against current
data and can skip newly ineligible rows. Adding a previously rejected row
requires a new preview. Conflicts are preserved and database failures roll
back the batch. Concurrent
inserts and retries use database email uniqueness. Download the error report
and the separate activation report from the results.
When changing approval eligibility or canonical validation, update the import
policy version so outstanding previews must be regenerated.

## Synthetic development data

With local development mode enabled, an administrator can generate a CSV of
100, 250, or 500 fictional accounts. Generation performs no database writes.
The reserved example domain and display-name marker identify synthetic
records. Upload the file to preview, then explicitly confirm. On import,
supported fictional job titles, seniority, hire dates, work arrangements,
availability, and recorded skill experience are added. Empty skill catalogs
receive a small reference set. Generation creates no certifications or
assignments. Each account still requires its own activation.

## API

- `GET /administration/accounts?q=&after=&limit=` lists accounts without hashes or codes.
- Use `page` in place of `after` for numbered pages. The response includes the
  actual page and the total matching accounts. The workspace defaults to 10
  accounts per page, with 25 and 50 also available.
- `POST /administration/accounts` creates a pending account and returns its initial activation code.
- `POST /administration/accounts/{id}/activation` renews a pending code.
- `GET /administration/accounts/import/template` and `GET /administration/accounts/synthetic?count=` download CSV files.
- `POST /administration/accounts/import/preview?format=csv|xlsx` accepts raw file bytes.
- `POST /administration/accounts/import/confirm?format=csv|xlsx` accepts the same bytes and an `X-Import-Confirmation` header.
- `POST /auth/activate` accepts `token` and `password`; it cannot create an account or select a role.
- The identity API returns `detail.code=ACCOUNT_INACTIVE` for inactive accounts. The browser clears this session while preserving ordinary permission failures. A transient restore failure shows a retry action and preserves the token.
- If the browser blocks session storage, a successfully authenticated session can continue in memory until reload or logout.
