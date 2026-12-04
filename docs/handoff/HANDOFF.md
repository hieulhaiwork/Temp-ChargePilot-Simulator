# HANDOFF — ChargePilot

**G7.6 · PATCH_READY / LOCAL_MATRIX_PENDING** · Lock RELEASED (ChatGPT). Human giao triển khai cổng tích hợp cuối sau G7.5B v2 local PASS. Chưa duyệt kết quả G7.6/G8.

## 0. Giao thức tiếp nhận

Theo [AGENTS](../../AGENTS.md): đọc checkpoint, chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`.
MINOR: lệch tham chiếu nhỏ; RECOVERABLE: checkpoint cũ hoặc ref khác nhưng nội dung xác minh được; BLOCKING: xung đột quyền hoặc nguy cơ ghi đè. Repository thắng checkpoint.
Ghi approval, phạm vi, khoá chỉnh sửa trước khi sửa; giữ work của agent khác, ghi PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao. Human duyệt gate/ADR/Git/deploy/dữ liệu lịch sử; reviewer độc lập xác minh.

## 1. Checkpoint hiện hành

- Baseline mirror: 20d7fc8b2cc4a609afe18c6b4ce55d2334ba4e51; detached sạch khi nhận. Human đã gửi G7.5B v2 verifier exit 0 và giao G7.6. Không overwrite work khác.
- Hiện trạng: PG/Alembic 0011, một Primary Runtime/worker, account và owned vehicles giữ qua run, dữ liệu vận hành scoped theo run. Giữ auth, advisory-lock fence, Guard, AI-1 consent/CAS, AI-4 read-only và Battle isolation theo [AGENTS](../../AGENTS.md).
- Bản gốc lịch sử được sao nguyên byte vào archive. Human kiểm bản sao bền vững trước khi áp patch; raw local 217 log chưa được duyệt di dời, transitional ignore còn hiệu lực.
- [Báo cáo hiện hành](CURRENT_REPORT.md) · [Archive index](README.md) · [Timeline và đóng góp](../DEVELOPMENT_HISTORY.md).
- Git của candidate: detached mirror, index trống; không commit/push. Code là nguồn sự thật; chạy kiểm thử thật, không đọc kết quả lịch sử thay test.
- Tiếp theo: Human áp G7.6, chuẩn hóa format/contract với các generator đã khóa, chạy verifier đầy đủ, gửi evidence ZIP/log và mirror để review độc lập (kể cả timing baseline). G8 UI chỉ sau G7.6 accepted. Không deploy, live LLM, import lịch sử hoặc tự approve ADR-023.
