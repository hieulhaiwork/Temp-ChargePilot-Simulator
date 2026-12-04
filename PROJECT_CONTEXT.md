# PROJECT_CONTEXT.md — Quick Rehydrate (≤ 60 giây)

> Bản tóm tắt bối cảnh sản phẩm hiện hành của ChargePilot (**Interactive Showcase**, nhánh `feature/demo-showcase`).
> Quy tắc làm việc bắt buộc cho mọi agent ở [`AGENTS.md`](AGENTS.md); checkpoint và khoá chỉnh sửa ở [`docs/handoff/HANDOFF.md`](docs/handoff/HANDOFF.md).

## 1. Mục tiêu sản phẩm

- **ChargePilot (đề tài SC-16, nhóm T019):** Ứng dụng web và AI Agent điều phối lịch sạc và công suất cho **một bãi sạc EV hỗn hợp AC + DC mô phỏng** phục vụ Cư dân (Resident) và Vận hành (Operator).
- **Simulation-only:** Không điều khiển thiết bị EVSE thật, không OCPP, không thanh toán thật.
- **Sản phẩm hiện hành:** **Interactive Showcase** thống nhất trên route `/` (Next.js 16 + FastAPI). Các chế độ cũ (Normal Operation, Forecast, product Replay Mode, Experiment Mode) đã được rút khỏi nhánh sản phẩm này.

## 2. Kiến trúc & Ràng buộc hiện tại

- **Single Primary Live Runtime + 1 worker:** FastAPI (`src/main.py`) chạy một worker (`--workers 1`) vì trạng thái trạm, đồng hồ mô phỏng (`SimulationClock` + hold leases), WebSocket và checkpoint chat nằm trong RAM tiến trình.
- **Unified Core (ADR-018, ADR-019):** Một kernel dùng chung `StationKernel` (`src/simulator/core/kernel.py`) cho cả backend `HybridStation` (`src/simulator/hybrid_station.py`) và CLI nghiên cứu độc lập `HybridSimulator` (`src/simulator/hybrid.py`).
- **Catalog & Policy Registry:** Cấu hình sản phẩm mặc định là `hybrid_9port` (`config/stations/hybrid_9port.yaml`, trần lưới 260 kW, bước 1 phút), kịch bản Interactive `typical_day`, kịch bản Battle `hybrid_evening` và `hybrid_power_drop`. Policy tích hợp sẵn (`B0`, `M2b`, `M3a`, `M3b` đóng băng version `"1"`) đăng ký tập trung tại `src/optimizer/registry.py`.
- **Guard & An toàn vật lý (ADR-002):** Mọi lệnh tới trạm ở backend đi qua chokepoint `src/guard/dispatcher.py` (7 luật chính sách + Physical Guard `src/guard/physical/validator.py` + fail-safe sau khi áp).
- **Persistence:** SQLAlchemy 2 + Alembic trên **PostgreSQL** tại G7.4B2 (local-only), một advisory lock độc quyền cho một active run; restart tạo run UUID mới, terminal lịch sử giữ nguyên. REST/WS/SSE/job và runtime được fence theo run; horizon completed chỉ đọc snapshot cuối. DB lịch sử cũ giữ nguyên; chưa public.
- **Identity & Auth:** Xác thực JWT theo vai trò `resident` / `operator` phía server (`src/services/auth.py`). G7.4B2: cư dân dùng tài khoản cấp trước qua PostgreSQL + email/mật khẩu, xe theo chủ sở hữu. Operator bootstrap cục bộ opt-in (`LOCAL_OPERATOR_BOOTSTRAP=true`, non-production, demo enabled, peer và host loopback, Origin chính xác, không proxy). Nhiều phiên cùng tài khoản đồng bộ dữ liệu đã lưu, draft/chat/hold độc lập; JWT và user/xe persistent không thuộc operational run.
- **Battle Mode (Operator-only):** `POST /api/v1/demo/battle` (`src/services/battle_service.py`) chạy hai simulator trong RAM tách biệt hoàn toàn với Primary Live Runtime (không chạm DB, Live WS, Live clock hay AI).
- **AI-1 & AI-4:** AI-1 (`src/services/copilot/negotiation*.py`) quản lý vòng đời thương lượng SLA có consent và phê duyệt tường minh; AI-4 (`src/services/copilot/{why,what_if,recommendation,integration}.py`) cung cấp WHY (dựa trên `DecisionTrace`), WHAT-IF (sandbox chỉ đọc, `applied=false`) và HOW-TO theo hợp đồng có kiểu.
- **Nghiên cứu độc lập:** Simulator CLI (`src/simulator/run.py`) xuất `viewer.html` từ template `src/simulator/viewer/chargepilot-replay.html` (không phải chế độ sản phẩm). Baseline đóng băng 4 cổng nằm tại `eval/evidence/2026-11-24-unified-core-frozen-baseline/`.

## 3. Bất biến không được phá vỡ

1. Code trong `src/` là nguồn sự thật kỹ thuật; tài liệu `.md` chỉ tóm tắt.
2. LLM không bao giờ tự đặt kW, tạo `Command`, tắt Guard hay tự áp dụng phương án WHAT-IF.
3. Năng lượng kWh và mọi KPI vật lý do code xác định tính; `resident_id` lấy từ JWT phía server.
4. `requirements.txt` là manifest dependency duy nhất (qua `scripts/dependencies.py` cho `backend`, `runtime`, `simulator`).
5. Không tạo thêm tài liệu checkpoint trùng lặp tại đây; mọi tiến độ theo gate ghi ở `docs/handoff/HANDOFF.md`.

## 4. Liên kết tài liệu chuẩn

- Các giai đoạn và nguồn đóng góp: [Lịch sử phát triển](docs/DEVELOPMENT_HISTORY.md) · [Chỉ mục handoff](docs/handoff/README.md) · [Chỉ mục evidence](eval/evidence/FILE_INDEX.md)

- Khởi chạy & tổng quan sản phẩm: [`README.md`](README.md)
- Chỉ mục tài liệu trung tâm: [`docs/README.md`](docs/README.md)
- Kiến trúc & sơ đồ luồng: [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`docs/architecture_diagram.md`](docs/architecture_diagram.md)
- Yêu cầu & truy vết chức năng: [`docs/PRD.md`](docs/PRD.md) · [`docs/FEATURE_REGISTRY.md`](docs/FEATURE_REGISTRY.md) · [`docs/business-overview.md`](docs/business-overview.md)
- Cấu hình, Simulator & Eval: [`config/README.md`](config/README.md) · [`frontend/README.md`](frontend/README.md) · [`src/simulator/README.md`](src/simulator/README.md) · [`eval/README.md`](eval/README.md)
- Quyết định kiến trúc (ADR): [`docs/adr/README.md`](docs/adr/README.md)
- Bằng chứng & hồ sơ nộp: [`eval/evidence/README.md`](eval/evidence/README.md) · [`docs/DELIVERABLES.md`](docs/DELIVERABLES.md)
