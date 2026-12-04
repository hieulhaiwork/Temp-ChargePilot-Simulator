# HANDOFF — ChargePilot

**G7.6 v2 · HANDOFF_READY** · Lock RELEASED (Codex). Browser E2E, Docker final và teardown PASS. G7.6 chờ reviewer độc lập và Human duyệt.

## 0. Giao thức tiếp nhận

Theo [AGENTS](../../AGENTS.md): đọc checkpoint, chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git diff --check`.
MINOR: lệch tham chiếu nhỏ; RECOVERABLE: checkpoint cũ hoặc ref khác nhưng nội dung xác minh được; BLOCKING: xung đột quyền hoặc nguy cơ ghi đè. Repository thắng checkpoint.
Ghi approval, phạm vi, khoá chỉnh sửa trước khi sửa; giữ work của agent khác, ghi PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao. Human duyệt gate/ADR/Git/deploy/dữ liệu lịch sử; reviewer độc lập xác minh.

## 1. Checkpoint hiện hành

- Human giao sửa và chạy hai checkpoint tích hợp còn thiếu. Git thực tế là `feature/demo-showcase` tại `81c1ce5`, với working tree G7.6 có sẵn và index trống. Lệch checkpoint mirror cũ `20d7fc8` là `RECOVERABLE`. `git diff --check` PASS.
- Hiện trạng: PG/Alembic 0011, một Primary Runtime/worker, account và owned vehicles giữ qua run, dữ liệu vận hành scoped theo run. Giữ auth, advisory-lock fence, Guard, AI-1 consent/CAS, AI-4 read-only và Battle isolation theo [AGENTS](../../AGENTS.md).
- Bản gốc lịch sử được sao nguyên byte vào archive. Human kiểm bản sao bền vững trước khi áp patch; raw local 217 log chưa được duyệt di dời, transitional ignore còn hiệu lực.
- [Báo cáo hiện hành](CURRENT_REPORT.md) · [Archive index](README.md) · [Timeline và đóng góp](../DEVELOPMENT_HISTORY.md).
- G7.6 v1 giữ exit 1 và measurement gốc tại `/tmp/chargepilot-g76-verify.ylgufl8s/`. V2 sửa ba script harness, Browser E2E và Docker final đều exit 0, focused tooling 9 PASS và teardown có 0 test schema. Evidence riêng tại `/tmp/chargepilot-g76-v2.4oenyaSs/remediation-status.json`.
- Reviewer đối chiếu kết quả hai lượt và các sửa đổi harness. Full verifier v2 NOT_RUN. Human quyết định nghiệm thu G7.6 trước khi giao G8.
