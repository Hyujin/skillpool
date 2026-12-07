BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE SEQUENCE hr_employee_number_seq AS bigint NO CYCLE;

-- One unique key arbitrates both legacy writes and HR issuance. Retain claims
-- even when a legacy number is removed, so a prior number cannot be recycled.
CREATE TABLE hr_employee_number_claims (
    number_key varchar(40) PRIMARY KEY CHECK (number_key = lower(number_key)),
    personnel_id integer UNIQUE REFERENCES hr_personnel(id),
    episode_id integer UNIQUE REFERENCES hr_employment_episodes(id),
    issued_by integer REFERENCES employees(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((personnel_id IS NULL AND episode_id IS NULL AND issued_by IS NULL)
        OR (personnel_id IS NOT NULL AND episode_id IS NOT NULL AND issued_by IS NOT NULL
            AND number_key ~ '^emp-[0-9]{6,}$'))
);

-- Exclude concurrent legacy writes until existing keys and the trigger are both
-- registered. Pre-existing case collisions require an explicit data decision.
LOCK TABLE employee_employment IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (
        SELECT FROM employee_employment WHERE employee_number IS NOT NULL
        GROUP BY lower(employee_number) HAVING count(*) > 1
    ) THEN
        RAISE unique_violation USING MESSAGE='Existing employee numbers collide case-insensitively';
    END IF;
END;
$$;

INSERT INTO hr_employee_number_claims(number_key)
SELECT lower(employee_number) FROM employee_employment WHERE employee_number IS NOT NULL;

CREATE FUNCTION hr_claim_legacy_employee_number() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
BEGIN
    IF NEW.employee_number IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND lower(NEW.employee_number) IS NOT DISTINCT FROM lower(OLD.employee_number) THEN
        RETURN NEW;
    END IF;
    INSERT INTO hr_employee_number_claims(number_key) VALUES (lower(NEW.employee_number));
    RETURN NEW;
END;
$$;

-- AFTER guarantees a skipped INSERT ... ON CONFLICT cannot leave a claim.
CREATE TRIGGER hr_claim_legacy_employee_number
    AFTER INSERT OR UPDATE OF employee_number ON employee_employment
    FOR EACH ROW EXECUTE FUNCTION hr_claim_legacy_employee_number();

CREATE TRIGGER hr_employee_number_claims_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON hr_employee_number_claims
    FOR EACH STATEMENT EXECUTE FUNCTION hr_reject_audit_mutation();

CREATE FUNCTION hr_issue_employee_number(person integer, episode integer, actor integer) RETURNS text
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE
    serial text;
    candidate text;
BEGIN
    -- The personnel lock serializes commencement and its number allocation.
    PERFORM id FROM hr_personnel WHERE id=person FOR UPDATE;
    IF NOT EXISTS (SELECT 1 FROM hr_employment_episodes WHERE id=episode AND personnel_id=person)
        OR EXISTS (SELECT 1 FROM hr_employment_episodes WHERE personnel_id=person AND id<>episode) THEN
        RAISE check_violation USING MESSAGE='Employee number requires first employment commencement';
    END IF;

    SELECT upper(number_key) INTO candidate FROM hr_employee_number_claims WHERE personnel_id=person;
    IF FOUND THEN
        RETURN candidate;
    END IF;

    LOOP
        serial := nextval('hr_employee_number_seq')::text;
        candidate := 'EMP-' || lpad(serial, greatest(6, length(serial)), '0');
        INSERT INTO hr_employee_number_claims(number_key, personnel_id, episode_id, issued_by)
        VALUES (lower(candidate), person, episode, actor)
        ON CONFLICT (number_key) DO NOTHING;
        IF FOUND THEN
            RETURN candidate;
        END IF;
    END LOOP;
END;
$$;
COMMIT;
