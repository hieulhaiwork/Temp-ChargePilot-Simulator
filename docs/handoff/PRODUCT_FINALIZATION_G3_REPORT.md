# Product Finalization G3 — Interactive Scenario

Chủ dự án giao G3 sau khi đóng G0–G2. Mốc nghiệm thu G2 v3 là mirror `d1eae7b`. Working tree cục bộ ở `feature/demo-showcase` / `437bbb2` chứa G2 v3 và các thay đổi tích lũy chưa commit. Mirror không có trong Git cục bộ. Phạm vi lượt này là đưa kịch bản Interactive vào Primary Runtime và hiển thị metadata Live.

## Cách trạm hoạt động

- Catalog G1 nạp `config/scenarios/<profile>/interactive/<scenario>.yaml` theo `STATION_PROFILE` và `INTERACTIVE_SCENARIO`. Cấu hình thiếu, sai trạm, sai mục đích hoặc ngoài môi trường demo bị từ chối. Khi không chọn kịch bản, startup thông thường vẫn dùng đường cũ.
- Trạm dùng ngày địa phương được chốt lúc khởi tạo và giờ trong YAML. `typical_day` bắt đầu 12:00 với 260 kW. Simulator nhận giới hạn ban đầu qua lệnh reset khi dựng trạm. Đồng hồ G2 dùng cùng mốc và bắt đầu đếm sau khi hoàn tất dữ liệu phút 0 và lập lịch khởi tạo.
- Bộ tạo tải hiện có chạy một lần cho lượt vận hành. Đặt trước vào cửa sổ xét lịch tại thời điểm tạo yêu cầu, rồi xuất hiện vật lý vào giờ hẹn. Walk-in chỉ đi vào khi đến. Yêu cầu chưa tới giờ nằm trong lịch riêng của dịch vụ kịch bản. Yêu cầu đến hạn dùng admission, khóa booking, kho idempotency và control loop hiện có. Booking bị từ chối để lại sự kiện riêng. Tài khoản nền có định danh riêng theo run và không có mật khẩu.
- Đường đồng bộ đọc, vòng nền và acquire freeze đều dừng trước khi vượt biên chưa xử lý. Cùng phút, hệ thống xử lý yêu cầu theo thứ tự ID bộ sinh rồi áp sự cố theo thứ tự YAML. Trạm dùng lịch quyết định hiện có để xử lý mốc xe đặt trước đến. Sự cố đi qua cùng đường control loop và kiểm tra an toàn. Nếu lỗi bất ngờ khiến kết quả không xác định hoặc đọc lại thấy phân bổ thiếu an toàn, run giữ nguyên biên và ghi log. Run đã dùng không tự chạy lại. Freeze dừng tiến độ kịch bản và giữ quy tắc lease, TTL và resume của G2.
- Booking của cư dân dùng cùng Primary Runtime và DB với xe nền. Hết thời lượng, lịch đầu vào kịch bản kết thúc. Trạm vẫn vận hành và có thể nhận booking.
- REST/WS Operator bổ sung metadata từ cùng snapshot trạng thái trạm. Cảnh Live đọc profile, tên/ID, policy, giờ bắt đầu, số phút đã chạy và trạng thái kịch bản từ backend. Hai góc nhìn cùng quan sát một kết nối Live đã xác minh. Thay đổi áp dụng cho vận hành, booking và sự cố (F2, F3, F4, F5).

## DB cô lập và chạy một lượt mới

Backend chỉ nhận SQLite mới đã migrate tại `data/interactive-runs/<run-id>/station.db`, với marker tạo độc quyền trước khi ghi. Backend từ chối DB thường, DB có dữ liệu và run đã nhận. Dùng quy trình sau tại thư mục gốc với môi trường Python backend đã kích hoạt:

```bash
mkdir -p data/interactive-runs
run_dir="$(mktemp -d data/interactive-runs/run-XXXXXXXX)"
export INTERACTIVE_RUN_ID="${run_dir##*/}"
export DATABASE_URL="sqlite:///$run_dir/station.db"
export APP_ENV=development CHARGEPILOT_DEMO_ENABLED=1 CORS_ORIGINS=http://localhost:3000
export STATION_PROFILE=hybrid_9port INTERACTIVE_SCENARIO=typical_day LIVE_STRATEGY=M3a
export SIM_TIME_SCALE=60 CONTROL_LOOP_ENABLED=true AGENT_DEMO_SERVICES=false
export NEGOTIATION_PROFILE=default LLM_PROVIDER=mock LANGCHAIN_TRACING_V2=false
read -rsp 'Mật khẩu Resident: ' RUN_RESIDENT_PASSWORD; printf '\n'
read -rsp 'Mật khẩu Operator: ' RUN_OPERATOR_PASSWORD; printf '\n'
export RUN_RESIDENT_PASSWORD RUN_OPERATOR_PASSWORD
export SEED_USERS_JSON="$(python - <<'PY'
import json
import os

print(json.dumps([
    {"email": "resident@example.invalid", "role": "resident", "display_name": "Cư dân demo",
     "vehicle_model": "VF3", "password": os.environ["RUN_RESIDENT_PASSWORD"]},
    {"email": "operator@example.invalid", "role": "operator", "display_name": "Vận hành demo",
     "password": os.environ["RUN_OPERATOR_PASSWORD"]},
]))
PY
)"
unset RUN_RESIDENT_PASSWORD RUN_OPERATOR_PASSWORD
make migrate
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Terminal thứ hai, tại thư mục gốc:

```bash
cd frontend
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 NEXT_PUBLIC_WS_URL=ws://127.0.0.1:8000 npm run dev
```

Mở `http://localhost:3000/demo`, chọn **Kết nối Live**, đăng nhập Operator bằng `operator@example.invalid`. Sau khi có snapshot, chuyển góc nhìn Cư dân, mở trợ lý và đăng nhập `resident@example.invalid`. Các biến môi trường và cách thêm kịch bản được mô tả trong [hướng dẫn cấu hình](../../config/README.md).

## Bằng chứng nghiệm thu

| AC | Bằng chứng tự kiểm |
|---|---|
| 01–02 | Test chọn `typical_day` và fixture ID mới, từ chối cross-profile/Battle/sai cổng. Lifespan thật dùng giờ địa phương 12:00, policy M3a, trần 260 kW và clock 60×. |
| 03–05 | Sinh lại 16 yêu cầu giống nhau. Kiểm DB và phiên vật lý tại mốc tạo reservation, mốc xe đến và mốc walk-in. Kiểm yêu cầu walk-in tương lai chưa xuất hiện và chỉ được tạo một lần. |
| 06, 09 | Tài khoản Resident thật xác thực và book thêm qua dịch vụ nghiệp vụ lúc freeze. Kiểm dữ liệu DB, trạng thái vật lý, AI-1 scan, AI-4 WHAT-IF và an toàn setpoint. Hồi quy G2 có thêm HOW-TO và hard-safety. |
| 07–08 | Fake clock kiểm các đường đọc, vòng nền và acquire chạm biên. Sự cố ở phút 5/8, xử lý giảm tải qua dispatcher, không bắt kịp thời gian đóng băng. Kiểm sự cố lỗi giữ biên. |
| 10 | Snapshot HTTP/WS mang metadata thật từ station overview. Vitest kiểm metadata, trạng thái xe/sự cố và cùng góc nhìn trong workspace Live. |
| 11 | Lifespan nhận DB rỗng, từ chối DB thường, DB chứa dữ liệu và restart run đã dùng. Yêu cầu bất khả thi ghi nhận từ chối, không lặp đầu vào sau horizon. |
| 12 | Đối chiếu working tree với mốc tiếp nhận, giữ nguyên kernel, optimizer, coordinator, Guard, AI-1/AI-4, schema DB, dependencies, CI/CD và benchmark. |
| 13–14 | Xem kết quả lệnh và trạng thái còn lại bên dưới. Hướng dẫn chạy dùng migration hiện có và run ID mới. |

## Tệp triển khai

| Tệp | Trách nhiệm |
|---|---|
| `src/config.py`, `.env.example`, `src/api/demo.py` | Cấu hình chọn scenario/run và dùng chung điều kiện bật demo. |
| `src/main.py`, `src/services/repository.py` | Nhận DB riêng, kiểm migration và data sạch, tạo tài khoản nền kiểu insert-only, tích hợp vòng đời startup/shutdown. |
| `src/services/interactive_scenario.py` | Nạp catalog, sinh lịch đầu vào, theo dõi biên, phát booking/sự cố và báo trạng thái. |
| `src/services/runtime.py`, `src/services/control_loop.py` | Chặn đường tiến vật lý tại biên, xử lý sự kiện rồi mới tiến tiếp, từ chối freeze chưa nhất quán. |
| `src/services/charging_service.py`, `src/services/simulation_service.py` | Dùng luồng nghiệp vụ hiện có cho booking và sự cố từ kịch bản với ID sự kiện ổn định. |
| `src/models/api.py`, `src/models/events.py`, `src/services/station_service.py` | Metadata snapshot và sự kiện ghi nhận yêu cầu nền bị từ chối. |
| `frontend/src/lib/demo/{contract,liveAdapter}.ts`, `frontend/src/components/demo/DemoWorkspace.tsx` | Ánh xạ và hiển thị metadata Interactive qua Live đã xác minh. |
| `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts` | Snapshot hợp đồng và type sinh lại. |
| `tests/test_services/test_interactive_scenario.py`, `tests/fixtures/scenarios/interactive_boundaries.yaml`, `tests/__init__.py` | Kiểm thử tích hợp, fixture sự cố ngắn và ngăn env demo rò vào bộ hồi quy. |
| `frontend/src/test/demo-live-adapter.test.ts`, `frontend/src/test/demo-page-ui.test.tsx` | Mở rộng kiểm thử snapshot và luồng workspace hiện có. |
| `config/README.md`, `docs/FEATURE_REGISTRY.md`, ba tệp handoff G2/G3/checkpoint | Hướng dẫn vận hành, bằng chứng kỹ thuật, trạng thái nghiệm thu G2 và handoff G3. |

## Kết quả nghiệm thu độc lập G3 v1 (Tech Lead)

> **Ghi chú nguồn bằng chứng:** Toàn bộ kết quả dưới đây thuộc lượt **nghiệm thu độc lập G3 v1 của Tech Lead** trên mirror commit `a97b573` (đã được Project Owner chấp nhận đóng G3), được đồng bộ lại vào báo cáo này trong lượt G4 v2 do Codex hết quota ở bước chốt báo cáo — **không** phải bài chạy mới của Gemini.

| Hạng mục kiểm chứng | Kết quả nghiệm thu độc lập (Tech Lead @ mirror `a97b573`) |
|---|---|
| Backend toàn phần (`tests/`) | **PASS** — `1120 passed` |
| Backend tập trung G2/G3/architecture | **PASS** — `61 passed` |
| Simulator minimal dependency (`src/simulator/tests/`) | **PASS** — `180 passed` |
| Frontend Vitest | **PASS** — `112 passed` trên `26` tệp |
| Frontend lint, typecheck & default Turbopack build | **PASS** |
| Python Ruff/format, OpenAPI, docs, offline eval, `git diff --check` | **PASS** |
| Chạy đầy đủ 24h `typical_day` (`M3a`) & smoke SQLite/WS/clock hold xuyên tầng | **PASS** — 16 yêu cầu nền (10 nhận, 6 từ chối), xác minh cô lập DB & clock hold xuyên tầng |
| Trạng thái G3 | **ACCEPTED · CLOSED** |
