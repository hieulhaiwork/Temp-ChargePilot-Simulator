# HANDOFF — ChargePilot

**G7.5 v2 · LOCAL_VERIFICATION_PASS**. Human đã duyệt G7.4 gồm hotfix mất advisory lock và xác nhận verifier local G7.5 v2 PASS. **G7.5B · HANDOFF_READY (phạm vi đã duyệt)**. Human giao lại Codex hoàn tất archive, quản trị tài liệu/evidence và hiệu quả kiểm thử theo [chỉ thị G7.5 cuối](../../ChargePilot-G7.5-final-Codex-prompt.md).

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

G7.5 v2 đã PASS local trên máy Human, gồm actual Docker image + PostgreSQL 16.16, 1.216 backend, 37 eval, 183 simulator, 111 frontend, build 18/18, 4 × 55 F1, 16 benchmark, measurement smoke/full và 231 SHA. Teardown xác nhận 0 schema. Codex đối chiếu terminal gốc, snapshot và JSON. [Kết quả v2 và ma trận G7.5B](PRODUCT_FINALIZATION_G7_5_REPORT.md).

Ma trận G7.5B PASS, verifier exit 0 trên snapshot 1.148 tệp. [Report và lệnh tái lập](PRODUCT_FINALIZATION_G7_5_REPORT.md#7-ma-trận-nghiệm-thu-g75b). Logs tại `/tmp/chargepilot-g75b-verify.57s8odc9`.

| Cổng | Kết quả |
|---|---|
| Backend PostgreSQL, eval và simulator | PASS · 1.216, 37 và 183 ca. Nodeid giữ nguyên. |
| F1/template/benchmark/measurement | PASS · 4 × 55 F1, 10 template offline, 16 benchmark, smoke/full 1/3 lifespan. |
| Frontend và image Docker thật | PASS · 111 ca, build 18/18. Auth/fence và 100 frozen runs. Teardown còn 0 schema. |
| Docs/index/SHA | PASS · 35/35 handoff, 148/148 source, 118/118 mô hình mirror, 231 SHA. |
| Archive | PASS phục hồi thử 1.633/1.633 tệp và khớp SHA. Human giữ bản gốc, ARCHIVE_PRUNE_PENDING cho di dời. |
| Remote CI, live LLM, public deployment, G7.6 | NOT_RUN. |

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
- Takeover G7.5B khớp fingerprint v2 khi bỏ riêng chỉ thị Human mới. Bàn giao có 125 tracked paths thay đổi từ HEAD và 34 untracked, index trống và diff check PASS. Thay đổi từ v2 giới hạn ở docs, quy ước ignore, CI/Make và runner.

## 6. Agent và khoá chỉnh sửa

**Lock RELEASED.** Codex hoàn tất phạm vi G7.5B Human giao ngày 2026-12-04 và bàn giao kết quả tự kiểm. Các khoá trước đó nằm trong bản lưu.

## 7. Việc tiếp theo

Reviewer độc lập chạy lại verifier trên candidate đã định danh và đối chiếu bằng chứng sinh mới. Human quyết định G7.5 sau review. G7.6 chờ phê duyệt riêng.
