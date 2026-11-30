BEGIN;
SET LOCAL search_path = public, pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS ppr_review_cycles (
    cycle_key text PRIMARY KEY CHECK (cycle_key ~ '^([0-9]{4}-Q[1-4]|project-[1-9][0-9]*)$'),
    is_open boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS ppr_review_cycle_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cycle_key text NOT NULL REFERENCES ppr_review_cycles(cycle_key),
    actor_id integer NOT NULL REFERENCES employees(id),
    is_open boolean NOT NULL,
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 4000),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS ppr_cycle_history ON ppr_review_cycle_events(cycle_key, id DESC);
DROP TRIGGER IF EXISTS ppr_cycle_event_immutable ON ppr_review_cycle_events;
CREATE TRIGGER ppr_cycle_event_immutable BEFORE UPDATE OR DELETE ON ppr_review_cycle_events
FOR EACH ROW EXECUTE FUNCTION ppr_reject_locked_edit();
COMMIT;
