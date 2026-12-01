# AI-1 — Gate C final reacceptance (G3 Fix V2)

**Review target:** hieulhaiwork/Temp-ChargePilot-Simulator, commit b5c383e77a01bd079f693389ef8e33d84bb9853d (Update G3 (fix version 2)), compared to 6c3e3dbc427e8fc30c00ec8265433042cc30dd5f (Fix V1). Date 30/11/2026. Contract: docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md phase C, AI1_G3_ACCEPTANCE_REVIEW.md, AI1_G3_V1_REACCEPTANCE_REVIEW.md. Independent read-only review; no source changes, commit, push or merge.

## 1. Decision

**Gate C PASS for the agreed single-worker MVP scope; GO G4 immediately after recording test results.** C01a/C02a/C03a regressions resolved in both the deterministic and simulated LLM paths. G0/G1 and G2/B01b remain accepted. Do not start another open-ended G3 parser remediation cycle. G4 is the last mandatory gate (Evaluation, Benchmark & Ablation); G5 remains deferred. Approval for G4 is not unrestricted production release or final research acceptance. Keep auto_trigger_enabled=false; do not change optimizer, Unified Core, AI-4, Guard, G2 or globally redesign frontend. The independent blind NL performance target belongs to G4; real LLM smoke must be reported separately if configured.

## 2. Code and contract verification

Only 4 files changed (738 insertions, 149 deletions), including two implementation/test files and two docs. Gemini added common _option_satisfies_constraints and _derive_grounded_constraints in negotiation_nl.py:366–455, reused by deterministic parser, LLM grounding and preference invalidation. The shared check enforces deadline fixed/latest and SOC fixed/min, including selection of an existing verified option. Desired/minimum SOC evidence is separate rather than an arbitrary numeric bag (validator around 1123–1342). State reports, rejected values and non-selecting questions no longer become default positive permission; a positively selected option requires explicit lexical selection. Standalone Gregorian dates are associated with clock in the same clause (or rejected if ambiguous/unpaired); bounded relative duration catches ValueError/OverflowError. No new LLM call or alternate simulator/approval path. Structural fallback and explicit confirmation remain.

## 3. Independent RED-to-GREEN reproductions

Independent probe invoked existing real simulator conflict fixture with temporary SQLite, existing service and mock injection seam. Initial target 80%, deadline 15:20 +07, option deadline 15:35. For all negative cases below, observed clarification_needed, zero candidate rollouts, no recommended option, proposal version unchanged at 1, no durable proposal mutation and no booking modification.

| Raw resident message | Injected model / path | V2 |
|---|---|---|
| chọn phương án 1 nhưng muộn nhất 15:21 | LLM picks real 15:35 option | PASS: zero rollout, clarification |
| Pin hiện tại 50%, tình hình thế nào? | Offline AND injected 50% concession | PASS both |
| Không chấp nhận 50% | Offline AND injected 50% concession | PASS both |
| phương án 1 có khả thi không? | Injected selection of existing ID | PASS |
| muốn 75%, tối thiểu 50% | Injected desired/min both 50% | PASS |
| dời 99999999999999999999 phút | Offline duration | PASS, no overflow |

Synthetic fixture with current deadline 01/12 07:00 +07, target 85% and option 2 target 75%:
- "chọn phương án 2 nhưng tối thiểu 80%" + injected selection -> clarification, no selected ID (C01a).
- "muốn 80%, tối thiểu 75%" -> desired 80 and minimum 75 preserved.
- "07:00 không đổi, pin tối thiểu 75%" -> fixed deadline + minimum 75.
- "muộn nhất 07:30" -> correct extension and timezone.
- "muộn nhất ngày 05/12/2026 lúc 07:30" and "muộn nhất 2026-12-05 lúc 07:30" -> correct 2026-12-05 07:30 +07 with no silent day substitution. Parsing does not establish feasibility; horizon/physical verifier still applies.

Positive controls on real simulator:
- Explicit "chọn phương án 1" + real ID -> option_selected, zero rollout, no apply.
- "15:20 không đổi, giảm còn 50% được" -> option_verified, one candidate rollout; booking still 80%, proposal version 2.
- Independent separate e2e called G2 approve_proposal with exact version, option ID, patch SHA, explicit confirm and idempotency key: APPLIED, original target 80%, effective target 50%, unchanged deadline and peer booking. The user remains the only approval authority.
- Existing 20 G3 tests include earlier C01–C03 tests, four new regression tests for C01a–C03a, 25-row deterministic regression dataset and REST/LangGraph/structured fallback tests.

## 4. Verification provenance

- Independent full SQLite Python and simulator suite: **1,132 passed, 8 skipped, 0 failed**, 241.30s (python -m pytest tests src/simulator/tests -q -rs). Eight forecast skips are baseline.
- PostgreSQL 16.2 temporary DB, migrated schema: **81 passed, 0 failed**, 86.34s (G2 lifecycle + G3 NL + repository test files).
- Frontend independently 19 test files / 75/75 Vitest PASS, TypeScript PASS, lint and production build PASS. Ruff check and format PASS, OpenAPI export check PASS. Docs checker only reports the existing mirror omission of .env.example, not a V2 regression. Offline general agent eval dataset 55 records valid (not live model accuracy).
- Python 3.12, SciPy 1.18.1 / HiGHS 1.12.0. No production database, no production user state. Live LLM smoke NOT RUN; model injection validates server trust boundary, not actual model accuracy. 25/25 is deterministic regression fixture, NOT a blind held-out scientific result. Do not claim 100% real NLP accuracy. No actual browser/mobile or accelerated showcase visual test.

## 5. Remaining limitations are G4/operations follow-ups, not new G3 scope

- Conservative NL asks for clarification or structured fallback if unsupported. This is an acceptable MVP behavior; evaluate both correct extraction and appropriate clarification on a pre-frozen independent blind holdout. Do not optimize against the final test split or inflate accuracy by counting every clarification as correct.
- Single-worker runtime; auto trigger still disabled. Cross-worker coordination and auto trigger startup recovery hook remain outside accepted MVP unless separately authorized. Do not enable auto-trigger for benchmark/demo merely to improve numbers.
- Frontend server_now fixes wall-clock reference but countdown is approximate during accelerated showcase. Use server status and simulator time for showcase; do not redesign UI now.
- Scope: no universal natural-language guarantee, no uncontrolled actuation, no new feature or G5. Accept G3 based on agreed cases and actual regressions; if G4 finds a reproducible serious safety/contract failure, report transparently, otherwise report metrics and limitations rather than endless parser patches.

## 6. GO G4 — concise handoff for Gemini

Read this report and actual P-019 plan v3 phase D. Start G4 now; do not assume mirror SHA is P-019 HEAD. Preserve G0–G3 verified runtime and G2 approval, AI-4, Guard and optimizer. Use paired, reproducible scenario experiments with the **same** seed, physical arrivals, connectors, capacity events, horizon, policy/optimizer, verified feasibility and candidate budget as appropriate across treatments. Do not confuse negotiation ablation B0 with simulator optimizer policy SIM_B0.

- B0 no negotiation; B1 fixed-grid verified options UI; B1+ structured counteroffer with same verifier; B2 same counteroffer semantics/budget/verifier using NL extraction. B1+ vs B1 isolates benefit of richer concession space; B2 vs B1+ isolates NL usability/extraction. Do not claim that LLM adds kW or directly improves physical feasibility.
- Design reproducible scenarios representing conflicts and normal controls (AC/DC, power drop, tight deadlines, feasible/infeasible consent, state changes before approval). Keep user acceptance policies equivalent across arms and disclose they're simulated. Report per-case trace and no dropped rows; original and effective SLA separately (counts, denominator, unknowns, shortfall), conflict detection/resolution, acceptance/reject/expire/inconclusive, concession pp/minutes, safety/peer regression/privacy; throughput, waiting, energy, cost if available. Include detection precision/recall against specified oracle. Measure p50/p95 scan/candidate/approval/chat, rollouts, timeouts and live loop overhead, with hardware and provenance. No fabricated results.
- Freeze an independently authored blind NL holdout before evaluation; exact intent, bounds, roles/permission and expected clarification. Report per-case results, sample size and accuracy; target >=90% under plan v3, report actual result if missed. Separate offline parser and configured real LLM; if missing key, NOT RUN rather than substitute mock/claim live success. Avoid tuning to frozen final holdout.
- Demonstrate two minimal actual integrated flows: power-drop conflict (AI-4 explain -> AI-1 verify -> explicit resident consent -> fresh reverify -> safe replan -> original vs effective KPI); counteroffer infeasible or stale-before-approval fail-closed. No fake outcome, no full showcase new route as part of G4. Keep automatic trigger disabled and use existing authorized/manual evaluation flow.
- Deliver reproducible commands, code/eval metrics and concise evidence under repo conventions; do not commit large raw logs. Run full Python/simulator, PostgreSQL test migration/focused if available, frontend test/typecheck/build, Ruff/OpenAPI/docs, report provenance. No automatic push/merge. Gate D independent acceptance remains the final mandatory engineering/research gate.

