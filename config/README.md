# Hướng dẫn cấu hình ChargePilot (`config/`)

Tài liệu này mô tả cấu trúc cấu hình sản phẩm từ **Product Finalization G1** và cách mở rộng trạm, kịch bản, policy bằng YAML mà không sửa mã Python.

## 1. Phân biệt các cấu hình trong repository

| Thành phần | Vị trí | Vai trò |
|---|---|---|
| **Station profile sản phẩm** | `config/stations/<profile_id>.yaml` | Catalog trạm sản phẩm chính thức. Mặc định: [`stations/hybrid_9port.yaml`](stations/hybrid_9port.yaml) (`station_id: CP-S9-DEMO`, 3 AC 11 kW + 6 DC 60 kW, lưới 260 kW). |
| **Kịch bản theo trạm & mục đích** | `config/scenarios/<profile_id>/<purpose>/<scenario_id>.yaml` | `<purpose>` gồm `battle` (đối chứng / benchmark) và `interactive` (khai báo ở G1, **chưa nối vào live runtime cho đến G3**). |
| **Replay chuyển tiếp** | [`demo/s9.yaml`](demo/s9.yaml) | Chỉ giữ metadata trình chiếu cho S9 Replay (`hero`, `scenario_descriptions`), **không** phải station profile vật lý độc lập. |
| **Fixture kiểm thử 4 cổng** | `tests/fixtures/stations/hybrid_4port.yaml` & `tests/fixtures/scenarios/` | Topology `mvp1` (2 AC + 2 DC, 106 kW) chỉ dùng cho kiểm thử hồi quy lịch sử và đối chiếu evidence cũ, **không** nằm trong product catalog. |
| **Danh mục xe & biểu giá** | [`vehicles.yaml`](vehicles.yaml), [`tariff.yaml`](tariff.yaml) | Danh mục xe và biểu giá mô phỏng dùng chung. |

> **Lưu ý phạm vi G1:** Kịch bản trong `config/scenarios/<profile_id>/interactive/` đã được catalog phát hiện và kiểm tra hợp lệ theo cấu hình trạm, nhưng **chưa được nối vào live runtime cho đến G3**.

## 2. Cách thêm một station profile mới bằng YAML

1. Tạo file `config/stations/<profile_id>.yaml` (tên file là `profile_id`, chỉ gồm `[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}`, không dùng symlink ra ngoài `config/`).
2. Khai báo đầy đủ schema `StationConfig`:
   - `station_id`, `name`, `timezone` (IANA timezone hợp lệ, vd `Asia/Ho_Chi_Minh`).
   - `power_limit_kw` và `grid_input_limit_kw` (phải bằng nhau nếu cùng khai báo), `power_conversion_efficiency`, `supply_mode` (`shared` hoặc `independent`, nếu `independent` bắt buộc khai `independent_grid_input_limit_kw` cho mọi vùng có cổng).
   - `zone_budgets_kw`, `physical_zone_cap_kw`, `dc_unplug_delay_minutes`, `step_minutes`, `horizon_hours`, `default_charging_efficiency`.
   - `cabinets` (danh sách tủ `cabinet_id`, `zone`, `output_limit_kw`) và `connectors` (`connector_id`, `max_power_kw`, `cabinet_id`, `zone`, `bay_id` không trùng).
   - `guard` và `optimizer`.
   - `planning`: `null` (dùng `LIVE_STRATEGY`) hoặc object `{policy_id, version, dc_charging_model, parameters}`.
   - `layout`: `null` hoặc sơ đồ `SiteLayout` hợp lệ khớp với `connectors`.
3. Tạo thư mục kịch bản tương ứng:
   - `config/scenarios/<profile_id>/battle/`
   - `config/scenarios/<profile_id>/interactive/`
4. Kích hoạt khi chạy backend bằng biến môi trường:
   ```bash
   STATION_PROFILE=<profile_id>
   ```
   Hệ thống sẽ tự phát hiện qua `catalog.list_station_profiles()` và phục vụ qua `/api/v1/station/config` mà không cần sửa code Python.

## 3. Cách thêm kịch bản (`battle` và `interactive`)

Tạo file `config/scenarios/<profile_id>/<purpose>/<scenario_id>.yaml` (`<purpose>` là `battle` hoặc `interactive`):

- `station_profile`: phải khớp chính xác `<profile_id>` của thư mục cha.
- `purpose`: phải khớp chính xác `<purpose>` (`battle` hoặc `interactive`).
- `scenario_id`: phải khớp chính xác tên file `<scenario_id>`.
- `power_limit_kw`: `0 < power_limit_kw <= config.grid_input_limit_kw`.
- `session_source`: hiện tại hỗ trợ `synthetic`.
- `incidents`: mọi `connector_fault` / `connector_restored` phải trỏ tới `connector_id` tồn tại trong station profile đó; `power_limit_change` không có `connector_id` và `0 < new_power_limit_kw <= config.grid_input_limit_kw`.

Ví dụ chạy benchmark trên kịch bản `battle`:

```bash
python eval/run_benchmark.py --station-profile hybrid_9port --scenario-purpose battle --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 --strict-incidents
```

## 4. Cách chọn policy và tham số lập lịch

Mọi policy được quản lý tập trung tại `src/optimizer/registry.py` (không hardcode danh sách policy ở backend hay frontend):

1. **Chọn policy toàn cục qua môi trường:** đặt `LIVE_STRATEGY=<policy_id>` (mặc định `M3a`).
2. **Gắn policy theo từng station profile:** trong `config/stations/<profile_id>.yaml`:
   ```yaml
   planning:
     policy_id: M3a          # Bất kỳ policy ID nào đã đăng ký trong registry
     version: "1"            # Tuỳ chọn; nếu khai báo phải khớp version trong registry
     dc_charging_model: null # Tuỳ chọn: synthetic_taper_v1 | vinfast_profiles_v0_1
     parameters:             # Tuỳ chọn: tham số thành phần cho live / parity benchmark
       optimizer_dc:
         horizon_minutes: 30
   ```
3. **Thứ tự ưu tiên khi runtime khởi động:** policy truyền tường minh (nếu có) > `planning.policy_id` trong station YAML > biến môi trường `LIVE_STRATEGY`.
4. **Policy mới:** đăng ký bằng `registry.register_policy(PolicySpec(...))` trong `src/optimizer/registry.py`; frontend (`GET /api/v1/simulation/policies`) tự nhận biết và đánh dấu policy đang chạy với `primary: true`.
