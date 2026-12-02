# ChargePilot P-019 — Independent acceptance Gemini checkpoint
**02/12/2026 (UTC+7)**

Candidate: [2133dea1 — Upload Gemini fix UI demo](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/2133dea1d6d4cb33be5715d63d042ba28ff6a296). Previous Codex checkpoint: [b1c4bf9](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/b1c4bf9da77b6fffc07348b7d2fdfd7d1d648c08). Hotfix V4 mirror: 69dcb1d0d6298337897c25cc5ff9ab86e89ac1b8. Actual target branch demo-3d-integration at BASE 4d57836933626d812ace5598215519022751f953 (reported by Codex/Gemini). Mirror is not the target branch.

**VERDICT: APPROVED TO RETAIN IMPLEMENTATION AND FIX/TEST — NO-GO MERGE.** Strong progress: G2 backend/artifacts, G3 UI and G4/G5 groundwork follow plan. Remaining issues are real integration bugs, not merely missing full test run. Do not restart or revert to the old demo.

## 1. Evidence and limits
- GitHub compare [Codex → Gemini](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/compare/b1c4bf9...2133dea): 32 changed files, no deletions of files. [V4 → Gemini](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/compare/69dcb1d...2133dea): 53 files, including four deliberately excluded .github files in mirror. No changes to negotiation parser/backend, AI-4 jobs, Safety Guard, optimizer, kernel or canonical config since Codex checkpoint. Gemini's G0 report confirms protected diff empty and 4 workflows/governance files present in real workspace.
- Read all changed source and tests, checkpoint, related current models/auth/ws/API. Compared actual OpenAPI objects: 57 → 58 paths, exactly one new route /api/v1/demo/replay, 13 new schemas, zero changes to existing paths/schemas. Generated schema.d.ts additive (462 lines); current export check reported PASS by Gemini.
- Independently downloaded both gzip files and verified Git blob SHA and compressed SHA-256; Python validated all 5,764 frames. Ran actual replayAdapter.ts validation with Node 24 --experimental-transform-types, actual unchanged sceneLayout.ts and static geometry/env stubs (no browser/WebGL). Both real bundles pass; 8 deliberately corrupted variants also incorrectly pass (see §4). Parsed 11 downloaded Python sources with ast; no syntax errors.
- No full target checkout or installed project dependencies available here. No independent pytest, npm build, browser/WebGL, real LLM or GPU benchmark. Reported test results below are Gemini's evidence, not independently reproduced. No code edits on GitHub; no commit/push.

## 2. Plan alignment and protection

| Gate | Independent assessment | Evidence / gap |
|---|---|---|
| G0 | PASS scope (reported actual BASE audit) | Same target and S9 decision, protected files reportedly intact; final local diff audit still needed. |
| G1 | PARTIAL | Reuse same engine, one WebGLRenderer + scissor, added guide path/fact bubbles; no real browser/10 reset/FPS proof. |
| G2 | PASS artifact & backend implementation; PARTIAL gate | Real runner observer/collector, official cumulative cost, profile, typed DTO, API tests, schema regenerated. Strict browser validation defective. Final provenance/export pending. |
| G3 | PARTIAL, substantial implementation | Actual offline adapter, Battle, timeline, KPI, Presentation, trigger and 429 last-good. Validation/continuity/source correctness issues and browser smoke remain. |
| G4 | PARTIAL, substantial implementation | Scoped ChatPanel and RAM clients, booking clone/HITL wiring; false-success and pending state, effective vs original SLA/mode and logout/generation issues. |
| G5 | PARTIAL, substantial implementation | Actual REST/WS adapter and AI-4 context banner, backend E2E; Live isolation not enforced end-to-end, stale state/role leakage and no browser/user journey. |

### Reuse / AI protection
- Gemini modifies StationScene3D only 44 insertions/2 deletions, adds guide path/bubbles; DualCanvasRenderer/sharedAssets/sceneLayout unchanged from accepted Codex checkpoint. Actual route now DemoWorkspace, DemoSceneViewport from existing engine.
- No modifications to src/services/simulation_service.py since Codex; original optional observer/isolated runner design retained. Replay uses same real B0/M3a, shared frozen workload, S9 isolated config; no simulator/optimizer algorithms in JS. Tests assert replay leaves canonical runtime/DB unchanged.
- AI-1 V4 parser/regression untouched versus Codex and V4; AI-4 backend/LLM unchanged. ChatPanel patch: useSessionScope/useApiClient + optional onBookingConfirmed callback only; ChatAdvisory and NegotiationCard similarly inject scoped API, no rewrite negotiation rules. Default hooks/client fallback retained. These are appropriate additive boundaries, not evidence of backend regression. Need verify global product tests and stale-scoped sessions.
- New E2E actually runs API + lifespan + SQLite, mocks only LLM boundary, asserts AI-1 explicit HITL, replay + clone ID/urgent, DB/runtime isolation, AI-4 grounded WHY, Operator WS and resident 4403. Good evidence of wiring; not browser E2E or proof of WHAT-IF/HOW-TO real LLM. Clone request is manually assembled in test, not generated by UI, so it does not test frontend mapping/state failure.

## 3. Independent data checks
Two exact Git blobs:
- evening SHA-256 5bf66cedbe89ffd148b14249c75fce536491f1fbe23b0d7a3411af2a15e34a08 (148980 bytes, blob 6c94ae6ff20a25bdf4a559633276bdf09e9c6ea6).
- power_drop SHA-256 fa6834942aa24854a71b9eb8e9fbf9797ce659692efe0d055b49a3d85d0f0794 (149954 bytes, blob 1b111062a6a14c76c021774ca8c7f39f33af20bb).
- 1441 frames per policy; all 5764 frames: 9 connectors/six cabinets (3 AC + 6 DC), same seed/workload/config/tariff/scenario hashes per pair, queue/occupancy and connector power, timestamp spacing, limits and actual tariff 100%; input=output/0.95. Recomputed backend cumulative-cost series from exact frame input power and hourly prices, including initial zero and excluding final non-interval frame, equals each frame's integer cumulative cost; final equals runner KPI. Both scenarios' physical data matches previous Codex bundles exactly for shared fields (excluding event IDs/events); final KPIs identical except wall-clock replan latency.
- Both drop traces: power limit 150 kW at minute 420 (19:00), restores 260 at 540 (21:00); DC-01-2 fault at 480 (20:00), restore at 600 (22:00); zero skipped. No grid/applied hard violations in these runs.
- Hero arrives 20:00 52%, last visible 06:29 57.975941%, target 85 NOT achieved, all four traces. Do not change this result to impress judges; sample story can state unmet target. Actual live AI-1 negotiation is a separate context.
- Replan P95 timing changed (normal 3.1/16.2 ms; drop 3.2/16.7 ms); no deterministic equality requirement.
- Provenance recorded dirty BASE 4d57836..., fingerprint c4e0467569c3e3e27c8dad9c323ff9e81a8f45312ae94dc9c5e7520e35dd741d (report says final regeneration still pending). Actual source fingerprint not reconstructed from complete repo.

| KPI | Evening B0 | Evening M3a | Drop B0 | Drop M3a |
|---|---:|---:|---:|---:|
| Feasible on-time | 62.5% (10/16) | 62.5% (10/16) | 62.5% (10/16) | 56.25% (9/16) |
| Mean wait min | 256.59 | 256.59 | 256.94 | 256.94 |
| Cost VND | 1,018,933 | 955,040 | 993,037 | 953,803 |
| Energy by deadline (kWh) | 395.463 | 395.172 | 383.736 | 395.094 |
| Grid/applied hard violations | 0/0 | 0/0 | 0/0 | 0/0 |
| Peak output kW | 214.853 | 209.653 | 134.461 | 131.022 |

Savings 6.27% evening; 3.95% drop, but on-time drops by 6.25 percentage points in drop. 15/17 served both. These are scenario-specific KPIs, not general performance guarantees.

## 4. Defects to fix (priority ranked, line numbers at candidate)

### P0-A — Live/AI demo boundary: unsafe to call a normal or remote backend
Files: liveAdapter.ts:43–53, 180–218, 285–294; demoSessionStore.ts:108–138; env.ts; src/api/simulation.py: POST /incidents; DemoWorkspace.tsx:177–208, 720–740, 1121–1163.
- isLocalDemoBackendUrl only checks REST hostname. WS_URL can be set separately to a remote host; ReconnectingSocket sends JWT in an auth message to its configured WS URL. No WS origin/port/scheme pairing check. This is a concrete missing guard, not evidence that an actual token has leaked.
- Localhost is not sufficient to prove isolated demo runtime/DB: API's existing simulation/incidents endpoint directly mutates current runtime and is Operator-only, but has no demo flag check. require_demo_backend guards only /demo/replay. Live incident, demo login and ChatPanel endpoints do not consistently require demo opt-in/non-production. Demo login/replay can also send requests to remote API_URL. Need explicit safe server handshake/capability and demo-only incident route guarded server-side; preserve legacy endpoint semantics. Configure/verify separate DB in local runbook. Block interactive demo/auth/live on disabled/non-demo/remote/mismatched endpoints; offline replay remains available. Never use real prod to test.
- Role tab switching doesn't exit live (effectiveSourceMode depends on token, not part). Resident view can show operator snapshots/controls while op token stays active. Keep live operator-only; on resident switch exit live or restrict all access, hide stale live data/actions; keep two RAM tokens separate.

### P0-B — Replay validator not fail-closed (independently reproduced)
Files: replayAdapter.ts:177–348, 351–415. Existing tests cover real traces and some malformed cases, not complete contract. Node executed exact validation logic against cloned actual evening bundle, with only import/env and static geometry adapted. All 8 inconsistent mutations incorrectly accepted:
1. left.provenance.policyId = NON_EXISTENT;
2. first frame sourceKind=live, profileId=BAD, policyId=invalid;
3. negative finalKpis.energyCostVnd and huge bogus cumulative cost;
4. frame gridInputKw=10000 and gridOutputKw=-1 (contradicts actual bays/limit);
5. bundle.incidents contains fault while provenance planned/applied=0;
6. both sides horizonMinutes changed to 10 with first 11 frames retained;
7. scenarioStartIso="garbage";
8. different baseCommit between sides.
- Enforce S9/9/1441, B0/M3a current registry set, valid sources/policy/profile/scenario/timezone per frame, timestamps relative to scenarioStart, strict incident counts vs bundle list and actual evidence; finite nonnegative relevant fields/physical states/queue/bay mapping, grid accounting, cumulative final equality, KPI types/ranges, provenance pair. Do not reject legitimate traces with hard violations merely to conceal results: consistent evidence is required, not unconditional zero-violation. Validate request/response identity (scenario, revision, seed, hero, urgent, incidents) vs request, static source expected. Reuse existing typed contracts, not a duplicate simulator. Test 8 mutations + authentic bundles; retain last good on invalid response.

### P0-C — Clone/HITL UI falsely reports success, loses context, may expose stale booking
Files: DemoWorkspace.tsx:253–306, 394–421; DemoAssistantDrawer.tsx:123–187, 215, 258–338, 358–408; bookingMapper.ts:21–94; demo_scenario.py:27–47, 135–172.
- runSpecOrStatic catches errors and returns normally; handleApplyHeroClone then seeks regardless of success. Drawer awaits and emits success even on 429/422/network/invalid trace. Tests cover 429 on incident, not clone.
- Without Operator, spec.hero_override set but rendered bundle still old. Drawer says “Đang dùng bản sao” while only pending; login does not trigger explicit pending rerun. Add clear pending vs applied state, explicit apply after Operator login, outcome typed/throw, seek only after successful new bundle. Preserve last valid scenario and all chosen incidents/urgent on failures; don't silently change arrival time for urgent at end of horizon (currently clamps to 1320). Distinguish scenario switch (intentional default incidents) from toggling a specific incident.
- On resident logout/relogin confirmedBooking/local clone message not reset, late /current response can display previous account's booking although mapper rejects owner at apply. Key or generation-scope UI, query/cache and in-flight calls; clear resident-linked pending/applied personal data on session change as appropriate (keep anonymous offline sample). 401 replay direct fetch should clear only matching Operator generation, not a newly logged-in session.
- Mapper reads effective booking.request, not original_request; backend _booking always chooses mode by zone (AC reservation/DC walk-in) even though target ChargeRequest supports independent mode. Consent delay is silently clamped to 1440. Preserve accepted effective commitment/time/mode/consent exactly or reject unsupported mapping, label effective vs original SLA and simulation-date normalization explicitly. No true booking write for clone. Treat source ID as client-declared provenance (not backend-validated DB ownership), UI selects current booking under resident token; do not claim authoritative source verification absent server check. Existing current-booking API allows user to explicitly choose current validated booking; no requirement to invent multi-booking UX.

### P1-D — Live lifecycle/source correctness
Files: liveAdapter.ts:83–141, 180–280; DemoWorkspace.tsx:177–209, 528–543, 588–607, 759–800, 1040–1052, 1226–1241.
- WS snapshot can precede booking metadata refresh: fallback SOC 20→80, VF8, grid energy 20, AC zone for unknown booking; actual WS data lacks physical SOC in contract (existing SessionProgress only delivered_grid_kwh). Correctly label derived SOC estimated (or unknown if booking/metadata absent), no invented values. Do not pretend model fallback is actual vehicle identity (distinguish visual proxy).
- Concurrent refreshRest calls can overwrite newer WS snapshot; stale session generation not captured; use abort or monotonic generation/request/version/timestamp checks, no out-of-order overwrite. WS close clears current operator unconditionally; bind to original generation; restart/stop on role token/generation change, remove stale snapshot on exit/401/expiry; failed initial REST currently swallowed then opens WS. “open” status before auth acknowledgment/snapshot is not proof of live data. Hide/disable mutations before demo capability + authenticated snapshot. Fix reconnect/lifecycle tests (including stale role and metadata).
- Replay toasts always computed from currentFrames, can appear while live; story/KPI/timeline still clickable in live, tariff defaults “Bình thường” when live tariff absent; labels must not mix old replay with live. Source-specific UI; KPI explicitly labeled last replay or disable in live, only live event/actual/unknown tariff facts, no hidden playback.
- Story chapters hardcoded hero name/52→85/06:29/58% and “0 vi phạm”/1200 causal narrative even for modified workload. For sample default only or render from actual spec/events/KPI dynamically; do not claim real AI-1 observes S9 replay. Sample drawer currently uses real clone hero values under SAMPLE label; correct label. Use actual result for failed SLA, no fabricated success. Theory 24h presentation duration ~163.5s/170.5s including fixed pauses at key events under ideal timer; measure actual 3–5 min guided pitch, not fabricated FPS/time.

### P1-E — Acceptance evidence pending, no merge yet
- Finish browser real WebGL: G1 9 checklist points, single/Battle, both real traces 9 connector IDs, fault/restore/queued/finished/paused, camera/picking, resize, 10 resets/dispose, console errors, frame/memory/drawCalls, measured FPS on Intel UHD 620 if available (>=30 Battle, >=45 single), real 3–5 min pitch.
- Full browser path test with local demo DB and real two roles including actual clone click -> request -> applied snapshot, invalid/401/429, AI-1 HITL confirm and AI-4 WHY/WHAT-IF/HOW-TO (mocked LLM wiring explicitly, real key optional). WS reconnect and role switch; preserve legacy UI. Need actual G5 test beyond backend E2E and mocked frontend unit tests.
- Final Python export and API/schema generation, lint/format, full repo regression (+ simulator separately), diff audit, actual runbook. No full CI after Gemini. Test status reported:
  * G2 focused 14 pass in 27.18s, Ruff 273 files + OpenAPI PASS at that stage.
  * G3 FE 84 pass/22 files, typecheck/lint/Turbopack build PASS.
  * G4 scoped/legacy subset 20 pass/4 files.
  * G5 FE 92 pass/25 files, lint/typecheck/build PASS (18 routes); backend 2 isolated E2E pass in 7.55s (mock LLM boundary).
  * No latest full backend regression, final Ruff, browser smoke, final diff audit, runbook. Architecture local ignored dir problem from BASE must be reproduced/isolated transparently, not modify architecture test.

## 5. Owner decision and Codex continuation
Keep all correct implementation. Work in target branch, do not clone/merge mirror or redo G0–G5. Fix P0-A/B/C first, P1-D next; scoped changes and new regression tests only. Then P1-E full validation. If time is short, prioritize offline/Battle and safe isolated demo; disable unsafe live entry until capability gate is proven, record G5 PARTIAL. Do not remove AI-1/AI-4 protection or fake metrics. Existing baseline already supports canonical 4/106 live separate from S9 replay; do not change canonical to 9 for visual consistency. In generated UI, explicitly label live canonical demo vs replay S9.
See CODEX_DEMO_FINALIZATION_PROMPT.md for actionable scope.
