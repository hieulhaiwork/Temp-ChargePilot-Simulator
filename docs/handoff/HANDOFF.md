# HANDOFF — ChargePilot

**G8.1 v2 · HANDOFF_READY** · Lock RELEASED (Codex). Human đã duyệt bốn work item v2 sau review v1 `CONDITIONAL_PASS / NO-GO G8.2`. Cả bốn work item PASS ở kiểm thử cục bộ. Chờ Human mirror và reviewer độc lập nghiệm thu v2.

## 0. Giao thức tiếp nhận

Theo [AGENTS](../../AGENTS.md): đọc checkpoint, chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`.
MINOR: lệch tham chiếu nhỏ; RECOVERABLE: checkpoint cũ hoặc ref khác nhưng nội dung xác minh được; BLOCKING: xung đột quyền hoặc nguy cơ ghi đè. Repository thắng checkpoint.
Ghi approval, phạm vi, khoá chỉnh sửa trước khi sửa; giữ work của agent khác, ghi PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao. Human duyệt gate/ADR/Git/deploy/dữ liệu lịch sử; reviewer độc lập xác minh.

## 1. Checkpoint hiện hành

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
