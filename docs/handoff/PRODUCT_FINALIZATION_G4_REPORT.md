# ChargePilot Product Finalization — Báo cáo Gate G4
# Independent Battle Mode & Dynamic Policy Selection

- **Ngày:** 2026-12-03
- **Vai trò triển khai:** Senior Full-stack Implementation Engineer (Gemini)
- **Repository:** `/home/lehieu/Projects/P-019`
- **Nhánh:** `feature/demo-showcase`
- **Base commit cục bộ:** `25e7f15` (cây sạch trước khi triển khai G4; chưa commit/push/merge)
- **Trạng thái:** `G4_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`

---

## 1. Tóm tắt mục tiêu G4 và kết quả

Gate G4 triển khai **Independent Battle Mode & Dynamic Policy Selection** cho ChargePilot Showcase:

- **Từ góc nhìn Ban quản lý (Operator) trên Live Workspace:** nút `⚔️ Battle Mode` mở popup đối chứng độc lập mà **không thoát Live**, **không đóng WebSocket**, **không làm ảnh hưởng DB Live / đồng hồ Live / booking cư dân / policy đang chạy**.
- **Chọn động kịch bản và 2 policy:** người dùng chọn bất kỳ kịch bản `battle` nào từ catalog backend (`GET /api/v1/simulation/scenarios`) và bất kỳ 2 policy phân biệt nào từ policy registry (`GET /api/v1/simulation/policies`), sau đó chủ động bấm `⚔️ Bắt đầu Battle`.
- **Thực thi tách biệt & công bằng:** `POST /api/v1/demo/battle` khởi tạo **2 simulator mới hoàn toàn tách biệt** trên cùng cấu hình trạm (`StationConfig`), cùng kịch bản Battle, cùng biểu giá, cùng workload tổng hợp (tạo một lần rồi `deepcopy` cho 2 bên) và cùng chuỗi sự cố (`strict_incidents=True`), trả về 2 trace khung hình đầy đủ (`sourceKind="battle"`) và KPI chính thức (`finalKpis`).
- **Phát lại đồng bộ 2 cảnh 3D:** popup `BattleModeModal` dựng 2 cảnh 3D song song trên 1 timeline đồng bộ (Play/Pause, tua phút động theo `horizonMinutes`, chọn tốc độ, đặt lại, chuyển góc camera, đồng bộ camera, nút mở bảng `BattleKpiModal`), sau khi đóng popup quay lại nguyên trạng Live Workspace.
- **Giữ nguyên ranh giới cấm:** `0` byte thay đổi tại `src/optimizer/`, `src/guard/`, `src/simulator/core/`, `eval/evidence/`, `migrations/`, `.github/`, dependencies; không chạy Battle tự động khi khởi động/mở popup/đổi dropdown; không có AI chatbot, AI-1, AI-4, Resident booking, HITL hay sửa tải thủ công trong Battle.

---

## 2. Baseline đã đối chiếu

| Hạng mục | Giá trị | Ghi chú nguồn |
|---|---|---|
| Mốc nghiệm thu G3 v1 (mirror) | `a97b573` | Tech Lead nghiệm thu độc lập PASS (1120 backend, 180 simulator, 112 frontend, Turbopack build/lint/typecheck/ruff/docs/OpenAPI PASS, 24h `typical_day` & cross-layer clock hold smoke đạt) — **do Tech Lead chạy**, Gemini ghi nhận trung thực và không nhận công. |
| Mốc nghiệm thu G2 v3 (mirror) | `d1eae7b` | Tech Lead nghiệm thu độc lập PASS. |
| Base commit cục bộ tại P-019 | `25e7f15` | Nhánh `feature/demo-showcase`, working tree sạch trước khi triển khai G4, chứa đầy đủ G0–G3 đã nghiệm thu. |

---

## 3. Kiến trúc Battle Mode độc lập và nguyên tắc cô lập Primary Live Runtime

```text
Operator Live Workspace (Primary Live Runtime: DB + WS + SimulationClock + Interactive Scenario)
  │
  ├─ [Không đụng] DemoLiveAdapter / WebSocket / Live DB / Clock holds / sourceMode / Primary Policy
  │
  └─ Click "⚔️ Battle Mode" (Operator + sourceMode === "live" + Operator JWT)
       └─ BattleModeModal (overlay z-40; tạm dừng render 3D nền Live, không ngắt WS/Clock)
            ├─ 1. GET /api/v1/simulation/scenarios (purpose=battle, active profile)
            │     GET /api/v1/simulation/policies  (dynamic PolicyRegistry)
            ├─ 2. Operator chọn (scenario_id, left_policy_id != right_policy_id) & bấm "Bắt đầu Battle"
            ├─ 3. POST /api/v1/demo/battle (OperatorUser + require_demo_backend + shared _run_slot)
            │       └─ src/services/battle_service.py :: run_battle()
            │            ├─ Nạp StationConfig(profile), Scenario(purpose=BATTLE), Tariff một lần
            │            ├─ Validate cả 2 policy qua hybrid_planner.is_registered + validate_planning_config
            │            ├─ Sinh shared workload MỘT LẦN (generate_workload) -> deepcopy cho Left & Right
            │            ├─ Left:  simulation_service.run_scenario(strict_incidents=True) + DemoTraceCollector(source_kind="battle")
            │            ├─ Right: simulation_service.run_scenario(strict_incidents=True) + DemoTraceCollector(source_kind="battle")
            │            └─ Khẳng định khớp workloadHash / scenarioHash / stationConfigHash / tariffHash
            └─ 4. BattleModeModal phát đồng bộ Dual 3D (DemoSceneViewport mode="battle") + BattleKpiModal (z-50)
                  └─ Đóng popup -> huỷ request đang chạy (AbortController + epoch), trả về Live Workspace nguyên trạng
```

Các nguyên tắc cô lập được thực thi:
1. `battle_service.run_battle()` **không** đọc, ghi hay tham chiếu tới `StationRuntime`, `SimulationClock`, `ControlLoop`, Live `Repository`/DB hay `ConnectionManager` (WebSocket).
2. `DemoWorkspace.tsx` khi mở `BattleModeModal` chỉ tạm dừng vòng vẽ 3D nền (`active={!showBattleModal}`) để tiết kiệm GPU/WebGL, tuyệt đối không gọi `handleExitLive()`, không đóng WebSocket và không tạo/giải phóng clock hold.
3. Không có AI chatbot, AI-1, AI-4, Resident booking, HITL hay thao tác sự cố thủ công trong Battle.

---

## 4. Hợp đồng API Battle mới

Endpoint mới tại [`src/api/demo.py`](../../src/api/demo.py):

- **Route:** `POST /api/v1/demo/battle` (sync handler trong threadpool FastAPI, bảo vệ bằng `require_demo_backend()` và `OperatorUser`, header phản hồi `Cache-Control: no-store`).
- **Concurrency slot:** dùng chung `_run_slot` (non-blocking `threading.Lock`) với `POST /api/v1/demo/replay`; nếu có lượt mô phỏng nặng đang chạy trả về **`429 Too Many Requests`** kèm header `Retry-After: 2`, và luôn nhả slot trong `finally` kể cả khi xảy ra lỗi.
- **Request (`BattleRequest`, `extra="forbid"`):**
  ```json
  {
    "scenario_id": "hybrid_evening",
    "left_policy_id": "B0",
    "right_policy_id": "M3a"
  }
  ```
- **Response (`BattleRunResponse`, camelCase):**
  - `stationProfileId`, `scenarioId`, `scenarioName`, `scenarioDescription`, `scenarioStartIso`, `horizonMinutes`, `seed`, `revision`, `incidents`, `urgentMinutes`
  - `left: DemoTraceResponse`, `right: DemoTraceResponse` (mỗi frame mang `sourceKind: "battle"`, `sourceLabel: "Battle mô phỏng"`, `provenance` với đủ 4 hash đối chứng, `finalKpis` chính thức từ bộ đo mô phỏng)
- **Mã lỗi chuẩn hoá:**
  - `401 Unauthorized` / `403 Forbidden`: chưa đăng nhập hoặc dùng token Resident thay vì Operator.
  - `404 Not Found`: backend demo tắt (`CHARGEPILOT_DEMO_ENABLED=0`) hoặc `scenario_id` không tồn tại trong danh mục `battle` của station profile hiện hành (kể cả khi truyền ID của kịch bản `interactive` như `typical_day`).
  - `422 Unprocessable Entity`: trường dư thừa (`extra="forbid"`), hai policy trùng nhau, policy chưa đăng ký trong registry hoặc không hợp lệ với `StationConfig`, hoặc sự cố kịch bản không hợp lệ (`InvalidIncidentError`).
  - `429 Too Many Requests`: đang có lượt Battle/Replay khác chiếm `_run_slot`.
  - `503 Service Unavailable`: lỗi hạ tầng/tệp khi nạp cấu hình (`OSError` / `SubprocessError`).

---

## 5. Phát hiện động Battle scenarios và Policy Registry

- **Battle scenarios:** `GET /api/v1/simulation/scenarios` (đã có từ G1/G3) chỉ liệt kê các kịch bản `ScenarioPurpose.BATTLE` của `primary_station_profile_id()`. `battle_service.run_battle()` gọi `catalog.load_scenario(scenario_id, station_profile=profile_id, purpose=ScenarioPurpose.BATTLE)` nên mọi kịch bản mới thêm vào `config/scenarios/<profile>/battle/*.yaml` sẽ tự động khả dụng và kịch bản `interactive` tự động bị loại trừ.
- **Policy Registry:** `GET /api/v1/simulation/policies` liệt kê động mọi policy đăng ký trong `src/optimizer/registry.py`. `battle_service._validate_policy_for_station()` kiểm tra `hybrid_planner.is_registered(policy_id)` và `hybrid_planner.validate_planning_config(...)` thay vì danh sách cứng. Test backend đã chứng minh đăng ký động một `custom-battle-policy` chạy thật được qua `POST /api/v1/demo/battle` mà không sửa code.
- **Thời lượng & layout động:** `DemoFrameResponse.scenario_id`, `DemoTraceProvenance.scenario_id`, `DemoVehicleResponse.vehicle_model` được mở rộng thành `str` (thay vì Literal cố định 2 kịch bản/4 mẫu xe); frontend `validateBattleResponse()` kiểm tra `horizonMinutes` động từ payload (`frames.length === horizonMinutes + 1`) và dựng `SceneLayout` động qua `resolveSceneLayout()` từ snapshot thật (không khoá cứng 9 cổng hay 1440 phút).

---

## 6. Thiết kế UI Battle popup

- **Điểm vào (`frontend/src/components/demo/DemoWorkspace.tsx`):**
  - Hiển thị nút `⚔️ Battle Mode` **chỉ khi** `part === "operator" && sourceMode === "live" && operatorSession !== null`.
  - Khi chuyển sang Resident (`1. Cư dân`), thoát về Replay, hoặc mất phiên Operator, popup tự động đóng/ẩn và nút không hiển thị.
- **Client & validator (`frontend/src/lib/demo/battleClient.ts`):**
  - `fetchBattleCatalog(signal)`: gọi song song `GET /api/v1/simulation/scenarios` và `GET /api/v1/simulation/policies` với Operator JWT.
  - `chooseDefaultBattlePolicies(policies)`: ưu tiên chọn `B0` vs policy `primary` (hoặc 2 policy đầu tiên khác nhau), không hardcode ID bắt buộc.
  - `executeBattleRun(req, signal)`: gọi `POST /api/v1/demo/battle`, ánh xạ lỗi `429`/`422`/`404`/`401`/`403`/`503` sang thông báo tiếng Việt rõ ràng; không bao giờ fallback sang dữ liệu tĩnh/mock.
  - `validateBattleResponse(raw, req)`: đối chiếu `sourceKind === "battle"`, đúng `policyId`/`scenarioId`, đúng `horizonMinutes`, khớp 4 hash (`workloadHash`, `scenarioHash`, `stationConfigHash`, `tariffHash`) giữa 2 bên, và dựng `SceneLayout`.
- **Popup (`frontend/src/components/demo/BattleModeModal.tsx`):**
  - **Bước 1 (Cấu hình):** dropdown chọn Battle scenario, dropdown Policy Trái & Policy Phải, tự động khoá nút `⚔️ Bắt đầu Battle` khi thiếu dữ liệu hoặc 2 policy trùng nhau, hiển thị metadata kịch bản (`duration_hours`, `seed`, `start_time`) và mô tả 2 policy. Không tự chạy Battle khi mở modal hay đổi dropdown.
  - **Bước 2 (Đang chạy):** chặn bấm đúp (`runningRef`), khoá điều khiển chọn lại trong khi đang tính, hiển thị trạng thái đang chạy 2 simulator độc lập; nếu đóng popup giữa chừng sẽ `abort()` và tăng `runEpochRef` để bỏ qua phản hồi đến muộn.
  - **Bước 3 (Kết quả 3D đồng bộ):** dựng `DemoSceneViewport` (`mode="battle"`) với 1 thanh tua phút `0..horizonMinutes`, Play/Pause, chọn tốc độ (`4/12/30/60 p/s`), Đặt lại phát, chọn góc camera (`Toàn cảnh`, `Từ trên`, `Khu AC`, `Khu DC`), bật/tắt đồng bộ camera, badge provenance 4 hash khớp nhau, thẻ tóm tắt 2 bên, và nút `📊 KPI MT1–MT6` mở `BattleKpiModal` (`z-50` nằm trên `BattleModeModal` `z-40`).

---

## 7. Đảm bảo công bằng mô phỏng và đối chiếu provenance

1. Trong `src/services/battle_service.py`:
   - `station_config`, `scenario`, `tariff` được nạp một lần cho `profile_id` hiện hành.
   - `shared_workload` được sinh một lần duy nhất với `seed = scenario.seed`, sau đó truyền `copy.deepcopy(shared_workload)` cho từng bên để loại trừ hoàn toàn đột biến chéo trong bộ nhớ.
   - Cả 2 bên chạy `simulation_service.run_scenario(..., strict_incidents=True, scenario_purpose=ScenarioPurpose.BATTLE)` với `DemoTraceCollector(..., source_kind="battle")`.
   - Trước khi trả về response, backend khẳng định `left.provenance` và `right.provenance` có `workload_hash`, `scenario_hash`, `station_config_hash`, `tariff_hash` giống hệt nhau.
2. Trên frontend, `validateBattleResponse()` đối chiếu lại 4 hash này trước khi hiển thị cảnh 3D và KPI.

---

## 8. Danh sách file tạo mới và chỉnh sửa

### File tạo mới (5 file mã/test + 1 báo cáo)
- [`src/services/battle_service.py`](../../src/services/battle_service.py) — Runner & validator Battle độc lập.
- [`frontend/src/lib/demo/battleClient.ts`](../../frontend/src/lib/demo/battleClient.ts) — Client catalog, execute & validator Battle.
- [`frontend/src/components/demo/BattleModeModal.tsx`](../../frontend/src/components/demo/BattleModeModal.tsx) — Popup Battle Mode (Config -> Executing -> Dual 3D Playback -> Close).
- [`tests/test_api/test_demo_battle_api.py`](../../tests/test_api/test_demo_battle_api.py) — 3 ca kiểm thử tích hợp API & cô lập Live Runtime.
- [`frontend/src/test/battle-mode-modal.test.tsx`](../../frontend/src/test/battle-mode-modal.test.tsx) — 2 ca kiểm thử đầy đủ vòng đời UI Battle Mode.
- [`docs/handoff/PRODUCT_FINALIZATION_G4_REPORT.md`](PRODUCT_FINALIZATION_G4_REPORT.md) — Báo cáo nghiệm thu G4 này.

### File chỉnh sửa
- [`src/services/demo_trace_service.py`](../../src/services/demo_trace_service.py) — Hỗ trợ `source_kind="battle"` (`sourceLabel="Battle mô phỏng"`).
- [`src/api/demo.py`](../../src/api/demo.py) — Thêm `BattleRunResponse`, `POST /api/v1/demo/battle`, mở rộng `scenario_id`/`vehicle_model`/`source_kind`.
- [`frontend/openapi.json`](../../frontend/openapi.json) & [`frontend/src/lib/api/schema.d.ts`](../../frontend/src/lib/api/schema.d.ts) — Sinh lại từ OpenAPI schema mới.
- [`frontend/src/lib/demo/contract.ts`](../../frontend/src/lib/demo/contract.ts) — Thêm `"battle"`, `BattleKpiBundle`, `BattleRunBundle`.
- [`frontend/src/components/demo/BattleKpiModal.tsx`](../../frontend/src/components/demo/BattleKpiModal.tsx) — Nhận `BattleKpiBundle` dùng chung cho Replay & Battle, nâng z-index lên `z-50`.
- [`frontend/src/components/demo/DemoWorkspace.tsx`](../../frontend/src/components/demo/DemoWorkspace.tsx) — Thêm nút `⚔️ Battle Mode` cho Operator Live và render `BattleModeModal`.
- [`frontend/src/test/demo-page-ui.test.tsx`](../../frontend/src/test/demo-page-ui.test.tsx) — Bổ sung kiểm tra mở/đóng `BattleModeModal` trên Operator Live không chạm WS/clock và ẩn khi chuyển sang Resident.
- [`config/README.md`](../../config/README.md), [`docs/FEATURE_REGISTRY.md`](../FEATURE_REGISTRY.md), [`docs/handoff/HANDOFF.md`](HANDOFF.md) — Cập nhật tài liệu cấu hình, registry và checkpoint bàn giao.

### Xác nhận vùng cấm (`0` byte thay đổi)
`git diff --stat -- src/optimizer src/guard src/simulator/core eval/evidence migrations .github` trả về rỗng.

---

## 9. Phạm vi test mới

- **Backend (`tests/test_api/test_demo_battle_api.py` — 3 tests):**
  1. Cổng truy cập & kiểm tra hợp lệ: tắt demo (404), không auth (401), Resident token (403), catalog `GET /api/v1/simulation/scenarios` chỉ trả `battle` và `POST /api/v1/demo/battle` từ chối kịch bản `interactive` (`typical_day` -> 404), từ chối 2 policy trùng nhau (422), từ chối policy không tồn tại (422), từ chối field thừa (422).
  2. Thực thi thật 2h Battle động + cô lập Live: tạo kịch bản `short_power_drop` (2 giờ, sự cố giảm lưới tại phút 30), đăng ký động `custom-battle-policy`, chạy `M2b` vs `custom-battle-policy`, xác minh 121 frame (`sourceKind="battle"`), 4 hash trùng nhau giữa 2 bên, sự cố phút 30 áp lên cả 2 bên, và khẳng định Live DB / WebSocket / `SimulationClock` / Live policy không bị chạm.
  3. Tranh chấp đồng thời & hồi phục slot: giả lập `_run_slot` đang bận -> `429` kèm `Retry-After: 2`; sau khi nhả slot hoặc gặp lỗi exception -> slot được giải phóng sạch cho lượt kế tiếp.
- **Frontend (`frontend/src/test/battle-mode-modal.test.tsx` — 2 tests & `frontend/src/test/demo-page-ui.test.tsx`):**
  1. Tải catalog với `0` lệnh POST tự động, kiểm tra khoá nút khi 2 policy trùng nhau, chạy Battle động 2h (`120` phút), phát đồng bộ 2 cảnh 3D, mở `BattleKpiModal` xác minh KPI chính thức, nút chọn lại và đóng popup.
  2. Xử lý lỗi `429` không fallback tĩnh, chặn bấm đúp khi đang chạy, và đóng popup khi POST đang pending bỏ qua phản hồi đến muộn.
  3. Tại `DemoWorkspace` Live: Operator thấy nút `⚔️ Battle Mode`, mở/đóng popup giữ nguyên Live WS và `0` clock hold mới; chuyển sang Resident ẩn nút `⚔️ Battle Mode`.

---

## 10. Bảng kết quả kiểm chứng đầy đủ

| # | Hạng mục kiểm chứng | Lệnh đã chạy | Kết quả |
|---|---|---|---|
| 1 | Backend focused G4 Battle API | `.local/phase01-backend/bin/python -m pytest tests/test_api/test_demo_battle_api.py -q --tb=short -p no:cacheprovider` | **PASS** — `3 passed` (`1.61s`) |
| 2 | Backend focused Architecture + Trace + Replay | `.local/phase01-backend/bin/python -m pytest tests/test_architecture.py tests/test_services/test_demo_trace_service.py tests/test_api/test_demo_replay_api.py -q --tb=short -p no:cacheprovider` | **PASS** — `51 passed` (`31.23s`) |
| 3 | Backend full regression suite | `APP_ENV=test OPENAI_API_KEY=test-key LANGCHAIN_TRACING_V2=false .local/phase01-backend/bin/python -m pytest tests/ -q --tb=short -p no:cacheprovider` | **PASS** — **`1123 passed, 0 failed, 0 skipped`** (`210.78s`) |
| 4 | Simulator minimal-dependency suite | `.local/phase01-simulator/bin/python -m pytest src/simulator/tests/ -q --tb=short -p no:cacheprovider` | **PASS** — **`180 passed`** (`7.97s`) |
| 5 | Frontend focused Battle + Workspace | `cd frontend && npx vitest run src/test/battle-mode-modal.test.tsx src/test/demo-page-ui.test.tsx` | **PASS** — `2 files, 5 passed` (`4.54s`) |
| 6 | Frontend full Vitest suite | `cd frontend && npm test` | **PASS** — **`27 files, 114 passed`** (`8.11s`) |
| 7 | Frontend ESLint & TypeScript | `cd frontend && npm run lint && npm run typecheck` | **PASS** (`0` errors) |
| 8 | Frontend production build (Next.js 16.4.6 Turbopack mặc định) | `cd frontend && npm run build` | **PASS** (`18/18` static/partial routes, compiled `2.2s`, TS `8.1s`) |
| 9 | Python Ruff lint & format | `.local/phase01-backend/bin/python -m ruff check src/ tests/ eval/tests/ && ruff format --check src/ tests/ eval/tests/` | **PASS** (`277 files already formatted`) |
| 10 | OpenAPI schema drift check | `.local/phase01-backend/bin/python scripts/export_openapi.py --check` | **PASS** (`frontend/openapi.json` khớp code) |
| 11 | Documentation link/model check | `.local/phase01-backend/bin/python scripts/check_docs.py` | **PASS** (chạy lại sau cập nhật docs G4) |
| 12 | Git diff hygiene & forbidden paths | `git diff --check` & `git diff --stat -- src/optimizer src/guard src/simulator/core eval/evidence migrations .github` | **PASS** (`0` lỗi khoảng trắng, `0` byte trên vùng cấm) |
| 13 | Real-backend smoke test (isolated SQLite + Alembic + Interactive `typical_day` lifespan) | FastAPI `TestClient(app)` với DB tạm dưới `data/interactive-runs/g4-smoke-*` (đã dọn sạch sau chạy) | **PASS** — Xem chi tiết bên dưới |

### Chi tiết Real-backend Smoke Test (#13)
- Live Runtime khởi chạy thật trên `hybrid_9port`, kịch bản Interactive `typical_day`, policy `M3a`, `LLM_PROVIDER=mock`, `CONTROL_LOOP_ENABLED=true`.
- Catalog động: `battle_scenarios = ["hybrid_evening", "hybrid_power_drop"]` (`typical_day` không xuất hiện và bị `POST /api/v1/demo/battle` từ chối `404`), `registered_policies = ["B0", "M2b", "M3a", "M3b"]`, policy trùng (`M3a` vs `M3a`) bị từ chối `422`.
- **Battle #1 (`hybrid_evening`, `B0 vs M3a`, 24h / 1441 frames, `4.63s`):**
  - `workloadHash` chung `1c654803b1f7bf1c...` (cả 4 hash khớp 2 bên), `Cache-Control: no-store`.
  - `B0`: `onTimeRate=66.67%` (10/15), `energyCostVnd=1,018,933 ₫`, `deliveredEnergyKwh=395.463`, `peakLoadKw=214.853`, `0` hard violations, `0` blocked commands.
  - `M3a`: `onTimeRate=66.67%` (10/15), `energyCostVnd=955,266 ₫` (`-6.25%`), `deliveredEnergyKwh=395.279`, `peakLoadKw=209.653`, `0` hard violations, `0` blocked commands.
- **Battle #2 (`hybrid_power_drop`, `M2b vs M3a`, 24h / 1441 frames, `4.63s`):**
  - `workloadHash` chung `1c654803b1f7bf1c...` (cả 4 hash khớp 2 bên).
  - `M2b`: `onTimeRate=60.00%` (9/15), `energyCostVnd=1,017,699 ₫`, `peakLoadKw=134.461`, `0` violations.
  - `M3a`: `onTimeRate=60.00%` (9/15), `energyCostVnd=954,029 ₫` (`-6.26%`), `peakLoadKw=131.022`, `0` violations.
- **Cô lập Live Runtime sau 2 lượt Battle:** `live_bookings_before == live_bookings_after == 0`, `live_events_before == live_events_after == 1`, `interactive_scenario = typical_day / M3a`, `SimulationClock` (`active_hold_count`, `paused`) không đổi.

---

## 11. Các mục `NOT_RUN` (khai báo trung thực)

- **PostgreSQL thực / CI PostgreSQL job:** `NOT_RUN` (môi trường sandbox cục bộ dùng SQLite cô lập).
- **Docker / docker-compose stack:** `NOT_RUN`.
- **Live LLM provider (OpenAI API thật):** `NOT_RUN` (Battle Mode theo thiết kế không gọi LLM; smoke dùng `LLM_PROVIDER=mock`).
- **Trình duyệt thật / Playwright E2E với WebGL canvas:** `NOT_RUN` (UI đã kiểm thử bằng Vitest + React Testing Library + mock `DualCanvasRenderer` và Next.js Turbopack production build).

---

## 12. Rủi ro còn lại và giới hạn đã biết

- **Thời gian thực thi đồng bộ (`POST /api/v1/demo/battle`):** trên máy dev hiện tại, một lượt Battle 24 giờ trên S9 chạy hết ~`4.6s` cho 2 simulator đầy đủ và chiếm `_run_slot` dùng chung với `POST /api/v1/demo/replay`; nếu có yêu cầu đồng thời thứ 2 sẽ nhận `429 Retry-After: 2`.
- **Không tương tác trong Battle:** theo đúng phạm vi G4, Battle là chế độ đối chứng thuật toán thuần tuý (không AI chatbot, không cư dân đặt lịch, không HITL, không tiêm sự cố thủ công giữa chừng).
- **Replay chuyển tiếp S9:** luồng Replay cũ vẫn được giữ nguyên tương thích ngược (`tests/test_api/test_demo_replay_api.py` & `demo-page-ui.test.tsx` đều PASS) và chưa dọn ở G4.

---

## 13. Đối chiếu tiêu chí nghiệm thu AC1–AC15

| AC | Yêu cầu | Trạng thái & Bằng chứng |
|---|---|---|
| AC1 | Nút mở Battle Mode từ Operator Live Workspace | **PASS** — `DemoWorkspace.tsx`, `demo-page-ui.test.tsx` |
| AC2 | Tải động danh sách Battle scenarios từ backend | **PASS** — `GET /api/v1/simulation/scenarios`, `battleClient.ts`, `test_demo_battle_api.py` |
| AC3 | Loại trừ kịch bản Interactive khỏi Battle | **PASS** — `ScenarioPurpose.BATTLE` lọc ở catalog & `battle_service.py` (404 cho `typical_day`) |
| AC4 | Tải động danh sách policy từ registry (hỗ trợ policy mới) | **PASS** — `GET /api/v1/simulation/policies`, `test_demo_battle_api.py` (`custom-battle-policy`) |
| AC5 | Không cho phép chạy 2 policy trùng nhau | **PASS** — `BattleRequest` validator (422) + nút khoá trên `BattleModeModal.tsx` |
| AC6 | Không tự động chạy Battle khi mở modal / đổi dropdown | **PASS** — `battle-mode-modal.test.tsx` (`0` POST trước khi bấm nút) |
| AC7 | Chạy 2 simulator mới độc lập trên cùng workload/config/tariff/seed/incidents | **PASS** — `battle_service.py` (`deepcopy` workload + `strict_incidents=True`) |
| AC8 | Đối chiếu 4 hash provenance & `sourceKind="battle"` | **PASS** — kiểm tra ở cả backend `battle_service.py` lẫn frontend `validateBattleResponse()` |
| AC9 | Hỗ trợ thời lượng & layout trạm động | **PASS** — `test_demo_battle_api.py` (2h/121 frames), `battle-mode-modal.test.tsx` (120 phút), smoke (24h/1441 frames) |
| AC10 | Cô lập hoàn toàn Primary Live Runtime (DB, WS, Clock, Policy) | **PASS** — `test_demo_battle_api.py`, `demo-page-ui.test.tsx`, Real-backend smoke |
| AC11 | Hiển thị 2 cảnh 3D đồng bộ 1 timeline & bảng KPI chính thức | **PASS** — `BattleModeModal.tsx` (`DemoSceneViewport` + `BattleKpiModal`) |
| AC12 | Phân quyền Operator-only & bảo vệ Demo backend gate | **PASS** — `OperatorUser` + `require_demo_backend()` (401/403/404) & ẩn trên Resident UI |
| AC13 | Bảo vệ slot đồng thời 429, chống double-click, huỷ late response khi đóng | **PASS** — `_run_slot` (`test_demo_battle_api.py`) & `runningRef`/`AbortController` (`battle-mode-modal.test.tsx`) |
| AC14 | Đồng bộ OpenAPI & TypeScript schema, không lỗi lint/typecheck/build | **PASS** — `export_openapi.py --check`, `npm run lint`, `npm run typecheck`, `npm run build` |
| AC15 | Không sửa vùng lõi đóng băng & giữ nguyên hồi quy G0–G3 | **PASS** — `0` byte trên vùng cấm; backend `1123 passed`, simulator `180 passed`, frontend `114 passed` |

---

## 14. Trạng thái bàn giao

- **Trạng thái:** `G4_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`
- **Khoá chỉnh sửa (`docs/handoff/HANDOFF.md` §1.9):** đã nhả khoá cho Tech Lead thực hiện nghiệm thu độc lập G4.
- **Ràng buộc đã tuân thủ:** không tự commit, push, merge, reset hay chuyển nhánh; dừng tại G4, không bắt đầu G5.
