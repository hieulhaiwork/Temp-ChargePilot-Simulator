# Hướng dẫn cấu hình ChargePilot (`config/`)

Tài liệu này mô tả cấu trúc cấu hình sản phẩm từ **Product Finalization G1** và cách mở rộng trạm, kịch bản, policy bằng YAML mà không sửa mã Python.

## 1. Phân biệt các cấu hình trong repository

| Thành phần | Vị trí | Vai trò |
|---|---|---|
| **Station profile sản phẩm** | `config/stations/<profile_id>.yaml` | Catalog trạm sản phẩm chính thức. Mặc định: [`stations/hybrid_9port.yaml`](stations/hybrid_9port.yaml) (`station_id: CP-S9-DEMO`, 3 AC 11 kW + 6 DC 60 kW, lưới 260 kW). |
| **Kịch bản theo trạm & mục đích** | `config/scenarios/<profile_id>/<purpose>/<scenario_id>.yaml` | `battle` dành cho đối chứng và benchmark. `interactive` cung cấp nhu cầu và các mốc sự cố cho Primary Runtime khi khởi động Live. |
| **Nhân vật Showcase cục bộ** | [`demo_personas.yaml`](demo_personas.yaml) | Danh mục nhân vật Resident và Operator dùng cho luồng chọn persona cục bộ (`/api/v1/demo/personas`, `/api/v1/demo/session`). |
| **Fixture kiểm thử 4 cổng** | `tests/fixtures/stations/hybrid_4port.yaml` & `tests/fixtures/scenarios/` | Topology `mvp1` (2 AC + 2 DC, 106 kW) chỉ dùng cho kiểm thử hồi quy lịch sử và đối chiếu evidence cũ, **không** nằm trong product catalog. |
| **Danh mục xe & biểu giá** | [`vehicles.yaml`](vehicles.yaml), [`tariff.yaml`](tariff.yaml) | Danh mục xe và biểu giá mô phỏng dùng chung. |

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
- Với `interactive`, `start_time` là giờ địa phương của trạm, ví dụ `'12:00:00'`. Ngày bắt đầu lấy một lần theo múi giờ trạm lúc khởi tạo. `duration_hours` giới hạn thời gian đưa đầu vào kịch bản vào trạm.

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

## 5. Chạy kịch bản Interactive

`STATION_PROFILE` và `INTERACTIVE_SCENARIO` xác định duy nhất tệp `scenarios/<profile>/interactive/<scenario>.yaml`. Một tệp đúng schema ở thư mục đó có thể được chọn trực tiếp bằng ID. Để trống `INTERACTIVE_SCENARIO` để dùng runtime thông thường. Một lượt Interactive yêu cầu môi trường demo ngoài production, vòng điều khiển nền và dịch vụ booking thật.

Cùng cấu hình, seed và ngày bắt đầu tạo cùng danh sách yêu cầu nền. Yêu cầu đặt trước xuất hiện ở mốc tạo đơn, rồi xe đến ở mốc hẹn. Walk-in chỉ xuất hiện khi xe đến. Yêu cầu qua quy trình xét khả thi và lập lịch thông thường. Yêu cầu bị từ chối để lại sự kiện và không tạo booking. Booking của tài khoản cư dân là nhu cầu bổ sung.

Sự cố dùng phút tương đối từ lúc bắt đầu. Cùng phút, trạm nhận yêu cầu theo thứ tự ID sinh bởi bộ tạo tải, rồi xử lý sự cố theo thứ tự trong YAML. Vật lý dừng ở biên cho tới khi xử lý xong. Freeze Live dừng cả tiến độ kịch bản và vật lý. Hết thời lượng, trạm tiếp tục phục vụ lịch đang có và nhận lịch mới. Không tự lặp hay đổi kịch bản giữa lượt.

### Khởi động một lượt `typical_day` (Showcase cục bộ)

Chạy tại thư mục gốc với Python backend đã kích hoạt. Mỗi lượt dùng một DB SQLite riêng dưới `data/interactive-runs/`. Lượt đã nhận DB được đánh dấu một lần. Muốn chạy lại, tạo run ID và DB mới. Lệnh khởi động dùng đúng một worker và không bật reload.

API chọn nhân vật cục bộ (`/api/v1/demo/personas`, `/api/v1/demo/session`) chỉ mở khi đồng thời thoả: `APP_ENV != production`, `CHARGEPILOT_DEMO_ENABLED=1`, `APP_HOST` là loopback (`127.0.0.1` / `localhost` / `::1`, mặc định của `Settings` là `0.0.0.0` nên cần đặt tường minh), request đi trực tiếp qua loopback (không qua proxy header) và `Origin` thuộc `CORS_ORIGINS` trên loopback.

```bash
mkdir -p data/interactive-runs
run_dir="$(mktemp -d data/interactive-runs/run-XXXXXXXX)"
export INTERACTIVE_RUN_ID="${run_dir##*/}"
export DATABASE_URL="sqlite:///$run_dir/station.db"
export APP_ENV=development CHARGEPILOT_DEMO_ENABLED=1 APP_HOST=127.0.0.1
export CORS_ORIGINS=http://localhost:3000
export STATION_PROFILE=hybrid_9port INTERACTIVE_SCENARIO=typical_day LIVE_STRATEGY=M3a
export SIM_TIME_SCALE=60 CONTROL_LOOP_ENABLED=true AGENT_DEMO_SERVICES=false
export NEGOTIATION_PROFILE=default LLM_PROVIDER=mock LANGCHAIN_TRACING_V2=false

make migrate
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Ở terminal thứ hai, từ thư mục gốc:

```bash
cd frontend
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 NEXT_PUBLIC_WS_URL=ws://127.0.0.1:8000 npm run dev
```

Mở `http://localhost:3000`, chọn nhân vật **Resident** hoặc **Operator** từ danh mục [`demo_personas.yaml`](demo_personas.yaml) (không cần nhập email/mật khẩu hay seed `SEED_USERS_JSON` cho luồng Showcase cục bộ chính). Phiên chọn nhân vật vẫn cấp JWT và backend vẫn thực thi đầy đủ kiểm tra vai trò và quyền sở hữu trên SQLite run database; endpoint `/api/v1/auth/login` vẫn tồn tại khi cần dùng tài khoản đăng nhập.

> **Lưu ý triển khai:** Public Showcase deployment chưa được nghiệm thu. Đây là quyết định triển khai đang chờ xử lý, không mở lại Normal Operation và không nới ranh giới loopback để cho phép truy cập công khai không xác thực.

## 6. Chạy Battle Mode độc lập (Product Finalization G4)

Trên giao diện Live của Ban quản lý (Operator), nút **⚔️ Battle Mode** mở popup đối chứng hai thuật toán độc lập hoàn toàn với Primary Live Runtime:

- Danh sách kịch bản lấy động từ `GET /api/v1/simulation/scenarios` (chỉ các tệp trong `config/scenarios/<STATION_PROFILE>/battle/*.yaml`, tự động loại trừ kịch bản `interactive`).
- Danh sách policy lấy động từ `GET /api/v1/simulation/policies` (mọi policy đã đăng ký trong `src/optimizer/registry.py`).
- Khi Operator chọn một kịch bản Battle và hai policy khác nhau rồi bấm **Bắt đầu Battle**, `POST /api/v1/demo/battle` khởi tạo hai simulator mới tách biệt trên cùng cấu hình trạm, cùng biểu giá, cùng workload tổng hợp (tạo một lần rồi sao chép sâu cho hai bên) và cùng chuỗi sự cố (`strict_incidents=True`), không đụng tới DB Live, WebSocket hay đồng hồ Live.
