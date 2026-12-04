BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_employment_reconciliations (
    personnel_id integer PRIMARY KEY REFERENCES hr_personnel(id),
    episode_id integer NOT NULL,
    actor_id integer NOT NULL REFERENCES employees(id),
    employment_version integer NOT NULL CHECK (employment_version > 0),
    confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (personnel_id, episode_id) REFERENCES hr_employment_episodes(personnel_id, id)
);

CREATE TRIGGER hr_employment_reconciliations_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_employment_reconciliations
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

COMMIT;
