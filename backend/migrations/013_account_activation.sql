BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS public.account_activations (
    employee_id integer PRIMARY KEY REFERENCES public.employees(id) ON DELETE CASCADE,
    token_digest varchar(64) NOT NULL UNIQUE CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    activate_account boolean NOT NULL
);
COMMIT;
