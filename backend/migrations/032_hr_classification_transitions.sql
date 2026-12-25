BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_classification_requests (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL,
    episode_id integer NOT NULL,
    requested_by integer NOT NULL REFERENCES employees(id),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    employment_version integer NOT NULL CHECK (employment_version > 0),
    effective_on date NOT NULL,
    previous_classification text NOT NULL,
    classification text NOT NULL CHECK (classification IN
        ('REGULAR','PROBATIONARY','CONTRACTUAL','PROJECT_BASED','INTERN')),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    FOREIGN KEY (personnel_id,episode_id) REFERENCES hr_employment_episodes(personnel_id,id),
    UNIQUE (personnel_id,employment_version),
    CHECK (classification <> previous_classification),
    CHECK (effective_on >= (requested_at AT TIME ZONE 'Asia/Manila')::date)
);
CREATE INDEX hr_classification_by_episode ON hr_classification_requests(episode_id,effective_on);
CREATE TABLE hr_classification_decisions (
    request_id integer PRIMARY KEY REFERENCES hr_classification_requests(id),
    reviewed_by integer NOT NULL REFERENCES employees(id),
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    approved boolean NOT NULL
);
CREATE TRIGGER hr_classification_request_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
    ON hr_classification_requests FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_classification_decision_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
    ON hr_classification_decisions FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE VIEW hr_classification_periods AS
WITH changes AS (
    SELECT personnel_id,id AS episode_id,starts_on,ends_before,classification FROM hr_employment_episodes
    UNION ALL
    SELECT r.personnel_id,r.episode_id,r.effective_on,e.ends_before,r.classification
    FROM hr_classification_requests r JOIN hr_classification_decisions d ON d.request_id=r.id AND d.approved
    JOIN hr_employment_episodes e ON e.id=r.episode_id
)
SELECT personnel_id,episode_id,starts_on,
       lead(starts_on,1,ends_before) OVER (PARTITION BY episode_id ORDER BY starts_on) AS ends_before,
       classification FROM changes;

CREATE FUNCTION hr_validate_classification_decision() RETURNS trigger
LANGUAGE plpgsql SET search_path=public,pg_catalog AS $$
DECLARE
    proposal hr_classification_requests;
    subject hr_personnel;
    last_period hr_classification_periods;
BEGIN
    SELECT * INTO STRICT proposal FROM hr_classification_requests WHERE id=NEW.request_id;
    SELECT * INTO STRICT subject FROM hr_personnel WHERE id=proposal.personnel_id FOR UPDATE;
    PERFORM 1 FROM hr_employment_episodes WHERE id=proposal.episode_id FOR UPDATE;
    SELECT * INTO STRICT last_period FROM hr_classification_periods
        WHERE episode_id=proposal.episode_id ORDER BY starts_on DESC LIMIT 1;
    IF NEW.reviewed_by=proposal.requested_by OR subject.employee_id IN (NEW.reviewed_by,proposal.requested_by)
       OR subject.employment_version<>proposal.employment_version+1
       OR (NEW.approved AND (
            proposal.effective_on < (clock_timestamp() AT TIME ZONE 'Asia/Manila')::date
            OR proposal.effective_on<=last_period.starts_on
            OR proposal.effective_on>=last_period.ends_before
            OR proposal.previous_classification IS DISTINCT FROM last_period.classification)) THEN
        RAISE check_violation USING MESSAGE='Invalid or stale classification decision';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_classification_decision_guard BEFORE INSERT ON hr_classification_decisions
    FOR EACH ROW EXECUTE FUNCTION hr_validate_classification_decision();

CREATE FUNCTION hr_preserve_classification_periods() RETURNS trigger
LANGUAGE plpgsql SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (
        SELECT FROM hr_classification_requests r JOIN hr_classification_decisions d ON d.request_id=r.id
        WHERE r.episode_id=OLD.id AND d.approved
          AND (r.effective_on<=NEW.starts_on OR r.effective_on>=NEW.ends_before)
    ) OR NEW.classification = (
        SELECT r.classification FROM hr_classification_requests r JOIN hr_classification_decisions d ON d.request_id=r.id
        WHERE r.episode_id=OLD.id AND d.approved ORDER BY r.effective_on LIMIT 1
    ) THEN
        RAISE check_violation USING MESSAGE='Episode change conflicts with approved classification history';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_classification_episode_guard BEFORE UPDATE ON hr_employment_episodes
    FOR EACH ROW EXECUTE FUNCTION hr_preserve_classification_periods();
COMMIT;
