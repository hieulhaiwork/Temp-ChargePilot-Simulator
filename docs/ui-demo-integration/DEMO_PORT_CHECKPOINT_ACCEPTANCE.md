# ChargePilot — Independent acceptance: Codex UI demo port checkpoint
**Ngày:** 02/12/2026 (UTC+7)  
**Candidate:** [b1c4bf9 — Upload UI demo integration (Codex out of token)](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/b1c4bf9da77b6fffc07348b7d2fdfd7d1d648c08)  
**Old demo reference:** [1430b71](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/1430b71a010e3304e276c2ca8d8a2032fa2723f2)  
**Hotfix V4 reference:** [69dcb1d](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/69dcb1d0d6298337897c25cc5ff9ab86e89ac1b8)  
**True target BASE, reported by Codex:** `4d57836933626d812ace5598215519022751f953` in P-019, branch `demo-3d-integration`. The authoritative team repo comparison returned 404 from this review environment. 
**Verdict:** **APPROVED TO CONTINUE FROM G2 — NO-GO MERGE / FULL DEMO ACCEPTANCE.** Direction and reuse pass; no source-level regression found in protected AI logic; G1 and G2 partial; G3–G5 unfinished.

## 1. Scope and evidence
- Read named mirror commits, full changed-file list for V4 -> candidate and demo -> candidate, source of demo/runner/API/tests, checkpoint report, original V3 + port V2 decisions. Two user-excluded folders (.github and demo-integration) are not considered code-port defects; mirror is not a mergeable branch.
- Compared the exact uploaded versions of AI-1 V4 parser and regression test (byte and Git blob hash equality), runner AST and textual diff, renderer code, profile and actual runtime composition path. 
- Decoded both gzip artifacts and verified Git blob hashes against GitHub. Independently validated all 5,764 frames using Python; independently executed original `sceneLayout.ts` index/mapper on all frames with Node 24, extracting actual scene constants and stubbing only Vector3 geometry for static layout. No WebGL renderer was executed.
- Python AST parses on the downloaded Python sources. No full npm build, pytest, live backend, API E2E, WebGL, or hardware FPS verification on this review machine: full P-019 checkout and dependencies (pytest, SQLAlchemy, EV2Gym, LangGraph, Three.js node_modules) unavailable. The checkpoint's local test results are **reported by Codex**, not independently reproduced. No repo files edited, committed or pushed.

## 2. Criterion 1 — Reuse of demo-3d-test: PASS
Exact line comparison of the original and ported engine (matching lines in order; not % of functionality):
| Engine source file | Original lines | Matching lines | Retention |
|---|---:|---:|---:|
| StationScene3D.ts | 1,348 | 1,289 | 95.6% |
| DualCanvasRenderer.ts | 449 | 437 | 97.3% |
| sharedAssets.ts | 1,474 | 1,427 | 96.8% |

- Preserved Three.js visuals, VF3/VF8/VF9 geometry, landscape, animations (entry -> queue -> bay -> departure), LED, cable pulse, plumbob, camera, graphics, single WebGL renderer with setScissor, shared assets and stats.
- Added `sceneLayout.ts` to validate one-to-one connector/scene bay/cabinet binding, dynamic configuration and exact queue/occupation. No former hardcoded 9 active connectors in engine; only actual mapped cabs rendered. New paused state distinguishes 0 kW from throttled >0.
- `DualCanvasRenderer` resets render stats explicitly to include both scenes, updates anisotropy once per shared texture; StationScene3D isolates material configuration and improves ownership/disposal. Actual GPU memory/FPS requires device tests.
- Old page.tsx was 1,460 lines; new route 9 lines delegates to DemoPreview/DemoSceneViewport. DemoSpotlightTour retained. Currently no replay adapter, KPI modal, Assistant Drawer or role controller. This is staged G1 scaffolding, NOT a complete transplant of user-facing features. Do not restore removed old logic blindly; port UX in G3/G4 with new contract and actual API.

## 3. Criterion 2 — Protection of AI-1/AI-4/core: PASS static, runtime regression pending
[V4 -> candidate comparison](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/compare/69dcb1d...b1c4bf9): 32 changed files, 22 additions, 6 modifications, 4 removal files all in deliberately omitted .github. Excluding user-omitted workflows: 28 changes.
- No changes to src/services/copilot (AI-1 parser, negotiation lifecycle, WHY/WHAT-IF/HOW-TO jobs), src/llm_chat, guard, optimizer, simulator kernel, existing station/tariff/scenarios, ChatPanel or chat-resume tests.
- AI-1 V4 parser `src/services/copilot/negotiation_nl.py` exact blob `fa02d833c33da8d355fba733eca84418a26da385` in V4 and candidate. Regression `tests/test_services/test_ai1_g3_negotiation_nl.py` exact blob `9672c7265b926c3ab66c5feeff97c24e345c9937` in both. Independently checked full downloaded bytes. All V4 fixes and tests are preserved at source level, unlike stale demo snapshot.
- `tests/test_services/test_what_if.py` differs from mirror V4 by the known later CI stabilization (poll 0.01s, fail fast on terminal wrong status, 20s timeout only in native cancellation case). Checkpoint says it was part of target BASE/PR31; actual team SHA not independently accessible. No WHAT-IF service implementation change; assertions `8 not in observed_grid and 20 in observed_grid`, applied=false remain; not evidence Codex weakened test.
- Existing modified files: FE package files (add three/@types/three only), BackendStatusBanner (skip backend health query on /demo, Suspense wrapper for prerender, test normal operator path); src/main.py (import/register demo router); simulation_service.py. AST comparison of existing runner top-level definitions: only _run and run_scenario changed; compute_kpis, generate_bookings, other functions unchanged.
- Runner changes additive keyword-only `trace_observer=None, station_config=None, workload=None`; default calls preserve old config/generator path. Supplied workload copied per run; duplicate IDs rejected. Optional observer deep-copies station, events, bookings, physics SOC map, result/outcomes. Frames before minute step and after last step; no optimizer/guard changes. Test explicitly mutates callback inputs and asserts result/outcome parity; actual runtime test not independently run.
- `build_sim_runtime` unchanged and creates fresh simulator/scheduler + memory store/sinks; S9 config validates merge against catalog via separate YAML, canonical 4/106 remains untouched. `src/api/demo.py` new operator auth, production disabled + explicit CHARGEPILOT_DEMO_ENABLED=1, in-process lock and no-store. This is re-simulation, not live adapter. Need E2E test auth and no live mutation before merge, not merely source review.
- **Remaining necessary proof:** compare against official BASE with locally available git, full backend/frontend regression after G2/G3, generated API additive diff. .github on real branch must remain intact. The review does not certify all runtime behaviors as regression-free.

## 4. Criterion 3 — Alignment with plan V2/V3 + newly confirmed S9
The checkpoint states owner approved S9 (3 AC, 3 dual-head DC, 9 connectors, 260 kW grid, 0.95 conversion efficiency, AC/DC zone budgets 33/214, canonical 4/106 preserved). `src/services/demo_profiles/s9.yaml` matches it, including power drop 150 kW 19:00 to 21:00 and DC-01-2 fault 20:00–22:00. B0 vs M3a restored per plan. Source is real Python runner, not UI simulation. 
| Gate | Verdict | Evidence / remaining |
|---|---|---|
| G0 | PASS scope/source; reported baseline | BASE and V4 correct by checkpoint/static comparison; mirror SHA vs original local source not same history and true team SHA unavailable independently. |
| G1 | PARTIAL | Strong visual engine port; dev only mock G1 3 frames 1 connector, labeled; 79 FE tests and Webpack build reported. 10-reset mock scene test exists but real browser 9/9 checkpoint + iGPU FPS + memory/console not run. |
| G2 | PARTIAL (backend substantial complete) | Observer, collector, isolated config, artifacts, backend tariff + final KPIs; artifact checks pass independently. Profile-specific runtime/API tests, final source fingerprint/regen and browser integration pending. |
| G3 | NOT RUN / backend groundwork only | Two B0/M3a bundles and replay endpoint exist, but no adapter, no actual playback, key events/timeline/cost chart/KPI UI/trigger integration. Schema stale. |
| G4 | NOT RUN | Concrete hero in workload, but no real booking/ChatPanel/role auth integration. Hero outcome unfavorable (see §5). |
| G5 | NOT RUN | No live adapter, no role-specific auth/WS or Copilot connection. API re-simulation not live. |

### Codex-reported local tests (not independently rerun)
G0 lint/format 266 files, make openapi-check before new API, FE lint/typecheck/75 tests passed; baseline full tests+simulator 1267 pass/8 skip/1 fail due ignored local claude_rd directory; targeted architecture test passed on archive, NOT a full clean-base rerun. AI-1 integration test first timed out under socket permission; targeted pass with expanded privileges. Turbopack build baseline failed internal port, webpack passed. G1 reported 79 frontend tests, typecheck/lint and webpack build passed. G2 reported 16 focused observer/collector/runner tests passed; no full after-G2 regression recorded. Distinguish test environment findings from current candidate CI.
 
## 5. Independent artifact evidence
Checked 4 × 1441 frames: 9 unique connectors across six cabinets/3 AC+6 DC, minute/time monotonic, queue/booking/port consistency, positive power for throttled/charging, zero power paused/finished/queued, actual output sum, input=output/0.95, no over-current grid limit, per-minute tariff based on backend config, cost recalculation excludes final non-interval frame, output peak, incident events/timings, both policies' workload/scenario/config/tariff/seed/fingerprint metadata equal as appropriate. No defect found in those checks. Profile approved base and dirty fingerprint are recorded, but not yet independently reconstructed from full source checkout. 
- evening compressed SHA-256: 829a22e3243956e1e7013c671ccf50c254336cfc870f048118f9d322678713e4
- power_drop compressed SHA-256: 4035f1e1f749c11c97934197ed6249316f676abe6634de5a670f8ae583793c67
- 17 observed bookings each (16 canonical synthetic + hero); same seed=42, profile S9; 0/0 and 4/4 incidents, skipped=0.
- Provenance base=4d57836..., dirty=true, fingerprint=a3c586650436427f7405a0ea52ef832223cb60d94732cb10a5246f9914d5e20b. This is honest, not a fabricated clean SHA. Final export should be regenerated after relevant changes.
- Both normal/evening trace pairs: `sceneLayout.ts` actual validation passed all frames, with static scene geometry stub only. This does not represent rendering or performance.
- Backend `compute_kpis` returns peak load **output** kW, not grid input. UI must label properly.

### KPI (actual artifacts, not independent simulator rerun)
| KPI | Evening B0 | Evening M3a | Power drop B0 | Power drop M3a |
|---|---:|---:|---:|---:|
| On-time (feasible) | 62.5% (10/16) | 62.5% (10/16) | 62.5% (10/16) | 56.25% (9/16) |
| Mean wait (min) | 256.59 | 256.59 | 256.94 | 256.94 |
| P90 wait (min) | 609 | 609 | 609 | 609 |
| Cost VND | 1,018,933 | 955,040 | 993,037 | 953,803 |
| Delivered by deadline kWh | 395.463 | 395.172 | 383.736 | 395.094 |
| Grid limit violation / applied hard violations | 0/0 | 0/0 | 0/0 | 0/0 |
| Replan p95 ms | 3.2 | 15.8 | 5.4 | 16.8 |
| Guard blocked | 0 | 0 | 0 | 0 |
| Served | 15/17 | 15/17 | 15/17 | 15/17 |

Cost reduction M3a: 6.27% normal, 3.95% power_drop. On-time unchanged normal, 6.25 percentage points worse in power_drop. Different workload/policy/profile than old demo; do not directly compare absolute KPI to old B0 vs M3b. Tariff verified=false (simulation assumption, not EVN bill). 
**Hero:** exact Persona Nguyễn Minh Anh, VF8 52→85%, arrives 20:00, deadline 06:30 next morning. In each of 4 traces the first frame 480 SOC 52%, last visible frame 1109 (06:29) SOC 57.975941%, maximum observed same value. No evidence hero reaches 85%. This is a valuable AI-1 negotiation/HITL demonstration opportunity, not a reason to modify core, artifacts or cherry-pick a misleading seed. Describe unmet target honestly; if a success storyline is needed, use openly chosen reproducible separate scenario and report original/effective SLA. No unsafe auto-approval.

## 6. Issues to close before proceeding/merge
1. **P0 merge blocker — OpenAPI stale:** new `POST /api/v1/demo/replay` registered unconditionally in src/main.py, runtime guard only at request. `frontend/openapi.json` actual fetched snapshot has no route and was unchanged from V4; generated TS schema unchanged. Snapshot script imports app.openapi() and compares exact output, so expected to fail CI as soon as full test/check runs. Regenerate `make openapi` then `(cd frontend && npm run gen:api)`; verify additive diff and `make openapi-check`. Not an AI regression; G3 left unfinished.
2. **P1 — G3 UI not integrated:** DemoPreview.tsx only renders empty base + dev button "Kiểm tra dựng cảnh" -> 3-frame mock. No loadBattleTrace/gzip parser, no actual B0/M3a replay or 24h controls. Production empty by design, not working demo. Implement data validation including schema, timestamps, equal hashes, incidents, source labels, key events; real source-based tariff/cumulative series, no JS tariff hardcode. Backend returns exact tariff and final cost but no cumulative field yet; can expose integral from same accounting path, or show only official final until implemented. Do not call recomputed replay 'Live'.
3. **P1 — Direct S9 API testing missing:** test_demo_trace_service exercises canonical config, test_trace_observer mutates copies; no actual S9 and endpoint auth/concurrency/production-off/invalid incidents/store isolation tests. Add tests for operator 200, no token 401, resident 403, opt-in/production 404, invalid 422, busy 429, actual fault/restore, workload equality and no mutation. Current lock process-local (fine for intended single-worker local dev, not a multi-worker global quota). API depends on git metadata; non-git deployment fails 503 by design, keep local-only or supply explicit build provenance in future. `CHARGEPILOT_DEMO_ENABLED=1` uses getenv, must export shell variable, not assume .env keys present in os.environ.
4. **P1 — Hero continuity/source:** no custom selected booking field in DemoReplaySpec yet; current hero static and sourceBookingId null by design. G4 must reuse target ChatPanel V4 and explicit selection/approval, preserve selected booking, urgent and incidents through re-run, separate role sessions. No fake completion; G5 actual REST/WS in isolated backend only, never production.
5. **P2 — Polish:** scenario description inherited from canonical 4/106 even though name rewritten S9; check visible labels. G3 label dynamic and distinguish peak output/input, tariff assumption. Measure real GPU performance and reset/dispose across repeated timeline/resize. 
6. Final source audit + regenerate trace and rerun regression, ensure .github remains on actual branch. Do not modify AI/optimizer to optimize a demo KPI.

## 7. Resume recommendation (save allowance and prevent repeated work)
Proceed from existing checkpoint; no G0/G1/G2 rewrite. First audit present code and lock BASE. One focused phase: **close G2 + G3 (offline replay/Battle)**, retain Three.js engine and existing collector/profile; implement replay decoder + validation, 24h playback/pause/seek/reset/key events, KPI, source badge and fault-replay. Regenerate OpenAPI/schema, add targeted S9/endpoint/data tests, update checkpoint. Then run regression/build once for completed slice. Record status of remaining hardware/LLM/live. Next separate phase G4/G5 only after review. Do not overwrite code with old demo or auto-commit/push.
Commands to run in user's local target (not executed here):
```bash
cd ~/Projects/P-019
git branch --show-current
git status --short
git diff --stat 4d57836933626d812ace5598215519022751f953
git diff --exit-code 4d57836933626d812ace5598215519022751f953 -- .github config src/optimizer src/guard src/simulator src/services/copilot src/llm_chat
git ls-files -- demo-integration/

# Activate project Python environment.
make openapi
(cd frontend && npm run gen:api)
make openapi-check
python -m pytest tests/test_services/test_trace_observer.py tests/test_services/test_demo_trace_service.py tests/test_api/test_openapi_snapshot.py -q
# Include new S9/API tests after adding them.
python scripts/export_demo_traces.py
make check-all
make web-check
```
For current preview only: `cd frontend; npm ci; npm run dev -- --port 3001`; localhost:3001/demo, click "Kiểm tra dựng cảnh" (development only). Real two-policy replay and LLM demo not implemented in candidate.
**Final decision: accept work completed to date as partial, proceed not redo; no merge until required gates and regressions close.**
