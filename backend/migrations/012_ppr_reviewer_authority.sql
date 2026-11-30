BEGIN;
SET LOCAL search_path = public, pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';

ALTER TABLE ppr_evaluations DROP CONSTRAINT IF EXISTS ppr_evaluations_reviewer_authority_check;
ALTER TABLE ppr_evaluations DROP CONSTRAINT IF EXISTS ppr_evaluations_reviewer_authority_values;
ALTER TABLE ppr_evaluations ADD CONSTRAINT ppr_evaluations_reviewer_authority_values
    CHECK (reviewer_authority IN ('designated_reviewer','reporting_manager','project_manager','line_manager','area_head'));
COMMIT;
