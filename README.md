# ChargePilot — Interactive Showcase (SC-16 · Nhóm T019)

**ChargePilot** là hệ thống mô phỏng tương tác và AI Agent điều phối lịch sạc EV cho **một bãi sạc hỗn hợp AC + DC** (mặc định 9 cổng sạc: 3 cổng AC 11 kW + 6 cổng DC 60 kW trên 3 tủ đôi 120 kW, trần nguồn lưới 248,21 kW — `config/stations/hybrid_9port.yaml`), kết hợp tối ưu hoá xác định, chốt chặn an toàn vật lý Guard và trợ lý AI giải thích / thương lượng SLA.

> **Phạm vi sản phẩm hiện hành:** Nhánh `feature/demo-showcase` là phiên bản **Interactive Showcase** (simulation-only, không điều khiển EVSE thật, không OCPP, không thanh toán). Trải nghiệm sản phẩm thống nhất tại route `/` trên Next.js 16 + backend FastAPI 1 worker. **Checkpoint G7.4B2** dùng PostgreSQL và ghim revision danh mục xe cùng biểu giá tuần theo run; một Primary Runtime chung, mỗi lần backend khởi động tạo run mới trên cùng DB local, giữ tài khoản và lịch sử; chưa public/deploy. Normal Operation, Forecast, product Replay Mode, Experiment Mode vẫn đã rút khỏi nhánh này.

---

## 1. Bài toán & Giải pháp

Trong bãi sạc chung cư / văn phòng có cả trụ AC qua đêm và trụ DC sạc nhanh dùng chung công suất lưới:
- Nhu cầu đến dồn vào giờ cao điểm dễ gây nghẽn cổng, vượt trần biến áp hoặc trễ giờ lấy xe (SLA).
- **Cư dân (Resident)** cần đặt / đổi / huỷ lịch minh bạch, biết xác suất hoàn thành và phương án thay thế khi nguồn bị thu hẹp, đồng thời giữ toàn quyền quyết định cam kết của mình.
- **Vận hành (Operator)** cần giám sát trạng thái bãi sạc thời gian thực, duyệt các đề xuất cần Human-in-the-Loop (HITL), xem lý do ra quyết định (WHY / WHAT-IF / HOW-TO) và so sánh trực quan các thuật toán điều phối (Battle Mode) mà không ảnh hưởng phiên Live đang chạy.

**Giải pháp 3 trụ của ChargePilot:**
1. **AI Agent & Copilot (`src/llm_chat/`, `src/services/copilot/`):** Hiểu yêu cầu tự nhiên, hỗ trợ thương lượng SLA (AI-1) và giải thích / mô phỏng giả định / gợi ý hành động (AI-4 WHY, WHAT-IF, HOW-TO). LLM **không** đặt công suất kW và **không** bỏ qua Guard.
2. **Planning Core & Unified Kernel (`src/optimizer/`, `src/simulator/core/`):** Một kernel duy nhất `StationKernel` vận hành cả trạm Live (`HybridStation`) lẫn simulator CLI nghiên cứu (`HybridSimulator`), chọn policy động qua `src/optimizer/registry.py` (`B0`, `M2b`, `M3a`, `M3b` đóng băng version `"1"`).
3. **Global Guard & Physical Fail-safe (`src/guard/`):** Mọi lệnh điều khiển từ backend đều đi qua chokepoint `src/guard/dispatcher.py` (7 luật chính sách + `src/guard/physical/validator.py` + cơ chế co tải/ngắt khẩn cấp sau khi áp).

---

## 2. Tính năng hiện có của Interactive Showcase

- **Không gian 3D & trạng thái Live thời gian thực (`/`):** Đồng bộ qua WebSocket (`/api/v1/ws/operator`) và snapshot REST, hỗ trợ tạm dừng đồng hồ khi thao tác tương tác bằng lease (`SimulationClock` + `/api/v1/demo/clock*`).
- **Trải nghiệm Cư dân (Resident Phone Panel):** Trợ lý chat, đặt lịch độc lập không phụ thuộc LLM (kèm báo giá điều kiện và phương án thay thế), xem tiến độ sạc thực tế, sửa/huỷ lịch, thông báo & thẻ thương lượng AI-1 (`NegotiationCard` với phê duyệt tường minh + `Idempotency-Key` + `patch_sha256`), hồ sơ cư dân.
- **Trải nghiệm Vận hành (Operator Control Panel):** Giám sát trạm & lịch sạc, hàng đợi duyệt HITL / lệnh bị Guard chặn / nhật ký quyết định phân trang cursor, AI-4 Copilot theo vai trò và **Battle Mode** (`POST /api/v1/demo/battle`) chạy 2 simulator độc lập trong RAM để so sánh 2 policy bất kỳ trên cùng kịch bản và tải.
- **Định danh & phân quyền phía server:** JWT theo vai trò `resident` / `operator` (`src/services/auth.py`). Cư dân đăng nhập bằng email/mật khẩu đã provision vào PostgreSQL, chỉ đặt lịch bằng xe thuộc sở hữu. Operator credential hoặc bootstrap cục bộ tường minh (`LOCAL_OPERATOR_BOOTSTRAP=true`, non-production, loopback trực tiếp, Origin chính xác, không proxy).

---

## 3. Kiến trúc & Công nghệ

| Tầng | Công nghệ hiện hành | Vai trò |
|---|---|---|
| **Backend API & Runtime** | Python 3.12, FastAPI, Uvicorn (`--workers 1 --no-proxy-headers`), Pydantic v2 | Single Primary Live Runtime, REST `/api/v1`, WebSocket |
| **Simulator & Optimizer** | `StationKernel` (EV2Gym `2.0.0` AC + DC taper), SciPy HiGHS LP | Lõi mô phỏng & tối ưu dùng chung (backend + CLI độc lập) |
| **AI & Copilot** | LangGraph 1.x, LangChain 1.x (OpenAI-compatible / `local` / `mock`) | Chat cư dân, AI-1 Negotiation, AI-4 WHY/WHAT-IF/HOW-TO |
| **Persistence** | SQLAlchemy 2, Alembic (`migrations/`), **PostgreSQL** (G7.4B2 local shared-run checkpoint) | Bền vững booking, user, approval, decision trace, negotiation |
| **Frontend Web** | Next.js 16 (App Router + Turbopack), TypeScript, React, Three.js | Interactive Showcase duy nhất tại `/`, type sinh từ `frontend/openapi.json` |
| **Dependency Management** | `requirements.txt` + `scripts/dependencies.py` (`backend`/`runtime`/`simulator`), `frontend/package-lock.json` | Một manifest Python thống nhất, biên tối thiểu cho simulator |

Các đợt phát triển và nguồn đóng góp: [Lịch sử phát triển](docs/DEVELOPMENT_HISTORY.md) · [Handoff từng tệp](docs/handoff/README.md) · [Bằng chứng từng tệp](eval/evidence/FILE_INDEX.md).

Chi tiết kiến trúc và sơ đồ luồng: [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`docs/architecture_diagram.md`](docs/architecture_diagram.md) · [`docs/README.md`](docs/README.md).

---

## 4. Khởi chạy nhanh (Quick Start)

> **Đây là hướng dẫn khởi chạy chuẩn cho Interactive Showcase cục bộ.** PostgreSQL và Alembic head 0011 hỗ trợ nhiều run tuần tự trên cùng DB. Mỗi thời điểm một backend sở hữu station.

### Yêu cầu môi trường
- Python **3.12** (`.python-version`)
- Node.js **22** (`frontend/.nvmrc`) và `npm`
- PostgreSQL **16** (Docker Compose hoặc PostgreSQL cài local).

### Cách khuyến nghị trên WSL — Demo Launcher

Sau khi cài backend venv một lần theo bên dưới, chạy tại thư mục gốc repository.

```bash
make demo-launcher
```

Lệnh ưu tiên `.local/g72-backend`, rồi `.venv` nếu là Python 3.12. Có thể đặt `DEMO_LAUNCHER_PYTHON` tới executable của backend venv khác. Nếu trình duyệt chưa mở, truy cập `http://127.0.0.1:8765`. Khi dependency frontend thiếu hoặc lệch lockfile, dùng **Cài dependency** trong Launcher.

- Chọn **Presentation**, trạm, kịch bản Interactive, policy, tốc độ và provider rồi bấm **Start**. Launcher đợi backend và website sẵn sàng, sau đó mở `http://localhost:3000`. **Public Live** chưa hỗ trợ. Hold khi tương tác vẫn được dùng trong Presentation.
- Với DB đã chạy, giữ **DB hiện có từ .env** và bấm **Kiểm tra DB**. Launcher dùng nguyên `DATABASE_URL`. Tên DB ứng dụng có thể khác `POSTGRES_DB`. Để bật container đang dừng, nhập đúng Compose project đã tạo và chọn cho phép bật service `postgres`.
- Với installation mới, dùng **Tạo checkpoint riêng**, chọn cổng còn trống và xác nhận. Docker Compose tạo DB và role ứng dụng riêng. Launcher lưu credential hệ thống của installation này trong tệp quyền `0600` dưới `.local/launcher/`. Chọn provision các vai trò còn thiếu và nhập mật khẩu 12–256 ký tự trước **Start**. Launcher kiểm lại revision, catalog và credential từ DB trước khi Uvicorn claim run. Với DB đã có run mà thiếu credential, tạo checkpoint riêng và giữ dữ liệu cũ.
- **Stop** và Ctrl+C chỉ dừng tiến trình Showcase do Launcher mở. PostgreSQL và volume được giữ. **Restart** hỏi xác nhận trước khi mở UUID run mới trên cùng checkpoint. Muốn đổi DB, bấm **Stop** rồi chọn checkpoint mới. Tài khoản, xe và lịch sử vẫn có trên cùng checkpoint. Booking và phiên sạc đang hoạt động thuộc run cũ. Lựa chọn của Start thành công được lưu cục bộ để dùng lại.
- **Kiểm tra chat AI** gọi router của provider đã chọn khi bạn xác nhận. Gemini đọc cấu hình OpenAI-compatible đang có trong `.env`. ASR dùng cấu hình riêng. Launcher hiện trạng thái đã cấu hình hoặc kết quả kiểm tra, còn API key nằm trong cấu hình backend.

### CLI dự phòng

### Bước 1 — Cài đặt môi trường backend & frontend (lần đầu)

Dùng venv Python 3.12 mới ở đường dẫn chưa tồn tại, hoặc venv backend đã qua
`python scripts/dependencies.py check backend`. Giữ môi trường nghiên cứu như `.simulator` riêng.
Installer sẽ báo các package ngoài manifest hoặc bị cấm trong profile trước khi chạy pip.

```bash
# Tại thư mục gốc repo
python3.12 -m venv .venv
source .venv/bin/activate
python scripts/dependencies.py install backend

test -e .env || cp .env.example .env
cd frontend && npm ci && cd ..
```

*(Với người dùng chạy thử cục bộ thông thường, bước cài git hook AI log ở [`scripts/setup_hooks.sh`](scripts/setup_hooks.sh) là tuỳ chọn; với cộng tác viên/agent phát triển có hỗ trợ AI trong dự án, bắt buộc tuân thủ chính sách ghi AI log trong [`AGENTS.md`](AGENTS.md).)*

### Bước 2 — Khởi chạy Backend Interactive Showcase (PostgreSQL cô lập + loopback + 1 worker)

Trước tiên bảo quản DB cũ (kể cả WAL/SHM, nếu có) và kiểm kê trên máy Human; **không chạy migration trên DB lịch sử**. Đặt `POSTGRES_PASSWORD` bằng mật khẩu riêng trong `.env` (không commit). Compose chỉ chạy PostgreSQL; backend chạy trên host.

```bash
docker compose --profile showcase up -d --wait postgres
docker compose --profile showcase exec postgres psql -U chargepilot_admin -d postgres
```

Trong psql trên **installation mới**, tạo role ứng dụng không có quyền quản trị server (thay DB name nếu cấu hình khác). Dùng `\password` để nhập mật khẩu mà không ghi vào lịch sử lệnh.

```sql
CREATE ROLE chargepilot_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
\password chargepilot_app
ALTER DATABASE chargepilot_g71 OWNER TO chargepilot_app;
\q
```

Đặt `DATABASE_URL=postgresql+psycopg://chargepilot_app:<password-url-encoded>@127.0.0.1:5432/chargepilot_g71` trong môi trường shell local, với password do bạn chọn. Dùng `export DATABASE_URL` khi chạy migrate, seed và Uvicorn. Seed xe và 26 khung giá tuần xác nhận URL local, role và schema mới; lần chạy thứ hai trên DB chưa claim xác nhận cùng manifest mà không thêm bản ghi. Role sở hữu DB cô lập cho migration & runtime ở checkpoint này; tách role/grant production chưa thực hiện. Dùng kết nối PostgreSQL loopback trực tiếp, không SSH tunnel / proxy hoặc biến môi trường libpq chuyển hướng.

```bash
unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGOPTIONS
export G7_ISOLATED_CHECKPOINT=true
# INTERACTIVE_RUN_ID không cần thiết cho sản phẩm: backend tự tạo UUID mỗi lần startup.
export APP_ENV=development CHARGEPILOT_DEMO_ENABLED=1 APP_HOST=127.0.0.1 LOCAL_OPERATOR_BOOTSTRAP=true
export CORS_ORIGINS=http://localhost:3000
export STATION_PROFILE=hybrid_9port INTERACTIVE_SCENARIO=typical_day LIVE_STRATEGY=M3a
export SIM_TIME_SCALE=60 CONTROL_LOOP_ENABLED=true AGENT_DEMO_SERVICES=false
export NEGOTIATION_PROFILE=default LLM_PROVIDER=mock LANGCHAIN_TRACING_V2=false

make migrate
python scripts/seed_catalog.py

# Tạo account cư dân thật, không lưu password vào lịch sử lệnh / repo.
# Ví dụ 1 account với VF3; chạy một manifest nhiều account nếu cần.
export SEED_USERS_JSON="$(python -c 'import json,getpass; print(json.dumps([{"email": "resident@example.invalid", "password": getpass.getpass("Mật khẩu cư dân (>=12 ký tự): "), "role": "resident", "display_name": "Cư dân", "vehicle_model": "VINFAST_VF3_P001"}]))')"
python scripts/seed_demo_accounts.py
unset SEED_USERS_JSON
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers
```

Seed account là create-only và atomic cả manifest; chạy lại trước claim không đổi mật khẩu, hồ sơ hoặc xe. Chỉ dùng account do bạn provision; không có credential mặc định. Operator có thể dùng nút vận hành cục bộ khi bật flag hoặc provision account role operator bằng cùng CLI. Nếu không có xe, thêm trong Hồ sơ trước khi đặt lịch.

**Từ lần chạy thứ hai:** giữ nguyên `DATABASE_URL`, không chạy lại seed catalog/accounts. Chạy lại lệnh Uvicorn (cùng environment phía trên). Backend nhận advisory lock độc quyền, đánh dấu run cũ bị gián đoạn là `failed` nếu cần, tạo UUID mới và mô phỏng station từ đầu. Tài khoản, xe của cư dân và bản ghi run cũ giữ nguyên; booking, phê duyệt, thông báo, AI jobs/chat, hold đồng hồ và lịch sạc đang hoạt động không được replay sang run mới. `alembic upgrade head` trên DB đã ở 0011 và đang dừng là no-op; không migrate DB lịch sử ở phiên bản cũ. Đọc `SELECT version_num FROM alembic_version` bằng kết nối chỉ đọc để kiểm revision. Migration guard hiện tại thiết kế cho `upgrade head`, còn `alembic current` có thể báo `KeyError`.

Cư dân có thể đăng nhập cùng tài khoản ở nhiều thiết bị: profile, xe, booking và thông báo của **đúng tài khoản** đồng bộ; bản nháp/chat/hold của mỗi phiên độc lập. Các tài khoản chia sẻ cùng tình trạng bãi sạc, không thấy dữ liệu riêng của nhau. JWT còn hạn với cùng secret có thể dùng lại; nếu secret thay đổi, đăng nhập lại. Frontend tự xác minh run (REST `X-Expected-Run-ID`, WebSocket auth `expected_run_id`); dữ liệu/lệnh cũ bị từ chối. Đến horizon, run chuyển `completed` và chỉ xem snapshot cuối cho đến lần khởi động mới. Không xóa marker, dữ liệu hoặc volume để reset station.

**Test backend/eval (PostgreSQL dùng một lần):**

Từ cây mã sạch không có `.env`, dùng venv backend đã kiểm pin. Lệnh cấp project riêng và cổng loopback động. Tài khoản dưới đây thuộc test fixture.

```bash
(
  set -euo pipefail
  test ! -e .env && test ! -L .env
  out=$(mktemp -d)
  project="cp-g75-local-${out##*.}"
  project=${project,,}
  trap 'bash scripts/ci_postgres.sh stop "$project" "$out/owner"' EXIT
  port=$(bash scripts/ci_postgres.sh start "$project" "$out/owner")
  test_url="postgresql+psycopg://chargepilot_test:chargepilot_test_only@127.0.0.1:$port/chargepilot_test"
  env -i PATH="$PATH" TEST_DATABASE_URL="$test_url" APP_ENV=test OPENAI_API_KEY= \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false bash -e -c 'make test && make eval-test'
)
```

Mỗi tiến trình pytest migrate và dọn schema do nó tạo. CI chạy cùng service test, kiểm dư schema và thu hồi đúng tài nguyên của job. [Chi tiết kiểm chứng và image smoke](docs/handoff/CURRENT_REPORT.md).

### Kiểm thử theo tầng

| Khi cần | Lệnh và phạm vi |
|---|---|
| Rà nhanh khi đang sửa | `make check-fast` chạy lint, format, docs/indices, OpenAPI và smoke kiểm cấu hình/tooling độc lập. Dùng backend venv trong snapshot sạch. Cổng này không mở kết nối PostgreSQL. |
| Khoanh vùng thay đổi | `python -m pytest <path-or-nodeid> -q` với PostgreSQL test đã cấp như trên. Một lựa chọn trống trả mã lỗi của pytest. |
| Hồi quy backend | `make check` giữ full `tests/`, gồm migration, cùng lint, format và guidebook. `make check-all` giữ thêm OpenAPI và F1, `make eval-test` chạy suite eval riêng. |
| Nghiệm thu ứng viên | Verifier G7.6 mở rộng G7.5B: một lượt backend/eval, simulator tối thiểu, frontend lockfile, Chromium thật, Docker/PG restart/restore và đo hiệu năng. [Lệnh và evidence](docs/handoff/CURRENT_REPORT.md). |

CI giữ các job backend, frontend, simulator và image smoke riêng. Backend chạy migration cases trong full `tests/`.

- Khi có API key LLM thật, đổi `LLM_PROVIDER=openai` và đặt `OPENAI_API_KEY` (để trống khi không có key thật; chuỗi placeholder sẽ bị coi là key thật).
- Swagger API: `http://127.0.0.1:8000/docs` · Health/Ready: `http://127.0.0.1:8000/health`, `http://127.0.0.1:8000/ready`.

### Bước 3 — Khởi chạy Frontend Showcase (terminal thứ 2)

```bash
cd frontend
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 NEXT_PUBLIC_WS_URL=ws://127.0.0.1:8000 npm run dev
```

Mở `http://localhost:3000` để vào Interactive Showcase.

---

## 5. Cấu hình & Chọn kịch bản / Policy

Trạm và kịch bản Interactive/Battle được nạp từ `config/`. Danh mục xe và biểu giá tuần được seed vào PostgreSQL và ghim khi claim run.
- Trạm sản phẩm mặc định: `config/stations/hybrid_9port.yaml` (`STATION_PROFILE=hybrid_9port`).
- Kịch bản Live Interactive: `config/scenarios/hybrid_9port/interactive/typical_day.yaml` (`INTERACTIVE_SCENARIO=typical_day`).
- Kịch bản Battle (Operator-only): `config/scenarios/hybrid_9port/battle/hybrid_evening.yaml` và `hybrid_power_drop.yaml`.
- Policy Live mặc định: `LIVE_STRATEGY=M3a` (danh sách hợp lệ từ `GET /api/v1/simulation/policies`: `B0`, `M2b`, `M3a`, `M3b`).
- Input seed mẫu xe: [`vehicle_models.v1.yaml`](config/seeds/vehicle_models.v1.yaml). API, booking, Live, Battle và sandbox dùng revision đã ghim. Xe có mã canonical `VINFAST_VF3_P001`, `VINFAST_VF8_P001`, `VINFAST_VF9_P001`.
- Biểu giá tuần và danh mục xe sản phẩm được seed từ `config/seeds/` vào PostgreSQL, ghim bất biến theo run. `config/tariff.yaml` và `config/vehicles.yaml` chỉ được nạp tường minh cho research/regression lịch sử. Giá là chi phí điện lưới chưa VAT, không phải giá bán dịch vụ cư dân.

Hướng dẫn chi tiết cách chọn hoặc thêm cấu hình trạm/kịch bản mới: [`config/README.md`](config/README.md).

---

## 6. Kịch bản trải nghiệm nhanh (Demo Walkthrough)

1. **Mở `/` và chọn vai trò:** Dùng `RoleLoginForm` đăng nhập bằng email/mật khẩu ở Resident và Operator, hoặc nút vận hành cục bộ cho Operator khi đã bật flag. Các phiên role giữ token riêng trong RAM.
2. **Quan sát Live 3D:** Xem trạng thái 9 cổng sạc (`AC-01..03`, `DC-01..03`), công suất tải lưới, hàng chờ và đồng hồ mô phỏng chạy trực tiếp.
3. **Thao tác Cư dân:** Mở tab Đặt lịch trên Resident Panel (đồng hồ tự giữ lease `clock hold` khi tương tác), lấy báo giá (`POST /api/v1/resident/quotes`), xác nhận đặt lịch, theo dõi tiến độ sạc hoặc thử đổi/huỷ lịch.
4. **Thao tác Vận hành & AI Copilot:** Chuyển sang Operator Panel để xem lịch phân bổ, duyệt yêu cầu HITL, xem lệnh bị Guard chặn / nhật ký quyết định, hoặc hỏi AI-4 WHY / WHAT-IF / HOW-TO.
5. **So sánh chính sách với Battle Mode:** Nhấn **Battle Mode** trong Operator Panel, chọn kịch bản (`hybrid_evening` hoặc `hybrid_power_drop`) và 2 policy khác nhau (ví dụ `B0` vs `M3a`) để chạy 2 mô phỏng độc lập và đối chiếu KPI mà không ảnh hưởng trạng thái Live.

---

## 7. Kiểm thử & Tái lập

```bash
# Backend: lint, format, full pytest (~1,115 tests), docs check
make check
make docs-check-product          # kiểm tra đầy đủ guidebook + product docs (F06)
make openapi-check               # xác nhận frontend/openapi.json khớp code

# Eval & tooling (tách khỏi product regression)
make eval-agent                  # xác thực 55 ca F1 lịch sử bằng catalog fixture, offline
make eval-agent-canonical        # xác thực dataset F1 canonical v1, offline
make eval-test                   # toàn bộ eval/tests/ (AI-1 G4, eval scripts, refactor tools)
OPENAI_API_KEY="" python eval/run_eval.py --smoke --out /tmp/eval-report.md

# Minimal simulator isolation (tạo venv tách biệt cài profile simulator)
python3.12 -m venv .simulator
.simulator/bin/python scripts/dependencies.py install simulator
.simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider

# Frontend (từ thư mục gốc)
make web-check                   # eslint + next typegen/tsc + vitest + Turbopack build
```

Công cụ CLI nghiên cứu độc lập (`src/simulator/run.py`) và template viewer `src/simulator/viewer/chargepilot-replay.html`: xem [`src/simulator/README.md`](src/simulator/README.md).

---

## 8. Tóm tắt Benchmark & Giới hạn đo lường

ChargePilot tách bạch hoàn toàn các lớp bằng chứng (chi tiết tại [`eval/evidence/README.md`](eval/evidence/README.md)):

1. **Hiệu năng Interactive Showcase (`eval/evidence/g6-b-showcase/`):** Đo đối chứng G6-A → G6-B trên WSL2 (ASGI in-process, SQLite WAL mới, uvloop, mock LLM, 5 lượt persona + 1 lượt credential mỗi mốc):
   - Station read P95 khi Battle chạy: `60,51 ms` → `45,15 ms` (`-25,4%`).
   - Battle duration p50: `4,75 s` → `2,69 s` (`-43,4%`).
   - Tổng CPU process: `18,04 s` → `11,43 s` (`-36,6%`), peak RSS `+0,2%`.
   - *Giới hạn:* Không đại diện cho FPS trình duyệt, độ trễ mạng công khai, live LLM provider hay SLA production.
2. **Baseline thuật toán đóng băng (`eval/evidence/2026-11-24-unified-core-frozen-baseline/`):** 100 lượt chạy `B0`/`M2b`/`M3a`/`M3b` trên fixture 4 cổng `CP-01` (nguồn dữ liệu cho `GET /api/v1/simulation/benchmark`). Dùng làm mốc regression Unified Core, không so trực tiếp với profile 9 cổng Showcase.
3. **Triển khai công khai & kiểm chứng còn bỏ ngỏ:** G7.5B đã có Docker smoke local PASS. G7.6 bổ sung Battle provenance không cần Git trong image, restart/restore và E2E trình duyệt; kết quả full G7.6 còn chờ chạy và review. Public Showcase deployment và live LLM evaluation có phê duyệt riêng.

---

## 9. Hồ sơ nộp & Nhóm thực hiện

Tình trạng trung thực của 10 hạng mục BTC: [`docs/DELIVERABLES.md`](docs/DELIVERABLES.md) (đối chiếu theo [`docs/guide/deliverables/checklist.md`](docs/guide/deliverables/checklist.md)).

| Thành viên (GitHub / commit) | Vai trò ghi nhận từ lịch sử kho mã | Mã sinh viên |
|---|---|---|
| `LufkyMama` | Kiến trúc, backend (DB, auth, Guard, optimizer, services), CI / đóng gói | [cần điền] |
| `LamBui` (`lam-bui-tech`) | Frontend (Interactive Showcase, giao diện cư dân / vận hành), hook ghi AI log | [cần điền] |
| `Le Hien Hieu` (`hieulhaiwork`) | Simulator R&D (`HybridSimulator`, EV2Gym), tối ưu AC/DC MVP-2/3 | [cần điền] |
| `HaiVuu` (`HaiVuuu`) | Agent F1 (LangGraph, chat streaming), eval Agent | [cần điền] |

---

## 10. Bản quyền & Tài liệu liên quan

- Bản quyền: MIT — xem [`LICENSE`](LICENSE).
- Chỉ mục tài liệu đầy đủ: [`docs/README.md`](docs/README.md).
- Technical Guidebook của BTC: [`docs/guide/README.md`](docs/guide/README.md).
