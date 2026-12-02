# ChargePilot Demo 3D — Chạy và kiểm thử cục bộ

## Replay offline

Chạy từ nhánh `demo-3d-integration`. Frontend cần Node 22 và npm. Hai trace gzip đã được sinh từ Python backend và được phục vụ như tài sản tĩnh.

```bash
cd frontend
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3001
```

Mở `http://127.0.0.1:3001/demo`. Thử khi backend tắt. Chọn lần lượt **Cao điểm tối · S9** và **Sụt nguồn & lỗi đầu nối · S9**. Cả hai chơi được với chín cổng, hai policy B0/M3a và biểu giá mô phỏng. Nút **Đặt lại phát** đưa con trỏ về phút 0. Nút **Reset kịch bản** cũng bỏ thay đổi seed, xe gấp, bản sao và sự cố tùy chỉnh.

## Backend biệt lập để thử hai vai trò

Mở một terminal ở thư mục gốc. Dùng Python 3.12 đã cài dependency bằng `make install` và cổng loopback riêng cho demo. Mỗi lần chạy tạo thư mục mới. Lần reset tiếp theo dừng server cũ bằng `Ctrl+C` và chạy lại khối lệnh để tạo DB mới.

```bash
source .simulator/bin/activate
export APP_ENV=development CHARGEPILOT_DEMO_ENABLED=1
export DEMO_RUN_DIR="$(mktemp -d /tmp/chargepilot-demo.XXXXXX)"
export DATABASE_URL="sqlite:///${DEMO_RUN_DIR}/demo.sqlite3"
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export CORS_ORIGINS=http://127.0.0.1:3001 CORS_ORIGIN_REGEX=
export LLM_PROVIDER=mock ASR_PROVIDER=mock OPENAI_API_KEY= OPENAI_BASE_URL=
export LANGCHAIN_TRACING_V2=false AGENT_DEMO_SERVICES=false
export CONTROL_LOOP_ENABLED=false NEGOTIATION_PROFILE=default SIM_TIME_SCALE=1 DECISION_TRACE_DIR=
python - <<'PY'
import json, os, secrets
from pathlib import Path

path = Path(os.environ['DEMO_RUN_DIR']) / 'accounts.json'
accounts = [
    {'email': 'resident@example.invalid', 'password': secrets.token_urlsafe(18), 'role': 'resident',
     'display_name': 'Cư dân demo', 'vehicle_model': 'VF8_NEW_2026'},
    {'email': 'operator@example.invalid', 'password': secrets.token_urlsafe(18), 'role': 'operator',
     'display_name': 'Operator demo'},
]
with open(path, 'x', encoding='utf-8', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
    json.dump(accounts, stream, ensure_ascii=False)
print(path)
PY
export SEED_USERS_JSON="$(cat "${DEMO_RUN_DIR}/accounts.json")"
python -m alembic upgrade head
python -m uvicorn src.main:app --host 127.0.0.1 --port 8001
```

Trong terminal frontend, dùng cùng host và cổng cho cả REST và WS.

```bash
cd frontend
NEXT_PUBLIC_API_URL=http://127.0.0.1:8001 \
NEXT_PUBLIC_WS_URL=ws://127.0.0.1:8001 \
npm run dev -- --hostname 127.0.0.1 --port 3001
```

`GET http://127.0.0.1:8001/api/v1/demo/capability` trả protocol `chargepilot-demo-v1` và `live_profile=CANONICAL`. Mở `accounts.json` trong thư mục tạm để lấy thông tin đăng nhập vừa tạo. Phiên mỗi vai trò nằm trong RAM. Với `CONTROL_LOOP_ENABLED=false`, trạm live xử lý sự kiện theo từng request (`request-driven`, không tự trôi đồng hồ nền liên tục); chỉ đặt `CONTROL_LOOP_ENABLED=true` khi cần vòng lặp nền trên DB SQLite tạm biệt lập này. `LLM_PROVIDER=mock` dùng để xác minh tích hợp local; cần provider thật đã cấu hình phía backend để nghiệm thu suy luận LLM thực.

## Trình diễn

1. **Cư dân.** Trong replay mặc định, tua tới 20:00 để thấy VF8 của Nguyễn Minh Anh đến với pin 52% và mục tiêu 85% lúc 06:30. Frame 06:29 ghi khoảng 58,0%. Kết quả này là dữ liệu mẫu của replay S9.
2. **Đặt lịch thật trên trạm demo.** Vào **Cư dân → Trợ lý Cư dân → Đặt lịch thật**. Đăng nhập Resident, nhập “Đặt trước sạc AC cho VF8_NEW_2026, pin 52% cần 65%, cắm xe lúc 20:00 và lấy lúc 06:30.” Gửi “Chốt lịch này” rồi bấm **Xác nhận lịch** sau khi xem đề xuất. Bấm **Tải đơn hiện tại** nếu thẻ booking chưa xuất hiện. Chọn **Đưa bản sao lịch này vào mô phỏng S9**. Khi chưa có Operator, yêu cầu ở trạng thái chờ.
3. **Vận hành và Battle.** Chuyển sang Operator và đăng nhập tài khoản riêng. Bấm **Áp dụng bản sao đã chọn** để chạy lại. Thành công sẽ đổi nhãn nguồn sang replay tính lại và tua gần lúc xe đến. Bật sự cố hoặc xe gấp để chạy lại với cùng bản sao, seed và các sự cố còn lại. Xe gấp cần cửa sổ 120 phút. Trong ngày mẫu, tua tới phút 420, 480, 540 và 600 để xem giảm 260 → 150 kW, lỗi DC-01-2, phục hồi nguồn và phục hồi cổng.
4. **KPI.** Mở bảng MT1–MT6. Cao điểm tối có chi phí B0/M3a lần lượt 1.018.933/955.040 ₫, đúng hạn 62,50% cho cả hai. Kịch bản sự cố có 993.037/953.803 ₫, đúng hạn 62,50%/56,25%. Hai trace mẫu ghi 0 phút vượt trần lấy mẫu và 0 vi phạm vật lý đã áp. Đây là kết quả của hai kịch bản, với biểu giá giả định.
5. **LIVE.** Trong tab Operator, bấm **Kết nối Live**. Trạm canonical hiển thị bốn cổng và trần 106 kW. Khi snapshot đã xác thực, thử giảm trần 40 kW, lỗi cổng DC-01-2 và phục hồi. Theo dõi sự kiện qua WebSocket. Chuyển sang Cư dân sẽ kết thúc chế độ LIVE. ChatPanel đọc trạm LIVE canonical, kể cả khi nền cảnh đang phát replay S9. Với provider thật hoặc LLM seam kiểm thử, dùng các câu hỏi WHY về nguy cơ trễ, WHAT-IF khi còn 50 kW và HOW-TO về mức nguồn cần thử để giữ cam kết.

## Các lệnh kiểm chứng

```bash
make check-all
python -m pytest src/simulator/tests -q
make web-check
make openapi-check
```

Khi đổi hợp đồng demo, sinh lại schema từ mã target bằng `make openapi` và `npm --prefix frontend run gen:api`. Khi đổi nguồn dữ liệu replay, chạy `python scripts/export_demo_traces.py` từ repo gốc. Nếu `test_nobody_imports_removed_compatibility_paths` bắt tệp trong `src/simulator/claude_rd/` local được Git ignore, dùng bản xuất HEAD vào `/tmp` và chép đúng các thay đổi của candidate để chạy nguyên bộ suite.

Kết quả kiểm thử đầy đủ (G0–G5, F1–F3), hash/provenance của 2 bundle S9 và các hạng mục còn `NOT_RUN` (đo WebGL/FPS trực tiếp trên Chrome/Intel UHD 620 và gọi provider LLM thật ngoài môi trường CI/sandbox) được ghi chi tiết trong [DEMO_PORT_PROGRESS.md](DEMO_PORT_PROGRESS.md).
