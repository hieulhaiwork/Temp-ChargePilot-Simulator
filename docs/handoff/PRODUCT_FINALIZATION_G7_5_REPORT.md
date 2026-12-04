# G7.5 — Cleanup, CI PostgreSQL và quản trị bằng chứng

**2026-12-04 · G7.5 v2 LOCAL_VERIFICATION_PASS · G7.5B HANDOFF_READY cho phạm vi đã duyệt.** Human duyệt G7.4 gồm hotfix B2 và cho triển khai G7.5. Codex làm v1, ChatGPT audit/sửa v2, Human chạy verifier local. Codex tiếp quản G7.5B. [Phạm vi G7.5](../ChargePilot-G7.5-Codex-prompt.md) · [Chỉ thị cuối](../../ChargePilot-G7.5-final-Codex-prompt.md) · [Checkpoint](HANDOFF.md).

## 1. Takeover và phạm vi

- Branch `feature/demo-showcase` tại `81c1ce5577909556f405c9414b6e04b0ca31ade3`. 102 tracked modified, 23 untracked, index trống, diff check sạch. RECOVERABLE do local HEAD khác mirror, cho phép giữ patch local. Đối chiếu byte 862/862 blob với snapshot `ea27fba16c57d27f3473d217e65e071593910c3f` trong bản sao Git lân cận. G7.4 checkpoint gốc khớp cả SHA-256. Prompt là tệp chỉ thị local bổ sung.
- Hotfix, lịch sử nghiệm thu và quyết định được lưu ở [bản lưu G7.4](HANDOFF_HISTORY_2026-12-04_G74.md). Số kiểm thử G7.4 là mốc so sánh.
- Takeover v2: mirror **1005c24c98a9a79d304c0d5deee92e7ad12c80a7**, snapshot G7.5 v1 (43 file delta so với ea27fba). Bản sao riêng detached sạch trước sửa; không thao tác Git history/workspace Human. Human thay thế lock cũ. 231 protected blobs đối chiếu trực tiếp từ ea27fba; archive G7.4 hash khớp. Alembic head 0011 và ADR-023 Proposed.

## 2. Thay đổi theo checkpoint

| Checkpoint | Delta |
|---|---|
| G7.5-1 | Bỏ DTO và loader persona không còn consumer, manifest persona và hai setting chết. Giữ gate loopback, auth, test từ chối endpoint cũ và hai fixture YAML lịch sử. Sinh lại snapshot OpenAPI/types do docstring Tariff đổi mô tả. |
| G7.5-2 | Một backend job cấp PostgreSQL thật, cổng động loopback, migrate/test/eval. Image smoke dùng CMD chính thức và network namespace riêng của container PostgreSQL. Test image kiểm non-root, package, health/ready, credential, expected-run và frozen benchmark. Hai blueprint Render dùng secret URL qua sync false. |
| G7.5-3 | Measurement dùng schema mới mỗi lifespan, migrate và seed biểu giá/xe chuẩn. Giữ workload Live, sidebar/hold, WS, booking, graph mock, sandbox fork và đọc trạm trong Battle. Bổ sung SSE và kiểm sở hữu xe. |
| G7.5-4 | Đồng bộ current docs với G7.4, tạo timeline và chỉ mục từng tệp. Archive G7.4 giữ nguyên byte. Handoff hiện hành chỉ giữ takeover, khoá, trạng thái, gate và việc tiếp theo. |
| G7.5-5 | Hoàn thiện ma trận và đối chiếu toàn vẹn; kết quả v1 được phân biệt với v2 theo §4. |

### Inventory trước khi dọn

| Path / consumer ban đầu | Disposition | Lý do và mapping kiểm chứng |
|---|---|---|
| `src/services/catalog.py` loader và `src/models/api.py` DemoPersona/Request · config/demo_personas.yaml | REMOVE_DEAD | Loader/DTO/YAML chỉ tham chiếu lẫn nhau. OpenAPI không phát hành route persona. Giữ test API 404 và test credential/ownership. |
| `src/config.py` chroma_persist_dir, simulator_backend · `.env.example` | REMOVE_DEAD | Chỉ còn khai báo, biến mẫu và tài liệu template lịch sử. Selector station_engine và adapter hybrid vẫn có consumer. |
| `src/config.py` local_demo_personas_enabled · `src/main.py`, `src/api/local_operator.py` | KEEP_PRODUCT | Gate hiện hành cho peer/host/Origin loopback và khởi động checkpoint; giữ tên để tránh churn. |
| `config/vehicles.yaml`, `config/tariff.yaml`, `tests/fixtures/catalog/demo-60.v1.yaml` | KEEP_EXPLICIT_FIXTURE | Nạp trong eval/test qua fixture explicit. Verifier G7.4B2 và frozen manifest gắn path cũ với SHA/provenance. Giữ byte và path, kiểm F1 và 16 benchmark. |
| `config/seeds/vehicle_models.v1.yaml`, `config/seeds/tariffs.v1.yaml`, station/scenario/negotiation YAML | KEEP_PRODUCT | Seed versioned tường minh, hoặc cấu hình station/scenario/negotiation. Runtime lấy xe/biểu giá từ snapshot ghim. |
| `scripts/measure_showcase.py`, `render.yaml`, `render.test.yaml`, `.github/workflows/ci.yml` | REPLACE_RUNTIME | Đường đo SQLite, literal URL và Docker smoke cũ thay bằng đường PostgreSQL. Deploy job/điều kiện/runner giữ đúng cấu hình đã có. |
| `migrations/versions`, `tests/test_db/test_migrations.py`, `tests/test_architecture.py` | KEEP_NEGATIVE_TEST / KEEP_HISTORICAL | Giữ revision lịch sử, test từ chối SQLite, kiến trúc DB-free và các assert scope. |
| `src/db/tables.py` single_use_slot, `src/services/auth.py` user.vehicle_model | KEEP_PRODUCT | Constraint/compatibility còn được sử dụng bởi run/repository và fallback hồ sơ cũ. Mọi thay đổi schema cần quyết định riêng. |
| G6 script tái lập, reports, benchmark JSON, replay HTML/JSON, raw evidence | KEEP_HISTORICAL | Giữ nội dung gốc. Docs active mô tả phạm vi lịch sử. Link lịch sử đích config persona dùng ngoại lệ checker theo đúng ADR-022 và ref G6-A. |

Không xóa test. Mapping chính gồm test_catalog/test_config_parity, test_demo_capability/test_owned_vehicles, test_run_fence/test_run_scope/test_migrations, test_eval_baseline/test_docker_packaging và bộ API snapshot.

## 3. Thay đổi vận hành cần biết

1. CI cũ thiếu dịch vụ DB riêng. Measurement cũ còn nhánh SQLite và persona.
2. CI dùng PostgreSQL cô lập, build image và kiểm HTTP thật. Công cụ đo dùng tài khoản synthetic, pin catalog/tariff và hợp đồng run fence.
3. Hai đường trước đây không phản ánh runtime G7.4 đã duyệt. Công cụ mới cần kết quả tái lập trên DB thật.
4. Liên quan FR1, FR2, FR16, FR19, F9 và tài liệu chạy thử. [Registry](../FEATURE_REGISTRY.md).
5. PostgreSQL head 0011 với credential và scope là hiện trạng. ADR-022, số đo SQLite và persona thuộc giai đoạn lịch sử.
6. Tách test DB và app image vào tài nguyên do job sở hữu. Trạng thái triển khai/kiểm chứng/review được ghi riêng trong checkpoint.
7. Cổng local do Codex tự kiểm theo ma trận. Reviewer độc lập và Human quyết định sau bàn giao.

## 4. Review/sửa v2 và kiểm chứng

**Phát hiện thực tế:** ở cây Git sạch 1005c24, checker báo 35 link hỏng, gồm 30 hàng local-only và 5 link nhóm AI-4 bị ignore. Giữ nguyên tóm tắt, tách phụ lục local-only không link giả. Chỉ mục 35/35 handoff, 118/118 evidence Git; checker mới phát hiện thiếu/trùng/thừa row, không tính ignored bundle. Timeline thêm bảng truy nguồn theo bốn tên trong WORKLOG; attribution sau 22/11 chưa có nguồn cá nhân đầy đủ, không suy diễn từ mirror. Không truy cập được PR repo upstream qua connector trong lượt này (422); không tuyên bố đã đối chiếu PR gốc.

**Tooling:** dùng cùng Docker default context + môi trường sạch cho compose/inspection/build/smoke; không tiếp tục khi daemon/inventory lỗi, không báo xác minh schema nếu service mất health. Smoke xác nhận image owner và app owner, dừng app trước khi teardown kể cả lỗi start/probe. Tạo test environment từ đúng test DSN/schema; measurement drain task Battle khi concurrent read thất bại. Không đổi product runtime, migrations, API/frontend, thuật toán hoặc deployment trigger trong v2. Thêm 2 test doc coverage và 9 test tooling (mock CLI chỉ kiểm an toàn orchestration, không chứng minh Docker thật).

| Hạng mục | V2 ChatGPT tự kiểm | Evidence / giới hạn |
|---|---|---|
| Backend + minimal dependency pin | PASS | Hai venv Python 3.12.16 riêng. |
| PostgreSQL | PASS | 16.2 thật, dedicated DB/role không superuser/createdb/createrole. Migration 0011. |
| Focused | **126 PASS** | focused.log. |
| Backend full | **1.212 PASS** | backend.log (209,03 s). G7.4 1.200, thêm 12 tests (1 v1 + 11 v2). |
| Eval | **37 PASS** | eval.log; test DB thật. |
| F1 legacy/canonical, offline/mock | PASS | 4 × 55 cases; 2 offline dataset checks, 2 mock đạt thresholds. Không phải live LLM. |
| Template eval | PASS | 10/10 smoke, 0 exec errors. |
| Historical/canonical/Monday/Sunday benchmark | PASS | 16 runs, non-timing KPI khớp accepted input, 0 hard violation, tariff parity. |
| Simulator minimal | **183 PASS** | simulator.log; không DB/API/LLM. |
| Frontend | **111 PASS**, **18/18 build** | npm ci, gen:api parity, lint/typecheck/test/default Turbopack; Node 24.22.3. |
| Ruff/format/docs/OpenAPI | PASS | 351 formatted; 35/35 handoff, 118/118 evidence, 30 local-only riêng. |
| Protected bytes | PASS | 231 SHA-256 khớp ea27fba, bao gồm raw evidence/archives/migrations/fixtures/replay. |
| CI/Render | PASS tĩnh | Parse YAML; deploy job, triggers/concurrency, frontend giữ nguyên; simulator thêm pin check. Shell syntax PASS. Không phải remote CI. |
| Measurement PostgreSQL | PASS | smoke 1 lifespan, full 3 lifespan; credential/owned car, REST/WS/SSE, booking, mock graph, isolated Battle. Không so latency với G6 SQLite. |
| Cleanup PostgreSQL | PASS | 0 cp_test schemas sau matrix trong DB kiểm thử riêng. |
| Docker v1 | PASS **theo báo cáo Codex** | docker-smoke-retry.log ở /tmp/chargepilot-g75.XKjMahig trên máy Human; không có log gốc trên mirror. |
| Docker v2 thật trên mirror | **NOT_RUN** | Môi trường v2 trước bàn giao thiếu Docker daemon. Máy Human đã chạy và PASS ở §5. |
| Remote CI, live LLM, public deployment, G7.6 | NOT_RUN | Phạm vi / phê duyệt riêng. |

Lượt đầu focused có 2 lỗi assertion của test mới vì từ “compose” cũng xuất hiện trong tên label; đã sửa assertion kiểm command, không nới behavior; lượt cuối 126/126. Terminal mất kết nối sau backend nhưng tiến trình thực tế hoàn thành cả eval, F1, full measurement và schema count 0; log hoàn chỉnh ghi kết quả. Lượt resume riêng xác nhận eval/F1, dừng đúng khi output measurement đã tồn tại; không ghi đè. Không dùng lượt resume bị dừng như PASS toàn matrix.

Bằng chứng ngoài Git: `ChargePilot-G7.5-v2-evidence.zip` (logs, benchmark JSON, F1/measurement, checksum inventory); verifier `ChargePilot-G7.5-v2-verify.sh` kiểm candidate bằng bản sao tạm không có .env, cổng PG động và Docker project riêng. Verifier preflight chạy PASS, full verifier trên máy Human cần Docker. Không lưu secrets / raw log cá nhân. Báo cáo v1 local gốc tại /tmp/chargepilot-g75.XKjMahig (Codex ghi; chưa kiểm trực tiếp).

### Hotfix index v2 — khác biệt Git nguồn / mirror

Human chạy verifier local: docs links PASS nhưng coverage evidence 118/148 vì 30 file AI-4 vẫn được Git track trong repo nguồn dù khớp gitignore. Patch hotfix chỉ đổi checker, chú thích index, tests và checkpoint. 30 summary ở phụ lục được tính nếu path có trong inventory nguồn; mirror thiếu file vẫn hợp lệ, file chưa có summary/duplicate vẫn báo lỗi. Kiểm 118/118 mirror và mô hình chính xác 148/148 theo path từ log Human; focused doc suite **12 PASS** trên PostgreSQL test, 0 schema còn lại. Không đụng artifact, runtime, CI hay verifier; full local verifier cần chạy lại. Kết quả 1.212 backend ở bảng trên là v2 trước hotfix; thêm 4 case checker, không tự nhận full suite đã chạy lại.

## 5. G7.5 v2 trên máy Human

Terminal gốc tại `/tmp/chargepilot-g75-v2-verify.M9ICyjLB/terminal.log`. Codex đọc log thật và đối chiếu JSON F1, benchmark và measurement với candidate local. Bản terminal đã rà và bản tóm tắt artifact nằm tại `/tmp/chargepilot-g75b.awsQdyEX`.

- Snapshot v2 có 1.146 tệp, fingerprint `fd1e5b7d257ddedbb13e1e755987a007eb5ed8ac2c4b20c1f832cf8268b05a0c`. Lúc Codex tiếp quản, fingerprint 1.147 tệp là `5ada62c853d87b67b76d48085878b03510a6b895dbf5e62b74a46527093b1bf9`. Khi bỏ riêng prompt mới, mọi byte khớp snapshot v2.
- PostgreSQL 16.16, Alembic 0011, database/role test không có quyền quản trị. Python 3.12.3, Node 22.23.5 và npm 10.9.9. Docker image chạy CMD thật, non-root, package/hash hợp lệ, health/ready, credential, stale fence và 100 frozen runs. Job xoá đúng project/image sở hữu, còn 0 schema test.
- PASS: 130 focused (subset của backend), 1.216 backend trong 261,81 giây, 37 eval trong 50,40 giây, 183 simulator, 24 tệp/111 frontend và build 18/18. F1 4 × 55, template stub 10/10, 16 benchmark và measurement smoke/full 1/3 lifespan. Docs/indices 35/35 và 148/148, 231 SHA khớp, Ruff/format/OpenAPI/CI YAML tĩnh PASS.
- Các dòng input test bị Guard từ chối có trong ca adversarial mock. Lượt mock cuối đạt threshold và safety_zero_fail. Các cảnh báo upstream vẫn được giữ trong log. Remote CI, live LLM, public deploy và G7.6 NOT_RUN.

## 6. G7.5B — archive, tài liệu và hiệu quả test

### Archive và quyết định Human

Kiểm kê 2.315 path trong các root evidence/docs được giao, tổng 195.145.924 byte. Manifest/NUL-safe inventory ghi trạng thái Git và lý do giữ, archive, tạo lại hoặc yêu cầu review.

| Hạng mục | Kết quả |
|---|---|
| Archive riêng | `/home/lehieu/Projects/ChargePilot-Evidence-Archive/G7.5B-awsQdyEX` |
| Nội dung | 1.633 tệp, 19.879.815 byte (467 tracked, 7 untracked, 1.159 ignored local) |
| Manifest SHA-256 | `2330772a57f1d604abc6eac253ffd59c173725ffa11314835696ef0dacbc919e` |
| Phục hồi | PASS 1.633/1.633 vào thư mục độc lập dưới `/tmp/chargepilot-g75b.awsQdyEX/restore-trial`, so path, size và SHA. |
| Ngoại lệ | 443 đường dẫn bundle hạn chế/riêng tư và 11 tệp opaque/binary giữ tại chỗ. Output mô phỏng/đánh giá tái tạo giữ theo chính sách generated. |
| Quyết định | Human chọn giữ bản gốc tại chỗ. ARCHIVE_PRUNE_PENDING theo nghĩa chưa duyệt di dời. Danh sách 217 log, 372.701 byte, có locator và digest trong RELOCATION_PROPOSAL.json chỉ dùng để truy vết. Bản sao cục bộ đã kiểm phục hồi. Di dời sau này cần quyết định riêng và xác nhận nơi lưu bền vững. |

Archive gồm MANIFEST.json, SHA256SUMS, RESTORE_RESULT.json và mapping trong RELOCATION_PROPOSAL.json. Kiểm lại từ thư mục archive bằng `sha256sum --quiet -c SHA256SUMS`. Để phục hồi, sao riêng từng entry matching manifest sang thư mục trống và đối chiếu SHA trước khi áp dụng bất kỳ quyết định nào. Inventory đầy đủ và phần ngoại lệ nằm trong `/tmp/chargepilot-g75b.awsQdyEX/inventory-before.json`, chỉ lưu cục bộ.

### Điều hướng và chính sách evidence

- [Timeline](../DEVELOPMENT_HISTORY.md) có ledger tra theo tên/handle tại WORKLOG/JOURNAL và hồ sơ từng gate. Sau 22/11, gán vai trò cá nhân khi có nguồn trực tiếp. Human decision, implementation, test và review độc lập được phân biệt.
- [Index handoff](README.md) và [index evidence](../../eval/evidence/FILE_INDEX.md) giữ 35/35 và 148/148 hàng ở cây nguồn. Mô hình mirror bỏ đúng 30 path optional đã liệt kê đạt 118/118. Gitignore không làm các path tracked biến mất khỏi inventory.
- `.evidence-local/` dùng chung mọi phase cho raw scratch mới. Giữ các rule tương thích của bundle cũ theo quyết định giữ bản gốc. 20 probe Git kiểm env/template, scratch AI-1/AI-4/gate/simulator, curated, frozen, generated, cache và tracked/ignored. [Cách kiểm thử theo tầng](../../README.md#kiểm-thử-theo-tầng).

Không rút tệp khỏi cây. Trước và sau có 436 tệp trong docs, 36 trong handoff (gồm index), 149 trong evidence (gồm index), và 235 raw refactor giữ nguyên 657.655 byte. Số byte và dòng handoff đo cuối trong document-stats.json. Bản lưu đầy đủ G7.4 có 34.034 byte và giữ nguyên SHA.

### Hiệu quả kiểm thử và chuẩn bị review

CI bỏ lần gọi riêng test migration vì full backend giữ nguyên cả 21 nodeid migration. Việc khởi tạo và kiểm Alembic của image smoke vẫn chạy. Verifier G7.5B chạy full backend/eval một lượt và lưu collect-only, JUnit và 40 duration dài nhất để đối chiếu. Focused dùng khi phát triển/chẩn đoán. Giữ nguyên các test, fixture và assertion v2.

| Nhóm kiểm thử | Ca trước và sau | Hàm pytest | Ca có tham số |
|---|---:|---:|---:|
| Backend (unit, API/contract, DB/persistence, kiến trúc/Guard) | 1.216 | 915 | 393 |
| Eval | 37 | 34 | 5 |
| Simulator minimal (gồm golden) | 183 | 103 | 108 |
| Frontend Vitest | 111 trong 24 tệp | — | — |

So sánh đúng nodeid, gồm các ca Vitest sinh động. Mapping là identity cho cả bốn nhóm. Cổng trình duyệt để G7.6. File nodeid-mapping.json giữ danh sách 21 ca migration đã bỏ lần gọi trùng, từng ca vẫn nằm trong backend. Profiling trên cùng máy, Python 3.12.3, PostgreSQL test và BLAS một thread đo backend **285,05 → 282,34 giây**, có durations/JUnit cùng cấu hình. Lượt migration lặp đo riêng **6,33 giây**. Verifier v2 trước đây chạy thêm 130 focused mất 46,44 giây. Dùng hai con số invocation để đánh giá phần công việc đã bỏ, không quy chênh lệch của full suite cho tối ưu code. Các ca chậm nhất vẫn là Battle/booking/AI-4, vòng đời AI-1, run fence và Guard. Timing/duration từng ca và số liệu setup/call/teardown nằm trong timing-comparison.json và JUnit.

[Verifier G7.5B](../../scripts/verify_g75b.py) kiểm SHA của verifier v2 trước khi dùng lại ma trận, KPI và 231 assertion checksum. Nó kiểm docs/tính toàn vẹn trên ứng viên đầy đủ, rồi chạy behavioral matrix trong bản sao riêng. Danh sách files có byte khớp và các bản tổng kết cũ được loại ghi ở candidate-files.json, review-inputs.sha256 và review-omitted.sha256. Giữ spec/contract, test source, fixtures, datasets, locks, baseline và replay. Hai workspace dùng metadata Git chỉ đọc để truy phiên bản, nên phân tách này phục vụ review và quản lý ngữ cảnh.

```bash
# Từ gốc repo, dùng hai venv Python 3.12 đã kiểm pin và Node theo frontend/.nvmrc.
python scripts/verify_g75b.py \
  --backend .local/g72-backend/bin/python \
  --simulator .local/phase01-simulator/bin/python \
  --baseline-verifier ../ChargePilot-G7.5-v2-verify.sh
```

Reviewer đọc [kiến trúc](../../ARCHITECTURE.md), [hợp đồng API](../../frontend/openapi.json) và các bất biến trong [AGENTS](../../AGENTS.md). Chạy lệnh trên ứng viên định danh trước khi đọc report kết quả cũ. Lưu output, manifest, thời gian và mã thoát. Nếu môi trường thiếu yêu cầu, ghi FAIL/NOT_RUN tùy bước.

## 7. Ma trận nghiệm thu G7.5B

**PASS · exit 0**, từ 2026-12-04 11:09:13 đến 11:18:41 UTC. Snapshot thực thi 1.148 tệp, fingerprint `cfa494335a9776b23c593dc5978558d328261648926eee82fc8fd5a89f481c8e`. Log/commands/manifests, JUnit và output thật tại `/tmp/chargepilot-g75b-verify.57s8odc9`. Cây behavioral giữ 1.121 tệp và tách 27 bản tổng kết. Bản tổng kết/nhả khoá được cập nhật sau lượt runtime, rồi kiểm docs và đối chiếu digest lại.

| Hạng mục | Trạng thái | Bằng chứng và phạm vi |
|---|---|---|
| Dependency backend/minimal, Ruff & format, OpenAPI và kiểu frontend | PASS | Đúng manifest. 352 tệp format check. API snapshot khớp, npm gen:api tái sinh không lệch. |
| CI/Render và shell | PASS tĩnh | Một lượt backend gồm migration, một eval. Deploy, triggers/concurrency, runner và frontend/simulator/Docker jobs khớp v2. |
| Docs, chỉ mục và archive | PASS | Cây đầy đủ 35/35 handoff và 148/148 evidence. Mô hình mirror 118/118. 20 probe ignore, 231 SHA, archive 1.633/1.633. |
| PostgreSQL và backend | PASS | PostgreSQL 16.16, role test không admin, Alembic 0011. 1.216 ca trong 282,34 giây, kể cả lifecycle/fence và migration. Backend JUnit và 40 durations. |
| Eval, F1 và template | PASS | 37 ca trong 60,48 giây. 4 × 55 F1, mock safety_zero_fail, template offline stub 10/10. |
| Simulator và benchmark | PASS | 183 ca trong 7,13 giây. 16 lượt lịch sử/canonical/Monday/Sunday đúng các assert v2, 0 hard violations. |
| Measurement | PASS | Smoke 1 lifespan và full 3 lifespan, credential/xe sở hữu, SSE/WS, hold, booking và Battle ASGI trên test PG. Provider mock, 0 lần gọi remote. |
| Frontend | PASS | Node 22.23.5/npm 10.9.9, npm ci, gen:api, lint, typecheck, 111 ca/24 tệp trong 5,25 giây, Turbopack 18/18. |
| Docker thật và teardown | PASS | Engine 29.9.2/Compose 5.6.1. CMD thật non-root, package/hash, /health, /ready, login, stale fence và 100 lượt frozen. Còn 0 schema, đã dọn container/network và image tag của project. |
| Negative runner và check-fast | PASS | Interpreter không hợp lệ trả mã 1 và không có marker PASS. Check-fast hoàn tất trong snapshot với DB URL trống. |
| Remote CI, live LLM, public deployment, G7.6 | NOT_RUN | Quyết định riêng. Không suy ra từ local PASS. |

## 8. Bàn giao

Codex đã nhả khoá. Git giữ nhánh `feature/demo-showcase` @ `81c1ce5577909556f405c9414b6e04b0ca31ade3`, 125 tracked paths thay đổi từ HEAD và 34 untracked, index trống. So với thời điểm tiếp quản v2 có 10 tệp chỉnh và một runner mới. Tất cả product runtime, migrations, frontend, inputs và tests khớp byte baseline v2. Review độc lập và quyết định G7.5 thuộc reviewer/Human. Giữ các bản gốc theo quyết định Human. [Checkpoint](HANDOFF.md).
