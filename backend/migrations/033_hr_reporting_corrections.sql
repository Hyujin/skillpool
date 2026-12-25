BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=public,pg_catalog;

CREATE FUNCTION hr_reporting_business_day() RETURNS date LANGUAGE sql STABLE AS $$
    SELECT (transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date
$$;

CREATE TABLE hr_reporting_corrections (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assignment_id integer NOT NULL REFERENCES hr_employment_reporting_assignments(id),
    personnel_id integer NOT NULL,
    episode_id integer NOT NULL,
    subject_id integer NOT NULL REFERENCES employees(id),
    original_manager_id integer NOT NULL REFERENCES employees(id),
    proposed_manager_id integer NOT NULL REFERENCES employees(id),
    starts_on date NOT NULL,
    ends_before date NOT NULL CHECK (ends_before>starts_on),
    employment_version integer NOT NULL CHECK (employment_version>0),
    reason varchar(500) NOT NULL CHECK (btrim(reason)<>''),
    evidence_reference varchar(200) CHECK (btrim(evidence_reference)<>''),
    requested_by integer NOT NULL REFERENCES employees(id),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (personnel_id,episode_id) REFERENCES hr_employment_episodes(personnel_id,id),
    CHECK (proposed_manager_id NOT IN (subject_id,original_manager_id))
);
CREATE INDEX hr_reporting_correction_subject ON hr_reporting_corrections(subject_id,starts_on);
CREATE INDEX hr_reporting_correction_assignment ON hr_reporting_corrections(assignment_id);
CREATE TABLE hr_reporting_correction_decisions (
    correction_id integer PRIMARY KEY REFERENCES hr_reporting_corrections(id),
    decision text NOT NULL CHECK (decision IN ('approved','rejected','withdrawn')),
    decided_by integer NOT NULL REFERENCES employees(id),
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reviewed_version integer NOT NULL,
    note varchar(500) NOT NULL CHECK (btrim(note)<>'')
);
CREATE TABLE hr_reporting_reviews (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    correction_id integer NOT NULL REFERENCES hr_reporting_correction_decisions(correction_id),
    evaluation_id bigint REFERENCES ppr_evaluations(id),
    assignment_id integer REFERENCES employee_projects(id),
    invitation_id bigint REFERENCES project_invitations(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (num_nonnulls(evaluation_id,assignment_id,invitation_id)=1),
    UNIQUE NULLS NOT DISTINCT (correction_id,evaluation_id,assignment_id,invitation_id)
);
CREATE TABLE hr_reporting_review_outcomes (
    review_id integer PRIMARY KEY REFERENCES hr_reporting_reviews(id),
    actor_id integer NOT NULL REFERENCES employees(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    outcome varchar(500) NOT NULL CHECK (btrim(outcome)<>'')
);
DO $$ DECLARE relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['hr_reporting_corrections','hr_reporting_correction_decisions',
                                    'hr_reporting_reviews','hr_reporting_review_outcomes'] LOOP
        EXECUTE format('CREATE TRIGGER immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON %I
            FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation()', relation);
    END LOOP;
END $$;

CREATE VIEW hr_approved_reporting_corrections AS
SELECT c.*,daterange(c.starts_on,c.ends_before,'[)') AS span
FROM hr_reporting_corrections c JOIN hr_reporting_correction_decisions d ON d.correction_id=c.id
WHERE d.decision='approved';

-- Keep the recorded assignment intact for evidence, termination and prospective workflows.
CREATE VIEW hr_effective_reporting AS
SELECT r.id,r.subject_id,r.episode_id,r.reporting_manager_id,gap.valid_during,NULL::integer AS correction_id
FROM hr_reporting_intervals r CROSS JOIN LATERAL unnest(
    datemultirange(r.valid_during) - coalesce((SELECT range_agg(c.span)
        FROM hr_approved_reporting_corrections c WHERE c.assignment_id=r.id),'{}'::datemultirange)
) gap(valid_during)
UNION ALL
SELECT assignment_id,subject_id,episode_id,proposed_manager_id,span,id FROM hr_approved_reporting_corrections;

CREATE OR REPLACE VIEW hr_reporting_graph_edges AS
SELECT subject_id,reporting_manager_id,valid_during FROM hr_effective_reporting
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

CREATE FUNCTION hr_reporting_cycle(subject integer, manager integer, span daterange)
RETURNS boolean LANGUAGE sql STABLE SET search_path=public,pg_catalog AS $$
    WITH RECURSIVE walk(node,period,visited) AS (
        SELECT manager,span,ARRAY[subject]
        UNION ALL
        SELECT edge.reporting_manager_id,w.period*edge.valid_during,w.visited||w.node
        FROM walk w JOIN hr_reporting_graph_edges edge ON edge.subject_id=w.node
        WHERE w.period && edge.valid_during AND NOT w.node=ANY(w.visited)
    ) SELECT EXISTS (SELECT FROM walk WHERE node=subject)
$$;

CREATE OR REPLACE FUNCTION hr_validate_reporting_graph() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT FROM hr_approved_reporting_corrections c JOIN hr_reporting_intervals r ON r.id=c.assignment_id
               WHERE NOT c.span <@ r.valid_during)
       OR EXISTS (SELECT FROM hr_effective_reporting r WHERE NOT
            hr_reporting_employment_covers(r.reporting_manager_id,lower(r.valid_during),upper(r.valid_during))) THEN
        RAISE check_violation USING MESSAGE='Reporting manager employment does not cover the reporting interval';
    END IF;
    IF EXISTS (SELECT FROM hr_effective_reporting r WHERE
        hr_reporting_cycle(r.subject_id,r.reporting_manager_id,r.valid_during)) THEN
        RAISE check_violation USING MESSAGE='Reporting hierarchy would contain a cycle';
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION hr_guard_reporting_correction() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_catalog AS $$
DECLARE c hr_reporting_corrections;
DECLARE revision integer;
BEGIN
    IF TG_TABLE_NAME='hr_reporting_corrections' THEN
        c:=NEW;
    ELSE
        SELECT * INTO STRICT c FROM hr_reporting_corrections WHERE id=NEW.correction_id;
        IF NEW.decision='withdrawn' THEN
            IF NEW.decided_by<>c.requested_by THEN RAISE check_violation; END IF;
            RETURN NEW;
        END IF;
        IF NEW.decided_by IN (c.subject_id,c.requested_by,c.original_manager_id,c.proposed_manager_id)
           OR NEW.reviewed_version<>c.employment_version
           OR NOT EXISTS (SELECT FROM employees WHERE id=NEW.decided_by AND lower(role)='hr' AND is_active)
        THEN RAISE check_violation USING MESSAGE='Independent HR review required'; END IF;
    END IF;
    SELECT employment_version INTO STRICT revision FROM hr_personnel
        WHERE id=c.personnel_id AND employee_id=c.subject_id FOR UPDATE;
    IF revision<>c.employment_version OR c.ends_before>hr_reporting_business_day()
       OR NOT EXISTS (SELECT FROM hr_reporting_intervals r WHERE r.id=c.assignment_id
           AND r.episode_id=c.episode_id AND r.subject_id=c.subject_id AND r.reporting_manager_id=c.original_manager_id
           AND daterange(c.starts_on,c.ends_before,'[)') <@ r.valid_during)
       OR EXISTS (SELECT FROM hr_reporting_corrections prior
            LEFT JOIN hr_reporting_correction_decisions d ON d.correction_id=prior.id
            WHERE prior.subject_id=c.subject_id AND prior.id<>c.id
              AND (d.decision='approved' OR (d.decision IS NULL AND prior.employment_version=revision))
              AND daterange(prior.starts_on,prior.ends_before,'[)') && daterange(c.starts_on,c.ends_before,'[)'))
    THEN RAISE check_violation USING MESSAGE='Stale or conflicting correction'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER correction_lock BEFORE INSERT ON hr_reporting_corrections
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();
CREATE TRIGGER correction_decision_lock BEFORE INSERT ON hr_reporting_correction_decisions
    FOR EACH STATEMENT EXECUTE FUNCTION hr_lock_reporting_graph();
CREATE TRIGGER validate_request BEFORE INSERT ON hr_reporting_corrections
    FOR EACH ROW EXECUTE FUNCTION hr_guard_reporting_correction();
CREATE TRIGGER validate_decision BEFORE INSERT ON hr_reporting_correction_decisions
    FOR EACH ROW EXECUTE FUNCTION hr_guard_reporting_correction();
CREATE TRIGGER validate_corrected_graph AFTER INSERT ON hr_reporting_correction_decisions
    FOR EACH STATEMENT EXECUTE FUNCTION hr_validate_reporting_graph();
-- Compute the scope again at read and decision time, including moves within the interval.
CREATE FUNCTION hr_reporting_review_departments(assignment integer, proposed integer, first_day date, end_day date)
RETURNS integer[] LANGUAGE sql STABLE SET search_path=public,pg_catalog AS $$
    WITH original AS (SELECT * FROM hr_reporting_intervals WHERE id=assignment),
    managers AS (SELECT proposed AS id UNION SELECT reporting_manager_id FROM original),
    placements AS (
        SELECT p.employee_id,x.department_id,x.effective_on,
               lead(x.effective_on,1,e.ends_before) OVER (PARTITION BY e.id ORDER BY x.effective_on) AS until
        FROM managers m JOIN hr_personnel p ON p.employee_id=m.id
        JOIN hr_employment_episodes e ON e.personnel_id=p.id
        JOIN hr_employment_placements x ON x.episode_id=e.id
    )
    SELECT array_agg(DISTINCT department ORDER BY department) FROM (
        SELECT subject_department_id AS department FROM original
        UNION SELECT manager_department_id FROM original
        UNION SELECT department_id FROM placements
            WHERE effective_on<end_day AND (until IS NULL OR until>first_day)
        UNION SELECT h.department_id FROM managers m LEFT JOIN employee_employment h ON h.employee_id=m.id
            WHERE NOT EXISTS (SELECT FROM placements x WHERE x.employee_id=m.id AND x.effective_on<=first_day
                AND (x.until IS NULL OR x.until>first_day))
    ) departments
$$;
COMMIT;
