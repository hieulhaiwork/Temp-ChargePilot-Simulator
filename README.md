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

Launcher ưu tiên `DEMO_LAUNCHER_PYTHON` (executable backend venv chỉ định), venv đang activate đã đạt profile backend, `.venv`, rồi `.local/g72-backend` tương thích cũ. Venv phải là Python 3.12 cô lập; không tự cài vào venv nghiên cứu. Nếu thiếu venv/dependency tối thiểu, terminal hỏi trước khi tạo/cài. Nếu trình duyệt chưa mở, truy cập `http://127.0.0.1:8765`. Nút **Check Dependencies** kiểm tra trước, chỉ hỏi cài nhóm chưa đạt và kiểm lại; Node 22/npm cần có trên PATH trước khi mở Launcher.

- Chọn **Presentation**, trạm (Station ID + profile), kịch bản Mô phỏng, Optimizer Policy, tốc độ và provider. Kịch bản `typical_day` là 16 xe tổng hợp trên CP-01, bắt đầu 12:00, kéo dài 24 giờ mô phỏng, không có sự cố được cài đặt trước. **Public Live** chưa hỗ trợ.
- **Interaction Mode**: Freeze (mặc định) giữ lease khi chat, form đặt/sửa/hủy lịch, thương lượng và HITL; Continuous không tạo interaction hold ở bất kỳ vai trò nào. Cả hai vẫn giữ khóa giao dịch ngắn, Guard, consent, run fence và safety hold. Continuous vẫn là run hữu hạn; tại tốc độ cao có thể cần giảm tốc hoặc lấy lại phương án do dữ liệu/giờ hết hạn trong lúc tính. Lựa chọn bất biến theo run; đổi mode phải Stop rồi Start, không đổi qua Restart. CLI đọc `INTERACTION_MODE=freeze|continuous`.
- **AI-1 Auto Negotiation** bật/tắt auto-trigger của profile demo/default; không bỏ qua consent. **AI API Config** phân biệt provider, cấu hình và kết nối thật. Gemini dùng adapter OpenAI-compatible từ `.env`; endpoint khác được ghi là Custom. Kiểm tra Chat AI gọi classify/generate khi xác nhận; ASR có trạng thái độc lập, chọn file tiếng nói tối đa 256 KiB để kiểm tra primary, không fallback. Mock báo Offline. Không tự gọi API tốn phí khi Start.
- **Existing Database** dùng nguyên `DATABASE_URL` từ .env. Compose project tự phát hiện container service postgres đã tạo từ đúng file compose của repo, khớp cổng loopback; có tìm kiếm và Refresh. **Kiểm tra DB** ưu tiên kết nối chỉ đọc; nếu thất bại và đã bật **Cho phép khởi động DB nếu đang tắt**, Launcher khởi động đúng project rồi kiểm lại. Không bật Docker Desktop, tạo lại container hay xóa volume. Tên DB ứng dụng có thể khác `POSTGRES_DB`.
- **New Database** hiện nút **Tạo Database** ngay tại PostgreSQL (nếu đã có, hiện Kiểm tra DB và Tạo Database khác). Tạo installation độc lập với cổng riêng; credential hệ thống trong tệp 0600 dưới `.local/launcher/`. Tự migrate, seed catalog, tạo `resident@example.demo.invalid` và `operator@example.demo.invalid` với mật khẩu ngẫu nhiên riêng (Resident có VF3 mặc định nếu mẫu xe canonical có sẵn). Không tự mở Showcase và không xóa DB/volume cũ. Existing Database chỉ đọc khi kiểm tra; nếu chưa có run và thiếu vai trò, tab Demo Accounts có nút **Khởi tạo Demo Accounts** để chỉ tạo các vai trò còn thiếu. Nếu DB đã dùng mà thiếu credential, chọn New Database; không seed lại DB cũ. Start chỉ dùng tài khoản đã có, không nhận mật khẩu.
- **Demo Accounts** là tab riêng dùng chung DB đã chọn trong Launch Config. Tìm email, lọc vai trò, Refresh từ DB; chỉ hiện domain chính xác `@example.demo.invalid` và đúng hai địa chỉ legacy `resident@example.invalid`, `operator@example.invalid` khớp role. Không hiện tài khoản thật. Nút Hiện/Copy password xác minh với DB trước khi trả mật khẩu đã lưu; Hiện tự che sau 20 giây hoặc khi đổi tab. Mật khẩu do Launcher sinh được lưu đọc được trong `.local/launcher/demo-credentials.json` (0600, không mã hóa, chỉ dành cho demo). Không đọc ngược hash; có thể lưu mật khẩu hiện tại đã biết sau khi xác minh, hoặc xóa bản lưu cục bộ mà không đổi DB. Không trả mật khẩu qua status, preset hay logs.
- **Reset Password** chỉ dành cho tài khoản demo/legacy tại DB local đã migrate, cần xác nhận, Stop Showcase và không có runtime khác sở hữu DB. Tạo mật khẩu ngẫu nhiên mới, cập nhật hash trong giao dịch có advisory lock; giữ nguyên identity, role, xe, booking và lịch sử. JWT demo được ràng buộc với hash hiện tại nên mật khẩu/token cũ hết hiệu lực; token demo phát hành trước bản v4 cũng cần đăng nhập lại, không đổi token tài khoản thật. Nếu reset DB thành công nhưng không lưu được cục bộ, Launcher cung cấp mật khẩu mới trong hộp thoại riêng để copy. Không có endpoint reset trên website/public API.
- **Stop** và Ctrl+C chỉ dừng tiến trình Showcase do Launcher mở; PostgreSQL và volume được giữ. **Restart** hỏi xác nhận trước khi mở UUID run mới cùng DB/mode. Tài khoản, xe và lịch sử giữ nguyên trên cùng DB; booking và phiên sạc hoạt động thuộc run cũ. Cấu hình Start thành công được lưu cục bộ để dùng lại.

- **Quy tắc khi tạo tài khoản:** 6–256 ký tự, xác nhận trùng khớp, không ép chữ hoa/chữ số/ký tự đặc biệt. Backend kiểm tra lại độc lập. Không áp ngược lên tài khoản đã có. Resident có thể tự đăng ký từ web trong Showcase biệt lập đang hoạt động, không nhập role, không chiếm email demo/legacy/persona, giới hạn 5 lần/phút/IP. Chưa xác minh email; chỉ dùng dữ liệu thử nghiệm. Operator không được tự đăng ký trên web; tab Demo Accounts của Launcher có nút tạo thêm Operator demo (email @example.demo.invalid) sau Kiểm tra DB và Stop. Mật khẩu sinh ngẫu nhiên và giữ theo cơ chế Demo Accounts. Rà soát bảo mật, giới hạn tài nguyên, xác minh email và quản trị phiên trước khi public.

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
export SEED_USERS_JSON="$(python -c 'import json,getpass; print(json.dumps([{"email": "resident@example.invalid", "password": getpass.getpass("Mật khẩu cư dân (>=6 ký tự): "), "role": "resident", "display_name": "Cư dân", "vehicle_model": "VINFAST_VF3_P001"}]))')"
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
- **Optimizer Policy trong Demo Launcher:** registry hợp nhất của sản phẩm: B0, M2b, M3a, M3b (Stable), M3a-RCL và RT3-C2 (Live-eligible). Launcher tự nạp pack hợp nhất `bbf` (gồm các pack phụ thuộc), dùng đúng ID/version của registry, chọn Live và Battle trên cùng backend/DB. LAB2-BBF chỉ xuất hiện trong Battle. Không cần tạo nhánh, DB hay môi trường R&D riêng. Mặc định giữ lựa chọn đã lưu hoặc `LIVE_POLICY_ID` / `LIVE_STRATEGY` trong .env; khi đổi về Stable không giữ override cũ.
- **CLI dự phòng:** mặc định vẫn là M3a và các policy legacy để giữ parity benchmark. Muốn chạy RT3-C2 trực tiếp, đặt `POLICY_PACKS=bbf LIVE_POLICY_ID=RT3-C2`; muốn quay lại Stable, bỏ `LIVE_POLICY_ID`. `planning.policy_id` (nếu profile ghim) luôn ưu tiên. Các setting này không mở public/production.
- Input seed mẫu xe: [`vehicle_models.v1.yaml`](config/seeds/vehicle_models.v1.yaml). API, booking, Live, Battle và sandbox dùng revision đã ghim. Xe có mã canonical `VINFAST_VF3_P001`, `VINFAST_VF8_P001`, `VINFAST_VF9_P001`.
- Biểu giá tuần và danh mục xe sản phẩm được seed từ `config/seeds/` vào PostgreSQL, ghim bất biến theo run. `config/tariff.yaml` và `config/vehicles.yaml` chỉ được nạp tường minh cho research/regression lịch sử. Giá là chi phí điện lưới chưa VAT, không phải giá bán dịch vụ cư dân.

Hướng dẫn chi tiết cách chọn hoặc thêm cấu hình trạm/kịch bản mới: [`config/README.md`](config/README.md).

---

## 6. Kịch bản trải nghiệm nhanh (Demo Walkthrough)

1. **Mở `/` và chọn vai trò:** Runtime khởi động bằng Launcher, không phụ thuộc tài khoản đăng nhập. Khách quan sát mô phỏng chỉ đọc (xe minh họa, số lượng hàng chờ và tải tổng, không có booking/SOC/danh tính). Resident đăng ký hoặc đăng nhập; Operator đăng nhập bằng tài khoản được admin cấp. Các phiên role giữ token riêng trong RAM. Logout không Stop runtime; không có token Operator ẩn trong trình duyệt.
2. **Quan sát Live 3D:** Xem trạng thái 9 cổng sạc (`AC-01..03`, `DC-01..03`), công suất tải lưới, hàng chờ và đồng hồ mô phỏng chạy trực tiếp.
3. **Thử xe khách.** Trong Presentation cục bộ đang chạy, bấm **Đến trực tiếp** bên trái. Chọn mẫu xe, vùng sạc, SOC và thời gian lưu lại nếu biết. Xác nhận best effort rồi bấm **Đưa xe vào trạm**. Kiosk dùng đồng hồ của trạm và ticket riêng của lượt xe. Trong Freeze, biểu mẫu giữ lease 25 giây có gia hạn và nhả khi đóng hoặc gửi xong. Continuous tiếp tục chạy trong lúc nhập.
4. **Thao tác Cư dân.** Mở tab Đặt lịch, chọn giờ đến (có nút **Chọn giờ sớm nhất**), lấy báo giá (`POST /api/v1/resident/quotes`) rồi xác nhận. Nếu không khả thi, bấm phương án thay thế để tự tính lại; chỉ phương án khả thi mới có nút xác nhận. Form giới hạn 12 giờ kể từ đồng hồ trạm và không vượt cuối run. Theo dõi, đổi hoặc huỷ lịch từ Resident Panel. Freeze giữ lease khi tương tác; Continuous để đồng hồ tiếp tục chạy.
5. **Thao tác Vận hành & AI Copilot.** Chuyển sang Operator Panel (Tổng quan, Phiên & Lịch, Cảnh báo & Duyệt HITL, AI Copilot). Xem nguồn booking, nhãn **Best effort – không cam kết**, đầu nối AC/DC, timeline, nhật ký quyết định và phê duyệt HITL. Có thể mở rộng bảng hoặc bấm trụ/xe để xem chi tiết.
6. **So sánh chính sách với Battle Mode.** Nhấn **Battle Mode** trên thanh vai trò hoặc **Mở Battle Mode** trong bảng Operator (cả run đã hoàn tất nếu snapshot được xác minh), chọn kịch bản (`hybrid_evening` hoặc `hybrid_power_drop`) và 2 policy khác nhau (ví dụ `B0` vs `M3a`) để chạy 2 mô phỏng độc lập và đối chiếu KPI mà không ảnh hưởng trạng thái Live. Đóng Kiosk hoặc chờ thao tác đang xử lý trước khi mở. **Reset mô phỏng** trong bảng Operator yêu cầu xác nhận, kết thúc booking đang hoạt động của run cũ, giữ lịch sử/tài khoản và tạo run mới trên cùng DB; Launcher tự xác minh UUID mới. Không reset khi Battle đang tính.

**Sạc xe khách.** Kiosk và xe walk-in từ kịch bản dùng cùng cơ chế best effort. Xe có thể chờ, giảm công suất hoặc rời khi SOC còn dưới mục tiêu. Trạm chỉ nhận thêm xe khi dự báo với policy và Guard hiện hành giữ được các cam kết đã xác nhận. S9 có 3 ô chờ dùng chung cho mọi xe. Nếu đã đầy, khách cần chờ sẽ bị từ chối. Khi khách để trống giờ rời, giao diện hiển thị **Không khai báo giờ rời** và bộ mô phỏng dùng mốc kết thúc run làm giới hạn kỹ thuật. Ticket chỉ đọc được trạng thái lượt xe của chính nó trong run hiện tại.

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
