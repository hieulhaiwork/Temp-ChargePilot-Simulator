# ARCHITECTURE.md — Kiến trúc hệ thống ChargePilot (Interactive Showcase)

> Mô tả kiến trúc thực tế của nhánh `feature/demo-showcase` theo source code hiện hành (`src/` và `frontend/src/`).
> Khi tài liệu khác mâu thuẫn với code, **code luôn là nguồn sự thật**.
> Sơ đồ trực quan ở [`docs/architecture_diagram.md`](docs/architecture_diagram.md); chỉ mục toàn bộ tài liệu ở [`docs/README.md`](docs/README.md).

---

## 1. Tổng quan kiến trúc & Ranh giới sản phẩm

ChargePilot Interactive Showcase chạy theo mô hình **một Primary Live Runtime trong một tiến trình backend duy nhất (`--workers 1`)** kết hợp ứng dụng web thống nhất tại route `/`:

- **Frontend (`frontend/`):** Next.js 16 (App Router + Turbopack, TypeScript, React, Three.js). Toàn bộ trải nghiệm sản phẩm nằm ở `frontend/src/components/interactive/InteractiveShowcase.tsx` (render tại `frontend/src/app/page.tsx`). Các route cũ (`/demo`, `/login`, `/resident/*`, `/operator/*`) chỉ còn lightweight `redirect("/")` để giữ deep link.
- **Backend (`src/`):** FastAPI (`src/main.py`) phục vụ REST `/api/v1/*` và WebSocket `/api/v1/ws/{resident,operator}`. Toàn bộ trạng thái trạm Live, `SimulationClock` (kèm hold leases), event bus và checkpoint LangGraph nằm trong RAM tiến trình.
- **Persistence (`src/db/`, `migrations/`):** PostgreSQL + SQLAlchemy 2 + Alembic head 0011. Tài khoản và xe sở hữu bền qua các run. Dữ liệu vận hành có run scope. Advisory lock và owner fence giới hạn một runtime active. Xe và biểu giá tuần được ghim từ catalog đã provision.
- **Unified Core (`src/simulator/core/`, `src/optimizer/`, `src/guard/physical/`):** Một kernel duy nhất `StationKernel` (`src/simulator/core/kernel.py`) dùng chung cho cả backend Live (`HybridStation`) lẫn CLI nghiên cứu độc lập (`HybridSimulator`).
- **Battle Mode (`src/services/battle_service.py`):** Operator chạy hai simulator trong RAM với cùng đầu vào đã ghim (`POST /api/v1/demo/battle`). Battle có giới hạn đồng thời và tách khỏi kho dữ liệu vận hành, WebSocket Live, đồng hồ Live và AI.

---

## 2. Cấu trúc thư mục hiện hành

```text
src/
  main.py            # FastAPI app, lifespan (claim run, ghim catalog, control loop, AI-1 coordinator)
  config.py          # Pydantic Settings (PostgreSQL, loopback gate, negotiation profile, LLM provider)
  models/            # Hợp đồng dữ liệu Pydantic + hợp đồng core thuần stdlib (ADR-019)
  api/               # REST & WS routers: auth, catalog, resident, operations, simulation, demo, copilot, routes (/chat), ws
  services/          # Tầng ứng dụng: runtime, simulation_clock, control_loop, charging_service, admission,
                     #   hybrid_planner, station_service, simulation_service, battle_service, demo_trace_service,
                     #   auth, repository, catalog, energy, event_bus, realtime, decision_trace, llm, copilot/
  llm_chat/          # Trụ 1 (chat cư dân): graph.py, state.py, schemas.py, guardrails.py, prompts.py, nodes/, tools/
  optimizer/         # Trụ 2: dispatch/, zones/ (AC/DC LP), coordination/, registry.py (B0/M2b/M3a/M3b đóng băng)
  guard/             # Trụ 3: rules.py (7 luật), checker.py, approval.py, emergency.py, dispatcher.py (chokepoint),
                     #   physical/{validator.py, adapter.py}
  simulator/         # Unified Core: core/ (StationKernel, ev2gym_adapter, charging_models, queue, isolation, algorithms),
                     #   hybrid.py, hybrid_station.py, evaluation/, run.py, viewer/chargepilot-replay.html, tests/
  db/                # SQLAlchemy ORM (tables.py, session.py, mappers.py, types.py) — PostgreSQL
  agents/            # Vùng mở rộng cho AI agents (chỉ được qua services, khoá bằng test_architecture.py)

config/
  stations/          # hybrid_9port.yaml (profile sản phẩm mặc định: 9 cổng, 248,21 kW)
  scenarios/         # hybrid_9port/{interactive/typical_day.yaml, battle/{hybrid_evening,hybrid_power_drop}.yaml}
  seeds/             # Manifest xe canonical và biểu giá tuần để provision PostgreSQL
  vehicles.yaml      # Fixture danh mục nghiên cứu lịch sử được eval nạp tường minh
  tariff.yaml        # Fixture biểu giá nghiên cứu lịch sử được eval nạp tường minh
  negotiation*.yaml  # Cấu hình AI-1 (default: auto_trigger_enabled=false; demo: bật có kiểm soát ngoài production)

prompts/             # Prompt ngoài mã nguồn (*.md) cho chat, copilot, negotiation parser
migrations/          # Alembic schema migrations 0001–0011 (PostgreSQL)
frontend/            # Next.js 16 app, openapi.json, src/lib/api/schema.d.ts, Vitest suite
eval/                # Offline/online eval harnesses, frozen evidence, G6-A/B benchmarks, eval/tests/
scripts/             # dependencies.py, export_openapi.py, check_docs.py, measure_showcase.py, setup.sh, hooks
```

*Ghi chú về các thành phần đã rút khỏi nhánh:* module Forecast cũ, loader kịch bản demo cũ, script xuất trace tĩnh, cấu hình demo S9 cũ, các trang sản phẩm Replay/Experiment đã được loại bỏ trong G5 và G6-A. G7 dùng PostgreSQL cục bộ.

---

## 3. Ranh giới phụ thuộc & An toàn (khoá bởi `tests/test_architecture.py`)

| Tầng | Được phép phụ thuộc | Bị cấm phụ thuộc |
|---|---|---|
| `src/models/` | Stdlib / Pydantic (hợp đồng core thuần stdlib) | Mọi tầng khác (`services`, `db`, `api`, `guard`, `optimizer`, `simulator`) |
| `src/optimizer/` | `src/models/` (core contracts), `scipy`/`numpy` | `api`, `services`, `db`, `guard`, `simulator`, `llm_chat`, `agents` |
| `src/guard/physical/` | `src/models/` (core contracts) | Toàn bộ backend stack (`fastapi`, `sqlalchemy`, `services`, `simulator`) |
| `src/simulator/` | `src/models/`, `src/optimizer/{dispatch,zones,coordination,registry.py}`, `src/guard/physical/validator.py`, EV2Gym | `api`, `services`, `db`, `llm_chat`, `agents` (trừ `hybrid_station.py` làm adapter backend) |
| `src/db/` | `src/models/`, `src/config.py`, SQLAlchemy | `api`, `services`, `guard`, `optimizer`, `simulator`, `llm_chat` |
| `src/llm_chat/`, `src/agents/` | `src/services/`, `src/models/`, `src/config.py` | Không tạo `Command`, không chạm `db`, `guard`, `optimizer`, `simulator` trực tiếp |
| `src/api/` | `src/services/`, `src/models/`, `src/llm_chat/graph.py` (chỉ `/chat`) | Không gọi trực tiếp `db`, `guard`, `optimizer`, `simulator` |

**Các bất biến điều khiển bắt buộc:**
1. **Guard Chokepoint (ADR-002):** Duy nhất `src/guard/dispatcher.py` gọi `StationActuator.apply_commands()`. Lệnh giảm tải vì an toàn không bị anti-flapping hay HITL giữ lại.
2. **Fail-safe sau khi áp:** Khi `guard.after_apply_failsafe: true`, vi phạm trần cứng dừng catch-up ngay tại phút vi phạm, co đều công suất về trần (`src/guard/emergency.py`) hoặc ngắt cổng xe lỗi và đưa vào `safety_hold_booking_ids`.
3. **Quan sát vs Ground Truth:** Optimizer chỉ đọc trạng thái ước lượng/quan sát qua `observation_model` của `StationKernel`, không đọc SOC ground truth dùng cho vật lý và KPI.
4. **Hợp đồng Frontend ↔ Backend (ADR-009):** `frontend/src/lib/api/schema.d.ts` sinh tự động từ `frontend/openapi.json` (`python scripts/export_openapi.py` → `cd frontend && npm run gen:api`). JWT không bao giờ xuất hiện trên URL/query string.

---

## 4. Các luồng runtime chính

### 4.1 Primary Live Runtime & Interaction Clock Hold

- Khi boot, runtime claim run UUID mới trên PostgreSQL đã migrate và seed. REST/SSE cần `X-Expected-Run-ID` cho request có scope. Frame xác thực WebSocket mang `expected_run_id`. Mất quyền sở hữu dẫn đến rollback, dừng worker và kết thúc stream cũ.
- JWT xác định người dùng và vai trò phía server. Resident đăng nhập bằng credential và chọn xe mình sở hữu. Operator dùng credential hoặc bootstrap cục bộ opt-in với peer, host và Origin hợp lệ. Run hoàn tất chỉ phục vụ snapshot cuối.
- `StationRuntime` (`src/services/runtime.py`) sở hữu `HybridStation`, `SimulationClock` (`src/services/simulation_clock.py`), `booking_lock`, `decision_lock`, hàng đợi sự kiện `outbox` và kết nối WebSocket.
- Khi Cư dân hoặc Vận hành mở luồng tương tác (chat, đặt/đổi/huỷ lịch, duyệt HITL, thương lượng AI-1, Copilot), frontend xin hold lease qua `/api/v1/demo/clock/holds` (TTL + heartbeat) để tạm dừng trôi đồng hồ mô phỏng mà không làm mất sự kiện hay chặn an toàn. Khi quay lại tab chỉ đọc hoặc mở Battle Mode, lease được giải phóng ngay.
- Mọi thay đổi booking (`book` / `change`) chạy admission trên bản fork cô lập của `HybridStation` (`src/services/admission.py`), sau đó commit dưới `booking_lock` kèm kiểm tra `admission_fingerprint()`.

### 4.2 Guard, DecisionTrace & AI-4 (WHY / WHAT-IF / HOW-TO)
- Mỗi chu kỳ điều phối (`src/services/control_loop.py`) gọi `HybridPlanner` → kiểm tra consent → `src/guard/dispatcher.py` → ghi `DecisionTrace` có version vào bảng `decision_traces` (`src/services/decision_trace.py`), liên kết `Command` qua `correlation_id`.
- **AI-4 WHY (`src/services/copilot/why.py`):** Giải thích dựa trên dữ kiện `DecisionTrace` thật theo đúng phạm vi vai trò.
- **AI-4 WHAT-IF (`src/services/copilot/what_if.py`):** Chụp snapshot nguyên tử và chạy mô phỏng đối chứng trên bản fork cô lập — luôn trả `applied=false`, không bao giờ tác động trạm Live.
- **AI-4 HOW-TO (`src/services/copilot/recommendation.py`, `integration.py`):** Tổng hợp đề xuất có kiểm chứng theo hợp đồng có kiểu; mọi hành động thực thi vẫn phải đi qua luồng phê duyệt/Guard.

### 4.3 AI-1 Negotiation Lifecycle
- `src/services/copilot/negotiation_lifecycle.py` và `src/services/copilot/negotiation_nl.py` quản lý phát hiện xung đột SLA, tạo đề xuất, parser phản đề xuất tiếng Việt/Anh có grounding phía server (chặn bịa số liệu/quyền) và phê duyệt hai bước có CAS (`proposal_version`, `option_id`, `patch_sha256`, `Idempotency-Key`) + tái kiểm chứng trên snapshot mới trước khi cập nhật cam kết.

### 4.4 Operator-Only Battle Mode (Cô lập hoàn toàn)
- `POST /api/v1/demo/battle` (`src/api/demo.py` → `src/services/battle_service.py`) yêu cầu JWT vai trò `operator`, chỉ cho phép một lượt Battle chạy đồng thời (`429 Retry-After: 2` nếu đang bận).
- Dựng 2 runtime mô phỏng hoàn toàn trong RAM với cùng kịch bản Battle (`hybrid_evening` hoặc `hybrid_power_drop`), cùng workload/tariff/seed/incidents (`strict_incidents=True`) cho 2 policy phân biệt từ `src/optimizer/registry.py`, trả về trace + KPI đối chứng kèm 4 hash provenance.

### 4.5 Biên nghiên cứu độc lập (Standalone CLI)
- `src/simulator/run.py` chạy trực tiếp `HybridSimulator` bằng profile `simulator` tối thiểu (`python scripts/dependencies.py install simulator`), chạy độc lập với FastAPI và PostgreSQL.
- Xuất báo cáo (`report.json`, `replay.json`, `events.json`, `power_trace.csv`, `vehicles.csv`) và `viewer.html` từ template `src/simulator/viewer/chargepilot-replay.html`.

---

## 5. Phân biệt 4 lớp Benchmark & Bằng chứng

| Lớp | Vị trí / Endpoint | Mục đích & Phạm vi |
|---|---|---|
| **Runtime Product Benchmark API** | `GET /api/v1/simulation/benchmark` (Operator-only) | Trả về bản đối chứng có version đang gắn với `simulation_service.BENCHMARK_BASELINE_DIR` (được đóng gói trực tiếp vào Docker image) |
| **Frozen Research Baseline (4 cổng)** | `eval/evidence/2026-11-24-unified-core-frozen-baseline/` | 100 lượt chạy `B0`/`M2b`/`M3a`/`M3b` trên fixture 4 cổng `CP-01`; khoá SHA-256 làm mốc regression Unified Core |
| **Interactive Showcase Performance (9 cổng)** | `eval/evidence/g6-a-showcase/`, `eval/evidence/g6-b-showcase/` | Đo độ trễ đọc trạm, thời gian chạy Battle và CPU trên cấu hình `hybrid_9port` bằng `scripts/measure_showcase.py` (12 lượt JSON khoá checksum) |
| **Standalone Simulator Evidence** | `src/simulator/tests/golden/`, `eval/evidence/2026-11-22/` | Golden traces MVP-1/2/3 trên `HybridSimulator` (khác `TimeConfig` với backend nên không trộn KPI vào cùng bảng) |

---

## 6. Triển khai & Giới hạn đã biết

- **Docker packaging (F04):** `Dockerfile` dùng multi-stage build (profile `runtime`) và allowlist `COPY` tường minh (`alembic.ini`, `migrations/`, `config/`, `prompts/`, `src/`, cùng đúng 2 tệp bất biến `manifest.json` và `benchmark.json` của frozen baseline), loại `.git`, venv cục bộ, outputs nghiên cứu và `eval/results/`. Manifest build provenance ghi commit nếu được cung cấp, cùng SHA-256 nội dung `src/` và `config/` thực tế trong image; Battle xác minh manifest mà không cần Git.
- **Các quyết định triển khai đang trì hoãn:** Public Showcase deployment, `docker build`/`docker-smoke` trên daemon thật (chờ G6-C.4), và cách cung cấp Battle provenance (`demo_trace_service.trace_revision()`) khi container không chứa `.git`.
