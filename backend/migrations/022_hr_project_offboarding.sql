BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_resignation_notices (
    separation_event_id integer PRIMARY KEY REFERENCES hr_employment_events(id),
    received_on date NOT NULL
);

CREATE TABLE hr_project_offboarding_tasks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    separation_event_id integer NOT NULL REFERENCES hr_employment_events(id),
    assignment_id integer NOT NULL REFERENCES employee_projects(id),
    UNIQUE (separation_event_id, assignment_id)
);

CREATE TABLE hr_project_offboarding_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    separation_event_id integer NOT NULL REFERENCES hr_employment_events(id),
    assignment_id integer NOT NULL REFERENCES employee_projects(id),
    actor_id integer NOT NULL REFERENCES employees(id),
    status text NOT NULL CHECK (status IN ('in_progress', 'complete')),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (separation_event_id, assignment_id)
        REFERENCES hr_project_offboarding_tasks(separation_event_id, assignment_id)
);
CREATE INDEX hr_project_offboarding_history
    ON hr_project_offboarding_events(assignment_id, separation_event_id, id DESC);

CREATE TRIGGER hr_resignation_notices_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_resignation_notices
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_project_offboarding_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_project_offboarding_events
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_project_offboarding_tasks_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_project_offboarding_tasks
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

COMMIT;
