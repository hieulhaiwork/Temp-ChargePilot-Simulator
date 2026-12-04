# G7.5 — Cleanup, CI PostgreSQL và quản trị bằng chứng

**2026-12-04 · IN_PROGRESS.** Human đã duyệt G7.4 gồm hotfix B2 và giao G7.5. Codex triển khai và tự kiểm. Review độc lập và phê duyệt G7.5 thuộc các bước bàn giao. [Phạm vi được giao](../ChargePilot-G7.5-Codex-prompt.md) · [Checkpoint](HANDOFF.md).

## 1. Takeover và phạm vi

- Branch `feature/demo-showcase` tại `81c1ce5577909556f405c9414b6e04b0ca31ade3`. 102 tracked modified, 23 untracked, index trống, diff check sạch. RECOVERABLE do local HEAD khác mirror, cho phép giữ patch local. Đối chiếu byte 862/862 blob với snapshot `ea27fba16c57d27f3473d217e65e071593910c3f` trong bản sao Git lân cận. G7.4 checkpoint gốc khớp cả SHA-256. Prompt là tệp chỉ thị local bổ sung.
- Hotfix, lịch sử nghiệm thu và quyết định được lưu ở [bản lưu G7.4](HANDOFF_HISTORY_2026-12-04_G74.md). Số kiểm thử G7.4 là mốc so sánh.
- SHA trước sửa của handoff và inventory evidence, migration, benchmark/replay, lịch sử và fixture có trong thư mục bằng chứng. Alembic head 0011 và ADR-023 Proposed.

## 2. Thay đổi theo checkpoint

| Checkpoint | Delta |
|---|---|
| G7.5-1 | Bỏ DTO và loader persona không còn consumer, manifest persona và hai setting chết. Giữ gate loopback, auth, test từ chối endpoint cũ và hai fixture YAML lịch sử. Sinh lại snapshot OpenAPI/types do docstring Tariff đổi mô tả. |
| G7.5-2 | Một backend job cấp PostgreSQL thật, cổng động loopback, migrate/test/eval. Image smoke dùng CMD chính thức và network namespace riêng của container PostgreSQL. Test image kiểm non-root, package, health/ready, credential, expected-run và frozen benchmark. Hai blueprint Render dùng secret URL qua sync false. |
| G7.5-3 | Measurement dùng schema mới mỗi lifespan, migrate và seed biểu giá/xe chuẩn. Giữ workload Live, sidebar/hold, WS, booking, graph mock, sandbox fork và đọc trạm trong Battle. Bổ sung SSE và kiểm sở hữu xe. |
| G7.5-4 | Đồng bộ current docs với G7.4, tạo timeline và chỉ mục từng tệp. Archive G7.4 giữ nguyên byte. Handoff hiện hành chỉ giữ takeover, khoá, trạng thái, gate và việc tiếp theo. |
| G7.5-5 | Ma trận kiểm chứng local và đối chiếu toàn vẹn. Kết quả theo §4. |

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

## 4. Ma trận và địa chỉ bằng chứng

Thư mục log tạm cục bộ `/tmp/chargepilot-g75.XKjMahig`. Log gốc nằm ngoài cây mã.

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| G7.5-1 catalog/API/architecture/docs và migration | PASS | checkpoint-1.log, 88 ca |
| Image thật và cleanup | PASS | docker-smoke-retry.log, non-root, health/ready, auth, stale 409, frozen 100 lượt, run stopped trước dọn schema, 0 schema còn lại |
| Measurement PG | PASS | measurement-smoke.json và measurement-full.json, ba lifespan ở chế độ đầy đủ |
| Remote CI, live LLM, public deployment, G7.6 | NOT_RUN | Cổng review/Human riêng |

## 5. Việc tiếp theo

Hoàn tất ma trận local từ cây mã sạch và bàn giao reviewer độc lập. Các quyết định về host public, Battle provenance trong Docker, lưu trữ lịch sử, public replay và hồ sơ BTC nằm ở [checkpoint](HANDOFF.md).
