# src/simulator/AGENTS.md — Quy tắc cho Simulator & Research CLI

Áp dụng cho **mọi AI coding agent** làm việc trong `src/simulator/`, bổ sung (không thay thế) cho quy tắc chung tại [`../../AGENTS.md`](../../AGENTS.md).

## 1. Ranh giới Unified Core & Standalone (ADR-018, ADR-019)

- **Một kernel dùng chung:** `StationKernel` (`src/simulator/core/kernel.py`) phục vụ cả:
  - Backend Interactive Showcase qua `HybridStation` (`src/simulator/hybrid_station.py`), và
  - CLI nghiên cứu độc lập `HybridSimulator` (`src/simulator/hybrid.py`, `src/simulator/run.py`).
- **Biên chạy tối thiểu (minimal isolation):** Mọi module trong `src/simulator/` (trừ adapter backend `hybrid_station.py` khi chạy trong backend) phải chạy được chỉ với profile `simulator` (`python scripts/dependencies.py install simulator`: `ev2gym==2.0.0 --no-deps`, `gymnasium`, `numpy`, `scipy`, `pytest`), **không** phụ thuộc FastAPI, SQLAlchemy, LangGraph hay LLM. Ranh giới này được khoá bởi `tests/test_architecture.py` và job CI `simulator`.
- **Không sửa lõi đóng băng:** Các policy `B0`, `M2b`, `M3a`, `M3b` (version `"1"` trong `src/optimizer/registry.py`), Physical Guard (`src/guard/physical/validator.py`) và mô hình vật lý sạc là bất biến trong đợt Product Finalization. Không chỉnh vật lý hay ngưỡng chỉ để ép kịch bản đạt.

## 2. Provenance mô phỏng & đơn vị

- **EV2Gym AC vs DC extension:** Ghi rõ phần AC dùng thành phần `EV.step()` của EV2Gym (`2.0.0`), còn đường cong DC (`src/simulator/core/charging_models/`) là phần mở rộng tổng hợp có cấu hình, không phải dữ liệu đo OEM.
- **Setpoint ≠ công suất thực nhận:** Tách bạch công suất đặt, công suất đầu ra thực, điện năng vào pin (`delivered_battery_kwh`) và điện năng lấy từ lưới (`delivered_grid_kwh`); hiệu suất chuyển đổi và hiệu suất pin chỉ tính một lần.
- **Không trộn số liệu khác điều kiện:** Không gộp KPI của fixture nghiên cứu 4 cổng (`src/simulator/scenario/mvp1.json`) với cấu hình Showcase 9 cổng (`config/stations/hybrid_9port.yaml`) hay số đo hiệu năng G6-B vào cùng một bảng mà không ghi rõ `TimeConfig`, topology, seed và nguồn.
- **Standalone research viewer:** `src/simulator/run.py` xuất `viewer.html` từ template `src/simulator/viewer/chargepilot-replay.html`. Đây là công cụ phân tích nghiên cứu offline, **không** phải chế độ sản phẩm Interactive Showcase.

## 3. Nghĩa vụ kiểm chứng

Khi thay đổi mã trong `src/simulator/`:
1. Chạy bộ kiểm thử tối thiểu: `pytest src/simulator/tests -q --tb=short -p no:cacheprovider` (bao gồm golden regression `golden/mvp2_outputs.json` và `golden/v1_2_outputs.json`).
2. Kiểm tra lại xuất CLI bằng thư mục tạm: `python -m src.simulator.run --scenario mvp1 --output-dir /tmp/chargepilot-sim-check` (xác nhận `report.json`, `replay.json`, `viewer.html`, `events.json`, `power_trace.csv`, `vehicles.csv`).
3. Chạy kiểm ranh giới kiến trúc `pytest tests/test_architecture.py` khi có thay đổi import.
4. Không lưu thư mục đầu ra nghiên cứu mặc định của simulator (gitignored) vào Git hoặc Docker image.
