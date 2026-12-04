BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

CREATE SEQUENCE hr_intake_reference_seq AS bigint NO CYCLE;

-- A reservation covers the generated namespace across departments. Historical
-- duplicates in different departments still follow the existing uniqueness rule.
CREATE TABLE hr_intake_reference_reservations (
    reference varchar(40) PRIMARY KEY,
    generated boolean NOT NULL
);

-- Serialize backfill and trigger installation against existing writers.
LOCK TABLE hr_personnel IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO hr_intake_reference_reservations(reference, generated)
SELECT DISTINCT intake_reference, false
FROM hr_personnel
WHERE intake_reference ~ '^HR-[0-9]{4}-[0-9]{6,}$';

CREATE FUNCTION hr_assign_intake_reference() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE
    stamp text := to_char(clock_timestamp() AT TIME ZONE 'Asia/Manila', 'YYYY');
    serial text;
    candidate text;
BEGIN
    IF NEW.intake_reference IS NULL THEN
        LOOP
            serial := nextval('hr_intake_reference_seq')::text;
            candidate := 'HR-' || stamp || '-' || lpad(serial, greatest(6, length(serial)), '0');
            INSERT INTO hr_intake_reference_reservations(reference, generated)
            VALUES (candidate, true) ON CONFLICT DO NOTHING;
            IF FOUND THEN
                NEW.intake_reference := candidate;
                EXIT;
            END IF;
        END LOOP;
    ELSIF NEW.intake_reference ~ '^HR-[0-9]{4}-[0-9]{6,}$' THEN
        INSERT INTO hr_intake_reference_reservations(reference, generated)
        VALUES (NEW.intake_reference, false) ON CONFLICT DO NOTHING;
        IF EXISTS (
            SELECT 1 FROM hr_intake_reference_reservations
            WHERE reference=NEW.intake_reference AND generated
        ) THEN
            RAISE unique_violation USING MESSAGE='Intake reference is already reserved',
                CONSTRAINT='hr_intake_reference_reservations_pkey';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER hr_assign_intake_reference BEFORE INSERT ON hr_personnel
    FOR EACH ROW EXECUTE FUNCTION hr_assign_intake_reference();

CREATE FUNCTION hr_preserve_intake_reference() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.intake_reference IS DISTINCT FROM OLD.intake_reference THEN
        RAISE check_violation USING MESSAGE='Intake references are immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER hr_preserve_intake_reference BEFORE UPDATE OF intake_reference ON hr_personnel
    FOR EACH ROW EXECUTE FUNCTION hr_preserve_intake_reference();
COMMIT;
