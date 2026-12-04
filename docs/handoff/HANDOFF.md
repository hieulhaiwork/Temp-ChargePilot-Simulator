# HANDOFF — ChargePilot

**G7.5 · IN_PROGRESS** · Codex giữ khoá trong lúc chạy ma trận cuối. Human đã duyệt G7.4 ngày 2026-12-04, gồm hotfix mất advisory lock, và giao G7.5 theo [prompt](../ChargePilot-G7.5-Codex-prompt.md).

[Quy tắc AGENTS](../../AGENTS.md) · [Báo cáo G7.5](PRODUCT_FINALIZATION_G7_5_REPORT.md) · [Chỉ mục handoff](README.md) · [Timeline](../DEVELOPMENT_HISTORY.md) · [Chỉ mục evidence](../../eval/evidence/FILE_INDEX.md).

## 0. Giao thức tiếp nhận

1. Đọc AGENTS và checkpoint hiện hành. Chạy git status --short, git diff --stat, git rev-parse --abbrev-ref HEAD, git rev-parse HEAD và git diff --check.
2. Đối chiếu repository với §5. MINOR là thiếu tham chiếu nhỏ. RECOVERABLE là checkpoint cũ hơn workspace hoặc ref mirror khác nhưng xác minh được nội dung. BLOCKING là xung đột quyền chỉnh sửa hay nguy cơ ghi đè công việc. Repository là nguồn sự thật.
3. Ghi approval, phạm vi và khoá trước khi sửa. Workspace dùng chung. Giữ patch của các lượt trước trong working tree. Báo kết quả thực tế, ghi rõ PASS/FAIL/NOT_RUN và nhả khoá khi bàn giao.
4. Human quyết định phạm vi gate, ADR, thao tác lịch sử Git, deployment và dữ liệu lịch sử. Kết quả tự kiểm của người triển khai chờ reviewer độc lập.

## 1. Baseline đã duyệt

- G7.4B2, gồm hotfix, được Human chấp nhận tại snapshot nội dung **ea27fba16c57d27f3473d217e65e071593910c3f**. Đối chiếu local trước sửa cho kết quả 862/862 blob khớp byte. HEAD của nhánh local là ref khác.
- Kết quả mốc G7.4B2, quyền, cổng còn hoãn và lịch sử từng gate nằm ở [bản lưu G7.4](HANDOFF_HISTORY_2026-12-04_G74.md). Bản lưu có SHA-256 **e0e65575320d6fd5287cc9c55cbacb7185d981a534b31b82d56963312c0cc749**. Lịch sử trước G6-C.3 nằm ở [bản lưu 2026-12-03](HANDOFF_HISTORY_2026-12-03.md).
- [Thiết kế G7](PRODUCT_FINALIZATION_G7_DESIGN.md) và [ADR-023 Proposed](../adr/ADR-023-postgresql-data-foundation.md) ghi bối cảnh và quyết định còn mở. Bảng trạng thái ADR hiện hành nằm trong [chỉ mục ADR](../adr/README.md).

## 2. Phạm vi và bất biến

- G7.5 gồm audit/cleanup, CI PostgreSQL cô lập, sửa measurement/eval, cập nhật tài liệu và quản trị bằng chứng. Mọi schema thay đổi cần gate riêng. Alembic head hiện hành 0011.
- Interactive Showcase chỉ chạy cục bộ với một Primary Live Runtime và một worker. PostgreSQL giữ tài khoản và xe sở hữu qua các run, còn dữ liệu vận hành và kênh REST/WS/SSE theo run. Run hoàn tất phục vụ snapshot cuối.
- Giữ JWT/ownership, Operator bootstrap opt-in khóa loopback, advisory lock, rollback khi mất quyền, Guard, AI-1 consent/CAS, AI-4 chỉ đọc, Battle cách ly, simulator độc lập và baseline đóng băng.

## 3. Bằng chứng G7.5

Bảng chi tiết theo lệnh, mã thoát và log nằm trong [báo cáo G7.5](PRODUCT_FINALIZATION_G7_5_REPORT.md). Đây là tự kiểm của Codex. Remote CI, live LLM, public deployment và G7.6 thuộc cổng riêng.

## 4. Quyết định còn mở

| Mục | Chủ quyết / trạng thái |
|---|---|
| Review và phê duyệt G7.5 | Reviewer độc lập, sau đó Human. |
| G7.6, Battle provenance trong image và E2E trình duyệt | Deferred theo thiết kế G7. |
| Public/managed PostgreSQL và triển khai public | Quyết định riêng của Human. |
| Kiểm kê, backup/checksum, diễn tập restore và import dữ liệu lịch sử | Human duyệt riêng, chưa thực hiện. |
| R08 public replay và E09 raw bundle local, hồ sơ BTC còn thiếu | Giữ nguyên bằng chứng, chờ Human/team. Xem [hồ sơ nộp](../DELIVERABLES.md) và §4 bản lưu. |

## 5. Trạng thái Git

- `feature/demo-showcase` @ `81c1ce5577909556f405c9414b6e04b0ca31ade3`. Takeover RECOVERABLE (862 blob mirror khớp, ref khác, thay đổi G7.4 chưa commit là baseline).
- Baseline có 102 tracked modified và 23 untracked (gồm prompt), index trống. Danh sách trước và sau nằm trong thư mục log của báo cáo.

## 6. Agent và khoá chỉnh sửa

**Codex giữ khoá G7.5** theo phê duyệt của Human ngày 2026-12-04. Các khoá được ghi đến G7.4 chỉ là lịch sử trong bản lưu.

## 7. Việc tiếp theo

Hoàn tất matrix local và đối chiếu bytes, nhả khoá bàn giao. Reviewer độc lập kiểm candidate và evidence trước khi Human quyết định G7.5.
