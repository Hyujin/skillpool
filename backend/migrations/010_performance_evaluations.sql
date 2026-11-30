BEGIN;
SET LOCAL search_path = public, pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS ppr_templates (
    track text NOT NULL CHECK (track IN ('employee','manager','project')),
    version integer NOT NULL CHECK (version > 0),
    criteria jsonb NOT NULL CHECK (jsonb_typeof(criteria) = 'array'),
    created_by integer REFERENCES employees(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (track, version)
);

CREATE TABLE IF NOT EXISTS ppr_project_reviewers (
    project_id integer PRIMARY KEY REFERENCES projects(id),
    reviewer_id integer NOT NULL REFERENCES employees(id),
    designated_by integer NOT NULL REFERENCES employees(id),
    designated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ppr_individual_reviewers (
    subject_id integer PRIMARY KEY REFERENCES employees(id),
    reviewer_id integer NOT NULL REFERENCES employees(id),
    designated_by integer NOT NULL REFERENCES employees(id),
    designated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (subject_id <> reviewer_id)
);

CREATE TABLE IF NOT EXISTS ppr_evaluations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    track text NOT NULL,
    subject_id integer NOT NULL REFERENCES employees(id),
    subject_name text NOT NULL,
    reviewer_id integer NOT NULL REFERENCES employees(id),
    reviewer_authority text NOT NULL CHECK (reviewer_authority IN ('project_manager','line_manager','area_head')),
    project_id integer REFERENCES projects(id),
    project_name text,
    assignment_id integer REFERENCES employee_projects(id),
    period_key text NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL CHECK (period_end >= period_start),
    template_version integer NOT NULL,
    status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN (
        'DRAFT','SUBMITTED','UNDER_REVIEW','ADJUSTMENT_PENDING_RESPONSE','FINAL_REVIEW','FINALIZED_LOCKED')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    supersedes_id bigint UNIQUE REFERENCES ppr_evaluations(id),
    self_assessment jsonb,
    review jsonb,
    response text,
    discussion jsonb,
    final_decision text,
    final_score numeric(4,2) CHECK (final_score BETWEEN 1 AND 5),
    created_at timestamptz NOT NULL DEFAULT now(),
    finalized_at timestamptz,
    CHECK (subject_id <> reviewer_id),
    CHECK (track <> 'project' OR (project_id IS NOT NULL AND assignment_id IS NULL)),
    CHECK ((status = 'FINALIZED_LOCKED') = (finalized_at IS NOT NULL AND final_score IS NOT NULL AND final_decision IS NOT NULL)),
    FOREIGN KEY (track, template_version) REFERENCES ppr_templates(track, version)
);

CREATE UNIQUE INDEX IF NOT EXISTS ppr_initial_review
ON ppr_evaluations (track, (CASE WHEN track = 'project' THEN project_id ELSE subject_id END), period_key)
WHERE supersedes_id IS NULL;
CREATE INDEX IF NOT EXISTS ppr_subject_history ON ppr_evaluations(subject_id, id DESC);
CREATE INDEX IF NOT EXISTS ppr_reviewer_queue ON ppr_evaluations(reviewer_id, id DESC) WHERE status <> 'DRAFT';

CREATE TABLE IF NOT EXISTS ppr_audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    evaluation_id bigint NOT NULL REFERENCES ppr_evaluations(id),
    actor_id integer NOT NULL REFERENCES employees(id),
    action text NOT NULL,
    from_status text,
    to_status text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ppr_audit_history ON ppr_audit_events(evaluation_id, id);

CREATE OR REPLACE FUNCTION ppr_reject_locked_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Performance history is immutable';
END;
$$;
DROP TRIGGER IF EXISTS ppr_locked_edit ON ppr_evaluations;
CREATE TRIGGER ppr_locked_edit BEFORE UPDATE OR DELETE ON ppr_evaluations
FOR EACH ROW WHEN (OLD.status = 'FINALIZED_LOCKED') EXECUTE FUNCTION ppr_reject_locked_edit();
DROP TRIGGER IF EXISTS ppr_audit_immutable ON ppr_audit_events;
CREATE TRIGGER ppr_audit_immutable BEFORE UPDATE OR DELETE ON ppr_audit_events
FOR EACH ROW EXECUTE FUNCTION ppr_reject_locked_edit();
DROP TRIGGER IF EXISTS ppr_template_immutable ON ppr_templates;
CREATE TRIGGER ppr_template_immutable BEFORE UPDATE OR DELETE ON ppr_templates
FOR EACH ROW EXECUTE FUNCTION ppr_reject_locked_edit();

INSERT INTO ppr_templates(track, version, criteria) VALUES
('employee', 1, '[
  {"key":"quality","label":"Work quality and attributable defects","weight":25},
  {"key":"delivery","label":"Delivery and individual contributions","weight":20},
  {"key":"collaboration","label":"Communication and collaboration","weight":20},
  {"key":"learning","label":"Upskilling, reskilling, and applied learning","weight":15},
  {"key":"initiative","label":"Initiative, innovation, and problem solving","weight":10},
  {"key":"accountability","label":"Reliability and professional accountability","weight":10}]'),
('manager', 1, '[
  {"key":"delivery","label":"Team delivery and operational performance","weight":20},
  {"key":"development","label":"People development, coaching, and retention","weight":20},
  {"key":"capacity","label":"Resource planning and capacity management","weight":15},
  {"key":"leadership","label":"Leadership, communication, and conflict resolution","weight":15},
  {"key":"risk","label":"Quality, risk, and escalation management","weight":15},
  {"key":"stakeholders","label":"Stakeholder management and business outcomes","weight":10},
  {"key":"improvement","label":"Process improvement and innovation","weight":5}]'),
('project', 1, '[
  {"key":"timeline","label":"Timeliness and milestone adherence","weight":20},
  {"key":"quality","label":"Quality, integration defects, and production incidents","weight":25},
  {"key":"budget","label":"Budget adherence and cost optimization","weight":15},
  {"key":"scope","label":"Scope and requirements fulfillment","weight":15},
  {"key":"risk","label":"Risk, issue, and dependency management","weight":10},
  {"key":"stakeholders","label":"Stakeholder satisfaction and communication","weight":10},
  {"key":"improvement","label":"Process improvement and innovation","weight":5}]')
ON CONFLICT (track, version) DO NOTHING;
COMMIT;
