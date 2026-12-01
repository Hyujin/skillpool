# Employee self-service profile

Open **My Profile** in the Employee Workspace, then choose **Edit personal
details**. Active employees, Project Managers, and Systems Administrators can
manage their own details. Saving a changed name updates the signed-in identity
in the current workspace and on the next sign-in. Historical records that
capture a name at creation, such as existing evaluations, retain that snapshot.

## API

`GET /employees/me/profile` returns the caller's personal details. A caller
without a profile row still receives their account name and work email, with
other fields set to null. `PATCH /employees/me/profile` accepts a JSON object
containing only the fields to change and returns the saved profile. Omitted
fields retain their values. Optional null and blank values clear the field.

| Field | Storage | Validation |
|---|---|---|
| `full_name` | `employees.full_name` | Required when supplied, 150 characters |
| `work_email` | `employees.email` | Response only |
| `phone_number` | `employee_profiles.mobile_number` | Optional, up to 40 characters, 7–15 digits, leading plus and formatting separators allowed |
| `city` | `employee_profiles.city_municipality` | Optional, 120 characters |
| `province` | `employee_profiles.province` | Optional, 120 characters |
| `country` | `employee_profiles.country` | Optional, 80 characters |
| `residential_address` | `employee_profiles.address_line1` | Optional multiline street address, 255 characters |
| `professional_summary` | `employee_profiles.professional_summary` | Optional multiline text, 2,000 characters |

The address uses the existing primary address field. Supplemental legacy
address columns and other private profile data are preserved. Ineligible
accounts receive `401` or `403` through the existing authentication guard.
Invalid types, malformed JSON, and unknown fields receive `422` without
echoing submitted values. The response uses `Cache-Control: no-store`.
The employee ID comes from the authenticated account. A transaction
serializes updates for that employee and saves the name and changed profile
fields together. The write allowlist excludes account credentials, roles,
employment, compensation, seniority, identifiers, and office assignments.

## Deployment

Migration 015 is required for personal-detail reads and writes. It reuses
`employee_profiles` on existing installations and provisions the same shape
on fresh installations. It adds a nullable professional summary and permits
null country values. Existing profile rows and country defaults are preserved.
New self-service rows leave the country blank unless the employee supplies one.
The profile feature is independent of migration 014. When 015 is absent, the
profile API returns an actionable `503`. Apply it through the standard
versioned migration process once the target database rollout is authorized.
