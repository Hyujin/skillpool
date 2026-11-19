-- Additive migration. Apply with psql -v ON_ERROR_STOP=1 before opting in.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.analyst_segments (
    id uuid PRIMARY KEY,
    owner_id integer NOT NULL CHECK (owner_id > 0),
    project_id integer NOT NULL CHECK (project_id > 0),
    first_client_id uuid NOT NULL,
    project_version integer NOT NULL CHECK (project_version > 0),
    criteria_fingerprint text NOT NULL CHECK (criteria_fingerprint ~ '^[a-f0-9]{64}$'),
    workforce_fingerprint text NOT NULL CHECK (workforce_fingerprint ~ '^[a-f0-9]{64}$'),
    -- Provenance survives expiry of the predecessor.
    predecessor_id uuid UNIQUE CHECK (predecessor_id <> id),
    expires_at timestamptz NOT NULL,
    lease_token uuid,
    lease_until timestamptz,
    anchors bytea CHECK (octet_length(anchors) BETWEEN 1 AND 16384),
    active_message_id uuid,
    UNIQUE (owner_id, project_id, first_client_id),
    CHECK ((lease_token IS NULL) = (lease_until IS NULL))
);
CREATE INDEX analyst_segments_expiry ON public.analyst_segments (expires_at, id);

CREATE TABLE public.analyst_turns (
    segment_id uuid NOT NULL REFERENCES public.analyst_segments(id) ON DELETE CASCADE,
    client_id uuid NOT NULL,
    message_id uuid NOT NULL UNIQUE,
    ordinal smallint NOT NULL CHECK (ordinal BETWEEN 1 AND 20),
    context bytea NOT NULL CHECK (octet_length(context) BETWEEN 1 AND 16384),
    response bytea NOT NULL CHECK (octet_length(response) BETWEEN 1 AND 65536),
    PRIMARY KEY (segment_id, client_id),
    UNIQUE (segment_id, ordinal)
);

CREATE TABLE public.analyst_operation_receipts (
    segment_id uuid NOT NULL REFERENCES public.analyst_segments(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('rejected', 'continuation', 'refinement')),
    operation_id uuid NOT NULL,
    metadata bytea NOT NULL CHECK (octet_length(metadata) BETWEEN 1 AND 16384),
    response bytea CHECK (octet_length(response) BETWEEN 1 AND 65536),
    original_generated_at timestamptz,
    refined_generated_at timestamptz,
    PRIMARY KEY (segment_id, kind),
    UNIQUE (segment_id, operation_id),
    CHECK ((kind = 'continuation') = (response IS NOT NULL)),
    CHECK ((kind = 'refinement') = (original_generated_at IS NOT NULL)),
    CHECK ((kind = 'refinement') = (refined_generated_at IS NOT NULL))
);
COMMIT;
