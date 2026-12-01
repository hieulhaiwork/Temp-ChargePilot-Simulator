# AGENTS.md — ChargePilot (P-019)

File này chỉ là lối vào cho Codex và các agent đọc `AGENTS.md`. Quy tắc nằm ở các file dưới đây; không chép lại ở đây.

## Bắt buộc trước khi làm bất cứ việc gì

1. Đọc `CLAUDE.md` ở thư mục gốc. Đây là quy tắc dự án cho **mọi** agent, không riêng Claude. Bắt buộc đọc mục "Tiếp
   nhận công việc", "Giao tiếp với người giám sát", "Current Invariants".
2. Đọc `docs/handoff/HANDOFF.md` §0 (giao thức) và §1 (checkpoint Phase hiện tại: phạm vi, task, khoá chỉnh sửa,
   việc cần làm).
3. Chạy và đối chiếu với HANDOFF §1.8: `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`,
   `git rev-parse --short HEAD`. Lệch ⇒ phân loại MINOR / RECOVERABLE / BLOCKING theo HANDOFF §0 "Sai lệch"; chỉ
   dừng thao tác bị ảnh hưởng, chỉ báo người giám sát khi không tự giải quyết được trong quyền được cấp.
4. Đọc thêm đúng tài liệu mà task của bạn trỏ tới, ví dụ reviewer đọc `docs/handoff/REVIEW_PHASE1.md`. Quy tắc
   governance: `docs/FEATURE_REGISTRY.md` §0, §7; `docs/communication/HUMAN_AGENT_COMMUNICATION.md`.

## Cấm khi chưa có duyệt của người giám sát

- `git reset`, `clean`, `stash`, `checkout` / `restore` file, `merge`, `rebase`, hoặc ghi đè thay đổi chưa commit. Mọi
  agent dùng **chung một thư mục làm việc** trên cùng máy; thay đổi chưa commit là công việc của agent khác.
- Commit, push, merge, sửa CI, deploy.
- Làm việc ngoài phạm vi HANDOFF §1.2.

`src/simulator/AGENTS.md` và `frontend/AGENTS.md` là quy tắc riêng của thư mục đó, áp thêm khi làm việc ở đó.
