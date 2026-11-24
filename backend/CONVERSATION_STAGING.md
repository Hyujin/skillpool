# PostgreSQL conversation storage staging runbook

Memory is the default. Use this procedure for one isolated staging deployment with fictional workforce data. Confirm the target host, database, and role before running any migration or cleanup command.

## Activate

1. Provision the normal SkillPool staging schema and an approved backup. Keep staging routing off while applying migration 003. Run once as the migration role with explicit connection arguments and password supplied by the approved credential mechanism.

   ```text
   psql -h <staging-host> -p <staging-port> -U <migration-role> -d <staging-db> -v ON_ERROR_STOP=1 -f backend/migrations/003_analyst_conversation_store.sql
   ```

2. Confirm the three relations exist in `public`. If the runtime role is separate from the migration role, have the DBA grant the following privileges. The runtime role needs its existing SkillPool permissions as well.

   ```sql
   GRANT USAGE ON SCHEMA public TO skillpool_staging_api;
   GRANT SELECT, INSERT, UPDATE, DELETE ON public.analyst_segments, public.analyst_operation_receipts TO skillpool_staging_api;
   GRANT SELECT, INSERT, DELETE ON public.analyst_turns TO skillpool_staging_api;

   GRANT USAGE ON SCHEMA public TO skillpool_staging_cleanup;
   GRANT SELECT, DELETE ON public.analyst_segments TO skillpool_staging_cleanup;
   ```

   The cleanup role needs database CONNECT, as does the runtime role. The migration's foreign keys cascade expiry to the segment's turns and operation receipts. A successor's predecessor identifier is historical provenance, so deleting a predecessor preserves the successor.

3. Set the staging database connection in the deployment environment using `SKILLPOOL_POSTGRES_HOST`, `SKILLPOOL_POSTGRES_PORT`, `SKILLPOOL_POSTGRES_DATABASE`, `SKILLPOOL_POSTGRES_USER`, and the existing secret `POSTGRES_PASSWORD`. Set `SKILLPOOL_CONVERSATION_STORE=postgres` explicitly and identically for all API workers. From the `backend` directory, confirm connectivity, actual database identity, schema visibility, and table privileges through the app's configured runtime engine.

   ```text
   python -m app.modules.manager.conversation_maintenance check --expect-database <staging-db>
   python -m uvicorn app.main:app --workers 2 --log-config conversation-logging.json
   ```

4. Verify with fictional manager accounts and projects using current recommendation fingerprints. Send a question, save its client turn ID and response in the smoke test, and restart its worker. Send a follow-up through the other worker and confirm the historical subject is retained. Repost the original request and confirm the response and IDs match. Fill a segment to 20 turns, verify the next turn returns `410 conversation_limit_reached`, then explicitly continue the same draft and confirm that retry returns the same successor. Check cross-owner denial, revoked access, and `409` for changed evidence. Exercise the storage failure drill only in a disposable replica. The analyst should surface a recoverable failure and the UI should retain the draft. The disposable automation for these checks is `backend/tests/test_conversation_multiworker.py` with `TEST_DISPOSABLE_POSTGRES=1`; optionally set `M3_LIVE_GEMMA=1`.

## Independent expiry job

Schedule one cleanup command every minute using the staging scheduler, outside the API processes. The job uses its own service environment with `SKILLPOOL_CONVERSATION_STORE=postgres`, the same staging database settings, and the cleanup credentials. It refuses a database-name mismatch or memory mode. Example cron entry, assuming the scheduler supplies the environment and captures standard output and error:

```cron
* * * * * cd /srv/skillpool/backend && timeout 45s /srv/skillpool/backend/.venv/bin/python -m app.modules.manager.conversation_maintenance cleanup --expect-database skillpool_staging
```

On Windows Task Scheduler, run the virtual environment's `python.exe` from `backend`, with arguments `-m app.modules.manager.conversation_maintenance cleanup --expect-database skillpool_staging`. Run with the service account's staging environment, repeat every minute, disallow concurrent instances, limit execution time, and capture stdout/stderr and the exit code. Run one manual invocation through the same service account before enabling the schedule.

Each invocation processes at most 32 expired segments with database-time lease checks and `FOR UPDATE SKIP LOCKED`. Live leases, unexpired five-minute sealed continuation receipts, and live successors remain usable. HTTP requests also retain opportunistic cleanup. A single batch can leave a backlog after downtime; successive runs drain it. The job exits 2 for configuration or privilege refusal and 1 for storage failure.

## Metrics and logging

Use `conversation-logging.json` for staging Uvicorn and send the JSON records to the staging log collector. Configure the collector to count by event, operation, and outcome, and record the duration and deletion fields as numeric samples.

| Event or field | Interpretation |
| --- | --- |
| `conversation_store_operation` with `operation`, `outcome`, `duration_ms` | Reservation, commit, and cleanup timings and outcomes. Use p50 and p95 for latency. |
| `conversation_lease_contended`, `conversation_lease_reclaimed`, `conversation_lease_fenced` | Active-lease contention, expired-lease takeover, and stale write rejection. |
| `conversation_expired` | An expired or missing conversation was requested. |
| `receipt_hit` | The store resolved a retry receipt. The route still checks authorization and freshness before delivering it. |
| `conversation_store_error` with `reason`, `sqlstate` | Database error or pool timeout. Observe alongside operation failures. |
| `cleanup` with `segments_deleted` and job exit status | Segment count deleted in the batch, including cascading deletion of child rows. |

These events carry no manager or employee IDs, questions, response receipts, prompts, or model outputs. Review staging alerting for repeated storage failures, sustained lease contention, missing cleanup runs, and repeated full batches.

## Roll back

1. Pause new analyst traffic and gracefully drain all PostgreSQL-mode API workers. Confirm every old worker is stopped. If a worker had to be terminated, allow its outstanding lease to expire before reopening traffic. The DBA can check the count with `SELECT count(*) FROM public.analyst_segments WHERE lease_until > clock_timestamp();`. An aborted inference can leave a lease for up to five minutes.
2. Set all API workers to `SKILLPOOL_CONVERSATION_STORE=memory` and restart them before resuming traffic. Confirm a new conversation works. An existing durable conversation ID expires from the API's perspective. A manager can choose **Start fresh** and resend the preserved draft from the open workspace.
3. Leave migration 003 installed and leave the cleanup job explicitly configured for PostgreSQL until durable rows have expired and drained. Avoid overlapping API workers configured with different store modes. A PostgreSQL error does not cause dual writes or automatic fallback.

Before a limited real-user pilot, validate the production-like role grants, backup retention for rendered retry receipts, cleanup scheduling and alerts, and the drain procedure in the actual staging environment. Database backup retention is independent of the application TTL.
