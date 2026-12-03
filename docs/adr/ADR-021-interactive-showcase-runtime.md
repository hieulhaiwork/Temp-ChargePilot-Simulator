# ADR-021 — Interactive Showcase Runtime & Operator Battle Isolation

- **Trạng thái:** Implemented (G2–G5, G6-B) · `Proposed` (chưa ghi nhận duyệt mentor chính thức)
- **Ngày ghi nhận:** 2026-12-03
- **Liên quan:** ADR-002, ADR-007, ADR-009, ADR-018, ADR-019

## 1. Bối cảnh

Trong quá trình hoàn thiện sản phẩm trên nhánh `feature/demo-showcase`, nhiều chế độ song song trước đây (Normal Operation, product Replay Mode, Experiment Mode, manual incident injection trên UI và 14 route tách rời) làm phân tán trải nghiệm và tăng rủi ro lệch trạng thái giữa frontend và backend.

## 2. Quyết định đã triển khai

1. **Một ứng dụng sản phẩm thống nhất tại `/`:** `InteractiveShowcase` (`frontend/src/components/interactive/InteractiveShowcase.tsx`) là giao diện sản phẩm duy nhất kết hợp vai trò Resident và Operator bằng scoped role sessions. 14 route cũ (`/demo`, `/login`, `/resident/*`, `/operator/*`) chỉ còn lightweight `redirect("/")`.
2. **Một Primary Live Runtime trong một worker (`--workers 1`):** FastAPI chạy một tiến trình sở hữu `HybridStation` (cấu hình sản phẩm mặc định `config/stations/hybrid_9port.yaml`, kịch bản Interactive `typical_day`), `SimulationClock` (pause/resume qua hold leases `/api/v1/demo/clock*`), event bus, WebSocket và checkpoint chat.
3. **Battle Mode cô lập hoàn toàn cho Operator:** `POST /api/v1/demo/battle` (`src/services/battle_service.py`) chỉ cho phép Operator chạy một lượt đồng thời (`429 Retry-After: 2`), khởi tạo 2 simulator mới hoàn toàn trong RAM với cùng workload/config/tariff/seed/incidents (`strict_incidents=True`) cho 2 policy phân biệt từ `src/optimizer/registry.py`, không chạm SQLite, Live WS, Live clock hay AI.
4. **Tách biệt công cụ nghiên cứu standalone:** Template replay tĩnh `src/simulator/viewer/chargepilot-replay.html` chỉ phục vụ CLI `src/simulator/run.py`, không phải chế độ sản phẩm.

## 3. Hệ quả

- Loại bỏ hoàn toàn product Replay/Experiment/Normal Operation và Forecast khỏi nhánh sản phẩm, giảm bề mặt lỗi và đồng bộ trạng thái Live.
- Vì trạng thái Live và WebSocket nằm trong RAM, backend bắt buộc giữ `--workers 1` (đa worker ngoài phạm vi Showcase).
- Battle provenance (`demo_trace_service.trace_revision()`) phụ thuộc Git metadata; việc chạy Battle trong Docker image không có `.git` được giữ là quyết định triển khai trì hoãn riêng.
