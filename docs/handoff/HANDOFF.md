# HANDOFF — ChargePilot

**G8.5 · HANDOFF_READY** · Lock RELEASED (Codex). Human duyệt vá G8.5 A–E trên mirror merge optimizer `7ca61d6`; detached HEAD, index sạch khi tiếp nhận. Checkpoint G8.4 v2 cũ: RECOVERABLE. Patch local tự kiểm; chưa Human nghiệm thu/reviewer độc lập. Không commit/push, giữ thuật toán/Guard/schema và phạm vi Showcase local.

## 0. Giao thức tiếp nhận

Theo [AGENTS](../../AGENTS.md): đọc checkpoint, chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`.
MINOR: lệch tham chiếu nhỏ; RECOVERABLE: checkpoint cũ hoặc ref khác nhưng nội dung xác minh được; BLOCKING: xung đột quyền hoặc nguy cơ ghi đè. Repository thắng checkpoint.
Ghi approval, phạm vi, khoá chỉnh sửa trước khi sửa; giữ work của agent khác, ghi PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao. Human duyệt gate/ADR/Git/deploy/dữ liệu lịch sử; reviewer độc lập xác minh.

## 1. G8.5 — Bằng chứng bàn giao

- Launcher nạp registry optimizer đã merge trong sản phẩm: sáu policy Live (B0, M2b, M3a, M3b, M3a-RCL, RT3-C2); LAB2-BBF chỉ Battle. Tôn trọng policy ghim bởi profile, xóa override Live cũ khi chuyển về Stable; vẫn giữ gate production, research CLI opt-in.
- Resident bấm đề xuất để tạo quote mới, không tự book; chỉ xác nhận quote khả thi, giữ xe/role/mode, không lặp đề xuất vô ích, báo rõ lỗi và booking thành công. Form 12 giờ và cuối run; không thu hẹp horizon của admission nội bộ/AI.
- Battle có nút trong panel Operator, lý do vô hiệu hóa cụ thể và được mở sau run hoàn tất khi đã xác minh snapshot. RBAC/run fence vẫn kiểm tra; không mở các thao tác Live khác. Reset có xác nhận, loại trừ Battle đồng thời, giữ tài khoản/lịch sử và xác minh run mới trong Launcher.
- **PASS** full backend 1.434 test trên PostgreSQL riêng; 17 focused test trên code cuối (gồm 2 regression bổ sung), frontend 121 test + targeted 5 test sau bổ sung assertion panel, lint/typecheck/build; smoke Launcher + Chromium + PostgreSQL + Mock AI: RT3-C2 Live, B0 vs RT3-C2 Battle, Kiosk guard, VF8 chọn đề xuất/confirm, Reset UUID mới được Launcher nhận, Restart M3b. Battle completed kiểm backend bằng test PostgreSQL thật.
- **NOT_RUN** Docker Compose thật, live AI, Chromium completed-run Battle, public deployment, đo/tu chỉnh chất lượng optimizer. Chờ Human nghiệm thu trên laptop; không đổi schema 0011, thuật toán, physics, Guard hay lịch sử. [Báo cáo](CURRENT_REPORT.md).

## 1b. G8.4 v2 — Bằng chứng bàn giao

- Continuous Kiosk: dự báo lại phút commit xác định, chờ ranh giới quyết định thật nếu cần, kiểm lại toàn bộ trạng thái và cam kết; không tạo hold, không bỏ Guard hoặc safety. Probe booking Resident 12 giờ PASS 3/3 ở 30× và 3/3 ở 120×; vẫn từ chối trạng thái không xác minh được.
- Smoke Chromium + PostgreSQL fixture thật PASS (Existing DB thay bước Docker); full backend 1.235 PASS trước bổ sung xử lý ranh giới cuối; focused regression code cuối 18/18 PASS và hash tương thích lịch sử; check-fast 73 tooling tests PASS. Docker thật/live AI/public NOT_RUN.
- Giữ schema 0011, UI, RBAC, Resident admission, physics/optimizer và các gate khác. [Báo cáo](CURRENT_REPORT.md). Human chạy kiểm tra trên laptop, review độc lập và quyết định gate.

## 1a. Bằng chứng giữ lại — G8.3 v2

- Patch incremental trên đúng nội dung G8.3 (mirror nền `29c2cd7` + patch G8.3). Human báo lỗi hai vùng giao diện: dùng grid hai hàng để các camera preset có vùng riêng dưới panel (login, Operator thu gọn/mở rộng, Resident, đóng panel). Renderer giữ nguyên theo chữ ký topology; snapshot polling không còn tái khởi tạo WebGL/OrbitControls chỉ vì Map mới; khi topology thật đổi vẫn dựng lại.
- **PASS** frontend lint/typecheck/116 Vitest tests/production build. Regression kiểm polling ẩn danh cập nhật telemetry và giữ renderer/camera, topology thật đổi thì dựng lại, camera row độc lập với panel ở cả Freeze/Continuous. **NOT_RUN** Chromium thật (không có executable khả dụng), Docker/live AI/full backend; không sửa backend, optimizer, Guard, schema hay admission. Chờ Human nghiệm thu trực quan.
- Trace `background_request_rejected` là từ chối admission của yêu cầu xe nền; không có booking mới cho yêu cầu đó. Các mốc/SOC trong detail là gợi ý thay đổi, chưa phải lịch cam kết. Giải thích thêm tại [báo cáo](CURRENT_REPORT.md). Không stage/commit/push.

### G8.3 — Bằng chứng giữ lại

- Operator dashboard: Tổng quan / Phiên & Lịch / Cảnh báo & Duyệt HITL / AI Copilot, bảng mở rộng, đầu nối AC/DC, KPI có đơn vị, lịch slot thật, danh sách phiên/hàng đợi, lọc tick, quyết định thực và badge HITL; Battle vẫn biệt lập.
- Runtime do Launcher Start, đăng xuất không Stop. Quan sát 3D chỉ đọc không cần Operator JWT, projection không có booking ID/SOC/danh tính; chi tiết Operator vẫn dùng JWT và WS đã xác minh. Resident tự đăng ký trên Showcase đang active, role cố định, không chiếm domain demo/legacy/persona. Tạo thêm Operator demo qua Launcher admin local sau Check DB và Stop, giữ advisory owner guard; mật khẩu sinh ngẫu nhiên.
- **PASS** HTTP Launcher + PostgreSQL 16 thật, 28 backend tests, 73 tooling tests, frontend 115 tests, lint/typecheck/build, OpenAPI, diff check. **NOT_RUN** Chromium thật do thiếu binary, Docker, live AI, full backend suite. Chưa nghiệm thu độc lập; không public deploy, không bật backend ra ngoài loopback, không đổi schema 0011/Guard, không stage/commit/push. [Báo cáo](CURRENT_REPORT.md).

### G8.2 v4 — Bằng chứng giữ lại

- Human duyệt tách Launch Config / Demo Accounts, chỉ nhận `@example.demo.invalid` và đúng 2 legacy identity khớp role, tạo 2 demo trên New Database; Existing DB check chỉ đọc, có khởi tạo tường minh vai trò thiếu trên DB chưa dùng.
- Reset demo/legacy chỉ tại DB local đúng schema, Stop và ownership lock 701019; tạo hash scrypt mới, không sửa identity/role/xe/booking/lịch sử. JWT demo cũ mất hiệu lực do hash binding; token tài khoản khác giữ nguyên. Không endpoint public, không đổi migration hay run mode.
- **PASS** make check-fast (68 tooling tests), 82 backend regression trên PostgreSQL thật, DOM jsdom và HTTP/PG16 (reset demo + legacy sau run, owner guard, JWT cũ từ chối, token khác còn hợp lệ); **NOT_RUN** Docker/Chromium thật, full backend, live AI. Xem [báo cáo](CURRENT_REPORT.md). Không mở gate G8.3.

### G8.2 v3 — Bằng chứng giữ lại

- Human duyệt New Database và Create Accounts tách khỏi Start. Patch incremental trên G8.2 v2; giữ DB, schema 0011, seed CLI create-only, ownership guard, password 6–256 và runtime. Start không nhận account chưa provision; có thể chuẩn bị phần schema/catalog còn thiếu trên checkpoint hợp lệ chưa dùng và đã đủ hai vai trò.
- **PASS** check-fast (63 tooling tests), DOM jsdom kiểm nút và payload, HTTP Launcher với PostgreSQL 16 riêng: provision lần lượt hai vai trò không tạo run/không mở app, thiếu một role chặn Start, đủ hai role khởi chạy Freeze và Continuous, sau run chặn provision. Docker thật/Chromium E2E/full backend **NOT_RUN**. Xem [báo cáo](CURRENT_REPORT.md). Chờ Human áp patch và nghiệm thu độc lập.

### G8.2 v2 — Bằng chứng giữ lại

- Patch bổ sung áp trên G8.2, không áp trực tiếp lên G8.1. Đổi nhãn New Database, hiển thị trạng thái lưu mật khẩu demo/ô nhập mật khẩu hiện có, quy tắc tạo tài khoản 6–256 ký tự dùng chung tại backend/Launcher. Giữ login, hashing, create-only, run mode và DB schema. Chưa triển khai Sign up.
- **PASS** check-fast (56 tooling tests), 42 test backend trên PostgreSQL 16 riêng (gồm strict/nonstrict tạo mật khẩu 6, từ chối 5, login), DOM jsdom kiểm giao diện và thao tác lưu/hiện/ẩn/xóa mock. **NOT_RUN** browser thật/Docker thật, full backend. Chi tiết [báo cáo](CURRENT_REPORT.md). Chờ Human áp patch và nghiệm thu.

### G8.2 — Bằng chứng giữ lại

- Human duyệt Continuous phương án B và polish Launcher. Patch trên mirror `833ac6b` (main); không commit/push, không đổi migration 0011 hoặc xóa DB. Freeze giữ mặc định; mode bất biến theo run; Continuous không tạo lease tương tác cho cả hai vai trò, vẫn giữ safety, Guard, consent và run fence.
- G8.2 đã tự kiểm `make check-fast`, 52 tooling tests, 101 backend regression và 25 test tập trung với PostgreSQL 16, frontend lint/typecheck/113 tests/build. [Báo cáo G8.2](CURRENT_REPORT.md).
- Chờ Human áp patch, kiểm tra Docker/Chromium và live AI bằng cấu hình laptop, rồi review độc lập. Chưa nghiệm thu gate, không mở G8.3.

### Bằng chứng giữ lại từ G8.1 v2

- Git local `feature/demo-showcase` tại `79742d5`, index trống, `git diff --check` PASS. Ba file governance đã chuyển trong working tree trước khi tiếp nhận v2. Sai lệch `RECOVERABLE`, giữ các bản đã chuyển. Diff v2 tập trung vào Launcher, seed catalog, kiểm thử, wiring CI/Makefile và governance. [Prompt v2](../product_finalization/ChargePilot-G8.1-v2-Codex-prompt.md).
- **PASS** P1-01 trên PostgreSQL 16 riêng, gồm ba trường hợp nâng `0010` → `0011`, bảo toàn dữ liệu hiện có, từ chối DB có run hoặc owner lock, dùng lại `0011` và teardown. **PASS** P1-02 thu đủ 47 pytest. **PASS** P2-01 trên Chromium, trả 409 khi đổi checkpoint, giữ run cũ và tạo UUID mới khi Restart cùng checkpoint. Teardown riêng PASS. **PASS** Cleanup đúng ba file với owner assignments cũ.
- **NOT_RUN** GitHub Actions, `make check-fast` nguyên target, full G7.6 và live AI. Đã chạy lệnh pytest của CI và kiểm tra wiring bằng `make -n check-fast`. Lệnh tái lập và evidence đã redact nằm trong [báo cáo v2](CURRENT_REPORT.md#g81-v2--sửa-theo-review).

## 2. Bằng chứng giữ lại từ G8.1 v1

- Launcher riêng tại `127.0.0.1:8765`. Dùng `make demo-launcher` trong repo root. Presentation khởi chạy một Shared Run. Public Live hiển thị giới hạn và khóa Start.
- Dùng nguyên `DATABASE_URL` từ `.env` theo mặc định. Tạo installation Compose riêng cần xác nhận. Trước khi claim run, xác minh role ứng dụng, Alembic head, catalog và credential hai vai trò. Seed create-only và migration qua CLI với guard hiện có. Stop giữ PostgreSQL và volume.
- Git thực tế là `feature/demo-showcase` tại `79742d5`. Lệch checkpoint `81c1ce5` và mirror `95572b4` được phân loại `RECOVERABLE`. Khi nhận việc, index và diff tracked trống, prompt đã có sẵn dưới `docs/product_finalization/` và chưa được theo dõi. Khi bàn giao, index vẫn trống. Thay đổi nằm ở Makefile, launcher dưới `scripts/`, kiểm thử G8.1 và tài liệu. `git diff --check` PASS. [Prompt đã duyệt](../product_finalization/ChargePilot-G8.1-Codex-Launcher-prompt.md).
- **PASS** 36 tooling tests, lint/format scoped, syntax JS/Bash và docs check. Smoke xác minh bốn UUID khác nhau, migrate `0011`, seed catalog và credential, đăng nhập Resident/Operator, giữ xe sở hữu, đổi tốc độ và policy, Restart có xác nhận và dùng lại DB hiện có. Teardown fixture PASS. Evidence tại `/tmp/chargepilot-g81-smoke-restart/`.
- **NOT_RUN** tự mở trình duyệt Windows, live Gemini/Local/ASR, cài lại dependency từ venv rỗng và path nâng 0010 trong Launcher. Human chạy `make demo-launcher` với cấu hình và DB thật trên laptop, rồi chuyển reviewer độc lập. [Báo cáo và lệnh tái lập](CURRENT_REPORT.md).

## 3. Bằng chứng giữ lại từ G7.6

- Human giao sửa và chạy hai checkpoint tích hợp còn thiếu. Git thực tế là `feature/demo-showcase` tại `81c1ce5`, với working tree G7.6 có sẵn và index trống. Lệch checkpoint mirror cũ `20d7fc8` là `RECOVERABLE`. `git diff --check` PASS.
- Hiện trạng: PG/Alembic 0011, một Primary Runtime/worker, account và owned vehicles giữ qua run, dữ liệu vận hành scoped theo run. Giữ auth, advisory-lock fence, Guard, AI-1 consent/CAS, AI-4 read-only và Battle isolation theo [AGENTS](../../AGENTS.md).
- Bản gốc lịch sử được sao nguyên byte vào archive. Human kiểm bản sao bền vững trước khi áp patch; raw local 217 log chưa được duyệt di dời, transitional ignore còn hiệu lực.
- [Báo cáo hiện hành](CURRENT_REPORT.md) · [Archive index](README.md) · [Timeline và đóng góp](../DEVELOPMENT_HISTORY.md).
- G7.6 v1 giữ exit 1 và measurement gốc tại `/tmp/chargepilot-g76-verify.ylgufl8s/`. V2 sửa ba script harness, Browser E2E và Docker final đều exit 0, focused tooling 9 PASS và teardown có 0 test schema. Evidence riêng tại `/tmp/chargepilot-g76-v2.4oenyaSs/remediation-status.json`.
- Full verifier v2 NOT_RUN. Human đã duyệt G7.6 trước khi giao G8.1.
