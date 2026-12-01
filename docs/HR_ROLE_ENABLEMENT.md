# HR role enablement

Administrators can choose **HR** in **Administration → Create account**.
The account uses the normal pending state, one-time activation code, and sign-in.
The authenticated role is read from `employees.role`. HR users land at `/hr`
and can switch to their own Employee Workspace. Planned HR areas are disabled
and labeled **Coming Soon**.

| Access | Employee | Project Manager | Systems Administrator | HR |
| --- | --- | --- | --- | --- |
| Own Employee Workspace and permitted self-service APIs | Yes | Yes | Yes | Yes |
| Owned projects and Manager Workspace | — | Yes | — | — |
| Account Administration and administrator-only PPR operations | — | — | Yes, subject to existing checks | — |
| HR Workspace shell | — | — | — | Yes |
| Personnel, leave, payroll or HR program administration | — | — | — | — |

PPR subject and reviewer rules remain independent. An HR account can use
eligible employee PPR flows but receives no reviewer or PPR administration
permission from HR. Leave tables still feed staffing and capacity. There is
no leave-management approval API or active employee leave workspace to grant
at this phase. Legacy HR memberships and leave approvals in demo fixtures
are fixture data. They do not grant runtime privileges. CSV/XLSX
provisioning remains employee/manager only. Create HR
and administrator accounts individually through Administration.

The ORM stores roles as strings without a role-enum constraint, and existing
legacy seed data already supports lowercase `hr`. No role migration is
required on the project's supported schema. Existing activation migration
013 remains required.

## Disposable test account

Use PostgreSQL on a separate loopback port with a fresh `teyvatcore_test`
or `skillpool_hr_test` database, initialized through the existing ordered
migrations. See [backend test setup](../TESTING.md). Configure the API database
settings to point at the same disposable instance. The seed refuses
`teyvatcore` and ports 5432/5433.

From `backend`, with the disposable database configuration loaded in the
process environment, run the following PowerShell commands. Use a private
directory readable only by the intended operator. The file must be outside the
repository and must not already exist.

```powershell
$env:SKILLPOOL_ENVIRONMENT = 'development'
$env:SKILLPOOL_SEED_HR = '1'
$activationFile = Join-Path $env:LOCALAPPDATA 'skillpool-hr-activation.txt'
./.venv/Scripts/python.exe -m app.modules.auth.seed_hr --expect-database teyvatcore_test --activation-file $activationFile
Remove-Item Env:SKILLPOOL_SEED_HR
```

Use **Activate your account** with the code from the private file and choose a
new password. Sign in as `hr-fixture@skillpool.example.com` on the disposable
instance and remove the private file after activation. The seed never sets a
password or prints an activation code. Reruns preserve an existing matching
fixture and its activation state. For an expired pending code, an authorized
administrator can renew it in Administration. A conflicting account is refused.

Implementation of Stage 11 business workflows requires separate approval.
See the [HR Workspace roadmap](HR_WORKSPACE_ROADMAP.md) for identity,
personnel-field ownership, approval, and privacy decisions.
