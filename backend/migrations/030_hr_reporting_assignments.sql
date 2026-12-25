BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path=public,pg_catalog;

CREATE TABLE hr_employment_reporting_assignments (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id integer NOT NULL REFERENCES hr_employment_episodes(id),
    reporting_manager_id integer NOT NULL REFERENCES employees(id),
    effective_on date NOT NULL,
    subject_department_id integer NOT NULL REFERENCES departments(id),
    manager_department_id integer NOT NULL REFERENCES departments(id),
    recorded_by integer NOT NULL REFERENCES employees(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    employment_version integer NOT NULL CHECK (employment_version>0),
    UNIQUE (episode_id,effective_on)
);
CREATE INDEX hr_reporting_manager_history ON hr_employment_reporting_assignments(reporting_manager_id,effective_on);
CREATE TRIGGER hr_reporting_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON hr_employment_reporting_assignments FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

-- Intervals are derived from immutable records and the episode's exclusive end.
CREATE VIEW hr_reporting_intervals AS
SELECT r.*,e.personnel_id,p.employee_id AS subject_id,
    daterange(r.effective_on,least(e.ends_before,
        lead(r.effective_on) OVER (PARTITION BY r.episode_id ORDER BY r.effective_on)),'[)') AS valid_during
FROM hr_employment_reporting_assignments r
JOIN hr_employment_episodes e ON e.id=r.episode_id
JOIN hr_personnel p ON p.id=e.personnel_id;

-- Legacy fallback contributes only on dates without an official relationship.
-- The snapshot is used for validation, and no historical assignments are backfilled.
CREATE VIEW hr_reporting_graph_edges AS
SELECT subject_id,reporting_manager_id,valid_during FROM hr_reporting_intervals
UNION ALL
SELECT e.employee_id,e.reporting_manager_id,gap.valid_during
FROM employee_employment e
CROSS JOIN LATERAL unnest(
    datemultirange(daterange(e.hire_date,e.separation_date,'[]')) -
    coalesce((SELECT range_agg(r.valid_during) FROM hr_reporting_intervals r
              WHERE r.subject_id=e.employee_id),'{}'::datemultirange)
) gap(valid_during)
WHERE e.reporting_manager_id IS NOT NULL AND e.hire_date IS NOT NULL;

CREATE FUNCTION hr_reporting_employment_covers(manager integer, first_day date, exclusive_end date)
RETURNS boolean LANGUAGE sql STABLE SET search_path=public,pg_catalog AS $$
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM hr_personnel p JOIN hr_employment_reconciliations r ON r.personnel_id=p.id
        WHERE p.employee_id=manager
    ) THEN EXISTS (
        SELECT 1 FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id
        WHERE p.employee_id=manager AND e.starts_on<=first_day
          AND (e.ends_before IS NULL OR (exclusive_end IS NOT NULL AND e.ends_before>=exclusive_end))
          AND (e.ends_before IS NULL OR first_day<e.ends_before)
    ) ELSE EXISTS (
        SELECT 1 FROM employee_employment e WHERE e.employee_id=manager AND e.hire_date<=first_day
          AND (e.employment_status='ACTIVE' OR (e.employment_status='SEPARATED' AND e.separation_date IS NOT NULL))
          AND (e.separation_date IS NULL OR (exclusive_end IS NOT NULL AND e.separation_date>=exclusive_end-1))
          AND (e.separation_date IS NULL OR first_day<=e.separation_date)
    ) END;
$$;

CREATE FUNCTION hr_lock_reporting_graph() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('skillpool:reporting-hierarchy',0));
    RETURN NULL;
END;
$$;
CREATE TRIGGER hr_reporting_lock_write BEFORE INSERT ON hr_employment_reporting_assignments
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();
CREATE TRIGGER hr_reporting_lock_episode BEFORE INSERT OR UPDATE ON hr_employment_episodes
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();
CREATE TRIGGER hr_reporting_lock_reconciliation BEFORE INSERT ON hr_employment_reconciliations
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();
CREATE TRIGGER hr_reporting_lock_legacy BEFORE INSERT OR UPDATE OR DELETE ON employee_employment
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();

CREATE FUNCTION hr_validate_reporting_graph() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM hr_reporting_intervals r
        WHERE NOT hr_reporting_employment_covers(r.reporting_manager_id,lower(r.valid_during),upper(r.valid_during))) THEN
        RAISE check_violation USING MESSAGE='Reporting manager employment does not cover the reporting interval';
    END IF;
    IF EXISTS (
        WITH RECURSIVE paths(subject_id,manager_id,valid_during,visited) AS (
            SELECT subject_id,reporting_manager_id,valid_during,ARRAY[subject_id]
            FROM hr_reporting_intervals
            UNION ALL
            SELECT p.subject_id,r.reporting_manager_id,p.valid_during*r.valid_during,p.visited||p.manager_id
            FROM paths p JOIN hr_reporting_graph_edges r ON r.subject_id=p.manager_id
            WHERE p.valid_during && r.valid_during AND NOT p.manager_id=ANY(p.visited)
        )
        SELECT 1 FROM paths WHERE subject_id=manager_id
    ) THEN
        RAISE check_violation USING MESSAGE='Reporting hierarchy would contain a cycle';
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER hr_reporting_validate_write AFTER INSERT ON hr_employment_reporting_assignments
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();
CREATE TRIGGER hr_reporting_validate_episode AFTER UPDATE ON hr_employment_episodes
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();
CREATE TRIGGER hr_reporting_validate_reconciliation AFTER INSERT ON hr_employment_reconciliations
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();
CREATE TRIGGER hr_reporting_validate_legacy AFTER INSERT OR UPDATE OR DELETE ON employee_employment
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();

CREATE FUNCTION hr_guard_reporting_insert() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
DECLARE episode hr_employment_episodes;
DECLARE person hr_personnel;
BEGIN
    SELECT * INTO STRICT episode FROM hr_employment_episodes WHERE id=NEW.episode_id FOR UPDATE;
    SELECT * INTO STRICT person FROM hr_personnel WHERE id=episode.personnel_id;
    IF person.employee_id IS NULL OR person.employee_id=NEW.reporting_manager_id
        OR person.employee_id=NEW.recorded_by OR NEW.employment_version<>person.employment_version
        OR NEW.effective_on<episode.starts_on
        OR NEW.effective_on<((transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date)
        OR (episode.ends_before IS NOT NULL AND NEW.effective_on>=episode.ends_before)
        OR EXISTS (SELECT 1 FROM hr_employment_reporting_assignments
                   WHERE episode_id=NEW.episode_id AND effective_on>=NEW.effective_on) THEN
        RAISE check_violation USING MESSAGE='Invalid prospective reporting assignment';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM employees WHERE id=NEW.reporting_manager_id AND is_active AND lower(role)='manager') THEN
        RAISE check_violation USING MESSAGE='Reporting manager must be active and authorized';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_reporting_valid_insert BEFORE INSERT ON hr_employment_reporting_assignments
    FOR EACH ROW EXECUTE FUNCTION hr_guard_reporting_insert();

-- Corrections cannot move an episode boundary past existing reporting history.
CREATE FUNCTION hr_guard_reporting_episode() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM hr_employment_reporting_assignments WHERE episode_id=OLD.id
        AND (effective_on<NEW.starts_on OR effective_on>=NEW.ends_before)) THEN
        RAISE check_violation USING MESSAGE='Employment dates conflict with recorded reporting history';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_reporting_episode_boundary BEFORE UPDATE ON hr_employment_episodes
    FOR EACH ROW EXECUTE FUNCTION hr_guard_reporting_episode();
COMMIT;
