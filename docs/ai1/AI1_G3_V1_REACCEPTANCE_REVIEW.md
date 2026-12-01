# AI-1 — Gate C reacceptance after remediation V1

**Target:** mirror hieulhaiwork/Temp-ChargePilot-Simulator, commit 6c3e3dbc427e8fc30c00ec8265433042cc30dd5f (Update G3 (fix version 1)), vs f82ffae68828b0691b53e5dccc235de3a228196c. Date 30/11/2026. Contract: plan v3 and AI1_G3_ACCEPTANCE_REVIEW.md. Independent read-only review; no source changes, merge or push.

## Decision

- G0/G1, G2 and B01b remain accepted for single-worker MVP.
- **G3 substantially improved; original reported reproductions now pass. Gate C remains CHANGES REQUIRED on the two narrowly defined classes below (C01a/C02a), not architectural rejection.** C03 original date/equality cases accepted; narrow C03a date/overflow hardening is a P2 in same fix batch. No requirement for perfect general-language NLP.
- GO for G4 harness/scenario/dataset preparation in parallel; do not claim final Gate C/D PASS or B2 accuracy until C01a/C02a are green. If schedule demands, restrict unsupported NL to clarification/structured fallback, never simulate an ungrounded offer. Keep G5 deferred and auto trigger false. No Unified Core, AI-4, optimizer, Guard or G2 rewrites.
- C01 prior fabricated 50% on explicit unchanged commitment now correctly returns CLARIFICATION_NEEDED with 0 rollouts/version mutation. C02 prior examples now correct or conservative clarification. C03 equality, earlier ambiguous HH:MM, cross-midnight and invalid calendar addressed. Additional server clock field useful for showcase, but countdown is an approximation at accelerated simulation scale; server status remains authoritative.

## Reproduced independent evidence

Real simulator/temporary DB fixture: existing _setup_real_conflict_proposal in tests/test_services/test_ai1_g3_negotiation_nl.py. Original commitment target 80%, deadline 15:20 +07; only initial option in this scenario extends to 15:35, target 80%. Inject LLM output through existing seam (NOT claim that actual live model always produces it; tests trust boundary against admissible but incorrect output).

| Input and path | Observed result | Verdict |
|---|---|---|
| "Không giảm pin, giữ nguyên giờ lấy xe" + injected model desired/minimum 50%, allow reduction True | clarification_needed; 0 rollouts; v1; no apply | Original C01 PASS |
| "chọn phương án 1 nhưng muộn nhất 15:21" + model APPROVE_EXISTING_OPTION with real extending option ID | option_selected, recommended deadline **15:35**, 0 rollouts; v1; not applied | C01a FAIL |
| "Pin hiện tại 50%, tình hình thế nào?" (offline parser) | option_verified, recommended target **50%**, 1 candidate rollout; v2; booking still 80%, not applied | C02a FAIL |
| "Không chấp nhận 50%" (fresh real fixture, offline parser) | option_verified, recommended target **50%**, 1 candidate rollout; v2; booking still 80%, not applied | C02a FAIL |

These are misleading new or selected verified options, NOT auto-approval or guard bypass. G2 explicit confirmation still protects live state. They violate C06 and plan v3 (no fabricated permission; select only options within stated bounds).

Additional synthetic parser probes (station now 2026-11-30 22:30 +07, current deadline 2026-12-01 07:00 +07, current target 85%; existing option 1 deadline 07:30, option 2 target 75%):
- Previous examples now pass: “không đồng ý phương án 1” -> clarify; “chọn phương án 1 nhưng không lùi giờ” -> clarify with grounded fixed deadline; “không dời giờ, muộn nhất 07:30” and “không giảm pin, tối thiểu 75%” -> clarify with no permission; “không giảm pin xuống 75%” -> refusal/clarify; “chọn 75%” -> desired 75%; “muốn lấy xe 07:15, muộn nhất 07:30” -> latest 07:30; “07:00 không đổi, pin tối thiểu 75%” -> fixed and floor 75%; malformed 2026-02-30 -> clarify.
- Injected LLM approves option 2 for “chọn phương án 2 nhưng tối thiểu 80%” -> selects 75%; deterministic path correctly asks clarification. Injected model chooses option 1 for “chọn phương án 1 nhưng muộn nhất 07:15” -> selects 07:30, deterministic path correctly asks clarification.
- “muốn 80%, tối thiểu 75%” with injected model desired=75 and minimum=75 passes because both values occur in raw evidence. Field-role evidence must distinguish desired from minimum; no silent weakening of desired or minimum.
- Offline “phương án 2 có khả thi không?” becomes approve_existing_option (rather than question/clarify). Include in non-consent tests.
- Offline “muộn nhất ngày 05/12/2026 lúc 07:30” and “muộn nhất 2026-12-05 lúc 07:30” extract 2026-12-01 07:30 instead of 05/12. Valid standalone dates are checked but ignored in clock binding. Extreme "dời 99999999999999999999 phút" throws uncaught OverflowError. Fail closed and clarify for unsupported explicit date formats or overflow, don't silently drop actual date.

## Remediation (keep scope constrained)

### C01a — P1: common constraint verification for selected options and field roles

In src/services/copilot/negotiation_nl.py:1062–1090, NL validator checks real option ID and explicit false permissions; it does NOT compare actual option deadline to extracted latest bound or revised target to extracted minimum. The deterministic branch around 790 does check both. This duplication causes divergent semantic behavior for actual LLM vs offline.

1. Factor one small common predicate for option vs grounded constraints, reused for deterministic and LLM selection and preference invalidation as appropriate. Validate all applicable constraints at option selection, not just whether the requested ID exists or explicit refusal. If multiple options/constraints or ambiguous clause, clarify; never recommend invalid option.
2. Ground values by semantic role, not a flat set of all recognized numbers. If user explicitly states desired 80 and minimum 75, require roles preserved; unknown cannot be coerced to yes. If required binding info omitted or conflicts, clarify. Allow structured fallback.
3. Test injected model outputs for the deadline and SOC bound cases above, verifying CLARIFICATION_NEEDED/no recommended option/no candidate rollout/no unsafe version update; verified same existing positive selection still works. Keep grounded binding invalidation semantics from previous acceptance (where appropriate version bump is allowed/required, but never from ungrounded model fields).

### C02a — P1: numeric mention or option mention is not consent

_extract_raw_evidence around 551–563 turns any unmatched percent into a positive desired SOC, including state reports and negated acceptance. _OPT_INDEX_RE accepts bare option references as selection. The validator then relies on this evidence, so false permissions survive both paths.

1. Do not add every unmatched % into positive evidence. Distinguish observed/current SOC, questions, rejected values and explicit requests/consent. “Không chấp nhận 50%” must never yield proposed 50%; “Pin hiện tại 50%, tình hình thế nào?” must not turn into a concession. “phương án 2 có khả thi không?” must not select it. A brief raw numeric answer in an unambiguous counteroffer context can be treated separately; otherwise ask or use structured fallback. Do not try to cover all Vietnamese grammar exhaustively; use conservative fail-closed semantics.
2. Use the same test cases against offline and injected/configured LLM paths. For questions/refusal assert no recommendation/rollouts/mutation, unless a genuinely grounded binding preference requires hiding conflicting options. Keep prior 25 regression rows and valid natural wording/relative-time/structured tests working.
3. No additional LLM call merely to validate the first one. No new module/agent/approval path, no new simulation budget. Keep one candidate at most and G2 consent unchanged.

### C03a — P2: valid explicit date and bounded arithmetic

_extract_raw_evidence validates standalone Gregorian date but does not associate it with subsequent clock; _resolve_clock_datetime anchors to current deadline date. Either support explicit date + time correctly or refuse/ask for complete ISO. Guard bounded relative timedelta arithmetic and timezone conversion; invalid/overflow input returns clarification rather than exception; no silently substituted date. Maintain early and overnight tests, equal deadline and sub-minute floor. Frontend server_now improves reference; currently subtracts 1× elapsed wall seconds, so in future ×60 showcase don't claim exact countdown. Re-fetch station state/expiry or display simulation time; not a reason to redesign FE now.

## Evidence and gates

- Commit diff 12 files, 1,910 insertions / 374 deletions. Frozen G2/AI-4/optimizer/guard/core unchanged, auto_trigger_enabled=false.
- PostgreSQL 16.2 temporary local database and actual migrated schema: python -m pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_repository.py -q with TEST_DATABASE_URL set to ephemeral PostgreSQL — **77/77 PASS** in 59.23s. Includes 16 G3 tests, 25/25 deterministic regression holdout fixture, G2/B01b. No prod DB.
- Frontend 19 files / **75/75 PASS**; TypeScript, lint, production build PASS. Ruff check and format PASS; OpenAPI check PASS. Offline agent eval 55 dataset entries valid. Docs check still fails only on pre-existing mirror missing .env.example (not G3 regression).
- Independent full SQLite Python and simulator suite: **1,128 passed, 8 skipped, 0 failed** in 174.66s. Eight skips are the baseline forecast tests.
- Python 3.12, SciPy 1.18.1 / HiGHS 1.12.0. Live LLM smoke NOT RUN; mock/injected model tests cover server safety contract, not live LLM accuracy. Do not overinterpret 25 rows as final research holdout. No actual browser/mobile/accelerated visual test.

## Gemini handoff

Work on P-019 actual branch, don't assume mirror SHA. Read this and prior plan/acceptance report. Retain fix V1; regression RED on four service-level/semantic cases (wrong real option despite hard bound, state question becomes reduction, explicit negative acceptance becomes reduction, desired/min role swapped) before GREEN. Reuse shared constraint predicate and require grounded intent; clarify instead of guessing. Fix C03a by safe date association or explicit clarification, bounded arithmetic. Preserve all prior safety/privacy/consent/fresh verification/invalidation/dual-SLA and frontend API. No feature enlargement, no optimizer/Guard/core/G2/AI4 rewrite, no showcase refactor. Tests on SQLite and Postgres when available, backend/simulator full suite, frontend tests/typecheck/build, Ruff/OpenAPI; report precise evidence and limitations. G4 evaluation harness prep may proceed independently; final Gate C/D sign-off awaits reacceptance. No automatic push/merge.
