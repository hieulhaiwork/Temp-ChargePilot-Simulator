# ChargePilot (P-019) — G7.5: Final cleanup, CI PostgreSQL, documentation & evidence governance

**Lệnh triển khai của Human Supervisor — 04/12/2026.** Human đã phê duyệt G7.4 (bao gồm B2 hotfix mất advisory lock) và cho phép bắt đầu G7.5. Thực hiện trên workspace P-019 hiện hành, không triển khai G7.6. Đây là nhiệm vụ implementation + verification; agent thực thi không tự đóng dấu independent review.

## 0. Baseline, phạm vi và nguồn sự thật

Mirror đã được reviewer đối chiếu: [Temp-ChargePilot-Simulator @ ea27fba](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/ea27fba16c57d27f3473d217e65e071593910c3f). Đây là snapshot nội dung, không nhất thiết là HEAD Git trên máy Human. Không checkout/reset local để ép SHA trùng mirror. G7.4 cuối cùng được Human chấp nhận sau khi hotfix fence/rollback/stream đã được kiểm chứng. Reviewer độc lập trước đó kiểm tra 1.200 backend, 78 focused, 37 eval, 183 minimal simulator; thử HTTP PUT rollback 409 và SSE kết thúc bằng PostgreSQL 16.2 + Uvicorn thật; 0 schema test còn lại. Báo cáo Codex trước đó: 145 lifecycle/fence, 1.200 backend, 37 eval, 183 simulator, 111 frontend, 4 nhóm F1 mỗi nhóm 55 case, 16 benchmark, build 18/18, checksum PASS; 10/10 lần tái hiện ca lỗi đã sửa. Các con số là mốc so sánh, không phải kết quả G7.5. Live LLM, public deployment và CI remote chưa được xác nhận ở G7.4.

### 0.1. Takeover bắt buộc

1. Đọc `AGENTS.md`, `docs/handoff/HANDOFF.md` (checkpoint + lock), G7.5 trong `docs/handoff/PRODUCT_FINALIZATION_G7_DESIGN.md`, ADR-023, các report G7.1–G7.4B2, `PROJECT_CONTEXT.md` và `docs/FEATURE_REGISTRY.md`. Đọc AGENTS thư mục nếu đụng vùng đó. Dùng Git/code là nguồn sự thật.
2. Chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`. Ghi baseline thực tế. Đối chiếu local với snapshot đã chấp nhận (không giả định cùng HEAD). Không bỏ qua thay đổi chưa commit, không xóa công việc người khác. Phân loại MINOR/RECOVERABLE/BLOCKING theo handoff.
3. Ghi approval G7.4 và phạm vi G7.5 ở checkpoint, nhận edit lock theo protocol đang có. Nếu lock thuộc tác vụ còn sống hoặc chênh lệch làm mất bất biến: báo Human. Các việc routine trong phạm vi gate thực hiện luôn, không hỏi lại.
4. Ghi danh sách các file evidence/history cần bảo toàn và SHA-256 **trước khi sửa**; dùng byte thực tế, ghi riêng hash của HANDOFF trước tái cấu trúc. Tạo artifacts/log tạm riêng ngoài repo hoặc đúng đường dẫn ignored. Không dump .env, JWT, credential, AI-log, raw personal data.

### 0.2. Được phép / không được phép

G7.5 = bỏ residue runtime/compat của SQLite và YAML business cũ; đưa setup/eval/measurement/CI về PostgreSQL thật; giữ manifest dependency duy nhất; chỉnh current docs theo trạng thái thật; tổ chức tài liệu, handoff và evidence thành các bản tóm tắt dễ quét theo file, phase, contribution. Mọi thay đổi có bằng chứng tiêu dùng thực tế, test và lý do.

- **Không** đổi kiến trúc G7.4: một Primary Live Runtime, một worker; account + owned vehicles bền giữa run, operational state có run scope, station chung trong run, auth thật, operator bootstrap giới hạn loopback, expected-run fence, rollback mất quyền, SSE/WS lifecycle. Không public/managed DB, không tự mở security gate production, không restore persona passwordless, không reset/copy dữ liệu người dùng. ADR-023 Proposed cho tới khi Human duyệt riêng.
- Không đổi thuật toán, physics, optimizer B0/M2b/M3a/M3b, charging curves VF3/VF8/VF9, tariff semantics, Guard, AI-1 consent/CAS/ownership/recovery, AI-4 read-only, Battle isolation, freeze baseline hoặc simulator DB-free. Không chỉnh schema chỉ để clean; nếu thấy cần một revision vì consumer đã biến mất, đưa vào deferred decision, không tự ALTER/DROP ở gate này. Không làm G7.6/perf acceptance/public hosting.
- Không đổi tên/di chuyển database hoặc volume product đang dùng, không sửa .env thực, không load/export secrets. Chỉ thao tác schema/containers test tự tạo và có ownership rõ. Không đọc/copy AI-log riêng hoặc sửa lịch sử BTC/hook. Không commit/push/stage/PR/merge/deploy/trigger remote CI hoặc đổi trigger deploy, branch protection, runner labels. Không git reset/clean/stash/restore làm mất thay đổi.
- Frozen benchmark JSON/manifest, replay JSON/public artifact, raw evidence và báo cáo lịch sử giữ byte-identical. Lịch sử SQLite trong Git/migration cũ/negative test/fixture nghiên cứu là hợp lệ. Không xóa replay asset hoặc sửa Battle provenance Docker để giả lập Git; phần đó có decision/G7.6 riêng.
- Không "sửa" test bằng skip/xfail/relax assert, giảm coverage, chỉnh kỳ vọng frozen hoặc fake PASS. Mỗi test xóa/thay phải có mapping coverage. Tận dụng code/test đang có; tránh tạo hàng loạt wrapper/duplicate suite.

## 1. Checkpoint G7.5-1 — Audit & runtime/compat cleanup

### 1.1. Inventory trước khi xóa

Tìm toàn bộ consumer qua tracked paths và imports (không scan .env/.ai-log/venv/node_modules). Ví dụ:

```bash
git grep -n -i -E 'sqlite|station\.db|demo_personas|DemoPersona|DemoSessionRequest|/demo/personas|/demo/session|config/vehicles\.yaml|config/tariff\.yaml|chroma_persist_dir|simulator_backend' -- src config scripts eval tests frontend docs .github Dockerfile docker-compose.yml render.yaml Makefile README.md AGENTS.md PROJECT_CONTEXT.md .env.example
```

Giới hạn output evidence: phân loại path, dòng, consumer; không copy toàn bộ historical logs. Bảng inventory có disposition: REMOVE_DEAD, REPLACE_RUNTIME, KEEP_EXPLICIT_FIXTURE, KEEP_HISTORICAL, KEEP_NEGATIVE_TEST, KEEP_PRODUCT. Ghi path mới nếu move. Không áp dụng blanket grep-to-zero cho docs/history.

### 1.2. Candidate residue từ independent audit (xác minh trước khi sửa)

- `src/services/catalog.py`: loader `load_demo_personas()` và imports liên quan. `src/models/api.py`: `DemoPersonaId`, `DemoPersona`, `DemoSessionRequest`. `config/demo_personas.yaml`: kiểm tra consumer hiện hành. Nếu thật sự không còn route/client/runtime/test có ý nghĩa, bỏ dead contract + loader + config; regen snapshot nếu thay đổi hợp đồng hiện hành. **Không** xóa `local_demo_personas_enabled` theo tên một cách mù quáng: hàm này hiện là security gate loopback thật, được dùng bởi main/demo/auth. Nếu cần rename để rõ nghĩa, cập nhật tất cả caller/test/documentation atomically, giữ chính xác semantics, ưu tiên tránh churn. Không động credential/local operator bootstrap.
- `config/vehicles.yaml`, `config/tariff.yaml`: cũ nhưng vẫn là fixture lịch sử được dùng tường minh bởi `eval/vehicle_catalog_fixtures.py`. Xác định mọi consumer, fingerprint và path contract. Ưu tiên relocate nguyên bytes sang thư mục fixture lịch sử của eval (ví dụ `eval/fixtures/historical/`), cập nhật fixture paths/test/docs active, chỉ nếu không làm sai provenance/checksum/packaged evidence. Nếu việc move phá provenance, giữ nguyên path và ghi rõ historical-only; không giữ implicit runtime fallback. Không sửa giá/vehicle definitions, không biến YAML cũ thành catalog product. `config/seeds/vehicle_models.v1.yaml`, `config/seeds/tariffs.v1.yaml`, explicit seed scripts và station/scenario/negotiation config là hợp lệ. Fixture `tests/fixtures/catalog/demo-60.v1.yaml` vẫn cần cho legacy F1. Giữ canonical alias có consumer.
- Rà `src/config.py` về setting không còn consumer (ví dụ `simulator_backend` còn acnsim, `chroma_persist_dir`); chỉ xóa nếu proven unused, kể cả direct env/tests/docs. Không tự đổi setting active/station_engine. Không xóa migration lịch sử, constraint/single_use_slot hoặc field users.vehicle_model chỉ vì tên legacy; xác minh còn consumer compatibility có chủ đích.
- Sửa stale comments và docstring ở active code/scripts (ví dụ `src/db/__init__.py`, `src/services/decision_trace.py`, `src/llm_chat/graph.py`, `src/models/station.py`, `scripts/setup.sh`, Makefile) để giải thích invariant hiện tại, không sửa unrelated code.
- SQLite negative migration/test và các architecture assertions cấm SQLite phải giữ. Không sửa Alembic history; head phải giữ nguyên so với accepted G7.4. Nếu test đang dùng SQLite cho tác vụ DB bắt buộc, thay bằng PostgreSQL fixture thật, kiểm behavior tương đương.
- Dependency: `requirements.txt` + `scripts/dependencies.py` là duy nhất; không thêm requirements thứ hai hay pip install ev2gym full transitives. Không nâng pin ngoài scope. Không dùng venv .simulator để kết luận backend pass; pin/profile check đúng env backend riêng và minimal simulator riêng. Không xóa .simulator hay package của Human.

**Checkpoint:** báo inventory + diff nhỏ gọn, chạy test bị ảnh hưởng, `git diff --check`; không chuyển gate khác.

## 2. Checkpoint G7.5-2 — CI thực sự dùng PostgreSQL (không false green)

Independent audit: `.github/workflows/ci.yml` backend đang chạy `pytest tests/` nhưng không provision PostgreSQL/tạo `TEST_DATABASE_URL`; docker-smoke dùng `APP_ENV=production` (bị startup từ chối), container cố định app, SQLite-era assumption auto migrate, không expected-run header. `render.yaml` còn URL SQLite literal. Vì vậy cần sửa CI trước final release gate.

### 2.1. Backend job (giữ job ID `backend`, không nhân đôi thành backend-postgresql)

- Giữ nguyên push/pull_request/workflow_dispatch triggers, concurrency, label self-hosted team-19, dependency graph/name required job, deploy condition/push/escalation. Frontend và simulator vẫn độc lập. Không sửa deploy step/container registry/hook.
- Self-hosted runner Ubuntu có Docker, dùng dedicated disposable `postgres-test` (xem `docker-compose.yml`, `docker/postgres-test-init.sql`). Không dùng service DB product. Tạo Compose project name **riêng từng run/attempt/job**; chỉ start đúng service test, `--env-file /dev/null` hoặc cơ chế loại .env rõ ràng, `--profile test`, chờ health. Dùng cổng loopback động (`POSTGRES_TEST_PORT=0` nếu Compose phiên bản hỗ trợ; lấy port thật từ `docker compose ... port postgres-test 5432`; nếu không hỗ trợ dùng cách cấp cổng an toàn được verify). Không dùng toàn interface, không đụng port product. Xác minh unique ownership trước cleanup kể cả khi cancel/lỗi.
- `TEST_DATABASE_URL=postgresql+psycopg://chargepilot_test:chargepilot_test_only@127.0.0.1:<actual-port>/chargepilot_test` (verify password/role trong init SQL). Xuất env đúng cho job qua GITHUB_ENV, không in hoặc ghi credential thực. Test role non-superuser/createdb/createrole, DB identity check; reuse `scripts/pg_test_schema.py`/fixtures hiện hành để tạo `cp_test_<uuid hex>`, migrate head, drop chính schema tạo. Product DB URL không được dùng cho test, không fallback nếu TEST_DATABASE_URL thiếu. Không in docker compose config toàn bộ env.
- Venv unique tại RUNNER_TEMP như hiện tại, `scripts/dependencies.py install backend` và `check backend`. Ensure pytest/session không đọc fallback .env product, dùng env clean/test mock/offline; bảo đảm secret inherited (provider keys, endpoint override, LangSmith tracing) không gây external calls. Không sử dụng secret thật. `OPENAI_API_KEY=""` cho eval, override mock rõ ràng. Kiểm tra isolation bằng hành vi thực tế, không disable validation.
- Migration smoke thật từ database test sạch -> head, kiểm revision/constraints, seed manifest explicit (nếu smoke cần seed), drop schema. Có thể dùng dedicated migration test hiện hành và named step tái sử dụng helper; full regression backend `pytest tests/ -q --tb=short` **một lần** trong CI, không chạy một bản duplicate backend-postgresql. `pytest eval/tests/ -q --tb=short`, F1 legacy và canonical offline (và mock graph theo verifier), template offline smoke. Kết quả F1 dataset 55 ca mỗi fixture, threshold theo tool; không gọi LLM live.
- Ruff lint/format đúng cả phạm vi G7.5 touched scripts, migrations, eval, src/tests; docs checker `--all`; OpenAPI check. Chạy dependency check minimal trong simulator job, giữ golden. Frontend giữ npm ci/gen:api/diff/lint/typecheck/test/build mặc định.
- Log output path unique (run ID/job), không ghi frozen result. Step cleanup `if: always()`: chỉ stop/remove containers/networks/volumes do job này tạo, nếu dùng volume disposable thì xác nhận tên/ownership, không `docker system prune`, global `docker image prune`, `docker compose down -v` với project mặc định, hoặc `docker rm -f app`. Kiểm leftover schema/project trước hủy và ghi summary. Không xóa venv khác.
- Nếu cần tăng timeout vì migration+full suite, cho số liệu local và chỉnh hợp lý; không che timeout hay retry test thất bại cho đến xanh. Không đổi cache/runner/deploy ngoài lý do rõ ràng.

### 2.2. Docker smoke (bắt buộc kiểm tra actual image/runtime, không build-only)

Dockerfile hiện đóng gói runtime bằng allowlist, một worker, Uvicorn 127.0.0.1 --no-proxy-headers, không auto-migrate. Giữ nguyên các invariant này. Sửa job smoke để hợp với local checkpoint hạn chế của G7.4, **không mở public startup**. Phương án ưu tiên Linux self-hosted:

1. Build image tag unique theo job, inspect image size. Khởi tạo test PG riêng cùng pattern §2.1. Dùng helper thực tế `isolated_schema(migrate=True)`, giữ lifetime của context tới cuối smoke; derive schema từ URL hoặc tên được helper sinh; seed qua loaders từ `scripts/seed_catalog.py` và `repository.seed_vehicle_catalog(url,...,test_schema=True)`, `publish_tariff_version(url,...,test_schema=True)`. Các API này đã tồn tại; không chạy CLI seed product trỏ vào schema test nếu CLI chưa hỗ trợ. Nếu cần script smoke reusable, đặt `scripts/smoke_docker_checkpoint.py` hoặc shell/Python nhỏ + helper, dùng runtime deps hoặc fresh host backend env. Có thể chạy provisioning container riêng với narrow read-only mounts đúng script helper (kiểm tra ROOT resolution, module import) và host network; **không mount cả local repo vào app smoke**, không package pytest/tests/.git để smoke giả. Dùng test env explicit và ghi cách chuẩn bị tài nguyên. Tái dùng helper, không tạo migration framework mới.
2. Chạy đúng image vừa build, **CMD chính thức**, non-root, unique container name, port loopback riêng trên Linux host network (hoặc phương án tương đương có bằng chứng vẫn giữ localhost-only). Không bind 0.0.0.0, không publish port công cộng, không thay CMD để bypass startup. `APP_ENV=test`, `APP_HOST=127.0.0.1`, `G7_ISOLATED_CHECKPOINT=true`, `CHARGEPILOT_DEMO_ENABLED=1`, `TEST_DATABASE_URL` và `DATABASE_URL` schema test, `G7_TEST_SCHEMA` đúng schema, `INTERACTIVE_SCENARIO=typical_day`, `STATION_PROFILE=hybrid_9port`, `CONTROL_LOOP_ENABLED=true`; dùng mock provider/tracing off, synthetic seed test operator (resident nếu test cần), synthetic JWT; không load .env. Xác minh exact names trong src/config.py và tests trước thực hiện. Startup phải thực sự claim run trên PG đã migrate/seed; không disable guard/domain checks để smoke chạy.
3. Poll bounded `/health` và `/ready` yêu cầu ready thật. Đọc `GET /api/v1/demo/capability` lấy run_id nonempty/running. Unauthenticated benchmark với `X-Expected-Run-ID: <run-id>` phải nhận 401; login operator qua `POST /api/v1/auth/login`, dùng Authorization + expected-run header đọc `GET /api/v1/simulation/benchmark`. Verify frozen source kind=versioned_baseline, baseline_id=backend-unified-core-frozen, version, path và đúng 100 runs (giữ asserts hiện có). Verify stale run header bị từ chối theo contract (không gọi mutation trên product). Verify package .git/.local/.simulator/.env, generated benchmark, tests không có; frozen manifest và benchmark có và checksum hợp lệ. Không fake provenance, không cố chữa live Battle trong container bằng mount Git. Full restart/Battle browser acceptance ở G7.6.
4. Dừng app trước khi drop owned test schema; verify terminalization nếu phù hợp smoke. Cleanup owned resources luôn chạy; không delete global cache/image không liên quan. Khi fail, lấy docker logs đã redact, fail job thật.
5. Local verifier phải chạy được workflow-equivalent smoke khi có Docker daemon. Nếu không có daemon/runner, ghi `NOT_RUN`, nêu lý do và command chính xác; tuyệt đối không claim Docker/CI PASS từ static YAML. Không trigger hoặc deploy remote trong gate này. Khi Human push branch sau review, CI remote là evidence riêng; không thử push main/develop trong gate vì deploy job hiện hữu.

### 2.3. Render / setup hygiene

`render.yaml`: đổi `DATABASE_URL` từ SQLite literal sang `sync: false` (không đưa secret/example password vào blueprint). Comment rõ blueprint được giữ cho triển khai về sau, hiện startup local-only, chưa phải production-ready; migration/catalog/account provision phải tường minh, không còn auto-migrate/seed product trên startup. Giữ các deployment triggers/conditions và APP_ENV=production (hiện fail closed), không đổi sang development để lách. Không kết nối Render, Vercel, managed PostgreSQL, không sửa cloud secrets. Setup shell/Makefile/.env.example/README hướng dẫn đúng local PG, explicit migrate+seed, separate test profile; không vô tình tạo/đổi tên database/volume hiện hữu (tên checkpoint chargepilot_g71 có thể giữ vì identity compatibility). Kiểm `docker compose ... config --quiet` với env test an toàn nếu daemon/CLI available, validate workflow YAML và shell scripts.

**Checkpoint:** backend CI không còn phụ thuộc DB product; actual local image smoke PASS hoặc NOT_RUN có blocker; tất cả job/deploy semantics giữ nguyên.

## 3. Checkpoint G7.5-3 — Repair active measurement / eval tooling

`scripts/measure_showcase.py` hiện vẫn tạo `sqlite://.../station.db`, lựa chọn auth persona mặc định và gọi endpoint bị xóa. Không chỉ sửa string DB URL; sửa trọn đường chạy. Đây là chuẩn bị công cụ cho G7.6, không kết luận latency acceptance ở G7.5.

- Giữ workload mục đích hiện có, không thay đổi policy/seed/scenario để số đẹp. Đọc toàn script, đối chiếu routes và auth hiện tại. Chuyển sang credential-only, bỏ passwordless persona option/branches và docs active; nếu cần nhận flag tương thích `--auth-mode credential` thì chỉ nhận credential, không âm thầm fallback persona. Cập nhật metadata rõ PostgreSQL + real credential test accounts + run scope, ASGI in-process not network/browser, fixture/provider. Không so sánh trực tiếp số SQLite/persona cũ như cùng môi trường.
- Require `TEST_DATABASE_URL` explicit và validate đúng role/database/unprivileged via existing helper. Mỗi repetition sở hữu generated schema, migrate head (đo riêng migration if original tracks), seed canonical vehicle + tariff (đo/time label riêng), start test lifespan với APP_ENV/test + local-only settings + current schema env (+ generated run ID). Ensure settings cache/module init ở đúng env, no product .env fallback, không mutate shared product database. Dùng scratch CWD; disable live/tracing, mock fixtures. Đảm bảo reset state/runtime, SQLAlchemy event listener add/remove symmetry, scope context cho direct runtime/repo calls, cleanup schema ngay cả failure. Không reuse schema có data giữa repetition; không cleanup bằng wildcard.
- Resident login phải có owned vehicle hợp lệ theo current contract; sử dụng synthetic test user+vehicle (VF3 nếu phù hợp fixture) hoặc explicit current registration/owned-vehicle flow. Operator credential test. Không bỏ ownership assertions hay dùng global fake context. Sau /ready đọc /demo/capability run ID, attach X-Expected-Run-ID vào REST/SSE requests cần fence; auth và WS handshake theo contract hiện tại (đọc src/api/run_fence.py, ws.py và tests, không tự nghĩ API). Kiểm hold, AI/booking, concurrent read, Battle/sandbox workload theo script thật, giữ behavior và test offline/mock; sửa mọi stale field/path được phát hiện.
- `--out` new path không tồn tại, `--reference` explicit, metadata commit/diff fingerprint/config/DB engine/provider, không token/DSN; script không overwrite lịch sử G5/G6. Nếu cần smoke mode thì bounded workload rõ label (không phải final measurement) và vẫn chạy DB/auth/fence thực. Chạy end-to-end harness ít nhất một lượt smoke có output JSON hợp lệ; kiểm schema cleanup, failed path safety, no DB/secret in output. Đừng thay script chính bằng stub chỉ để --help pass. Nếu full measurement chạy được trong thời gian hợp lý, lưu candidate artifact ngoài tree, ghi run status, không dùng làm G7.6 acceptance.
- Eval legacy fixture và canonical fixture chạy offline/mock, benchmark historical defaults explicit synthetic (không drift vì product default VinFast profiles), canonical seed + weekly tariff explicit. Không tái sinh frozen baseline; đổi path fixture chỉ khi metadata/checksums và semantic equivalence không đổi. Minimal simulator no DB/API/LLM.

**Checkpoint:** measurement script chạy trên PG thật (smoke), tool CLI & docs khớp, không còn runtime SQLite/persona fallback, không đụng frozen outputs.

## 4. Checkpoint G7.5-4 — Sắp xếp documentation & evidence để truy xuất đóng góp

### Yêu cầu trực tiếp của Human

“Tóm tắt mỗi file ngắn gọn lại để sau này AI quét đóng góp của mỗi thành viên sẽ dễ hơn và cũng show cho người ta thấy là hệ thống đã đi qua những đợt phát triển nào.”

Thực hiện bằng **tóm tắt từng file + chỉ mục có nguồn + timeline**, không cắt/ghi đè raw evidence. Hiện snapshot có 33 file tại docs/handoff (32 MD, một JSON; khoảng 1,16 MiB), 118 file eval/evidence (khoảng 6,17 MiB, gồm MD/JSON/TXT/DOCX/PY, 13 group). Số chính xác theo workspace thực tế, không hardcode count. Handoff history gần 226 KB và current handoff khoảng 34 KB khiến agent tốn context đọc lại. Thiết kế 2 tầng: current checkpoint rất ngắn; index cho tra cứu; nguồn gốc nguyên vẹn để drilldown.

### 4.1. Development timeline — `docs/DEVELOPMENT_HISTORY.md` (một entry point chung)

Một trang overview dễ hiểu cho Human/ban giám khảo/AI, target 80–150 dòng, bảng theo giai đoạn thực tế có nguồn. Mỗi dòng: phase/gate, mốc ngày hoặc range (nếu xác minh được), mục tiêu và sản phẩm/đóng góp kỹ thuật 1–3 câu ngắn, tình trạng (đã thiết kế/đã triển khai/đã nghiệm thu/đang làm/deferred), vai trò thành viên có source và link tới report/evidence index. Dựa trên Git, WORKLOG/JOURNAL (tìm tên path thực), existing reports, registry, ADR, design và evidence. Đối chiếu thứ tự thật (ví dụ SC16 và phát triển simulator, MVP/policies M1–M3, Unified Core, AI-4, AI-1, integration/hotfix, Product G0–G6, G7.0–G7.4B2, G7.5; không giả định các nhánh timeline nếu tài liệu khác). Phân biệt scientific/research baseline với product integration. Trạng thái G7.5 cuối là HANDOFF_READY/chờ independent review/Human, không tự đánh dấu accepted; G7.6 pending.

### 4.2. Handoff file-level index — `docs/handoff/README.md` (nếu đã có, cập nhật)

Một entry cho **từng file handoff/report/history/JSON** trong inventory thực tế, gồm file mới và archive mới (index có thể ghi self-exclusion tự nhiên). Group theo phase, newest/current trước hoặc chronological dễ đọc. Không gom 10 report thành một mô tả chung. Mỗi entry gồm:

| File (relative link) | Phase/date/status | Nội dung & kết quả (25–60 từ) | Contribution / role + nguồn | Evidence/ref + giới hạn |
|---|---|---|---|---|

Viết ngắn, **specific theo file**: chức năng đưa vào, defect đã sửa, quyết định được ghi, test loại nào, kết luận hoặc limitation chính. Không lặp raw log, không copy toàn bộ report. File JSON tóm tắt data type, scenario/policy/seed/metadata nếu có. Nêu source section/link/commit; báo cáo tự khai khác independent verification. Không convert WIP/design thành kết quả thực nghiệm.

Current `docs/handoff/HANDOFF.md`:
- Trước tái cấu trúc, giữ nguyên byte của snapshot được Human phê duyệt (trước các sửa checkpoint G7.5) tại archive mới, ví dụ `HANDOFF_HISTORY_2026-12-04_G74.md` nếu tên chưa tồn tại; lưu hash, verify byte equality. Không overwrite archive `HANDOFF_HISTORY_2026-12-03.md`. Nếu local Handoff có thêm nội dung chưa mirrored, giữ hết. Không cắt mất thông tin Human approvals/changelog/test ref/lock protocol; chuyển detailed protocol hoặc historical entries sang archive/link phù hợp, giữ rules thiết yếu trong current handoff. Bảo toàn anchors/link tương đối; cập nhật active link đến § cũ theo đúng archive, không biến archive thành active instructions.
- Target 100–180 dòng, ưu tiên gọn hơn nếu đủ: current truth, accepted G7.4 SHA/date/approval và invariants, active gate phạm vi, edit lock & takeover protocol, Git thực tế, bảng verification G7.5 PASS/FAIL/NOT_RUN + ref, risk/deferred decisions, next exact step = independent review/Human G7.5, đường link timeline/index/archived snapshot. Không copy nhiều trang result vào HANDOFF, không trùng report. Phân biệt archival lock cũ và lock thực hiện hành. Nhả lock cuối đúng protocol, không tự approve.
- `docs/handoff/PRODUCT_FINALIZATION_G7_REPORT.md` chưa dành cho G7.5 nghiệm thu toàn Gate 7, để G7.6. Tạo `docs/handoff/PRODUCT_FINALIZATION_G7_5_REPORT.md` ngắn (tầm 100–180 dòng, ưu tiên bảng + pointers), delta theo checkpoints, inventory classification, changed test mapping, test matrix, SHA/evidence, remaining risks. Evidence raw nếu cần đặt thư mục G7.5 riêng dưới eval/evidence hoặc external artifact có tên/metadata rõ, không dump full terminal hàng nghìn dòng. Giữ bằng chứng đủ tái lập.

### 4.3. Evidence file-level index — `eval/evidence/FILE_INDEX.md`

Giữ root `eval/evidence/README.md` điều hướng group; bổ sung link tới FILE_INDEX, giữ lịch sử nếu README có checksum thì không sửa file protected, liên kết từ docs overview thay. Tạo index phân nhóm, **một entry riêng cho mỗi tracked evidence file** thuộc inventory (MD/TXT/JSON/DOCX/PY/...); bao gồm file trong subdirectory; new G7.5 artifacts được index trước bàn giao. Với 100+ files, dùng table/gạch đầu dòng theo group, 1–2 câu riêng biệt mỗi file, link relative tới actual path. Mỗi entry: file/path, phase/date, loại (raw data/log/report/manifest/script), kết quả hoặc phạm vi data cụ thể, role attribution/source nếu tồn tại, verification/limitation. Ví dụ:
- Frozen benchmark.json: 100 runs, scenario × policy × seed, source/version từ manifest; dùng cho versioned baseline API, không phải benchmark live candidate.
- Manifest.json: version, SHA và source path/fingerprint; bảo vệ frozen input.
- Raw test log: suite/lần chạy/pass fail từ chính summary; ghi local reported nếu agent chạy, không suy diễn live.
- Historical benchmark harness .py: experiment nào tái lập, không mô tả thành kết quả.
- File DOCX: inspect metadata/headers hoặc extract text an toàn nếu có công cụ; không đọc private profile hoặc copy sensitive contents; nếu không parse thì ghi loại, nguồn liên kết, “nội dung chi tiết chưa được xác minh”, không bịa.
Không bắt buộc AI load mọi file rất lớn: đọc header, schema keys, summaries hoặc targeted source; kiểm đủ coverage paths deterministic qua tracked file inventory. Không tạo hàng trăm sidecar file. Không sửa các raw artifacts, manifest, checksum hoặc report archived để tóm tắt. Chỉ thêm index/timeline/current report và chỉnh index/doc navigation. Local-only file (log ngoài repo) chỉ ghi pointer có provenance hợp lệ, không tạo link giả; không đưa .ai-log, private evidence cá nhân/Human, email, password vào team repo.

### 4.4. Attribution trung thực (áp dụng timeline & từng index entry)

Đừng ghi "AI làm tất cả" hoặc "người push mirror là tác giả mọi thay đổi". Dùng các nguồn attribution rõ: WORKLOG/JOURNAL (phần ngày, người, task), report nguồn, PR/commit author nếu xác minh và liên quan, Human decisions, independent review. Các member như tên/handle trong worklog phải giữ đúng spelling tại nguồn; không tự ghép handle với tên thật. Một người có thể design/implement/test/review/integrate/decide các phần khác nhau — ghi role tách biệt:
- `Human decision/design`, `Implementation` (human/AI-assisted, chỉ rõ nếu bằng chứng có); `Test/verification`; `Independent review`; `Integration`; cite path + heading/commit/PR.
- File report authored/reported bởi agent không chứng minh toàn bộ feature thuộc người đó. Nếu không biết, ghi `Không xác định từ nguồn hiện có` hoặc team contribution evidenced, không invent owner/timeline/hours/percent. Mirror snapshot author/pusher ≠ original author. Không sửa các worklog entries cũ. Nếu có entry mới, thêm đúng sự kiện đã xảy ra, nguồn, role, không duplicate entire ledger. Nếu nguồn restricted/unavailable, ghi limitation.
- Metadata đủ machine-friendly: dùng phase/status/role labels nhất quán; link tương đối, section anchor thật; date ISO nếu biết. Ngôn ngữ tiếng Việt rõ, tên kỹ thuật tiếng Anh. Không ép mọi report có same generic description; summary phải giúp AI chọn đúng file để chứng minh contribution.

### 4.5. Active docs & doc checker

Rà root README, ARCHITECTURE, AGENTS, PROJECT_CONTEXT, FEATURE_REGISTRY, docs/README, current setup/runbooks/CI instructions; cập nhật stale current state (G7.1–3 chưa scoped, passwordless persona, SQLite migration/seed & Render, v.v.). Current branch là PostgreSQL local checkpoint G7.4+ with persistent account/owned vehicle and isolated run. Trạng thái local-only, ADR-023 Proposed giữ nguyên; chính xác phạm vi đã accepted và deferred. README link timeline + summaries gần phần overview, không đưa mọi log vào README. Current docs phân biệt seed manifest vs runtime DB; real LLM/deploy NOT_RUN. Không rewrite old plans chỉ để chúng trông như đã hoàn thành: label history/source period từ index, leave historical contents unless narrow navigation correction cần thiết và không protected. 
`scripts/check_docs.py` kiểm product declared paths: cập nhật required paths của config đã xóa/move với test checker tương ứng, add timeline/index paths, ADR-023 nếu phù hợp policy; không blanket ignore archived docs/links, không loại current file khỏi validation để xanh. Label historical path rõ ref lưu trong Git nếu path chỉ có ở old commit, hoặc validate đúng path hiện hành khi appropriate. Link checker `--all` phải PASS trên worktree sạch (không dựa file ignored/local).
- Kiểm deterministic coverage: enumerate tracked files bằng `git ls-files` + intended new files, compare handoff/evidence inventory với indexed paths normalized, không duplicate/missing entry (trừ index tự nó đã được ghi là navigation; nêu exclusion cụ thể), test new links all resolve. Report counts actual (ví dụ handoff N/N, evidence M/M), 5–10 spot checks across periods, explicit unknown attribution counts nếu hữu ích. Kiểm SHA protected raw evidence/history/frozen manifest, archive current snapshot theo hash; không thay nội dung. Nếu có inconsistency từ source, ghi rõ thay vì "sửa" historical evidence.
- Chỉ mở rộng doc checker/test coverage khi cần để tránh drift; không xây giant evidence database, không bắt AI scan tất cả raw files mỗi takeover. Sau G7.5 entry point cho agent: AGENTS -> HANDOFF current -> DEVELOPMENT_HISTORY / file index -> selected source.

**Checkpoint:** Human có thể đọc timeline và nhìn được toàn bộ lịch sử phases. AI tìm đúng file và biết attribution nào có bằng chứng; tất cả file raw vẫn nguyên vẹn. Current handoff giảm đáng kể, giải thích size trước/sau và archived ref. Coverage 100% file-level entries thuộc scope, không summary rỗng.

## 5. Checkpoint G7.5-5 — Verification matrix & handoff

Sử dụng đúng local backend env và test DB riêng, explicit test configuration. Thực hiện dependency install đúng profile nếu cần; không sửa env Human. So baseline G7.4, không đòi đúng số test tuyệt đối nếu thêm/xóa có justification. Không chạy cả full backend nhiều lần chỉ để gia tăng chứng cứ; focused trước, **full suite một lần sau khi fix ổn**, nếu fail debug focused rồi rerun full cho candidate cuối. Mọi gate accepted dựa trên final candidate, không trộn kết quả từ trước sửa.

### 5.1. Commands / checks

Chọn `PY_BACKEND`, `PY_SIMULATOR` runtime thực đã được validate, local test DB `TEST_DATABASE_URL` explicit, không source product env. Sử dụng verifier G7.4B2 theo cấu trúc cũ nếu còn compatible; không sửa external verifier lặng lẽ, đọc nó để lấy workload benchmark + checks. Các lệnh sau là matrix tối thiểu, thích ứng path thật, không giả định lệnh có sẵn nếu chưa đọc CLI:

```bash
git diff --check
"$PY_BACKEND" scripts/dependencies.py check backend
"$PY_BACKEND" -m pytest tests/test_db/test_migrations.py tests/test_db/test_run_scope.py tests/test_db/test_run_claim.py tests/test_api/test_run_fence.py tests/test_api/test_owned_vehicles.py tests/test_api/test_demo_capability.py tests/test_api/test_demo_e2e_isolated.py tests/test_architecture.py tests/test_eval_baseline.py tests/test_docker_packaging.py tests/test_check_docs.py -q --tb=short
# Include focused tests added for removal, tooling, docs and CI safety.
"$PY_BACKEND" -m pytest tests/ -q --tb=short
"$PY_BACKEND" -m pytest eval/tests/ -q --tb=short -p no:cacheprovider
"$PY_BACKEND" -m ruff check src tests migrations eval scripts/check_docs.py scripts/dependencies.py scripts/export_openapi.py scripts/pg_test_schema.py scripts/seed_catalog.py scripts/seed_demo_accounts.py scripts/measure_showcase.py
# ruff format --check cùng phạm vi relevant, include new scripts, preserve historical code/evidence untouched.
"$PY_BACKEND" scripts/check_docs.py --all
"$PY_BACKEND" scripts/export_openapi.py --check
"$PY_SIMULATOR" scripts/dependencies.py check simulator
"$PY_SIMULATOR" -m pytest src/simulator/tests/ -q --tb=short -p no:cacheprovider
# env offline/mock explicitly, unique temp output paths:
"$PY_BACKEND" eval/run_agent_eval.py --legacy-fixture --offline --out "$OUT/f1-legacy-offline"
"$PY_BACKEND" eval/run_agent_eval.py --canonical-fixture --offline --out "$OUT/f1-canonical-offline"
"$PY_BACKEND" eval/run_agent_eval.py --legacy-fixture --out "$OUT/f1-legacy-mock"
"$PY_BACKEND" eval/run_agent_eval.py --canonical-fixture --out "$OUT/f1-canonical-mock"
"$PY_BACKEND" eval/run_eval.py --smoke --out "$OUT/eval-report.md"
# Frontend in its own directory, Node per .nvmrc:
(cd frontend && npm run gen:api && npm run lint && npm run typecheck && npm test && npm run build)
```

Nếu OpenAPI snapshot/types thay đổi thật do removal dead contract, generate bằng scripts chính thức, review delta, verify check sau generate. Không vô cớ đổi endpoint DTOs. Kiểm API gen reproducible bằng chạy lại + compare (không fail do thay đổi chính đáng từ baseline). Chạy benchmark verifier 4 profiles như G7.4B2: historical synthetic (default explicit), canonical-seed + vinfast_profiles_v0_1 legacy tariff, weekly-seed Monday 2026-11-23, Sunday 2026-11-29; đúng 16 cases của verifier cũ, kiểm fingerprint/strategy/seed/tariff/metrics/frozen SHA như verifier, không thay inputs/cases. Các commands đã đối chiếu với CLI mirror (Bash, output directory mới):

```bash
COMMON=(--station-profile hybrid_9port --scenario-purpose battle --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 --strict-incidents)
"$PY_BACKEND" eval/run_benchmark.py "${COMMON[@]}" --catalog historical --dc-provider synthetic_taper_v1 --tariff historical --out "$OUT/history"
CANDIDATE=(--catalog canonical-seed --dc-provider vinfast_profiles_v0_1)
"$PY_BACKEND" eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --out "$OUT/canonical-legacy"
"$PY_BACKEND" eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --tariff weekly-seed --reference-date 2026-11-23 --out "$OUT/weekly-monday"
"$PY_BACKEND" eval/run_benchmark.py "${COMMON[@]}" "${CANDIDATE[@]}" --tariff weekly-seed --reference-date 2026-11-29 --out "$OUT/weekly-sunday"
```

Nếu external verifier không tồn tại, đối chiếu KPI/metadata theo accepted report + frozen evidence, ghi rõ những assert nào tái lập được; không tự bịa expected values. Smoke measurement §3, local actual Docker §2, workflow static/Compose config/shell syntax checks; migration fresh head + revision identity + no leaked schemas in dedicated test DB. 
Offline F1/mock 4×55 đủ threshold, không tuyên bố quality live model. Frozen baseline/protected evidence SHA verify against pre-edit inventory; archived current HANDOFF SHA matches original. Evidence index coverage + links verify; grep audit final grouped and zero active SQLite/implicit YAML runtime/persona auth fallback; intentional negative/history refs documented. No secret in diff/artifact. Check `git diff --check`, `git status --short`, `git diff --stat`, stage unchanged, final branch + HEAD + actual file counts.

### 5.2. Status matrix trong G7.5 report (actual, không điền PASS trước)

| Hạng mục | Status PASS/FAIL/NOT_RUN | Command/evidence | Limitation |
|---|---|---|---|
| Backend deps / PG role+schema+head / focused lifecycle-fence | | | |
| Backend full; eval suite; F1 4 nhóm; template offline | | | |
| 16 benchmark cases + frozen SHA | | | |
| Minimal simulator independence | | | |
| Ruff + format + docs + OpenAPI + FE generated types | | | |
| FE lint/typecheck/unit/build | | | |
| CI workflow static + dedicated PG local equivalent | | | |
| Actual image build/runtime smoke (local, not hosted) | | | |
| Measurement PG harness smoke | | | |
| Cleanup safety, zero owned-test schemas / isolated containers | | | |
| Documentation index coverage, timeline, attribution sources, protected bytes | | | |
| Remote CI / live LLM / public deployment / G7.6 browser/perf acceptance | NOT_RUN unless authorized scope allows real evidence | | |

Mandatory local checks fail => NOT_READY, fix within scope; no skip. If Docker unavailable or material evidence incomplete => identify concrete blocker, mark NOT_RUN and state gate not fully verified / ready for review with explicit gap, not "all pass". CI remote unrun, live LLM, public deploy and G7.6 tests are outside gate; label NOT_RUN, do not fake. Do not advance even if all pass.

### 5.3. Final package for Human / independent reviewer

- Handoff §current G7.5 = HANDOFF_READY only when implementation & relevant local verification completed, report/evidence linked, lock released and known remaining external checks clearly identified; otherwise BLOCKED/NOT_READY with exact next steps. G7.4 accepted by Human recorded; G7.5 awaiting independent review/Human. No ADR self-approval.
- Report concise: actual changed paths grouped, result before/after, why removed vs retained, test mapping, no unapproved schema changes, source/ref, log artifact pointers, documentation coverage/size, factual human/agent contribution attribution only. Report whether real Docker/CI exercised, no fake results. Describe CI backend job remains one job with PG provisioning; no duplicate full backend-postgresql. Identify deployment compatibility intentionally deferred.
- Provide exact copy-paste local verifier commands/environment (if useful a small reusable verifier consistent with repo conventions; no passwords/secrets, safe failure/cleanup), and outputs summary. Do not overwrite prior verifier/evidence. Final status git with identity and edit lock released. Human will push mirror snapshot for ChatGPT independent code review, then decide G7.5 acceptance. **Stop at G7.5. Do not start G7.6, do not commit/push/deploy.**

