BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

ALTER TABLE hr_personnel ADD COLUMN employment_version integer NOT NULL DEFAULT 1 CHECK (employment_version > 0);
ALTER TABLE hr_employment_episodes ADD COLUMN classification text
    CHECK (classification IN ('REGULAR','PROBATIONARY','CONTRACTUAL','PROJECT_BASED','INTERN'));
ALTER TABLE hr_employment_episodes ADD UNIQUE (personnel_id,id);

CREATE TABLE hr_employment_placements (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id integer NOT NULL REFERENCES hr_employment_episodes(id),
    effective_on date NOT NULL,
    department_id integer NOT NULL REFERENCES departments(id),
    unit_id integer,
    job_title_id integer NOT NULL REFERENCES job_titles(id),
    department_name varchar(120) NOT NULL,
    unit_name varchar(120),
    job_title varchar(120) NOT NULL,
    UNIQUE (episode_id,id),
    UNIQUE (episode_id,effective_on),
    FOREIGN KEY (unit_id,department_id) REFERENCES hr_org_units(id,department_id)
);

CREATE TABLE hr_employment_events (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL,
    episode_id integer NOT NULL,
    actor_id integer NOT NULL REFERENCES employees(id),
    operation text NOT NULL CHECK (operation IN ('commenced','moved','separated','rehired')),
    effective_on date NOT NULL,
    previous_placement_id integer,
    placement_id integer,
    separation_category text CHECK (separation_category IN
        ('resignation','end_of_contract','redundancy','termination','retirement','other')),
    justification varchar(500),
    previous_version integer NOT NULL CHECK (previous_version > 0),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (personnel_id,episode_id) REFERENCES hr_employment_episodes(personnel_id,id),
    FOREIGN KEY (episode_id,previous_placement_id) REFERENCES hr_employment_placements(episode_id,id),
    FOREIGN KEY (episode_id,placement_id) REFERENCES hr_employment_placements(episode_id,id),
    CHECK ((operation='separated' AND separation_category IS NOT NULL AND
           justification IS NOT NULL AND btrim(justification)<>'' AND placement_id IS NULL)
       OR (operation<>'separated' AND separation_category IS NULL AND justification IS NULL AND placement_id IS NOT NULL))
);
CREATE INDEX hr_employment_events_history ON hr_employment_events(personnel_id,id DESC);
CREATE UNIQUE INDEX hr_one_separation_event ON hr_employment_events(episode_id) WHERE operation='separated';

CREATE TRIGGER hr_employment_events_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_employment_events
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_employment_placements_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_employment_placements
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE FUNCTION hr_guard_placement_date() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE episode hr_employment_episodes;
BEGIN
    SELECT * INTO STRICT episode FROM hr_employment_episodes WHERE id=NEW.episode_id FOR UPDATE;
    IF NEW.effective_on < episode.starts_on OR
       (episode.ends_before IS NOT NULL AND NEW.effective_on >= episode.ends_before) THEN
        RAISE check_violation USING MESSAGE='Placement must fall within its employment episode';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_placement_within_episode BEFORE INSERT ON hr_employment_placements
    FOR EACH ROW EXECUTE FUNCTION hr_guard_placement_date();

CREATE FUNCTION hr_guard_episode_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id<>OLD.id OR NEW.personnel_id<>OLD.personnel_id OR NEW.starts_on<>OLD.starts_on
       OR NEW.classification IS DISTINCT FROM OLD.classification OR OLD.ends_before IS NOT NULL
       OR NEW.ends_before IS NULL OR EXISTS (
           SELECT 1 FROM hr_employment_placements WHERE episode_id=OLD.id AND effective_on>=NEW.ends_before
       ) THEN
        RAISE check_violation USING MESSAGE='Employment history can only be closed after the last placement';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_episode_close_only BEFORE UPDATE ON hr_employment_episodes
    FOR EACH ROW EXECUTE FUNCTION hr_guard_episode_change();
CREATE TRIGGER hr_episode_preserve_history BEFORE DELETE OR TRUNCATE ON hr_employment_episodes
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
