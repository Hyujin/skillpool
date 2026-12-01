BEGIN;
SET LOCAL search_path = public, pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS ppr_reviewer_designation_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    designation_type text NOT NULL CHECK (designation_type IN ('individual', 'project')),
    subject_id integer REFERENCES employees(id),
    project_id integer REFERENCES projects(id),
    evaluation_period text NOT NULL CHECK (evaluation_period = 'all_periods'),
    review_types text[] NOT NULL,
    previous_reviewer_id integer REFERENCES employees(id),
    new_reviewer_id integer NOT NULL REFERENCES employees(id),
    actor_id integer NOT NULL REFERENCES employees(id),
    occurred_at timestamptz NOT NULL,
    action text NOT NULL CHECK (action IN ('initial_designation', 'replacement')),
    CHECK ((action = 'initial_designation') = (previous_reviewer_id IS NULL)),
    CHECK (previous_reviewer_id IS DISTINCT FROM new_reviewer_id),
    CHECK (
        (designation_type = 'individual' AND subject_id IS NOT NULL AND project_id IS NULL
         AND review_types = ARRAY['employee_recurring', 'manager_recurring'])
        OR
        (designation_type = 'project' AND project_id IS NOT NULL AND subject_id IS NULL
         AND review_types = ARRAY['overall_project_recurring', 'overall_project_post_completion'])
    )
);

CREATE INDEX IF NOT EXISTS ppr_designation_history_individual
    ON ppr_reviewer_designation_history(subject_id, id DESC) WHERE subject_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ppr_designation_history_project
    ON ppr_reviewer_designation_history(project_id, id DESC) WHERE project_id IS NOT NULL;

CREATE OR REPLACE FUNCTION ppr_record_reviewer_designation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
    previous_id integer;
    employee_key integer;
    project_key integer;
    review_scope text[];
BEGIN
    IF TG_OP = 'UPDATE' THEN
        previous_id := OLD.reviewer_id;
        IF previous_id = NEW.reviewer_id THEN
            RETURN NEW;
        END IF;
    END IF;
    IF TG_ARGV[0] = 'individual' THEN
        employee_key := NEW.subject_id;
        review_scope := ARRAY['employee_recurring', 'manager_recurring'];
    ELSE
        project_key := NEW.project_id;
        review_scope := ARRAY['overall_project_recurring', 'overall_project_post_completion'];
    END IF;

    INSERT INTO public.ppr_reviewer_designation_history (
        designation_type, subject_id, project_id, evaluation_period, review_types,
        previous_reviewer_id, new_reviewer_id, actor_id, occurred_at, action
    ) VALUES (
        TG_ARGV[0], employee_key, project_key, 'all_periods', review_scope,
        previous_id, NEW.reviewer_id, NEW.designated_by, NEW.designated_at,
        CASE WHEN previous_id IS NULL THEN 'initial_designation' ELSE 'replacement' END
    );
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS ppr_record_individual_designation ON ppr_individual_reviewers;
CREATE TRIGGER ppr_record_individual_designation
    AFTER INSERT OR UPDATE ON ppr_individual_reviewers
    FOR EACH ROW EXECUTE FUNCTION ppr_record_reviewer_designation('individual');

DROP TRIGGER IF EXISTS ppr_record_project_designation ON ppr_project_reviewers;
CREATE TRIGGER ppr_record_project_designation
    AFTER INSERT OR UPDATE ON ppr_project_reviewers
    FOR EACH ROW EXECUTE FUNCTION ppr_record_reviewer_designation('project');

DROP TRIGGER IF EXISTS ppr_designation_history_immutable ON ppr_reviewer_designation_history;
CREATE TRIGGER ppr_designation_history_immutable
    BEFORE UPDATE OR DELETE OR TRUNCATE ON ppr_reviewer_designation_history
    FOR EACH STATEMENT EXECUTE FUNCTION ppr_reject_locked_edit();

COMMIT;
