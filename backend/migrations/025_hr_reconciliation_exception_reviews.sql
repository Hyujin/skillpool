BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_reconciliation_exception_reviews (
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    kind text NOT NULL CHECK (kind IN ('awaiting_reconciliation','legacy_status','open_offboarding','history_corrected')),
    employment_version integer NOT NULL CHECK (employment_version>0),
    actor_id integer NOT NULL REFERENCES employees(id),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (personnel_id, kind, employment_version)
);
CREATE TRIGGER hr_reconciliation_exception_reviews_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_reconciliation_exception_reviews
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
