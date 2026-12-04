BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_historical_corrections (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL,
    episode_id integer NOT NULL,
    actor_id integer NOT NULL REFERENCES employees(id),
    kind text NOT NULL CHECK (kind IN ('commencement','placement','separation_category')),
    original jsonb NOT NULL CHECK (jsonb_typeof(original)='object'),
    corrected jsonb NOT NULL CHECK (jsonb_typeof(corrected)='object'),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    employment_version integer NOT NULL CHECK (employment_version>0),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    transaction_id xid8 NOT NULL DEFAULT pg_current_xact_id(),
    CHECK (original<>corrected),
    UNIQUE (personnel_id, employment_version),
    FOREIGN KEY (personnel_id, episode_id) REFERENCES hr_employment_episodes(personnel_id,id)
);
CREATE INDEX hr_historical_corrections_by_episode ON hr_historical_corrections(episode_id,kind,id DESC);

CREATE TRIGGER hr_historical_corrections_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_historical_corrections
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE OR REPLACE FUNCTION hr_guard_episode_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    IF NEW.id=OLD.id AND NEW.personnel_id=OLD.personnel_id
       AND NEW.classification IS NOT DISTINCT FROM OLD.classification THEN
        IF NEW.ends_before IS NOT DISTINCT FROM OLD.ends_before AND EXISTS (
            SELECT 1 FROM hr_historical_corrections c JOIN hr_personnel p ON p.id=c.personnel_id
            WHERE c.personnel_id=OLD.personnel_id AND c.episode_id=OLD.id AND c.kind='commencement'
              AND c.employment_version=p.employment_version AND c.transaction_id=pg_current_xact_id()
              AND c.original->'episode'=to_jsonb(OLD) AND c.corrected->'episode'=to_jsonb(NEW)
        ) THEN RETURN NEW; END IF;
        IF NEW.starts_on=OLD.starts_on AND NEW.ends_before IS NOT NULL AND
           (OLD.ends_before IS NULL OR EXISTS (
               SELECT 1 FROM hr_employment_date_corrections c JOIN hr_personnel p ON p.id=c.personnel_id
               WHERE c.personnel_id=OLD.personnel_id AND c.episode_id=OLD.id
                 AND c.employment_version=p.employment_version AND c.transaction_id=pg_current_xact_id()
                 AND c.previous_ends_before=OLD.ends_before AND c.corrected_ends_before=NEW.ends_before
           )) AND NOT EXISTS (
               SELECT 1 FROM hr_employment_placements WHERE episode_id=OLD.id AND effective_on>=NEW.ends_before
           ) THEN RETURN NEW; END IF;
    END IF;
    RAISE check_violation USING MESSAGE='Employment history requires a valid lifecycle action or audited correction';
END;
$$;

CREATE FUNCTION hr_guard_audited_placement() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    IF NEW.id=OLD.id AND NEW.episode_id=OLD.episode_id AND EXISTS (
        SELECT 1 FROM hr_historical_corrections c JOIN hr_personnel p ON p.id=c.personnel_id
        WHERE c.episode_id=OLD.episode_id AND c.kind IN ('commencement','placement')
          AND c.employment_version=p.employment_version AND c.transaction_id=pg_current_xact_id()
          AND c.original->'placement'=to_jsonb(OLD) AND c.corrected->'placement'=to_jsonb(NEW)
    ) THEN RETURN NEW; END IF;
    RAISE check_violation USING MESSAGE='Placement changes require an audited correction';
END;
$$;

DROP TRIGGER hr_employment_placements_append_only ON hr_employment_placements;
CREATE TRIGGER hr_employment_placements_append_only
    BEFORE DELETE OR TRUNCATE ON hr_employment_placements
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_audited_placement_update BEFORE UPDATE ON hr_employment_placements
    FOR EACH ROW EXECUTE FUNCTION hr_guard_audited_placement();

CREATE FUNCTION hr_check_corrected_placement_chronology() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE episode hr_employment_episodes;
BEGIN
    IF NEW.kind='separation_category' THEN RETURN NULL; END IF;
    SELECT * INTO STRICT episode FROM hr_employment_episodes WHERE id=NEW.episode_id;
    IF (SELECT min(effective_on) FROM hr_employment_placements WHERE episode_id=episode.id)
            IS DISTINCT FROM episode.starts_on
       OR EXISTS (SELECT 1 FROM hr_employment_placements
                  WHERE episode_id=episode.id AND effective_on>=episode.ends_before)
       OR NOT EXISTS (
           SELECT 1 FROM hr_employment_placements p WHERE p.episode_id=episode.id AND
           (to_jsonb(p)=NEW.corrected->'placement' OR
            (NEW.kind='commencement' AND NEW.original->'placement'='null'::jsonb
             AND (to_jsonb(p)-'id')=NEW.corrected->'placement'))
       )
       OR (NEW.kind='commencement' AND to_jsonb(episode)<>NEW.corrected->'episode') THEN
        RAISE check_violation USING MESSAGE='The corrected episode must have a verified initial placement and valid chronology';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER hr_corrected_placement_chronology
    AFTER INSERT ON hr_historical_corrections DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION hr_check_corrected_placement_chronology();
COMMIT;
