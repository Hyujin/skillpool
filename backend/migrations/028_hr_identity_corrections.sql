BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE hr_identity_correction_requests (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    requester_id integer NOT NULL REFERENCES employees(id),
    revision_id bigint,
    proposed jsonb NOT NULL CHECK (jsonb_typeof(proposed)='object'),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected')),
    decided_by integer REFERENCES employees(id),
    decided_at timestamptz,
    FOREIGN KEY (personnel_id,revision_id) REFERENCES hr_official_identity_revisions(personnel_id,id),
    CHECK ((state='pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (state<>'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL AND decided_by<>requester_id))
);
CREATE UNIQUE INDEX hr_identity_correction_one_pending ON hr_identity_correction_requests(personnel_id) WHERE state='pending';
CREATE INDEX hr_identity_correction_history ON hr_identity_correction_requests(personnel_id,id DESC);
CREATE INDEX hr_identity_correction_queue ON hr_identity_correction_requests(state,id DESC);

CREATE FUNCTION hr_guard_identity_correction() RETURNS trigger
LANGUAGE plpgsql SET search_path=public,pg_catalog AS $$
BEGIN
    IF OLD.state <> 'pending' OR NEW.state NOT IN ('approved','rejected')
        OR ROW(NEW.id,NEW.personnel_id,NEW.requester_id,NEW.revision_id,NEW.proposed,NEW.submitted_at)
           IS DISTINCT FROM
           ROW(OLD.id,OLD.personnel_id,OLD.requester_id,OLD.revision_id,OLD.proposed,OLD.submitted_at) THEN
        RAISE check_violation USING MESSAGE='Invalid identity correction decision';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_identity_correction_decision BEFORE UPDATE ON hr_identity_correction_requests
    FOR EACH ROW EXECUTE FUNCTION hr_guard_identity_correction();
CREATE TRIGGER hr_identity_correction_history_guard BEFORE DELETE OR TRUNCATE ON hr_identity_correction_requests
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
