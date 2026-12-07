BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE hr_official_identity_revisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    previous_id bigint,
    full_legal_name varchar(240) NOT NULL CHECK (btrim(full_legal_name) <> ''),
    given_name varchar(120),
    middle_name varchar(120),
    family_name varchar(120),
    suffix varchar(40),
    recorded_by integer NOT NULL REFERENCES employees(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (personnel_id, id),
    FOREIGN KEY (personnel_id, previous_id) REFERENCES hr_official_identity_revisions(personnel_id, id)
);
CREATE INDEX hr_official_identity_latest ON hr_official_identity_revisions(personnel_id, id DESC);
CREATE UNIQUE INDEX hr_official_identity_first ON hr_official_identity_revisions(personnel_id) WHERE previous_id IS NULL;
CREATE UNIQUE INDEX hr_official_identity_successor ON hr_official_identity_revisions(previous_id) WHERE previous_id IS NOT NULL;
CREATE TRIGGER hr_official_identity_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_official_identity_revisions
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE TABLE hr_official_identity_evidence (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL,
    revision_id bigint NOT NULL,
    method text NOT NULL CHECK (method IN ('in_person', 'approved_record')),
    outcome text NOT NULL CHECK (outcome IN ('verified', 'rejected')),
    reviewed_by integer NOT NULL REFERENCES employees(id),
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (personnel_id, revision_id) REFERENCES hr_official_identity_revisions(personnel_id, id)
);
CREATE INDEX hr_official_identity_latest_evidence ON hr_official_identity_evidence(personnel_id, revision_id, id DESC);
CREATE TRIGGER hr_official_identity_evidence_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_official_identity_evidence
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
