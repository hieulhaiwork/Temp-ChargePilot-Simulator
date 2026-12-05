# G8.1 — Demo Launcher cục bộ

## G8.1 v2 — Sửa theo review

**HANDOFF_READY.** Human duyệt bốn work item sau review v1 `CONDITIONAL_PASS / NO-GO G8.2`. Git local `feature/demo-showcase` tại `79742d5`, index trống. Codex tự kiểm v2. Human mirror để reviewer nghiệm thu độc lập. [Prompt](../product_finalization/ChargePilot-G8.1-v2-Codex-prompt.md).

| Work item | Phạm vi và kiểm chứng |
|---|---|
| P1-01 | **PASS** PostgreSQL 16 fixture. `database.py` kiểm bảng operational bằng existence và đọc credential/catalog trên `0010`. `controller.py` kiểm lại ở `0011`, gọi seed CLI chỉ cho phần thiếu. DB trống, DB đủ hai vai trò và DB thiếu Operator đều nâng được. User, hash, owned vehicle và catalog có sẵn được giữ qua migrate. Từ chối DB có run hoặc owner lock. DB tại `0011` được dùng lại mà không migrate/seed. Teardown PASS. |
| P1-02 | **PASS** lệnh pytest dùng trong CI và `check-fast` thu 47 test, gồm 7 cũ, 29 Launcher v1 và 11 regression mới. Ruff đã bao phủ Launcher, smoke và seed catalog. Lệnh pytest của CI chạy cục bộ, `make -n check-fast` xác nhận wiring. Hai test socket cần quyền loopback trong sandbox. |
| P2-01 | **PASS** controller kiểm tra đích DB và Compose trước khi lên lịch Restart. Chromium xác minh UI khóa trường DB, POST đổi checkpoint bị từ chối 409 trong khi run cũ còn ready, Restart cùng checkpoint tạo UUID mới ở `30×`, giữ user và xe. Stop mở lại trường DB. Pytest kiểm thêm đổi DB sau Stop. Fixture teardown PASS, giải phóng cổng. |
| Cleanup | **PASS** giữ đúng ba bản đã chuyển vào `.github/`, cập nhật path `CODEOWNERS` và tham chiếu hiện hành. Owner assignments giữ nguyên. `CODE_OF_CONDUCT.md` khớp từng byte với bản gốc. CONTRIBUTING và SECURITY đã cập nhật cho ChargePilot. |

Ruff check/format, syntax Node/Bash, docs check `--all` và `git diff --check` **PASS**. Full G7.6, GitHub Actions, `make check-fast` nguyên target và live AI **NOT_RUN**. Evidence PostgreSQL và Chromium đã redact tại `/tmp/chargepilot-g81-v2-0010/` và `/tmp/chargepilot-g81-v2-restart/`. Tái lập bằng backend venv, Docker Compose và Playwright/Chromium có sẵn.

```bash
.local/g72-backend/bin/python scripts/smoke_launcher.py --checkpoint-0010 --out /tmp/chargepilot-g81-v2-0010-repro
.local/g72-backend/bin/python scripts/smoke_launcher.py --restart-only \
  --playwright-dir /path/to/toolkit --out /tmp/chargepilot-g81-v2-restart-repro
```

## G8.1 v1 — Bằng chứng giữ lại

Human duyệt G7.6 và giao G8.1 trên `feature/demo-showcase`. Git cục bộ tại `79742d5`. Mirror `95572b4` dùng để tham chiếu G7.6 v2. Codex triển khai và tự kiểm v1. Human review v1 với kết quả `CONDITIONAL_PASS`.

## Chuyển giao G8.1

- Trước G8.1, người vận hành tự chạy migration, seed, Uvicorn và Next.js. Giờ `make demo-launcher` mở giao diện loopback để kiểm tra và khởi chạy Showcase bằng một nút Start.
- Launcher chặn claim run khi thiếu catalog hoặc credential, tránh tình huống đã chạy rồi mới phát hiện thiếu tài khoản. Khi cần catalog hoặc credential mới, Launcher gọi Alembic và seed CLI với guard G7 hiện có rồi đọc lại PostgreSQL.
- Thay đổi thuộc công cụ khởi chạy Web hai vai trò (F5), credential (FR1) và xe sở hữu (F10). Một Shared Run hữu hạn dùng kịch bản Interactive và hold hiện có. Battle vẫn chạy theo luồng riêng của sản phẩm. [Feature Registry](../FEATURE_REGISTRY.md).
- Các bước CLI trở thành phương án dự phòng. Launcher dùng `DATABASE_URL` hiện có theo mặc định. Tạo checkpoint riêng là thao tác tường minh, lưu credential hệ thống quyền `0600` trong `.local/launcher/`.
- Stop và Restart quản lý các tiến trình con do Launcher mở. Restart hỏi xác nhận và tạo run mới. PostgreSQL giữ tài khoản, xe và lịch sử trên cùng checkpoint. Public Live là lựa chọn chưa hỗ trợ. [Quick Start](../../README.md#4-khởi-chạy-nhanh-quick-start).

## Kiểm chứng G8.1

| Cổng | Kết quả |
|---|---|
| Tooling tập trung | **PASS** 36 pytest, gồm 29 case Launcher. Kiểm tra allowlist, redaction, quyền HTTP loopback, từ chối cấu hình sai, trình tự DB, cổng bị chiếm, timeout, lỗi một phần, hủy và quyền sở hữu tiến trình. |
| Kiểm tra tĩnh | **PASS** Ruff check/format trên tệp sửa, syntax Node/Bash, docs check `--all`, `git diff --check` và script mở Launcher với `--help`. |
| Chromium và PostgreSQL 16 Docker | **PASS** tạo checkpoint riêng, migrate `0011`, xác minh catalog và credential hai vai trò. Đăng nhập hai vai trò từ Showcase trên Chromium. Sau Stop → Start và Restart, xác minh cùng user ID, xe sở hữu, đồng hồ và policy qua API có run fence. Bốn UUID khác nhau, ở `60×/M3a`, `30×/M3a`, `30×/M3b` và `60×/M3a`. Chat dùng Mock. |
| Dùng lại DB và vòng đời tiến trình | **PASS** mở lại Launcher, dùng DB có sẵn qua `DATABASE_URL` với `POSTGRES_DB` khác tên. Cùng container PostgreSQL, bỏ qua migration và seed. Đóng Chromium giữ run hoạt động. Ctrl+C dọn các tiến trình và giải phóng cổng 8000/3000. Teardown chỉ xóa Compose fixture sở hữu. |
| Lỗi và secret | **PASS** lượt cuối không ghi nhận uncaught browser exception hay fixture secret trong phản hồi Launcher/nhật ký. Các lượt trước phát hiện thiếu run header khi đọc `/status` và hai điểm đồng bộ trong harness Chromium. Đã sửa và chạy lại toàn luồng. |
| Phần còn lại | **NOT_RUN** kết nối live Gemini/OpenAI-compatible/Local, ASR thật, Windows auto-open, cấu hình `.env` và DB trên laptop Human, cài dependency từ venv rỗng và nhánh nâng 0010 bằng Launcher. Full suite G7 và OpenAPI export/gen không chạy lại ở gate tooling này. |

Evidence đã redact lưu dưới `/tmp/chargepilot-g81-smoke-restart/` gồm `smoke.json`, `fresh.json`, `reuse.json` và `launcher.log`. Smoke tạo bản sao mã tạm với `.env` fixture, Docker Compose project và cổng PG riêng. Có thể tái lập với Docker Desktop đang chạy, Node 22, backend venv và Playwright/Chromium cài riêng.

```bash
.local/g72-backend/bin/python scripts/smoke_launcher.py \
  --playwright-dir /path/to/toolkit \
  --out /tmp/chargepilot-g81-repro
```

Có thể thêm `--chromium /path/to/chromium` để dùng executable có sẵn. Lượt PASS dùng Chrome for Testing đã cache cùng ba thư viện giải nén vào `/tmp`. Smoke dùng cổng Showcase 8000/3000 và xác minh chúng được giải phóng.

## G7.6 — Nghiệm thu tích hợp cuối

**G7.6 v2** · Browser E2E và Docker final PASS trên PostgreSQL test riêng. Human đã duyệt G7.6 khi giao G8.1.

## G7.6 v1

Human và reviewer xác nhận 1.216 backend, 37 eval, 183 simulator, 111 frontend và 7 tooling PASS. Ruff, format, docs, OpenAPI và frontend build PASS. Archive restore 37/37, protected checksums 231/231, benchmark lịch sử 16/16 và CP-01 hiện hành 12/12 PASS. Pre-G7 timing MATCHED, measurement smoke/full hoàn tất và PostgreSQL teardown PASS. Verifier dừng ở Browser E2E với exit 1. Docker final khi đó NOT_RUN.

Evidence v1 ở `/tmp/chargepilot-g76-verify.ylgufl8s/`, gồm `run-status.json`, `measurement-full.json`, `measurement-smoke.json` và `pre-g7/comparison.json`.

## G7.6 v2

- Browser harness đặt `G7_TEST_SCHEMA` và `TEST_DATABASE_URL` trong tiến trình seed, rồi khôi phục environment. Playwright dùng bộ đệm Chromium đủ cho response Battle thật.
- Docker harness chuẩn hóa hai cách PostgreSQL biểu diễn cùng phép cast mảng trong CHECK constraint sau restore. Vẫn so sánh toàn bộ định nghĩa và dùng phép kiểm tra hash hiện có.
- Browser E2E **PASS** trên Next.js production build, Chromium, Uvicorn và PostgreSQL thật. Kiểm credential hai vai trò, WebSocket, xe sở hữu, role isolation, AI-1 SSE mock và refusal, quote và xác nhận booking, clock hold/release, AI-4 WHY, Battle B0 vs M3a, Live isolation và browser exceptions.
- Docker final **PASS** cho startup/readiness, auth, Battle provenance trong image thiếu `.git`, upgrade 0010 → 0011, hai run tuần tự, account và xe giữ nguyên, booking scope, backup/restore 22 bảng và 92 constraint.
- Focused regression **PASS** với 9 pytest tooling, Ruff, format và syntax JS/Bash. Comparator nhận diện đủ 92 định nghĩa tương đương và phát hiện đổi literal, type hoặc tên. Teardown **PASS** trên cả sáu project đã tạo, với 0 test schema trước khi xoá và 0 container/network của từng project sau teardown.

Evidence v2 ở `/tmp/chargepilot-g76-v2.4oenyaSs/`, gồm `remediation-status.json`, `browser-4/browser.json`, `docker-3/docker-final.json` và terminal logs theo lượt. V2 chỉ sửa harness. Full verifier và live LLM **NOT_RUN** cho v2. [Tiêu chí](G7_RELEASE_PLAN.md).
