# ADR-023 — PostgreSQL Data Foundation, Run Isolation & Versioned Business Catalogs

- **Trạng thái:** `Proposed` — hướng kiến trúc được Human Supervisor duyệt cho thiết kế G7.0; **chưa triển khai, chưa independent acceptance, chưa ADR Accepted**.
- **Ngày ghi nhận:** 2026-12-04
- **Baseline:** mirror `86d10abad09206983dad6dcd90b9d49ef797a175` (G6-C.3 v2); actual runtime vẫn SQLite/YAML.
- **Liên quan:** [ADR-005](ADR-005-persistence-sqlalchemy-alembic.md), [ADR-006](ADR-006-danh-tinh-jwt-resident-id-server-side.md), [ADR-012](ADR-012-mot-danh-muc-xe-va-kich-ban.md), [ADR-019](ADR-019-unified-core-hop-dong-dung-chung.md), [ADR-021](ADR-021-interactive-showcase-runtime.md), [ADR-022](ADR-022-sqlite-local-persona.md).
- **Đặc tả chi tiết:** [G7.0 Design](../handoff/README.md#archive-product_finalization_g7_design).

## 1. Bối cảnh

ADR-022 đã triển khai SQLite-only với một file DB mới cho mỗi Interactive Showcase và persona cục bộ passwordless nhưng có JWT. Hướng này phù hợp demo đơn lẻ, nhưng không đáp ứng mục tiêu bền vững về tài khoản, nhiều xe sở hữu, danh mục xe/phiên bản kỹ thuật, biểu giá điện từ nguồn có version và dữ liệu vận hành qua nhiều run. Phạm vi DB riêng từng run hiện che đi các khóa/truy vấn toàn cục, không thể an toàn chỉ thay URL.

G7 là thay đổi hướng Human đã duyệt; ADR-022 vẫn mô tả đúng hiện trạng đến khi implementation thay thế. Giữ lịch sử quyết định và không sửa tài liệu hiện trạng như thể migration đã xong.

## 2. Lựa chọn

| Option | Tradeoff |
|---|---|
| SQLite riêng từng run (hiện hành) | Khởi chạy đơn giản, cô lập vật lý; khó bền vững tài khoản/cars/catalog và kiểm thử cạnh tranh/triển khai nhiều môi trường |
| Một PostgreSQL riêng mỗi run hoặc dùng đồng thời SQLite + PostgreSQL | Phân mảnh dữ liệu/secret/dependency/migration/test, tạo source-of-truth cạnh tranh, không phù hợp một data foundation |
| **Một PostgreSQL với logical run scope (đề xuất đã duyệt hướng)** | Transaction, FK/partial unique, persistent business data, provider-neutral; thêm dịch vụ DB và cần migration/revision pin/fencing, kiểm thử thực tế |

## 3. Target decision

1. PostgreSQL-only (SQLAlchemy + Alembic). Local PostgreSQL Docker Compose có volume bền, offline pitching được sau provision; managed PG tương thích không phụ thuộc vendor, credential env/secret. SQLite không được giữ làm runtime fallback hoặc DB-dependent test backend.
2. Một database cho installation. Reuse users cho tài khoản/resident profile; owned vehicles tách khỏi model identity; vehicle model/revision và tariff version/weekly periods là business data. Explicit versioned transactional seeds, không cạnh tranh YAML ở runtime. Topology/scenario/optimizer config vẫn YAML.
3. Một active Primary Live Runtime/worker, nhiều run terminal trong shared DB; run_id server-resolved, direct scope hoặc composite FK theo quan hệ; active unique/idempotency/schedule/load/AI-1 consent/trace khóa đúng run. Advisory lock + durable unique scope + owner fence; no simulator checkpoint recovery, new run on restart, historical ops không tự áp lại.
4. Pin immutable catalog revision và effective tariff version theo simulation reference date/timezone; đưa pure snapshots vào runtime/forks. Business model code không chọn physics curve hoặc mesh; stable `VINFAST_<MODEL>_P001` mapping, explicit pure curve registry unchanged coefficients, asset key riêng, DEMO-60 chỉ test-only. Không query DB trong computational hot loops.
5. Real resident login with hashed password, seeded quick accounts vẫn authenticate, owned vehicle authorization từ JWT. Trusted local operator bootstrap chỉ explicit direct loopback và backend role token; public operator bắt buộc auth, không cấp token tự động. REST/WS/SSE/job/clock scope run+user+role, stale generation rejected. Không thêm public anonymous private snapshots/registration/OAuth/payment.
6. ADR-021 và protected Unified Core/Guard/AI-1/AI-4 invariants giữ nguyên; Battle pair/input equality và sandbox in-memory only, không experimental writes vào live. Interactive Showcase duy nhất, standalone simulator DB-free. Frozen evidence không đổi.

## 4. Hệ quả và migration

- Cần PostgreSQL service/pool/lock, PG-specific partial indexes/SQLSTATE/JSONB/TIMESTAMPTZ, migrations và real PG test fixtures; không có giả định parity từ SQLite test.
- Chuyển 0001–0005 có kiểm soát cho fresh PG sau kiểm tra lịch sử PG thực tế, append revisions cho catalog/tariff/run/owned vehicles. Backup/inventory SQLite và PG thực tế trước migration; không xóa user data, ephemeral runs đề xuất archive, selective import chỉ khi duyệt.
- G7.1–3 chỉ isolated PostgreSQL checkpoint one-run-ever cho tới khi G7.4 hoàn thành run scoping; G7.5 cleanup/docs/CI; G7.6 gồm G6-C.4 deferred integration/performance. Không dùng unscoped intermediate DB làm shared public product.
- Tradeoff: thêm operational complexity, migration và security risk; đổi lại persistent identity/catalog, run isolation kiểm chứng được và migration thống nhất. Thiết kế chi tiết/đề xuất chưa duyệt ở G7.0 §18.
- **Quan hệ supersession:** khi implementation được nghiệm thu, ADR-023 sẽ thay phần SQLite-only/per-run DB/passwordless resident của ADR-022, điều chỉnh phần nguồn catalog của ADR-012 và môi trường persistence của ADR-005, không thay JWT/Guard/Unified Core của ADR-006/019/021. Hiện tại ADR-022/012 vẫn Current theo code; ADR-023 Proposed, không tự nâng Accepted.

## 5. Acceptance & next action

Independent review của G7.0 trước khi Human cho phép G7.1. Actual PG migrations/test, numerical parity, weekly pricing, two runs & concurrent ownership, local/public auth isolation, frozen evidence, Docker/browser/performance là acceptance ở implementation gates, không phải kết quả đã đạt trong design-only này.
