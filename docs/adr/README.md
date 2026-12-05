# Architecture Decision Records — ChargePilot

Mỗi quyết định kiến trúc lớn có một file `ADR-XXX-<tên>.md` theo cấu trúc **Bối cảnh → Lựa chọn → Quyết định → Hệ quả**.
**Lưu ý quản trị:** Agent không tự chuyển ADR sang `Accepted`; phân loại dưới đây phản ánh **trạng thái áp dụng thực tế trong nhánh `feature/demo-showcase`** (03/12/2026) song song với trạng thái duyệt chính thức (`Proposed`). ADR-023 bổ sung ở G7.0 là thiết kế tương lai, không đổi phân loại hiện trạng đã triển khai.

---

## 1. Bảng phân loại toàn bộ ADR (ADR-001 … ADR-024)

| ADR | Quyết định | Phân loại hiện hành | Trạng thái duyệt & Ghi chú |
|---|---|---|---|
| [ADR-001](ADR-001-giu-langgraph-cho-f1.md) | Giữ LangGraph ReAct harness cho chat cư dân | **Partially superseded** | Proposed · sửa đổi một phần bởi ADR-013 |
| [ADR-002](ADR-002-guard-chokepoint.md) | Guard dispatcher là cửa duy nhất tới trạm | **Current** | Proposed · khoá bởi `tests/test_architecture.py` |
| [ADR-003](ADR-003-tham-so-trong-config.md) | Tham số mô phỏng nằm trong `config/` (YAML + Pydantic) | **Partially superseded** | Proposed · mở rộng sang `config/stations/` và `config/scenarios/` bởi ADR-010, ADR-012, ADR-021 |
| [ADR-004](ADR-004-contract-first-501.md) | Skeleton contract-first, stub trả HTTP 501 | **Historical** | Proposed · handler 501 vẫn giữ; không còn stub trong `src/` |
| [ADR-005](ADR-005-persistence-sqlalchemy-alembic.md) | SQLAlchemy 2 + Alembic sau repository | **Current** | Proposed · G7.4B2 triển khai PostgreSQL cục bộ và scope run |
| [ADR-006](ADR-006-danh-tinh-jwt-resident-id-server-side.md) | JWT và phân quyền phía server | **Current** | Proposed · G7.4B2 dùng credential, quyền theo xe sở hữu và bootstrap Operator cục bộ opt-in |
| [ADR-007](ADR-007-station-runtime-va-control-loop.md) | `StationRuntime` là composition root, 1 worker | **Partially superseded** | Proposed · bổ sung `SimulationClock` hold leases và Battle cô lập bởi **ADR-021** |
| [ADR-008](ADR-008-quy-uoc-api.md) | Quy ước API: error envelope, idempotency, `/ready` | **Current** | Proposed · mở rộng bởi ADR-014, ADR-020 |
| [ADR-009](ADR-009-frontend-nextjs.md) | Frontend Next.js trong `frontend/`, sinh type từ `frontend/openapi.json` | **Current** | Proposed · hợp nhất giao diện tại `/` theo **ADR-021** |
| [ADR-010](ADR-010-bai-hybrid-ac-dc.md) | Bãi hybrid AC + DC, ràng buộc ba tầng, `supply_mode` | **Partially superseded** | Proposed · Human Q2 APPROVED (25/11); fixture 4 cổng `mvp1` chuyển sang nghiên cứu/regression (`tests/fixtures/stations/hybrid_4port.yaml`), sản phẩm dùng `config/stations/hybrid_9port.yaml` |
| [ADR-011](ADR-011-mot-simulator-sau-be-mat-cong-khai.md) | Một simulator sau bề mặt chung + Guard 2 lớp | **Partially superseded** | Proposed · đề xuất giao diện cũ + `SimulatorGateway` bị thay bởi `StationKernel` (ADR-019); giữ nguyên tắc Guard 2 lớp |
| [ADR-012](ADR-012-mot-danh-muc-xe-va-kich-ban.md) | Một danh mục xe (`config/vehicles.yaml`) và kịch bản trong `config/scenarios/` | **Current** | Proposed · mở rộng phân cấp `<station_profile>/<purpose>/` |
| [ADR-013](ADR-013-workflow-xac-dinh-llm-hai-dau.md) | Workflow xác định là xương sống; LLM ở hai đầu | **Current** | Proposed · Human Q4 APPROVED nguyên tắc (25/11) |
| [ADR-014](ADR-014-decision-trace-counterfactual-hitl.md) | DecisionTrace, sandbox counterfactual `applied=false`, vòng đời HITL AI-1/AI-4 | **Current** | Proposed · Human Q4 APPROVED nguyên tắc (25/11); đã triển khai G2–G5 & AI-1 G0–G4 |
| [ADR-015](ADR-015-pham-vi-mvp4-va-quy-tac-bang-chung.md) | Phạm vi MVP-4, hạng mục hoãn (Forecast F12/F13) & quy tắc bằng chứng | **Partially superseded** | Proposed · phần Forecast đã rút hẳn khỏi nhánh Showcase (G6-A); AI-1 & AI-4 HOW-TO đã được triển khai có kiểm soát; giữ quy tắc bằng chứng `eval/evidence/` |
| [ADR-016](ADR-016-livestation-cho-backend.md) | `LiveStation` cho backend | **Superseded** | Bị thay hoàn toàn bởi **ADR-018** và **ADR-019** (`LiveStation` đã xoá) |
| [ADR-017](ADR-017-guard-theo-hop-dong-an-toan-simulator.md) | Guard backend theo cùng hợp đồng an toàn vật lý với simulator | **Current** | Proposed · Physical Guard nằm tại `src/guard/physical/validator.py` (ADR-019) |
| [ADR-018](ADR-018-backend-chay-engine-simulator.md) | Backend chạy engine simulator (`HybridStation`) + policy B0/M2b/M3a/M3b | **Current** | Proposed · Human Q3 PROVISIONAL M3a (25/11); mở rộng bởi ADR-019 |
| [ADR-019](ADR-019-unified-core-hop-dong-dung-chung.md) | Unified Core: một kernel `StationKernel`, hợp đồng thuần stdlib ở `src/models/`, một policy registry | **Current** | Proposed · refactor đã hoàn tất và đóng băng (24/11) |
| [ADR-020](ADR-020-chuan-hoa-restful-api.md) | Chuẩn hoá RESTful API trên `/api/v1` | **Current** | Proposed · sửa đổi một phần ADR-008 |
| [ADR-021](ADR-021-interactive-showcase-runtime.md) | Interactive Showcase thống nhất trên `/`, 1 worker, clock hold leases & Battle Mode cô lập | **Current** | Proposed · ghi nhận quyết định đã triển khai ở G2–G5, G6-B |
| [ADR-022](ADR-022-sqlite-local-persona.md) | Persistence SQLite và persona cục bộ của G6-A | **Historical implementation** | Proposed · Hồ sơ giai đoạn G6-A. Runtime chuyển sang PostgreSQL/credential qua G7.1–G7.4B2 |
| [ADR-023](ADR-023-postgresql-data-foundation.md) | PostgreSQL, run isolation, versioned catalogs, persistent auth | **Proposed** | Hồ sơ thiết kế G7.0. Human đã duyệt checkpoint cục bộ G7.4B2. Phê duyệt ADR và public deployment là quyết định riêng |
| [ADR-024](ADR-024-simulation-reset-without-restart.md) | Simulation reset without service restart (R&D, opt-in) | **Proposed** | Showcase R&D PR-C1 (D-02 bước 1), tắt mặc định (`SIMULATION_RESET_ENABLED`) |

---

## 2. Quy tắc bảo toàn lịch sử ADR

- Đổi một quyết định kiến trúc → viết ADR mới và đánh dấu `Superseded` / `Partially superseded` ở ADR cũ, **không xoá lý do lịch sử**.
- Mọi con số dẫn trong ADR phải trỏ tới bằng chứng trong `eval/evidence/`.
- Nới ranh giới import trong `tests/test_architecture.py` bắt buộc đi kèm ADR.
- Lịch sử triage Phase 1 và sổ quyết định Human 25/11 (Q1–Q4, D-3…D-6) được lưu tại [`HANDOFF_HISTORY_2026-12-03.md` (archive)](../handoff/README.md#archive-handoff_history_2026-12-03) và [`docs/FEATURE_REGISTRY.md`](../FEATURE_REGISTRY.md).
