# PRODUCT FINALIZATION G1 — BÁO CÁO NGHIỆM THU REMEDIATION & G1-R2A

> **Nhánh:** `feature/demo-showcase` · **Base commit:** `437bbb2` (`feat: Complete G0`) + working tree G1 chưa commit · **Ngày:** 2026-12-02  
> **Tiếp quản triển khai:** Gemini (nhận khoá bàn giao từ Codex với phê duyệt của Project Owner sau đánh giá độc lập G1 v1 `CHANGES_REQUIRED` của Tech Lead trên mirror commit `ed46e4f`, và hoàn tất bổ sung **G1-R2A Test Suite Consolidation** theo chỉ thị G1 Scope Correction của Project Owner).

---

## 1. Trạng thái Codex để lại khi chuyển giao

Codex đã thực hiện phần chuyển đổi nền tảng của G1 (G1 v1) trên working tree chưa commit tại nhánh `feature/demo-showcase` (`437bbb2`), sau đó hết quota. Trạng thái khi Gemini tiếp quản:

- **Đã triển khai ở G1 v1 (được bảo toàn toàn bộ):**
  - Chuyển station mặc định sản phẩm sang [config/stations/hybrid_9port.yaml](file:///home/lehieu/Projects/P-019/config/stations/hybrid_9port.yaml) (`hybrid_9port`, `station_id: CP-S9-DEMO`, 3 AC 11 kW + 6 DC 60 kW, 260 kW) và loại bỏ `config/station.yaml` sản phẩm mặc định cũ.
  - Tổ chức catalog kịch bản theo `<station_profile>/<purpose>/`: [config/scenarios/hybrid_9port/battle/](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle) (`hybrid_evening.yaml`, `hybrid_power_drop.yaml`) và [config/scenarios/hybrid_9port/interactive/typical_day.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/interactive/typical_day.yaml).
  - Giữ cấu hình Replay chuyển tiếp ở [config/demo/s9.yaml](file:///home/lehieu/Projects/P-019/config/demo/s9.yaml) (loại bỏ bản cũ `src/services/demo_profiles/s9.yaml`).
  - Đưa station 4 cổng và kịch bản 4 cổng lịch sử vào fixture kiểm thử tại [tests/fixtures/stations/hybrid_4port.yaml](file:///home/lehieu/Projects/P-019/tests/fixtures/stations/hybrid_4port.yaml) và [tests/fixtures/scenarios/](file:///home/lehieu/Projects/P-019/tests/fixtures/scenarios).
  - Bổ sung giải quyết cấu hình theo `station_profile_id` / `scenario_purpose`, trường `primary` trên `PolicyInfo` tại `/api/v1/simulation/policies`, cập nhật `eval/run_benchmark.py`, `src/api/catalog.py`, `src/api/simulation.py`, `src/services/catalog.py`, và bổ sung suite `tests/test_services/test_product_configuration.py`.
- **Các tồn đọng tại thời điểm Tech Lead nghiệm thu G1 v1 (`CHANGES_REQUIRED`):**
  - Focused G1 tests: `98 passed, 3 failed` (`test_product_configuration.py` đọc sai key snapshot `s9_demo` thay vì `s9`, thông báo lỗi planning parameter không nêu tên `bad_parameter`, vi phạm biên kiến trúc simulator trong `src/services/catalog.py`).
  - Full backend suite chưa hoàn tất và có ít nhất 95 regression tests (phần lớn do kỳ vọng topology 4 cổng, layout khác `None`, và contract mới `primary`).
  - Ruff lint (3 errors) và ruff format (4 files).
  - `frontend/src/lib/api/schema.d.ts` chưa đồng bộ OpenAPI sau khi thêm trường mới, và `frontend` typecheck fail (thiếu `primary`, `SimulationRunResult.inputs`, `BenchmarkSource`).
  - Các eval lịch sử 4 cổng (`eval/ai1/run_g4_eval.py`, `eval/ai4/...`) chưa khóa rõ explicit 4-port fixture và provenance trạm.

---

## 2. Các finding của Tech Lead và cách xử lý (G1-R1 đến G1-R4)

### G1-R1 — Configuration và Architecture Remediation

1. **Snapshot key và validation error (`tests/test_services/test_product_configuration.py`):**
   - Sửa `test_shipped_station_matches_g0_normalized_snapshots` đọc đúng key `"s9"` (và `"canonical"`) trong [g0-station-snapshots.json](file:///home/lehieu/Projects/P-019/docs/handoff/g0-station-snapshots.json); giữ nguyên file snapshot lịch sử không chỉnh sửa.
   - Bổ sung đầy đủ ngữ cảnh vào thông báo lỗi validation tham số planning (profile ID, policy ID và tên/giá trị tham số không hợp lệ, ví dụ `"Station profile '<profile>', policy '<policy_id>': unknown planning parameter(s) ['bad_parameter']"`). Không nới lỏng validation.
2. **Vi phạm biên kiến trúc simulator (`tests/test_architecture.py`):**
   - Xoá import trực tiếp `src.simulator.core.algorithms.DC_MODELS` và bỏ khởi tạo `HybridStation`/`SimulatorScheduler` trong [src/services/catalog.py](file:///home/lehieu/Projects/P-019/src/services/catalog.py).
   - Chuyển validation sang hàm thuần dữ liệu/registry `validate_planning_config(...)` tại [src/services/hybrid_planner.py](file:///home/lehieu/Projects/P-019/src/services/hybrid_planner.py) (chỉ đối chiếu `registry.DISPATCH`, `registry.OPTIMIZERS`, `registry.COORDINATORS`, `DC_MODELS`, và `SimpleNamespace(default_zone_budget_kw=...)`). Không mở rộng allowlist của `test_architecture.py`.
3. **Explicit station context & provenance:**
   - [src/services/runtime.py](file:///home/lehieu/Projects/P-019/src/services/runtime.py): thêm `station_profile_id: str | None = None` vào `build_sim_runtime` và `_memory_runtime`.
   - [src/services/simulation_service.py](file:///home/lehieu/Projects/P-019/src/services/simulation_service.py): thêm `_resolve_run_station(station_config, station_profile_id)` chặn lệch provenance giữa `station_config` và `station_profile_id`, chuẩn hoá `scenario_purpose`, kiểm tra giới hạn `power_limit_kw` / `power_limit_change`, và truyền `station_profile_id` vào runtime (cô lập khỏi Primary Runtime đang chạy).
   - [src/services/demo_scenario.py](file:///home/lehieu/Projects/P-019/src/services/demo_scenario.py): khoá cache `_profile_for` theo `catalog.CONFIG_DIR` và truyền tường minh `station_profile_id`, `scenario_purpose=ScenarioPurpose.BATTLE`, `tariff` vào `simulation_service.run_scenario`.

### G1-R2 — Backend Regression và Historical Evaluation Remediation

1. **Phân loại và khắc phục toàn bộ regression backend:**
   - Mọi test phụ thuộc topology 4 cổng lịch sử (chẳng hạn `AC-03-1`, đỉnh <= 100 kW lịch sử, fixture `CP-01` với `expected_4port`) được chuyển sang nạp tường minh `load_4port_fixture()` / `load_scenario_fixture(...)` trong [tests/factories.py](file:///home/lehieu/Projects/P-019/tests/factories.py).
   - Các test hành vi sản phẩm và bất biến tổng quát chạy trực tiếp trên `hybrid_9port` mặc định bằng số cổng động (`len(connectors)`, `n_ac`, `n_dc`, `zone_budgets_kw`).
   - Các test contract được cập nhật theo contract mới (`live_profile: "hybrid_9port"`, `layout: None` cho 9-port và kiểm tra contract `layout` trên 4-port fixture, trường `primary` trong `/api/v1/simulation/policies`).
   - Tuyệt đối không monkeypatch global sang 4 cổng, không thêm skip/xfail, không nới lỏng safety assertions, và không sửa optimizer/Guard/simulator core.
2. **Rà soát và khoá explicit 4-port fixture cho 4 script eval lịch sử:**
   - [eval/ai1/run_g4_eval.py](file:///home/lehieu/Projects/P-019/eval/ai1/run_g4_eval.py), [eval/ai4/foundation/run_g3_eval.py](file:///home/lehieu/Projects/P-019/eval/ai4/foundation/run_g3_eval.py), [eval/ai4/what_if/measure_what_if.py](file:///home/lehieu/Projects/P-019/eval/ai4/what_if/measure_what_if.py), [eval/ai4/why/run_why_eval.py](file:///home/lehieu/Projects/P-019/eval/ai4/why/run_why_eval.py) đều nạp explicit fixture 4 cổng (`tests/fixtures/stations/hybrid_4port.yaml` / `load_4port_fixture()`) và `tests/fixtures/scenarios/...`, ghi rõ provenance `station_id: "CP-01"`, `station_fixture`, và `station_config_sha256: "47a83f680ebb0dd55e030282db587501c208d7eea2fa4d185a01b7ec030a3516"` (khớp canonical SHA-256 ở G0). Không chỉnh sửa `eval/evidence/`.

### G1-R2A — Test Suite Consolidation (theo G1 Scope Correction)

- Tinh gọn bộ test backend tích luỹ qua các vòng MVP, AI-1, AI-4, Remediation và Hotfix mà không làm mất bất kỳ coverage an toàn, riêng tư, hay contract nào. Chi tiết đầy đủ 7 hạng mục báo cáo tại **Mục 11**.

### G1-R3 — Frontend, OpenAPI và Scenario Description

1. **Tái sinh OpenAPI và TypeScript schema:** chạy `python scripts/export_openapi.py` và `cd frontend && npm run gen:api`, đồng bộ [frontend/openapi.json](file:///home/lehieu/Projects/P-019/frontend/openapi.json) và [frontend/src/lib/api/schema.d.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/api/schema.d.ts).
2. **Sửa lỗi typecheck và contract frontend:**
   - Bổ sung `primary` cho các fixture trong [frontend/src/test/simulation-policies.test.tsx](file:///home/lehieu/Projects/P-019/frontend/src/test/simulation-policies.test.tsx) (cùng test case cho policy custom đặt `primary: true`), không dùng `any` hay type assertion che lỗi.
   - Mở rộng [frontend/src/lib/demo/demoConnection.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/demoConnection.ts), [frontend/src/lib/demo/contract.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/contract.ts), [frontend/src/lib/demo/liveAdapter.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/liveAdapter.ts), và [frontend/src/components/demo/DemoWorkspace.tsx](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoWorkspace.tsx) để phân biệt `profileId` với `stationId`, nhận `primaryPolicyId` thực từ `/api/v1/simulation/policies`, và kiểm chứng với cấu hình 7 cổng động trong [frontend/src/test/demo-live-adapter.test.ts](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-live-adapter.test.ts).
3. **Phân tách mô tả kịch bản tổng hợp vs Replay Hero:**
   - [config/scenarios/hybrid_9port/battle/hybrid_evening.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle/hybrid_evening.yaml) mô tả chính xác workload tổng hợp `"16 xe tổng hợp trên bãi S9 (3 cổng AC 11 kW + 6 cổng DC 60 kW, trần lưới 260 kW), mô phỏng 24 giờ từ 12:00."`
   - [config/demo/s9.yaml](file:///home/lehieu/Projects/P-019/config/demo/s9.yaml) giữ `scenario_descriptions.hybrid_evening` (`16 xe nền + 1 xe Hero...`) cho Replay thông qua `DemoTraceCollector(..., scenario_description=...)` ([src/services/demo_trace_service.py](file:///home/lehieu/Projects/P-019/src/services/demo_trace_service.py)), không làm thay đổi hành vi/KPI S9.

### G1-R4 — Verification và Documentation

- Cập nhật [README.md](file:///home/lehieu/Projects/P-019/README.md), [ARCHITECTURE.md](file:///home/lehieu/Projects/P-019/ARCHITECTURE.md), tạo mới [config/README.md](file:///home/lehieu/Projects/P-019/config/README.md).
- Chạy đầy đủ các bộ kiểm định qua environment chuẩn Phase 0.1 (`.local/phase01-backend`, `.local/phase01-simulator`) và frontend.

---

## 3. Các file đã thay đổi và lý do

### Nhóm A — Nền tảng G1 v1 của Codex (giữ nguyên toàn bộ phần hợp lệ)

- **Cấu hình & kịch bản:**
  - Thêm [config/stations/hybrid_9port.yaml](file:///home/lehieu/Projects/P-019/config/stations/hybrid_9port.yaml), [config/scenarios/hybrid_9port/battle/hybrid_evening.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle/hybrid_evening.yaml), [config/scenarios/hybrid_9port/battle/hybrid_power_drop.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle/hybrid_power_drop.yaml), [config/scenarios/hybrid_9port/interactive/typical_day.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/interactive/typical_day.yaml), [config/demo/s9.yaml](file:///home/lehieu/Projects/P-019/config/demo/s9.yaml).
  - Xoá `config/station.yaml`, `config/scenarios/hybrid_evening.yaml`, `config/scenarios/hybrid_power_drop.yaml`, `src/services/demo_profiles/s9.yaml`.
  - Thêm fixture kiểm thử 4 cổng tại [tests/fixtures/stations/hybrid_4port.yaml](file:///home/lehieu/Projects/P-019/tests/fixtures/stations/hybrid_4port.yaml) và kịch bản fixture tại [tests/fixtures/scenarios/hybrid_evening.yaml](file:///home/lehieu/Projects/P-019/tests/fixtures/scenarios/hybrid_evening.yaml), [tests/fixtures/scenarios/hybrid_power_drop.yaml](file:///home/lehieu/Projects/P-019/tests/fixtures/scenarios/hybrid_power_drop.yaml).
- **Backend core config & API:** [.env.example](file:///home/lehieu/Projects/P-019/.env.example), [src/config.py](file:///home/lehieu/Projects/P-019/src/config.py), [src/main.py](file:///home/lehieu/Projects/P-019/src/main.py), [src/models/simulation.py](file:///home/lehieu/Projects/P-019/src/models/simulation.py), [src/api/catalog.py](file:///home/lehieu/Projects/P-019/src/api/catalog.py), [src/api/simulation.py](file:///home/lehieu/Projects/P-019/src/api/simulation.py), [src/api/routes.py](file:///home/lehieu/Projects/P-019/src/api/routes.py), [src/services/charging_demo.py](file:///home/lehieu/Projects/P-019/src/services/charging_demo.py), [src/services/charging_service.py](file:///home/lehieu/Projects/P-019/src/services/charging_service.py), [src/services/copilot/why.py](file:///home/lehieu/Projects/P-019/src/services/copilot/why.py), [src/services/energy.py](file:///home/lehieu/Projects/P-019/src/services/energy.py), [src/llm_chat/mock_llm.py](file:///home/lehieu/Projects/P-019/src/llm_chat/mock_llm.py), [src/llm_chat/tools/charging.py](file:///home/lehieu/Projects/P-019/src/llm_chat/tools/charging.py), [eval/run_benchmark.py](file:///home/lehieu/Projects/P-019/eval/run_benchmark.py).
- **Frontend & tests G1 v1:** [frontend/src/lib/policies.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/policies.ts), [frontend/src/app/operator/simulation/page.tsx](file:///home/lehieu/Projects/P-019/frontend/src/app/operator/simulation/page.tsx), [frontend/src/test/demo-page-ui.test.tsx](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-page-ui.test.tsx), [frontend/src/test/s9-station-fixture.ts](file:///home/lehieu/Projects/P-019/frontend/src/test/s9-station-fixture.ts), [tests/factories.py](file:///home/lehieu/Projects/P-019/tests/factories.py), [tests/test_api/test_contract.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_contract.py), [tests/test_api/test_demo_capability.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_demo_capability.py), [tests/test_services/test_catalog.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_catalog.py), [tests/test_services/test_config_parity.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_config_parity.py), [tests/test_services/test_demo_trace_service.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_demo_trace_service.py), [tests/test_services/test_strict_incidents.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_strict_incidents.py).

### Nhóm B — Remediation G1-R1..R4 và G1-R2A của Gemini

- **Architecture, context & validation (G1-R1):**
  - [src/services/hybrid_planner.py](file:///home/lehieu/Projects/P-019/src/services/hybrid_planner.py): thêm `validate_planning_config(...)` thuần dữ liệu/registry.
  - [src/services/catalog.py](file:///home/lehieu/Projects/P-019/src/services/catalog.py): xoá import `DC_MODELS` và gọi `validate_planning_config(...)` qua ranh giới public của `hybrid_planner`; thông báo lỗi chi tiết profile/policy/parameter.
  - [src/services/runtime.py](file:///home/lehieu/Projects/P-019/src/services/runtime.py), [src/services/simulation_service.py](file:///home/lehieu/Projects/P-019/src/services/simulation_service.py), [src/services/demo_scenario.py](file:///home/lehieu/Projects/P-019/src/services/demo_scenario.py): chuẩn hoá explicit `station_profile_id`, kiểm tra chéo provenance trạm, khoá LRU cache theo `catalog.CONFIG_DIR`, truyền `scenario_description` cho Replay.
  - [src/api/demo.py](file:///home/lehieu/Projects/P-019/src/api/demo.py), [src/api/routes.py](file:///home/lehieu/Projects/P-019/src/api/routes.py): dọn ruff lint/format.
  - [tests/test_services/test_product_configuration.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_product_configuration.py): sửa key `s9`, assertion tên tham số lỗi, thêm test pure-data validation và isolation provenance.
- **Backend regressions, Historical evals & G1-R2A Consolidation (G1-R2 & G1-R2A):**
  - Chuyển sang `eval/tests/`: [eval/tests/test_ai1_g4_evaluation.py](file:///home/lehieu/Projects/P-019/eval/tests/test_ai1_g4_evaluation.py), [eval/tests/test_eval_scripts.py](file:///home/lehieu/Projects/P-019/eval/tests/test_eval_scripts.py), [eval/tests/test_refactor_tools.py](file:///home/lehieu/Projects/P-019/eval/tests/test_refactor_tools.py) (đồng thời bảo toàn `test_negotiation_config_keeps_auto_trigger_disabled` trong [tests/test_services/test_catalog.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_catalog.py)).
  - Hợp nhất & loại bỏ fragment: [tests/test_forecast/test_forecast_contracts.py](file:///home/lehieu/Projects/P-019/tests/test_forecast/test_forecast_contracts.py) (xoá 8 stub `skip`), [tests/test_services/test_fork_isolation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_fork_isolation.py) (hấp thụ `test_g3_runtime_readiness.py`), [tests/test_services/test_why_engine.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_why_engine.py) & [tests/test_services/test_why_temporal_and_auth.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_why_temporal_and_auth.py) (hấp thụ `test_why_g2_remediation.py` & `test_why_g2_final_fix.py`), [tests/test_api/test_contract.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_contract.py) (hấp thụ `test_g1_g24_extensions.py`), [tests/test_api/test_routes.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_routes.py) / [tests/test_services/test_control_and_charging.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_control_and_charging.py) / [tests/test_services/test_repository_booking_errors.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_repository_booking_errors.py) (hấp thụ `test_review_fixes.py`), [tests/test_api/test_unified_copilot.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_unified_copilot.py) (hấp thụ `test_g6b_v3_bounds_and_disconnect.py`), [tests/test_api/test_hotfix_demo.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_hotfix_demo.py) (tách phụ thuộc khỏi `eval/ai1/run_g4_eval.py`).
  - Tinh gọn AI-1, Copilot & Recommendation: [tests/test_services/test_ai1_negotiation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_negotiation.py), [tests/test_services/test_ai1_g3_negotiation_nl.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_g3_negotiation_nl.py), [tests/test_services/test_ai1_g2_lifecycle.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_g2_lifecycle.py), [tests/test_services/test_recommendation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_recommendation.py), [tests/test_services/test_recommendation_hybrid.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_recommendation_hybrid.py), [tests/test_api/test_copilot.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_copilot.py).
  - Các cập nhật historical/product/generic/contract từ G1-R2: [tests/test_guard/test_rules.py](file:///home/lehieu/Projects/P-019/tests/test_guard/test_rules.py), [tests/test_guard/test_physical.py](file:///home/lehieu/Projects/P-019/tests/test_guard/test_physical.py), [tests/test_optimizer/test_strategies.py](file:///home/lehieu/Projects/P-019/tests/test_optimizer/test_strategies.py), [tests/test_services/test_what_if.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_what_if.py), [tests/test_services/test_ai1_negotiation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_negotiation.py), [tests/test_simulator/test_hybrid_station.py](file:///home/lehieu/Projects/P-019/tests/test_simulator/test_hybrid_station.py), [tests/test_api/test_flows.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_flows.py), [tests/test_services/test_admission.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_admission.py), [tests/test_services/test_admission_consistency.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_admission_consistency.py), [tests/test_services/test_booking_concurrency.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_booking_concurrency.py), [tests/test_services/test_decision_trace.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_decision_trace.py), [tests/test_simulator/test_simulator_contracts.py](file:///home/lehieu/Projects/P-019/tests/test_simulator/test_simulator_contracts.py), [tests/test_api/test_demo_e2e_isolated.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_demo_e2e_isolated.py), [tests/test_refactor/test_policy_registry.py](file:///home/lehieu/Projects/P-019/tests/test_refactor/test_policy_registry.py).
  - 4 script eval lịch sử: [eval/ai1/run_g4_eval.py](file:///home/lehieu/Projects/P-019/eval/ai1/run_g4_eval.py), [eval/ai4/foundation/run_g3_eval.py](file:///home/lehieu/Projects/P-019/eval/ai4/foundation/run_g3_eval.py), [eval/ai4/what_if/measure_what_if.py](file:///home/lehieu/Projects/P-019/eval/ai4/what_if/measure_what_if.py), [eval/ai4/why/run_why_eval.py](file:///home/lehieu/Projects/P-019/eval/ai4/why/run_why_eval.py).
- **Frontend, OpenAPI & Scenario metadata (G1-R3):**
  - [config/scenarios/hybrid_9port/battle/hybrid_evening.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle/hybrid_evening.yaml), [config/demo/s9.yaml](file:///home/lehieu/Projects/P-019/config/demo/s9.yaml), [src/services/demo_trace_service.py](file:///home/lehieu/Projects/P-019/src/services/demo_trace_service.py).
  - [frontend/openapi.json](file:///home/lehieu/Projects/P-019/frontend/openapi.json), [frontend/src/lib/api/schema.d.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/api/schema.d.ts).
  - [frontend/src/lib/demo/demoConnection.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/demoConnection.ts), [frontend/src/lib/demo/contract.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/contract.ts), [frontend/src/lib/demo/liveAdapter.ts](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/liveAdapter.ts), [frontend/src/components/demo/DemoWorkspace.tsx](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoWorkspace.tsx), [frontend/src/test/simulation-policies.test.tsx](file:///home/lehieu/Projects/P-019/frontend/src/test/simulation-policies.test.tsx), [frontend/src/test/demo-live-adapter.test.ts](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-live-adapter.test.ts).
- **Tài liệu & Báo cáo (G1-R4):** [README.md](file:///home/lehieu/Projects/P-019/README.md), [ARCHITECTURE.md](file:///home/lehieu/Projects/P-019/ARCHITECTURE.md), [config/README.md](file:///home/lehieu/Projects/P-019/config/README.md), [docs/handoff/HANDOFF.md](file:///home/lehieu/Projects/P-019/docs/handoff/HANDOFF.md), và tài liệu báo cáo này.

---

## 4. Phân loại test theo kiến trúc sản phẩm (G1-R2 + G1-R2A)

| Nhóm | Tiêu chí | Các file đại diện |
|---|---|---|
| **A. Core & Safety (`4-port fixture` + `S9` + unit)** | Bảo vệ Guard, Optimizer, Simulator Kernel, Dual-SLA, Fork isolation, Transaction/Crash recovery và các fixture lịch sử 4 cổng | `test_guard/*`, `test_optimizer/*`, `test_simulator/*`, `test_models/*`, `test_db/*`, `test_architecture.py`, `test_services/test_fork_isolation.py`, `test_services/test_safety_event_delivery.py`, `test_services/test_failsafe_after_apply.py`, `test_services/test_counterfactual_foundation.py`, `test_services/test_what_if.py`, `test_services/test_ai1_dual_sla.py`, `test_services/test_ai1_negotiation.py`, `test_services/test_ai1_g2_lifecycle.py` |
| **B. Product Feature (`hybrid_9port` + AI + Policy)** | Hành vi sản phẩm trên station mặc định 9 cổng, catalog YAML, registry policy, NL negotiation grounding, WHY temporal/privacy, Recommendation | `test_services/test_product_configuration.py`, `test_services/test_catalog.py`, `test_services/test_ai1_g3_negotiation_nl.py`, `test_services/test_why_engine.py`, `test_services/test_why_temporal_and_auth.py`, `test_services/test_recommendation.py`, `test_services/test_recommendation_hybrid.py`, `test_refactor/test_policy_registry.py`, `test_llm_chat/*`, `test_forecast/test_forecast_contracts.py` |
| **C. Integration & E2E & Contract** | Hợp đồng REST/WS/OpenAPI, luồng API nhiều bước, E2E isolated, Replay (tạm đến G6), Frozen baseline contract (tạm đến G7) | `test_api/{test_contract,test_routes,test_flows,test_copilot,test_unified_copilot,test_hotfix_demo,test_demo_capability,test_demo_e2e_isolated,test_demo_replay_api,test_openapi_snapshot,test_errors,test_chat_response}.py`, `test_eval_baseline.py` |
| **D. Research / Evaluation / Benchmark (`eval/`)** | Kiểm chứng ablation G4, dataset blind NL holdout, CLI eval scripts, công cụ refactor AST/KPI, và 4 script eval 4 cổng | `eval/tests/{test_ai1_g4_evaluation,test_eval_scripts,test_refactor_tools}.py`, `eval/{ai1,ai4}/...` |

---

## 5. Bảng regression G0 / G1

### 5.1. Hash cấu hình trạm chuẩn hoá (Normalized StationConfig SHA-256)

| Profile / Fixture | G0 Snapshot Key (`docs/handoff/g0-station-snapshots.json`) | SHA-256 trước/tại G0 | SHA-256 hiện tại sau G1 | Trạng thái |
|---|---|---|---|---|
| `hybrid_9port` (`config/stations/hybrid_9port.yaml`) | `s9` | `c59e194be2828d3b907531c6f18755dc424fb0ce72ac1b7e7a7388279d87bd9d` | `c59e194be2828d3b907531c6f18755dc424fb0ce72ac1b7e7a7388279d87bd9d` | **PASS (trùng khớp 100%)** |
| Fixture 4 cổng (`tests/fixtures/stations/hybrid_4port.yaml`) | `canonical` | `47a83f680ebb0dd55e030282db587501c208d7eea2fa4d185a01b7ec030a3516` | `47a83f680ebb0dd55e030282db587501c208d7eea2fa4d185a01b7ec030a3516` | **PASS (trùng khớp 100%)** |

### 5.2. S9 Replay (`run_demo_battle`, seed 42, `config/demo/s9.yaml`)

| Scenario | Policy | Frames | On-time rate | Cost (VND) | Incidents (planned/applied/skipped) | Hard viol | Shared `workloadHash` |
|---|---|---|---|---|---|---|---|
| `hybrid_evening` | `B0` | `1441` | `0.625` | `1,018,933` | `0 / 0 / 0` | `0` | `b97962d147eea5cd...` |
| `hybrid_evening` | `M3a` | `1441` | `0.625` | `955,040` | `0 / 0 / 0` | `0` | `b97962d147eea5cd...` |
| `hybrid_power_drop` | `B0` | `1441` | `0.625` | `993,037` | `4 / 4 / 0` | `0` | `b97962d147eea5cd...` |
| `hybrid_power_drop` | `M3a` | `1441` | `0.5625` | `953,803` | `4 / 4 / 0` | `0` | `b97962d147eea5cd...` |

### 5.3. S9 Benchmark tổng quát (`eval/run_benchmark.py --station-profile hybrid_9port --scenario-purpose battle --seeds 42 --strict-incidents`)

| Scenario | Policy | On-time | Wait TB / p90 (phút) | Unmet (kWh) | Service rate | Cost (VND) | Peak (kW) | Viol | p95 (s) |
|---|---|---|---|---|---|---|---|---|---|
| `hybrid_evening` | `B0` | `66.7%` | `233.2 / 586.0` | `294.0` | `87.5%` | `1,018,933` | `214.9` | `0` | `0.00` |
| `hybrid_evening` | `M3a` | `66.7%` | `233.2 / 586.0` | `294.2` | `87.5%` | `955,266` | `209.7` | `0` | `0.02` |
| `hybrid_power_drop` | `B0` | `66.7%` | `233.6 / 586.0` | `305.8` | `87.5%` | `993,037` | `134.5` | `0` | `0.00` |
| `hybrid_power_drop` | `M3a` | `60.0%` | `233.6 / 586.0` | `294.3` | `87.5%` | `954,029` | `131.0` | `0` | `0.02` |

### 5.4. Các bộ Eval lịch sử 4 cổng (`station_id: CP-01`, `station_fixture: tests/fixtures/stations/hybrid_4port.yaml`, `station_config_sha256: 47a83f680ebb0dd55e030282db587501c208d7eea2fa4d185a01b7ec030a3516`)

| Script eval | Kết quả đo |
|---|---|
| `eval/ai1/run_g4_eval.py` | Blind NL holdout offline: `40/40 (100.0%)`, `live_llm=NOT_RUN`; B0 `16/25`, B1 `18/25`, B1+ `22/25`, B2 `22/25`, `safety=0`, `peer_reg=0`, `privacy=0` |
| `eval/ai4/foundation/run_g3_eval.py` | `8/8 cases passed`, `mutations caught: 6/6` |
| `eval/ai4/what_if/measure_what_if.py` | `4/4` operations xác định ổn định (`3/3` repeated signatures, `baseline.config_sha256: 47a83f68...`) |
| `eval/ai4/why/run_why_eval.py` | `31/31 cases passed`, `260/260 ref`, `0` auth/privacy violations, `8/8` mutation detection |

---

## 6. Kết quả thực tế từng test suite và CI check (sau G1-R2A)

| Check | Lệnh chạy | Kết quả quan sát thực tế | Thời điểm / Ghi chú phạm vi |
|---|---|---|---|
| **Backend dependency check** | `.local/phase01-backend/bin/python scripts/dependencies.py check backend` | **PASS** (exit 0) | Python 3.12.3 Phase 0.1 venv |
| **Simulator dependency check** | `.local/phase01-simulator/bin/python scripts/dependencies.py check simulator` | **PASS** (exit 0) | Python 3.12.3 Phase 0.1 simulator venv |
| **Simulator isolation suite** | `.local/phase01-simulator/bin/pytest src/simulator/tests -q --tb=short -p no:cacheprovider` | **PASS** (`180 passed in 9.03s`) | Chạy lại sau G1-R2A; độc lập backend dependencies |
| **Backend product suite (`tests/`)** | `OPENAI_API_KEY=test-key .local/phase01-backend/bin/pytest tests/ -q --tb=short -p no:cacheprovider` | **PASS** (`1090 passed, 0 skipped, 1 warning in 208.56s`) | Chạy trên bộ test tinh gọn cuối (`73` file, `25,011` dòng; giảm `81.79s` so với `290.35s`) |
| **Eval & tool verification (`eval/tests/`)** | `OPENAI_API_KEY=test-key .local/phase01-backend/bin/pytest eval/tests/ -q --tb=short -p no:cacheprovider` | **PASS** (`26 passed, 1 warning in 57.05s`) | `3` file (`519` dòng): G4 evaluation (6), eval scripts (7), refactor AST/KPI tools (13) |
| **Ruff lint & format** | `.local/phase01-backend/bin/ruff check src/ tests/ eval/tests/` & `ruff format --check src/ tests/ eval/tests/` | **PASS** (`All checks passed!`; `270 files already formatted`) | Bao phủ cả `src/`, `tests/`, `eval/tests/` |
| **OpenAPI snapshot check** | `.local/phase01-backend/bin/python scripts/export_openapi.py --check` | **PASS** (exit 0) | `frontend/openapi.json` khớp backend |
| **Docs link check** | `.local/phase01-backend/bin/python scripts/check_docs.py` | **PASS** (`Checked 50 md files, 131 internal links`) | Chạy lại sau cập nhật docs cuối cùng |
| **Agent eval (offline)** | `OPENAI_API_KEY="" .local/phase01-backend/bin/python eval/run_agent_eval.py --offline --out /tmp/g1-verify/agent-eval` | **PASS** (`55 cases`, `problems: []`) | Offline deterministic cases |
| **Template eval (offline)** | `OPENAI_API_KEY="" .local/phase01-backend/bin/python eval/run_eval.py --out /tmp/g1-verify/eval-report.md` | **PASS** (`10/10` — `100%`) | Offline stub mode |
| **Frontend toolchain (`frontend/`)** | `npm run typecheck && npm test && npm run lint && npm run build` | **PASS** (`tsc --noEmit` 0 errors, `25 files / 103 tests passed`, `eslint` 0 errors, `next build` 18/18 routes) | Chạy lại sau G1-R2A; cài dependencies trước đó qua `npm ci --offline` |
| **PostgreSQL CI suite** | `pg-test` / alembic trên Postgres (`ci.yml`) | **NOT RUN** | Máy cục bộ không cài PostgreSQL và Docker |
| **Agent eval (live LLM)** | `eval/run_agent_eval.py` / `run_g4_eval.py` live LLM mode | **NOT RUN** | Không có `OPENAI_API_KEY` |

---

## 7. Benchmark provenance và so sánh workload

Dữ liệu trích xuất từ `/tmp/g1-verify/benchmark/manifest.json` và `benchmark.json`:

- **Station identity:** `station_id: "CP-S9-DEMO"`, `station_profile_id: "hybrid_9port"`, `scenario_purpose: "battle"`.
- **Config & Tariff hashes:**
  - `station_config_sha256`: `c59e194be2828d3b907531c6f18755dc424fb0ce72ac1b7e7a7388279d87bd9d`
  - `tariff_sha256`: `3a4ef38aae48b59647635f9771fa977002dd39370811e2b4655468aab0094786`
  - `scenario_sha256` (`hybrid_evening`): `e98f6bb225ad866fddf1817e2b3bbbfcb62db09fcdd02552460b49b2fd2a3585`
- **Experiment fingerprints:**
  - `B0`: `895298a122a2fae84beff8901cf11eb9a4dc6e42f73ec56424b6a81d0c492860`
  - `M3a`: `2c4964b2874a90a2e2b4fa2db7adac8003aaa24912547b0b314b54bb81876c54`
- **So sánh workload giữa Benchmark tổng hợp và Replay chuyển tiếp:**
  - **S9 Benchmark tổng quát (`eval/run_benchmark.py`):** sinh `n_vehicles: 16` từ [config/scenarios/hybrid_9port/battle/hybrid_evening.yaml](file:///home/lehieu/Projects/P-019/config/scenarios/hybrid_9port/battle/hybrid_evening.yaml); cả `B0` và `M3a` dùng chung `workload_sha256: 1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2` (`on_time` M3a `66.7%`, cost `955,266 VND`).
  - **S9 Replay chuyển tiếp (`run_demo_battle` / [config/demo/s9.yaml](file:///home/lehieu/Projects/P-019/config/demo/s9.yaml)):** bổ sung 1 xe Hero cho kịch bản demo (`16 + 1 = 17` xe), tạo `workloadHash: b97962d147eea5cd...` dùng chung giữa `B0` và `M3a` (`on_time` M3a `0.625`, cost `955,040 VND`). Hai workload khác nhau là hợp lệ theo thiết kế và được phân biệt minh bạch trong mô tả.

---

## 8. Cách bổ sung station mới bằng YAML

Quy trình chi tiết được tài liệu hoá tại [config/README.md](file:///home/lehieu/Projects/P-019/config/README.md). Tóm tắt:

1. Tạo file YAML mới tại `config/stations/<station_profile_id>.yaml` theo schema `StationConfig` (khai báo `station_id`, `connectors`, `grid_input_limit_kw`, `power_conversion_efficiency`, `zone_budgets_kw`, `planning_defaults`, v.v.) — không sửa danh sách hardcode trong code.
2. Tạo thư mục kịch bản tương ứng:
   - `config/scenarios/<station_profile_id>/battle/<scenario_id>.yaml`
   - `config/scenarios/<station_profile_id>/interactive/<scenario_id>.yaml`
3. Catalog sẽ tự động khám phá station profile mới qua `catalog.list_station_profiles()`, kiểm tra cấu trúc thuần dữ liệu qua `hybrid_planner.validate_planning_config(...)`, và API `/api/v1/station/config` trả cấu hình trạm đang sử dụng.
4. Chọn policy hoặc bổ sung policy/version mới tại `src/optimizer/registry.py` (`policy_id`, `version`, `primary`) mà không cần sửa UI/catalog.

---

## 9. Hạn chế, rủi ro và các check chưa thực hiện

1. **PostgreSQL (`pg-test`) chưa chạy cục bộ:** máy host không có PostgreSQL và Docker; toàn bộ bài test DB được chạy trên SQLite ephemeral có chạy đầy đủ Alembic migration `0001 -> 0005`. Cần CI GitHub runner thực thi job Postgres khi mở PR.
2. **Live LLM eval (`NOT RUN`):** không cấu hình `OPENAI_API_KEY` trong môi trường kiểm thử; các bài eval agent và G4 blind NL holdout đã chạy chế độ offline deterministic (`55/55` agent eval, `10/10` template eval, `40/40` blind NL offline).
3. **Offline frontend install:** `npm ci --offline` sử dụng npm cache có sẵn trên máy do sandbox không có kết nối mạng ngoài.
4. **Ngoài phạm vi G1 (không chạm):** G2 (simulation clock pause/resume), G3 (interactive scenario bootstrap & live booking), G4 (on-demand battle runtime), G5–G9 giữ nguyên cho các Gate sau.

---

## 10. Đề xuất verdict G1

| Tiêu chí nghiệm thu G1 | Trạng thái |
|---|---|
| `hybrid_9port` là station mặc định, 4-port chỉ là fixture kiểm thử | **ĐẠT** |
| Catalog station & scenario tổ chức theo `<station_profile>/<purpose>/` | **ĐẠT** |
| Thêm station 7 cổng qua YAML phát hiện & chạy được không hardcode | **ĐẠT** |
| Policy resolve từ registry, hỗ trợ custom ID & `primary` dynamic | **ĐẠT** |
| Fix toàn bộ G1-R1 (`test_product_configuration`, `test_architecture`, explicit context) | **ĐẠT** |
| Fix toàn bộ G1-R2 + G1-R2A (`tests/` `1090 passed, 0 skipped` trong `208.56s`, `eval/tests/` `26 passed`, 4 eval scripts 4 cổng SHA `47a83f68...`) | **ĐẠT** |
| Fix toàn bộ G1-R3 (OpenAPI `schema.d.ts`, frontend typecheck/tests 103/build, tách description Hero vs Benchmark) | **ĐẠT** |
| Replay S9 & S9 Benchmark giữ parity hash G0 (`s9: c59e19...`, `canonical: 47a83f...`) và cùng `workload_sha256` giữa các policy | **ĐẠT** |
| Không thay đổi thuật toán optimizer, Guard, Coordinator, simulator core, evidence | **ĐẠT** |
| Tài liệu G1 đầy đủ (`README.md`, `ARCHITECTURE.md`, `config/README.md`, báo cáo này) | **ĐẠT** |

**Đề xuất Verdict:** **PASS (READY_FOR_REVIEW — đề nghị Tech Lead nghiệm thu độc lập G1 Remediation + G1-R2A Consolidation trên working tree hiện tại; lưu ý job PostgreSQL sẽ chạy tại GitHub CI).**

---

## 11. Báo cáo chi tiết G1-R2A — Test Suite Consolidation

### 11.1. Số lượng test và thời gian chạy tương đương (Trước / Sau)

Cả hai lần đo đều dùng cùng môi trường `.local/phase01-backend` (Python `3.12.3`) và đúng cùng câu lệnh `OPENAI_API_KEY=test-key .local/phase01-backend/bin/pytest tests/ -q --tb=short -p no:cacheprovider`:

| Chỉ số | Trước G1-R2A | Sau G1-R2A | Thay đổi |
|---|---|---|---|
| **Số file test (`tests/`)** | `82` | `73` | **-9 files** (`3` chuyển `eval/tests/`, `6` hợp nhất vào domain files) |
| **Tổng dòng code test (`tests/`)** | `26,797` | `25,011` | **-1,786 dòng** (-6.7%) |
| **Tổng test case thu thập (`tests/`)** | `1,154` (`1,146 passed, 8 skipped`) | `1,090` (`1,090 passed, 0 skipped, 0 failed`) | **0 skipped**, loại `8` stub rỗng + tinh gọn trùng lặp |
| **Thời gian chạy full backend (`tests/`)** | `290.35s` (`0:04:50`) | `208.56s` (`0:03:28`) | **-81.79s (-28.2%)** |
| **Suite eval tách riêng (`eval/tests/`)** | Nằm lẫn trong `tests/` (`26` cases) | `3` files (`519` dòng), **`26 passed in 57.05s`** | Tách sạch khỏi product regression run |
| **Simulator (`src/simulator/tests`)** | `10` files, `180 passed` (`8.77s`) | `10` files, **`180 passed in 9.03s`** | Giữ nguyên 100% |
| **Frontend (`frontend/src/test`)** | `25` files, `103 passed` | `25` files, **`103 passed`** (`typecheck`, `lint`, `build` PASS) | Giữ nguyên 100% |

### 11.2. Phân loại chi tiết các thay đổi (MOVE TO EVAL / REMOVE / CONSOLIDATE / REFACTOR / KEEP)

1. **MOVE TO EVAL (`3` files, `26` tests → [eval/tests/](file:///home/lehieu/Projects/P-019/eval/tests)):**
   - `tests/test_services/test_ai1_g4_evaluation.py` → [eval/tests/test_ai1_g4_evaluation.py](file:///home/lehieu/Projects/P-019/eval/tests/test_ai1_g4_evaluation.py) (chỉ giữ `test_negotiation_config_keeps_auto_trigger_disabled` trong [tests/test_services/test_catalog.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_catalog.py); 6 bài ablation G4 / holdout / latency chuyển sang eval, giải phóng ~31s khỏi product suite).
   - `tests/test_eval_scripts.py` → [eval/tests/test_eval_scripts.py](file:///home/lehieu/Projects/P-019/eval/tests/test_eval_scripts.py) (7 tests kiểm CLI `eval/*.py`, giải phóng ~15s).
   - `tests/test_refactor_tools.py` → [eval/tests/test_refactor_tools.py](file:///home/lehieu/Projects/P-019/eval/tests/test_refactor_tools.py) (13 tests kiểm công cụ `scripts/refactor/*` từ ADR-019).
2. **REMOVE (`8` stub rỗng + `1` kiểm tra hằng số tầm thường + `2` nhánh dư thừa):**
   - [tests/test_forecast/test_forecast_contracts.py](file:///home/lehieu/Projects/P-019/tests/test_forecast/test_forecast_contracts.py): xoá `8` thân hàm rỗng `@pytest.mark.skip(reason="[T2.3]...")`; giữ nguyên `2` test đang chạy (`test_label_is_forbidden_as_feature`, `test_forbidden_fields_exist_on_the_session_model`).
   - `tests/test_api/test_review_fixes.py::test_api_prefix_is_defined_once_and_reused_by_resident_location_header`: chỉ `assert API_PREFIX == "/api/v1"`; mọi route `/api/v1/*` đã kiểm trong `test_contract.py`/`test_flows.py`.
   - [tests/test_services/test_recommendation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_recommendation.py): bỏ nhánh `pending_hard_safety` (chỉ gọi `capture_atomic_snapshot`, đã kiểm sâu hơn ở `test_counterfactual_foundation.py::test_unresolved_hard_safety_or_unsafe_allocation_blocks_snapshot_without_mutating_live`) và `test_changed_snapshot_is_rejected_before_rollout` (trùng hoàn toàn với `test_counterfactual_foundation.py::test_snapshot_rejects_altered_branch_inputs`).
3. **CONSOLIDATE (Hợp nhất file phân mảnh theo Gate/Hotfix & gộp các ca trùng lặp):**
   - `test_g3_runtime_readiness.py` (4 tests) → sáp nhập vào [tests/test_services/test_fork_isolation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_fork_isolation.py) (tên mới tập trung theo domain fork/safety isolation).
   - `test_why_g2_remediation.py` + `test_why_g2_final_fix.py` → sáp nhập vào [tests/test_services/test_why_temporal_and_auth.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_why_temporal_and_auth.py) và gộp `3` cặp trùng lặp (completion `decision_snapshot` scope, post-apply violation misattribution khi giữ `NO_INCIDENT_OBSERVED` abstention, và default-restart `runtime._live = None`); [tests/test_services/test_why_engine.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_why_engine.py) gộp `2` cặp (`test_planned_assignment_blocked_or_excluded_never_claims_connected` parametrize 3 loại và `test_why_missing_or_partial_projections_do_not_claim_no_risk`).
   - `test_g1_g24_extensions.py` → phân bổ về [tests/test_api/test_contract.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_contract.py) (gộp 2 test `site-map` thành `test_resident_site_map_privacy_and_g24_shape`, thêm `layout is None` vào `test_station_config_endpoint`, chuyển `test_resident_approvals_and_read_all_notifications`, `test_operator_bookings_multi_status_and_decision_log_seq`, `test_chat_resume_without_interrupt_returns_409`) và kiểm `4-port layout` tại [tests/test_services/test_catalog.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_catalog.py).
   - `test_review_fixes.py` → chuyển `10` regression tests thực chất về đúng domain (`test_routes.py` 5 tests, `test_control_and_charging.py` 2 tests, `test_repository_booking_errors.py` 3 tests).
   - `test_g6b_v3_bounds_and_disconnect.py` (3 tests) → sáp nhập vào [tests/test_api/test_unified_copilot.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_unified_copilot.py) (xoá `print()` debug). Đồng thời chuyển `2` test grounding M3a/M3b trùng lặp giải LP vào [tests/test_services/test_recommendation_hybrid.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_recommendation_hybrid.py) để kiểm trực tiếp trên kết quả đã tính; gộp 4 test `no_capture` đơn lượt F01 và tách unit test `test_f01_conflicts_with_simulation_unit` + giữ positive control PC3 duy nhất không trùng lặp.
   - [tests/test_services/test_ai1_negotiation.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_negotiation.py): gộp `tier_1_plan_unavailable` từ test safety-discard chạy simulator 5.0s vào `test_runtime_scan_discards_results_on_safety_event_with_barrier` (<0.05s).
   - [tests/test_services/test_ai1_g3_negotiation_nl.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_g3_negotiation_nl.py): gộp các biến thể câu từ chối từ `test_refusal_clause_cannot_become_consent_even_with_llm` & `test_clause_level_negation...` vào `test_hotfix_v2_clause_negation_scope_overrides_concession_inference_offline_and_llm`; gộp các bài unit ngày/giờ/overflow vào `test_date_timezone_invalid_calendar_and_overflow_parsing`; tách unit bound/role vào `test_c01a_option_bounds_and_desired_vs_minimum_role_grounding_unit`; gom 11 lượt dựng `_setup_real_conflict_proposal()` thuần fail-closed thành một bài kiểm service tích hợp duy nhất `test_counter_offer_service_fail_closed_and_invalidation_security` (bảo toàn 100% các tình huống offline, adversarial LLM, và preference invalidation không rollout).
   - [tests/test_services/test_ai1_g2_lifecycle.py](file:///home/lehieu/Projects/P-019/tests/test_services/test_ai1_g2_lifecycle.py): hợp nhất 6 cặp trùng lặp tích luỹ giữa G2/R03/B01–B04/B01a/B01b (`R03 cooldown + deterioration` vào `B02`, `R03 stale version + B03 stale clock` thành parametrize `stale_trigger`, `B04 REST patch_sha256` vào `test_g2_rest_api_resident_and_operator_routes_e2e`, `G2 crash` vào `test_b01_crash_before_tx2...`, `B01 outage` thành `advance_minutes=0` trong `test_b01a_precommit_outage...`, `B01b inprocess/restart` thành parametrize `restart_from_db=[False, True]`).
4. **REFACTOR (Tối ưu fixture không giảm bảo vệ):**
   - [tests/test_api/test_copilot.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_copilot.py): cache `_DEMO_PASSWORD_HASH` một lần cấp module và phát hành JWT thật bằng `auth._issue_token` trong `demo_api` (giữ `await login(...)` một lần rõ ràng trong `test_resident_why_and_what_if...` để kiểm route `/auth/login`), chuyển 2 unit test grounding/non-comparable sample sang chạy trực tiếp `_rt()`/`run_what_if`, gộp `test_copilot_requires_real_jwt` và `test_whatif_02_per_actor_quota...` vào các test HTTP sẵn có.
   - [tests/test_api/test_hotfix_demo.py](file:///home/lehieu/Projects/P-019/tests/test_api/test_hotfix_demo.py): tách bỏ import `eval.ai1.run_g4_eval` bằng helper nội bộ, giữ nguyên toàn bộ 5 test lifespan/hook E2E.

### 11.3. Bảo vệ Invariants & Các test giữ nguyên vì chức năng còn hiệu lực

- **Xác nhận không mất invariant nào:** Toàn bộ `7` luật Safety Guard, Physical Guard, Dual-SLA (`test_ai1_dual_sla.py`), crash-recovery Tx1/Tx2 (`B01`/`B01a`/`B01b`), NL grounding/negation (`Hotfix V2`), privacy projection & `EvidenceRef` auth (`WHY`), concurrency/disconnect permit (`test_unified_copilot.py`), và API/architecture boundaries (`43` checks trong `test_architecture.py`) đều được giữ nguyên toàn bộ assertions.
- **Các nhóm KEEP vì chức năng vẫn còn trong sản phẩm hiện tại:**
  - Replay demo tests (`test_demo_replay_api.py`, `test_demo_trace_service.py`, `test_demo_e2e_isolated.py`, `test_demo_capability.py`) — giữ tương thích cho đến **G6**.
  - Frozen benchmark baseline contract (`tests/test_eval_baseline.py`, `/api/v1/simulation/benchmark` test trong `test_contract.py`) — giữ đến **G7**.
  - Simulator standalone `180` tests và Frontend `103` tests — giữ nguyên toàn bộ.

---

## 12. G1 v3 Targeted Final Remediation (sau nghiệm thu độc lập mirror `61b029f`)

### 12.1. Bảng kết quả remediation (T1–T6)

| Finding | Root cause | Fix | RED | GREEN | Status |
|---|---|---|---|---|---|
| **T1 (P1) — `coordinator.output_kw` validation & full `Scenario` context** | `validate_planning_config()` không kiểm tra miền giá trị vật lý `coordinator.output_kw` và gọi `entry.configure()` bằng `SimpleNamespace` chỉ có `default_zone_budget_kw` (thiếu `grid_kw` và các trường `Scenario` thật). | Trích pure helpers `build_station_cabinets` / `build_station_scenario` trong `src/simulator/hybrid_station.py`; truyền `station_config` từ `src/services/catalog.py` vào `validate_planning_config()` trong `src/services/hybrid_planner.py`, dùng `Scenario` thật cho `entry.configure()` và kiểm tra `FixedBudgetCoordinator.output_kw` qua `effective_limits()` + `valid_kw()`. | `9 failed, 2 passed` (`8` invalid `output_kw` `DID NOT RAISE ValueError`, `1` custom coordinator `AttributeError: SimpleNamespace has no attribute grid_kw`) | `90 passed` (`test_product_configuration.py` + `test_architecture.py`), full backend `1102 passed`, simulator `180 passed` | **PASS** |
| **T2 (P2) — Station discovery test invariant** | `test_shipped_station_matches_g0_normalized_snapshots` assert cứng `list_station_profiles() == [S9]` và monkeypatch `get_settings().station_profile = S9`. | Xoá `STATION_PROFILE` khỏi env, kiểm tra default thật qua `Settings.model_fields["station_profile"].default == S9` và `Settings(_env_file=None).station_profile == S9`; kiểm `S9 in profiles`, `"hybrid_4port" not in profiles`, giữ nguyên hash G0 S9 & 4-port và cho phép thêm profile sản phẩm mới. | N/A (test invariant tightening) | `47 passed` (`test_product_configuration.py`) | **PASS** |
| **T3 (P2) — Independent AI-1 deadline refusal coverage** | Trong `test_counter_offer_service_fail_closed_and_invalidation_security`, Phase B3 chạy trên proposal đã bị Phase B2 invalidate sẵn các deadline-extension options. | Tách Phase B3 thành `test_explicit_deadline_refusal_independently_invalidates_extension_options` trên fresh proposal từ `_setup_real_conflict_proposal()`, xác nhận pre-state có option chưa invalidate và post-state `CLARIFICATION_NEEDED`, `allow_deadline_extension=False`, invalidate đúng option, `0` rollout, booking/consent/revision bất biến. | N/A (restored independent coverage) | `2 passed` (focused `-k "fail_closed_and_invalidation or deadline_refusal"`) | **PASS** |
| **T4 (P2) — S9 Guard test precondition** | `test_guard_enforces_s9_product_limits` đặt 5 cổng DC ở `50 kW` (`250 / 0.95 = 263.16 > 260 kW`), vi phạm giới hạn lưới ngay trước khi áp lệnh. | Đặt pre-state hợp lệ: 5 cổng DC ở `40 kW` (`200 kW` output, `210.53 kW <= 260 kW`), cổng `DC-03-2` ở `0 kW`, AC `IDLE`; positive control `+10 kW` (`210 kW` output) PASS không vi phạm, negative control `+55 kW` (`255 / 0.95 > 260 kW`) bị từ chối duy nhất với `GuardRule.TOTAL_POWER`. | N/A (fixed invalid pre-state) | `4 passed` (`test_physical.py`) | **PASS** |
| **T5 (P2) — Explicit eval test entrypoint** | `eval/tests/` (`26` tests) không có entrypoint tường minh trong `Makefile` và cần môi trường biệt lập hoàn toàn khi không đi qua `tests/__init__.py`. | Thêm `.PHONY` & target `eval-test` trong `Makefile` dùng `$(PYTHON)`, `mktemp -d` + `trap` cleanup, `APP_ENV=test`, `OPENAI_API_KEY=""`, `TEST_DATABASE_URL=""`, `DATABASE_URL=sqlite:///$tmp_dir/eval-test.db`; cập nhật ngắn hướng dẫn test trong `README.md`. | N/A (new target) | `make eval-test PYTHON=.local/phase01-backend/bin/python` → `26 passed in 50.42s` | **PASS** |
| **T6.1 — Doc endpoint correction** | Báo cáo G1 §8 nhắc endpoint chưa tồn tại `/api/v1/catalog/stations`. | Sửa về đúng code hiện hành: `catalog.list_station_profiles()` và `/api/v1/station/config`. | N/A (doc fix) | `check_docs.py` PASS (`50` md files, `131` links) | **PASS** |

### 12.2. Danh sách file thay đổi trong G1 v3

- **Production:**
  - `src/simulator/hybrid_station.py` (trích pure helpers `build_station_cabinets`, `build_station_scenario`; `HybridStation` giữ nguyên hành vi)
  - `src/services/hybrid_planner.py` (dùng `Scenario` thật từ `build_station_scenario` và validate `FixedBudgetCoordinator.output_kw` bằng `effective_limits` + `valid_kw`)
  - `src/services/catalog.py` (truyền `station_config=config` vào `validate_planning_config`)
- **Tests:**
  - `tests/test_services/test_product_configuration.py` (T1 RED/GREEN + T2 discovery invariant)
  - `tests/test_services/test_ai1_g3_negotiation_nl.py` (T3 independent deadline refusal test)
  - `tests/test_guard/test_physical.py` (T4 S9 valid pre-state + positive/negative controls)
- **Tooling & Docs:**
  - `Makefile`, `README.md`, `docs/handoff/PRODUCT_FINALIZATION_G1_REPORT.md`, `docs/handoff/HANDOFF.md`
- **Không đổi (`0` byte diff):** `src/optimizer/`, `src/guard/`, `src/simulator/core/`, `eval/evidence/`, `docs/handoff/g0-station-snapshots.json`, `frontend/`.

### 12.3. Kết quả kiểm chứng cuối G1 v3

| Kiểm tra | Kết quả |
|---|---|
| Backend full regression (`APP_ENV=test OPENAI_API_KEY=test-key LANGCHAIN_TRACING_V2=false .local/phase01-backend/bin/python -m pytest tests/ -q --tb=short -p no:cacheprovider`) | **`1102 passed, 1 warning in 204.43s`** (`0` failed, `0` skipped; tăng +12 test regression có mục tiêu từ `1090` ở G1 v2) |
| Simulator standalone (`.local/phase01-simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider`) | **`180 passed in 8.31s`** |
| Eval & tooling suite (`make eval-test PYTHON=.local/phase01-backend/bin/python`) | **`26 passed, 1 warning in 50.42s`** (kết quả T5; không sửa code liên quan sau T5) |
| Ruff lint & format (`src/ tests/ eval/tests/`) | **`All checks passed!`** · **`270 files already formatted`** |
| Docs & OpenAPI (`check_docs.py`, `export_openapi.py --check`, `git diff --check`) | **PASS** (`50` md files, `131` internal links; `frontend/openapi.json` khớp code; `0` whitespace errors) |
| Parity S9 & 4-port | **PASS** (đã xác nhận qua `test_product_configuration.py`, `test_config_parity.py`, `test_hybrid_station.py`, `test_differential.py` trong full backend suite) |
| Frontend | **Reused G1 v2 verified result; no relevant source/contract changes** (`export_openapi.py --check` PASS, không chạm `frontend/` hay API contract) |
| PostgreSQL / Docker CI & Live LLM | **NOT RUN** (host không có PostgreSQL/Docker và không có `OPENAI_API_KEY`; kiểm PostgreSQL trên GitHub CI khi mở PR) |

- **Phạm vi tuân thủ:** Không thực hiện kitchen-sink audit hay refactor ngoài danh sách T1–T6; dừng tại G1 (`HANDOFF_READY`), không bắt đầu G2–G9, không tự commit/push/merge.
- **Đề xuất Verdict G1 v3:** **PASS (READY_FOR_REVIEW — đề nghị Tech Lead đóng nghiệm thu G1).**
