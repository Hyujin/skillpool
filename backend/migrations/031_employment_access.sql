BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=public,pg_catalog;

-- An explicit technical classification is never inferred from an account role.
CREATE TABLE account_technical_authorizations (
    employee_id integer PRIMARY KEY REFERENCES employees(id),
    authorized_by integer NOT NULL REFERENCES employees(id),
    authorized_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>'')
);
CREATE TRIGGER account_technical_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON account_technical_authorizations FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE FUNCTION guard_technical_authorization() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT FROM hr_personnel WHERE employee_id=NEW.employee_id)
       OR EXISTS (SELECT FROM employee_employment WHERE employee_id=NEW.employee_id)
       OR NOT EXISTS (SELECT FROM employees WHERE id=NEW.authorized_by AND is_active AND lower(role)='admin') THEN
        RAISE check_violation USING MESSAGE='Technical authorization requires an explicitly approved non-workforce account';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER account_technical_guard BEFORE INSERT ON account_technical_authorizations
    FOR EACH ROW EXECUTE FUNCTION guard_technical_authorization();

CREATE TABLE hr_episode_access_authorizations (
    episode_id integer PRIMARY KEY,
    personnel_id integer NOT NULL,
    employee_id integer NOT NULL REFERENCES employees(id),
    authorized_by integer NOT NULL REFERENCES employees(id),
    authorized_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    employment_version integer NOT NULL CHECK (employment_version>0),
    prior_account_active boolean NOT NULL,
    restored_activity boolean NOT NULL,
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    FOREIGN KEY (personnel_id,episode_id) REFERENCES hr_employment_episodes(personnel_id,id),
    CHECK (employee_id<>authorized_by),
    CHECK (prior_account_active<>restored_activity)
);
CREATE INDEX hr_episode_access_employee ON hr_episode_access_authorizations(employee_id,episode_id);
CREATE TRIGGER hr_episode_access_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON hr_episode_access_authorizations FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE FUNCTION guard_episode_access_authorization() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
DECLARE business_day date := (transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date;
BEGIN
    IF NOT EXISTS (
        SELECT FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id
        JOIN employees a ON a.id=p.employee_id
        WHERE p.id=NEW.personnel_id AND p.employee_id=NEW.employee_id AND p.employment_version=NEW.employment_version
          AND e.id=NEW.episode_id AND e.starts_on<=business_day AND (e.ends_before IS NULL OR e.ends_before>business_day)
          AND a.is_active=NEW.prior_account_active AND a.hashed_password<>'!activation_required'
          AND EXISTS (SELECT FROM hr_employment_episodes earlier WHERE earlier.personnel_id=p.id AND earlier.starts_on<e.starts_on)
          AND (SELECT evidence.outcome FROM hr_official_identity_revisions revision
               LEFT JOIN LATERAL (SELECT outcome FROM hr_official_identity_evidence
                 WHERE personnel_id=p.id AND revision_id=revision.id ORDER BY id DESC LIMIT 1) evidence ON true
               WHERE revision.personnel_id=p.id ORDER BY revision.id DESC LIMIT 1)='verified'
    ) OR NOT EXISTS (SELECT FROM employees WHERE id=NEW.authorized_by AND is_active AND lower(role)='admin') THEN
        RAISE check_violation USING MESSAGE='Invalid or stale episode access authorization';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_episode_access_guard BEFORE INSERT ON hr_episode_access_authorizations
    FOR EACH ROW EXECUTE FUNCTION guard_episode_access_authorization();

-- The decision is evaluated on every request using the supplied Manila date.
-- HR episodes take precedence as soon as an authoritative episode exists,
-- even when the separate staffing reconciliation step has not occurred.
CREATE FUNCTION skillpool_account_access(account_id integer, business_day date)
RETURNS TABLE(category text, episode_id integer, employment_version integer,
              eligibility text, reactivation_required boolean, account_active boolean)
LANGUAGE sql STABLE SET search_path=public,pg_catalog AS $$
    SELECT CASE WHEN p.id IS NOT NULL OR legacy.employee_id IS NOT NULL THEN 'workforce'
                WHEN technical.employee_id IS NOT NULL THEN 'technical' ELSE 'unclassified' END,
           current_episode.id,p.employment_version,
           CASE WHEN has_episodes.has_history THEN
                    CASE WHEN current_episode.id IS NULL THEN 'EMPLOYMENT_INELIGIBLE'
                         WHEN current_episode.rehire AND access_grant.episode_id IS NULL THEN 'REACTIVATION_REQUIRED'
                         ELSE 'ELIGIBLE' END
                WHEN legacy.employee_id IS NOT NULL THEN
                    CASE WHEN legacy.hire_date<=business_day
                              AND legacy.employment_status IN ('ACTIVE','ON_LEAVE')
                              AND (legacy.separation_date IS NULL OR legacy.separation_date>business_day)
                         THEN 'ELIGIBLE' ELSE 'EMPLOYMENT_INELIGIBLE' END
                WHEN p.id IS NOT NULL THEN 'EMPLOYMENT_INELIGIBLE'
                WHEN technical.employee_id IS NOT NULL THEN 'ELIGIBLE'
                ELSE 'ACCOUNT_CLASSIFICATION_REQUIRED' END,
           coalesce(current_episode.rehire AND access_grant.episode_id IS NULL,false),e.is_active
    FROM employees e
    LEFT JOIN hr_personnel p ON p.employee_id=e.id
    LEFT JOIN employee_employment legacy ON legacy.employee_id=e.id
    LEFT JOIN account_technical_authorizations technical ON technical.employee_id=e.id
    CROSS JOIN LATERAL (SELECT EXISTS (SELECT FROM hr_employment_episodes WHERE personnel_id=p.id) AS has_history) has_episodes
    LEFT JOIN LATERAL (
        SELECT ep.id,EXISTS (SELECT FROM hr_employment_episodes prior
            WHERE prior.personnel_id=p.id AND prior.starts_on<ep.starts_on) AS rehire
        FROM hr_employment_episodes ep WHERE ep.personnel_id=p.id
          AND ep.starts_on<=business_day AND (ep.ends_before IS NULL OR ep.ends_before>business_day)
    ) current_episode ON true
    LEFT JOIN hr_episode_access_authorizations access_grant ON access_grant.episode_id=current_episode.id AND access_grant.employee_id=e.id
    WHERE e.id=account_id;
$$;

-- Termination and withdrawal are append-only evidence. An explicit end creates
-- an unassigned interval, while withdrawal of a future assignment preserves
-- the preceding timeline if it remains valid.
CREATE TABLE hr_reporting_assignment_ends (
    assignment_id integer PRIMARY KEY REFERENCES hr_employment_reporting_assignments(id),
    ends_before date NOT NULL,
    recorded_by integer NOT NULL REFERENCES employees(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    employment_version integer NOT NULL CHECK (employment_version>0),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>'')
);
CREATE TRIGGER hr_reporting_ends_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON hr_reporting_assignment_ends FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();
CREATE TRIGGER hr_reporting_ends_lock BEFORE INSERT ON hr_reporting_assignment_ends
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();

CREATE OR REPLACE VIEW hr_reporting_intervals AS
SELECT r.*,e.personnel_id,p.employee_id AS subject_id,
    daterange(r.effective_on,least(e.ends_before,ending.ends_before,
        (SELECT min(next.effective_on) FROM hr_employment_reporting_assignments next
         LEFT JOIN hr_reporting_assignment_ends withdrawal ON withdrawal.assignment_id=next.id
         WHERE next.episode_id=r.episode_id AND next.effective_on>r.effective_on
           AND withdrawal.ends_before IS DISTINCT FROM next.effective_on)),'[)') AS valid_during
FROM hr_employment_reporting_assignments r
JOIN hr_employment_episodes e ON e.id=r.episode_id
JOIN hr_personnel p ON p.id=e.personnel_id
LEFT JOIN hr_reporting_assignment_ends ending ON ending.assignment_id=r.id;

CREATE OR REPLACE VIEW hr_reporting_graph_edges AS
SELECT subject_id,reporting_manager_id,valid_during FROM hr_reporting_intervals WHERE NOT isempty(valid_during)
UNION ALL
SELECT e.employee_id,e.reporting_manager_id,gap.valid_during
FROM employee_employment e
CROSS JOIN LATERAL unnest(
    datemultirange(daterange(e.hire_date,e.separation_date,'[)')) -
    coalesce((SELECT range_agg(daterange(r.effective_on,ep.ends_before,'[)'))
              FROM hr_reporting_intervals r JOIN hr_employment_episodes ep ON ep.id=r.episode_id
              WHERE r.subject_id=e.employee_id AND NOT isempty(r.valid_during)),'{}'::datemultirange)
) gap(valid_during)
WHERE e.reporting_manager_id IS NOT NULL AND e.hire_date IS NOT NULL;

CREATE OR REPLACE FUNCTION hr_reporting_employment_covers(manager integer, first_day date, exclusive_end date)
RETURNS boolean LANGUAGE sql STABLE SET search_path=public,pg_catalog AS $$
    SELECT CASE WHEN EXISTS (
        SELECT FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id WHERE p.employee_id=manager
    ) THEN EXISTS (
        SELECT FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id
        WHERE p.employee_id=manager AND e.starts_on<=first_day
          AND (e.ends_before IS NULL OR (exclusive_end IS NOT NULL AND e.ends_before>=exclusive_end))
          AND (e.ends_before IS NULL OR first_day<e.ends_before)
    ) ELSE EXISTS (
        SELECT FROM employee_employment e WHERE e.employee_id=manager AND e.hire_date<=first_day
          AND (e.employment_status='ACTIVE' OR (e.employment_status='SEPARATED' AND e.separation_date IS NOT NULL))
          AND (e.separation_date IS NULL OR (exclusive_end IS NOT NULL AND e.separation_date>=exclusive_end))
          AND (e.separation_date IS NULL OR first_day<e.separation_date)
    ) END;
$$;

CREATE OR REPLACE FUNCTION hr_validate_reporting_graph() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT FROM hr_reporting_intervals r WHERE NOT isempty(r.valid_during)
        AND NOT hr_reporting_employment_covers(r.reporting_manager_id,lower(r.valid_during),upper(r.valid_during))) THEN
        RAISE check_violation USING MESSAGE='Reporting manager employment does not cover the reporting interval';
    END IF;
    IF EXISTS (
        WITH RECURSIVE paths(subject_id,manager_id,valid_during,visited) AS (
            SELECT subject_id,reporting_manager_id,valid_during,ARRAY[subject_id]
            FROM hr_reporting_intervals WHERE NOT isempty(valid_during)
            UNION ALL
            SELECT p.subject_id,r.reporting_manager_id,p.valid_during*r.valid_during,p.visited||p.manager_id
            FROM paths p JOIN hr_reporting_graph_edges r ON r.subject_id=p.manager_id
            WHERE p.valid_during && r.valid_during AND NOT p.manager_id=ANY(p.visited)
        ) SELECT 1 FROM paths WHERE subject_id=manager_id
    ) THEN RAISE check_violation USING MESSAGE='Reporting hierarchy would contain a cycle'; END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER hr_reporting_ends_validate AFTER INSERT ON hr_reporting_assignment_ends
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();

CREATE FUNCTION hr_guard_reporting_end() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM hr_reporting_intervals r JOIN hr_personnel p ON p.id=r.personnel_id
        WHERE r.id=NEW.assignment_id AND p.employment_version=NEW.employment_version
          AND p.employee_id<>NEW.recorded_by AND NOT isempty(r.valid_during)
          AND NEW.ends_before>=greatest(r.effective_on,(transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date)
          AND (upper_inf(r.valid_during) OR NEW.ends_before<upper(r.valid_during))
          AND (NEW.ends_before>r.effective_on OR r.effective_on>(transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date)
    ) THEN RAISE check_violation USING MESSAGE='Invalid prospective reporting end'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER hr_reporting_end_guard BEFORE INSERT ON hr_reporting_assignment_ends
    FOR EACH ROW EXECUTE FUNCTION hr_guard_reporting_end();

CREATE OR REPLACE FUNCTION hr_guard_reporting_insert() RETURNS trigger LANGUAGE plpgsql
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
        OR EXISTS (SELECT FROM hr_employment_reporting_assignments r
                   LEFT JOIN hr_reporting_assignment_ends ending ON ending.assignment_id=r.id
                   WHERE r.episode_id=NEW.episode_id AND r.effective_on>=NEW.effective_on
                     AND ending.ends_before IS DISTINCT FROM r.effective_on) THEN
        RAISE check_violation USING MESSAGE='Invalid prospective reporting assignment';
    END IF;
    IF NOT EXISTS (SELECT FROM employees WHERE id=NEW.reporting_manager_id AND is_active AND lower(role)='manager')
       OR NOT EXISTS (SELECT FROM skillpool_account_access(NEW.reporting_manager_id,NEW.effective_on)
                      WHERE category='workforce' AND account_active AND eligibility='ELIGIBLE') THEN
        RAISE check_violation USING MESSAGE='Reporting manager must be active and authorized';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION hr_guard_reporting_episode() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (
        SELECT FROM hr_employment_reporting_assignments r
        LEFT JOIN hr_reporting_assignment_ends ending ON ending.assignment_id=r.id
        WHERE r.episode_id=OLD.id AND ending.ends_before IS DISTINCT FROM r.effective_on
          AND (r.effective_on<NEW.starts_on OR r.effective_on>=NEW.ends_before)
    ) THEN
        RAISE check_violation USING MESSAGE='Employment dates conflict with recorded reporting history';
    END IF;
    RETURN NEW;
END;
$$;

-- An existing installation must resolve inconsistent manager coverage before
-- enabling the new access policy. No manager or episode is rewritten here.
DO $$ BEGIN
    IF EXISTS (SELECT FROM hr_reporting_intervals r WHERE NOT isempty(r.valid_during)
        AND NOT hr_reporting_employment_covers(r.reporting_manager_id,lower(r.valid_during),upper(r.valid_during))) THEN
        RAISE check_violation USING MESSAGE='Existing reporting relationships need review before employment access rollout';
    END IF;
END $$;

COMMIT;
