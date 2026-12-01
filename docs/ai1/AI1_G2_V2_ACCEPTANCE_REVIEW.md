# AI-1 — Gate B Re-Acceptance V2 (Independent Tech Lead)
**Date:** 30/11/2026  
**Snapshot:** [165ec97d89b495f1bcd6327681826b19ae6528a9](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/165ec97d89b495f1bcd6327681826b19ae6528a9) (“Update G2 (fix version 2)”), diff from 246fad4.  
**Scope:** plan v3 / SC-16, Gate B; AI1_G2_ACCEPTANCE_REVIEW.md and AI1_G2_REACCEPTANCE_REVIEW.md. Review on exported mirror only, no source edits, pushes or merges.

## 1. Verdict
**B01a PASS; G2 CONDITIONAL PASS for MVP development; GO G3.** The exact V1 blocking issue (delayed recovery past original/revised deadline) is independently resolved on both SQLite and PostgreSQL 16.2. Preserve G0/G1 and G2 architecture. Do not delay G3 development or rewrite G2. One narrow audit/liveness condition B01b below remains: fix at the beginning of G3 before relying on a final integrated demo/research result, enabling automatic negotiation, or releasing to real operation. Unrestricted Gate B sign-off remains conditional until this regression is green. Keep auto_trigger_enabled=false until integration acceptance. No distributed locks, optimizer/Guard/AI-4 rewrites, or new feature scope.

## 2. Positive assessment
- Diff V2: only negotiation_lifecycle.py (258 added/71 removed), test_ai1_g2_lifecycle.py (459 added, 7 cases), and two docs. No change to Unified Core, simulator guard, AI-4 search/verifier, optimizer, Global Guard, frontend/API contract.
- Recovery now distinguishes exact seed restoration (only no state drift), future deadline revision, terminal booking/session, and expired durable deadline settlement. Uses existing withdraw/replan route; does not rewind clock/SOC, loosen past-deadline guard, resurrect departed session, or claim failed transaction applied.
- Independent V1 probe with B0 AC booking, 80%, old deadline 200min, chosen deadline 215min: precommit failure + inspection failure; clock goes to 201, reconnect. V2: first reconcile APPLY_FAILED / rolled_back, booking COMPLETED, physical DEPARTED; barrier false, second reconcile no-op, capture_atomic_snapshot OK. SQLite and PostgreSQL 16.2. Simulator's departed session may retain the observed historical scheduled departure 215 while durable old booking is 200; it is terminal and correctly excluded from active cohort, not an active mismatch.
- Independent committed ACK-loss + delayed outage through revised deadline at 220min: APPLIED/applied, booking COMPLETED, barrier false; capture OK, no false rollback.
- Seven added B01a tests cover t=10/200/201, peer history monotonicity, AC departed, DC early unplug, committed outage, newer FR8/cancel. Original G2 tests B01–B04 remain unchanged. No reduction in AI Value.
- B02–B04 remain PASS, B01a past deadline PASS. R01 environment SciPy 1.18.1, no AI-4 fixture modifications.

## 3. B01b — P1 MVP follow-up, must close before final integration/release: FR8 makes exactly the same commitment as an unresolved proposal
This is an audit/provenance and negotiation-liveness issue, **not a demonstrated physical-safety violation**. It is related directly to V2's new FR8 preservation branch. Do not turn it into another broad refactor.

### Independent controlled experiment
Real simulator and real DB, B0 subject 80% at deadline 200, verified AI1 option +15 min to 215. Fault injection: Tx2 fails *before commit* and inspection can't reach DB. Client receives typed DATABASE_UNAVAILABLE; durable APPROVED + recovery_pending, runtime provisionally revised. Advance clock 5 min, restore DB functions. Resident separately uses **actual** `charging_service.change(booking_id, BookingChangeRequest(soc_target=chosen.revised.target_soc_pct, deadline=chosen.revised.deadline), resident_id)` (FR8), not mocked commit/admission. It succeeds with 80%, deadline 215 (exactly the same requested commitment). Now DB/live physical state agree. Attempt reconciliation twice, then simulate restart from durable DB.

Observed on SQLite and reproduced identically on PostgreSQL 16.2:
```
FR8_SUCCESS ... 80.0
RECONCILE_ERROR DomainError ... tạm khoá thương lượng ...
RECONCILE_ERROR DomainError ... tạm khoá thương lượng ...
DURABLE approved recovery_pending charging ... LIVE 215 215 BLOCKED True PENDING 1
SNAPSHOT_OK
RESTART_REC [(APPLIED, reconciled_applied)]
```

Before restart: whole negotiation remains blocked although booking and simulator agree. After restart: recovery marks AI-1 proposal APPLIED even though Tx2 never committed and independent FR8 actually changed the booking. This can bias AI-1 application/acceptance metrics in G4. No lost user booking, peer or physical safety violation demonstrated. Both user actions were authorized; important distinction is which transaction actually applied.

### Root cause
- `src/services/copilot/negotiation_lifecycle.py:165–215`, _inspect_durable_apply_state: `APPROVED + recovery_pending` classifies not_committed if durable booking matches pre, is terminal, or differs from final. Exact match to final due FR8 falls into inconsistent.
- `src/services/copilot/negotiation_lifecycle.py:1018–1047`, startup durable recovery: merely matching target/deadline makes pending row treated as committed, calls complete_negotiation_apply again.
- `src/services/repository.py:1044+` Tx2 is atomic: APPLIED + revision.applied + booking change in same SQL transaction. Target/deadline equality is not commit proof. Matching attempt ID/status/version/consent is the durable source of truth. This is not a multi-worker race.

### Minimal remediation (can be first task of G3; no broad G2 rework)
1. Determine Tx2 committed using durable proposal APPLIED and matching revision applied + attempt/option/consent identity. A subsequent FR8 may change commitment, so don't infer cause from current booking values. Conversely a consistent APPROVED + recovery_pending pair denotes Tx2 has not completed; preserve current authoritative booking, including same target/deadline from newer FR8, sync only if needed, then CAS APPLY_FAILED/rolled_back. Contradictory attempt/status evidence: typed fail-closed, not invented success.
2. Startup reconciliation should use same rules; do not turn an APPROVED/recovery_pending attempt into APPLIED just because current booking equals chosen option. Preserve newer FR8/cancel and physical state. Retain current deadline/terminal settlement from B01a, existing lock order and core safety route.
3. Add two regressions using actual FR8 call (not merely direct DB update), in-process reconnect and restart from DB. Both assert proposal APPLY_FAILED, revision rolled_back (AI1 Tx2 did not happen), booking and live retain manual FR8 commitment, original remains immutable, no extra event/revision, barrier clears, next snapshot OK, same AI-1 idem key does not return false APPLIED. Keep all 7 B01a and B01–B04 cases green; run PostgreSQL test DB and full regression. Consider exact status mismatch as independent fail-closed case, not a reason for unrelated feature changes.

## 4. Test evidence
| Independent check | Result |
|---|---|
| Full Python: pytest tests src/simulator/tests -q -rs (SciPy 1.18.1, ev2gym 2.0.0) | **1,109 passed, 8 forecast skipped, 0 failed, 211.51s**. Exactly matches Gemini's reported counts; single full run. |
| PostgreSQL 16.2: TEST_DATABASE_URL=local test DB, pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_repository.py -q | **58 passed**, 58.10s (39 G2 + 19 repository; includes all 7 B01a cases, migration head setup). Not added to full count. |
| Independent delayed precommit, 201min | PASS SQLite and PostgreSQL 16.2 |
| Independent committed outage, 220min | PASS SQLite |
| Independent actual FR8 same commitment then reconnect/restart | B01b FAIL SQLite and PostgreSQL 16.2 |
| Frontend Vitest | **66/66 PASS** (18 files) |
| Frontend typecheck / ESLint | PASS / PASS |
| Ruff check / format | PASS; 262 files |
| OpenAPI --check | PASS |
| Offline dataset validation | 55 valid prompts, thresholds pass (not LLM holdout accuracy) |
| Docs | 50 docs / 131 links checked; .env.example absent in mirrored export, same known limitation. |

No frontend build or real LLM smoke executed in this review; no private P-019 / production or staging database touched. Prior V1 separately verified PostgreSQL migration upgrade/downgrade/upgrade; here lifecycle suite uses fresh migration head on real local PostgreSQL. No source modifications in checked-out repo.

## 5. Operational constraints and handoff
- Single worker is planned and acceptable for MVP. Continue no changes to core/AI4/optimizer/Guard or API protocol. Existing startup hook reattachment precaution from V1 applies before enabling automatic trigger, not a G3 read-only blocker.
- Local PostgreSQL actual engine tests do not establish Neon production/staging performance/availability. Run staging before real operation. No production DB, real LLM, or private P-019 access in this review.
- G3 parser/intent/structured confirmations/chat reuse existing approve service. GO immediately in development; add B01b as the first small correction or in parallel, no new negotiation mutation API duplication. Before final integrated acceptance ensure exact FR8 replay regression is green; then G4 ablation/holdout metrics. G5 deferred. Do not push or merge automatically.

**Prompt for Gemini**: Read this file and previous reports in P-019 (actual feature/ai-1-integration branch, do not assume mirror SHA). Tech Lead independently verifies B01a PASS, G2 CONDITIONAL PASS, GO G3 for MVP development. First close B01b (FR8 matching unresolved commitment) by aligning durable reconnect/startup classification with Tx2 atomic status/attempt; preserve current booking and all V2 terminal recovery logic. Add in-process and restart regression; run focused on SQLite/PostgreSQL and full suite. Then implement G3 exactly from plan v3 (no duplicate agent/service, actual structured confirmation, no automatic apply/trigger or fabricated values). No optimizer/guard/core/AI-4 changes, no unnecessary refactor, no push/merge; report evidence and limitations.
