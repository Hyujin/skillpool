-- Adds assignment conversion provenance and explicit date consent. No backfill.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path = public, pg_catalog, pg_temp;
ALTER TABLE employee_projects ADD COLUMN IF NOT EXISTS source_invitation_id bigint;
DO $migration$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='employee_projects'::regclass
                AND conname='fk_employee_projects_source_invitation') THEN
   ALTER TABLE employee_projects ADD CONSTRAINT fk_employee_projects_source_invitation
     FOREIGN KEY (source_invitation_id) REFERENCES project_invitations(id);
 END IF;
END
$migration$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_employee_projects_source_invitation ON employee_projects(source_invitation_id);
CREATE TABLE IF NOT EXISTS invitation_assignment_proposals (
 invitation_id bigint PRIMARY KEY REFERENCES project_invitations(id) ON DELETE CASCADE,
 proposal_id uuid NOT NULL UNIQUE,
 project_version integer NOT NULL CHECK (project_version > 0),
 start_date date NOT NULL,
 end_date date NOT NULL CHECK (end_date >= start_date),
 accepted_at timestamptz
);
COMMIT;
