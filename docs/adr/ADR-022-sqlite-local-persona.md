# ADR-022 — SQLite-Only Persistence & Local Loopback Demo Personas

- **Trạng thái:** Implemented (G6-A v2) · `Proposed` (chưa ghi nhận duyệt mentor chính thức)
- **Ngày ghi nhận:** 2026-12-03
- **Liên quan:** ADR-005 (sửa đổi một phần), ADR-006 (sửa đổi một phần), ADR-021

## 1. Bối cảnh

Cấu hình đa database cũ (SQLite cục bộ + PostgreSQL/Neon trên staging/CI) và quy trình đăng nhập bắt buộc seed email/mật khẩu gây tốn chi phí bảo trì cho phiên bản Interactive Showcase cục bộ và phát sinh nhánh code/test PostgreSQL không còn dùng.

## 2. Quyết định đã triển khai

1. **SQLite-only với Alembic:** Chuẩn hoá `src/db/` và `migrations/` chỉ hỗ trợ SQLite (`PRAGMA foreign_keys=ON`, WAL mode cho file DB), loại bỏ driver `psycopg`/`psycopg-binary` khỏi `requirements.txt` và từ chối URL `postgresql://` / `postgres://` ngay từ cấu hình/migration.
2. **Mỗi phiên Interactive Showcase dùng một run DB cô lập:** Lưu tại `data/interactive-runs/<run-id>/station.db`, claim theo `INTERACTIVE_RUN_ID`, chạy `make migrate` trước khi khởi động backend.
3. **Persona demo cục bộ có ranh giới bảo mật loopback chặt:** Danh mục nhân vật khai báo tại `config/demo_personas.yaml` và phục vụ qua `/api/v1/demo/personas`, `/api/v1/demo/session`. Chỉ bật khi đồng thời thoả:
   - `APP_ENV != production`
   - `CHARGEPILOT_DEMO_ENABLED=1`
   - `APP_HOST` là địa chỉ loopback (`127.0.0.1`, `localhost`, `::1`)
   - Request đến trực tiếp từ loopback, không chứa proxy header (`Forwarded`, `X-Forwarded-*`), và `Origin` (nếu có) thuộc `CORS_ORIGINS` trên loopback.
4. **Giữ nguyên JWT & quyền sở hữu phía server:** Phiên persona vẫn cấp JWT có `role` và `user_id` riêng (`demo-<persona_id>`), thực thi đầy đủ kiểm tra phân quyền và ownership ở backend. Luồng credential `POST /api/v1/auth/login` vẫn được giữ nguyên cho môi trường production/CI smoke.

## 3. Hệ quả

- Khởi chạy Showcase cục bộ không cần dịch vụ DB ngoài hay nhập mật khẩu thủ công, đồng thời vẫn kiểm soát quyền và cô lập dữ liệu giữa các lượt chạy.
- Public Showcase deployment (truy cập công khai qua Internet) **không** được phép nới ranh giới loopback này và vẫn là quyết định triển khai trì hoãn riêng.
