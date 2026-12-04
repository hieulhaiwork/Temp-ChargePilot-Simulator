# PRODUCT FINALIZATION — G7.2 v2/v3 remediation

**Current: `G7_2_V3_READY_FOR_REVIEW` · `HANDOFF_READY`.** See the latest ChatGPT takeover and validation below. Earlier v2/v3 entries are retained as historical records.

- Status: `G7_2_V2_PARTIAL_R1`
- Date: 2026-12-04
- Agent: Copilot Coding Agent (takeover G7.2 v2)
- Predecessor: G7.1 v2 accepted local; G7.2 v1 review at mirror `dea744d9af736a71538d63b9b4ddf7ed865c95be`
- Human decision: activate `vinfast_profiles_v0_1` explicitly for VF3, VF8, and VF9

## R0 — takeover baseline

| Requirement | Status | Evidence |
|---|---|---|
| AGENTS/HANDOFF/PROJECT_CONTEXT read | PASS | Repository takeover protocol |
| Actual Git state | PASS | Branch `feature/demo-showcase`, HEAD `b05054f53b039434cfefcf46fb4a89ad882a4430`; 51 tracked dirty files and 9 untracked files recorded in the checkpoint |
| Protected hashes | PASS | tariff, vehicles, charging requests, and thresholds match the R0 SHA-256 values |
| Baseline profile suite | PASS | `27 passed` for `src/simulator/tests/test_vehicle_profiles.py` under `.simulator` Python 3.12.3 |
| Report created | PASS | This file |

## R1–R4 checkpoint table

| Checkpoint | Status | Evidence / remaining work |
|---|---|---|
| R1 explicit provider/provenance | PARTIAL | Product station now sets explicit `planning.dc_charging_model=vinfast_profiles_v0_1`; runtime no longer upgrades provider from `snapshot.versioned`; benchmark has explicit `--dc-provider` modes. PG composition tests and full R1 parity matrix are NOT_RUN because Docker/PostgreSQL test is unavailable |
| R2 PG product integration | PENDING | Real PG product fixture and PG1–PG10 matrix not yet completed |
| R3 KPI before/after | PENDING | 8 matched runs and exact G7.1 baseline evidence not yet recorded |
| R4 full verification/handoff | PENDING | Full backend, eval, minimal simulator, frontend, and runtime smoke not yet run |

## Protected inventory

- `config/tariff.yaml`: SHA-256 `5112863f7100a893eb7374f1986e9395260d88316e863cddf568c582fb1e0111`
- `config/vehicles.yaml`: SHA-256 `68d16a96f47ed495d652e74018d49d4fe4a80cec4c07d384eec85bfb6347b2b2`
- `eval/datasets/charging_requests.jsonl`: SHA-256 `a1b2cec5071c73ded22c0558ec039119dc84e746030029e401a3592b9f0ad092`
- `eval/thresholds.yaml`: SHA-256 `00adf51bee2fdd9020d1f5d06850a150d098b67a1c09292470ddba3d6e6611b6`

No frozen evidence or migration 0001–0006 has been regenerated or changed.

## R1 smoke evidence

- Standalone simulator profile suite: `183 passed` for `src/simulator/tests`.
- Standalone vehicle profile suite: `27 passed`.
- Historical benchmark smoke: `synthetic_taper_v1`, workload SHA-256 `1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2`, raw bundle `/tmp/g72-benchmark-smoke`.
- Product-profile benchmark smoke: `vinfast_profiles_v0_1`, same workload SHA-256 `1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2`, raw bundle `/tmp/g72-benchmark-profile`.
- Matched single-run B0 smoke: historical delivered 395.463 kWh / unmet 294.027 kWh / cost 1,670,258 VND; profile delivered 390.954 kWh / unmet 298.535 kWh / cost 1,645,562 VND. This is a smoke, not the required 8-run R3 evidence.
- Historical/profile smoke both reported zero `power_limit_violations`; this is not a full safety regression gate.
- Docker: unavailable from this WSL shell (`docker info` failed; Docker Desktop npipe API was unreachable), so isolated PostgreSQL backend tests and runtime smoke were NOT_RUN.

## G7.2 v3 takeover — V3-0

- Status: `IN_PROGRESS`
- Agent: Copilot Coding Agent
- Independent review state: `CHANGES_REQUIRED` at mirror `e0b0f68c1be22864067d33a65315e1810e1dd593`
- Local branch/HEAD: `feature/demo-showcase` / `b05054f53b039434cfefcf46fb4a89ad882a4430`
- Scope: reproduce and close the four v2 failures, complete PG/product coverage, benchmark provenance, matched evidence, and final handoff.


## G7.2 v3 completion — ChatGPT takeover (04/12/2026)

**Status:** `G7_2_V3_READY_FOR_REVIEW` · `HANDOFF_READY` (not independent acceptance). Human stopped Luna and authorized ChatGPT to complete V3-0–6. Clean detached mirror input `3c89e8e2865f5b44b1df05e66fd8fa2684e79e62` was reviewed, not the Human local branch HEAD; no commit/push/deploy. Earlier independent review of `e0b0f68` was CHANGES_REQUIRED (1145 backend PASS / 4 FAIL). The 4 tests alone at Luna partial v3 passed; this did **not** prove numerical correctness.

### V3-0/1/2 — source review and repairs

- F01 (P1 completion): v2 VF8 right at SOC 0.799997089639115 (0.000175 kWh unreceived) stalled after flooring a terminal setpoint. Read-only probe of Luna partial v3 at 18:15 found remaining 0.00017500000001905992 kWh; interval 15 min; candidate/approved 0.0007142857143674296 kW; encoded 0.000714286 kW (round up); display current 0.010714 kW; diff suppressed. Luna's battery adapter clamped the response and snapped capacity, including at zero headroom, masking a physically invalid response. Reverted that entire adapter file to v2 byte-for-byte. No model/solver/Guard/tolerance changes.
- The production profile-only DC translation now keeps the exact already-approved positive residual (at most deadband + quantum, sufficient for the observed remaining energy for the approved interval). Use planner observation, not battery ground truth; leave ordinary floor unchanged. Compare terminal desired power with unrounded held actuator command; emit the zero→tiny/changed residual command, not a duplicate when unchanged. Explicit zero clears held DC power instead of stranding a stale command. Same dispatcher and physical checks; no fabricated SOC/event/energy. DecisionTrace records terminal setpoints and actual command. Existing E2E passes; 6 pinned near-target cases (3 models × 0.000175/0.001225 kWh), no repeated command at same tick, measured stored battery energy, SOC 0.8 within existing 1e-10, exactly one completion; additional fault test prevents charging/false completion with all DC ports faulted. Targeted 30 PASS, final PG 38 PASS.
- F02: preserve explicit provider and assert optional policy/version/parameters are unchanged; historical missing planning still resolves configured live strategy, using the actual cached Settings seam. F03: explicit synthetic stateless fork; product dynamic fork registers a populated actual canonical workload and independently adds a vehicle. F04: historical G0 digest unchanged; only project away the Human-approved planning change; preserve full assertions. No updated golden.
- Luna preflight was appropriately located before claim. Reuse same provider validation helper in startup and make_station instead of duplicate rules. Three real PG schemas with intact seed (missing/synthetic/unknown provider) retain zero runs/pins/users/bookings, correct config then starts successfully and marker stops. No claim mock.

### V3-3 — Product PostgreSQL integration

Fixture attaches an actual migrated/seeded/claimed snapshot, configures the same DB schema URL and engine, then detaches/disposes/reset settings; autouse historical fixture excludes these tests. Separate nonprivileged generated schema per product write case, not reused. Final targeted fixed 38 PASS; all protected baseline tests retained. PG role/database `chargepilot_test`, 0 harness schemas left after test+benchmark.

| Matrix | Evidence (real PG; historical regressions remain separate) |
|---|---|
| PG1 | test_run_claim + test_vehicle_catalog: fresh migration, seed 3 then 0, concurrency, immutable revisions/pins, unseeded/nonempty/reuse refusal. |
| PG2 | test_vehicle_catalog_is_public, test_product_catalog_excludes_synthetic_vehicle: 3 models and 3 aliases, correct FR3 11.184/36.078/73.8 kWh, .98 efficiency, DEMO-60/unknown rejected. ChargeRequest extra forbid and actual server pin checks remain. |
| PG3 | test_booking_alias_idempotency_and_live_physics_use_pinned_revision ×3: quote, book/idempotent alias, read actual schema/role/pin, profile, change/cancel, cross-owner refused. E2E product chat canonical booking receipt plus separate near-target physics on pinned catalog. |
| PG4 | Actual SQL trigger rejects missing/cross-run/mismatched revision pin; rollback readback. Published model/technical content, run digest and pins immutable. |
| PG5 | test_dynamic_profile_provider_is_copied_by_the_fork: deterministic 16 generated sessions, all 3 canonical codes, same pin/efficiency/curve; fork isolated. |
| PG6 | test_product_agent_tools_resolve_pinned_identity ×3; real scripted graph/persona JWT in test_e2e_dual_role_booking_battle_and_ai4_why, reject/stale/approve, no writes until confirm. No external LLM. |
| PG7 | Same product E2E captures detached AI-4 snapshot, WHAT-IF, HOW-TO and WHY; same experiment before fork, no live physics/booking/trace mutation; applied=false. Existing full suite retains freeze/readiness/role tests. |
| PG8 | Same E2E runs actual B0/M3a Battle, resident 403, same raw/normalized inputs + pin digest + provider; all emitted canonical code/revision pairs pinned, no live mutation. API DTO used to discard canonical trace metadata: added optional code/label/asset/revision and provenance fields, generated API types and compatibility client checks. |
| PG9 | Real repo SQLAlchemy listener: only pending approvals SELECT at fork boundary; no SQL during fork planner and physics steps; populated live/fork profile state independent; mixed product/legacy full suite passes. |
| PG10 | Real preflight (3 invalid configs), invalid revision curve seed atomic rejection, 3×2 positive terminal + fault test; standalone parity resolver tests preserve same-profile physics. |

### V3-4 — Explicit benchmark & provenance

`eval/run_benchmark.py` defaults historical/synthetic; optional historical/profiles is a research counterfactual only. Canonical-seed requires explicit profiles and new/empty output; reject incompatible canonical/synthetic and protected evidence/archive. Keep all non-provider planning settings. When historical override differs from named YAML, actual config digest is used, source profile noted separately (not false named profile match).

Runtime captures detached catalog provenance once, passes independent copies to admission and AI-4 snapshot fork. ResolvedExperiment schema v2 contains source, manifest/content SHA and revision/curve/capacity/asset/efficiency. Fingerprint excludes random run ID; old schema-v1 artifact recomputes exactly with absent optional field, no evidence rewrite. Raw workload hash retained; new physical hash only normalizes explicit aliases and excludes technical pin metadata; retains capacity, AC/DC/energy/efficiency/consent/arrival/deadline/SOC. Actual PG run ID separate from experiment. Battle shared input validation uses catalog and physical hashes. Test actual benchmark modes, invalid args/output, preserve policy settings, different content/provider changes fingerprint, run IDs do not, old manifest parse/hash.

### V3-5 — Actual matched measurement, exact baseline and final v3

Retrospective independent measured on Python 3.12.16, PostgreSQL 16.2 disposable schemas, identical verified backend dependency manifest, OpenBLAS/OMP single thread. Exact G7.1 baseline mirror `56a0f061f15e667c31ca0e42ad3b7ce2bf379dc1` vs v3 code on mirror `3c89e8e` + this patch: 4 runs each (B0/M3a, hybrid_evening/hybrid_power_drop seed 42, 16 requests each). Current comparator with actual migrated PG seed/claimed snapshot and separately 4 canonical-seed CLI runs plus 4 historical CLI runs (**16 actual runs** total). Non-timing KPIs PG == canonical-seed for all 4; current historical == exact G7.1 for all 4. Same scenario, station physical config and tariff hashes; same normalized physical workload hash, not just same seed.

| Scenario | Policy | SLA on-time | Unmet kWh | Delivered output kWh | Mean wait min | Cost VND | Peak output kW | Replan p95 s |
|---|---|---|---|---|---|---|---|---|
| hybrid_evening | B0 | 66.67% → 66.67% | 294.027 → 298.535 | 395.463 → 390.954 | 233.25 → 233.25 | 1,670,258 → 1,645,582 | 214.853 → 203.564 | 0.0027 → 0.0025 |
| hybrid_evening | M3a | 66.67% → 66.67% | 294.210 → 298.719 | 395.279 → 390.771 | 233.25 → 233.25 | 1,561,553 → 1,537,221 | 209.727 → 198.389 | 0.0150 → 0.0145 |
| hybrid_power_drop | B0 | 66.67% → 66.67% | 305.753 → 307.427 | 383.736 → 382.062 | 233.62 → 233.62 | 1,617,996 → 1,606,086 | 134.461 → 134.461 | 0.0031 → 0.0026 |
| hybrid_power_drop | M3a | 60.00% → 66.67% | 294.289 → 298.700 | 395.201 → 390.789 | 233.62 → 233.62 | 1,561,203 → 1,537,264 | 129.884 → 129.830 | 0.0166 → 0.0193 |

All 16: sampled over-limit minutes = 0; applied hard violations = 0; rejected allocations = 0; blocked commands = 0. Service 87.5% and p90 wait 586 min unchanged. Power-drop incidents planned/applied 4/4, no skipped. Cost lower partially because less charge delivered; unmet energy increased by 1.674–4.509 kWh in these four cases. No claim provider KPI globally improved, p95 timings noisy (not hardware/network/load benchmark), single seed is not fleet/curve validation. Metric peak is port output not grid input; grid efficiency .95 separate. No threshold re-tuning.

Physical config SHA (planning excluded only): `c466d95f88bf35e9295df2c6df9c89abdfec5a5647156284d144313cb9e20be8`; tariff SHA: `ebdcd1825cbafa9a43f1900de4844e9c778fade7626570b99a05df56fed14f9c`.
Both scenarios physical workload SHA: `5b6ed8f12cfd663aef5abad001a5d41a0e3d9527abe3c266c3e84604d5290421`.
Seed content/manifest digest `b152c298f0f5cd6d6af3533d544295c865080f6175691ecc180d0b3ee8104ef4`; PG pinned digest `e7a1d442b683ff0bf28f1a095ce584ff47d550a2204eec8281630157a54a6a2c` (includes effective efficiency). Same technical revision content proved; no fake PG pin in seed mode.

Reproduce independent comparator from evidence bundle with exact historical tree and current patch tree, respectively; current PG mode uses generated isolated schema, migration, seed, claim, attach, detach/close only that schema. CLI paths documented in [eval README](../../eval/README.md). Raw generated files (external transfer bundle, not frozen evidence): baseline.json, benchmark-pg.json, benchmark-canonical/benchmark.json + manifest.json, benchmark-historical/benchmark.json + manifest.json. SHA-256:

- baseline.json: `c5f7e074dd588a54c60d8615a3da7dba73450b6633ca692ca08a53ad9a3da149`
- benchmark-pg.json: `a1279214ff636ced451b58a5e00e3ce510dd45fa75ad1209a01e49308c5ab4a2`
- benchmark-canonical/benchmark.json: `d9b85d21e0945cfa2c97b0dd650b85eb1fbdb9f7d3d666ffd73408eb357aab33`
- benchmark-canonical/manifest.json: `0056a6616653c68a61189f660f0ed38d75bc9f4b540471a8392f70bb01ef29c7`
- benchmark-historical/benchmark.json: `0d1ee674069ae80ea95f53179f02a932611038733073cb64b449d49609334210`
- benchmark-historical/manifest.json: `3311b30a13b55624b7127f271bb910daf03d79c5b8309bf45588dc8e5772c688`

### V3-6 — Verification performed

| Check | Actual result |
|---|---|
| Dedicated PostgreSQL 16.2 + Python 3.12.16 backend | dependency profile PASS; `pytest tests/ -q --tb=short` **1166 passed**, 174.64s, 0 fails/skips. After full pass only test assertions extended (product graph reject/stale and generated workload) and G0 test formatting; targeted final PG **38 passed**. Production code unchanged after full run. |
| Eval | `pytest eval/tests/ -q --tb=short -p no:cacheprovider` **37 passed**, 42.08s. |
| F1 offline + mock, legacy and canonical | All 4 × 55 cases pass dataset/threshold checks (mock 100% kWh from code, safety_zero_fail true); no live LLM. |
| Minimal simulator | New separate Python 3.12.16 minimal profile install/check PASS, **183 passed**, 6.78s. |
| Frontend | Node 24.22.3 (repo recommends 22); generated API and check PASS, lint PASS, types PASS, **108 Vitest passed**, Next/Turbopack build **18/18** pages PASS. |
| Ruff | src/tests/migrations/eval PASS; full src/tests format PASS (269 files); changed Python format PASS. Broader scripts-inclusive lint has 8 pre-existing issues confined to log_antigravity/log_hook/log_manual/submit_log; also reproduced on v2 exact mirror, untouched by authorization (logging scope excluded). |
| Real PostgreSQL + Uvicorn loopback | Fresh separate DB, G7.1 exact head 0006 → 0007, seed 3/0 stable digest, health/ready/vehicles/station/config/tariff 200, FR3 canonical+aliases exact, DEMO-60 404, persona JWT 200. Graceful shutdown (Uvicorn handles SIGTERM then process exit 143), status stopped, 3 pins, different run ID refused exit 3. No existing user DB touched; 0 generated test schemas remaining. |
| Docs / diff / protected | PASS; G0 snapshot, tariff, historical vehicles, seed, LLM cases/thresholds, optimizer, Guard, curve coefficients, golden, migrations and frozen evidence unchanged from input. Adapter restored to v2. No CI change. |
| Deferred | Actual Docker daemon/image integration, public deployment, real LLM, browser E2E, G7.3–6, historical data migration/retention, CI provisioning not run/authorized. |

Protected SHA-256:

- tariff: 5112863f7100a893eb7374f1986e9395260d88316e863cddf568c582fb1e0111
- historical vehicles: 68d16a96f47ed495d652e74018d49d4fe4a80cec4c07d384eec85bfb6347b2b2
- F1 dataset: a1b2cec5071c73ded22c0558ec039119dc84e746030029e401a3592b9f0ad092
- thresholds: 00adf51bee2fdd9020d1f5d06850a150d098b67a1c09292470ddba3d6e6611b6
- G0 station snapshots: f9d292705f34fc7415e72ff3fc57739010d42eb30e8121742c3d1e08d2e996a5

**Remaining:** Human applies validated patch to actual local worktree, runs dedicated test service + verification commands/log bundle, shares terminal output and mirror ref for independent review. Treat all code and candidate numbers as not yet accepted; do not start G7.3 or touch a used DB. ADR-023 Proposed.
