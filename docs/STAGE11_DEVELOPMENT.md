# Stage 11 local development

SkillPool runs locally. There is no production deployment or production database. Use teyvatcore for normal development, manual testing and application checks. Use disposable test databases for automated fixtures requiring isolation, destructive operations, rollback or concurrency. Before writes confirm the connection endpoint, database, PostgreSQL system identifier and Docker volume. Prefer additive migrations. Fictional data may be corrected or reseeded. A full rebuild requires a verified backup and explicit confirmation of its impact.

## Verified state on 22 December 2026

The API connection resolved to 127.0.0.1 port 5433, database teyvatcore, with the PostgreSQL 17.11 instance identity verified locally. The existing teyvatcore_db container uses teyvatcore_postgres_data. The starting fingerprints matched the [verified 028 backup](STAGE11_RELEASE_GATE.md). Migrations 029 through 033 ran in sequence and matched the rehearsal fingerprints before development fixtures changed. Do not replay them.

## Local accounts

Two workforce HR accounts, stage11.author@example.com and stage11.reviewer@example.com, share department 4 scope. Either can initiate a classification request. The other must decide independently. The employee stage11.employee@example.com completed onboarding and commencement. All three signed in through Chrome and retained their sessions after refresh.

On this workstation the generated credentials are encrypted for the Windows user in the Git-ignored file backups/stage11-operators.xml. From PowerShell at the repository root, select an account and copy its password for local sign-in. Clear the clipboard afterward. Never commit the file.

~~~powershell
$accounts = Import-Clixml -LiteralPath backups/stage11-operators.xml
$account = $accounts | Where-Object UserName -eq 'stage11.author@example.com'
Set-Clipboard -Value $account.GetNetworkCredential().Password
~~~

## Historical checks on 22 December

See the [final acceptance matrix](STAGE11_UX_ACCEPTANCE.md) for current totals and the isolated implementation checks. The following figures describe the earlier fixture cleanup.

The invalid staffing50 login domain caused 50 profile serialization failures. The API now validates the stored profile before returning login or /auth/me responses. Invalid stored fields yield a private 409 with correction guidance. Malformed login input remains a 422. The 50 fixture login addresses were updated in place to example.com and the seeder detects legacy addresses before inserting. Personal contact fields and existing password hashes were left intact.

The local API verified HR intake, legal identity verification, handoff, administrator provisioning, activation, denied pre-start login, commencement, employee number issuance, self-service, self-approval denial and independent approval. HR and employee logins used passwords. Manager and administrator checks used locally signed test sessions. The manager directory allowed the manager and denied employee, HR and administrator access. PPR participant and cycle administration reads succeeded. All 162 profile checks returned 148 successes and 14 denials under existing access rules. Six accounts were inactive and eight active legacy accounts lacked qualifying evidence. No access exemptions were introduced.

Local evidence is under logs/phase35. The full backend run passed 1,194 tests with 36 skips (34 opt-in development seed cases, one local Gemma case and one Windows symlink privilege case). The focused authentication and staffing50 run passed 10 tests including the later seed contract test. Frontend tests passed 212 of 212. TypeScript and Vite passed with a chunk size warning. The earlier working-day allocation policy and absence of a database-wide allocation cap remain unchanged.
