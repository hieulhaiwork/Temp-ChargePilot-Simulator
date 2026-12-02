# ChargePilot Demo 3D — Tiến độ port

## Checkpoint cần đồng bộ

Codex nhận phạm vi kiểm tra G0 theo chỉ thị ngày 02/12/2026 trên `demo-3d-integration`. Checkpoint demo nằm tại báo cáo này theo chỉ thị port V2. `HANDOFF.md` tiếp tục ghi lịch sử Phase 1, AI-4 và Hotfix AI-1.

## G0 — Baseline Lock

| Mục | Bằng chứng |
|---|---|
| Workspace | `/home/lehieu/Projects/P-019`, branch `demo-3d-integration` theo chỉ thị trực tiếp. |
| BASE | `4d57836933626d812ace5598215519022751f953`, bằng ref `origin/develop` cục bộ lúc tiếp nhận. Gói tham khảo thiếu `BASE_COMMIT.txt`. |
| V4 và CI | First-parent chứa PR #30 (`6e5260e`) và PR #31 (`4d57836`). Parser phủ định theo mệnh đề, các ca hồi quy lựa chọn phương án, WHAT-IF cancellation, ChatPanel và ca chat-resume có mặt. Cả bốn tệp `.github/` có mặt trong HEAD. |
| Gói tham khảo | Manifest đủ 20/20 đường dẫn. Nội dung từng tệp khớp byte-for-byte với commit demo cục bộ `8ad162e6db5fbb1684e7def1fcb5f346ce624c3e`. SHA mirror khai báo `1430b71a010e3304e276c2ca8d8a2032fa2723f2` chưa kiểm trực tiếp vì thiếu object, thiếu `SOURCE_COMMIT.txt` và URL mirror không trả nội dung trong phiên. Hai báo cáo review tùy chọn vắng mặt. |
| Trạng thái Git đầu vào | Diff tracked rỗng. Toàn bộ untracked nằm trong `demo-integration/`, xác nhận người dùng cung cấp làm nguồn tham khảo. `git ls-files -- demo-integration/` rỗng. Gói lớn hơn manifest và chưa được ignore cục bộ. Bỏ qua các tệp metadata Windows và dùng whitelist. |
| Sai lệch checkpoint | RECOVERABLE vì §1.8 mô tả nhánh Hotfix cũ. Đối chiếu với Git và phạm vi port mới. Gói reference được giải thích, phân loại MINOR. |
| Topology | Owner duyệt S9 biệt lập gồm ba tủ AC 11 kW, ba tủ DC 120 kW, chín cổng thực, trần vùng 33/360 kW, ngân sách 33/214 kW và trần lưới 260 kW với hiệu suất 0,95. Nguồn giảm 150 kW lúc 19:00 và phục hồi 21:00. Cổng DC-01-2 lỗi 20:00–22:00. Canonical vẫn dùng bốn cổng, 106 kW. |
| Điểm tích hợp | Catalog nạp cấu hình, biểu giá và kịch bản. Runner `run_scenario` dùng `build_sim_runtime`, `control_loop.on_minute` và `compute_kpis`. Runner hiện thiếu observer. Có `StationEvent`, `SessionOutcome`, registry B0/M3a, `require_operator`, API hiện hành, job WHAT-IF và `ChatPanel` V4. |
| Môi trường | Python 3.12.3 từ `.simulator`, Node 22.23.5, npm 10.9.9, Next.js 16.4.6. Registry xác nhận `three` và `@types/three` 0.187.0. |

### Kiểm thử baseline

| Kiểm tra | Kết quả |
|---|---|
| `python -m ruff check src/ tests/` và `python -m ruff format --check src/ tests/` | PASS, 266 tệp đúng định dạng. |
| `make openapi-check` | PASS, khoảng 5 giây. |
| `npm run lint`, `npm run typecheck`, `npm test` | PASS, 19 tệp và 75 test gồm chat-resume. ESLint 9,7 giây, typecheck 6,3 giây, Vitest 3,55 giây. |
| `npm run build` | Turbopack FAIL trên BASE khi tạo cổng nội bộ. Webpack PASS với quyền mở rộng trên BASE và sau khi ghép G1. |
| Kiểm tra parser hẹp | PASS, 3 ca trong 0,39 giây. |
| Baseline AI-1 G3 tích hợp | Timeout 60 giây xuất hiện khi sandbox trả EPERM cho socket đánh thức event loop. Ca đó PASS trong 0,96 giây khi chạy với quyền mở rộng. |
| `pytest tests src/simulator/tests` | 1.267 PASS, 8 SKIP, 1 FAIL trong 226,27 giây trên workspace. Ca architecture quét thư mục local `src/simulator/claude_rd` được Git ignore. Chính ca đó PASS trên bản `git archive` BASE trong 1,21 giây. |

## Trạng thái Gate

| Gate | Trạng thái | Việc tiếp |
|---|---|---|
| G0 Baseline Lock | PASS | BASE đã khóa, nguyên nhân lỗi theo workspace đã xác nhận, owner duyệt profile. SHA mirror vẫn là giá trị khai báo, gói đã đối chiếu 20/20 với commit demo cục bộ. |
| G1 Dựng cảnh | PARTIAL | Webpack build, lint/typecheck và test scene đạt. Chờ smoke WebGL thật và đo trên Intel UHD 620. |
| G2 Trace Python | PASS | Backend G2 đã đóng hoàn chỉnh (xem mục "G2 Closure — Gemini" bên dưới). |
| G3 Battle và playback | PASS | Offline replay, Battle B0 vs M3a, KPI modal, Presentation Mode, recomputed replay UI, lint/typecheck/84 tests/Turbopack build PASS (chi tiết bên dưới). |
| G4 Resident | PASS | Dual-role RAM session, boundary injection an toàn cho ChatPanel V4/ChatAdvisory/NegotiationCard, bookingMapper không clamp, DemoAssistantDrawer (Sample + AI-1 V4 + AI-4 context banner) đạt 20/20 focused tests. |
| G5 Live | IN_PROGRESS | Đang triển khai LiveAdapter (REST + WS operator biệt lập), UI tests, backend E2E và browser check. |

Nhật ký 02/12/2026, Codex. Đã ghi nhận BASE, đối chiếu manifest, xác nhận Hotfix và CI, thu bằng chứng G0. Tệp thay đổi duy nhất lúc tạo checkpoint là báo cáo này.

G1 thêm engine, tour, route `/demo`, fixture chọn chủ động chỉ dành cho dev, và test reset. Patch `BackendStatusBanner` giới hạn probe sức khỏe tới các route sản phẩm, với ranh giới `Suspense` để giữ prerender route động. `npm ci` từ lockfile qua. Lint, typecheck và 79 test qua. Build Webpack qua ở cả baseline và bản có `/demo`. Turbopack còn lỗi cổng nội bộ của môi trường.

G2 thêm observer tùy chọn ở runner và collector replay. Khi có observer, callback nhận bản sao trước từng bước và khung cuối, cùng SOC vật lý và kết cục thật. Profile demo được validate và đưa vào runtime in-memory theo lượt chạy, với một workload đóng băng chung cho B0 và M3a. Không có thay đổi thường trực trong catalog, cấu hình canonical hay runtime live. Hai trace S9 có 1.441 frame mỗi policy, một persona VF8 52% → 85% đến lúc 20:00 và hạn 06:30. Chi phí cuối lấy trực tiếp từ KPI runner.

## Tiếp nhận phiên Gemini (Resume Audit — 2026-12-02)

- **Workspace & Branch:** `/home/lehieu/Projects/P-019`, branch `demo-3d-integration`.
- **BASE / HEAD:** `HEAD == BASE = 4d57836933626d812ace5598215519022751f953` (`git merge-base --is-ancestor` PASS).
- **Môi trường:** `.simulator/bin/python` (`Python 3.12.3`), `node v22.23.5`, `npm 10.9.9`.
- **Inventory diff đầu vào (tiếp quản từ Codex, không reset):**
  - 5 tệp tracked đã sửa: `frontend/package-lock.json`, `frontend/package.json`, `frontend/src/components/system/BackendStatusBanner.tsx`, `src/main.py`, `src/services/simulation_service.py`.
  - Các nhóm tệp untracked thuộc target: `docs/handoff/DEMO_PORT_PROGRESS.md`, `frontend/public/demo/traces/{hybrid_evening,hybrid_power_drop}.battle.json.gz`, `frontend/src/app/demo/page.tsx`, `frontend/src/components/demo/**`, `frontend/src/lib/demo/contract.ts`, `frontend/src/test/demo-{backend-status.test.tsx,scene.test.ts}`, `scripts/export_demo_traces.py`, `src/api/demo.py`, `src/services/demo_profiles/s9.yaml`, `src/services/demo_{scenario,trace_service}.py`, `tests/test_services/test_{demo_trace_service,trace_observer}.py`.
  - `demo-integration/`: read-only reference, `git ls-files -- demo-integration/` rỗng.
- **Bảo toàn vùng lõi (`git diff --exit-code 4d57836933626d812ace5598215519022751f953 -- .github config src/optimizer src/guard src/simulator src/services/copilot src/llm_chat`):** exit 0, 0 thay đổi. `.github/` có đủ 4 tệp (`CODEOWNERS`, `PULL_REQUEST_TEMPLATE.md`, `hooks/hooks.json`, `workflows/ci.yml`).
- **Bước tiếp theo:** Đóng G2 (thêm `atRisk`, `cumulativeCostVnd`, `keyEvents`, S9 scenario description, additive `hero_override`, typed DTOs, tái xuất gzip, regen OpenAPI/TS, bổ sung test S9 & `/api/v1/demo/replay`).

### G2 Closure — Gemini (2026-12-02)

- **Trạng thái:** **PASS** (backend contract, trace export S9, OpenAPI/TS, S9 & replay API tests).
- **Tệp đã sửa / tạo mới:**
  - `src/services/demo_trace_service.py`: thêm `atRisk` tính theo `station_service` (`AT_RISK_KWH`, `AT_RISK_SLACK_MINUTES`), `cumulativeCostVnd` từng phút khớp tuyệt đối `finalKpis.energyCostVnd` (kiểm invariant khi `on_complete`), `scenarioDescription`, `heroBookingId`, `keyEvents`, `keyEventMinutes`.
  - `src/services/demo_scenario.py`: cập nhật mô tả S9 chính xác (9 cổng, 260 kW), mở rộng additive `DemoVehicleSpec` (`source_booking_id`, `consent_max_delay_minutes`, `allow_power_reduction`, `emergency_curtailment`, kiểm tra `max_dc_kw` cho DC) và `DemoReplaySpec.hero_override`, trả thêm `scenarioStartIso` và `hero`.
  - `src/api/demo.py`: typed Pydantic response DTOs (`_CamelModel` / `to_camel`) khớp exact schema trace, thông báo lỗi 422 rõ ràng.
  - `frontend/openapi.json` & `frontend/src/lib/api/schema.d.ts`: đồng bộ additive route `POST /api/v1/demo/replay` (`+1042` / `+462` dòng, `0` xoá).
  - `frontend/public/demo/traces/`: xuất lại từ Python runner:
    - `hybrid_evening.battle.json.gz`: `148.980 bytes`, `sha256=5bf66cedbe89ffd148b14249c75fce536491f1fbe23b0d7a3411af2a15e34a08` (`B0: 1.018.933 đ, 62.5%`, `M3a: 955.040 đ, 62.5%`).
    - `hybrid_power_drop.battle.json.gz`: `149.954 bytes`, `sha256=fa6834942aa24854a71b9eb8e9fbf9797ce659692efe0d055b49a3d85d0f0794` (`B0: 993.037 đ, 62.5%`, `M3a: 953.803 đ, 56.25%`).
    - Provenance lúc xuất: `baseCommit=4d57836933626d812ace5598215519022751f953`, `workingTreeFingerprint=c4e0467569c3e3e27c8dad9c323ff9e81a8f45312ae94dc9c5e7520e35dd741d` (sẽ xuất lại lần cuối sau khi ổn định mọi mã nguồn Python).
  - `tests/test_services/test_demo_trace_service.py` & `tests/test_api/test_demo_replay_api.py`: kiểm chứng S9 9 cổng, `power_drop` 4/4 sự cố (`skipped=0`), `hero_override` + `urgent_minutes` giữ ID tách biệt, `cumulativeCostVnd`, không chạm canonical `106 kW` / live runtime / DB, và đủ mã `200/401/403/404(disabled+prod)/422/429`.
- **Kiểm chứng:**
  - `.simulator/bin/python -m pytest tests/test_services/test_trace_observer.py tests/test_services/test_demo_trace_service.py tests/test_api/test_demo_replay_api.py tests/test_api/test_openapi_snapshot.py -q` → **14 passed in 27.18s**.
  - `.simulator/bin/python scripts/export_openapi.py --check` → **PASS**.
  - `.simulator/bin/python -m ruff check src/ tests/ scripts/export_demo_traces.py` & `ruff format --check` (273 files) → **PASS**.
- **Bước tiếp theo:** Triển khai G3 (`contract.ts`, `StationScene3D.ts` guide path + thought bubble, `replayAdapter.ts`, `BattleKpiModal.tsx`, `DemoWorkspace.tsx` / `/demo`).

### G3 Closure — Gemini (2026-12-02)

- **Trạng thái:** **PASS** (offline replay S9 `hybrid_evening` & `hybrid_power_drop`, Battle `B0` vs `M3a`, timeline/playback/Presentation Mode 3–5 phút có tự dừng tại key event, bảng KPI `MT1–MT6`, recomputed replay trigger).
- **Tệp đã sửa / tạo mới:**
  - `frontend/src/lib/demo/contract.ts`: mở rộng hợp đồng dữ liệu v2 (`ThoughtBubble`, `TraceProvenance`, `DemoKpiSummaryV2`, `DemoKeyEvent`, `DemoReplaySpecDto`, `BattleComparisonBundle`, giữ tương thích G1).
  - `frontend/src/components/demo/engine/StationScene3D.ts`: bổ sung Glowing Road Guide Path (`guideRoot` / `updateVehicleGuidePath` / dispose sạch) và hiển thị `thoughtBubble` dựa trên sự kiện/trạng thái thật.
  - `frontend/src/lib/demo/replayAdapter.ts`: giải nén gzip `DecompressionStream`, kiểm chứng chặt `schemaVersion="2"`, `workloadHash`, `seed`, `stationConfigHash`, `tariffHash`, `horizonMinutes=1440`, `stepMinutes=1`, `skipped=0`, timestamp đơn điệu, bất biến `indexSnapshot` & `powerKw`, format đồng hồ/ngày đêm theo timezone trạm (`Intl.DateTimeFormat`), đọc chuỗi chi phí chính thức `cumulativeCostVnd` & `tariffBand` từ backend, controller Presentation Mode & `requestRecomputedReplay` giữ last good bundle + bảo vệ stale response.
  - `frontend/src/components/demo/BattleKpiModal.tsx`: nhãn policy động, nhãn `verified=false` biểu giá giả định, phân biệt `PEAK` đầu ra, nhận xét trade-off trung thực (chi phí vs MT1).
  - `frontend/src/components/demo/DemoSceneViewport.tsx`, `frontend/src/components/demo/DemoWorkspace.tsx`, `frontend/src/app/demo/page.tsx`: tái sử dụng single `WebGLRenderer`, tách riêng 2 nút reset (đặt lại phát vs reset kịch bản), không fallback giả lập.
  - `frontend/src/test/demo-replay-adapter.test.ts`: 5 test xác thực 2 bundle gzip thật, từ chối bundle lỗi, timezone invariance, presentation speed và error handling `requestRecomputedReplay`.
- **Kiểm chứng:**
  - `cd frontend && npm run lint && npm run typecheck && npm test` → **PASS** (`22` file test, **84 passed**, 0 failed).
  - `cd frontend && npm run build` (Next.js 16.4.6 Turbopack) → **PASS** (`18/18` routes, có `/demo`).
- **Bước tiếp theo:** Triển khai G4 (dual-role RAM auth store, boundary context injection cho `ChatPanel` / `ChatAdvisory` / `NegotiationCard`, `bookingMapper.ts`, `DemoAssistantDrawer.tsx`).

### G4 Closure — Gemini (2026-12-02)

- **Trạng thái:** **PASS** (Resident Hero Sample + Real AI-1 V4 ChatPanel + booking clone mapping + Dual-role RAM auth + AI-4 context honesty).
- **Tệp đã sửa / tạo mới:**
  - `frontend/src/lib/demo/demoSessionStore.ts`: kho phiên RAM riêng cho `resident` và `operator`, client `openapi-fetch` riêng theo vai trò, xác thực `role` khớp trước khi lưu, không chạm `sessionStorage`.
  - `frontend/src/lib/auth/sessionScope.ts` & `frontend/src/lib/api/apiScope.ts` & `frontend/src/lib/demo/DemoRoleSessionProvider.tsx`: dependency injection qua React Context ở boundary; mặc định ngoài `/demo` giữ nguyên 100% `sessionStorage` + singleton `api` + mock test hiện có.
  - `frontend/src/components/resident/ChatPanel.tsx`, `frontend/src/components/copilot/ChatAdvisory.tsx`, `frontend/src/components/resident/NegotiationCard.tsx`: chỉ hook `useSessionScope()` / `useApiClient()` + callback tùy chọn `onBookingConfirmed` (không sửa logic AI-1 V4/AI-4/HITL/voice).
  - `frontend/src/lib/demo/bookingMapper.ts`: kiểm ownership/status/model (`VF3`/`VF8_NEW_2026`/`VF9_123`), chuyển mốc `12:00 → 12:00` theo timezone trạm, fail-closed khi vượt cửa sổ 24h (không clamp), giữ `source_booking_id` & `ConsentScope`.
  - `frontend/src/components/demo/DemoAssistantDrawer.tsx` & `frontend/src/components/demo/DemoWorkspace.tsx`: luồng Cư dân (Sample + Real ChatPanel V4 + chọn đơn đã xác nhận đưa vào S9 không ghi vào live DB) và Ban quản lý (Trace Facts + AI-4 Copilot kèm banner tách ngữ cảnh Live vs Replay).
  - `frontend/src/test/demo-role-auth-isolation.test.tsx`: 3 test cô lập 2 phiên RAM, 401 theo vai trò, ChatPanel scoped client và `mapBookingToDemoHeroSpec`.
- **Kiểm chứng:** `cd frontend && npm run lint && npm run typecheck && npx vitest run src/test/demo-role-auth-isolation.test.tsx src/test/chat-resume.test.tsx src/test/negotiation-card.test.tsx src/test/copilot.test.tsx` → **PASS** (`4` file, **20 passed**).
- **Bước tiếp theo:** Triển khai G5 (`liveAdapter.ts`, nối Live mode + sự cố live vào `DemoWorkspace.tsx`, test UI/LiveAdapter, backend isolated E2E test `test_demo_e2e_isolated.py`, browser smoke).


### G5 Implementation, UI/Live Tests & Backend E2E — Gemini (2026-12-02)

- **Trạng thái:** **PASS (Frontend LiveAdapter + DemoWorkspace UI + Backend Isolated E2E; chờ browser smoke & full regression/diff audit)**
- **Tệp đã sửa / tạo mới:**
  - `frontend/src/lib/demo/liveAdapter.ts`: `DemoLiveAdapter` (REST `/api/v1/operator/{station,bookings,events}` + WS `/api/v1/ws/operator` qua `ReconnectingSocket`), `mapLiveOverviewToSnapshot`, `isLocalDemoBackendUrl` chặn non-localhost, xóa RAM Operator session khi nhận `4401`, `injectLiveDemoIncident` gọi `POST /api/v1/simulation/incidents`.
  - `frontend/src/components/demo/DemoWorkspace.tsx`: nối `effectiveSourceMode` (`replay` | `live`), chuyển layout 3D live vs S9 an toàn, nút sự cố LIVE (`40 kW`, `106 kW`, `DC-01-2`) và truyền `sourceMode` sang `DemoAssistantDrawer`.
  - `frontend/src/test/demo-live-adapter.test.ts`: 4 test loopback URL guard, canonical 4-cổng mapping (`paused` / `fault` / `atRisk` / unknown connector throw), từ chối thiếu Operator session, và REST + WS `station_snapshot` / `event` / `4401` session cleanup + incident POST.
  - `frontend/src/test/demo-page-ui.test.tsx`: test `DemoWorkspace` với bytes gzip thật (`hybrid_evening.battle.json.gz`, `hybrid_power_drop.battle.json.gz`), `BattleKpiModal` (`62.50%`, `1.018.933 ₫` vs `955.040 ₫ (-6.27%)`), chuyển kịch bản, reset phát `(0) -> (1)`, và giữ last good bundle khi `/api/v1/demo/replay` trả `429`.
  - `tests/test_api/test_demo_e2e_isolated.py`: 2 E2E test trên SQLite cô lập + lifespan thật (`CHARGEPILOT_DEMO_ENABLED=1`, chỉ mock ranh giới LLM `ScriptedReasoner`/`StructuredProvider`): login đồng thời Resident+Operator (`/api/v1/auth/login`), AI-1 `/api/v1/chat/stream` + HITL `approve`, chặn Resident `403` trên `/api/v1/demo/replay`, S9 replay giữ nguyên `source_booking_id` + `demo-urgent-450` + sự cố (`skipped=0`) không ghi đè live runtime/DB, AI-4 `copilot_why` grounded qua `/api/v1/chat/stream`, và Operator WS `/api/v1/ws/operator` (`4403` cho Resident, `station_snapshot`, nhận `event` từ `POST /api/v1/simulation/incidents`).
- **Kiểm chứng:**
  - `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` → **PASS** (**25/25** file test, **92 passed**, Next.js build `18/18` routes).
  - `.simulator/bin/python -m pytest tests/test_api/test_demo_e2e_isolated.py -q` → **PASS** (**2 passed** in `7.55s`).
- **Bước tiếp theo:** Chạy browser smoke `/demo` trên `http://localhost:3001/demo`, sau đó format/ruff, re-export `.json.gz` cuối, chạy full pytest regression (gồm clean `/tmp` copy cho `test_architecture.py`), tạo runbook và diff audit cuối.

## Finalization — Codex, 02/12/2026

- Tiếp nhận cây Gemini theo review mirror `2133dea1d6d4cb33be5715d63d042ba28ff6a296`. Branch và BASE khớp, Git diff vùng bảo vệ rỗng. Các nhãn PASS ở mục lịch sử describe kết quả của Gemini. Verdict review hiện hành vẫn NO-GO MERGE trong khi xác minh phần sửa.
- **P0-A** Thêm capability, login và incident route riêng cho demo. REST/WS phải chung loopback origin tương ứng. Credential và token demo dùng transport có capability và chặn redirect. Legacy auth và endpoint sự cố cũ giữ nguyên. LIVE chỉ trong tab Operator và chờ snapshot thực đã xác thực trước khi bật nút sự cố.
- **P0-B** Validator kiểm schema, profile/cổng/policy, 24 giờ và timezone, frame/occupancy, accounting, incidents và provenance, rồi đối chiếu spec request. Backend echo `urgentMinutes` để đối chiếu danh tính và mã xe gấp tại frame đến.
- **P0-C** Áp dụng spec và bundle trong cùng state sau thành công, giữ riêng clone đang chọn và ràng buộc dữ liệu cá nhân theo generation Cư dân. Mapping giữ mode, SOC, hạn, vùng và consent. Cửa sổ clone hoặc lịch xe gấp không biểu diễn được trả lỗi rõ.
- **P1** Live adapter bỏ dữ liệu SOC/model giả định khi chưa có metadata, phân biệt SOC ước tính, ràng buộc REST/WS theo generation, chờ snapshot sau xác thực WS và chặn kết quả REST cũ. UI giữ story mẫu và timeline trong chế độ replay.
- Đang chạy test hội tụ, tái xuất trace và schema. Chưa kết luận PASS hoặc nghiệm thu.


### F1 + F2 Closure — Gemini (2026-12-02)

- **Trạng thái:** **PASS** (F1 Live action readiness + F2 6 bất biến Trace Validator + kiểm thử đỏ/xanh)
- **Thay đổi:**
  - `frontend/src/lib/demo/liveAdapter.ts`: thêm `onReady` & `isActionReady`, tách snapshot hiển thị REST khỏi trạng thái sẵn sàng điều khiển LIVE; xác thực `mapLiveOverviewToSnapshot` trước khi commit `this.overview`/`this.socketStatus` (`validateAndEmit`, `isStaleOverview`), đặt lại `actionReady=false` khi khởi tạo/stale/invalid snapshot/reconnect/dispose/4401.
  - `frontend/src/components/demo/DemoWorkspace.tsx`: thay `liveSnapshot`/`liveGeneration` bằng state nguyên tử theo `{ attemptId, generation, snapshot, layout, socketStatus, actionReady }`; tách `displayLiveSnapshot` và `liveActionReady` (chỉ bật khi cùng `attemptId`+`generation`, `actionReady && socketStatus === "open" && snapshot !== null`), khóa cả 4 nút sự cố & `handleLiveIncident` cho tới khi nhận WS `station_snapshot` hợp lệ đã xác thực, `handleExitLive` ngắt/dọn sạch khi rời LIVE hoặc đổi sang Resident.
  - `frontend/src/lib/demo/replayAdapter.ts`: bổ sung 6 bất biến §4 F2: (1) `sourceLabel` khớp chính xác `EXPECTED_SOURCE_LABEL[sourceKind]`; (2) Hero `deadlineIso`, `minute >= arrival_minute` và tính duy nhất `demo-hero` trên mọi frame; (3) `finalKpis.peakLoadKw` khớp max `gridOutputKw` các frame `< 1440` trong dung sai làm tròn `3` chữ số (`0.000501`); (4) trạng thái `fault` của từng cổng khớp đúng cửa sổ `connector_fault` → `connector_restored`; (5) `hard_limit_violated` phải kèm `minute >= 1`, `detail` không rỗng, `violationKinds` hợp lệ và nhất quán với `appliedConstraintViolations` (không ép về `0` khi có sự cố thật); (6) kiểm tra default Hero theo spec S9 chuẩn (`DEFAULT_DEMO_HERO`) khi không truyền `hero_override`.
  - `frontend/src/test/demo-live-adapter.test.ts`, `frontend/src/test/demo-page-ui.test.tsx`, `frontend/src/test/demo-replay-adapter.test.ts`: thêm ca test delayed WS, stale/invalid WS snapshot, reconnect drop & recover, Resident exit, cả 6 biến thể lỗi F2 và ca `hard_limit_violated` hợp lệ.
- **Kiểm chứng:** `cd frontend && npm run lint && npm run typecheck && npx vitest run src/test/demo-live-adapter.test.ts src/test/demo-replay-adapter.test.ts src/test/demo-page-ui.test.tsx src/test/demo-role-auth-isolation.test.tsx src/test/chat-resume.test.tsx src/test/negotiation-card.test.tsx src/test/copilot.test.tsx` → **PASS** (`7` file test, **39 passed**, 0 failed; ESLint `0` warning).
- **Bước tiếp theo:** F3 — mở rộng `tests/test_api/test_demo_e2e_isolated.py` phủ `/demo/{capability,login,incidents}` và các bất biến replay thật, đối chiếu Python `run_demo_battle` → TypeScript `validateBattleBundle`, chạy full regression suite (gồm `src/simulator/tests`, `tests/test_architecture.py` trên bản sao sạch, `make check-all`, `make web-check`), smoke browser `/demo`, cập nhật runbook và diff audit cuối.


### F3 Checkpoint — Focused Backend, Cross-Stack & AI Regressions — Gemini (2026-12-02)

- **Trạng thái:** **PASS** (đang chuẩn bị chạy full regression `make web-check` + clean-copy `tests` & `src/simulator/tests`).
- **Mở rộng E2E (`tests/test_api/test_demo_e2e_isolated.py`):**
  - Phủ `GET /api/v1/demo/capability` (`Cache-Control: no-store`), `POST /api/v1/demo/login` cho cả Resident & Operator, `POST /api/v1/demo/incidents` (chặn Resident `403`, chặn `260 kW` `422`, Operator `202` phát `power_limit_changed=40 kW` qua `/api/v1/ws/operator`), và các trường `urgentMinutes`, `hero.mode`, `sourceLabel="Replay tính lại"`, `hero.deadlineIso`, `peakLoadKw` trên phản hồi `/api/v1/demo/replay` thật.
- **Kiểm chứng:**
  - `.simulator/bin/python -m ruff check src/ tests/ scripts/export_demo_traces.py` & `ruff format --check` (`275` files) → **PASS**.
  - `.simulator/bin/python -m pytest tests/test_api/test_demo_capability.py tests/test_api/test_demo_replay_api.py tests/test_api/test_demo_e2e_isolated.py tests/test_services/test_trace_observer.py tests/test_services/test_demo_trace_service.py tests/test_api/test_openapi_snapshot.py -q` → **PASS** (**18 passed in 34.59s**).
  - `.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_negotiation.py tests/test_services/test_what_if.py tests/test_api/test_copilot.py tests/test_api/test_unified_copilot.py tests/test_api/test_flows.py -q` → **PASS** (**245 passed in 121.42s**).
  - `.simulator/bin/python -m pytest src/simulator/tests -q` → **PASS** (**180 passed in 8.18s**).
  - `make openapi-check PYTHON=.simulator/bin/python` → **PASS**; `make docs-check PYTHON=.simulator/bin/python` → **PASS** (`50` md, `131` internal links); `make eval-agent PYTHON=.simulator/bin/python` → **PASS** (`55` samples).
  - Cross-stack Python `run_demo_battle` (cả `hybrid_power_drop` seed 43 default Hero lẫn `hybrid_evening` seed 42 clone `BK-CROSS-1` `walk_in` + `urgent_minutes=[450]` + 4 sự cố) → TypeScript `validateBattleBundle` qua Vite SSR module → **PASS** (`CROSS_STACK_PASS`, 9 cổng, `139.038 kW` / `141.644 kW`, `1.051.422 ₫`).
- **Bước tiếp theo:** Chạy full `make web-check` (lint, typecheck, Vitest full, `next build`), full `pytest tests src/simulator/tests -q` trên clean `/tmp` copy (gồm `tests/test_architecture.py`), smoke trình duyệt + kiểm tra stack isolated runbook, audit diff và tổng kết cuối.


### F3 Final Convergence & Audit — Gemini (2026-12-02)

- **Trạng thái tổng thể:** **PASS (mọi check tự động Backend / Frontend / Cross-stack / Full Regression); Browser WebGL & Intel UHD 620 FPS & Live LLM key `NOT_RUN` theo giới hạn môi trường.**
- **Verdict:** **`PARTIAL / READY_FOR_LOCAL_DEMO_ONLY`**
  - Candidate đã hoàn chỉnh F1 (Live action readiness tách hiển thị vs quyền bấm/gửi sự cố theo WS snapshot đã xác thực + generation), F2 (đủ 6 bất biến Trace Validator + ca `hard_limit_violated` hợp lệ), và F3 (full regression Python + Simulator + Architecture, full `make web-check`, runbook HTTP smoke trên SQLite cô lập).
  - Chưa đủ điều kiện gắn nhãn `READY_FOR_INDEPENDENT_REVIEW` toàn phần chỉ vì máy chạy phiên này thiếu phiên Chrome remote debugging (`ENOENT /home/lehieu/.config/google-chrome/DevToolsActivePort`), GPU Intel UHD 620 vật lý và API key LLM thật — xem danh sách check còn lại cho Tech Lead / Independent Reviewer bên dưới.

#### Bảng trạng thái Gate (G0–G5 + F1–F3)

| Hạng mục | Trạng thái | Bằng chứng thực tế sau Fix2 (F1–F3) |
|---|---|---|
| G0 Baseline & Protected Audit | PASS | Branch `demo-3d-integration`, `HEAD == BASE = 4d57836933626d812ace5598215519022751f953`; `git diff --exit-code` trên `.github`, `config`, `src/{optimizer,guard,simulator,services/copilot,llm_chat}`, `prompts`, `migrations` rỗng (`0` diff); `git ls-files -- demo-integration/` rỗng; không xóa file nào (`git diff --diff-filter=D` rỗng). |
| G1 Engine 3D | PARTIAL | `StationScene3D`, `DualCanvasRenderer`, `demo-scene.test.ts` PASS và build Next.js 16.4.6 PASS (`18/18` routes); browser WebGL thật & FPS Intel UHD 620 (`≥30` Battle / `≥45` Single) **NOT_RUN**. |
| G2 Trace Python & OpenAPI | PASS | `workingTreeFingerprint=194b1111c9e6e9c841a27feda3d60fdc3fc4e2753b78fab22e159ed77321df99`; `hybrid_evening.battle.json.gz` (`sha256=f0a7848043404b70d4f2220de069d4e780e439727b66e3fd5687e99f4e22cbdd`, `B0: 1.018.933 đ / 62,5%`, `M3a: 955.040 đ (-6,27%) / 62,5%`, Hero phút 1109 đạt `57,9759%` vs `85%`); `hybrid_power_drop.battle.json.gz` (`sha256=1472ed629f169e9df96afa5fad60b34404120377b5b80d5150c8aa5a434bc607`, `B0: 993.037 đ / 62,5%`, `M3a: 953.803 đ (-3,95%) / 56,25%`, `4/4` sự cố, `skipped=0`). `make openapi-check` PASS. |
| G3 + F2 Replay & Validator | PASS | `replayAdapter.ts` khóa đủ 6 bất biến F2 (`sourceLabel`, Hero `deadlineIso`/uniqueness/`arrival_minute`, `peakLoadKw`, `fault` window, `hard_limit_violated` evidence vs non-zero counter, `DEFAULT_DEMO_HERO`); cross-stack Python `run_demo_battle` → TypeScript `validateBattleBundle` PASS (`CROSS_STACK_PASS`). |
| G4 Resident & Dual Auth | PASS | Dual-role RAM store theo `generation`, boundary DI giữ nguyên mặc định sản phẩm; `demo-role-auth-isolation`, `chat-resume`, `negotiation-card`, `copilot`, E2E AI-1 HITL → clone vào S9 giữ `source_booking_id` & `mode="walk_in"` PASS. |
| G5 + F1 Live & E2E | PASS (code + HTTP/WS/mock-LLM) / PARTIAL (browser/live-LLM) | `liveAdapter.ts` + `DemoWorkspace.tsx` khóa 4 nút & handler LIVE theo `liveActionReady` (WS auth snapshot hợp lệ mới mở; stale/invalid/reconnect/exit khóa lại); runbook HTTP smoke SQLite tạm + `uvicorn` (`capability`, `login`, `incidents 403/202`, `replay 200 no-store`) PASS; live LLM key & Chrome WebGL **NOT_RUN**. |

#### Bằng chứng lệnh kiểm thử cuối

- `make web-check` (`eslint && next typegen && tsc --noEmit && vitest run && next build`): **PASS** (**25/25** file test, **101 passed**, 0 failed; Turbopack build `18/18` routes).
- Clean clone full Python suite (`/tmp/p019-demo-verify`, gồm `tests/test_architecture.py` và toàn bộ `tests` + `src/simulator/tests`, không có thư mục ignored `src/simulator/claude_rd/`): **PASS** (**1.281 passed, 8 skipped** in `278.49s`, `0` failed; `8 skipped` khớp baseline G0).
- Focused Demo/Backend/API suite (`test_demo_capability.py`, `test_demo_replay_api.py`, `test_demo_e2e_isolated.py`, `test_trace_observer.py`, `test_demo_trace_service.py`, `test_openapi_snapshot.py`): **PASS** (**18 passed in 34.59s**).
- Focused AI-1 V4 / AI-4 / WHAT-IF / API Flows (`test_ai1_g3_negotiation_nl.py`, `test_ai1_g2_lifecycle.py`, `test_ai1_negotiation.py`, `test_what_if.py`, `test_copilot.py`, `test_unified_copilot.py`, `test_flows.py`): **PASS** (**245 passed in 121.42s**).
- Simulator suite (`pytest src/simulator/tests -q`): **PASS** (**180 passed in 8.18s**).
- `.simulator/bin/python -m ruff check src/ tests/ scripts/export_demo_traces.py` & `ruff format --check`: **PASS** (`275` files).
- `make openapi-check`, `make docs-check` (`50` md, `131` links), `make eval-agent` (`55` samples): **PASS**.
- Runbook isolated backend smoke (`/tmp/chargepilot-demo-smoke.*`, SQLite tạm + `alembic upgrade head` + `uvicorn` `127.0.0.1:8011`): **PASS** (`capability`, `demo/login`, `demo/incidents 403/202`, `demo/replay 200 no-store`), đã tắt server & xóa thư mục tạm.
- Browser smoke (`http://127.0.0.1:3001/demo` qua `browser` subagent trên `next start`): **BLOCKED / NOT_RUN** (`ENOENT /home/lehieu/.config/google-chrome/DevToolsActivePort`); đã tắt server cổng 3001.

#### Hạng mục còn lại cho Tech Lead / Independent Reviewer
1. Mở Chrome có WebGL / thiết bị Intel UHD 620 chạy `docs/handoff/DEMO_INTEGRATION_TEST_RUNBOOK.md` để đo FPS thật (`≥30` Battle / `≥45` Single), 10 vòng `Đặt lại phát`, `pick`/`resize` và Presentation Mode trên trình duyệt thật.
2. Cấu hình biến môi trường LLM provider hợp lệ cục bộ (ngoài Git) để chạy live LLM smoke cho AI-1 V4 booking/HITL và AI-4 WHY/WHAT-IF/HOW-TO trên backend demo cô lập.


### Fix4 (R1 + R2) — Stale WS Readiness & Stale REST Rollback Guard — Gemini (2026-12-02)

- **Phạm vi:** Chỉ sửa `frontend/src/lib/demo/liveAdapter.ts` và bổ sung regression tests trong `frontend/src/test/demo-live-adapter.test.ts` & `frontend/src/test/demo-page-ui.test.tsx` (không chạm AI-1, AI-4, Optimizer, Guard, Simulator, shared auth/WS client, schema, gzip artifacts hay `.github/`).
- **Thay đổi:**
  - **R1 (`frontend/src/lib/demo/liveAdapter.ts`):** Trong nhánh `station_snapshot`, khi `this.isStaleOverview(msg.payload)` đúng, gọi `this.handleInvalidWsSnapshot("Snapshot LIVE từ WebSocket cũ hơn trạng thái hiện tại.")` trước khi `return` — hạ `actionReady=false`, chuyển trạng thái khỏi `"open"`, giữ nguyên last valid `this.overview` để hiển thị và báo lỗi.
  - **R2 (`frontend/src/lib/demo/liveAdapter.ts`):** Trong `refreshRest`, bỏ biến `previous` và luôn kiểm `const candidate = this.overview && this.isStaleOverview(station) ? this.overview : station;` để REST cũ không thể ghi lùi snapshot WS mới kể cả khi `this.overview` không đổi trong lúc request đang chạy.
  - **Regression tests:**
    - `frontend/src/test/demo-live-adapter.test.ts`: thêm ca test WS fresh → WS stale (timestamp cũ hơn và cùng timestamp nhưng `schedule_version` thấp hơn) khi `actionReady=true` → hạ readiness, giữ snapshot hiển thị hợp lệ gần nhất → WS fresh tiếp theo khôi phục readiness → `refreshRest()` trả REST cũ (timestamp cũ hoặc cùng timestamp version thấp hơn) không ghi lùi snapshot mới.
    - `frontend/src/test/demo-page-ui.test.tsx`: mở rộng ca F1 kiểm tra WS stale sau khi ready khóa cả 4 nút sự cố LIVE, chặn mọi POST `/api/v1/demo/incidents`, giữ HUD `106 kW` không lùi về `50 kW`, và WS fresh tiếp theo mở khóa lại cả 4 nút.
- **Kiểm chứng:**
  - `cd frontend && npx vitest run src/test/demo-live-adapter.test.ts src/test/demo-page-ui.test.tsx` → **PASS** (**2/2** files, **11 passed** in `3.99s`).
  - `make web-check` (`eslint`, `next typegen && tsc --noEmit`, `vitest run`, `next build`) → **PASS** (**25/25** files, **102 passed** in `7.08s`, `next build` `18/18` routes).
  - `git diff --check` và protected diff vs `BASE=4d57836933626d812ace5598215519022751f953` sạch (`0` diff); hai bundle `.battle.json.gz` không đổi SHA-256.
