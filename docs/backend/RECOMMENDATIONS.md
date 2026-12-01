# Manager employee recommendations — Phase 1

Optional Phase 2 local analysis is documented in [GEMMA_ANALYST.md](GEMMA_ANALYST.md).

The saved Manager project offers **Find Suitable Employees**. Results are
generated only on demand and are advisory. This phase does not call Gemma,
create assignments, reserve capacity, or persist results. No migration is needed
on the populated development database after migrations 001 and 002.

## API

`POST /manager/projects/{project_id}/recommendations`

Requires an active Project Manager account and ownership through `created_by`.
The Systems Administrator role does not grant recommendation access. The workforce
scope is the internal active workforce, not private HR records or only direct
reports. Inactive/suspended/separated/on-leave employment is not returned.
An active account with missing employment data can appear only as a near match.

Example request (use the actual version and an owned project's role index):

```json
{
  "expected_version": 1,
  "staffing_index": 0,
  "required_allocation": 50,
  "limit": 10,
  "required_certifications": []
}
```

Optional explicit certificates use exact, case-insensitive title AND issuer:
`[{"title":"Certificate title","issuer":"Issuer name"}]`. The API supports ten;
the UI offers one optional certificate. No certificate is inferred from a role.
Required certificates must have been issued by project start and remain valid
through project end. Null expiry is accepted but explicitly flagged as unverified.

Responses contain `project_id`, `project_version`, `generated_at`,
`algorithm_version`, `workforce_fingerprint`, `staffing_role`,
`required_allocation`, `effective_weights`, `eligible_count`, `near_match_count`,
`evaluated_count`, `candidates`, `near_matches`, and policy `warnings`.
Each list is independently bounded by `limit` (1–50). Candidate counts describe
the complete evaluated workforce, not just the displayed shortlist.

Illustrative response excerpt (identifying fields omitted here):

```json
{
  "project_id": 17,
  "project_version": 1,
  "algorithm_version": "workforce-role-v2",
  "staffing_role": "Engineer",
  "required_allocation": 50,
  "effective_weights": {"skills": 0.6315789474, "experience": 0.2105263158, "seniority": 0.1578947368},
  "eligible_count": 6,
  "near_match_count": 86
}
```

Candidate fields include display name, job title, seniority and office;
technical `score` and component percentages; skill evidence with recorded
proficiency/experience and minimum requirements; `missing_requirements`;
minimum/average capacity; approved/pending overlap counts and important-period
conflicts; scheduling warnings and data-quality flags. The counts above were
observed on seeded project 17, role index 0 at 50%; role labels and other
criteria in this excerpt are illustrative. Do not assume that project is owned
by demo.employee001: its two owned demo projects are 7 and 15.

Missing/invalid versions and request bounds return 422; stale versions return
409; inaccessible projects return 404; unauthenticated/non-manager requests
return 401/403. A version check occurs before workforce retrieval, within the
facts snapshot, and again after ranking. Empty/closed/malformed requirements
return a useful 422. The three-year horizon bounds calendar computation.

## Matching policy

Project technologies are overview data. For a legacy role with project-level
skill records and no role skill list, matching returns 422 until a manager
reviews that role. Add its skills explicitly or save an empty list to confirm
that no skills are required. Existing project skill records are preserved.
Role skills live in the versioned project brief under `staffing[].skills`.
Role-specific minimum experience can be recorded with a skill. Legacy minimum
experience on a project-level skill stays in the project projection for review.
No database migration is required.

- Only employment-eligible employees who are not already assigned to this
  project can be eligible. Missing hire/status data, late hire, or separation
  before project completion produce hard gaps.
- The selected staffing role supplies its own mandatory and preferred skills.
  Mandatory skills must meet proficiency and any role-specific minimum
  experience. Preferred gaps lower technical suitability without
  disqualifying a candidate. Proficiency uses Beginner=1 through Expert=4.
- Role skill contributions are weighted 2 for mandatory, 1 for preferred;
  each contribution is `min(actual_level / required_level, 1)`.
- Experience contributions use recorded skill years divided by an explicit
  minimum, or a configurable five-year scoring benchmark, capped at 1. The
  benchmark is a ranking policy, not an invented project eligibility minimum.
- Junior/Mid/Senior/Lead/Principal use ordered levels. Meeting or exceeding the
  requested minimum receives full seniority contribution; Any disables it.
  Free-text role/job-title equivalence is never inferred.
- Remote accepts explicit REMOTE/HYBRID work preference; Hybrid requires HYBRID;
  Onsite accepts ONSITE/HYBRID. Current arrangement is the fallback when a
  preference is absent. Hybrid/Onsite must match the active employee office's
  city/code/name exactly, ignoring case. Free text and relocation willingness
  do not establish an unconfirmed office match.
- Capacity is computed per weekday across the saved project's entire date
  window, using overlapping assignments and approved unavailability. Declared
  earliest availability is also respected. Current capacity percentage is not
  retrieved or treated as a substitute for dated scheduling.
- Assignments sum only on overlapping days. Approved leave makes that day
  unavailable; duplicate leave dates are unioned, never double-counted with
  allocations. Pending requests produce warnings, not confirmed loss of capacity.
  Unknown overlapping allocation/status/dates and over-allocation require
  confirmation and conservatively reserve their uncertain interval as unavailable.
- Eligibility requires requested allocation on **every** project working day.
  A single approved leave day can therefore exclude a strict full-window match.
  Important-period conflicts are shown separately; leave never reduces skill
  scores or implies poor reliability.
- Missing availability declarations require confirmation. Old declarations
  (>7 days) are flagged. All availability is a point-in-time estimate; request
  a fresh result before any future staffing operation.
- PPR is entirely neutral in this phase. No missing rating penalty, rating
  inference, or persisted proficiency adjustment is performed.

Base weights: skills 60, experience 20, seniority 15, explicitly required
certifications 5. Absent criteria are removed and applicable weights normalized.
The technical score is the weighted sum on a 0–100 scale. Eligible results sort
by descending technical score, then minimum available capacity, then ascending
employee ID. Near matches sort by number of hard gaps first, then the same key.
An employee can appear on several role shortlists; these are not a combined
team allocation plan. Ineligible accounts are not disclosed as near matches.

Optional environment configuration:

```text
MATCH_WEIGHT_SKILLS=60
MATCH_WEIGHT_EXPERIENCE=20
MATCH_WEIGHT_SENIORITY=15
MATCH_WEIGHT_CERTIFICATIONS=5
MATCH_EXPERIENCE_TARGET_YEARS=5
```

Weights must be finite/nonnegative; the experience target must be positive.
No positive applicable criterion returns 422; invalid configuration returns 503.

## Privacy, consistency and schema requirements

The repository uses explicit SQL allowlists. It never selects salary/grade,
compensation, private profiles, contact details, addresses, birth dates, leave
types/reasons, PPR notes, password hashes, or credential URLs/identifiers. Auth
continues to use the existing authentication dependency separately. Scheduling
uses leave dates/status only. No prompt, inference client, or external service
is involved.

The project and workforce facts are loaded in one PostgreSQL SELECT, giving a
consistent statement snapshot; there are no recommendation writes or locks.
The final version check rejects a project edit during ranking. The fingerprint
is deterministic across SQL row ordering and excludes sensitive fields. It is
not a reservation or a guarantee of unchanged availability after the response.

This repository uses the existing extended tables directly, avoiding a broad
HR ORM/schema change. Clean installations without those tables need separately
reviewed workforce schema provisioning. Never run the development seeder's
verification SQL as a production migration. No automatic migration or legacy
reconciliation is part of this feature.

## Local integration verification

1. Start the existing backend/frontend with their normal configuration.
2. Sign in as a Manager and open a saved project. Choose **Find Suitable
   Employees**, a staffing role, and required allocation. No save occurs.
3. Inspect eligible and near-match explanations; change allocation to compare.
4. Edit the project: old recommendations become outdated. Save, then refresh
   recommendations manually. A 409 offers **Reload saved project**; it does
   not overwrite an unsaved draft or retry a save with a different version.
5. For direct API verification, send the example POST with a valid bearer
   token in memory; do not print/store passwords or tokens in repository files.

For code-driven verification, override `get_db` with sessions bound to an engine
using `connect_args={"options":"-c default_transaction_read_only=on"}` and verify
`current_database()` and `SHOW transaction_read_only`. Run only recommendation
POSTs and existing GETs through that client. This server-enforced mode was used
for all development dataset evaluations; no records were seeded or reconciled.

Tests that create fixture data require a **new disposable PostgreSQL 17**
container and a separate port (never 5432/5433). Set POSTGRES_PASSWORD to that
container's password, TEST_POSTGRES_PORT to its mapped port,
TEST_DISPOSABLE_POSTGRES=1 and SEED_VERIFICATION_FRESH=1. Then from backend run:

```text
python -B -m pytest -q -p no:cacheprovider
```

These optional tests provision extended fixtures only inside the disposable
server. Frontend: `npm test`, `npm run lint`, `npm run build`.

## Read-only demonstration evaluation

The implementation was evaluated through the authenticated API on all 12 demo
projects and directly across all 53 staffing rows at 100% and 50% allocation
(106 combinations), with PostgreSQL-enforced read-only connections. Four
combinations returned eligible shortlists: project 17, role 0 had 5 eligible /
87 near matches at 100%, and 6 eligible / 86 near at 50%; role 1 had 5 / 87 and
7 / 85 respectively. Other combinations returned explainable near matches.

The sample manager's projects 7 and 15 currently return no eligible candidates:
project 7 returns 82 near matches per role, project 15 returns 92. This includes
some legacy active accounts whose employment information is missing, explicitly
flagged as near matches. Existing assignees and ineligible employment accounts
are excluded. Active demo projects start October 1, 2026, before the demo
availability declarations; recommendations evaluate the complete saved date
window rather than silently substituting today's date. The January?June 2027
planning projects also impose specific skills/work-location requirements.
These are dataset/strict-policy limitations, not permission to relax constraints,
change project dates, or regenerate employees. A future explicit staffing-start
option could support joining an already-running project, subject to approval.
