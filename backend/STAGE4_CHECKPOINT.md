# Stage 4 working checkpoint

The latest independent audit showed that a plan could match the extracted contract after the extractor dropped a material part of the request. The implementation should preserve explicit uncertainty before routing and keep the shared pre-render gate.

Confirmed examples include volunteer-only requests widening to the full pool, date ranges using the full project window, omitted possessive subjects, lost ordinal references, upper bounds becoming exact scenarios, reversed negation, and replay replacing a second objective.

The repair records unhandled operations, population adjuncts, and time windows. It separates ordinal references from name matching, expands numeric predicate handling, and checks rendered subject IDs against the original bound request. A second round found that exact scenario rendering still accepted leftover conditions. Workforce simulation and scenario replay now require a complete supported command.

Final implementation verification passed 176 focused cases, including the original 125 and 51 new regressions. The full backend run on disposable PostgreSQL 17 passed 825 tests with 35 skips and the reserved live-Gemma test deselected. The frontend passed 112 tests. The current backend environment passed `pip check`.

The documented counterexamples and the fresh reproductions added to the suite are covered. Positive full-command checks now protect scenario simulation, scenario replay, and workforce eligibility counts. The remaining architectural risk is that flexible candidate, ranking, and typed retrieval routes still depend on recognizing unresolved language before their compatibility checks. The next audit should test whether a supported operation can still carry an unrecognized comparison term, subject modifier, or evidence restriction through those routes. Keep the reserved live-Gemma evaluation off until that boundary is established.

## Operation-contract repair

All eleven counterexamples in the next independent audit reproduced at the endpoint before editing. The shared gate now requires a complete ranking command, a covered typed lookup command, a bound operand for candidate evidence, and an explicit workforce capacity command for aggregate capacity. Model selections nominate operations within that boundary. Supported overall-fit comparisons reuse their bound ordered pair. Capacity predicates preserve suffix bounds and outer negation, and unfamiliar units and relative windows clarify.

Fresh probes exposed additional gaps in compound actions, out-of-scope evidence, name repair, and individual capacity. A strict operand check initially rejected established employee discovery and repairs because their routes bound names after request extraction. The request binder now uses those existing forms. It also shares the complete readiness subject and section grammar used by typed retrieval. The authenticated integration check now verifies that a ranking plus a records-disclosure instruction emits no staffing evidence, then verifies ordinary ranking and reply continuity separately.

The final backend revision passed 222 focused tests, including the original 176 and 46 new regressions. The conversation module passed 414 tests. The full backend suite on disposable PostgreSQL 17 passed 871 tests with 35 skips. The reserved live-Gemma test was explicitly deselected from both suites. `pip check` passed. All 112 frontend tests passed across two successful forked runs after the all-files threads runner twice timed out starting the ManagerDashboard worker.

The reproduced material cases now reject or execute with their preserved operands. Some valid paraphrases outside the complete supported command shapes still clarify. Candidate and historical follow-ups retain bounded contextual interpretation, so the repair needs independent review for unrecognized modifiers in those paths before a holdout decision.

## Final session and audit handoff

The interrupted parser edits were resumed in place. Two fictional HTTP probe sets exercised relaxed or waived skill targets, external certifications, single-skill criteria, project-event and nonworking-day capacity, half-time units, a historical ordinal with PTO removed, typed retrieval, ranking, and forced inference failure. The shared gate now blocks the reproduced evidence and time-window substitutions before rendering. The supported controls preserve predicate polarity with a yes-or-no suffix, same-role scenario replay, whole-project ordinal capacity, and ordered overall-fit comparison. A modified allocation scenario was rejected before inference while the exact 46% scenario retained its deterministic fallback.

Verification after the last source change passed 425 conversation tests and 882 full backend tests on disposable PostgreSQL 17, with zero failures. The full backend run skipped 35 opt-in seed and Windows symlink checks. Both runs explicitly deselected the reserved holdout. No frontend files changed during this session. The 112 frontend passes above are from the preceding operation-contract session. The canonical `backend/requirements.txt` is present and tracked. `git diff --check` reported no whitespace errors.

Files changed in this final session are `backend/app/modules/manager/execution_validation.py`, `backend/tests/test_conversation_context.py`, and this checkpoint. The validator and checkpoint are untracked in the working tree. Include the validator in the review revision because backend imports require it. The existing tracked edits to manager routing, retrieval, and authenticated integration tests are part of the preceding repair.

Remaining reproducible false rejection is the request “What if staffing allocation is 45% with the current role and full pool?” It clarifies at the complete-command gate. Unsupported semantics include edited eligibility criteria, alternate staffing windows, half-time capacity, and skill-specific comparison bases outside the supported overall-fit command. The next reviewer should probe the remaining contextual candidate and historical routes for unrecognized evidence modifiers. Check validator outcomes, factual profiles, and the active turn separately after every refusal. Keep the reserved holdout excluded.

Run the focused conversation suite from `backend` in PowerShell:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_conversation_context.py -k 'not live_grounded_presentation_comparison' --tb=short
```

Run the full suite from `backend`, using a dedicated PostgreSQL 17 instance initialized with database `teyvatcore_test` and user `portal_user`:

```powershell
$env:TEST_POSTGRES_PORT = '55438'
$env:POSTGRES_PASSWORD = '<disposable database password>'
$env:TEST_DISPOSABLE_POSTGRES = '1'
& .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -k 'not live_grounded_presentation_comparison' --tb=short
```

## Root-cause resolution

All six independent findings reproduced through the HTTP endpoint before the repair. Candidate renderers had implicit operands for the saved requirement set, full project window, and recorded evidence. The request now carries those operands in `ProjectionBasis`. Explicit substitutions remain in the contract as unsupported or unresolved values, and the shared validator checks agreement with the proposed renderer. Capacity scope operands bind to the selected role, an authorized employee, or the verified historical source. An unbound operand does not inherit the full project window.

Numeric predicates now retain the inner comparator, percent unit, and proposition polarity. Fresh probes found that “not false” needed separate binding from the inner comparison and that an unsupported quantity could disappear beside a valid percentage. Both are covered. The staffing-allocation wording now accepts an exact scenario for the current role and full pool. Historical pair syntax accepts the supported overall-fit criterion and current-role qualifier together in either order. A valid 45% scenario retained its deterministic fallback with inference unavailable, and the same scenario with an assignment exclusion stopped before inference.

The final conversation suite passed 456 tests with zero failures and one deselection. The full backend suite on disposable PostgreSQL 17 passed 913 tests with zero failures, 35 skips, and one deselection. The deselected test was the reserved live-Gemma holdout. The changes added 31 conversation cases. The two relevant frontend suites passed 34 tests with zero failures.

Changed files for this cycle are `backend/app/modules/manager/execution_validation.py`, `backend/app/modules/manager/retrieval.py`, `backend/tests/test_conversation_context.py`, and this checkpoint. The validator and this checkpoint remain untracked. The tracked dependency manifest remains `backend/requirements.txt`.

Residual coverage is bounded by the supported command and modifier grammars. The reproduced indirect comparison “Which of Casey and candidate #2 is stronger overall?” still clarifies, while “Compare Casey to candidate #2” binds and executes. No remaining material false approval was observed in the final probe set. Audit contextual routes for explicit operands that the grammar does not yet recognize before running the holdout.

Run the conversation command above unchanged. For the root-cause backend verification, use the same full-suite command with `TEST_POSTGRES_PORT=55440` for the disposable PostgreSQL instance. Run the relevant frontend checks from `frontend`:

```powershell
npm.cmd test -- src/components/ProjectRecommendations.test.tsx src/features/manager/ManagerWorkspace.test.tsx --maxWorkers=1 --pool=forks
```


## Request-coverage boundary repair

The preceding independent audit reproduced six false approvals and one false rejection at the HTTP turn endpoint. This cycle independently reproduced all seven with fictional employees, a 50% opening-day booking, a saved Release period, and controlled inference. The repaired endpoints clarify on the release deadline, historical milestone window, booking exclusion, certification removal, compound employee assessment, and ambiguous singular reference. The alternate overall-fit comparison now binds Casey and the historical ordinal in order. The regression fixture verifies rejected requests never reach the deferred renderer and preserve the active turn.

Candidate request coverage follows the typed retrieval pattern of recognizing a complete command before rendering. It uses existing authorized subject IDs and resolved historical references, then recognizes bounded operation and operand shapes. The shared validator requires positive agreement with the covered operation or comparison. Existing projection, numeric, cohort, evidence identity, freshness, and render-scope checks continue to apply. Baseline projection defaults alone cannot authorize a candidate response. Pair replay requires a complete comparison command, and unresolved candidate references cannot fall through to workforce eligibility.

Fresh HTTP probes caught and now cover pronouns with an ambiguous pair or no referent, unknown named possessives, and pair replay with reweighted certifications. A weekly-average capacity request and a controlled candidate model selection that doubles practical exam scores clarified. Plain availability, qualification gaps, supported pair replay, numeric threshold controls, and historical scenario replay continued to work. The 45% full-pool scenario retained its deterministic result during controlled evidence-generation failure. An unknown named skill target clarified. The eligibility fallback now requires a complete pool command even if routing drops the candidate subject. The new probe `Describe Rowan's eligibility.` clarifies, while `Who is eligible for this role?` still answers.

The focused conversation suite passed 482 tests with zero failures and one deselection, including 26 new HTTP cases. The full backend suite on disposable PostgreSQL 17 passed 939 tests with zero failures, 35 skips, and one deselection. The skips were 34 opt-in seed cases and one Windows symlink-privilege case. Two related frontend suites passed 34 tests with zero failures. The reserved live-Gemma holdout stayed excluded.

Changed files for this cycle are `backend/app/modules/manager/execution_validation.py`, `backend/app/modules/manager/retrieval.py`, `backend/tests/test_conversation_context.py`, and this checkpoint. The validator is an untracked runtime dependency, and this checkpoint is untracked documentation. The canonical `backend/requirements.txt` is tracked.

The coverage boundary is intentionally bounded. Unfamiliar wording can clarify even when it could be restated as a supported operation. For example, 'What does Avery lack for the Engineer role?' clarifies, while 'What skills is Avery missing for this role?' answers. The indirect historical question 'Could you tell me what the first candidate needs to train?' still clarifies, while the direct ordinal training form is covered. Alternate staffing windows, configurable evidence and assessment bases, and compound execution still need separate product support. A separate routing grammar remains upstream, so independent review should probe disagreement between command coverage and routing, particularly when the first route drops a candidate reference. Existing persisted turns from earlier implementations were outside this verification. Use an independent review conversation with freshly established context. A longer-term design change, if paraphrase coverage proves insufficient, is to make the bound command the routing input and reuse it directly for plan selection, rather than extending independent routing and coverage grammars.

For reproduction, use the focused and frontend commands above. For the full backend run use a disposable PostgreSQL 17 instance and the full-suite command above with `TEST_POSTGRES_PORT=55442`. Enable neither the reserved holdout nor the opt-in development seed tests.


## Operand-binding integrity repair

The independent acceptance audit's five HTTP reproductions were confirmed with controlled inference and fictional data. At 50% minimum capacity, the direct negated inequality now answers Yes. The same equality wrapped in an outer False proposition answers No. The complete command passes its capacity predicate and allocation operands to the authoritative request contract. The inner comparator and outer proposition polarity use the same complement table. A numeric predicate that the binder cannot resolve stops before evidence rendering.

The two implicit 40% requirements commands and the historical ordinal variant now clarify when routing selects the baseline 100% plan. The prompt identifies the bound 40% allocation, and a rejected historical follow-up preserves the verified pair. Explicit 40% scenario commands continue to execute at 40%. A controlled model selection proposing a baseline assessment for a 37% commitment also clarifies. Non-whole commitments, unbound fractional equality, and temporal constancy phrased as "never different" clarify. Inclusive boundaries, outer negation, and separate threshold and allocation operands were exercised with fictional 50% capacity. A valid 45% fallback retained its deterministic result when evidence generation failed. HTTP probes independently returned 404 for a cross-owner reply and 409 for changed workforce evidence.

The focused conversation suite passed 497 tests with zero failures and one deselection, including 15 added HTTP cases. The full backend suite on disposable PostgreSQL 17 passed 954 tests with zero failures, 35 skips, and one deselection. The skips were 34 opt-in development seed cases and one Windows symlink-privilege case. No frontend code or response schema changed. The reserved live-Gemma holdout stayed excluded.

Changed files are `backend/app/modules/manager/execution_validation.py`, `backend/tests/test_conversation_context.py`, and this checkpoint. The validator is an untracked runtime dependency, and this checkpoint is also untracked. Include both in the eventual evaluation and CI checkout. The canonical `backend/requirements.txt` is tracked.

### Receipt compatibility

An isolated fixture simulated an answer stored under the earlier policy for the 40% request. A retry with its original client turn ID returned the same answer and message ID with zero validator calls. A new turn invoked validation and clarified. Freshness and ownership checks still apply to retries. The turn signature still uses the staffing-execution:v2 domain and previously verified context can outlive an individual receipt.

Use new conversation and turn IDs for the reserved evaluation. Before reusing persisted production sessions across the policy change, bump the turn signature domain so old retries fail with the existing duplicate-turn response. To also prevent old active turns or anchors being selected as verified history, mark segments with the validation policy version or retire prior-policy segments through the existing expiration path. A policy mismatch should require a fresh conversation. Test the policy against both stores, including continuation receipts. This cycle changed no receipt policy or stored data.

Use the focused and full backend commands above, with TEST_POSTGRES_PORT=55444 for the disposable PostgreSQL 17 instance. Review mixed allocation and threshold commands, model-selected baseline plans, and previous-policy receipt and historical boundaries. The earlier wording limits remain documented above.
