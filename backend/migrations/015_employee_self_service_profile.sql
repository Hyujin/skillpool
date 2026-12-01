BEGIN;
SET LOCAL lock_timeout = '5s';

-- Match the workforce seed schema on installations without profiles.
CREATE TABLE IF NOT EXISTS public.employee_profiles (
    employee_id integer PRIMARY KEY REFERENCES public.employees(id) ON DELETE CASCADE,
    preferred_name varchar(120),
    birth_date date,
    personal_email varchar(255),
    mobile_number varchar(40),
    emergency_contact_name varchar(150),
    emergency_contact_phone varchar(40),
    address_line1 varchar(255),
    address_line2 varchar(255),
    barangay varchar(120),
    city_municipality varchar(120),
    province varchar(120),
    region varchar(120),
    postal_code varchar(15),
    country varchar(80) DEFAULT 'Philippines',
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.employee_profiles
    ADD COLUMN IF NOT EXISTS professional_summary varchar(2000),
    ALTER COLUMN country DROP NOT NULL;

COMMIT;
