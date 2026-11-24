# Optional local Gemma analyst

Phase 2 adds `POST /manager/projects/{id}/recommendations/analysis` and an
explicit **Analyze with Gemma** button. No analysis runs on project save or
recommendation generation. Neither analysis nor matching writes PostgreSQL,
creates assignments, changes capacity, installs models, or calls a cloud API.
No schema migration is required.

## Request and response

First call the existing recommendation endpoint. Its additive
`criteria_fingerprint` binds normalized request criteria, scoring configuration,
and algorithm version. Its existing `workforce_fingerprint` binds the safe
workforce snapshot. Send both back with the SAME criteria:

```json
{
  "expected_version": 1,
  "staffing_index": 0,
  "required_allocation": 50,
  "limit": 10,
  "required_certifications": [],
  "workforce_fingerprint": "<64 lowercase hex characters from recommendations>",
  "criteria_fingerprint": "<64 lowercase hex characters from recommendations>"
}
```

An available response includes project/version/fingerprint identity, model
`gemma3:4b`, measured `latency_ms`, and:

```json
{
  "status": "available",
  "analysis": {
    "overall_assessment": {
      "text": "1 eligible employees for 2 requested positions; recommendations are advisory.",
      "evidence_refs": ["P.coverage"]
    },
    "candidate_insights": [
      {
        "candidate_id": "C01",
        "employee_id": 123,
        "strengths": [{"text": "Recorded skill evidence...", "evidence_refs": ["C01.skill1"]}],
        "cautions": [{"text": "Recorded data requires confirmation...", "evidence_refs": ["C01.quality"]}]
      }
    ],
    "staffing_gaps": [{"text": "The current eligible pool is short by 1 positions.", "evidence_refs": ["P.gap"]}],
    "clarification_questions": [{"text": "Confirm the recorded skill requirements for this staffing role.", "evidence_refs": ["P.scope"]}]
  }
}
```

This is an illustrative excerpt; the actual response also includes identity and
latency fields. Internal employee IDs appear only in the authorized API response,
not in the model prompt. The frontend resolves names from existing matching
results. Ollama receives opaque C01…C10 aliases only.

Model failure, timeout, busy worker, oversized input/output or invalid evidence
returns HTTP 200 with `status: unavailable`, `analysis: null`, and
`message: "AI analysis unavailable."`. Existing deterministic results remain
unchanged. Authorization uses the existing 401/403/404 rules. Stale project,
workforce or criteria returns 409 and requires a fresh matching request.

## Grounding and privacy

Gemma selects emphasis using typed evidence references. It does not produce
unchecked factual prose. The server rejects invented/duplicate/reordered
candidate IDs, unknown references, cross-candidate references, wrong evidence
types, unsupported assessments/questions, and extra fields. It renders approved
references from the original facts after validation. This controlled format is
intentional: a reference accompanying arbitrary prose would not prove that the
prose is true.

The overall coverage classification, eligibility, ranking, technical scores,
capacity and evidence remain deterministic. Gemma chooses which documented
strengths/cautions to emphasize and which supported clarification questions to
ask. Candidate order is validated against the original shortlist. There are no
tools or action fields.

The bounded shortlist includes eligible candidates first, then near matches to
a maximum of ten. Project dates, canonical skill IDs/proficiencies, minimum
seniority, required allocation, deterministic scores and structured evidence are
sent. Skill/experience evidence means recorded database facts, not independent
qualification verification.

The prompt excludes employee names, emails, job titles, office/address text,
private HR fields, leave categories/reasons, project/client names/descriptions,
free-text staffing roles, certification names and employee-entered gap text.
Even skill labels are replaced by catalog IDs. Untrusted source text is kept
outside the inference boundary rather than treated as instructions. Server-
rendered evidence text is escaped by React; raw model output is never displayed.
No prompts, raw outputs, credentials or staffing facts are logged by this code.

## Database lifetime and freshness

Analysis uses its own short-lived, read-only REPEATABLE READ session factory.
Authentication/role checks complete and close their session. A fresh snapshot
reuses the deterministic engine and checks both supplied fingerprints. That
session closes before the inference concurrency slot or HTTP request begins.
No request-scoped `get_db` transaction spans inference.

After inference (including failures), authorization is checked again and
recommendations are recomputed in fresh read-only sessions. Any revision,
workforce or scoring-criteria mismatch rejects the analysis. No database locks,
transactions or connections are retained while Ollama generates output. Results
are still point-in-time observations, not reservations.

## Local transport and limits

- Literal `127.0.0.1:11434`, native `/api/chat`, fixed `gemma3:4b`.
- Direct standard-library HTTP connection: no environment proxies, DNS endpoint
  resolution, redirects, credentials, downloads, fallback models or providers.
- JSON-schema constrained output, temperature 0, fixed seed 42.
- Maximum ten candidates and twelve skill criteria; oversized analysis fails
  gracefully instead of truncating unreported evidence.
- Maximum serialized request 24,000 bytes; response 65,536 bytes; output 1,024
  tokens; context option 8,192; `keep_alive: 0` releases the model afterward.
- Connection timeout up to five seconds; total HTTP deadline defaults to 60
  seconds. `GEMMA_TIMEOUT_SECONDS` may configure 1–120 seconds.
- One inference per API worker, with nonblocking admission. Other requests receive
  unavailable rather than holding DB sessions in a queue. This is not a global
  cross-worker limit; use a single worker for this local prototype, or configure
  shared admission/runtime capacity before a multi-worker deployment.
- Canceling the browser action aborts the client request and ignores its late
  result. It does not guarantee immediate cancellation of already-running model
  computation; the bounded server deadline still applies.

The installed model is used as-is. Start the existing Ollama runtime manually
if needed; this feature does not start/install/replace it. Cold-load latency and
shared CPU/GPU pressure can make the optional analyst unavailable without
affecting deterministic matching.

## Verification

Automated tests mock Ollama. They cover structured validation, privacy/injection
exclusion, transport failures/redirects/size/time bounds, concurrency admission,
authorization, stale facts before/after inference, and absence of checked-out
database connections during the mocked call. Mutation cases use new databases
on explicitly disposable PostgreSQL 17 only. Frontend tests cover explicit
generation, separate display, unavailable errors, cancellation and late/stale
responses. Existing recommendation/project regression suites remain included.

For local read-only integration, obtain recommendations for an owned existing
project, then click **Analyze with Gemma**. Refresh recommendations after a 409.
No save is needed. Never send a client's arbitrary candidate facts to this API;
it always retrieves and validates its own facts.

## Observed verification results

- Full disposable PostgreSQL 17 backend suite: **431 passed, 0 failed, 1 skipped**
  (Windows symlink privileges unavailable).
- Focused final analyst suite: **42 passed**; these overlap the full suite.
- Frontend suite: **62 passed**. ESLint, TypeScript/Vite build and diff checks pass.
- An initial real fictional two-candidate call took **20,328 ms** but returned an
  unsupported overall selection. Validation rejected it without displaying the
  output. The JSON schema was tightened to pin the already-determined assessment
  and constrain evidence references before generation.
- The final real call to installed Ollama **0.40.16 / gemma3:4b** took **14,828 ms**
  and passed validation: two candidate insights, one staffing gap, no additional
  clarification questions selected. Both real calls used fictional pseudonyms,
  no database reads or employee identities, and the configured limits.
- PostgreSQL-enforced read-only integration against existing demo project 17
  returned 6 eligible and 86 near matches at 50% allocation. The analyst pipeline
  processed a ten-candidate pseudonymous shortlist with Ollama mocked, and
  rejected changed criteria with 409 before calling the model. Its serialized
  ten-candidate request was **16,420 bytes**, within the 24,000-byte bound.
- Development remained at **28 tables / 4,053 records**. No existing test database
  was accessed, and no development records were seeded, reconciled or mutated.

Real latency/validity for a ten-candidate prompt has not been benchmarked; the
two-candidate result does not establish that performance. Validation remains
mandatory on every call, and an unavailable result is an expected safe outcome.
## Conversational AI Analyst

The Gemma panel in Manager Staffing uses `POST /manager/projects/{project_id}/analyst/turns`.
Send the recommendation criteria and both fingerprints, plus a bounded
`question`, UUID `client_turn_id`, and optional `conversation_id` and
`reply_to_message_id`. The response binds the project version and fingerprints
to the conversation, client turn, and AI message IDs, and includes a status,
summary, details, suggested follow-ups, and an optional hypothetical allocation.
The one-shot analysis endpoint remains available.

The application resolves questions into supported intents and sends only the
intent and pseudonymous, allowlisted evidence to local Gemma. The server
validates the selected evidence references and renders factual statements.
Allocation hypotheticals rerank the same read-only workforce snapshot with a
validated percentage. They leave saved criteria and current recommendations
intact. Salary-grade ranking and budget estimates are currently unsupported.

Conversation context expires after 30 idle minutes or 20 turns, with at most
128 live conversations per API process. A restart clears conversation context.
Each completed turn keeps a compact analytical context with its resolved intent,
scope, topic, evidence identity, and optional employee and highlighted skill IDs.
Follow-ups use that context and current verified facts before generic keyword
routing. Candidate simplifications describe matched and unmet targets for the
selected role. Workforce skill-gap follow-ups use the full ordered diagnostics,
with ties ordered by skill ID. Ambiguous names require clarification.
The browser keeps the visible transcript in the selected project workspace.
Use a single API worker for this process-local deployment. A shared ephemeral
store and inference admission would be needed to support multiple workers.
The Staffing UI has no certification inputs. The prior inputs were temporary
per-run values and the existing certification API remains available.
## Staffing refinements

Staffing shows the shortlist independently of Gemma and requests an automatic
overview once per evidence identity in the current workspace. Blocker counts
come from all evaluated employees, with each employee counted once per
category. Sourcing guidance uses current headcount coverage and verified
scheduling blockers and leaves external hiring decisions to the manager.

`POST /manager/projects/{id}/analyst/turns` can return a temporary proposal.
Only recognized operations and catalog IDs reach Gemma. Suggestions cover whole
allocation percentages, explicit required or preferred skills and proficiency,
preferred seniority, and fewer important-period conflicts. Ambiguous skills,
unsupported criteria, and grade or cost calculations require clarification or
receive a limitation response. Saved hard requirements are preserved.

`POST /manager/projects/{id}/recommendations/refinements` accepts a confirmed
proposal tied to the original and active evidence. It rechecks ownership,
version and fingerprints, and compares both rankings from one snapshot.
Temporary requirements add eligibility gates. Soft order is matched preferred
skill count, recorded proficiency across those skills, preferred seniority
attainment, then important-period conflict
days, followed by the existing technical score, minimum capacity, and employee
ID. Near matches retain hard-gap count first. Technical scores remain based on
the saved role. Ranking deltas are limited to the returned shortlists.
