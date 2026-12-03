# ChargePilot — Product Finalization G6-A Report

## A. Implementation status

- **Gate:** Product Finalization **G6-A v2** (Interactive Showcase only)
- **Status:** **`G6_A_READY_FOR_REVIEW`** · **`HANDOFF_READY`**
- **Branch:** `feature/demo-showcase` (local `HEAD`: `bc1bae1` — `Complete G5`; working tree chứa toàn bộ thay đổi chưa commit của G6-A v1 + G6-A v2; không commit, push, merge hay deploy)
- **Accepted G5 Baseline:** [mirror `599050e`](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/599050e9c6bd3b818719bf5d2442dd6554b151ac) (local `bc1bae1`)
- **Prior Independent Review Snapshot:** mirror `098e2a3` (G6-A v1 do Codex thực hiện trước khi hết quota)
- **Takeover & Completion:** Gemini tiếp quản khóa từ Codex (theo phê duyệt của Human sau khi xác nhận Codex không còn chạy) để xử lý đúng bốn hạng mục R1–R4, hoàn tất toàn bộ verification theo thứ tự và bàn giao nghiệm thu độc lập.
- **Lưu ý nghiệm thu:** Báo cáo này **không** tự tuyên bố `G6-A ACCEPTED`; quyết định nghiệm thu thuộc Independent Reviewer và Human Supervisor. Chưa bắt đầu **G6-B** hay **G6-C**.

---

## B. Existing Codex implementation preserved

Toàn bộ triển khai G6-A v1 đã được reviewer kiểm tra trên snapshot `098e2a3` được bảo toàn nguyên trạng (không reset, revert hay ghi đè):

1. **SQLite-only persistence & CI simplification:** loại nhánh PostgreSQL khỏi `src/db/{__init__,session,tables,types}.py`, `src/services/repository.py`, `migrations/env.py`, `requirements.txt`, `docker-compose.yml`, `render.yaml`, `render.test.yaml`, `.github/workflows/ci.yml` (loại job `backend-postgres`), `src/simulator/requirements.txt`; giữ nguyên SQLite WAL, foreign keys, partial unique index, idempotency và lịch sử revision AI-1/AI-4.
2. **Local Showcase Persona Auth (loopback-gated):** thêm `config/demo_personas.yaml`, `local_demo_personas_enabled()` trong `src/config.py`, `GET /api/v1/demo/personas` & `POST /api/v1/demo/session` trong `src/api/demo.py`, `auth.start_demo_session()` trong `src/services/auth.py`, và cập nhật frontend `RoleLoginForm.tsx` / `sessionStore.ts` + OpenAPI/TS (`frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`) cùng các test tương ứng. Vẫn giữ nguyên JWT role/ownership enforcement và `/api/v1/auth/login`.
3. **Retire Forecast & Legacy Replay/Experiment modes:** xoá `src/forecast/**`, `tests/test_forecast/**`, `src/services/demo_scenario.py`, `scripts/export_demo_traces.py`, `config/demo/s9.yaml`, `frontend/public/demo/traces/*.battle.json.gz`, `tests/test_api/test_demo_replay_api.py`; loại tham số `forecaster`/`departure_forecast` khỏi `src/services/runtime.py`, `src/services/control_loop.py`, `src/models/planning.py`, và dọn endpoint Replay/Experiment đã retire trong `src/api/{demo,simulation}.py`.
4. **Baseline artifact G5:** giữ nguyên tệp `eval/evidence/g6-a-showcase/g5-baseline.json` (SHA-256 `8feb12b6725c4e2ba1ec64674c74ab1ac980411ff26ae66dc66f3291170d954d`, 0 byte thay đổi) cùng harness `scripts/measure_showcase.py`.

### A1. Audit inventory (preserved from Codex G6-A v1)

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

#### Tests inventory

| Nhóm | Quyết định | Bảo vệ |
|---|---|---|
| `tests/test_forecast/` | RETIRE | Kiểm stubs và feature fields chỉ có trong module Forecast bị loại. |
| `tests/test_refactor/`, `tests/test_architecture.py` | KEEP / CHANGE hẹp | Registry, runtime/backend boundaries và bất biến Guard/simulator. Cập nhật ca HTTP cũ khi nghiệp vụ chuyển sang đường chạy còn dùng. |
| `tests/test_eval_baseline.py`, `tests/test_dependency_constraints.py` | KEEP | Checksum, provenance, luồng benchmark API và profile dependency. |
| AI-1/AI-4 Gate tests, `src/simulator/tests/`, frontend regressions | KEEP | Workflow, role isolation, R1–R13, trace, vật lý, chiến lược và golden outputs. |
| `eval/tests/` và thử nghiệm nghiên cứu | KEEP / REVIEW G6-C | Công cụ tái lập, baseline và anti-leakage. Suite nghiên cứu đầy đủ để lượt sau. |
| Test PostgreSQL hoặc Replay thuần | RETIRE | Giữ ca SQLite transaction, migration, booking concurrency, clock, Battle, WS và động lực negotiation đang bảo vệ sản phẩm. |

#### Tài liệu, checklist BTC và evidence

- **Hiện hành:** README, sơ đồ kiến trúc, hướng dẫn cấu hình, API sinh tự động và checklist vận hành. G6-A cập nhật trực tiếp các hướng dẫn khởi động Showcase cục bộ, persona và biến môi trường liên quan (rewrite toàn bộ tài liệu thuộc G6-C).
- **Lịch sử:** hồ sơ ADR/refactor, MVP, Gate AI-1/AI-4 và evidence các ngày benchmark. Chúng giải thích quyết định tại thời điểm đo.
- **Checklist BTC:** source, README và sơ đồ có sẵn. AI logs, Live URL, video và pitch deck cần đối chiếu trạng thái công bố ở lượt nghiệm thu. Journal, Worklog và evaluation có mẫu hoặc dữ liệu lịch sử. Báo cáo này chỉ ghi số đo và việc thực sự làm. [Checklist BTC](../guide/deliverables/checklist.md)
- **Evidence bắt buộc giữ:** `/simulation/benchmark` đọc `eval/evidence/2026-11-24-unified-core-frozen-baseline/{benchmark,manifest}.json`. Test checksum dùng cả phase3 baseline, raw phase3, final baseline và bản frozen. Raw artifacts simulator/optimizer/AI và archive còn giá trị truy vết, giữ nguyên trong G6-A.

#### Dependency, CI và deployment

| Nhóm | Nhận định và hành động |
|---|---|
| `requirements.txt`, `scripts/dependencies.py` | Một manifest pin chung với profile backend/runtime/simulator. PostgreSQL driver không còn root runtime. Giữ EV2Gym `--no-deps` và các upstream exception được kiểm bằng installer. |
| `frontend/package.json`, `package-lock.json` | Next, React, Three, React Query và OpenAPI/Vitest còn dùng. G6-A giữ phiên bản và lock. |
| `.github/workflows/ci.yml` | Job `backend-postgres` và dependency của deploy hết phạm vi. Giữ backend, simulator tối thiểu, frontend, docs/schema và Docker smoke. Audit các bước eval/template ở G6-C. |
| Dockerfile, Compose, `render*.yaml` | Dockerfile cài profile runtime. Compose Postgres và hướng dẫn biến kết nối Neon hết phạm vi. SQLite trên đĩa tạm của hosting cần persistence/access boundary trước một lượt deploy mới. |

---

## C. Remediation matrix R1–R4

| ID | Vấn đề ghi nhận từ review `098e2a3` | Xử lý đã thực hiện (G6-A v2) | Tệp thay đổi bởi Gemini | Kiểm chứng trực tiếp |
|---|---|---|---|---|
| **R1** | 2 test lỗi thời trong `test_repository_booking_errors.py` (`test_unique_violation_detected_by_sqlstate_not_message_text`, `test_sqlite_unique_violation_is_detected_when_no_sqlstate`) dùng giả lập PostgreSQL SQLSTATE và `sqlite3.IntegrityError` khởi tạo từ chuỗi không có `sqlite_errorcode`. | Xoá các test case và lớp giả PostgreSQL (`_PgError`); giữ nguyên production `src/services/repository.py` (không sửa logic, không khôi phục message parsing); bổ sung kiểm tra `not repository.is_unique_violation(exc.value)` ở ca foreign key thật trên `clean_db` và thay bằng `test_is_unique_violation_uses_real_sqlite_constraint_error_codes` kích hoạt lỗi `UNIQUE`, `PRIMARY KEY`, và `FOREIGN KEY` thật từ SQLite (`PRAGMA foreign_keys = ON`, cột `unique_parent_id`). | `tests/test_services/test_repository_booking_errors.py` | **PASS** — `3 passed in 0.33s` (và nằm trong full backend `1108 passed`). |
| **R2** | 4/6 test thất bại trong `eval/tests/test_ai1_g4_evaluation.py` do `eval/ai1/run_g4_eval.py:507` vẫn truyền `forecaster=None` vào `StationRuntime.__init__()` đã retire tham số này. | Loại bỏ `forecaster=None` tại `eval/ai1/run_g4_eval.py`. Quét hẹp các caller hoạt động trong `eval/` và `scripts/` (loại trừ `evidence/` và `results/`): không còn caller nào truyền `forecaster`, `departure_forecast`, `src.forecast`, `demo_scenario`, `export_demo_traces`, `/demo/replay` hay `/demo/login`. Không đụng thuật toán benchmark hay evidence cũ. | `eval/ai1/run_g4_eval.py` | **PASS** — `6 passed in 31.57s` (`.simulator`) và đạt trong §8.1 (`98 passed` trên `.local/phase01-backend`). |
| **R3** | Tài liệu khởi động Showcase cục bộ chạy Uvicorn `--host 127.0.0.1` nhưng thiếu `APP_HOST=127.0.0.1` (mặc định `0.0.0.0` làm tắt persona API -> 404), vẫn yêu cầu seed email/mật khẩu `SEED_USERS_JSON`, trỏ URL cũ `/demo` và còn dẫn `config/demo/s9.yaml` đã xoá. | Đồng bộ trực tiếp 4 tài liệu vận hành/env với cấu hình đã kiểm chứng (`APP_ENV=development`, `CHARGEPILOT_DEMO_ENABLED=1`, `APP_HOST=127.0.0.1`, `CORS_ORIGINS=http://localhost:3000`, Uvicorn `--host 127.0.0.1 --port 8000 --workers 1`, `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000`, `NEXT_PUBLIC_WS_URL=ws://127.0.0.1:8000`). Ghi rõ luồng chọn persona Resident/Operator từ `config/demo_personas.yaml` không cần nhập email/mật khẩu, vẫn dùng JWT role/ownership enforcement và SQLite run DB, vẫn giữ `/api/v1/auth/login`, không nới security boundary và nêu rõ **Public Showcase deployment chưa được nghiệm thu**. Thay liên kết `config/demo/s9.yaml` đã xoá bằng `config/demo_personas.yaml`. | `config/README.md`, `README.md`, `.env.example`, `frontend/.env.example` | **PASS** — `scripts/check_docs.py` (`50 md files, 131 internal links`) và smoke persona end-to-end với `APP_HOST=127.0.0.1` + `Origin: http://localhost:3000` đạt. |
| **R4** | Chưa tổng hợp số liệu baseline G5 từ `eval/evidence/g6-a-showcase/g5-baseline.json` vào báo cáo; harness `scripts/measure_showcase.py` mặc định gán `--reference` về mirror G5 `599050e...` và chỉ chạy `/api/v1/auth/login` (`credential_login`), chưa hỗ trợ persona session cho G6-B. | Bảo toàn nguyên bản `g5-baseline.json` (không chạy lại, không ghi đè). Tổng hợp đầy đủ toàn bộ chỉ số & cảnh báo vào mục §D. Cập nhật hẹp `scripts/measure_showcase.py`: bắt buộc truyền `--reference` (bỏ mặc định G5), thêm `--auth-mode {persona,credential}` (mặc định `persona`), tách riêng metric `persona_list` / `persona_session` khỏi `credential_login`, đặt tường minh `CORS_ORIGINS=http://localhost:3000`, giữ nguyên điều kiện đo của mọi common metric. | `scripts/measure_showcase.py`, `docs/handoff/PRODUCT_FINALIZATION_G6_REPORT.md` | **PASS** — smoke `--auth-mode persona --reference g6-a-v2-smoke` ra tệp tạm `/tmp/g6a-persona-smoke.json` (exit 0, `persona_list` p50 `2.03 ms`, `persona_session` p50 `2.91 ms`, không ghi `credential_login`) và thiếu `--reference` báo lỗi argparse như mong đợi. |

---

## D. Baseline measurement summary (G5 — untouched)

Nguồn duy nhất: `eval/evidence/g6-a-showcase/g5-baseline.json` (SHA-256: `8feb12b6725c4e2ba1ec64674c74ab1ac980411ff26ae66dc66f3291170d954d`, không chạy lại và không chỉnh sửa ở G6-A v2).

### D.1 Environment & Provenance

| Trường | Giá trị từ `g5-baseline.json` |
|---|---|
| Reference (mirror G5) | `599050e9c6bd3b818719bf5d2442dd6554b151ac` |
| Local `HEAD` | `bc1bae14bd1a80bc818d234ee42d9c1a37872129` |
| `tracked_diff_sha256` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty diff — cây sạch tại G5) |
| Python & OS | Python `3.12.3` (`[GCC 13.3.0]`), `Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.39`, `16` logical CPUs |
| Key packages | `sqlalchemy 2.1.9`, `fastapi 0.141.1`, `numpy 2.5.5`, `scipy 1.18.1`, `ev2gym 2.0.0`, `langgraph 1.2.25` |
| Runtime config | Transport: `in-process ASGI` · DB: `fresh SQLite per lifespan, WAL` · Event loop: `uvloop` · `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1` |
| Workload profile | Station profile: `hybrid_9port` · Interactive scenario: `typical_day` (`seed=42`, `station_now=2026-12-03T12:00:05.587679+07:00`) · Live policy: `M3a` |
| Battle workload | Scenario: `hybrid_evening` · `seed=42` · Policies: `B0` vs `M3a` · Horizon: `1440 min` (`step=1 min`, `0` planned/applied/skipped incidents) · `workingTreeDirty=false` · `experimentFingerprint=895298a1...` |
| Battle internal KPIs | Left (`B0`): `replanP95Seconds=0.0037 s`, `appliedConstraintViolations=0` · Right (`M3a`): `replanP95Seconds=0.0164 s`, `appliedConstraintViolations=0` |

### D.2 Latency, Throughput & Resource Metrics

| Nhóm | Metric | `n` | `p50 (ms)` | `p95 (ms)` | Ghi chú / SQL statements |
|---|---|---:|---:|---:|---|
| **Cold startup** | `cold_app_import` | 1 | 2013.98 | `null` | 1 lần import app |
| **Cold startup** | `fresh_alembic` | 3 | 252.16 | `null` | Samples: `337.97 / 252.16 / 228.93 ms` |
| **Cold startup** | `lifespan_plus_ready` | 3 | 122.39 | `null` | Samples: `286.77 / 122.39 / 120.43 ms` |
| **G5 Auth / Clock** | `credential_login` | 2 | 42.89 | `null` | G5 `/api/v1/auth/login` (`1` SQL/req, DB wall `0.0373 ms`); **không** so trực tiếp với `persona_session` |
| **G5 Auth / Clock** | `hold_acquire` | 1 | 2.72 | `null` | `1` SQL/req |
| **Station & Resident API** | `ready` | 20 | 1.56 | 1.95 | `1` SQL/req (DB wall p50 `0.012 ms`) |
| **Station & Resident API** | `station` (`GET /operator/station`) | 20 | 2.69 | 3.56 | `2` SQL/req (DB wall p50 `0.064 ms`) |
| **Station & Resident API** | `resident_session` | 20 | 2.28 | 3.15 | `2` SQL/req |
| **Station & Resident API** | `resident_notifications` | 20 | 2.25 | 2.72 | `2` SQL/req |
| **Station & Resident API** | `resident_profile` | 20 | 2.17 | 2.92 | `2` SQL/req |
| **WebSocket (in-process)** | `ws_authenticated_snapshot` | 5 | 1.66 | 2.01 | 5 lần sau 2 warmup |
| **WebSocket (in-process)** | `ws_broadcast_snapshot` | 5 | 0.05 | 0.12 | 5 lần sau 2 warmup |
| **Booking lifecycle** | `quote` | 8 | 32.60 | 35.71 | `3` SQL/req (DB wall p50 `0.099 ms`) |
| **Booking lifecycle** | `confirm` | 8 | 106.23 | 116.57 | `37` SQL/req (DB wall p50 `1.366 ms`) |
| **Booking lifecycle** | `cancel` | 8 | 45.06 | 46.97 | `21` SQL/req (DB wall p50 `0.762 ms`) |
| **Replanning & Simulator** | `replan_book_cancel` | 16 | 47.52 | 68.13 | Ghi nhận từ `rt.recorder.replan_durations_s` (8 confirm + 8 cancel) |
| **Replanning & Simulator** | `simulator_step_1min` | 60 | 0.0303 | 0.0425 | Thông lượng fork: **`22,513.07` sim-min/s** |
| **Battle & Concurrency** | `station_during_battle` | 41 | 24.21 | 44.34 | `GET /operator/station` ở 5 Hz khi chạy Battle (`2` SQL/req, DB wall p50 `6.25 ms`, p95 `13.36 ms`, max sample `75.79 ms`) |
| **Battle & Concurrency** | `battle_wall` | 2 | 4598.39 | `null` | Samples: `4564.19 / 4632.60 ms` (1 warmup + 2 measured) |
| **Mock LLM** | `resident_chat_mock` | 5 | 5.78 | 7.51 | `remote_calls=0`, `tool_trace_counts=[0, 0, 0, 0, 0]`, `1` SQL/req |

- **CPU & Memory (toàn bộ phiên đo baseline):** `process_cpu_seconds = 18.16 s`, `elapsed_seconds = 18.18 s`, `peak_rss_kib_linux = 397,480 KiB` (~388.2 MiB).

### D.3 Measurement Caveats & G6-B Harness Readiness

1. **In-process ASGI, không phải network/browser E2E:** toàn bộ độ trễ đo qua `httpx.ASGITransport` trong cùng tiến trình — không bao gồm TCP/TLS, reverse proxy, Next.js SSR/CSR, hay render 3D trên trình duyệt.
2. **Mock LLM, không phải hiệu năng provider thật:** `LLM_PROVIDER=mock` với `remote_calls=0` và `tool_trace_counts=[0,0,0,0,0]`, hoàn toàn không phản ánh độ trễ mạng hay suy luận của OpenAI / Gemini / Ollama thật.
3. **Cỡ mẫu nhỏ ở nhiều metric:** `cold_app_import` (`n=1`), `hold_acquire` (`n=1`), `credential_login` (`n=2`), `battle_wall` (`n=2`), `fresh_alembic` (`n=3`), `lifespan_plus_ready` (`n=3`), `ws_*` và `resident_chat_mock` (`n=5`) — `p95` là `null` khi `n < 5`.
4. **Không kết luận production SLA:** đây là mốc đối chứng nội bộ cho tối ưu G6-B trên một máy WSL2, không phải cam kết SLA môi trường sản xuất.
5. **Sẵn sàng harness cho G6-B:** `scripts/measure_showcase.py` nay bắt buộc `--reference` (không mặc định gán nhãn G5) và hỗ trợ `--auth-mode persona|credential` (tách riêng `persona_list`/`persona_session` khỏi `credential_login`, giữ điều kiện đo tương đương cho toàn bộ common metrics). Smoke persona trên tệp tạm `/tmp/g6a-persona-smoke.json` (đã xoá sau khi kiểm tra) xác nhận luồng candidate hoạt động trơn tru; smoke này **không** phải kết quả nghiệm thu G6-B.

---

## E. Actual verification results

Chạy theo đúng thứ tự §8 trên các môi trường Python hiện có do `scripts/dependencies.py` tạo (`.local/phase01-backend`, `.local/phase01-simulator`, không tạo venv mới):

| Bước | Lệnh thực thi | Kết quả | Thời lượng / Ghi chú |
|---|---|---|---|
| **8.1 Targeted regression** | `.local/phase01-backend/bin/python -m pytest tests/test_services/test_repository_booking_errors.py eval/tests/test_ai1_g4_evaluation.py tests/test_api/test_demo_capability.py tests/test_api/test_demo_e2e_isolated.py tests/test_api/test_hotfix_demo.py tests/test_db/test_migrations.py tests/test_services/test_repository.py tests/test_services/test_ai1_g2_lifecycle.py -q --tb=short` | **PASS** — `98 passed, 0 failed` | `83.64s` (gồm R1 `3/3`, R2 `6/6`, persona/auth, SQLite migrations/repository/AI-1 G2) |
| **8.2 Ruff lint** | `.local/phase01-backend/bin/ruff check src/ tests/ eval/ai1/run_g4_eval.py scripts/measure_showcase.py` | **PASS** — `All checks passed!` | `0` errors |
| **8.2 Ruff format** | `.local/phase01-backend/bin/ruff format --check src/ tests/ eval/ai1/run_g4_eval.py scripts/measure_showcase.py` | **PASS** — `265 files already formatted` | `0` unformatted |
| **8.2 Full backend** | `.local/phase01-backend/bin/python -m pytest tests/ -q --tb=short` | **PASS** — `1108 passed, 0 failed, 0 skipped` | `192.48s` (giảm 2 test PostgreSQL/fake đã retire ở R1 so với 1110 trước đó) |
| **8.3 Minimal simulator** | `.local/phase01-simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider` | **PASS** — `180 passed, 0 failed` | `7.91s` |
| **8.4 Frontend lint** | `cd frontend && npm run lint` | **PASS** — `0` errors / `0` warnings | ESLint sạch |
| **8.4 Frontend typecheck** | `cd frontend && npm run typecheck` | **PASS** — `next typegen && tsc --noEmit` | `0` TS errors |
| **8.4 Frontend Vitest** | `cd frontend && npm run test` | **PASS** — `22 files passed, 107 passed` | `6.45s` |
| **8.4 Frontend build** | `cd frontend && npm run build` | **PASS** — Next.js `16.4.6` **default Turbopack**, `18/18` routes | Compiled `1695ms`, TS `6.2s` |
| **8.5 OpenAPI check** | `.local/phase01-backend/bin/python scripts/export_openapi.py --check` | **PASS** — `frontend/openapi.json` khớp code | `0` drift |
| **8.5 Generated API types** | `cd frontend && npm run gen:api` | **PASS** — `schema.d.ts` bất biến (`sha256: 28c0458b...`) | `0` unintended diff |
| **8.5 Docs check** | `.local/phase01-backend/bin/python scripts/check_docs.py` | **PASS** — `50 md files, 131 internal links` | Chạy lại lần cuối sau khi cập nhật báo cáo & HANDOFF |
| **8.5 Diff hygiene** | `git diff --check` | **PASS** — exit 0, không lỗi whitespace | Chạy lại lần cuối sau khi cập nhật báo cáo & HANDOFF |
| **R4 Harness smoke** | `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .local/phase01-backend/bin/python -m scripts.measure_showcase --out /tmp/g6a-persona-smoke.json --reference g6-a-v2-smoke --auth-mode persona` | **PASS** — exit 0 (`persona_list` p50 `2.03 ms`, `persona_session` p50 `2.91 ms`, không ghi `credential_login`) | Smoke kiểm tra harness (tệp tạm `/tmp` đã xoá); **không** phải G6-B acceptance |

- **Không chạy (ngoài phạm vi G6-A / môi trường cục bộ):** Browser E2E, live LLM provider thật, historical full research benchmarks, public cloud deployment.

---

## F. Files changed

### F.1 Gemini G6-A v2 delta (9 tệp)

- **R1:** `tests/test_services/test_repository_booking_errors.py`
- **R2:** `eval/ai1/run_g4_eval.py`
- **R3:** `config/README.md`, `README.md`, `.env.example`, `frontend/.env.example`
- **R4:** `scripts/measure_showcase.py`
- **Report & Checkpoint:** `docs/handoff/PRODUCT_FINALIZATION_G6_REPORT.md`, `docs/handoff/HANDOFF.md`

### F.2 Preserved Codex G6-A v1 working tree (62 tracked + 4 untracked lúc tiếp quản)

- **Modified (48 tracked từ Codex; trong đó `.env.example` và `docs/handoff/HANDOFF.md` được Gemini cập nhật thêm trong F.1):** `.env.example`, `.github/workflows/ci.yml`, `docker-compose.yml`, `docs/handoff/HANDOFF.md`, `frontend/openapi.json`, `frontend/src/components/interactive/RoleLoginForm.tsx`, `frontend/src/lib/api/schema.d.ts`, `frontend/src/lib/interactive/sessionStore.ts`, `frontend/src/test/demo-page-ui.test.tsx`, `frontend/src/test/demo-role-auth-isolation.test.tsx`, `migrations/env.py`, `render.test.yaml`, `render.yaml`, `requirements.txt`, `src/api/demo.py`, `src/api/simulation.py`, `src/config.py`, `src/db/{__init__,session,tables,types}.py`, `src/main.py`, `src/models/{api,planning}.py`, `src/services/{auth,catalog,control_loop,demo_trace_service,repository,runtime}.py`, `tests/__init__.py`, `tests/test_api/{test_contract,test_demo_capability,test_demo_e2e_isolated,test_errors,test_flows,test_hotfix_demo,test_routes}.py`, `tests/test_architecture.py`, `tests/test_db/test_migrations.py`, `tests/test_optimizer/test_optimizer_contracts.py`, `tests/test_refactor/test_policy_registry.py`, `tests/test_services/{test_ai1_g2_lifecycle,test_demo_trace_service,test_repository,test_strict_incidents}.py`.
- **Deleted (14 tracked từ Codex):** `config/demo/s9.yaml`, `frontend/public/demo/traces/hybrid_evening.battle.json.gz`, `frontend/public/demo/traces/hybrid_power_drop.battle.json.gz`, `scripts/export_demo_traces.py`, `src/forecast/{__init__.py,artifacts/README.md,datasets.py,evaluate.py,features.py,predict.py,train.py}`, `src/services/demo_scenario.py`, `src/simulator/requirements.txt`, `tests/test_api/test_demo_replay_api.py`, `tests/test_forecast/{__init__.py,test_forecast_contracts.py}`.
- **Untracked (4 mục tạo ở G6-A):** `config/demo_personas.yaml`, `docs/handoff/PRODUCT_FINALIZATION_G6_REPORT.md`, `eval/evidence/g6-a-showcase/g5-baseline.json`, `scripts/measure_showcase.py`.

---

## G. Scope verification

- `git status --short` / `git diff --stat`: tổng cộng **67 tệp tracked thay đổi/xoá** + **4 mục untracked** (tăng đúng 5 tệp tracked mới từ Gemini so với 62 tệp lúc tiếp quản: `README.md`, `config/README.md`, `eval/ai1/run_g4_eval.py`, `frontend/.env.example`, `tests/test_services/test_repository_booking_errors.py`; cộng cập nhật bổ sung trên `.env.example`, `scripts/measure_showcase.py`, `PRODUCT_FINALIZATION_G6_REPORT.md`, `HANDOFF.md`).
- **0 byte thay đổi bởi Gemini** trên: `src/**`, `frontend/src/**`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `migrations/**`, `.github/**`, `requirements.txt`, `eval/evidence/**`.
- **0 byte thay đổi toàn đợt G6-A** trên các vùng đóng băng: `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `eval/evidence/2026-11-24-unified-core-frozen-baseline/**`.
- Không thêm dependency mới, không khôi phục PostgreSQL/Forecast/Replay/Normal Operation, không bắt đầu G6-B hay G6-C, không commit/push/merge/deploy.

---

## H. Remaining limitations

1. **Public Showcase deployment chưa được nghiệm thu:** persona API hiện khoá chặt trong loopback (`APP_ENV != production`, `CHARGEPILOT_DEMO_ENABLED=1`, `APP_HOST` loopback, không có proxy header, `Origin` loopback khớp `CORS_ORIGINS`). Cần quyết định triển khai riêng cho môi trường công khai và persistence SQLite (không mở lại Normal Operation và không mở truy cập công khai không xác thực).
2. **Baseline G5 có giới hạn đo cục bộ:** đo in-process ASGI với Mock LLM và cỡ mẫu nhỏ ở một số chỉ số (§D.3); không đại diện cho network/browser E2E hay production SLA.
3. **Tài liệu dài hạn & dọn dẹp diện rộng:** đợt G6-A chỉ đồng bộ các mục vận hành trực tiếp liên quan ở R3; phần rà soát và chuẩn hoá toàn bộ tài liệu / ADR / dev helpers thuộc **G6-C**.
4. **Tối ưu hiệu suất chưa bắt đầu:** mọi công việc tối ưu hoá và đo đối chứng candidate thuộc **G6-B** (chỉ mở sau khi G6-A được nghiệm thu).
5. **Kiểm thử ngoài môi trường offline:** Browser E2E và live LLM provider chưa chạy trong phạm vi G6-A.

---

## I. Next gate

1. **Independent Reviewer (Tech Lead) & Human Supervisor** kiểm tra độc lập snapshot G6-A v2 trên working tree `feature/demo-showcase` (`bc1bae1` + diff G6-A) để xác nhận R1–R4 và toàn bộ cổng kiểm chứng, sau đó ra quyết định nghiệm thu **G6-A**.
2. Chỉ sau khi **G6-A** được nghiệm thu và có chỉ thị phê duyệt riêng mới mở **G6-B** (Performance & Responsiveness Optimization — sử dụng `scripts/measure_showcase.py --reference <candidate-ref> --auth-mode persona` đối chiếu trên cùng common metrics với `eval/evidence/g6-a-showcase/g5-baseline.json`) và tiếp theo là **G6-C**.

### Checkpoint sau nghiệm thu

Human đã nghiệm thu G6-A v2 tại mirror `2dff9d322cb8e3ab90a0b60d9828a398c5f4a9f2` và giao Codex thực hiện G6-B. Theo dõi baseline, đối chứng hiệu suất và bàn giao tại [báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md).
