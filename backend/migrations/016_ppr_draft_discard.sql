BEGIN;
SET LOCAL search_path = public, pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';

ALTER TABLE ppr_evaluations DROP CONSTRAINT ppr_evaluations_status_check;
ALTER TABLE ppr_evaluations ADD CONSTRAINT ppr_evaluations_status_check CHECK (status IN (
    'DRAFT','SUBMITTED','UNDER_REVIEW','ADJUSTMENT_PENDING_RESPONSE','FINAL_REVIEW','FINALIZED_LOCKED','DISCARDED'));

CREATE UNIQUE INDEX ppr_active_initial_review
ON ppr_evaluations (track, (CASE WHEN track = 'project' THEN project_id ELSE subject_id END), period_key)
WHERE supersedes_id IS NULL AND status <> 'DISCARDED';
DROP INDEX ppr_initial_review;

DROP INDEX ppr_reviewer_queue;
CREATE INDEX ppr_reviewer_queue ON ppr_evaluations(reviewer_id, id DESC)
WHERE status NOT IN ('DRAFT','DISCARDED');

DROP TRIGGER ppr_locked_edit ON ppr_evaluations;
CREATE TRIGGER ppr_locked_edit BEFORE UPDATE OR DELETE ON ppr_evaluations
FOR EACH ROW WHEN (OLD.status IN ('FINALIZED_LOCKED','DISCARDED')) EXECUTE FUNCTION ppr_reject_locked_edit();

COMMIT;
