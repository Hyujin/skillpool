BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE TABLE hr_scope_grants (
    actor_id integer REFERENCES employees(id),
    department_id integer REFERENCES departments(id),
    PRIMARY KEY (actor_id, department_id)
);

CREATE TABLE hr_org_units (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    department_id integer NOT NULL REFERENCES departments(id),
    name varchar(120) NOT NULL CHECK (btrim(name) <> ''),
    is_active boolean NOT NULL DEFAULT true,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    UNIQUE (id, department_id)
);
CREATE UNIQUE INDEX hr_org_unit_name ON hr_org_units (department_id, lower(name));

CREATE TABLE hr_personnel (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id integer UNIQUE REFERENCES employees(id),
    department_id integer NOT NULL REFERENCES departments(id),
    intake_reference varchar(40) NOT NULL CHECK (intake_reference ~ '^[A-Z0-9][A-Z0-9-]{2,39}$'),
    prospect_name varchar(150),
    unit_id integer,
    job_title_id integer REFERENCES job_titles(id),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (department_id, intake_reference),
    FOREIGN KEY (unit_id, department_id) REFERENCES hr_org_units(id, department_id),
    CHECK ((employee_id IS NULL AND prospect_name IS NOT NULL AND btrim(prospect_name) <> '')
        OR (employee_id IS NOT NULL AND prospect_name IS NULL))
);
CREATE INDEX hr_personnel_scope_page ON hr_personnel (department_id, id);
CREATE INDEX hr_personnel_unit ON hr_personnel (unit_id);

CREATE TABLE hr_employment_episodes (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    personnel_id integer NOT NULL REFERENCES hr_personnel(id),
    starts_on date NOT NULL,
    ends_before date CHECK (ends_before > starts_on),
    EXCLUDE USING gist (int8range(personnel_id, personnel_id::bigint + 1) WITH &&,
        daterange(starts_on, ends_before, '[)') WITH &&)
);
CREATE INDEX hr_episode_history ON hr_employment_episodes (personnel_id, starts_on, id);

CREATE TABLE hr_audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id integer NOT NULL REFERENCES employees(id),
    personnel_id integer REFERENCES hr_personnel(id),
    unit_id integer REFERENCES hr_org_units(id),
    operation text NOT NULL CHECK (operation IN ('personnel.create', 'personnel.update', 'unit.create', 'unit.update')),
    changed_fields text[] NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (num_nonnulls(personnel_id, unit_id) = 1),
    CHECK ((personnel_id IS NOT NULL) = (operation LIKE 'personnel.%'))
);
CREATE INDEX hr_audit_personnel ON hr_audit_events (personnel_id, id);
CREATE INDEX hr_audit_unit ON hr_audit_events (unit_id, id);

CREATE FUNCTION hr_reject_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'HR audit events are append-only';
END;
$$;
CREATE TRIGGER hr_audit_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
COMMIT;
