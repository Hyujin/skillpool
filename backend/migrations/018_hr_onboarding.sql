BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_onboarding_verifications (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    personnel_version integer NOT NULL CHECK (personnel_version > 0),
    work_email varchar(255) NOT NULL,
    method text NOT NULL CHECK (method IN ('in_person','approved_record')),
    evidence_reference varchar(60),
    verified_by integer NOT NULL REFERENCES employees(id),
    verified_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (personnel_id,id)
);
CREATE INDEX hr_onboarding_verification_latest ON hr_onboarding_verifications(personnel_id,id DESC);

CREATE TABLE hr_account_handoffs (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    verification_id integer NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','returned','rejected','cancelled','linked')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    submitted_by integer NOT NULL REFERENCES employees(id),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by integer REFERENCES employees(id),
    decided_at timestamptz,
    reason text CHECK (reason IN ('identity_mismatch','account_conflict','incomplete_details','other_policy')),
    UNIQUE (personnel_id,id),
    FOREIGN KEY (personnel_id,verification_id) REFERENCES hr_onboarding_verifications(personnel_id,id),
    CHECK ((state='pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (state<>'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)),
    CHECK ((state IN ('returned','rejected')) = (reason IS NOT NULL))
);
CREATE UNIQUE INDEX hr_one_pending_handoff ON hr_account_handoffs(personnel_id) WHERE state='pending';
CREATE INDEX hr_handoff_personnel_history ON hr_account_handoffs(personnel_id,id DESC);
CREATE INDEX hr_handoff_pending_queue ON hr_account_handoffs(id) WHERE state='pending';

CREATE TABLE hr_onboarding_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    handoff_id integer,
    actor_id integer NOT NULL REFERENCES employees(id),
    operation text NOT NULL CHECK (operation IN ('verified','verification_invalidated','submitted','resubmitted',
        'returned','rejected','cancelled','linked','provisioned')),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (personnel_id,handoff_id) REFERENCES hr_account_handoffs(personnel_id,id)
);
CREATE INDEX hr_onboarding_events_personnel ON hr_onboarding_events(personnel_id,id);
CREATE TRIGGER hr_onboarding_events_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_onboarding_events
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
