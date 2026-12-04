# ChargePilot — G7.1 PostgreSQL-only infrastructure checkpoint

- **Baseline:** mirror `86d10abad09206983dad6dcd90b9d49ef797a175` + Human-applied G7.0 design patch.
- **Scope:** G7.1 only; PostgreSQL isolated local checkpoint (one run EVER, no shared run scope/public deployment). G7.0 review accepted starting isolated implementation, Human authorized implementation; ADR-023 remains Proposed.
- **v1 mirror status:** G7_1_READY_FOR_HUMAN_VALIDATION · HANDOFF_READY at the end of the mirror pass. The local remediation and its evidence are in §5. Sections 1–4 retain the mirror implementation, verification, and handoff history.

## 1. Implementation

- Runtime/backend manifest pins psycopg and psycopg-binary. Engine is PostgreSQL+psycopg only: explicit URL, alias normalization, bounded pooled connections, pre-ping, connection timeout; no SQLite fallback or connection during Settings/OpenAPI import.
- Alembic 0001–0005 rewritten for **fresh PostgreSQL lineage** (native JSONB/TIMESTAMPTZ, direct DDL, three partial unique indexes). 0006 defines temporary singleton `runs` with PK run_id, unique+CHECK single_use_slot=1, random fence, status and timestamps. Historical 0003–0005 migration behavior remains covered on fixture schemas.
- Online Alembic target guard: generated test schema plus dedicated role/DB, or explicit development + G7_ISOLATED_CHECKPOINT + local URL + head only, fresh public schema or already-current head. Refuses historical nonempty/non-head PG or product downgrade. No existing SQLite/PG records migrated; 0006-to-future-head transition must update this guard at G7.2, not silently permit old installations.
- Repository native PostgreSQL ON CONFLICT for traces/events; exact SQLSTATE 23505 plus constraint names for booking, receipt, proposal and consent conflicts. Foreign key/other database integrity errors propagate. Existing idempotency receipt still globally keyed; exact PK collision becomes generic 409, no other resident's receipt disclosure. G7.4 handles scope and receipt redesign.
- Actual startup rejects production/non-interactive outside a verified explicit isolated test schema. Interactive run requires explicit G7 flag, demo and loopback; URL cannot redirect to another host/DB/schema via query. Check actual DB/role/public schema, reject admin role. Acquire session advisory lock keyed by stable schema (public for product), independent of run ID, on separate NullPool connection. Check all expected tables/head and emptiness, commit singleton marker **before seed or runtime writes**. Activate only after startup succeeds; terminal marker persists, failed startup/crash cannot reuse. Dedicated session held until shutdown; request guard rejects non-loopback/proxy HTTP/WS even on accidental wider bind. Supported launch commands use `--no-proxy-headers`.
- Local PostgreSQL 16 Compose services: named persistent Showcase volume; separate tmpfs test service, dedicated unprivileged test role. Backend on host loopback only, Docker CMD no auto-migrate. Test/eval fixture uses explicit TEST_DATABASE_URL, random isolated schema per process/case, Alembic, cleanup of exactly created schema; never .env DB. AI-1 eval harness migrated minimally to keep active regression runnable without changing its scenarios or frozen evidence.
- README/AGENTS/PROJECT_CONTEXT describe interim checkpoint, not final multi-run product. No changes to simulator math, optimizer, Guard, AI consent/policy, public API or frontend contracts. Remaining historical/current-state documentation and measurement scripts (e.g. scripts/measure_showcase.py) cleanup belongs to G7.5. Do not run historical SQLite-specific benchmark scripts now; do not regenerate frozen evidence.

## 2. Test evidence

Execution: Python 3.12 in pinned backend and separate minimal simulator environments; real PostgreSQL **16.2**, ephemeral cluster on loopback with restricted test and app roles. Docker daemon unavailable.

| Check | Result |
|---|---|
| Focused final PG migration, config, repository errors, run claim, Interactive Scenario, and two corrected AI-1 fixtures | **PASS — 54 tests** |
| Full backend regression | **PASS — 1134/1134**, real PostgreSQL (232.93 s) |
| Eval regression (separate actual PostgreSQL schemas; no live LLM) | **PASS — 30/30** (69.84 s) |
| Minimal simulator profile tests (separate venv) | **PASS — 180/180** |
| Product Uvicorn smoke (real PG, actual development lifespan, loopback) | **PASS**: migrate base→0006, /health 200, /ready 200 (config/database ok), graceful shutdown status stopped; attempted second startup exited failure, committed marker retained. |
| Historical PG migration guard | **PASS**: disposable database containing legacy_record with id=123 refused upgrade; value unchanged. No actual Human DB touched. |
| Alembic migration parity / downgrade-to-base / intermediate 0003–0005 semantics / JSONB+TIMESTAMPTZ / partial index presence / UTC-naive rejection | **PASS** in focused regression (test-only schema). |
| True concurrent transactions and claim | **PASS**: two booking writes → one success/one exact partial-index collision; two claimers → one owner; forced owner connection close leaves committed marker and refuses third claim. |
| Direct-loopback HTTP and WS fail-closed / cross-resident idempotency / unsafe PG URL rejection | **PASS** focused regression. |
| Ruff lint/format, docs, OpenAPI export / generated frontend API type | **PASS**; OpenAPI and generated schema unchanged; 275 files formatted. |
| Dependency profiles | **PASS** backend and separate minimal simulator profile. |
| Offline agent dataset + template smoke | **PASS**; template 10/10 stub cases, not live LLM. |
| Frontend unit regression (extra, Node 24.22.3 rather than project Node 22) | **PASS — 107/107**; actual browser/build/Docker not run. |
| Incremental patch application against clean mirror + G7.0 | **PASS**; 35 modified + 5 new paths, byte comparison and reverse-check; G7.0 design/index unchanged. |
| Compose structural YAML parse | **PASS** (not Docker execution). |
| Real Docker Compose start, Docker image smoke, CI runner/provisioning | **NOT_RUN**; no Docker daemon; CI workflow unchanged (separate explicit approval for backend provisioning). Old Docker smoke expects production and will fail by design; do not push to deploy-enabled product refs. |
| Actual Human data inventory, backup/checksum/restore, Human local test | **NOT_RUN**; no access to local DB. |
| Real LLM, browser/UI end-to-end, performance finalization | **NOT_RUN**; outside G7.1 scope; G7.6 includes deferred G6-C.4. |

First regression checkpoint: 1125 PASS, 2 FAIL; PostgreSQL correctly rejected two fake IDs longer than declared VARCHAR(32). Shortened only those test IDs, no widened product schema or changed business logic. Earlier eval 29 PASS, 1 FAIL (explicit test schema marker missing in benchmark chat lifespan); fixture now supplies marker and restores environment, final eval rerun 30/30 PASS.

## 3. Independent review

- G7.0 independent reviewer: ACCEPTED_FOR_G7.1_ISOLATED_IMPLEMENTATION; authorize only this isolated implementation, no ADR acceptance/no migration of historical data.
- G7.1 initial source review: CHANGES_REQUIRED, P1 global idempotency PK conflict would have returned HTTP 500; P1 checkpoint DB URL could redirect to nonlocal DB. Corrected exact PK mapping with regression and local-only URL + identity + query guards; added direct HTTP/WS guard and online migration target guard.
- Re-review: both P1 addressed, no new P1 on supported direct loopback configuration. Do not interpret this as independent final gate acceptance. No changes to protected source or frozen evidence. Runtime lock-liveness/fence checks for every operational write/REST/WS/SSE are deferred G7.4; committed singleton prevents a second cooperating owner even after lock loss. The implementation does not claim full shared run isolation or authoritative lock-liveness readiness. Supported environment must not set libpq PGHOSTADDR/PGSERVICE/PGOPTIONS overrides or use SSH tunneling/proxy for the DB. Human controls the actual local host and credentials.
- Docker/CI/Human verification and inventory still pending. Gate cannot be marked ACCEPTED by author.

## 4. Human handoff

1. Apply incremental G7.1 patch after G7.0 (dry-run `git apply --check`), install updated backend profile, use README §4 to provision PostgreSQL test service or equivalent local PG. Run `make test`, `make eval-test`, `make docs-check-product`, `make openapi-check`; use dedicated test role/DB.
2. Inventory and backup all historical SQLite files including WAL/SHM and any existing managed PG, confirm counts/types/retention; no PII, secret DB URL, backups or real DB files in mirror. Do not delete or import these files, use only fresh DB.
3. Test local Showcase once, verify /ready and graceful stop. New run needs fresh **different DB**, not marker deletion. G7.4 removes temporary restriction after scoped persistence.
4. Human can push verified source patch to non-deploying mirror for new context. Do not push/merge/deploy on production/develop refs. Independent final review/Human acceptance before G7.2. Confirm CI backend provisioning permission; full Docker integration G7.6.

Rollback: preserve prior accepted SQLite ref and original files untouched; no automatic database conversion, downgrade/reset, or data deletion. Archive/discard only disposable isolated test/checkpoint resources with Human approval.

## 5. Remediation v2 trên cây local Human

### 5.1 Takeover và nguyên nhân

- Checkout local `feature/demo-showcase` tại `b05054f53b039434cfefcf46fb4a89ad882a4430`. Hai patch G7.0/G7.1 đã hiện diện dưới dạng dirty changes khi tiếp quản (36 tracked paths đổi, 7 mục untracked trong `git status --short`, diff check exit 0). Checkpoint mirror cũ hơn trạng thái local, phân loại `RECOVERABLE`. Không có xung đột khóa.
- Commit local `b05054f` thay cả hai YAML. Working tree, index và HEAD khớp từng blob và đều tracked. Parent của `b05054f` còn đúng hai blob đã đọc từ mirror `86d10ab`. Commit mirror vắng trong object store local. Chưa xác minh vì sao mirror được mô tả là đồng nhất dù khác nội dung.
- `src/services/catalog.py` dùng `CONFIG_DIR` tính từ đường dẫn module và cache hai loader trong tiến trình. Không có env override cho hai file này. Trước sửa, tập trung trên checkout local và PostgreSQL test thật tái hiện đúng 22/22 lỗi backend (exit 1, 158 deselected, 2.00 s). Eval với catalog sản phẩm tái hiện 81 lỗi (exit 1), gồm 55 `selected_vehicle` và 26 `expected.vehicle_model`, tất cả trỏ `DEMO-60`. Không có lỗi DB trong tập trung này.
- Venv `.simulator` đã có stack nghiên cứu ngoài manifest. Log của Human ghi xung đột `pandapower 3.5.6` yêu cầu `numpy<2.5` với pin `numpy==2.5.5`. Trình cài v1 chạy pip rồi mới phát hiện môi trường sai. Hai venv mới dùng Python 3.12.3 và không kế thừa system site-packages.

| File cấu hình sản phẩm | Blob HEAD local | Blob parent local và mirror | SHA-256 local lúc takeover |
|---|---|---|---|
| `config/vehicles.yaml` | `5c7d2a377792cc2be325c70f845344563874f4a2` | `97cb85758079309d6fc6a05ce19e82a7b66053aa` | `68d16a96f47ed495d652e74018d49d4fe4a80cec4c07d384eec85bfb6347b2b2` |
| `config/tariff.yaml` | `00796278729996559a318fbbe98447a398b70412` | `69b48a54c793864971d957b78d2368b385c284b5` | `5112863f7100a893eb7374f1986e9395260d88316e863cddf568c582fb1e0111` |

Nguồn đối chiếu [catalog xe trên mirror](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/86d10abad09206983dad6dcd90b9d49ef797a175/config/vehicles.yaml) và [biểu giá trên mirror](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/86d10abad09206983dad6dcd90b9d49ef797a175/config/tariff.yaml), theo hash Human cung cấp và `git rev-parse HEAD^:<path>` trên local.

### 5.2 Thay đổi R1–R4

| Mục | Cách sửa và phạm vi |
|---|---|
| R1 · 12 backend failures | [DEMO-60 v1](../../tests/fixtures/catalog/demo-60.v1.yaml) khai 60.0 kWh, AC 11 kW và provenance synthetic. Fixture function-scoped thêm một model tại seam đọc YAML trong bộ nhớ. Loader thật vẫn validate, cache catalog/persona được xóa trước/sau, runtime reset theo scope. Với test lifespan, fixture bắt đầu trước khi dựng app. Public API kiểm đúng ba model `VF3`, `VF8_NEW_2026`, `VF9_123` và energy endpoint từ chối `DEMO-60`. FR3, booking, HITL, reject không ghi DB và vòng đời Copilot giữ assertions cũ. |
| R2 · 10 backend failures | [TOU v1](../../tests/fixtures/catalog/tariff-tou.v1.yaml) cấp giá giả lập 1.200/2.000/3.500 VND/kWh và off-peak 22:00–04:00. WHAT-IF nhận tariff qua tham số runtime và giữ oracle tính tay cho chi phí, hiệu suất, kWh, tải và SLA. Kiểm KPI với 16:00 và 12:00 UTC chuyển thành 23:00 và 19:00 giờ trạm. Kiểm riêng biểu giá sản phẩm 1.620/2.700/4.212 VND/kWh, bốn khung tại 00:00/06:00/17:30/22:30 và giá đủ 1.440 phút. Đây là kiểm cấu hình hiện hành, giá trị pháp lý của nguồn chưa xác minh trong gate này. |
| R3 · 2 eval failures | `--legacy-fixture` chỉ bind trong tiến trình eval và dùng cùng YAML DEMO-60 cho validator và graph. Flag buộc mock provider khi chạy graph, còn `--offline` chỉ validate. CLI trả provenance trong summary/report. Test subprocess xác nhận 55/55 record được chấm, nhãn xấu vẫn fail và catalog sản phẩm mặc định từ chối tất cả 81 tham chiếu lịch sử. Make và một lệnh Agent eval trong CI truyền flag; CI provisioning và deploy triggers giữ theo checkpoint trước. Dataset, thresholds và AI-1 G4 fixture được giữ. |
| R4 · Cài dependency | Installer tái sử dụng danh sách forbidden của verifier để chặn extras trước khi chạy pip và hướng dẫn tạo venv mới. Package đúng tên nhưng khác version được phép cài đúng pin. Hai tests kiểm pip chưa được gọi khi thấy extras và version cũ đúng tên không bị chặn. README hướng dẫn dùng venv mới hoặc backend profile đã được xác nhận. |

Các file remediation gồm `tests/conftest.py`, hai YAML trong `tests/fixtures/catalog/`, ba file API (`test_contract.py`, `test_flows.py`, `test_unified_copilot.py`), ba file chat (`test_agent_modes.py`, `test_charging_tools.py`, `test_hitl.py`), `test_catalog.py`, `test_what_if.py`, `test_simulator_contracts.py`, `test_dependency_constraints.py`, `eval/run_agent_eval.py`, `eval/tests/test_eval_scripts.py`, `eval/README.md`, `scripts/dependencies.py`, `README.md`, `Makefile`, một dòng lệnh eval trong `.github/workflows/ci.yml`, report và HANDOFF. Mã ứng dụng, Alembic, solver, Guard, dependency pins và frontend không có thay đổi mới từ remediation.

### 5.3 Bằng chứng local v1 và v2

Kết quả dưới đây đo trên checkout của Human. Bằng chứng PostgreSQL 16.2 của mirror nằm ở §2.

| Cổng | Local v1 (log Human) | Local v2 (Codex tự kiểm) |
|---|---|---|
| Backend dependency | FAIL trên `.simulator` có package nghiên cứu | PASS, install exit 0 (37.76 s), check exit 0 (0.76 s), Python 3.12.3, venv mới |
| Docker Compose test PostgreSQL | Healthy sau khi daemon chạy | PASS, Docker Desktop 4.98.0, Engine 29.9.2, `postgres:16` chạy PostgreSQL 16.16 thật. Test profile Healthy, `127.0.0.1:55432`. Role và DB `chargepilot_test`, role không có SUPERUSER/CREATEDB/CREATEROLE, có CREATE trên DB và không có CREATE trên public. Schema sinh ngẫu nhiên migrate đến 0006. Còn 0 schema test sau khi hoàn tất. |
| R1–R4 tập trung | 22 backend + 2 eval failures trong full suites | PASS, 199 ca trên các file bị ảnh hưởng (exit 0, 46.86 s), gồm toàn bộ 24 ca cũ. FR3 chạy riêng 1/1 (0.25 s) và thứ tự đảo synthetic → product 4/4 (0.28 s), cùng exit 0. Test loại DEMO-60 sau khi fixture teardown được chạy trong nhóm PG bên dưới. |
| PostgreSQL tập trung | Không có lỗi PG trong danh sách 22 ca | PASS, 82 ca (exit 0, 16.41 s), gồm migration parity, JSONB/TIMESTAMPTZ, UTC, partial indexes, ON CONFLICT, tranh chấp booking/claim qua hai kết nối, crash/no reuse, idempotency, local HTTP/WS và runtime Interactive. |
| Full backend | 1.112 PASS, 22 FAIL (177.73 s) | PASS **1.141/1.141** (exit 0, 171.56 s), tăng 7 ca |
| Full eval | 28 PASS, 2 FAIL (39.71 s) | PASS **31/31** (exit 0, 38.07 s), tăng 1 ca. AI-1 G4 giữ PostgreSQL fixture, template smoke chạy trong suite. |
| F1 dataset và mock | Dataset mismatch 81 tham chiếu | PASS 55 ca offline (exit 0, 0.29 s) và 55 ca mock (exit 0, 2.73 s), mọi ngưỡng fixture đạt. LLM thật `NOT_RUN`. |
| Minimal simulator | NOT_RUN trong log Human | PASS, profile install exit 0 (15.56 s), check exit 0 (0.44 s), **180/180** (exit 0, 8.28 s). Kiểm không import được psycopg, FastAPI, SQLAlchemy, LangGraph. |
| Ruff / format / diff check | NOT_RUN trong log Human | PASS, từng lệnh exit 0, format check 41 file Python dirty/untracked, Ruff 0.17.6 |
| Docs | PASS, 51 guidebook + 25 product (181 product links, 619 repo paths) | PASS, exit 0, 51 guidebook + 25 product, 131 guide links, 184 product links, 7 anchors, 617 declared repo paths |
| OpenAPI check, export và gen API | NOT_RUN trong log Human | PASS, từng lệnh exit 0. OpenAPI JSON và TypeScript schema byte-identical trước/sau. |
| Frontend unit | NOT_RUN trong log Human | PASS **107/107** trên 22 file (exit 0, 8.62 s), Node 22.23.5 và npm 10.9.9. |
| Showcase Uvicorn thật | NOT_RUN | PASS, exit 0 cho smoke (14.87 s), PostgreSQL 16.16 ở container riêng, role app không có quyền quản trị, head 0006. |
| Docker image/CI, browser/build, live LLM | NOT_RUN | NOT_RUN. CI backend chưa cấp `TEST_DATABASE_URL` và Docker image smoke cũ dùng production. |

Sandbox chặn DNS và kết nối loopback lúc đầu. Cài pin thành công sau khi chạy với quyền phù hợp. Với `check` trong sandbox, đặt `PIP_CACHE_DIR` ở thư mục tạm ghi được vì verifier coi warning thư mục cache pip là lỗi. Cảnh báo pytest-asyncio chưa đặt loop scope và anyio về `CallSpec2` vẫn xuất hiện, không tạo ca fail hoặc skip.

Smoke chạy Uvicorn 1 worker, `--host 127.0.0.1 --no-proxy-headers`, `hybrid_9port`, `typical_day`, `M3a`, mock LLM và dữ liệu sản phẩm. `/health`, `/ready`, danh mục xe, biểu giá, persona session và `/auth/me` đều 200. HTTP có proxy header và persona với Host/Origin ngoài loopback đều 403. `SIGTERM` hoàn tất application shutdown (process status -15) và marker chuyển `active` → `stopped`. Lần start thứ hai với run ID khác exit 3, row marker giống hệt sau shutdown. Alembic exit 1 và Uvicorn exit 3 trên DB disposable khác có sentinel `123`, sentinel còn nguyên. Container smoke đã dọn, container test còn Healthy.

### 5.4 Tái lập trên local

```bash
VENV_ROOT=$(mktemp -d /tmp/chargepilot-g71.XXXXXX)
python3.12 -m venv "$VENV_ROOT/backend"
python3.12 -m venv "$VENV_ROOT/simulator"
export PIP_CACHE_DIR="$VENV_ROOT/pip-cache"
BACKEND_PY="$VENV_ROOT/backend/bin/python"
SIM_PY="$VENV_ROOT/simulator/bin/python"
"$BACKEND_PY" scripts/dependencies.py install backend
"$BACKEND_PY" scripts/dependencies.py check backend

docker compose --env-file /dev/null --profile test up -d --wait postgres-test
unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGOPTIONS
export TEST_DATABASE_URL='postgresql+psycopg://chargepilot_test:chargepilot_test_only@127.0.0.1:55432/chargepilot_test'
export OPENAI_API_KEY='' LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false
"$BACKEND_PY" -m pytest tests/test_db/ tests/test_services/test_repository_booking_errors.py -q --tb=short
"$BACKEND_PY" -m pytest tests/ -q --tb=short
make eval-test PYTHON="$BACKEND_PY"
make eval-agent PYTHON="$BACKEND_PY"
"$BACKEND_PY" eval/run_agent_eval.py --legacy-fixture --out "$VENV_ROOT/agent-mock"

"$SIM_PY" scripts/dependencies.py install simulator
"$SIM_PY" scripts/dependencies.py check simulator
"$SIM_PY" -m pytest src/simulator/tests -q --tb=short
"$VENV_ROOT/backend/bin/ruff" check src/ tests/ migrations/ scripts/pg_test_schema.py eval/ai1/run_g4_eval.py
git ls-files -m -o --exclude-standard -z -- '*.py' | xargs -0 "$VENV_ROOT/backend/bin/ruff" format --check
"$BACKEND_PY" scripts/check_docs.py --all
"$BACKEND_PY" scripts/export_openapi.py --check
npm --prefix frontend run gen:api
npm --prefix frontend test
git diff --check
```

Transcript, báo cáo mock và script smoke của lượt này nằm tại `/tmp/chargepilot-g71.TzCM23/`. Lặp smoke theo [Quick Start README §4](../../README.md#4-khởi-chạy-nhanh-quick-start) với DB mới, role app riêng và Uvicorn loopback.

### 5.5 Toàn vẹn và việc tiếp theo

- SHA-256 sau remediation khớp cả hai giá trị lúc tiếp quản ở §5.1. Check với HEAD trên hai YAML, datasets, thresholds, frozen evidence và simulator golden đi qua. SHA-256 dataset F1 `a1b2cec5071c73ded22c0558ec039119dc84e746030029e401a3592b9f0ad092`. SHA-256 thresholds `00adf51bee2fdd9020d1f5d06850a150d098b67a1c09292470ddba3d6e6611b6`.
- Kiểm kê chỉ đọc theo tên/metadata trong workspace không tìm thấy SQLite/WAL/SHM hoặc PG data directory theo mẫu kiểm. Compose inventory của P-019 chỉ thấy service test, không thấy volume mang nhãn dự án. Backup, checksum và diễn tập restore dữ liệu lịch sử ngoài phạm vi đó chờ Human trước bất kỳ migration/import nào.
- `G7_1_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Human làm review độc lập và quyết nghiệm thu. CI provisioning và Docker image smoke còn thiếu. Catalog IDs, biểu giá tuần, shared run scope/fencing và tích hợp G7.2–G7.6 nằm ở các gate được duyệt riêng.
