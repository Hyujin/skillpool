BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_employment_date_corrections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL,
    episode_id integer NOT NULL,
    actor_id integer NOT NULL REFERENCES employees(id),
    previous_ends_before date NOT NULL,
    corrected_ends_before date NOT NULL,
    employment_version integer NOT NULL CHECK (employment_version > 0),
    reason varchar(500) NOT NULL CHECK (btrim(reason) <> ''),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    transaction_id xid8 NOT NULL DEFAULT pg_current_xact_id(),
    CHECK (previous_ends_before <> corrected_ends_before),
    FOREIGN KEY (personnel_id, episode_id) REFERENCES hr_employment_episodes(personnel_id, id),
    UNIQUE (personnel_id, employment_version)
);
CREATE INDEX hr_employment_date_corrections_history
    ON hr_employment_date_corrections(personnel_id,id DESC);
CREATE TRIGGER hr_employment_date_corrections_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_employment_date_corrections
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

-- Check audited changes to an already closed episode. The original lifecycle
-- guard continues to process ordinary episode updates.
CREATE OR REPLACE FUNCTION hr_guard_episode_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    IF NEW.id=OLD.id AND NEW.personnel_id=OLD.personnel_id AND NEW.starts_on=OLD.starts_on
       AND NEW.classification IS NOT DISTINCT FROM OLD.classification
       AND OLD.ends_before IS NOT NULL AND NEW.ends_before IS NOT NULL
       AND NEW.ends_before IS DISTINCT FROM OLD.ends_before
       AND EXISTS (
          SELECT 1 FROM hr_employment_date_corrections c JOIN hr_personnel p ON p.id=c.personnel_id
          WHERE c.personnel_id=OLD.personnel_id AND c.episode_id=OLD.id
            AND c.employment_version=p.employment_version AND c.transaction_id=pg_current_xact_id()
            AND c.previous_ends_before=OLD.ends_before AND c.corrected_ends_before=NEW.ends_before
       ) AND NOT EXISTS (
          SELECT 1 FROM hr_employment_placements WHERE episode_id=OLD.id AND effective_on>=NEW.ends_before
       ) THEN
        RETURN NEW;
    END IF;
    IF NEW.id<>OLD.id OR NEW.personnel_id<>OLD.personnel_id OR NEW.starts_on<>OLD.starts_on
       OR NEW.classification IS DISTINCT FROM OLD.classification OR OLD.ends_before IS NOT NULL
       OR NEW.ends_before IS NULL OR EXISTS (
          SELECT 1 FROM hr_employment_placements WHERE episode_id=OLD.id AND effective_on>=NEW.ends_before
       ) THEN
        RAISE check_violation USING MESSAGE='Employment history can only be closed or corrected with an audit record';
    END IF;
    RETURN NEW;
END;
$$;

COMMIT;
