# ChargePilot — Product Finalization G6-A

**Đang triển khai.** Baseline đã nghiệm thu là G5 v4 trên [mirror `599050e`](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/599050e9c6bd3b818719bf5d2442dd6554b151ac). Nhánh triển khai `feature/demo-showcase`. G6-B và G6-C thuộc các lượt riêng.

## A1. Audit inventory

| Thành phần | Sử dụng tại G5 | Quyết định G6-A | Tham chiếu và lý do |
|---|---|---|---|
| Startup và Live Runtime | Lifespan dựng một trạm, phục hồi negotiation, nhận DB mới theo run ID, tiến scenario và clock | KEEP | `src/main.py`, `services/{runtime,interactive_scenario,control_loop}.py`. Clock lease, event outbox, scheduled incidents và Live WebSocket đều phục vụ Showcase. |
| Identity và auth | `/demo/login` chuyển sang đăng nhập bằng email/mật khẩu được seed. JWT kiểm user và role tại backend | CHANGE | `api/{demo,auth,deps}.py`, `services/{auth,repository}.py`, frontend `RoleLoginForm` và role store. Chọn persona từ YAML, giữ kiểm tra role, owner và phiên. |
| Persistence | SQLAlchemy và Alembic. Interactive đã dùng một SQLite mới mỗi lượt. Repository còn một số nhánh Postgres | CHANGE | `src/db`, `services/repository.py`, `migrations/`. Giữ giao dịch, foreign keys, partial unique indexes, idempotency và lịch sử revision. |
| Simulator và registry | Kernel dùng chung giữa Live, admission và Battle. Registry chọn policy động | KEEP | `services/{runtime,hybrid_planner,simulation_service}.py`, `src/simulator/core`, `src/optimizer/registry.py`. |
| Battle | Hai runtime riêng, cùng seed/workload, trả trace và KPI. Frontend lấy policy và kịch bản từ catalog | KEEP | `/demo/battle`, `/simulation/{scenarios,policies}`, `battle_service.py`, `demo_trace_service.py`. Trace collector và provenance vẫn cần cho Battle. |
| AI-1 và AI-4 | Negotiation coordinator, đề xuất và quyết định theo resident. AI-4 dùng snapshot/trace và job riêng | KEEP | `services/copilot/`, `api/{resident,copilot}.py`, `llm_chat/`. Các test Gate lịch sử vẫn có ca bảo vệ ownership, Guard, grounding, safe apply, TTL, khóa, cô lập fork và job. |
| Forecast thời điểm rời trạm | `src/forecast` chỉ có stubs. Live đặt `forecaster=None` và `departure_forecast=None` | RETIRE | Settings, field runtime, field planning và test stub thuộc tính năng bị bỏ. Mô hình acceptance công suất và dự báo vật lý của optimizer hiện dùng nên được giữ. |
| Replay và màn Experiment cũ | G5 chỉ dựng Live/Battle. `/demo/replay`, exporter, hai trace public và hero config phục vụ mode cũ. `/simulation/runs` và các API chèn sự cố thủ công chỉ còn hợp đồng màn đã retire | RETIRE | `api/{demo,simulation}.py`, `services/demo_scenario.py`, `scripts/export_demo_traces.py`, `config/demo/s9.yaml`, `frontend/public/demo/traces/`. Giữ runner benchmark, collector, seed/scenario, sự cố YAML và Guard production. |
| Dashboard Normal và dev/eval helpers | Các route cũ trên frontend chuyển về Showcase. Một số helper còn caller trong test hoặc eval | REVIEW | Redirect giữ tương thích URL. `charging_demo` còn được eval gọi theo cờ riêng. Dọn helper và các API dashboard ngoài Replay/Experiment thuộc G6-C sau khi truy vết. |

### Tests

| Nhóm | Quyết định | Bảo vệ |
|---|---|---|
| `tests/test_forecast/` | RETIRE | Kiểm stubs và feature fields chỉ có trong module Forecast bị loại. |
| `tests/test_refactor/`, `tests/test_architecture.py` | KEEP / CHANGE hẹp | Registry, runtime/backend boundaries và bất biến Guard/simulator. Cập nhật ca HTTP cũ khi nghiệp vụ chuyển sang đường chạy còn dùng. |
| `tests/test_eval_baseline.py`, `tests/test_dependency_constraints.py` | KEEP | Checksum, provenance, luồng benchmark API và profile dependency. |
| AI-1/AI-4 Gate tests, `src/simulator/tests/`, frontend regressions | KEEP | Workflow, role isolation, R1–R13, trace, vật lý, chiến lược và golden outputs. |
| `eval/tests/` và thử nghiệm nghiên cứu | KEEP / REVIEW G6-C | Công cụ tái lập, baseline và anti-leakage. Suite nghiên cứu đầy đủ để lượt sau. |
| Test PostgreSQL hoặc Replay thuần | RETIRE | Giữ ca SQLite transaction, migration, booking concurrency, clock, Battle, WS và động lực negotiation đang bảo vệ sản phẩm. |

### Tài liệu, checklist BTC và evidence

- **Hiện hành:** README, sơ đồ kiến trúc, hướng dẫn cấu hình, API sinh tự động và checklist vận hành. G6-A cập nhật các chỗ mô tả sai runtime, auth hoặc SQLite.
- **Lịch sử:** hồ sơ ADR/refactor, MVP, Gate AI-1/AI-4 và evidence các ngày benchmark. Chúng giải thích quyết định tại thời điểm đo.
- **Checklist BTC:** source, README và sơ đồ có sẵn. AI logs, Live URL, video và pitch deck cần đối chiếu trạng thái công bố ở lượt nghiệm thu. Journal, Worklog và evaluation có mẫu hoặc dữ liệu lịch sử. Báo cáo này chỉ ghi số đo và việc thực sự làm. [Checklist BTC](../guide/deliverables/checklist.md)
- **Evidence bắt buộc giữ:** `/simulation/benchmark` đọc `eval/evidence/2026-11-24-unified-core-frozen-baseline/{benchmark,manifest}.json`. Test checksum dùng cả phase3 baseline, raw phase3, final baseline và bản frozen. Các màn cũ không còn đọc static Replay bundle. Raw artifacts simulator/optimizer/AI và archive còn giá trị truy vết, giữ nguyên trong G6-A.

### Dependency, CI và deployment

| Nhóm | Nhận định và hành động |
|---|---|
| `requirements.txt`, `scripts/dependencies.py` | Một manifest pin chung với profile backend/runtime/simulator. PostgreSQL driver không còn root runtime. Giữ EV2Gym `--no-deps` và các upstream exception được kiểm bằng installer. |
| `frontend/package.json`, `package-lock.json` | Next, React, Three, React Query và OpenAPI/Vitest còn dùng. G6-A giữ phiên bản và lock. |
| `.github/workflows/ci.yml` | Job `backend-postgres` và dependency của deploy hết phạm vi. Giữ backend, simulator tối thiểu, frontend, docs/schema và Docker smoke. Audit các bước eval/template ở G6-C. |
| Dockerfile, Compose, `render*.yaml` | Dockerfile cài profile runtime. Compose Postgres và hướng dẫn biến kết nối Neon hết phạm vi. SQLite trên đĩa tạm của hosting cần persistence/access boundary trước một lượt deploy mới. |
