-- Add manager read cursors without changing invitations or messages.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path = public, pg_catalog, pg_temp;
CREATE TABLE IF NOT EXISTS invitation_read_cursors (
 invitation_id bigint NOT NULL REFERENCES project_invitations(id) ON DELETE CASCADE,
 reader_id integer NOT NULL REFERENCES employees(id),
 last_read_message_id bigint NOT NULL REFERENCES project_invitation_messages(id) ON DELETE CASCADE,
 PRIMARY KEY (invitation_id, reader_id)
);
COMMIT;
