-- One-time additive migration. Run with psql -v ON_ERROR_STOP=1.
-- Take a verified backup and pause Manager writes; restart every API worker
-- with the version-aware backend before resuming writes.
-- Do not use init_db.py to upgrade existing tables.
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.projects
    ADD COLUMN version INTEGER NOT NULL DEFAULT 1;

ALTER TABLE public.projects
    ADD CONSTRAINT ck_project_version_positive CHECK (version >= 1);

COMMIT;
