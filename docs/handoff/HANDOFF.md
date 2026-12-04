# HANDOFF — ChargePilot

**G7.5B v2 · PATCH_READY / LOCAL_MATRIX_PENDING** · Lock RELEASED. Human đã duyệt G7.4 và giao hoàn tất G7.5B v2 (archive/tinh gọn, sửa verifier, CP-01 248,21 kW). Chưa phê duyệt G7.5/G7.6/G8.

## 0. Giao thức tiếp nhận

Theo [AGENTS](../../AGENTS.md): đọc checkpoint, chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`.
MINOR: lệch tham chiếu nhỏ; RECOVERABLE: checkpoint cũ hoặc ref khác nhưng nội dung xác minh được; BLOCKING: xung đột quyền hoặc nguy cơ ghi đè. Repository thắng checkpoint.
Ghi approval, phạm vi, khoá chỉnh sửa trước khi sửa; giữ work của agent khác, ghi PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao. Human duyệt gate/ADR/Git/deploy/dữ liệu lịch sử; reviewer độc lập xác minh.

## 1. Checkpoint hiện hành

- Baseline mirror: 7c9754ad2fa9833ed2f21c57c84557c2948ae4df; takeover RECOVERABLE vì ref mirror và local khác. Patch chỉ áp trên đúng nội dung, không overwrite work khác.
- Hiện trạng: PG/Alembic 0011, một Primary Runtime/worker, account và owned vehicles giữ qua run, dữ liệu vận hành scoped theo run. Giữ auth, advisory-lock fence, Guard, AI-1 consent/CAS, AI-4 read-only và Battle isolation theo [AGENTS](../../AGENTS.md).
- Bản gốc lịch sử được sao nguyên byte vào archive. Human kiểm bản sao bền vững trước khi áp patch; raw local 217 log chưa được duyệt di dời, transitional ignore còn hiệu lực.
- [Báo cáo hiện hành](CURRENT_REPORT.md) · [Archive index](README.md) · [Timeline và đóng góp](../DEVELOPMENT_HISTORY.md).
- Git của candidate: detached mirror, index trống; không commit/push. Code là nguồn sự thật; chạy kiểm thử thật, không đọc kết quả lịch sử thay test.
- Tiếp theo: Human áp patch có kiểm archive, chạy verifier đầy đủ, gửi log/mirror cho reviewer độc lập. Nếu PASS và Human duyệt, [G7.6](G7_RELEASE_PLAN.md) là cổng tích hợp cuối; G8 UI sau đó. Không deploy, không live LLM, không import dữ liệu lịch sử hoặc tự approve ADR-023.
