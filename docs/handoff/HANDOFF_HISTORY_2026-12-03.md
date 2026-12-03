# HANDOFF — ChargePilot

> **File này là trạng thái bền của dự án.** Mọi Agent (Claude Code, Codex, mọi tài khoản) đọc §0 + §1 là tiếp tục được
> Phase hiện tại, không cần lịch sử hội thoại. §1 là checkpoint; phần sau §1 là lịch sử và bẫy đã gặp.
> Quyết định kỹ thuật ở `docs/adr/`, hiện trạng chức năng ở `docs/FEATURE_REGISTRY.md` — không lặp lại ở đây.
> Lịch sử 16–21/11 xem `git log -- docs/handoff/`.

## 0. Giao thức tiếp nhận và checkpoint (bắt buộc cho mọi Agent)

**Tiếp nhận (takeover)** — làm đúng thứ tự, chỉ đọc cho tới bước 7:
1. Đọc `CLAUDE.md` (Codex vào qua `AGENTS.md` ở gốc, file đó trỏ về đây).
2. Đọc §1 dưới đây và các file nó trỏ tới **khi task cần**; không đọc lại toàn bộ tài liệu.
3. Kiểm Git **trước mọi việc**: `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`,
   `git rev-parse --short HEAD`.
4. Đối chiếu §1.8 với kết quả bước 3. Lệch (commit khác, file lạ, file thiếu) ⇒ **phân loại** theo mục "Sai lệch"
   dưới đây rồi xử lý theo loại; chỉ dừng thao tác bị ảnh hưởng.
5. Xác định task chưa xong gần nhất trong §1.3 và người đang giữ khoá chỉnh sửa (§1.9).
6. Kiểm phạm vi quyền (§1.2) và quyết định đã duyệt (§1.5). Việc ngoài phạm vi ⇒ hỏi, không làm.
7. Nhận khoá ở §1.9 (ghi tên Agent + thời điểm), rồi tiếp tục từ checkpoint hợp lệ gần nhất.

Không làm lại audit khi bằng chứng ở §1.4 còn hiệu lực (cùng commit code, test chưa đổi). Kết luận của Agent trước chỉ
được tin khi có bằng chứng kèm commit; thiếu thì ghi "chưa xác minh", không lặp lại như sự thật.

**Checkpoint** — cập nhật §1 (ít nhất §1.3, §1.8, §1.10, §1.11) **ngay** khi: xong một task / subtask quan trọng; có
quyết định ảnh hưởng hệ thống; phát hiện rủi ro / blocker; chạy xong test; chuẩn bị đổi Phase; người dùng yêu cầu chuyển
Agent. Viết sao cho session bị ngắt đột ngột vẫn khôi phục được: task nào dở, file nào đã sửa, bước kế tiếp là gì.
Checkpoint là sửa file, **không** tự commit / push / merge (§1.2). Mọi agent chạy trên **cùng một máy, cùng thư mục
`<repo-root>`**: handoff dựa trên file đã lưu trong workspace, **không cần commit**. Thay đổi chưa commit là trạng thái
hợp lệ, phải giữ nguyên.

**Checkpoint có thể khôi phục:** §1 là bản ghi trạng thái, **không** phải nguồn sự thật tuyệt đối. Mâu thuẫn với
repository (Git, thời điểm sửa file, nội dung file, file kết quả) ⇒ repository thắng; Agent tiếp nhận tự đối chiếu và ghi
lại chênh lệch, không lặp lại checkpoint cũ như sự thật.

**Hoàn tất bắt buộc (Mandatory Completion Checkpoint):** hai trạng thái tách riêng:
- `WORK_COMPLETED` — sản phẩm của task đã lưu vào workspace.
- `HANDOFF_READY` — thêm đủ 4 việc: (1) bằng chứng ghi ở §1.4 hoặc file kết quả có đường dẫn; (2) §1.3 cập nhật trạng
  thái; (3) §1.10 ghi việc tiếp theo và ai làm; (4) §1.9 nhả hoặc chuyển khoá; kèm một dòng §1.11.

Không báo Human "xong" khi mới `WORK_COMPLETED`; phải nói rõ "đã xong việc, chưa xong bàn giao". **Mọi** Agent tạo file
trong `docs/handoff/` (kể cả reviewer, auditor) phải ghi file đó vào §1.8 và một dòng §1.11. Nếu HANDOFF đang bị khoá:
ghi mục "Checkpoint cần đồng bộ" ở **đầu file kết quả của mình**; người giữ khoá (hoặc Agent nhận khoá kế tiếp) phải
chép vào §1 trước khi làm việc khác. Khoá review **chỉ** chặn sửa tài liệu đang được review, không chặn §1.3 / §1.8 /
§1.9 / §1.10 / §1.11.

**Sai lệch (Discrepancy) — phân loại và xử lý:**

| Loại | Dấu hiệu | Xử lý |
|---|---|---|
| MINOR | Thông tin cũ, thiếu tham chiếu, file kết quả mới chưa ghi vào §1.8; không ảnh hưởng an toàn | Ghi vào §1.11 (hoặc file kết quả nếu không được sửa HANDOFF); tiếp tục |
| RECOVERABLE | Checkpoint lệch nhưng khôi phục được bằng kiểm tra chỉ đọc (Git, mtime, nội dung, log) | Tự đối chiếu và ghi kết quả; tiếp tục phần chỉ đọc an toàn; **không** tự xác nhận trạng thái thay Agent khác, không sửa file Agent khác đang giữ khoá |
| BLOCKING | Không rõ phạm vi quyền, hai Agent cùng sửa, nguy cơ mất / ghi đè dữ liệu chưa commit | Chỉ dừng thao tác bị ảnh hưởng trực tiếp; báo Human |

**Báo Human (escalation)** chỉ khi Agent không giải quyết được trong quyền được cấp: cần quyết định nghiệp vụ, cấp
quyền, hoặc phân xử xung đột khoá. Việc đối chiếu, tổng hợp, tái dựng checkpoint từ bằng chứng là việc của Agent.

**Chống xung đột:**
- Mỗi task chỉ một Agent giữ khoá chỉnh sửa (§1.9). Làm song song ⇒ chia phạm vi file rõ ràng hoặc dùng worktree /
  branch riêng, ghi vào §1.9.
- Không `reset`, `clean`, `stash`, `checkout` / `restore` file, `merge`, `rebase` hay ghi đè thay đổi chưa commit của
  Agent khác. Thấy thay đổi lạ ⇒ dừng, báo.
- Independent Reviewer chỉ đọc, chạy test / check phù hợp, và ghi **một** file kết quả cho mỗi lượt review. Không sửa
  tài liệu đang review. Được ghi §1.3 (dòng task review của mình), §1.8, §1.9 (khoá của mình), §1.10, §1.11.

**Danh tính và trách nhiệm:** mỗi checkpoint ghi Agent thực hiện, thời điểm, commit code đã kiểm. Agent tiếp tục
implementation **không** được là reviewer độc lập của phần đó. Vai trò chi tiết: `docs/handoff/REVIEW_PHASE1.md` §6.

**Báo cáo cho Human khi chuyển giao** (≤ 8 dòng): Phase hiện tại · số task xong / còn lại · việc gần nhất · việc Agent
tiếp theo cần làm · việc cần Human quyết.

---

## 1. Phase hiện tại — CHECKPOINT

### 1.1 Tóm tắt

**Product Finalization G6-C.2 v2 (Targeted Remediation R1–R2) — `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY`.** Sau review độc lập G6-C.2 v1 tại mirror `debd8abb0dc7b481080204f9a62f9a2260c8e6ac` (đạt toàn bộ core suites), Gemini hoàn tất khắc phục hẹp: (R1) `eval/run_eval.py` fail thực thi (exit `2`) khi có exception, dataset rỗng hoặc report hỏng, hợp nhất kiểm chứng `--smoke` dùng chung cho CI và `eval/tests/test_eval_scripts.py`, giữ rạch ròi lỗi thực thi vs ngưỡng chất lượng; (R2) bảo vệ `eval/results/report.md` theo trạng thái filesystem cả khi có mặt (nguyên byte) lẫn khi vắng mặt (clean checkout vẫn vắng), không lệ thuộc `git diff`; ghi nhận chênh lệch kiểm docs sản phẩm clean-mirror (**40 findings / 8 tài liệu** so với 26/5 cục bộ) bàn giao cho Hydrogen ở G6-C.3. Đã nhả khoá, dừng trước G6-C.3, không commit/push/merge. [Báo cáo G6-C.2](PRODUCT_FINALIZATION_G6C2_REPORT.md)

**Product Finalization G6-C.2 v1 (mirror `debd8ab` — core checks PASS; R1–R2 đóng ở G6-C.2 v2).** Đóng gói Docker hẹp F04 + CI `docker-smoke` xác thực Operator, chuẩn bị dời viewer R08 + bỏ 5 SVG R09, cập nhật `Makefile`/`scripts/setup.sh` R11, bộ kiểm docs F06, và đối chiếu đủ 12/12 SHA-256 G6-B + G5 + frozen baseline. [Báo cáo G6-C.2](PRODUCT_FINALIZATION_G6C2_REPORT.md)

**Product Finalization G6-C.1 — `G6_C1_ACCEPTED` (mirror `5e28d0a946c351d7f53053369fc7cc61edb539f6`).** Human xác nhận G6-B v1 đã được Independent Reviewer nghiệm thu tại mirror `a38ed171571729c60dff7b643baa90331ab6b8da` và giao Codex lập quyết định dọn kho mã Interactive Showcase.

**Product Finalization G6-A v2 (03/12/2026) — `G6_A_READY_FOR_REVIEW` · `HANDOFF_READY`.** Gemini tiếp quản từ Codex, đóng trọn bộ R1–R4 và chạy đủ cổng kiểm chứng (`1108` backend, `6/6` AI-1 G4 eval, `180` simulator minimal, `107` frontend + default Turbopack `18/18`, Ruff, OpenAPI/TS, docs, diff). Đã nhả khóa chờ nghiệm thu độc lập. [Báo cáo G6-A](PRODUCT_FINALIZATION_G6_REPORT.md)

**Product Finalization G5 v3 Hotfix R13 (03/12/2026) — `READY_FOR_FINAL_ACCEPTANCE`.** Bản vá giữ khóa ghi khi thẻ AI-1 mở lại qua reconnect trong lúc request đầu còn pending. [Báo cáo G5](PRODUCT_FINALIZATION_G5_REPORT.md)

**Phase:** Governance Giai đoạn 1 — khôi phục khả năng hiểu và kiểm soát hệ thống của Human Supervisor.
**Mục tiêu:** một nguồn hiện trạng chức năng có bằng chứng, truy vết yêu cầu → code → test, tài liệu hiểu hệ thống 4
tầng, triage ADR, cổng kiểm soát tối thiểu, review độc lập, cơ chế chuyển giao giữa Agent.
**Tiến độ (2026-11-25, sau P1-13):** Technical Acceptance **PASS** (Codex, `REREVIEW_PHASE1_RESULT.md` §T0–T5) — Human
đã chấp nhận. Human đã quyết Q1–Q4, D-3…D-6, C-3, G-auto và backlog R-1…R-6 (sổ quyết định §1.5). **Formal Closure
Readiness: READY_FOR_HUMAN_CONFIRMATION** — không còn blocker kỹ thuật hay quyết định bắt buộc nào treo; chỉ còn chỉ thị
đóng P1-14 của Human (chưa cho phép ở lượt này). C-1 commit: chưa cho phép. Phase 1 **chưa đóng**.

**Checkpoint mới 2026-11-26.** Project Owner giao merged baseline readiness và AI-4.3 HOW-TO Engine trên local
`develop` đã gộp. Handoff cho lượt này ở [AI-4](../ai4/PROJECT_STATE.md). Các bảng governance Phase 1 bên dưới
vẫn ghi nhận trạng thái của lượt 25/11.

### 1.2 Kế hoạch và phạm vi đã được duyệt

**03/12 — G6-C.2.** Sau nghiệm thu độc lập G6-C.1 (mirror `5e28d0a946c351d7f53053369fc7cc61edb539f6`), thực thi dọn kỹ thuật trong kiến trúc Interactive Showcase: ưu tiên đóng gói Docker F04 + mở rộng `docker-smoke`, chuẩn bị dời viewer R08 + bỏ 5 SVG mẫu R09, đồng bộ `Makefile`/`scripts/setup.sh` R11, rà soát test/CI F01–F03 & toàn bộ `eval/tests`, triển khai bộ kiểm docs sản phẩm F06 (bàn giao lỗi docs cũ cho Hydrogen, chưa kích hoạt CI `--all`), giữ `requirements.txt` F05, bảo toàn & kiểm 12/12 SHA-256 G6-B cùng bảng quyết định `REVIEW_REQUIRED`. Không bắt đầu G6-C.3, không đổi toán học/vật lý/Guard/AI/auth, không commit/push/merge.

**03/12 — G6-C.1.** Kiểm kê và lập manifest quyết định dọn kho mã, ghi nghiệm thu G6-B, bỏ dòng trống EOF báo cáo benchmark. Dừng ở audit, mọi thay đổi dọn kho mã chuyển gate sau.

**03/12 — G6-B.** Đo baseline trước khi sửa mã, xác định điểm nghẽn, tối ưu hiệu suất Interactive Showcase, đo lại cùng workload và chạy các cổng kiểm chứng. Giữ nguyên hành vi sản phẩm, thuật toán, mô hình vật lý, Guard, AI, contract và bằng chứng đóng băng. Dừng ở G6-B.

**03/12 — Product Finalization G6-A.** Chủ dự án giao A1–A5 trên Interactive Showcase sau nghiệm thu G5 mirror `599050e`: kiểm kê, đo baseline trước sửa, SQLite-only (gồm loại job PostgreSQL), persona demo cục bộ, retire Forecast và legacy product mode đã xác nhận. Phạm vi dừng ở G6-A.

**03/12 — G5 v3 Hotfix R13.** Review độc lập tại mirror `2edd9f9` xác nhận R10–R12 đạt và yêu cầu xử lý việc thẻ AI-1 nhận thao tác thứ hai sau reconnect khi request đầu còn pending. Chủ dự án giao sửa một điều kiện frontend, thêm một test hồi quy và cập nhật hai tài liệu bàn giao.

**03/12 — Product Finalization G5 v3.** Chủ dự án giao khắc phục R9–R12 sau review độc lập mirror `d5dee56`. Phạm vi gồm frontend Demo Showcase, các test tập trung và hai tài liệu bàn giao G5.

**03/12 — Product Finalization G5 v2.** Tech Lead nghiệm thu độc lập G5 v1 tại mirror `74d667e` (kiến trúc Unified Interactive Showcase & phạm vi APPROVED; verdict REMEDIATION_REQUIRED cho 8 findings frontend R1–R8). Project Owner duyệt triển khai G5 v2 khắc phục có mục tiêu đúng R1–R8 trên frontend (`OperatorControlPanel`, `ResidentPhonePanel`, `InteractiveShowcase`, `ResidentBookingForm`, `ChangeBookingDialog`, `ResidentPlanView`, `OperatorApprovalsView`, `OperatorStationView`, `ResidentNotificationsView`), bổ sung regression tests vào bộ test hiện có, kiểm chứng `lint`/`typecheck`/`vitest`/default Turbopack `build`/`check_docs.py`/`git diff --check` và cập nhật `PRODUCT_FINALIZATION_G5_REPORT.md` + `HANDOFF.md`. Không sửa backend/API/OpenAPI/simulator/optimizer/guard/config/deps/renderer/CI; dừng tại G5 v2.

**03/12 — Product Finalization G5.** Tech Lead đã nghiệm thu độc lập và chấp thuận G4 v2 trên mirror `a7feeb9`. Project Owner giao triển khai G5 (Unified Interactive Showcase & Frontend Consolidation): đưa Interactive Showcase lên `/` làm frontend sản phẩm duy nhất (Live-only, loại Replay/Experiment/manual incident injection), hợp nhất chức năng Resident & Operator cần thiết bằng scoped role sessions, chuẩn hoá kiến trúc (xoá `components/demo/` & `lib/demo/`), retire các route cũ bằng lightweight redirect, tinh gọn frontend tests và xuất `PRODUCT_FINALIZATION_G5_REPORT.md`. Không sửa backend/API/OpenAPI/simulator/optimizer/guard/config/deps/CI; dừng tại G5.

**03/12 — Product Finalization G4 v2.** Project Owner duyệt khắc phục có mục tiêu phía frontend (`R1`–`R3`) theo kết quả nghiệm thu độc lập G4 v1 của Tech Lead trên mirror `778457f` (Backend Battle Architecture ACCEPTED; verdict CHANGES_REQUIRED cho `R1`–`R3`). Phạm vi chỉ gồm 3 tệp frontend demo (`DemoWorkspace.tsx`, `BattleModeModal.tsx`, `BattleKpiModal.tsx`), 2 tệp test frontend (`battle-mode-modal.test.tsx`, `demo-page-ui.test.tsx`) và 3 tài liệu handoff (`PRODUCT_FINALIZATION_G4_REPORT.md`, `PRODUCT_FINALIZATION_G3_REPORT.md`, `HANDOFF.md`). Không sửa backend/API/simulator/optimizer/guard/config/OpenAPI/deps/CI; dừng tại G4 v2.

**03/12 — Product Finalization G4.** Chủ dự án xác nhận G3 v1 đã nghiệm thu độc lập trên mirror `a97b573`, giao triển khai Independent Battle Mode & Dynamic Policy Selection (API `POST /api/v1/demo/battle` chạy 2 simulator tách biệt hoàn toàn với Primary Live Runtime, chọn động Battle scenario từ catalog và 2 policy phân biệt từ registry, popup `BattleModeModal` cho Operator Live, OpenAPI/TS, tests, smoke và báo cáo G4). Phạm vi dừng tại G4; không sửa lõi optimizer/guard/simulator core/evidence/migrations/CI, không tự commit/push/merge.

**03/12 — Product Finalization G3.** Chủ dự án xác nhận G2 v3 đã nghiệm thu trên mirror `d1eae7b`, giao tích hợp kịch bản Interactive vào Primary Runtime, DB demo cô lập và metadata Live. Phạm vi dừng tại G3.

**03/12 — Product Finalization G2 v3.** Chủ dự án giao sửa ba lỗi frontend về lựa chọn nguồn Live, kết thúc freeze lease và hạn xác minh đồng hồ. Phạm vi gồm frontend demo, hai bộ kiểm thử hiện có và hai tài liệu handoff. Dừng tại G2.

**02/12 — Product Finalization G1.** Chủ dự án xác nhận Phase 0.1 và G0 PASS, giao chuyển trạm sản phẩm sang cấu hình 9 cổng độc lập, tổ chức catalog kịch bản theo trạm và mục đích, kết nối chọn policy qua registry, bảo toàn bằng chứng và kiểm hồi quy S9. Phạm vi kết thúc sau bàn giao G1.

**01/12 — Hotfix V2 Final Patch (AI-1 G3 P1).** Theo quyết định **CONDITIONAL GO** của Tech Lead trên Hotfix V2 (toàn bộ P0 và AI-4/Unified Core/Simulator/Optimizer/AI-1 G0–G2, G4 đã chấp nhận; còn duy nhất 1 lỗi P1 phạm vi phủ định trong AI-1 G3): chỉ sửa `src/services/copilot/negotiation_nl.py`, bổ sung regression tests trong `tests/test_services/test_ai1_g3_negotiation_nl.py`, chạy đủ Gate 1–4, viết báo cáo `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md` và cập nhật `HANDOFF.md` về `HANDOFF_READY` (không sửa ngoài phạm vi, không tự commit/push/merge).

**01/12 — Hotfix V2.** Project Owner giao thực thi các Gate A–D trong [chỉ thị Hotfix V2](CHARGEPILOT_CODEX_HOTFIX_V2_PROMPT.md) theo [review Tech Lead](CHARGEPILOT_HOTFIX_REACCEPTANCE.md). Phạm vi gồm xác nhận đặt lịch, idempotency, TTL và NL AI-1, lỗi và grounding chat, receipt Guard, quota, profile demo và kiểm chứng. Bảo toàn H1/H2, optimizer, vật lý, G4 và mặc định G5.

**Phạm vi lượt AI-1 ngày 30/11 (Gate D / G4 — Evaluation, Benchmark & Ablation).** Sau khi Tech Lead ký **PASS** Gate C (`AI1_G3_V2_ACCEPTANCE_REVIEW.md` §6, GO G4 ngay lập tức): triển khai bộ đánh giá tái lập `eval/ai1/run_g4_eval.py`, bộ blind NL holdout 40 câu độc lập đóng băng hash trước khi chạy (`eval/datasets/negotiation_nl_blind_holdout.jsonl`), báo cáo khoa học `docs/ai1/AI1_G4_EVALUATION_REPORT.md` và bộ kiểm thử tự động `tests/test_services/test_ai1_g4_evaluation.py`. Đóng băng hoàn toàn mã production G0–G3, G2 approval, Optimizer, Unified Core, Global Guard, AI-4, Frontend, OpenAPI và `config/negotiation.yaml` (`auto_trigger_enabled: false`); lưu raw JSON trong vùng gitignored `eval/results/ai1/`; giữ hoãn G5; không tự commit/push/merge.

**Phạm vi lượt AI-1 ngày 30/11 (Gate C / G3 Remediation V2 — C01a/C02a/C03a).** Theo [AI1_G3_V1_REACCEPTANCE_REVIEW.md](../ai1/AI1_G3_V1_REACCEPTANCE_REVIEW.md) (G0/G1, G2/B01b, C01–C03 gốc đã PASS; chỉ còn 3 mục hẹp C01a, C02a, C03a): chỉ sửa duy nhất `src/services/copilot/negotiation_nl.py` + regression tests (`tests/test_services/test_ai1_g3_negotiation_nl.py`) + `HANDOFF.md`. Giữ nguyên 0 thay đổi trên G2 (`negotiation_lifecycle.py`), Frontend, OpenAPI, Optimizer, Guard, Unified Core, AI-4, `auto_trigger_enabled: false`; dừng lại chờ Tech Lead nghiệm thu lại Gate C trước khi sang Gate 4 (không tự commit/push/merge).

**Phạm vi lượt AI-1 ngày 30/11 (Gate C / G3 Remediation C01–C03 — Re-Acceptance).** Theo [AI1_G3_ACCEPTANCE_REVIEW.md](../ai1/AI1_G3_ACCEPTANCE_REVIEW.md) (B01b đã PASS; Gate C `CHANGES_REQUIRED` cho 3 finding C01–C03): chỉ xử lý C01 (server-side NL grounding chặn LLM bịa số/quyền/option), C02 (full-utterance parsing cho phủ định, ràng buộc mâu thuẫn, chọn phương án có điều kiện, preferred vs latest time, `không thấp hơn`, và không chọn sẵn trên UI sau kết quả từ chối/mơ hồ), và C03 (validate lịch dương không crash `ValueError`, đồng nhất xử lý `HH:MM`/equality/cross-midnight giữa NL và biểu mẫu cấu trúc, neo đếm ngược UI theo `server_now` của trạm). Không viết lại G2 (`negotiation_lifecycle.py` giữ nguyên 0 thay đổi), không sửa Optimizer/Unified Core/Global Guard/AI-4, giữ `auto_trigger_enabled: false`, **không bắt đầu G4/G5**, không tự động commit/push/merge.

**Phạm vi lượt AI-1 ngày 30/11 (Gate B B01b + Gate C / G3 — Conversational Negotiation).** Sau verdict `CONDITIONAL PASS` cho G2 V2 và `GO G3` từ Tech Lead ([AI1_G2_V2_ACCEPTANCE_REVIEW.md](../ai1/AI1_G2_V2_ACCEPTANCE_REVIEW.md)): (1) đóng hẹp **B01b** (FR8 cập nhật đúng cùng `(target_soc, deadline)` với proposal AI-1 chưa commit không được hiểu nhầm là AI-1 đã áp dụng); (2) triển khai trọn vẹn **Gate C / G3** theo [AI1_CODEX_IMPLEMENTATION_PLAN.md](../ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md) (§0.4, §3 Pha C, §4 C06/C08) và contract v3 (parser NL tiếng Việt/Anh + tri-state permissions + preference invalidation + kiểm chứng đơn ứng viên `<= 1` rollout + tích hợp tool `copilot_negotiation` chỉ cho cư dân trên LangGraph `/api/v1/chat` + thẻ tương tác `NegotiationCard` trên thông báo & chat + holdout NL dataset). Không refactor G2, không sửa Optimizer/Unified Core/Global Guard/AI-4, giữ `auto_trigger_enabled: false`, chưa triển khai G4/G5, không tự động commit/push/merge.

**Phạm vi lượt AI-1 ngày 30/11 (Gate B / G2 Remediation B01a — Final Gate B Re-Acceptance).** Chỉ xử lý finding duy nhất còn lại **B01a** (delayed recovery khi deadline đã qua hoặc session đã `DEPARTED`) theo [AI1_G2_REACCEPTANCE_REVIEW.md](../ai1/AI1_G2_REACCEPTANCE_REVIEW.md) (sau khi Tech Lead xác nhận B02–B04 PASS và B01 gốc đã khắc phục). Không viết lại G2, không sửa Optimizer/Global Guard/AI-4/simulator guard (`revise_vehicle_commitment`), giữ `auto_trigger_enabled: false`, chưa triển khai G3, không tự động commit/push/merge.

**Phạm vi lượt AI-1 ngày 30/11 (Gate B / G2 Remediation B01–B04).** Xử lý toàn bộ 4 finding B01–B04 theo [AI1_G2_ACCEPTANCE_REVIEW.md](../ai1/AI1_G2_ACCEPTANCE_REVIEW.md) (`CHANGES_REQUIRED`): giữ nguyên kiến trúc G0/G1/G2 đã đạt, tạo regression RED trước rồi sửa B01→B02→B03→B04 với phạm vi nhỏ nhất, không sửa AI-4/Optimizer/Guard/Unified Core, không bật `auto_trigger_enabled`, chưa triển khai G3, không tự động commit/push/merge.

**Phạm vi lượt AI-1 ngày 30/11 (Gate B / G2 + R01–R04).** Tiếp quản vai trò Senior Implementation Engineer từ Codex sau verdict `CONDITIONAL PASS` cho G0/G1 ([AI1_G0_G1_ACCEPTANCE_REVIEW.md](../ai1/AI1_G0_G1_ACCEPTANCE_REVIEW.md)). Phạm vi: xử lý đầy đủ R01–R04 theo thứ tự phụ thuộc kỹ thuật và triển khai Gate G2 (Proposal Lifecycle + Safe Apply + Alembic `0005` + API tối thiểu + kiểm thử E2E/regression) trên `feature/ai-1-integration` tại P-019. Không rewrite G0/G1, không sửa Optimizer/Coordinator/Global Guard/Unified Core kernel, không phá contract AI-4, không tự động push/merge. G3/G4 giữ theo kế hoạch, G5 tiếp tục hoãn.

**Phạm vi lượt AI-1 ngày 29/11.** Project Owner giao Gate 0A và triển khai G0/G1 tại P-019 theo [kế hoạch AI-1](../ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md). Chỉ dùng nền AI-4 và Unified Core đã tích hợp, với mở rộng tối thiểu phục vụ revision và quan sát SLA. Mỗi cổng cần bằng chứng kiểm thử trước khi chuyển tiếp.

Project Owner giao G6B ngày 26/11/2026, tích hợp typed WHY/WHAT-IF/HOW-TO vào Agent hiện có cho hai vai trò, giữ booking và HITL cùng hai đường fallback G6A. Phạm vi và checkpoint A–F ở Recovery G6B (lưu local, không kèm PR).

Nguồn: tin nhắn của Human Supervisor trong phiên Claude Code ngày 2026-11-24 (duyệt Giai đoạn 1 có điều kiện; sau đó
duyệt cơ chế chuyển giao). Tóm tắt yêu cầu đã duyệt:
1. Một Feature Registry duy nhất; hệ mã ưu tiên PRD v0.4 nhưng **không mặc định PRD đúng hơn code**; có bảng ánh xạ
   mã cũ → mới, chỉ ra mã trùng khác nghĩa, yêu cầu triển khai khác tài liệu, chức năng bị đổi / bỏ / hoãn. Mâu thuẫn ảnh
   hưởng nghiệp vụ ⇒ đưa vào danh sách cần Human quyết. **Chỉ chuẩn hoá mã trong tài liệu**, không đổi tên trong code /
   API / DB / test.
2. Truy vết yêu cầu nghiệp vụ → chức năng → code → test → bằng chứng; không dùng test không tồn tại; tách test đạt / chưa
   chạy / bỏ qua / mock / thật / chưa có test / chưa có code; số từ báo cáo cũ ghi là LỊCH SỬ; bằng chứng gắn commit.
3. Kiến thức hệ thống đọc được theo 4 tầng (nghiệp vụ, kiến trúc, nguyên lý, kiểm chứng), mỗi chức năng quan trọng trả
   lời 11 câu (làm gì, vì sao, ở đâu, nhận / trả gì, nguyên lý, thuật toán, vì sao chọn, sai thì sao, bỏ thì sao, làm sao
   biết đúng). Ưu tiên sơ đồ và ví dụ nghiệp vụ.
4. Bản đồ kiến trúc hiện trạng theo code thật; tách rõ đã làm / kế hoạch; sơ đồ 3 luồng chính.
5. Triage ADR thành A (nghiệp vụ, Human duyệt) / B (uỷ quyền Tech Lead) / C (cần review độc lập) / D (lỗi thời) / E (đã
   chạy nhưng chưa duyệt). **Không tự duyệt ADR**; implementation không phải bằng chứng đã duyệt.
6. Cổng kiểm soát tối thiểu (test dẫn phải tồn tại, đường dẫn phải tồn tại, mã không mâu thuẫn, trạng thái có bằng
   chứng, không `Validated` chỉ vì có code, thay đổi quan trọng cần review độc lập). Tự động hoá cần sửa script / CI ⇒
   báo phạm vi, **xin duyệt riêng**.
7. Gói bàn giao cho Codex / agent độc lập; reviewer đối chiếu trực tiếp code, không mặc định audit đúng.
8. Chuyển giao kiến thức sau mỗi thay đổi quan trọng (7 câu hỏi).
9. Giao tiếp theo HACP (`docs/communication/HUMAN_AGENT_COMMUNICATION.md`).
10. Cơ chế chuyển giao giữa Agent (§0) + cập nhật hướng dẫn tiếp nhận trong `CLAUDE.md`.

**Được phép:** sửa / tạo tài liệu trong phạm vi trên; chạy lệnh chỉ đọc, test, check cục bộ; đọc `gh` (chỉ đọc).
**Không được phép:** đổi business logic; refactor code; đổi database schema; đổi API contract; đổi CI hoặc deploy
production; tự duyệt ADR; xây thêm framework / nền tảng quản trị; commit / push / merge (chưa được duyệt cho Phase này);
tạo tài liệu song song thay vì sửa tài liệu cũ.

**Phạm vi lượt 26/11.** Chỉ baseline merged và G5, gồm service deterministic, oracle, verification và tài liệu roadmap.
Đề xuất đồng bộ PRD/ADR-015 chờ nhóm duyệt. Dừng trước G6B. [Master Plan](../ai4/AI-4_MASTER_IMPLEMENTATION_PLAN.md)

### 1.3 Task Phase 1

**G6-C.2 v2 — `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY`.** Hoàn tất remediation hẹp R1 (`eval/run_eval.py --smoke`, `validate_report`, exit `2` khi có execution exception/dataset rỗng, hợp nhất CI + pytest), R2 (bảo vệ `eval/results/report.md` cả trường hợp tồn tại lẫn clean-checkout vắng mặt) và ghi nhận sai lệch clean-mirror 40 findings / 8 tài liệu cho G6-C.3. Đã nhả khoá, dừng trước G6-C.3. [Báo cáo G6-C.2 §11](PRODUCT_FINALIZATION_G6C2_REPORT.md#11-g6-c2-v2-targeted-remediation-after-independent-review--debd8abb0dc7b481080204f9a62f9a2260c8e6ac)

**G6-C.2 v1 — core verification PASS @ mirror `debd8ab` (R1–R2 đóng ở G6-C.2 v2).** Hoàn tất dọn kỹ thuật F04, R08 (chuẩn bị dời + kiểm export CLI), R09 (bỏ 5 SVG), R11, F01–F03, F05, F06, T01–T06 và E01–E09. [Báo cáo G6-C.2](PRODUCT_FINALIZATION_G6C2_REPORT.md)

**G6-C.1 — audit đã bàn giao (ACCEPTED @ mirror `5e28d0a`).** Hai việc housekeeping G6-B đã đóng. Manifest có quyết định và kiểm chứng theo nhóm, facts cho Hydrogen, tình trạng 10 deliverables, thứ tự cho Gemini sau duyệt. [Manifest G6-C.1](G6C_CLEANUP_MANIFEST.md)

**G6-B · `G6_B_ACCEPTED`.** Independent Reviewer xác nhận Turbopack mặc định 18/18, 12 JSON checksum, 582 metric summary, trace parity hai kịch bản với B0/M2b/M3a/M3b và zero applied constraint violations tại mirror `a38ed171571729c60dff7b643baa90331ab6b8da`. Nhà điều phối đã giao G6-C.1. [Báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md) §J.

**G6-B · Verification trước nghiệm thu độc lập.** Backend 1108/1108, AI-1 6/6, simulator minimal 180/180, frontend 107/107, lint/typecheck/Ruff/OpenAPI/API types/docs/diff PASS. `npm run build` Turbopack 16.4.6 chạy thường và với quyền mở rộng vẫn lỗi `Operation not permitted` khi PostCSS worker bind cổng. Browser profiling NOT_RUN. Parity hash hai kịch bản khớp, mock chat được đo lại A/B/B/A và không tái lập chậm cùng chiều. [Báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md) §I–M.

**G6-B · B5 — đã lưu phép đo đối chứng.** 5 persona + 1 credential mỗi mốc. P95 đọc trạm khi Battle 60,51 → 45,15 ms (−25,4%), Battle p50 4,75 → 2,69 s (−43,4%), CPU 18,04 → 11,43 s. Đã xác minh parity và kiểm cross-check mock chat. [Đối chứng](../../eval/evidence/g6-b-showcase/comparison.md).

**G6-B · B3 — đã sửa đường đọc trace.** Mỗi frame sau phút 0 chỉ tách booking đang hiển thị, sử dụng trực tiếp StationState mới và đọc SOC ground truth theo ID. Battle/trace/incident: 14 PASS ngoài sandbox. Đang chạy trial persona.

**G6-B · B2 — đã xác định điểm nghẽn và xếp ưu tiên.** Trace readback chiếm khoảng 57% thời gian các lượt Battle trong probe đọc/ghi. Ưu tiên bỏ deep copy và full physics snapshot dư trong trace. [Báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md) §C.

**G6-B · B1 — `G6_B_BASELINE_COMPLETE`.** Đã đóng băng 5 lần đo persona và 1 lần credential trên WSL2. Station P95 khi Battle chạy có trung vị 60.51 ms (khoảng 46.68–90.87 ms). Chưa sửa mã sản phẩm.

**G6-A v2 (03/12, Gemini — tiếp quản từ Codex) — `G6_A_READY_FOR_REVIEW` · `HANDOFF_READY`.** Bảo toàn nguyên trạng toàn bộ working tree G6-A v1 của Codex trên `feature/demo-showcase` (`bc1bae1`) và hoàn tất R1–R4: (R1) bỏ test/fake PostgreSQL ở `test_repository_booking_errors.py`, thay bằng kiểm tra mã lỗi SQLite thật (`UNIQUE`, `PRIMARY KEY`, `FOREIGN KEY`); (R2) bỏ tham số `forecaster=None` lỗi thời ở `eval/ai1/run_g4_eval.py` (`6/6` pass); (R3) đồng bộ tài liệu khởi động Showcase cục bộ kèm `APP_HOST=127.0.0.1`, persona `config/demo_personas.yaml` không cần seed email/mật khẩu và ghi rõ Public Showcase deployment chưa được nghiệm thu; (R4) hoàn tất báo cáo baseline G5 từ `eval/evidence/g6-a-showcase/g5-baseline.json` (giữ nguyên gốc) và cập nhật hẹp `scripts/measure_showcase.py` bắt buộc `--reference` + hỗ trợ `--auth-mode persona|credential` tách biệt với `credential_login`. Verification đủ §8.1–§8.6 PASS (`98` targeted, `1108` backend, `180` minimal simulator, `107` frontend Vitest, lint/typecheck/default Turbopack `18/18`, Ruff `265` files, OpenAPI/TS parity, `check_docs.py`, `git diff --check`). [Báo cáo G6-A](PRODUCT_FINALIZATION_G6_REPORT.md)

**G6-A v1 (Codex, dừng do hết quota).** Triển khai A1–A5 trên working tree (snapshot review `098e2a3`), đã được Gemini tiếp quản và hoàn tất tại G6-A v2.

**G5 v3 Hotfix R13 — `READY_FOR_FINAL_ACCEPTANCE` · `HANDOFF_READY`.** Test trước sửa tái hiện hai idempotency key cho hai request pending đồng thời. Sau sửa chỉ có một request và lease được nhả sau khi settle. 37 test tập trung, 107 test frontend, lint, typecheck, default Turbopack build 18/18 route, docs và diff check đạt. [Báo cáo R13](PRODUCT_FINALIZATION_G5_REPORT.md#g5-v3-hotfix-r13--reconnect-khi-thương-lượng-còn-pending)

**Product Finalization G5 v3 — `G5_V3_READY_FOR_FINAL_ACCEPTANCE` · `HANDOFF_READY`.** Đã sửa R9–R12. Baseline G5 v2 khớp mirror `d5dee56` ở 20 tệp frontend của lượt sửa và đạt 99/99 test. Bảy probe mới đều RED trên baseline. Bản sửa đạt 36 test tập trung và 106 frontend test. Lint, typecheck, default build, docs và diff đều đạt. [Báo cáo G5 v3](PRODUCT_FINALIZATION_G5_REPORT.md)

**Product Finalization G5 v2 (03/12, Gemini — `bb8c4a9` + working tree G5 v2) — `G5_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`.** Đóng trọn bộ 8 findings R1–R8 từ nghiệm thu độc lập G5 v1 của Tech Lead tại mirror `74d667e`: (R1) mặc định mở tab chỉ đọc (`station`/`plan`) không tạo clock hold, chỉ freeze trên quy trình tương tác (`copilot`, `approvals/pending`, `chat`, `book`, sửa/huỷ lịch, phản hồi HITL/thương lượng, `interactionBusy`), tự giải phóng khi quay về tab chỉ đọc hoặc mở `Battle Mode`; (R2) tự điều chỉnh `deadline` sau `arrival_time` (kể cả qua nửa đêm) + chặn submit thời gian không hợp lệ theo giờ trạm; (R3) khoá nút Đóng/Giữ lịch cũ/input trong `ChangeBookingDialog` (và audit các view mutation) khi pending, giữ dialog mở khi `409`; (R4) hiển thị `alternatives` (bắt buộc re-quote), `certainty="conditional"` (đếm số chờ duyệt không lộ PII), `reasons`/`assumptions` và ngôn ngữ ước tính trung thực; (R5) hiển thị tiến độ sạc thực tế (`soc_estimate` không giả `0%` khi `null`, `delivered_grid_kwh` tách bạch điện vào pin); (R6) khôi phục phân trang cursor `"Tải thêm"` cho Guard-blocked & Decision Log neo theo `next_cursor` trang đầu mới nhất; (R7) live polling `4s` (`refetchInterval` dừng khi `!liveReady`/tương tác/unmount, không tạo WS thứ 2) và phân biệt trạng thái tải/trống/lỗi/cũ; (R8) hiển thị đầy đủ 5 kết quả HITL (`approved+executed`, Guard chặn lần 2, chờ xác nhận, `rejected`, `expired`) và thông tin tác động. Kiểm chứng G5 v2 do Gemini chạy: ESLint (`0/0`), TypeScript (`0`), full frontend **`22 files, 99 passed`** (`5.85s`), default Next.js 16.4.6 Turbopack build (`18/18` routes), `check_docs.py`, `git diff --check` PASS; browser smoke `NOT_RUN` (`NO_BROWSER_EXECUTABLE`); backend/simulator `NOT_RERUN — backend unchanged`. Chi tiết tại [PRODUCT_FINALIZATION_G5_REPORT.md](PRODUCT_FINALIZATION_G5_REPORT.md).

**Product Finalization G5 (03/12, Gemini — `25e7f15` + working tree G5) — `REMEDIATION_REQUIRED @ mirror 74d667e` (đã khắc phục R1–R8 ở G5 v2).** Chi tiết tại [PRODUCT_FINALIZATION_G5_REPORT.md](PRODUCT_FINALIZATION_G5_REPORT.md).

**Product Finalization G4 v2 (03/12, Gemini — `25e7f15`) — APPROVED · CLOSED (mirror `a7feeb9`).** Tech Lead nghiệm thu độc lập PASS tại mirror `a7feeb9` (`116/116` frontend tests, ESLint/TypeScript/Turbopack build PASS; backend/simulator unchanged so với baseline G4 v1 `1123`/`180`; browser smoke `NOT_RUN`). Chi tiết tại [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md) §15.

**Product Finalization G4 (03/12, Gemini — `25e7f15` + working tree G4) — `CHANGES_REQUIRED` (Backend ACCEPTED; frontend R1–R3 đóng ở G4 v2).** Chi tiết tại [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md).

**Product Finalization G3 (03/12, Codex) — APPROVED · CLOSED.** Tech Lead nghiệm thu độc lập PASS trên mirror `a97b573` (backend 1120, simulator 180, frontend 112, Turbopack build/lint/typecheck/ruff/docs/OpenAPI PASS, 24h `typical_day` & cross-layer clock hold smoke đạt). [Báo cáo G3](PRODUCT_FINALIZATION_G3_REPORT.md).

**Product Finalization G2 v3 (03/12) — APPROVED · CLOSED.** Chủ dự án xác nhận nghiệm thu độc lập mirror `d1eae7b`. Frontend 112 ca, 5 probe bổ sung và Turbopack 18/18 đạt. [Báo cáo G2 §14](PRODUCT_FINALIZATION_G2_REPORT.md#14-nghiệm-thu-độc-lập-g2-v3).

**Product Finalization G1 Remediation + G1-R2A (02/12, Gemini — tiếp quản từ Codex) — READY_FOR_REVIEW · HANDOFF_READY.** Đã hoàn tất G1-R1..G1-R4 và G1-R2A (tinh gọn test suite theo G1 Scope Correction) trên nền G1 v1 của Codex: chuẩn hoá `hybrid_9port` (SHA `c59e19...`) và 4-port fixture (`47a83f...`), tách validation thuần dữ liệu `validate_planning_config` sang `hybrid_planner.py`, khoá explicit 4-port fixture cho 4 script eval (`ai1_g4`, `ai4_g3`, `what_if`, `why`), đồng bộ `openapi.json`/`schema.d.ts` và pass toàn bộ frontend (`103` tests, `typecheck`, `lint`, `build`), S9 Benchmark/Replay giữ parity và cùng `workload_sha256`. Bộ test sản phẩm `tests/` đã tinh gọn từ `82 -> 73` file (`1,154` collected / `1,146 passed, 8 skipped` trong `290.35s` -> **`1,090 passed, 0 skipped, 0 failed` trong `208.56s`**) cộng **`eval/tests/` `26 passed in 57.05s`** (`3` files) và **`src/simulator/tests` `180 passed in 9.03s`**. Chi tiết tại [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md).

**Product Finalization G0 (02/12, Codex) — READY_FOR_REVIEW · HANDOFF_READY.** Danh mục hiện hành gồm `hybrid_evening` và `hybrid_power_drop`. Hai kịch bản `peak_evening`, `connector_failure` được chuyển nguyên byte sang `tests/fixtures/scenarios/` để giữ hồi quy M3b seed 2 và xử lý cổng A05. Đã bỏ cấu hình sản phẩm `power_drop` sau khi đối chiếu các nơi sử dụng. Đã chuyển sang nhánh demo và đối chiếu thay đổi trước/sau ở §1.8.

**Hotfix V2 Final Patch (01/12, Antigravity — tiếp quản phần còn lại từ Codex + đóng finding P1 option-selection từ review V3 của Tech Lead): HANDOFF_READY.** Tech Lead đã chấp nhận V3 đóng lỗi deadline/SOC và chỉ ra 1 finding P1 hẹp ở phủ định lựa chọn option (`negotiation_nl.py` section 4). Đã tái sử dụng cùng cơ chế clause-scoped negation cho `_OPT_ID_RE`/`_OPT_INDEX_RE`/`_OPT_FIRST_RE`/`_OPT_SECOND_RE`, bổ sung tổng cộng 35 regression tests (RED `14 failed` deadline/SOC + `10 failed` option-selection → GREEN `67 passed`), hoàn thành đủ Gate 1–4 (`1.268 passed, 8 skipped`, G4 `48/48` & blind holdout `40/40` SHA-256 `ee252ceb...`, ruff/format/OpenAPI/docs PASS) và cập nhật báo cáo [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md). Dừng chờ Tech Lead nghiệm thu cuối cùng & CI xanh trên nhánh tích hợp để đóng Hotfix V2.

**Hotfix V2 (01/12, Codex): ĐANG LÀM → đã bàn giao phần P1 cuối cho Antigravity.** Gate A PASS cục bộ với 174 test, Gate B PASS cục bộ với 100 test. Demo API PASS 5 test. Báo cáo tại [HOTFIX_V2_IMPLEMENTATION_REPORT.md](HOTFIX_V2_IMPLEMENTATION_REPORT.md).

**AI-1 Gate D / G4 — Evaluation, Benchmark & Ablation (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · dừng lại chờ Tech Lead nghiệm thu Gate D; giữ hoãn G5).**
- **Paired Ablation (`B0` / `B1` / `B1+` / `B2`) trên simulator thật (`eval/ai1/run_g4_eval.py`):** 12 kịch bản cố định seed/arrivals/events/chính sách chấp nhận mô phỏng tất định (9 xung đột + 3 kiểm soát thường; phủ cả `SIM_M3a`, `SIM_B0`, `SIM_M3b`; gồm sụt nguồn `106→45 kW`, lỗi cổng `DC-01-2`, sàn bất khả thi `S07`, từ chối tất cả `S08`, và trôi trạng thái ngoại sinh `106→12 kW` trước duyệt `S09`) × 4 nhánh = **48 lượt chạy đầy đủ, 0 hàng bị bỏ qua**:
  - **Original SLA** giữ bất biến `16/25 (64,0%)` trên cả 4 nhánh (`all_original_immutable = true`).
  - **Effective SLA**: `B0: 16/25 (64,0%, 0/9)` → `B1: 18/25 (72,0%, 2/9)` → **`B1+: 22/25 (88,0%, 6/9)`** == **`B2: 22/25 (88,0%, 6/9)`** (tách bạch rõ lợi ích `+4/9` đến từ không gian nhượng bộ mở rộng, `B2` tương đương 100% vật lý với `B1+`).
  - **Oracle Detection**: `TP=9, FP=0, TN=3, FN=0` (`Precision=100%`, `Recall=100%`, `Coverage=100%`).
  - **An toàn & Riêng tư**: `0` hard safety violations, `0` peer SLA regressions, `0` privacy leaks, `0` timeouts trên toàn bộ 48/48 lượt chạy.
- **Pre-Frozen Independent Blind NL Holdout (`eval/datasets/negotiation_nl_blind_holdout.jsonl`):** 40 câu Việt/Anh/hỗn hợp hoàn toàn độc lập (`0` trùng lặp với tập regression 25 câu), khóa SHA-256 trước lần chạy đầu (`ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`, không tinh chỉnh parser sau khi chạy): Offline Deterministic Parser **`40/40 (100,0%)`** (`p50 = 0,12 ms`, `p95 = 0,22 ms`), Live Configured LLM = **`NOT_RUN`** (không có API key/mạng thật trong sandbox).
- **Latency, Live-Loop Overhead & Integrated Flows (`docs/ai1/AI1_G4_EVALUATION_REPORT.md`):** đo đủ p50/p95 `scan` (`595–633 / 913–1.108 ms`), `counter_offer` (`317–326 / 410–529 ms`), `approval` (`419–433 / 434–479 ms`), `chat` (`/api/v1/chat` offline stub `39,34 / 330,25 ms` p50), `control_loop.on_event` overhead (`25,84/26,73 ms` baseline vs `35,04/43,73 ms` khi AI-1 quét nền song song, `+9,20 ms` p50 / `+17,00 ms` p95); Integrated Flow 1 (power drop `106→45 kW` + AI-4 `explain_why` + AI-1 scan + G2 approve + Guard replan + Dual-SLA) và Integrated Flow 2 (NL bất khả thi `0` rollout + FR8 drift fail-closed `proposal_expired`) đều PASS đầu-cuối.

**AI-1 Gate C / G3 Remediation V2 — C01a/C02a/C03a (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · dừng lại chờ Tech Lead nghiệm thu lại Gate C trước khi sang Gate 4).**
- **C01a (P1 — Predicate chung kiểm tra phương án & grounding theo vai trò số liệu):** tách predicate dùng chung `_option_satisfies_constraints` + `_derive_grounded_constraints` tái sử dụng nhất quán cho cả nhánh tất định, nhánh grounding LLM (`_validate_and_harden_parsed`) và `_apply_preference_invalidation`; chặn LLM chọn phương án thật vi phạm hạn muộn nhất (`"chọn phương án 1 nhưng muộn nhất 15:21"`) hoặc pin tối thiểu (`"chọn phương án 2 nhưng tối thiểu 80%"`); tách `desired_soc_values` và `minimum_soc_values` theo vai trò ngữ nghĩa (không dùng tập phẳng) để chặn LLM làm yếu/bỏ sót mức mong muốn hoặc tối thiểu (`"muốn 80%, tối thiểu 75%"` + `desired=75, min=75` / `desired=None` / `min=None`).
- **C02a (P1 — Nhắc số % hay tên phương án không phải là đồng ý):** bỏ vòng quét vét `_ANY_SOC_RE`; che chắn báo cáo trạng thái (`_STATE_OBSERVATION_SOC_RE`: `"Pin hiện tại 50%, tình hình thế nào?"`), từ chối giá trị (`_NEGATED_SOC_ACCEPT_RE`: `"Không chấp nhận 50%"`), và câu hỏi (`_CLAUSE_QUESTION_RE`); bắt buộc động từ chọn tường minh ở `_OPT_INDEX_RE` / `_OPT_ID_RE` để `"phương án 1/2 có khả thi không?"` không bao giờ chọn phương án — khóa chặt trên cả nhánh offline lẫn injected LLM (0 rollout, 0 mutation, v1).
- **C03a (P2 — Gắn ngày tường minh với giờ & chặn tràn số thời lượng tương đối):** gắn ngày độc lập `DD/MM/YYYY` / `YYYY-MM-DD` trong cùng mệnh đề vào `_resolve_clock_datetime(..., explicit_date=...)` (`"muộn nhất ngày 05/12/2026 lúc 07:30"` và `"muộn nhất 2026-12-05 lúc 07:30"` → `2026-12-05 07:30+07`, không rơi về `2026-12-01`), fail-closed nếu ngày đứng trơ không kèm giờ hoặc nhiều ngày mơ hồ; chặn biên `_MAX_RELATIVE_EXTENSION_MINUTES` và bắt `(ValueError, OverflowError)` cho `"dời 99999999999999999999 phút"` về `CLARIFICATION_NEEDED` (không ném `OverflowError`).

**AI-1 Gate C / G3 Remediation C01–C03 (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · dừng lại chờ Tech Lead nghiệm thu lại Gate C, không bắt đầu G4).**
- **C01 (P1 — Server-side NL grounding):** `_extract_raw_evidence` + `_validate_and_harden_parsed(..., raw_message=..., station_now=...)` trong `src/services/copilot/negotiation_nl.py` đối chiếu mọi quyền đánh đổi, mốc %/giờ và `referenced_option_id` từ LLM với văn bản gốc thuộc sở hữu server (bỏ qua bước đối chiếu NL đối với biểu mẫu cấu trúc đã xác thực `request.structured`). Đầu ra LLM bịa số/quyền/option, mâu thuẫn với phủ định, hoặc ép từ câu mơ hồ (`"tùy bạn"`) đều fail-closed về `CLARIFICATION_NEEDED` với **0 rollout và 0 thay đổi option/version/booking**; câu diễn đạt tự nhiên có căn cứ vẫn pass và kiểm chứng bình thường.
- **C02 (P1 — Full-utterance parser & UI no-preselect):** phân tích toàn câu trước mọi kết luận chọn phương án; tách phủ định chọn phương án (`"không đồng ý phương án 1"`), chọn có điều kiện mâu thuẫn (`"chọn phương án 1 nhưng không lùi giờ"`), mâu thuẫn giờ/pin (`"không dời giờ, muộn nhất 07:30"`, `"không giảm pin, tối thiểu 75%"`), phủ định giá trị (`"không giảm pin xuống 75%"`), không đọc `"chọn 75%"` là số thứ tự phương án, phân biệt preferred vs latest (`"muốn lấy xe 07:15, muộn nhất 07:30"` → `07:30`; `"tôi thích 07:30"` → clarify), nhận `"pin không thấp hơn 75%"` là `minimum_target_soc_pct`. Trên UI (`NegotiationCard.tsx`), xoá chọn sẵn sau phản hồi `clarification_needed` / `reject_requested` / `infeasible` / `refused` / `llm_fallback` (nút xác nhận khoá tới khi cư dân tự bấm chọn).
- **C03 (P2 — Strict date/clock handling & simulation clock):** kiểm tra lịch dương chặt ở cả backend (`negotiation_nl.py` chặn `2026-02-30` thành `CLARIFICATION_NEEDED`, không `ValueError` và không rơi xuống đọc giờ rời) và frontend (`frontend/src/lib/negotiationTime.ts` + `NegotiationCard.tsx`: `07:00 == 07:00` giữ cùng ngày với `allow_deadline_extension=false`, từ chối `06:55` sớm hơn mơ hồ và ngày không tồn tại, chỉ qua đêm ở ca thật như `23:55 -> 00:10`); bổ sung `ResidentProposal.server_now` (gắn tại `src/api/resident.py`, `src/services/copilot/negotiation_nl.py`, `src/llm_chat/tools/copilot.py` — **0 byte thay đổi trên `negotiation_lifecycle.py`**) để UI không tự khoá thao tác khi đồng hồ mô phỏng khác đồng hồ trình duyệt và tự làm mới trạng thái từ server.

**AI-1 Gate B B01b + Gate C / G3 (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · chờ Tech Lead nghiệm thu Gate C & xác nhận đóng B01b).**
- **B01b (đóng hẹp RED → GREEN, 3/3 fail trước → 3/3 + 16/16 B01/B01a/B01b pass):** `_inspect_durable_apply_state` và vòng startup recovery trong `src/services/copilot/negotiation_lifecycle.py` xác định Tx2 commit hoàn toàn từ trạng thái bền atomic (`Proposal.APPLIED` + `Revision.applied` + attempt/option/consent), bỏ hoàn toàn so khớp `(target_soc, deadline)`; bảo toàn cam kết FR8 mới hơn kể cả khi trùng đúng mục tiêu/hạn của AI-1 và fail-closed khi `APPROVED` có revision `applied` mâu thuẫn.
- **Gate C / G3 (Backend + Chat + Frontend + Holdout NL):** thêm `NegotiationCounterOfferRequest`, `ResidentCounterOfferResult` (`applied: Literal[False] = False`), `NegotiationIntent`, `NegotiationReply` trong `src/models/negotiation.py` + mở rộng `ChatAdvisory` (`src/models/schemas.py`); atomic CAS `repository.update_negotiation_proposal_options`; prompt `prompts/negotiation_parser.md` và `prompts/copilot_tools.md`; dịch vụ `src/services/copilot/negotiation_nl.py` (anti-injection/actuation/peer-snoop, parser tiếng Việt/Anh C06, cross-midnight & station TZ & sub-minute floor, tri-state `None` không ép `True`, server validator chặn hallucinated option/consent, preference invalidation + bump version CAS, fresh atomic snapshot + `<= 1` candidate rollout với No-Collateral, `LLM_FALLBACK` khi timeout/`OpenAIError` + structured fallback); REST `POST /api/v1/resident/negotiations/{proposal_id}/counter-offer`; tool `copilot_negotiation` chỉ dành cho cư dân trên LangGraph `/api/v1/chat` (`src/llm_chat/{tools/copilot,nodes/{act,reason,finalize}_node}.py`, `inspect` không đốt slot simulation, fail-closed khi có `> 1` đề xuất mở mà không chỉ rõ `proposal_id`); đồng bộ OpenAPI/TS (`frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`); UI `NegotiationCard.tsx` nối vào `/resident/notifications` và `ChatAdvisory.tsx` (1 đường xác nhận duy nhất qua G2 `/approve` kèm `Idempotency-Key` + `patch_sha256` + `proposal_version`, có biểu mẫu cấu trúc dự phòng). Holdout NL `eval/datasets/negotiation_nl_holdout.jsonl`: **25/25 (100,0%)**. `auto_trigger_enabled: false`. G4/G5 chưa triển khai.

**AI-1 Gate B / G2 Remediation B01a (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · chờ Tech Lead nghiệm thu lần cuối Gate B).** Chỉ chỉnh sửa phạm vi hẹp tại `src/services/copilot/negotiation_lifecycle.py` + 7 ca regression B01a trong `tests/test_services/test_ai1_g2_lifecycle.py` (4/6 probe RED fail trước khi sửa với đúng `ValueError: Revised departure must follow current time and arrival` và trạng thái `CANCELLED` chưa rút xe → 7/7 GREEN): phân nhánh `_sync_runtime_to_durable_booking` theo trạng thái thực khi reconnect (chỉ restore seed khi `state_version` chưa đổi; bảo toàn booking terminal `CANCELLED`/`COMPLETED`; không resurrect session `DEPARTED`; settle booking quá/đúng hạn qua `HybridStation.remove_vehicle()` + `COMPLETED` + `control_loop.on_event` mà không gọi `revise_vehicle_commitment` với deadline quá khứ hay nới simulator guard; giữ nguyên đường `revise_vehicle_commitment` khi deadline tương lai; bảo toàn quyết định FR8 mới hơn; khẳng định nhất quán booking↔runtime bằng `_verify_booking_runtime_consistent` trước khi nhả barrier; ghi audit reason/timestamp thực).

**AI-1 Gate B / G2 Remediation B01–B04 (30/11, Antigravity — Senior Implementation Engineer).** **HANDOFF_READY (tự kiểm chứng đầy đủ · chờ Tech Lead nghiệm thu lại Gate B).** Đã đóng trọn vẹn B01–B04 (10/10 probe RED trước khi sửa → 12/12 test B01–B04 GREEN): (B01) phân giải ambiguous Tx2 commit qua đọc durable state trước khi rollback, CAS theo `(proposal_id, version, APPROVED)` & revision `recovery_pending` trong `complete_negotiation_apply`/`fail_negotiation_apply`, fail-closed khi DB unreachable/contradictory và startup recovery lỗi (chặn negotiation/hook, giữ safety core vận hành, tự đối chiếu khi DB phục hồi); (B02) so sánh `subject_fingerprint` theo riêng booking subject (request + consent + max_power) thay vì global `booking_version` để không bypass cooldown/2 kWh khi booking khác thay đổi; (B03) khoá canonical `booking_lock -> decision_lock()` tại persistence boundary (tạm dừng read-driven clock, không giữ khoá khi rollout/notify) + CAS SQL trong expire/supersede; (B04) xuất `patch_sha256` trên `ResidentOption` (không lộ peer/private provenance), bắt buộc `patch_sha256` trên `NegotiationApprovalRequest`, kiểm lại dưới khoá, cập nhật OpenAPI/TS, bổ sung fingerprint đầy đủ và phân biệt historical idempotent replay (`current_booking_commitment`, `superseded_by_later_revision`). Chưa triển khai G3; `auto_trigger_enabled: false`.

**AI-1 Gate B / G2 + R01–R04 (30/11, Antigravity — Senior Implementation Engineer).** Gate B (G2) **PASS (tự kiểm chứng đầy đủ) · HANDOFF_READY**, chờ Independent Acceptance Review của Tech Lead. Đã xử lý đầy đủ R01–R04: R01 đối chiếu baseline `8e62f8e` và working HEAD (cả hai PASS trong env P-019, truy nguyên LP tie-breaking có sẵn ở fixture AI-4); R02 dùng `revise_vehicle_commitment` (parity sandbox `finish_if_attained=True`), khoá invariant faulted-DC `QUEUED -> FINISHED` và `restore_from_physics_seed`; R03 `NegotiationCoordinator` bounded single-worker + coalescing + backpressure `DEFERRED_BUSY` + partial-unique active `PROPOSED`/`APPROVED` + cooldown 5 phút + supersede khi xấu đi ≥ 2,0 kWh; R04 safe apply một đường duy nhất (auth/unenumerable 404, version/option/patch_sha256, fresh T2 paired reverify ngoài khoá, kiểm lại dưới `booking_lock -> decision_lock()`, 2-stage commit + rollback + crash reconciliation, idempotency, replan qua `control_loop` + Guard). G3/G4 Planned; G5 Deferred.

**AI-1 (29/11, theo chỉ thị mới của Project Owner).** Gate 0A (ACCEPTED) và Gate A G0/G1 (**CONDITIONAL PASS** bởi Tech Lead, `AI1_G0_G1_ACCEPTANCE_REVIEW.md`). Quét và xác minh phương án tư vấn trên nhánh riêng theo [kế hoạch AI-1](../ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md).

**G6B final remediation (27/11) — READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY.** Codex tích hợp nguyên trạng bản vá B1/B2 của Tech Lead sau review mirror `92f0913`. Trên bản xuất cô lập, ba ca hồi quy đều fail trên V3 và đều pass sau sửa. Toàn bộ 21 cổng đạt. Báo cáo G6B (lưu local, không kèm PR)

**G6B (26/11) — READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY.** Sau vòng 1 (`2c72e2b`), vòng 2 (`de82afe7`, đóng F02–F04) và vòng 3 (`c519845`, đóng `F01-R1`..`F01-R3` đơn lượt và duyệt thiết kế V3 cho `F01-R1-MT`/`F01-R2-MT`), Carbon đã tái hiện fail-before và hoàn tất bản V3 (ràng buộc ngữ cảnh đa lượt gắn theo tác vụ + vòng đời an toàn) qua đầy đủ các cổng backend (`861 passed + 8 skips`, tập con focused G6B `23 passed`), standalone (`180`), frontend (`66 passed`, Webpack & Turbopack) và Chromium (`two-roles` & `--ranked`). Đã nhả khóa chờ Tech Lead nghiệm thu cuối. Báo cáo G6B (lưu local, không kèm PR) · Recovery G6B (lưu local, không kèm PR)

**G5 (26/11) — APPROVED (`42438430`).** Targeted remediation F01–F04 đã qua 10 cổng và được Tech Lead nghiệm thu chính thức.
Báo cáo (lưu local, không kèm PR) · Recovery (lưu local, không kèm PR)


| ID | Task | Tiêu chí hoàn thành | Trạng thái | Bằng chứng / nơi |
|---|---|---|---|---|
| P1-01 | Ánh xạ hệ mã, mã trùng khác nghĩa | Bảng cũ → mới; mỗi mã trùng có nơi còn dùng | XONG (chưa review) | `docs/FEATURE_REGISTRY.md` §1 |
| P1-02 | Feature Registry duy nhất | Mọi F1–F15 + lớp LLM có trạng thái 2 trục + rủi ro | XONG (chưa review) | registry §2 |
| P1-03 | Truy vết yêu cầu → test → bằng chứng | Mỗi FR có code / test / nhãn bằng chứng; không test ma | XONG (chưa review) | registry §3; tự kiểm G1/G2 24/11 |
| P1-04 | Triển khai khác tài liệu, cần điều tra, cần Human quyết | Danh sách có căn cứ | XONG (chưa review) | registry §4–§6 |
| P1-05 | Hiểu hệ thống 4 tầng | 4 tầng đọc độc lập; chức năng chính trả lời 11 câu | XONG (chưa review) | `docs/architecture_diagram.md` |
| P1-06 | Bản đồ kiến trúc + 3 luồng | Theo code thật; tách đã làm / kế hoạch | XONG (chưa review; Mermaid chưa kiểm hiển thị) | architecture_diagram §2 |
| P1-07 | Triage ADR | 19 ADR phân nhóm A–E; brief cho từng quyết định nhóm A | XONG (chưa review) | `docs/adr/README.md` §Phân loại |
| P1-08 | Cổng kiểm soát tối thiểu | 6 tiêu chí + phạm vi tự động hoá đề xuất | XONG (thủ công) | registry §7 |
| P1-09 | Gói review độc lập | Danh sách khẳng định + cách kiểm + định dạng kết quả | XONG | `docs/handoff/REVIEW_PHASE1.md` |
| P1-10 | Chuyển giao kiến thức + sửa tài liệu lỗi thời | 7 câu hỏi trong HACP; ARCHITECTURE / PRD / HANDOFF trỏ về registry | XONG | HACP §10; `ARCHITECTURE.md`; `docs/PRD.md` đầu file |
| P1-11 | Cơ chế chuyển giao giữa Agent | §0 + §1 file này; hướng dẫn tiếp nhận trong `CLAUDE.md`; `AGENTS.md` ở gốc cho Codex | XONG | file này; `CLAUDE.md` "Tiếp nhận công việc"; `AGENTS.md` |
| P1-12 | **Review độc lập** Phase 1 | Reviewer khác Implementation Agent kiểm K1–K15, ghi kết quả | **XONG** (Codex, 24/11 18:18–18:28): chưa đủ điều kiện đóng; phát hiện F1–F5 | `docs/handoff/REVIEW_PHASE1_RESULT.md` |
| P1-12a | Audit căn chỉnh backend ↔ simulator (ngoài kế hoạch, Human yêu cầu 24/11) | Chỉ đọc; nhãn ALIGNED / AMBIGUOUS / UNVERIFIED | XONG việc, **chưa bàn giao** tới 25/11 (không ghi HANDOFF vì khoá); là **tự audit**, chưa review độc lập | `docs/handoff/AUDIT_BACKEND_SIMULATOR_ALIGNMENT.md` (B1–B4, U1–U3) |
| P1-12b | **Remediation** F1–F5 (sửa tài liệu theo review) | Mỗi F có thay đổi + bằng chứng, hoặc ghi lý do hoãn / chuyển task | **XONG, HANDOFF_READY** (Claude Code, 25/11; Human duyệt 25/11). Chưa Re-review | `docs/handoff/REMEDIATION_PHASE1.md`; §1.12 |
| P1-12c | Re-review sau remediation | Codex kiểm F1–F5, K1–K15; targeted N2/N3/N4 sau P1-12e | **XONG, HANDOFF_READY** (Codex, 25/11): **Technical Acceptance PASS**; N2/N3/N4 RESOLVED, F1–F5 RESOLVED về governance; Mermaid 5/5 render và kiểm trực quan đạt. **Formal Closure NOT_READY**, chờ Human, chưa đóng Phase. FAIL trước P1-12e giữ trong lịch sử | `docs/handoff/REREVIEW_PHASE1_RESULT.md` §T0–T5 hiện hành; §R0–R9 lịch sử |
| P1-12e | **Targeted Remediation** N2 / N3 / N4 (chỉ tài liệu) | N2 hạ nhãn nguyên nhân; N3 sơ đồ A / B / C khớp source + kiểm render; N4 tiêu chí + phụ thuộc R-1…R-6 | **XONG, HANDOFF_READY** (Claude Code, 25/11; Human duyệt). Render Mermaid lúc đó: blocker (không có renderer), chỉ lint cú pháp — **đã gỡ**: Codex render 5/5 ở P1-12c (`REREVIEW` §T3) | `REMEDIATION_PHASE1.md` §8, §5.1 |
| P1-12d | Sửa cơ chế bàn giao (checkpoint + giao thức) | §1 khớp repository; §0 có Completion Checkpoint, phân loại sai lệch, escalation | **XONG, HANDOFF_READY** (Claude Code, 25/11) | §0, §1.12 file này; `AGENTS.md` bước 3; `CLAUDE.md` "Tiếp nhận công việc" |
| P1-13 | Human quyết Q1–Q4 + D-3…D-5 + các mục chờ ở §1.5 | Quyết định ghi vào §1.5 và ADR tương ứng | **XONG, HANDOFF_READY** (Human quyết 25/11; Claude ghi nhận 25/11). APPROVED / PROVISIONAL / DEFERRED ở §1.5 | §1.5; registry §6, §6.1; `docs/adr/README.md` §"Quyết định của Human Supervisor" |
| X-01 | **Cross-branch audit** `feature/ai-4`, `feature/be-fe-integration` (ngoài Phase 1, Human giao 25/11) | Chỉ đọc; verdict từng nhánh; finding có commit / source / evidence | **XONG, HANDOFF_READY** (Claude, 25/11; **không độc lập** với baseline — cần Codex kiểm). ai-4: READY_WITH_CONDITIONS · be-fe: NOT_READY | `docs/handoff/CROSS_BRANCH_ALIGNMENT_AUDIT.md`; ref `refs/audit/2026-11-25/*` |
| X-02 | Independent Cross-branch Review (Human giao 25/11) | Tái hiện safety, review G1/G2, X-BF-01…07 và ancestry bằng local refs; verdict riêng | **XONG, HANDOFF_READY** (Codex, 25/11): G1/G2 **CHANGES_REQUIRED**, BE–FE/cross-branch **NOT_READY**. Tái hiện baseline fork0→33kW; thêm S02 pending-fork, S03 delivery-gap, W01 Consent60/approved39; ancestry bác claim merge develop khôi phục code cũ | `docs/handoff/CROSS_BRANCH_INDEPENDENT_REVIEW.md` |
| D-01 | Documentation Rationalization Audit (Human giao 25/11, chỉ đọc) | Inventory, phân loại, mâu thuẫn, kế hoạch tinh gọn | **XONG, HANDOFF_READY** (Claude, 25/11; đồng bộ checkpoint muộn vì X-02 giữ khoá — theo mục "Checkpoint cần đồng bộ") | `docs/handoff/DOCUMENTATION_RATIONALIZATION_AUDIT.md` Phần I |
| D-02 | Ownership / purpose / member contribution audit (Human giao 25/11, chỉ đọc) | Định danh thành viên, ownership từng tài liệu, ma trận trách nhiệm, chính sách tài liệu | **XONG, HANDOFF_READY** (Claude, 25/11; không độc lập với phần LufkyMama) | cùng file, Phần II |
| D-03 | Bản phân công đề xuất 4 thành viên (Human giao 25/11) | Thẻ sứ mệnh, RACI, owner module / tài liệu, việc trước mắt, phụ thuộc, HD-8…HD-14 | **XONG, HANDOFF_READY** (Claude, 25/11). Mọi phân công **PROPOSED** tới khi Human + thành viên xác nhận | `DOCUMENTATION_RATIONALIZATION_AUDIT.md` Phần III |
| P1-14 | Đóng Phase 1 | Sửa tài liệu theo kết quả review; registry cập nhật mốc; Human xác nhận đóng | **CHỜ CHỈ THỊ HUMAN** — readiness: READY_FOR_HUMAN_CONFIRMATION (§1.13); Human 25/11: chưa cho phép đóng ở lượt này | §1.13 |

Ngoài task: HACP (protocol giao tiếp) đã áp dụng trước Phase 1 —
`docs/communication/HUMAN_AGENT_COMMUNICATION.md`, `docs/communication/RESPONSE_TEST_CASES.md`.

### 1.4 Kiểm thử và bằng chứng

**G6-C.2 v2 (03/12, Gemini, `bc1bae1` + working tree G6-C.2 v2):** Focused `eval/tests/test_eval_scripts.py` **`11 passed`** (`22.17s`), complete `eval/tests/` (`make eval-test`) **`30 passed`** (`54.01s`), revised CI smoke `python eval/run_eval.py --smoke --out /tmp/...` **PASS** (`10 cases executed, 0 execution errors`), explicit negative probe (tiêm `RuntimeError` vào 10/10 ca) fail đúng với exit `2` + `validate_report` từ chối, clean-checkout absence probe (xoá `eval/results/report.md` ở `/tmp`) **PASS** và giữ file vắng mặt, Ruff lint/format `eval/run_eval.py` + `eval/tests/test_eval_scripts.py` + `ci.yml` YAML + `git diff --check` + SHA-256 G5 / `12/12` G6-B / frozen baseline / `eval/results/report.md` giữ nguyên đều **PASS**. Các suite production không đổi so với kiểm chứng độc lập G6-C.2 v1 @ `debd8ab` (`1115` backend, `180` simulator, `107` frontend, `18/18` Turbopack). Real `docker build`/`run` chờ G6-C.4. [Báo cáo G6-C.2 §11](PRODUCT_FINALIZATION_G6C2_REPORT.md#11-g6-c2-v2-targeted-remediation-after-independent-review--debd8abb0dc7b481080204f9a62f9a2260c8e6ac)

**G6-C.2 v1 (03/12, Gemini, `bc1bae1` + working tree G6-C.2 — Independent Review PASS core checks @ `debd8ab`):** Full backend **`1115 passed, 0 failed, 0 skipped`** (`196.84s`, gồm +4 `test_check_docs.py` & +3 `test_docker_packaging.py`), complete `eval/tests/` **`26 passed`** (`57.40s`), minimal simulator **`180 passed`** (`8.62s`), simulator CLI export tạm (`report.json` 9 xe, `replay.json` 361 frames, `viewer.html` 1.432.782 bytes), frontend ESLint `0/0`, TypeScript `0`, Vitest **`22 files / 107 passed`** (`7.79s`), default Turbopack build **`18/18` routes**, Ruff lint & format (`269 files`), OpenAPI snapshot, offline agent eval (`55/55`), guidebook docs check (`50 md, 131 links`), staged Docker image-layout runtime smoke (`192 files / 2214.7 KiB`), `git diff --check`, và `12/12` G6-B JSON + G5 + frozen baseline SHA-256 **PASS**. `scripts/check_docs.py --product` báo 26 lỗi cục bộ / **40 lỗi trên 8 tài liệu ở clean mirror `debd8ab`**. [Báo cáo G6-C.2](PRODUCT_FINALIZATION_G6C2_REPORT.md)

**G6-C.1:** Docs checker, link/anchor mới, diff hygiene và 12 SHA-256 của benchmark đạt. Minimal dependency profile đạt. Backend venv local còn hai gói PostgreSQL ngoài pin, ghi tại manifest F05. Không chạy lại full regression hay benchmark trong audit.

**G6-B cuối:** [Đối chứng](../../eval/evidence/g6-b-showcase/comparison.md) · [Diagnostics](../../eval/evidence/g6-b-showcase/diagnostics.json) · [Kiểm chứng](PRODUCT_FINALIZATION_G6B_REPORT.md#j-kiểm-chứng).

**G6-B B1:** [Manifest và các lần đo](../../eval/evidence/g6-b-showcase/manifest.json). SHA-256 G5 giữ nguyên.

**G5 v3 Hotfix R13 (03/12, Codex).** Probe reconnect RED trên baseline G5 v3 và GREEN sau hotfix. 37 test tập trung, 107 frontend test, lint, typecheck và default Turbopack build 18/18 route đạt. [Bằng chứng R13](PRODUCT_FINALIZATION_G5_REPORT.md)

**Product Finalization G5 v3 (03/12, Codex).** Bảy probe RED trên baseline 99 test. Bản sửa đạt 36 test tập trung, 106 test toàn frontend, ESLint, TypeScript, default Turbopack 18/18 route và kiểm tài liệu, diff. [Bằng chứng G5 v3](PRODUCT_FINALIZATION_G5_REPORT.md)

**Product Finalization G1 Remediation + G1-R2A (02/12, Gemini — tiếp quản từ Codex).** Chi tiết đầy đủ: [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md) · [Hướng dẫn cấu hình trạm/kịch bản/policy](../../config/README.md).
- **Môi trường:** Python `3.12.3` (`.local/phase01-backend`, `.local/phase01-simulator`), Node `v22.23.5`, npm `10.9.9`, `OPENAI_API_KEY=""`. PostgreSQL CI & Live LLM: `NOT RUN` (không có Postgres/Docker hoặc API key).
- **Parity G0/G1:** Normalized `hybrid_9port` SHA-256 = `c59e194be2828d3b907531c6f18755dc424fb0ce72ac1b7e7a7388279d87bd9d` (khớp G0 `s9`); Normalized 4-port fixture SHA-256 = `47a83f680ebb0dd55e030282db587501c208d7eea2fa4d185a01b7ec030a3516` (khớp G0 `canonical`).
- **Kiểm định Backend, Eval & Simulator (sau G1-R2A):** Backend product suite (`tests/`, `73` files / `25,011` dòng): **`1090 passed, 0 skipped in 208.56s`** (so với `82` files / `26,797` dòng, `1146 passed, 8 skipped in 290.35s` trước tinh gọn — giảm `81.79s`); Eval & refactor tools (`eval/tests/`, `3` files / `519` dòng): **`26 passed in 57.05s`**; Simulator isolation: **`180 passed in 9.03s`**; `ruff check`/`ruff format --check src/ tests/ eval/tests/` (`270 files already formatted`), `export_openapi.py --check`, `check_docs.py` (`50 md files, 131 links`), `dependencies.py check` PASS.
- **S9 Benchmark & Evals:** S9 Benchmark (`hybrid_9port`, seed 42, B0/M3a) `4/4` runs cùng `workload_sha256: 1c654803b1f7bf1c...`, `0` hard violations; 4 script eval lịch sử (`ai1_g4` `40/40` blind NL offline & `B2 22/25`, `ai4_g3` `8/8`, `what_if` `4/4`, `why` `31/31`) đều khoá provenance explicit 4-port `CP-01` (`47a83f68...`).
- **Frontend (`frontend/`):** `npm run typecheck && npm test && npm run lint && npm run build` PASS (`tsc --noEmit` 0 errors, `25 files / 103 tests passed`, `eslint` 0 errors, `next build` 18/18 routes).

**Product Finalization G0 (02/12)** — [Snapshot StationConfig trước/sau](g0-station-snapshots.json) lưu cấu hình canonical và S9 đã giải đầy đủ. Cả hai hash khớp Phase 0.1. Benchmark strict seed 42 trên hai kịch bản hybrid × B0/M3a khớp toàn bộ đầu ra tất định. Nhật ký và kết quả benchmark chạy tạm ở `/tmp/chargepilot-g0.f1o3Vo/`. Hai dependency profile, 78 test tập trung, 180 test simulator theo CI, 8 test baseline/dependency, Ruff, kiểm tài liệu và OpenAPI đạt. Backend đầy đủ đạt 1.102 trước và 1.108 sau, cùng 8 ca forecast bỏ qua có sẵn. Hai bản xuất có Git metadata, SQLite tạm và uvloop của Phase 0.1. Bằng chứng benchmark đóng băng khớp nguyên byte. Smoke EV2Gym toàn môi trường ngoài CI thiếu PyYAML ở cả trước và sau.

**Hotfix V2 Final Patch — AI-1 G3 Clause-Scoped Negation + Option-Selection Follow-up (01/12, Antigravity, `4ef8370` + working tree Hotfix V2).** Chi tiết đầy đủ: [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md).
- **Môi trường:** Python `3.12.3` (`/home/lehieu/Projects/P-019/.simulator/bin/python`), SQLite `3.45.1`, SciPy `1.18.1` (HiGHS `1.12.0`), NumPy `2.4.6`, EV2Gym `2.0.0`, Pydantic `2.14.3`, SQLAlchemy `2.1.9`, FastAPI `0.163.2`, pytest `9.2.0`, `OPENAI_API_KEY=""`.
- **RED → GREEN:** vòng 1 (deadline/SOC) RED `14 failed, 10 passed` + integration `"Tôi không muốn phải giảm xuống 50%"` trả sai `option_verified` → GREEN `56 passed`; vòng 2 (finding P1 option-selection từ review V3 của Tech Lead) RED `10 failed, 2 passed` (`approve_existing_option`/`option_selected` sai cho 4 câu Tech Lead + biến thể ID/ordinal) → **Gate 1 PASS (`67 passed in 16.85s`)**.
- **Gate 2 (AI-1 regression):** `pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py -q -rs` → **PASS (`137 passed in 94.40s`)**.
- **Gate 3 (G4 full harness):** `eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_final_hotfix` → **PASS**: `48/48` ablation runs (`0` dropped), blind NL holdout `40/40 (100.0%)` offline / `NOT_RUN` live LLM (SHA-256 giữ nguyên `ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`), conflict resolved B0/B1/B1+/B2 `0/9, 2/9, 6/9, 6/9`, Original SLA `16/25` cả 4 arm, Effective SLA `16/25, 18/25, 22/25, 22/25`, safety/peer regression/privacy `0 / 0 / 0`.
- **Gate 4 (Final system regression):** `pytest tests src/simulator/tests -q -rs` → **PASS (`1268 passed, 8 skipped in 224.16s`)**; `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (`266 files already formatted`); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS. Live LLM, PostgreSQL CI/staging và GitHub Actions CI: `NOT_RUN` cục bộ; FE không bị ảnh hưởng (0 thay đổi API/FE/OpenAPI).

**AI-1 Gate D / G4 — Evaluation, Benchmark & Ablation (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2/G3 + G4).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`, `16` vCPU WSL2 Linux; SQLite cô lập migrate sạch tới Alembic `0005` (máy P-019 không cài PostgreSQL/Docker cục bộ; PostgreSQL 16.2 đã đạt `81/81` ở Gate C và G4 không thay đổi migration/runtime; không có live `OPENAI_API_KEY`/mạng ngoài → Live LLM = **NOT_RUN**).
- **Chạy harness G4 đầy đủ:** `.simulator/bin/python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_latest` → **EXIT 0** (`eval/results/ai1/g4_latest/g4_summary.json`, gitignored): 48/48 lượt ablation (0 dropped, 0 safety/peer/privacy violations), blind NL holdout `40/40 (100,0%)` offline / `NOT_RUN` live LLM, Demo 1 & Demo 2 PASS, latency & live-loop overhead đầy đủ; báo cáo khoa học tại `docs/ai1/AI1_G4_EVALUATION_REPORT.md`.
- **Automated G4 tests:** `.simulator/bin/python -m pytest tests/test_services/test_ai1_g4_evaluation.py -v -rs` → **7/7 PASS trong 33,04 s**.
- **Full Python suite (1 lần chạy duy nhất trên clean export `/tmp/p019-g4-clean`, loại trừ `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.139 passed, 8 skipped (forecast hoãn), 0 failed trong 238,00 s** (1.132 ca từ Gate C + 7 ca mới G4).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/ eval/ai1/` PASS; `ruff format --check src/ tests/ eval/ai1/` PASS (267 file); `scripts/export_openapi.py --check` PASS; `eval/run_agent_eval.py --offline` PASS (55/55); `scripts/check_docs.py` kiểm chứng sau cập nhật `HANDOFF.md`.
- **Frontend (`cd frontend`):** `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **75/75 (19 tệp, 9,05 s)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** `0` byte thay đổi trên `src/**`, `frontend/**`, `prompts/**`, `migrations/**`, và `config/negotiation.yaml` (`auto_trigger_enabled: false`) so với bản Gate C đã PASS.

**AI-1 Gate C / G3 Remediation V2 — C01a/C02a/C03a (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2/G3 V2).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`; SQLite tạm cục bộ (máy P-019 không cài PostgreSQL/Docker; không có live `OPENAI_API_KEY` trong sandbox → live LLM smoke: **Not run**).
- **RED → GREEN C01a/C02a/C03a:**
  - RED trước sửa: `.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "test_c01a or test_c02a or test_c03a" -v` → **4 failed, 16 deselected** (`3,32 s` — tái hiện đủ `OPTION_SELECTED` sai hạn, `OPTION_VERIFIED` do làm yếu `desired`, `OPTION_VERIFIED` cho `"Pin hiện tại 50%, tình hình thế nào?"`, và rơi ngày `2026-12-01` thay vì `2026-12-05`).
  - GREEN sau sửa: `.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -v` → **20/20 PASS** (`12,95 s`, gồm toàn bộ C01/C02/C03 + C01a/C02a/C03a cả nhánh offline và injected LLM + 25/25 ca bộ hồi quy parser offline `eval/datasets/negotiation_nl_holdout.jsonl`).
- **Full Python suite (1 lần chạy duy nhất trên clean export, loại trừ `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.132 passed, 8 skipped (forecast hoãn), 0 failed trong 197,28 s** (864 backend/AI-4/43 architecture + 180 simulator + 22 G0/G1 + 46 G2/B01–B04/B01a/B01b + 20 G3/C01–C03a).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (264 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS; `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **75/75 (19 tệp, 6,18 s)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** chỉ sửa 1 file production (`src/services/copilot/negotiation_nl.py`) + 1 file test (`tests/test_services/test_ai1_g3_negotiation_nl.py`) + `HANDOFF.md`; `0` thay đổi trên `negotiation_lifecycle.py`, Frontend, OpenAPI, `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/agents/**`, AI-4; `auto_trigger_enabled: false`.

**AI-1 Gate C / G3 Remediation C01–C03 (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2/B01–B04/B01a/B01b/G3 + C01–C03).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`; SQLite tạm cục bộ (không có PostgreSQL server/Docker trên máy P-019; không có live `OPENAI_API_KEY` trong sandbox → live LLM smoke: **Not run**).
- **RED → GREEN C01–C03:**
  - Backend RED trước sửa: `.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "test_c0" -v` → **5 failed, 2 passed** (tái hiện đúng C01 trả `OPTION_VERIFIED` cho lời từ chối + 50% bịa, C02 chọn nhầm phương án/ép quyền `True`, và C03 ném `ValueError: day is out of range for month`).
  - Frontend RED trước sửa: `npx vitest run src/test/negotiation-card.test.tsx` → **3 failed, 5 passed** (tái hiện đúng C02 giữ chọn sẵn sau `clarification_needed`, C03 bỏ qua ngày `2026-02-30` / cộng +24h và tự khoá vì lệch đồng hồ trình duyệt).
  - Sau sửa: backend `tests/test_services/test_ai1_g3_negotiation_nl.py` **16/16 PASS** (`11,30 s`, gồm toàn bộ C01/C02/C03 + 25/25 ca bộ hồi quy offline `eval/datasets/negotiation_nl_holdout.jsonl` — ghi nhận trung thực là bộ hồi quy parser tất định offline, chưa đo thực tế trên live LLM); frontend `negotiation-card.test.tsx` **9/9 PASS**.
- **Full Python suite (1 lần chạy duy nhất trên clean export, loại trừ `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.128 passed, 8 skipped (forecast hoãn), 0 failed trong 187,30 s** (864 backend/AI-4/43 architecture + 180 simulator + 22 G0/G1 + 46 G2/B01–B04/B01a/B01b + 16 G3/C01–C03).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (264 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS; `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run gen:api` đồng bộ `ResidentProposal.server_now`, `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **75/75 (19 tệp, 5,48 s)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** `0` thay đổi trên `src/services/copilot/negotiation_lifecycle.py` (G2/B01b giữ nguyên từ bản đã PASS), `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/agents/**`, và các module AI-4 đã nghiệm thu; `config/negotiation.yaml` giữ `auto_trigger_enabled: false`.

**AI-1 Gate B B01b + Gate C / G3 (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2/B01–B04/B01a/B01b/G3).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, git hash `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`; SQLite tạm cục bộ (không có PostgreSQL server/Docker trên máy P-019; không có live `OPENAI_API_KEY` trong sandbox → live LLM smoke: **Not run**).
- **RED → GREEN B01b:** tái hiện RED trước khi sửa (`3 failed, 39 deselected` trong `3,69 s` — dùng `charging_service.change` thật cho cả in-process reconnect & DB-hydrated restart khi FR8 trùng chính xác cam kết AI-1, cộng ca mâu thuẫn `APPROVED` + revision `applied`); sau sửa **16/16 ca B01/B01a/B01b PASS** trong `15,11 s`.
- **Gate C / G3 & Holdout NL:** `tests/test_services/test_ai1_g3_negotiation_nl.py` **9/9 PASS** (`5,87 s`; và **25/25 PASS** khi chạy nối tiếp sau `test_agent_modes.py` + `test_llm_cascade.py`). Holdout NL độc lập `eval/datasets/negotiation_nl_holdout.jsonl`: **25/25 (100,0%)** trên parser tất định offline + bộ lọc injection/actuation/peer-snoop (bắt lỗi thật regex `"tối"` trong `"tối thiểu"` khiến `07:40` biến thành `19:40` và đã vá bằng negative lookahead).
- **Full Python suite (1 lần chạy sạch duy nhất trên clean export, loại trừ `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.121 passed, 8 skipped (forecast hoãn), 0 failed trong 187,99 s** (864 backend/AI-4/43 architecture + 180 simulator + 22 AI-1 G0/G1 + 46 G2/B01–B04/B01a/B01b + 9 G3).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (264 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS; `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run gen:api` đồng bộ OpenAPI mới, `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **70/70 (19 tệp, 5,70 s — gồm 4 ca mới `negotiation-card.test.tsx`)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** `0` thay đổi trên `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/agents/**`, `src/services/copilot/{snapshot,recommendation,why,integration}.py` (và các file AI-4 shared giữ nguyên từ G0/G1 đã nghiệm thu); `config/negotiation.yaml` giữ `auto_trigger_enabled: false`.

**AI-1 Gate B / G2 Remediation B01a (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2 + B01–B04 + B01a).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, git hash `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`; SQLite tạm cục bộ (không có PostgreSQL server/Docker cục bộ; Tech Lead đã xác nhận 51/51 G2 + migration `0005` trên PostgreSQL 16.2 ở lượt trước).
- **RED → GREEN B01a:** tái hiện RED trước khi sửa (`4 failed, 2 passed` trong 7,82 s — tái hiện chính xác `ValueError: Revised departure must follow current time and arrival` tại phút `200`, `201` và ca `DEPARTED`, cùng lỗi `CANCELLED` chưa rút xe); sau sửa **7/7 ca B01a PASS** trong `8,37 s` (pre-commit outage + tiến đồng hồ 10m/200m/201m có peer đồng thời, AC `DEPARTED` 220m, DC attained early unplug `DEPARTED`, committed ACK-loss + outage qua deadline mới 220m, FR8 cancel & FR8 change bảo toàn quyết định mới).
- **Full Python suite (1 lần chạy duy nhất trên clean export, loại trừ `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.109 passed, 8 skipped (forecast hoãn), 0 failed trong 181,67 s** (864 backend/AI-4/43 architecture + 180 simulator + 22 AI-1 G0/G1 + 43 G2/B01–B04/B01a: 39 ca `test_ai1_g2_lifecycle.py`, 3 ca `test_migrations.py`, 1 ca `test_repository.py`).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (262 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS (50 md, 131 link); `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **66/66 (18 tệp, 5,92 s)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** chỉ sửa 2 file mã/test (`src/services/copilot/negotiation_lifecycle.py`, `tests/test_services/test_ai1_g2_lifecycle.py`) + `HANDOFF.md`; `0` thay đổi trên `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/simulator/hybrid_station.py` (so với V1), `src/llm_chat/**`, `src/agents/**`, AI-4.

**AI-1 Gate B / G2 Remediation B01–B04 (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2 + B01–B04).**
- **Provenance môi trường:** Python `3.12.3`, `scipy 1.18.1` (bundled **HiGHS 1.12.0**, git hash `4f96ee8`), `numpy 2.4.6`, `ev2gym 2.0.0`, `SQLAlchemy 2.1.9`, `alembic 1.20.1`, `pydantic 2.14.3`; SQLite tạm (không có PostgreSQL server/Docker cục bộ trên máy này).
- **RED → GREEN B01–B04:** 10 probe RED ban đầu đều FAIL trước khi sửa (`10 failed, 20 deselected` trong 8,64 s); sau sửa + bổ sung 2 ca (pre-commit outage + concurrent lock-order) tổng **12/12 ca B01–B04 PASS** cùng 20 ca G2 và 22 ca G0/G1.
- **Full Python suite trên clean export (`git archive HEAD` + toàn bộ diff/untracked hợp lệ, không gồm `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.102 passed, 8 skipped (forecast hoãn), 0 failed trong 169,27 s** (một lần chạy sạch duy nhất, không cộng dồn tập con). Gồm 864 ca backend hiện hữu (AI-4, 43 kiến trúc, OpenAPI, migration, repository, LLM cascade), 180 simulator standalone, 22 AI-1 G0/G1 và **36 ca mới cho G2 + B01–B04** (32 ca `tests/test_services/test_ai1_g2_lifecycle.py`, 3 ca `tests/test_db/test_migrations.py`, 1 ca `tests/test_services/test_repository.py`).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (262 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS (50 md, 131 link); `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run gen:api` đồng bộ từ OpenAPI mới, `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **66/66 (18 tệp, 5,34 s)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** `git diff --name-only -- src/optimizer src/guard src/simulator/core src/llm_chat src/agents src/services/copilot/snapshot.py` rỗng (0 thay đổi); các file AI-4 shared giữ nguyên từ G0/G1 đã nghiệm thu.

**AI-1 Gate B / G2 + R01–R04 (30/11, Antigravity, `8e62f8e` + working tree G0/G1/G2).**
- **R01 baseline reconciliation:** `tests/test_services/test_counterfactual_foundation.py::test_known_at_t_manifest_excludes_hidden_future_arrivals_and_unannounced_limit_events` chạy trên cả `git archive 8e62f8e` (0,51 s) và working HEAD (0,45 s) trong cùng `.simulator` venv (`scipy 1.18.1`, `ev2gym 2.0.0`) đều **PASS** (`dc-now=18.33625 kWh`, `dc-res-known=2.77875 kWh`, tổng `21.115 kWh`, khớp tổng `21.115 + 0.0` ở mirror review — nguyên nhân là degenerate LP tie-breaking phụ thuộc phiên bản HiGHS trên fixture AI-4 có sẵn, không phải regression AI-1). `.env.example` có mặt ở gốc P-019 và `scripts/check_docs.py` **PASS** (50 file md, 131 link).
- **Full Python suite trên clean export (`git archive HEAD` + toàn bộ diff/file mới, không gồm `src/simulator/claude_rd/`):** `.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` → **1.090 passed, 8 skipped (forecast hoãn), 0 failed trong 148,97 s**. Gồm 864 ca backend hiện hữu (AI-4, kiến trúc 43 ca, OpenAPI, migration, repository, LLM cascade), 180 simulator standalone, 22 AI-1 G0/G1 và **24 ca mới cho G2/R02–R04** (20 ca `tests/test_services/test_ai1_g2_lifecycle.py` gồm E2E trên cả `B0`, `M3a`, `M3b` + restart hydration + rollback/crash recovery + 9 concurrent coalescing + 10 competing backpressure + R02 attained DC & faulted-queued-to-finished + REST API E2E; 3 ca DB/migration `0005` trong `tests/test_db/test_migrations.py`; 1 ca `tests/test_services/test_repository.py`).
- **Lint / Format / OpenAPI / Docs / Offline Eval:** `ruff check src/ tests/` PASS; `ruff format --check src/ tests/` PASS (262 file); `scripts/export_openapi.py --check` PASS; `scripts/check_docs.py` PASS (50 md, 131 link); `eval/run_agent_eval.py --offline` PASS (55/55).
- **Frontend (`cd frontend`):** `npm run gen:api` đồng bộ từ OpenAPI mới, `npm run lint` PASS, `npm run typecheck` PASS, `npm test` **66/66 (18 tệp)** PASS, `npm run build` (Next.js 16.4.6 Turbopack, 17/17 route) PASS.
- **Ranh giới bảo toàn:** `git diff --name-only -- src/optimizer src/guard src/simulator/core src/llm_chat src/agents` rỗng (0 thay đổi).

**AI-1 Gate 0A (29/11, Codex, `8e62f8e`).** `python -m pytest tests -q -rs` ngoài sandbox trên bản `git archive HEAD` đạt 864 và bỏ qua 8 ca forecast. Trong P-019, 180 ca simulator đạt, Alembic head là `0004` và OpenAPI khớp. Test kiến trúc trong workspace quét cả thư mục nghiên cứu được Git bỏ qua `src/simulator/claude_rd/`. Kiến trúc, migration và OpenAPI đạt 60 ca trên bản xuất sạch. Asyncio trong sandbox không đánh thức event loop từ worker thread, đã tái hiện với một hàm worker trả 42 sau 100 ms.

**AI-1 Gate A (29/11, Codex, `8e62f8e` + working tree).** Năm ca F01–F05 chạy RED trước khi viết logic và đều đạt trong bản cuối. `python -m pytest tests src/simulator/tests -q -rs` trên bản xuất sạch kèm diff đã đối chiếu byte cho kết quả **1.066 đạt, 8 forecast skip trong 125,34 s**. Gồm 864 ca backend hiện hữu (có AI-4, kiến trúc, migration và OpenAPI), 180 simulator và 22 AI-1. Ruff lint/format, OpenAPI snapshot, docs check, TypeScript và 66 test frontend đạt. Lần tích hợp trước có 1 ca phản đề xuất fail. Probe xác nhận mức 74% hụt hạn trên fixture đó, mức 73% đạt. Tiêu chí SLA giữ nguyên.

Fixture B0 với hai xe và cửa sổ 260 phút phát hiện xe AC thiếu 0,1447 kWh ở hạn hiệu lực. Một baseline và ba lượt ứng viên tìm được phương án giữ 80% với thêm 15 phút. Xe DC đạt SLA ở cả hai nhánh, không tăng thiếu hụt và không có vi phạm trần cứng trên phương án đã xác minh. Digest live trước và sau khớp. Ca đối chứng loại phương án làm xe chờ trễ và ca 30 phút loại toàn bộ ứng viên bằng cận trên năng lượng. Một lượt probe của fixture hai xe mất khoảng 535 ms, chưa đo phân phối độ trễ.

**G6B final remediation (27/11, Codex, `64c85f1` + candidate cuối).** Full backend 864 đạt và 8 forecast skip. Các tập con gồm B1/B2 3, focused G6B 23, G2–G5 + G6A 167, legacy F1/HITL 97, architecture 43. Simulator 180. Ruff lint/format, docs với `.env.example` gốc, OpenAPI, offline F1, 66 Vitest, ESLint, TypeScript, generated schema parity, Webpack/Turbopack và hai Chromium smoke đều đạt. Bằng chứng cuối (lưu local, không kèm PR)

**G6B targeted remediation vòng 3 (V3) trên `64c85f1`, Carbon, 26/11.** Cổng xuất sạch đạt `11/11` backend (`861` backend + `8` forecast skips — gồm các tập con `23` focused G6B, `167` hồi quy G2–G5+G6A, `97` legacy/HITL, `43` architecture; cùng `180` standalone, Ruff lint/format, docs, OpenAPI, offline F1 `55/55`), `7/7` frontend (`66` Vitest / 18 tệp, ESLint, TypeScript, `gen:api` parity, Webpack & Turbopack build) và `2/2` Chromium headless smoke (`two-roles` và `--ranked` M3b `94 kW` `partial`). `0 byte diff` trên Unified Core và G2–G5 engines; `0 byte diff` trên `frontend/**` và `prompts/**` so với V2. Bundle G6B (lưu local, không kèm PR)

**Merged develop `0f877f1`, Codex, 26/11.** Focused 399 pass, backend 808 pass + 8 forecast skips, standalone 180,
frontend 59, Golden 38/38 và frozen backend 100/100. **Patch G5** qua 24 focused, 180 regression G2/G3/G4/G6A,
832 backend + 8 forecast skips, standalone 180 và mọi cổng trong runner. **Sau remediation** đạt 30 G5, 137 hồi quy G2/G3/G4/G6A, 43 architecture, 838 backend + 8 forecast skips và standalone 180. Evidence G5 (lưu local, không kèm PR)

| Kiểm | Kết quả | Khi / ai | Commit code | Hiệu lực |
|---|---|---|---|---|
| `pytest tests -q` | 604 đạt, 8 bỏ qua (dự báo hoãn), 0 lỗi | 2026-11-24, Claude (Implementation) | `ce23136` | còn hiệu lực nếu `src/`, `tests/` chưa đổi |
| `pytest src/simulator/tests -q` | 180 đạt | như trên | `ce23136` | như trên |
| `npx vitest run` (frontend) | 30 đạt | như trên | `ce23136` | như trên |
| `scripts/check_docs.py` | PASS (chỉ quét `docs/guide/`) | như trên, sau khi sửa tài liệu | — | phải chạy lại sau mỗi lần sửa tài liệu |
| Tự kiểm G1 / G2 trên tài liệu Phase 1 | mọi test / đường dẫn được dẫn tồn tại, trừ các mục cố ý ghi "không tồn tại" | như trên (script tạm, không lưu vào repo) | — | phải chạy lại sau khi sửa |
| CI (`gh run list`) | `develop` @ `68692ee` thất bại (job frontend, 22/11); `feature/unified-core` chưa chạy CI | đọc 24/11 | — | thay đổi khi CI chạy lại |
| Benchmark baseline | 100 run, 0 vi phạm áp dụng **cho tải đã chạy**; đúng hạn TB 29–32% / policy — **chỉ là regression**: 40/160 sự cố bị bỏ, 60/100 run kịch bản legacy, tải vượt năng lực ⇒ không đo được MT1 / MT4 sự cố / chọn policy | LỊCH SỬ, tạo 24/11 | `a9def2f` | baseline đóng băng |
| Tái tính baseline + workload (Remediation) | Khớp Codex F1–F3; thêm: `connector_failure` trùng KPI `peak_evening` 20/20; `hybrid_evening` seed 1 AC 676 kWh > 528 kWh; VND / kWh M3b 2 328 < M3a 2 389 | 2026-11-25, Claude (Implementation, **không độc lập**) | `ce23136` | `REMEDIATION_PHASE1.md` §2 |
| G1 / G2 tự kiểm sau Remediation (script tạm) | Mọi tên test / đường dẫn trong registry, sơ đồ, ADR README, báo cáo Remediation tồn tại, trừ mục cố ý "không tồn tại" (4 test cũ §3.3, `scripts/check_registry.py` đề xuất, `src/simulator/base.py`) | 2026-11-25, Claude | `ce23136` | chạy lại sau mỗi lần sửa |
| `scripts/check_docs.py` sau Remediation | PASS (50 file md, 131 link) | 2026-11-25, Claude | — | như trên |
| P1-12e: G1 / G2, check_docs, `git diff --check` | G1 17 tên / G2 109 đường dẫn: chỉ thiếu mục cố ý "không tồn tại"; check_docs PASS; không lỗi khoảng trắng | 2026-11-25, Claude (không độc lập) | `ce23136` | `REMEDIATION_PHASE1.md` §8 |
| P1-12e: Mermaid | **Render CHƯA KIỂM CHỨNG** — không có renderer (`mmdc`, gói `mermaid` FE / global / npx cache, Python). Lint cú pháp thủ công 3 `sequenceDiagram`: đạt; 2 `flowchart` không lint | 2026-11-25, Claude | — | **Đã thay** bởi render 5/5 của Codex (`REREVIEW` §T3) |
| P1-12e: snapshot SHA-256 sau sửa | `docs/FEATURE_REGISTRY.md` `a4f57f5fb7eecc49d60e2a3f090fa8020ceb205da6890ab0efe0094f344c3bc4` · `docs/architecture_diagram.md` `2a88672d1cbe765b3945a45ed861e2c2e0d3884b3465cfd9ad33ef2f746639db` · `docs/adr/README.md` `585596a7d5d2657c4688a26db9ad69d144e10a6d8519a93ab0891ea27d390df4` (không đổi so với snapshot Codex) · `docs/handoff/REMEDIATION_PHASE1.md` `9278931edd90c6e30222ddb33eb4fb30ca8da64ed37bcd3a6243e36055362f0b`. HANDOFF không tự chứa hash | 2026-11-25, Claude | `ce23136` | so lại bằng `sha256sum` trước Re-review |

Các dòng trên do Implementation Agent tự chạy; kiểm độc lập ở `REVIEW_PHASE1_RESULT.md`, `REREVIEW_PHASE1_RESULT.md` (§T1–T3: snapshot khớp, 5/5 Mermaid render, 3 targeted tests).

### 1.5 Quyết định

**03/12 — Quyết định sản phẩm G5 v3.** Demo Showcase và Normal Operation phát triển trên các nhánh riêng. `feature/demo-showcase` phục vụ Interactive Showcase. G6 tiếp tục ở trạng thái chờ nghiệm thu G5 v3.

**Đã được Human Supervisor duyệt (2026-11-24, trong hội thoại Claude Code):**
- Áp dụng HACP cho dự án và rút gọn quy tắc giao tiếp trong `~/.claude/CLAUDE.md` cá nhân.
- Giai đoạn 1 governance với các điều kiện ở §1.2.
- Cơ chế chuyển giao giữa Agent + cập nhật `CLAUDE.md` phần tiếp nhận công việc.
- Tạo `AGENTS.md` ở gốc (chỉ trỏ về `CLAUDE.md`, file này, quy tắc governance; không chép nội dung).
- **Chưa commit** tài liệu Phase 1 cho tới khi có kết quả review độc lập; handoff dựa trên workspace chung, commit
  không phải điều kiện handoff. Giữ nguyên mọi thay đổi chưa commit.
- Bàn giao review độc lập cho Codex; Implementation Agent dừng.
- **2026-11-25:** Human xác nhận chưa từng giao Remediation, không có workspace / báo cáo Remediation khác; **duyệt chính
  thức Remediation** (chỉ sửa tài liệu; không đổi code / optimizer / simulator / policy / test / API / DB / CI; không
  duyệt ADR, commit, push, merge, deploy; phải đạt HANDOFF_READY cho Codex Re-review).
- (Trước đó, ghi trong ADR-019) hướng Unified Core và Phase 0–1 của refactor (2026-11-23).

**Sổ quyết định Human 2026-11-25** (chỉ thị trong phiên Claude Code; ghi nhận bởi Claude, P1-13). Human chấp nhận
Technical Acceptance PASS (`REREVIEW_PHASE1_RESULT.md` §T0–T5). **Không ADR nào chuyển `Accepted`**; header 19 ADR giữ
`Proposed`. Nhãn: APPROVED · PROVISIONAL (tạm giữ, có điều kiện xét lại) · DEFERRED (hoãn, có điều kiện mở lại).
Danh sách "đang chờ" cũ (24/11) đã được thay bằng bảng này.

| # | Quyết định | Nhãn | Điều kiện xét lại / mở lại | Ghi ở |
|---|---|---|---|---|
| Q1 (ADR-015) | Ưu tiên AI-4 WHY | APPROVED | — | ADR README, registry §2 F8, §6 |
| Q1 (ADR-015) | AI-1 Negotiation đầy đủ hoãn, không loại khỏi roadmap | DEFERRED | Khi phạm vi và năng lực triển khai được đánh giá | registry §2 F7, §6 |
| Q2 (ADR-010) | Bãi hiện tại = giả định mô phỏng có nhãn, không phải dữ liệu VinFast / Vinhomes | APPROVED | Có thông số thật / đổi topology | ADR README, registry §6 |
| Q3 (ADR-018) | M3a mặc định tạm; B0 / M2b / M3a / M3b version `"1"` giữ nguyên | PROVISIONAL | Sau R-2, R-3 | như trên |
| Q4 (ADR-013 / 014) | Nguyên tắc AI: facts / trace, quyền phía server, không tự đổi cam kết, không apply sandbox khi chưa được phép | APPROVED (nguyên tắc) | Chi tiết kỹ thuật review riêng | như trên |
| D-3 | Offline demo có nhãn ở dev / test; giữ cấm `mock` production | APPROVED | Offline tại production cần duyệt riêng | registry §6 |
| D-4 | Hướng chuẩn hoá workload feasibility, request fulfillment, accepted booking on-time rate, admission rate; báo mẫu số, điều kiện khả thi, mẫu số = 0 | APPROVED (hướng) · PROVISIONAL (định nghĩa chính xác) | Review trong R-2 | registry §6 |
| D-5 | Đổi mã định danh source / test | DEFERRED | Human lên lịch task riêng; tới đó dùng registry §1.1 | registry §1.1, §6 |
| D-6 | Consent tạm ở backend; không đổi frozen policies | PROVISIONAL | Sau R-4 | ADR README, registry §4, §6 |
| C-3 | Sửa nhãn forecast trong tài liệu | APPROVED — đã làm (`CLAUDE.md` ×2, `ARCHITECTURE.md` ×1 → "F12 (= F6 cũ)") | — | registry §6 |
| G-auto | Agent Command Protocol, Shared Skill Pack, Skill Observability, Automated Governance vào **kế hoạch Phase 2** | APPROVED (kế hoạch) · DEFERRED (implementation) | Human duyệt implementation Phase 2 | registry §6 |
| R-1…R-6 | Giữ backlog, chưa giao thực thi. Ưu tiên P0: R-1, R-2, R-6 · P1: R-3, R-4 · P2: R-5 | DEFERRED | Từng task: registry §6.1 (vai trò theo dõi, phụ thuộc, điều kiện giao) | registry §6.1; tiêu chí `REMEDIATION_PHASE1.md` §5.1 |
| C-1 | Commit tài liệu Phase 1 | **Chưa cho phép** | Chỉ thị riêng | — |
| P1-14 | Đóng Phase 1 chính thức | **Chưa cho phép** ở lượt 25/11 | Chỉ thị riêng (§1.13) | — |

**Chờ Human (mới, từ X-01, 25/11):** H-1 cho phép đưa sửa lõi an toàn của `feature/ai-4` (G1) vào `unified-core` sau review độc lập · H-2 phạm vi AI-4 có gồm WHAT-IF / HOW-TO không (ADR-015 hoãn HOW-TO; Q1 chỉ duyệt WHY) · H-3 `feature/be-fe-integration` port lại trên `unified-core` (khuyến nghị) hay merge · H-5 cho phép cập nhật registry F5 / F8 / FR19 / FR20 theo audit. (H-4 = C-1.) Brief: `CROSS_BRANCH_ALIGNMENT_AUDIT.md` §7.

**Chờ Human (mới, từ D-01 / D-02, 25/11):** HD-1…HD-7 (tinh gọn tài liệu) và HD-8…HD-14 (phân trách nhiệm, nghĩa "Tech Lead", cấm tự merge thay đổi lõi, owner deliverable, owner lõi an toàn, duyệt PRD v0.4, việc hiện tại của HaiVuu). Brief: `DOCUMENTATION_RATIONALIZATION_AUDIT.md` Phần I §8, Phần II §II.11. Mọi ô "Đề xuất" trong ma trận II.5 **không có hiệu lực** tới khi Human duyệt.
**D-03 (25/11):** phương án cho HD-8…HD-14 + HD-8a (giảm tải LufkyMama), exception sửa lõi đóng băng cho W-S02 / W-S03, ưu tiên demo 26/11 — `DOCUMENTATION_RATIONALIZATION_AUDIT.md` §III.9. Việc trước mắt W-* (§III.5) **chưa giao**.

**Uỷ quyền Tech Lead (chưa thực hiện):** ADR nhóm B, đánh dấu Superseded ADR-011 (một phần) / ADR-016.

### 1.6 Giả định chưa xác minh

- Tài liệu Phase 1 đã qua review độc lập (P1-12, P1-12c: Technical Acceptance PASS). **Riêng sổ quyết định P1-13
  (25/11)** do Implementation Agent ghi, chưa có reviewer đối chiếu với chỉ thị Human (khuyến nghị, không chặn — §1.13).
- Audit backend ↔ simulator (P1-12a) là tự audit, chưa review độc lập; U1–U3 chưa tái hiện.
- Mermaid: Codex render 5/5 (Mermaid CLI 12.2.0, Chrome headless cục bộ); chưa kiểm trên mọi renderer / GitHub.
- Test chạy trên Windows, SQLite tạm, LLM giả lập; chưa chạy với Postgres thật, LLM thật, bản deploy.
- Kịch bản benchmark có phải "khả thi" theo MT1 không (registry I-1, task R-2). I-2 đã đóng (F14 có mô phỏng).
- Mục "Việc tiếp theo" 22/11 ở phần lịch sử bên dưới chưa đối chiếu lại.

### 1.7 Rủi ro và blocker

**G6-C.2 v2:** R1–R2 đã đóng. `docker build`/`docker run` thật chờ G6-C.4; **Battle provenance trong Docker** (`trace_revision()` gọi `git rev-parse HEAD` → 503 khi không có `.git`) và thiết kế public Showcase deployment tiếp tục là quyết định triển khai trì hoãn. Trên clean mirror `debd8ab`, `scripts/check_docs.py --product` báo **40 findings trên 8 tài liệu** (cao hơn mức 26/5 cục bộ do tồn dư `__pycache__`/tệp bị `.gitignore` cục bộ); Hydrogen cần chạy kiểm tra trên clean checkout trong G6-C.3 trước khi bật `--all` ở CI.

**G6-C.1:** Kiểm tĩnh chỉ ra mismatch giữa Docker context và frozen benchmark. Chờ kiểm trong image ở gate triển khai nếu được duyệt.

| Rủi ro / blocker | Ảnh hưởng | Xử lý đề xuất |
|---|---|---|
| Tài liệu Phase 1 chưa commit (C-1 chưa cho phép, 25/11) | Mất nếu có lệnh reset / clean / checkout / stash trên workspace chung | Cấm các lệnh đó (§0, `AGENTS.md`, `CLAUDE.md`); mọi agent kiểm `git status` + `git diff --stat` trước khi làm |
| CI đỏ trên `develop`, nhánh refactor chưa chạy CI | Không có kiểm tra tự động trên server | Ngoài phạm vi Phase 1; báo Human |
| Sprint kết thúc 26/11, AI-1 / AI-4 chưa có code | Demo thiếu tính năng AI chính | Q1 đã quyết: ưu tiên AI-4 WHY, AI-1 DEFERRED; AI-4 vẫn chưa có code (chưa giao) |
| Nhiều worktree cũ (`.claude/worktrees/*`, `<external-worktree-dir>/*`) | Agent dễ sửa nhầm chỗ | Không xoá; luôn làm ở `<repo-root>` trừ khi §1.9 ghi khác |
| Ghi chú cũ của Agent (memory) nói "không push origin" trong khi nhánh đã có trên origin | Agent sau có thể làm sai về push | Không push khi chưa có duyệt rõ ràng |
| Baseline benchmark có thể bị trình bày như nghiệm thu (đúng hạn, an toàn sự cố, policy rẻ nhất) | Quyết định sai về policy / phạm vi an toàn | Registry §3.1 đã ghi "chỉ regression"; R-1…R-3 trong backlog DEFERRED (registry §6.1) |
| Consent backend (B1) làm backend có thể khác simulator R&D | Khẳng định "backend = simulator" quá mức | Ghi ở registry §4; D-6 PROVISIONAL (backend), xét lại sau R-4; không sửa code |

### 1.8 Trạng thái Git

**G6-C.2 v2 (03/12, Gemini):** `feature/demo-showcase` tại `bc1bae1`, 84 tracked thay đổi/xoá kế thừa + delta G6-C.2 v1/v2, 11 mục untracked gộp. Delta bổ sung của riêng G6-C.2 v2 chỉ gồm đúng 5 tệp: `eval/run_eval.py`, `eval/tests/test_eval_scripts.py`, `.github/workflows/ci.yml`, `docs/handoff/PRODUCT_FINALIZATION_G6C2_REPORT.md`, `docs/handoff/HANDOFF.md`. 0 byte thay đổi thêm tại `src/**`, `frontend/**`, `config/**`, `migrations/**`, `tests/**`, `requirements.txt`, `eval/evidence/**`, `eval/results/report.md`. Không commit/push/merge.

**G6-C.2 v1 (03/12, Gemini):** `feature/demo-showcase` tại `bc1bae1`, 83 tracked thay đổi/xoá kế thừa + delta G6-C.2, 11 mục untracked gộp. Delta riêng của G6-C.2 so với G6-C.1 (`5e28d0a`): xoá 5 SVG mẫu (`frontend/public/{file,globe,next,vercel,window}.svg`); tạo mới 4 tệp (`src/simulator/viewer/chargepilot-replay.html`, `tests/test_check_docs.py`, `tests/test_docker_packaging.py`, `docs/handoff/PRODUCT_FINALIZATION_G6C2_REPORT.md`); sửa 11 tệp (`.dockerignore`, `Dockerfile`, `.github/workflows/ci.yml`, `Makefile`, `scripts/setup.sh`, `scripts/check_docs.py`, `src/simulator/run.py`, `src/simulator/README.md`, `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md`, `eval/tests/test_eval_scripts.py`, `docs/handoff/HANDOFF.md`). Giữ nguyên 0 byte thay đổi tại `src/{optimizer,guard,db,api,models,llm_chat,services,simulator/core,simulator/hybrid_station.py}`, `migrations/`, `frontend/src/`, `frontend/openapi.json`, `requirements.txt`, và toàn bộ `eval/evidence/` (12/12 G6-B + G5 + frozen baseline khớp SHA-256). Không commit/push/merge.

**G6-C.1:** `feature/demo-showcase` tại `bc1bae1`, 69 tracked thay đổi/xoá kế thừa, 7 mục untracked gộp. Delta C.1 chỉ gồm HANDOFF, báo cáo G6-B, đúng một LF cuối `eval/evidence/g6-b-showcase/comparison.md` và manifest mới `docs/handoff/G6C_CLEANUP_MANIFEST.md`.

**G6-B delta cuối:** `src/services/simulation_service.py`, `src/simulator/hybrid_station.py`, `eval/evidence/g6-b-showcase/`, `PRODUCT_FINALIZATION_G6B_REPORT.md`, `PRODUCT_FINALIZATION_G6_REPORT.md` (link checkpoint) và HANDOFF. Toàn working tree có 69 tracked thay đổi/xoá qua cả G6-A/B và 6 mục untracked gộp. G6-A baseline đã lưu trước delta.

**G6-B lúc tiếp nhận.** `feature/demo-showcase` · `bc1bae14bd1a80bc818d234ee42d9c1a37872129` · `/home/lehieu/Projects/P-019`. Khớp checkpoint G6-A v2: 67 tracked + 4 untracked, G5 JSON khớp SHA-256. Mirror G6-A v2 không có object trong Git local. Quy chiếu snapshot qua checkout G6-A v2 đã bàn giao và kiểm nội dung, không checkout mirror.

**G6-A v2 lúc bàn giao (03/12, Gemini — `bc1bae1` + working tree G6-A v1/v2).** Nhánh `feature/demo-showcase`, HEAD `bc1bae1` (`Complete G5`, sai lệch RECOVERABLE so với `bb8c4a9` đã đối chiếu khi tiếp quản). Bảo toàn toàn bộ 62 tệp tracked + 4 mục untracked của Codex; delta bổ sung của Gemini gồm đúng 9 tệp trong phạm vi R1–R4 và bàn giao (`tests/test_services/test_repository_booking_errors.py`, `eval/ai1/run_g4_eval.py`, `config/README.md`, `README.md`, `.env.example`, `frontend/.env.example`, `scripts/measure_showcase.py`, `docs/handoff/PRODUCT_FINALIZATION_G6_REPORT.md`, `docs/handoff/HANDOFF.md`). Tổng trạng thái working tree: 67 tệp tracked thay đổi/xoá + 4 mục untracked; `0` thay đổi bởi Gemini ở `src/**`, `frontend/src/**`, `migrations/**`, `.github/**`, `requirements.txt`, `eval/evidence/**`; `0` thay đổi toàn đợt G6-A ở `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, frozen baseline. `eval/evidence/g6-a-showcase/g5-baseline.json` giữ nguyên SHA-256 `8feb12b6...`. Không commit/push/merge/deploy.

**G6-A lúc tiếp nhận.** `feature/demo-showcase` tại `bb8c4a9` cùng working tree G5/R13. Toàn bộ bốn tệp delta mirror `599050e` và tám điểm đối chiếu runtime/config/deps/frontend khớp blob. Đã lưu trạng thái Git, diff và SHA-256 của working tree ban đầu.

**G5 v3 Hotfix R13 — `feature/demo-showcase`, HEAD `bb8c4a9` cùng working tree G5 v3.** Bốn tệp trong phạm vi khớp blob của mirror `2edd9f9` khi tiếp nhận. Delta hotfix gồm `ResidentNotificationsView.tsx`, `demo-clock-freeze.test.tsx`, báo cáo G5 và HANDOFF.

**G5 v3 — `feature/demo-showcase`, HEAD `bb8c4a9` + working tree G5 v2/v3.** Checkpoint G5 v1 tại `25e7f15` là sai lệch RECOVERABLE. Kiểm SHA-256 cho thấy cả 20 tệp frontend trong phạm vi khớp mirror `d5dee56` khi tiếp nhận. Báo cáo G5 v3 §D–E ghi phạm vi delta và danh sách tệp của lượt này.

**Product Finalization G5 (03/12, Gemini).** Nhánh `feature/demo-showcase`, local HEAD `25e7f15` + working tree G4/G5 chưa commit (không commit/push/merge/reset). Chỉ thay đổi phía frontend + tài liệu G5/G4/HANDOFF: xoá hoàn toàn `frontend/src/components/demo/`, `frontend/src/lib/demo/`, `frontend/src/components/site-map/`, `RoleShell.tsx`, `LoginForm.tsx`, `resident/layout.tsx`, `operator/layout.tsx`, `ApprovalScreen.tsx` và 5 file test đã retire; chuyển 14 route cũ thành lightweight `redirect("/")`; tạo mới `components/interactive/{InteractiveShowcase,RoleLoginForm,SpotlightTour}.tsx`, `components/station/{StationSceneViewport.tsx,engine/*}`, `components/battle/{BattleModeModal,BattleKpiModal}.tsx`, `components/resident/{ResidentPhonePanel,ResidentBookingForm,ResidentPlanView,ResidentNotificationsView,ResidentProfileView}.tsx`, `components/operator/{OperatorControlPanel,OperatorStationView,OperatorApprovalsView}.tsx`, `lib/interactive/*` và `docs/handoff/PRODUCT_FINALIZATION_G5_REPORT.md`. Xác nhận `0` thay đổi mới ngoài frontend/docs (backend/OpenAPI/config/deps/CI/evidence giữ nguyên so với G4 v2).

**Product Finalization G4 v2 (03/12, Gemini).** Nhánh `feature/demo-showcase`, local HEAD `25e7f15` + working tree G4 v1/v2 chưa commit (không commit/push/merge/reset). Phần G4 v2 chỉ cập nhật 3 tệp frontend production (`DemoWorkspace.tsx`, `BattleModeModal.tsx`, `BattleKpiModal.tsx`), 2 tệp test frontend (`battle-mode-modal.test.tsx`, `demo-page-ui.test.tsx`) và 3 tài liệu handoff (`PRODUCT_FINALIZATION_G4_REPORT.md`, `PRODUCT_FINALIZATION_G3_REPORT.md`, `HANDOFF.md`). Toàn bộ phần backend/API/OpenAPI/config/test backend từ G4 v1 giữ nguyên `0` thay đổi mới; `0` byte trên mọi vùng cấm.

**Product Finalization G4 (03/12, Gemini).** Nhánh `feature/demo-showcase`, local HEAD `25e7f15` (cây sạch trước G4) + working tree G4 chưa commit (không commit/push/merge/reset). Tạo mới: `src/services/battle_service.py`, `frontend/src/lib/demo/battleClient.ts`, `frontend/src/components/demo/BattleModeModal.tsx`, `tests/test_api/test_demo_battle_api.py`, `frontend/src/test/battle-mode-modal.test.tsx`, `docs/handoff/PRODUCT_FINALIZATION_G4_REPORT.md`. Chỉnh sửa: `src/services/demo_trace_service.py`, `src/api/demo.py`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `frontend/src/lib/demo/contract.ts`, `frontend/src/components/demo/BattleKpiModal.tsx`, `frontend/src/components/demo/DemoWorkspace.tsx`, `frontend/src/test/demo-page-ui.test.tsx`, `config/README.md`, `docs/FEATURE_REGISTRY.md`, `docs/handoff/HANDOFF.md`. Xác nhận `0` byte thay đổi tại `src/optimizer/`, `src/guard/`, `src/simulator/core/`, `eval/evidence/`, `migrations/`, `.github/`.

**Product Finalization G2 v3 (03/12, Codex).** Nhánh `feature/demo-showcase`, local HEAD `437bbb2` cộng working tree G2 v2. Sai lệch **RECOVERABLE**. Mirror `fdbfa6e` không có cục bộ và §1.8 trước đó dừng ở G1. Dùng working tree G2 v2 đã bàn giao ở §1.9 làm mốc. Phần G2 v3 chỉ gồm bốn tệp frontend demo, hai tệp test và hai tệp handoff đã giao. Bảo toàn thay đổi có sẵn ngoài phạm vi.

**Product Finalization G1 Remediation + G1-R2A Test Suite Consolidation (02/12, Gemini — tiếp quản từ Codex).** Nhánh `feature/demo-showcase` tại HEAD `437bbb2` (`feat: Complete G0`), bảo toàn nguyên trạng toàn bộ thay đổi G1 v1 của Codex và hoàn thiện G1-R1..G1-R4 cùng G1-R2A trên working tree (không commit/push/merge/rebase). Phạm vi thay đổi hiện tại gồm phần G1 v1 của Codex (`config/stations/`, `config/scenarios/hybrid_9port/`, `config/demo/`, `tests/fixtures/stations/`, `tests/fixtures/scenarios/{hybrid_evening,hybrid_power_drop}.yaml`, `tests/test_services/test_product_configuration.py`, `frontend/src/test/s9-station-fixture.ts`, `src/**`, `tests/**`, `frontend/**`, `eval/run_benchmark.py`, `README.md`) cộng phần remediation của Gemini (`src/services/{catalog,hybrid_planner,runtime,simulation_service,demo_scenario,demo_trace_service}.py`, `src/api/{demo,routes}.py`, `tests/` phân loại & hợp nhất G1-R2A giữ 73 file, `eval/tests/` gồm 3 suite chuyển từ `tests/`, 4 script `eval/{ai1,ai4}/...`, `frontend/{openapi.json,src/lib/api/schema.d.ts,src/lib/demo/*,src/components/demo/DemoWorkspace.tsx,src/test/*}`, `ARCHITECTURE.md`, `README.md`, `config/README.md`, `docs/handoff/PRODUCT_FINALIZATION_G1_REPORT.md`, `docs/handoff/HANDOFF.md`). Trong G1-R2A giữ 0 byte thay đổi thêm tại `src/`. Toàn bộ đợt G1 giữ nguyên 0 byte thay đổi tại `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `eval/evidence/**` và `docs/handoff/g0-station-snapshots.json`. Sai lệch đầu vào đã xử lý thuộc nhóm RECOVERABLE.

**Product Finalization G0 (02/12)** — Theo yêu cầu của Chủ dự án, checkout `P-019` đã chuyển từ `develop` sang `feature/demo-showcase`. Hai ref cùng ở `16bf89c9a00e49ebbf531e67c51e29af93021bdf`. Đối chiếu SHA-256 trước và sau chuyển nhánh cho thấy Git status, diff staged/unstaged, các mục trong index và nội dung 5 tệp untracked đều khớp trước khi cập nhật checkpoint. G0 và Phase 0.1 đều còn trong working tree/index dưới dạng thay đổi chưa commit. Thay đổi G0 gồm danh mục kịch bản, test/fixture liên quan, ví dụ CLI benchmark, checkpoint này và `docs/handoff/g0-station-snapshots.json`.

**Hotfix V2 Final Patch (01/12, Antigravity):** Nhánh `review/develop-fix-bug-ai` tại base `4ef837044ddbe496a97ad02d15c11d66f8b9fb5c` (`4ef8370`) trong worktree `/home/lehieu/Projects/P-019-after-Lam-fix-bug` (không commit/push/merge/rebase, bảo toàn toàn bộ working tree Hotfix V2 trước đó của Codex). Phạm vi bổ sung của bản vá cuối chỉ gồm 4 tệp: `src/services/copilot/negotiation_nl.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md` (tạo mới), và `docs/handoff/HANDOFF.md`. Raw output G4 lưu tại vùng gitignored `eval/results/ai1/g4_final_hotfix/g4_summary.json`. Frozen blind holdout giữ nguyên byte-for-byte (`ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`, `text eol=lf`).

**Hotfix V2 (01/12):** Base `4ef837044ddbe496a97ad02d15c11d66f8b9fb5c`, worktree riêng `review/develop-fix-bug-ai` theo dõi `origin/develop-fix-bug-ai`. Checkpoint AI-1 cũ là sai lệch RECOVERABLE của nhánh. Git diff đầu vào trống, hai tài liệu Hotfix V2 chưa theo dõi là đầu vào MINOR.

**AI-1 Gate D / G4 — Evaluation, Benchmark & Ablation (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G3_V2_ACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi bổ sung Gate D chỉ gồm 5 tệp mới + cập nhật `HANDOFF.md`:
- **Tạo mới (G4):** `eval/datasets/negotiation_nl_blind_holdout.jsonl` (`sha256=ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`), `eval/ai1/__init__.py`, `eval/ai1/run_g4_eval.py`, `docs/ai1/AI1_G4_EVALUATION_REPORT.md`, `tests/test_services/test_ai1_g4_evaluation.py`.
- **Raw output (gitignored):** `eval/results/ai1/g4_latest/g4_summary.json` (không track bởi Git).
- **Giữ nguyên 0 thay đổi so với Gate C đã PASS:** toàn bộ `src/**`, `frontend/**`, `prompts/**`, `migrations/**`, `config/negotiation.yaml` (`auto_trigger_enabled: false`).

**AI-1 Gate C / G3 Remediation V2 — C01a/C02a/C03a (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G3_V1_REACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi bổ sung siêu hẹp chỉ 3 file: `src/services/copilot/negotiation_nl.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `docs/handoff/HANDOFF.md`. Không đổi Frontend, OpenAPI, G2 (`negotiation_lifecycle.py`), Optimizer, Guard, Unified Core, AI-4, hay `config/negotiation.yaml`.

**AI-1 Gate C / G3 Remediation C01–C03 (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G3_ACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi bổ sung hẹp chỉ cho C01–C03:
- **Tạo mới:** `frontend/src/lib/negotiationTime.ts`.
- **Chỉnh sửa:** `src/services/copilot/negotiation_nl.py`, `src/models/negotiation.py` (+1 trường optional `ResidentProposal.server_now`), `src/api/resident.py`, `src/llm_chat/tools/copilot.py`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `frontend/src/components/resident/NegotiationCard.tsx`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `frontend/src/test/negotiation-card.test.tsx`, `docs/handoff/HANDOFF.md`.
- **Giữ nguyên 0 thay đổi so với lượt trước:** `src/services/copilot/negotiation_lifecycle.py` (B01b đã PASS), `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/agents/**`, AI-4, `config/negotiation.yaml` (`auto_trigger_enabled: false`).

**AI-1 Gate B B01b + Gate C / G3 (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G2_V2_ACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi bổ sung cho B01b + G3:
- **Tạo mới (G3):** `prompts/negotiation_parser.md`, `src/services/copilot/negotiation_nl.py`, `eval/datasets/negotiation_nl_holdout.jsonl`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `frontend/src/components/resident/NegotiationCard.tsx`, `frontend/src/test/negotiation-card.test.tsx`.
- **Mở rộng (B01b + G3):** `src/services/copilot/negotiation_lifecycle.py` (chỉ đóng B01b), `tests/test_services/test_ai1_g2_lifecycle.py` (+3 ca B01b), `src/models/negotiation.py`, `src/models/schemas.py`, `src/services/repository.py`, `src/api/resident.py`, `src/llm_chat/tools/copilot.py`, `src/llm_chat/nodes/{act,reason,finalize}_node.py`, `prompts/copilot_tools.md`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `frontend/src/lib/api/queries.ts`, `frontend/src/app/resident/notifications/page.tsx`, `frontend/src/components/copilot/ChatAdvisory.tsx`, `docs/handoff/HANDOFF.md`.
- Không thay đổi `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/agents/**`, không thay đổi AI-4, giữ `auto_trigger_enabled: false`.

**AI-1 Gate B / G2 Remediation B01a (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G2_REACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi chỉnh sửa bổ sung B01a cực hẹp: `src/services/copilot/negotiation_lifecycle.py`, `tests/test_services/test_ai1_g2_lifecycle.py`, `docs/handoff/HANDOFF.md`. Không sửa simulator guard, không sửa DB schema/OpenAPI, không đụng Optimizer/Guard/Unified Core/AI-4.

**AI-1 Gate B / G2 Remediation B01–B04 (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G2_ACCEPTANCE_REVIEW.md` mới có mặt). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Phạm vi chỉnh sửa bổ sung B01–B04: `src/services/runtime.py`, `src/db/mappers.py`, `src/services/repository.py`, `src/models/negotiation.py`, `src/services/copilot/negotiation.py`, `src/services/copilot/negotiation_lifecycle.py`, `src/services/control_loop.py`, `src/main.py`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `tests/test_services/test_ai1_negotiation.py`, `tests/test_services/test_ai1_g2_lifecycle.py`, `docs/handoff/HANDOFF.md`. Không tạo file dư, không đụng `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/llm_chat/**`, `src/agents/**`, không đổi AI-4.

**AI-1 Gate B / G2 (30/11, Antigravity).** Sai lệch đầu vào phân loại MINOR (`docs/ai1/AI1_G0_G1_ACCEPTANCE_REVIEW.md` mới có mặt trong `docs/ai1/`). Nhánh giữ nguyên `feature/ai-1-integration` tại HEAD `8e62f8e` (không commit/push/merge). Working tree tích luỹ G0/G1 + G2:
- **Tạo mới (G2):** `migrations/versions/0005_negotiation_lifecycle.py`, `src/services/copilot/negotiation_lifecycle.py`, `tests/test_services/test_ai1_g2_lifecycle.py`.
- **Mở rộng (G2):** `src/models/negotiation.py`, `src/models/api.py`, `config/negotiation.yaml`, `src/db/tables.py`, `src/db/mappers.py`, `src/services/repository.py`, `src/simulator/hybrid_station.py`, `src/services/admission.py`, `src/services/runtime.py`, `src/services/control_loop.py`, `src/services/copilot/negotiation.py` (3 dòng projection resident), `src/api/resident.py`, `src/api/operations.py`, `src/main.py`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`, `tests/test_db/test_migrations.py`, `tests/test_services/test_repository.py`, `docs/handoff/HANDOFF.md`.
- **Giữ nguyên từ G0/G1 (không rewrite):** `src/models/charging.py`, `src/services/catalog.py`, `src/services/charging_service.py`, `src/services/copilot/{counterfactual,outcome_ledger,what_if,sla_tracker}.py`, `tests/test_services/{test_ai1_dual_sla,test_ai1_negotiation}.py`. Không đụng `src/optimizer/**`, `src/guard/**`, `src/simulator/core/**`, `src/llm_chat/**`, `src/agents/**`.

**AI-1 Gates 0A/A.** Checkpoint cũ lệch RECOVERABLE. `develop` tại `8e62f8e`, sau merge AI-4 #28 và trước lượt này chỉ có kế hoạch `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` untracked. Unified Core và WHY/WHAT-IF/HOW-TO có trong HEAD, ba module AI-1 chưa có. Tạo `feature/ai-1-integration` tại cùng HEAD. Working tree cuối có model, config, service quét và observer SLA mới, bổ sung Booking/FR8 và HybridStation, điểm quan sát và xác nhận patch trong sandbox AI-4, hai file test, schema OpenAPI/TS và checkpoint. Kế hoạch đầu vào vẫn untracked.

**G6B final remediation (27/11).** Nhánh `feature/ai-4-how-to` tại `64c85f1`, index sạch, 37 tệp tracked có thay đổi trước và sau. Có 24 tệp mới lúc tiếp nhận và 25 sau tích hợp, gồm 6 tệp bàn giao đầu vào được giữ ngoài candidate cuối. Bản vá Tech Lead thay đổi `src/api/routes.py`, `src/llm_chat/nodes/finalize_node.py` và thêm `tests/test_api/test_g6b_v3_bounds_and_disconnect.py`. Cập nhật registry, ba tài liệu trạng thái AI-4, phase report và file này. Candidate 52 tệp, bằng chứng cuối có checksum riêng. Bản vá và ZIP V3 nguyên gốc được lưu trong thư mục lịch sử local do Git bỏ qua. Recovery G6B (lưu local, không kèm PR)

**G6B.** `feature/ai-4-how-to` tại `64c85f1`, local và remote develop tại `0f877f1`. Chênh lệch với checkpoint G5 trước commit là RECOVERABLE. Cây lúc tiếp nhận từ Codex có 48 tệp delta G6B (lưu trữ tại `85ba2959...`), vòng 1 Carbon lưu trữ tại `dab76e32...`, vòng 2 Carbon lưu trữ tại `fff02f47...`; sau targeted remediation vòng 3 (V3 — `F01-R1-MT`/`F01-R2-MT` & vòng đời làm rõ) gồm 51 tệp trong `candidate.patch` + gói `verification-bundle.zip` (ngoài ra có tệp chỉ thị review `G6B_TECH_LEAD_REVIEW.md` ở gốc repo được giữ nguyên). Xác minh provenance và delta tại Recovery G6B (lưu local, không kèm PR).

- **26/11 G5.** `feature/ai-4-how-to` tại `0f877f1`, cùng `develop` và `origin/develop`. Working tree ban đầu sạch.
  Cây code/config/test/frontend trùng blob với mirror `20bb246`. Checkpoint Phase 1 cũ là RECOVERABLE. Tệp G5 và
  provenance ở báo cáo (lưu local, không kèm PR). Targeted remediation giữ HEAD và cập nhật 2 file recommendation,
  thêm oracle hybrid và verification bundle có SHA-256. Các thay đổi ở working tree.

- Repo `<repo-root>`, branch `feature/unified-core`, HEAD `ce23136` — trùng `origin/feature/unified-core`.
- **Thay đổi chưa commit của Phase 1** (chỉ tài liệu, không được reset / ghi đè):
  sửa (6) `ARCHITECTURE.md`, `CLAUDE.md`, `docs/PRD.md`, `docs/adr/README.md`, `docs/architecture_diagram.md`,
  `docs/handoff/HANDOFF.md`; mới (5) `AGENTS.md`, `docs/FEATURE_REGISTRY.md`,
  `docs/communication/HUMAN_AGENT_COMMUNICATION.md`, `docs/communication/RESPONSE_TEST_CASES.md`,
  `docs/handoff/REVIEW_PHASE1.md`; kết quả review / audit (3): `docs/handoff/REVIEW_PHASE1_RESULT.md` (Codex 24/11),
  `docs/handoff/AUDIT_BACKEND_SIMULATOR_ALIGNMENT.md` (Claude 24/11), `docs/handoff/REREVIEW_PHASE1_RESULT.md` (Codex
  25/11), `docs/handoff/REMEDIATION_PHASE1.md` (Claude 25/11, P1-12b). Đối chiếu: `git status --short` phải ra đúng
  danh sách này + 4 mục `eval/results/` bên dưới. Ngày 25/11 Claude sửa thêm `HANDOFF.md`, `AGENTS.md` (bước 3),
  `CLAUDE.md` (mục Tiếp nhận) — P1-12d.
- **Remediation P1-12b (25/11, Claude) sửa:** `docs/FEATURE_REGISTRY.md`, `docs/architecture_diagram.md`,
  `docs/adr/README.md`, `docs/handoff/REVIEW_PHASE1.md` (một ghi chú §4), `CLAUDE.md` (10 bảng; phạm vi chokepoint),
  `ARCHITECTURE.md` (10 bảng), file này; tạo `docs/handoff/REMEDIATION_PHASE1.md`. Kiểm sau khi sửa: `git status
  --short` = danh sách trên (không file lạ), HEAD `ce23136`, không đổi gì ngoài `.md`.
- **Không thuộc Phase 1, có từ trước:** `eval/results/benchmark.json`, `benchmark.md`, `manifest.json`,
  `eval/results/merged-sim/` (đầu ra benchmark chưa track) — không xoá, không commit.
- Không có thay đổi nào trong `src/`, `tests/`, `frontend/`, `config/`, `migrations/`, `.github/`.
- Re-review P1-12c (25/11, Codex): chỉ ghi tiếp `docs/handoff/REREVIEW_PHASE1_RESULT.md` và các ô checkpoint được cấp quyền trong file này; không thêm đường dẫn mới. Git vẫn `feature/unified-core` @ `ce23136`. Báo cáo §R8 có snapshot tài liệu remediation, lệnh kiểm và kết quả 3 targeted tests chạy mới; suite 814/8 là evidence lịch sử.
- **D-01 / D-02 (25/11, Claude):** tạo và mở rộng `docs/handoff/DOCUMENTATION_RATIONALIZATION_AUDIT.md`; sửa ô trạng thái file này. Không sửa / xoá / di chuyển tài liệu khác. `git fetch --prune` gỡ 3 ref theo dõi của nhánh đã xoá trên remote (`origin/feature/hybrid-backend`, `origin/fix/booking-charging-state`, `origin/fix/review-issues`) — không đụng working tree, `refs/audit/*` giữ nguyên.
- **Cross-branch audit X-01 (25/11, Claude):** tạo `docs/handoff/CROSS_BRANCH_ALIGNMENT_AUDIT.md`; sửa file này (ô trạng thái). Không sửa tài liệu đã nghiệm thu. Ngoài working tree: `git fetch` 4 nhánh (ref `origin/*`), tạo ref chỉ đọc `refs/audit/2026-11-25/{unified-core,ai-4,be-fe-integration,develop}`. `git status --short` = danh sách trên + file audit.
- **Independent Cross-branch Review X-02 (25/11, Codex):** mới `docs/handoff/CROSS_BRANCH_INDEPENDENT_REVIEW.md`, sửa các ô checkpoint được phép trong file này. Chỉ thêm đường dẫn báo cáo này so checkpoint X-01; không đổi source/test/migration/policy/optimizer/tài liệu đã nghiệm thu, không đổi refs. Git vẫn `feature/unified-core` @ `ce23136`. Snapshots và tests/probes/logs ở Temp riêng; báo cáo §2/§8 ghi đường dẫn/hash/lệnh và phân biệt kết quả chạy mới với gate lịch sử.
- **Targeted Remediation P1-12e (25/11, Claude) sửa:** `docs/FEATURE_REGISTRY.md` (§3.1 MT1 / MT2, §6.1),
  `docs/architecture_diagram.md` (§2.5 luồng A / B / C), `docs/handoff/REMEDIATION_PHASE1.md` (§2 F2, §5.1, §8 mới),
  file này. Không tạo file mới; không đổi gì ngoài `.md`; `docs/adr/README.md` không đổi. HEAD `ce23136`.
- **Targeted Independent Re-review sau P1-12e (25/11, Codex):** bốn hash §1.4 khớp và vẫn khớp cuối lượt; chỉ cập nhật báo cáo hiện có và checkpoint được cấp quyền trong HANDOFF. Không thêm file repo, không sửa tài liệu review/source/test/baseline/CI. Technical Acceptance **PASS**, Formal Closure **NOT_READY**; evidence hiện hành ở báo cáo §T0–T5. Đã render thực tế đủ5 sơ đồ bằng Mermaid CLI12.2.0 trong cache tạm riêng, ảnh nằm ngoài repo trong Temp (đường dẫn/hash/lệnh ở §T3); không đổi dependency dự án. Trạng thái render chưa kiểm ở §1.4/P1-12e là evidence lịch sử, được thay bởi kết quả độc lập này.

### 1.9 Agent và khoá chỉnh sửa

**G6-C.2 v2 (Targeted Remediation R1–R2 + Handoff Correction) — Gemini ĐÃ NHẢ KHOÁ lúc 21:55 +0700 ngày 03/12/2026 (`G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY`).** Nhận khoá lúc 21:49 +07 trên `feature/demo-showcase` (`bc1bae1` + working tree G6-C.2 v1 mirror `debd8abb0dc7b481080204f9a62f9a2260c8e6ac`). Đóng trọn bộ R1–R2 (`eval/run_eval.py`, `eval/tests/test_eval_scripts.py`, `.github/workflows/ci.yml`), ghi nhận sai lệch clean-mirror 40 findings / 8 tài liệu cho G6-C.3, kiểm chứng `11/11` focused eval, `30/30` `make eval-test`, CI smoke, negative probe (10/10 exceptions → exit `2`), clean-checkout report absence probe, Ruff và `git diff --check`. Cập nhật [PRODUCT_FINALIZATION_G6C2_REPORT.md](PRODUCT_FINALIZATION_G6C2_REPORT.md) §11, nhả khoá và dừng trước G6-C.3; không commit/push/merge.

**G6-C.2 — Gemini ĐÃ NHẢ KHOÁ lúc 21:38 +0700 ngày 03/12/2026 (`G6_C2_READY_FOR_REVIEW` · `HANDOFF_READY`).** Nhận khoá lúc 21:18 +07 trên `feature/demo-showcase` (`bc1bae1` + working tree G6-C.1 mirror `5e28d0a946c351d7f53053369fc7cc61edb539f6`). Hoàn tất F04, R08 (chuẩn bị dời + giữ public path chờ Human), R09, R11, F01–F03, F05, F06 (+4 test + 26 lỗi bàn giao Hydrogen), T01–T06, E01–E09 và [PRODUCT_FINALIZATION_G6C2_REPORT.md](PRODUCT_FINALIZATION_G6C2_REPORT.md). Dừng tại G6-C.2 chờ nghiệm thu độc lập; không bắt đầu G6-C.3, không commit/push/merge.

**G6-C.1 — Codex ĐÃ NHẢ KHOÁ lúc 21:10 +0700 ngày 03/12/2026.** Nhận lúc 21:05 +07. `G6_C1_AUDIT_READY_FOR_REVIEW` · `HANDOFF_READY`.

**G6-B — Codex ĐÃ NHẢ KHOÁ lúc 20:46 +0700 ngày 03/12/2026.** Nhận lúc 20:09 +07 sau khi Gemini nhả khoá G6-A v2. Trạng thái `G6_B_BLOCKED` · `HANDOFF_READY`.

**G6-A v2 — Gemini ĐÃ NHẢ KHÓA lúc 16:28 +07 ngày 03/12/2026 (`G6_A_READY_FOR_REVIEW` · `HANDOFF_READY`).** Tiếp nhận khóa từ Codex lúc 16:12 +07 (Human phê duyệt sau khi Codex dừng do hết quota), hoàn tất R1–R4, toàn bộ verification §8.1–§8.6 (`98` targeted, `1108` backend, `6/6` AI-1 G4 eval, `180` minimal simulator, `107` frontend Vitest, lint/typecheck/default Turbopack `18/18`, Ruff `265` files, OpenAPI/TS, docs, `git diff --check`) và [PRODUCT_FINALIZATION_G6_REPORT.md](PRODUCT_FINALIZATION_G6_REPORT.md). Dừng tại G6-A chờ Independent Reviewer và Human nghiệm thu; không bắt đầu G6-B/G6-C, không commit/push/merge.

**G6-A — Codex nhận khóa A1–A5 lúc 15:48 +07 ngày 03/12/2026** trên `feature/demo-showcase` (`bb8c4a9` + working tree G5 đã nghiệm thu) — dừng do hết quota, khóa đã chuyển sang Gemini và hiện đã nhả sau bàn giao G6-A v2.

**G5 v3 Hotfix R13 — Codex đã nhả khóa lúc 14:58 +07 ngày 03/12/2026** trên `feature/demo-showcase` (`bb8c4a9` + working tree G5 v3/R13). Tech Lead nhận review độc lập.

**G5 v3 — Codex đã nhả khóa R9–R12 lúc 14:39 +07 ngày 03/12/2026** trên `feature/demo-showcase` (`bb8c4a9` + working tree G5 v2/v3). Tech Lead nhận review độc lập. [Báo cáo G5 v3](PRODUCT_FINALIZATION_G5_REPORT.md)

**Product Finalization G5 v2 — Targeted Frontend Remediation R1–R8 (03/12/2026, Gemini, `bb8c4a9` + working tree G5 v2 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Đã đóng toàn bộ R1–R8 theo nghiệm thu độc lập G5 v1 của Tech Lead tại mirror `74d667e`, bổ sung 7 regression tests (nâng frontend Vitest lên **`22 files, 99 passed`**, ESLint `0/0`, TypeScript `0`, default Turbopack build `18/18` routes, `check_docs.py`, `git diff --check` PASS; browser smoke `NOT_RUN` do `NO_BROWSER_EXECUTABLE`; backend/simulator `NOT_RERUN — backend unchanged`). Cập nhật [PRODUCT_FINALIZATION_G5_REPORT.md](PRODUCT_FINALIZATION_G5_REPORT.md), nhả khoá và **dừng lại tại G5 v2** chờ Tech Lead nghiệm thu độc lập. Không mở rộng sang G6; không tự commit/push/merge.

**Product Finalization G5 — Unified Interactive Showcase & Frontend Consolidation (03/12/2026, Gemini, `25e7f15` + working tree G5 — ĐÃ NHẢ KHOÁ · REMEDIATION_REQUIRED @ mirror `74d667e`).** Tech Lead chấp thuận kiến trúc & phạm vi (92/92 Vitest, ESLint, TypeScript, Turbopack build, docs, git diff PASS) và mở G5 v2 cho R1–R8.

**Product Finalization G4 v2 — Targeted Frontend Remediation R1–R3 (03/12/2026, Gemini, `25e7f15` + working tree G4 v2 — ĐÃ NHẢ KHOÁ · ACCEPTED @ mirror `a7feeb9`).** Đã đóng trọn bộ R1–R3 (`DemoWorkspace.tsx`, `BattleModeModal.tsx`, `BattleKpiModal.tsx`, `battle-mode-modal.test.tsx`, `demo-page-ui.test.tsx`) mà không sửa backend/API/simulator/optimizer/guard/config/OpenAPI/deps/CI. Tech Lead nghiệm thu độc lập PASS tại mirror `a7feeb9` (`116/116` frontend tests, ESLint/TypeScript/default Turbopack build PASS; backend/simulator giữ nguyên baseline G4 v1 `1123`/`180`; browser smoke `NOT_RUN`).

**Product Finalization G4 — Independent Battle Mode & Dynamic Policy Selection (03/12/2026, Gemini, `25e7f15` + working tree G4 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Hoàn tất toàn bộ phạm vi G4: `src/services/battle_service.py` + `POST /api/v1/demo/battle`, `source_kind="battle"`, `BattleModeModal.tsx` + `battleClient.ts` + nút `⚔️ Battle Mode` trên Operator Live Workspace, đồng bộ OpenAPI/TS, focused + full tests và real-backend smoke test. Kiểm chứng cuối: backend **`1123 passed, 0 failed, 0 skipped`** (`210.78s`), simulator **`180 passed`** (`7.97s`), frontend **`27 files, 114 passed`** (`8.11s`), ESLint/TypeScript/Turbopack build (`18/18` routes)/ruff (`277 files`)/OpenAPI/docs/`git diff --check` PASS, real-backend smoke (`hybrid_9port` + `typical_day` lifespan + 2 lượt Battle 24h `B0 vs M3a` & `M2b vs M3a`) PASS; PostgreSQL/Docker/Live LLM/Browser E2E `NOT_RUN`. Xuất [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md), nhả khoá và **dừng lại tại G4** chờ Tech Lead nghiệm thu độc lập. Không commit/push/merge, không bắt đầu G5.

**Product Finalization G3 (03/12/2026, Codex — ĐÃ NHẢ KHOÁ · CLOSED).** Tech Lead đã nghiệm thu độc lập G3 v1 trên mirror `a97b573` (**PASS**, Chủ dự án chấp nhận đóng G3): backend 1120 passed, focused G2/G3/architecture 61 passed, simulator 180 passed, frontend 112 passed (26 file), lint/typecheck/Turbopack build/ruff/docs/OpenAPI/offline eval/git diff check PASS, chạy đủ 24h `typical_day` M3a (16 yêu cầu nền: 10 nhận, 6 từ chối), smoke SQLite/WS/clock hold xuyên tầng đạt. (Ghi chú: kết quả kiểm thử trên do Tech Lead thực hiện trên mirror `a97b573`; Codex hết quota khi ghi checkpoint nên Gemini cập nhật trạng thái đóng G3 theo ủy quyền của Chủ dự án.)

**Product Finalization G2 v3 (03/12/2026, Codex) — ĐÃ NHẢ KHOÁ · CLOSED.** Chủ dự án xác nhận reviewer đã xác minh build mặc định trên mirror `d1eae7b`.

**Product Finalization G2 v2 — Targeted Remediation (03/12, Gemini, `437bbb2` + working tree G2 v2 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Đã đóng đủ 7 finding (P1-01..P1-04, P2-01..P2-03) từ nghiệm thu độc lập mirror `ad52138` và kiểm chứng bảo toàn booking/AI-1/AI-4/safety khi frozen: backend **`1114 passed, 0 failed, 0 skipped` (`214.47s`)**, simulator **`180 passed` (`8.58s`)**, frontend `lint`/`typecheck`/`26 files, 111 passed`/`next build` PASS, ruff/format/docs/OpenAPI/`git diff --check` PASS; PostgreSQL/Docker/Live LLM/Browser E2E `NOT_RUN`. Cập nhật [PRODUCT_FINALIZATION_G2_REPORT.md](PRODUCT_FINALIZATION_G2_REPORT.md) §12, nhả khoá và **dừng lại tại G2 v2**.

**Product Finalization G2 — Unified Simulation Clock & Interaction Freeze (03/12, Gemini, `437bbb2` + working tree G2 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Đã hoàn tất G2-A..G2-K: tạo `src/services/simulation_clock.py` (monotonic clock + pause/resume không catch-up + ref-counted hold leases TTL 120s / heartbeat 30s), tích hợp vào `StationRuntime` & `control_loop.py` (tách bạch decision lock / interaction freeze / safety hold; giữ nguyên fork/benchmark độc lập), bổ sung 4 endpoint `/api/v1/demo/clock*` + sinh lại `openapi.json`/`schema.d.ts`, đồng bộ `_turn_context()` và Live Demo UI (`StationClockContext`, `useDemoClockFreeze`, `DemoAssistantDrawer`, `DemoWorkspace`, `BookingControls`, `ChatPanel`, `NegotiationCard`). Xác minh cuối: backend **`1109 passed, 0 failed, 0 skipped` (`206.15s`)**, simulator **`180 passed` (`8.11s`)**, frontend `lint`/`typecheck`/`26 files, 107 passed`/`next build` PASS, ruff/format/docs/OpenAPI PASS; PostgreSQL/Docker/Live LLM/Browser smoke `NOT_RUN`. Xuất [PRODUCT_FINALIZATION_G2_REPORT.md](PRODUCT_FINALIZATION_G2_REPORT.md), nhả khoá và **dừng lại tại G2**.

**Product Finalization G1 v3 Targeted Final Remediation (02/12, Gemini, `437bbb2` + working tree G1 v3 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Đã hoàn tất đúng phạm vi T1–T6 từ nghiệm thu độc lập mirror `61b029f`: (T1) trích pure `build_station_cabinets`/`build_station_scenario` tại `src/simulator/hybrid_station.py`, dùng `Scenario` thật trong `validate_planning_config` và validate `FixedBudgetCoordinator.output_kw` bằng `effective_limits` + `valid_kw` (RED `9 failed` → GREEN `90 passed`); (T2) sửa invariant discovery theo `Settings` default thật, không khoá cứng `[S9]`; (T3) tách test độc lập `test_explicit_deadline_refusal_independently_invalidates_extension_options`; (T4) sửa pre-state hợp lệ `200 kW` + positive/negative controls cho `test_guard_enforces_s9_product_limits`; (T5) thêm `make eval-test` biệt lập (`26 passed in 50.42s`) và cập nhật `README.md`; (T6) sửa doc endpoint `/api/v1/catalog/stations`, full backend **`1102 passed, 0 failed, 0 skipped` (`204.43s`)**, simulator **`180 passed` (`8.31s`)**, ruff/format/docs/OpenAPI PASS, frontend tái dùng kết quả G1 v2 (không đổi source/contract). Nhả khoá và **dừng lại tại G1**.

**Product Finalization G1 Remediation + G1-R2A Test Suite Consolidation (02/12, Gemini, `437bbb2` + working tree G1 — ĐÃ NHẢ KHOÁ · `HANDOFF_READY`).** Gemini đã hoàn tất cả G1-R1..G1-R4 lẫn G1-R2A (audit, phân loại `KEEP` / `CONSOLIDATE` / `REFACTOR` / `MOVE TO EVAL` / `REMOVE`, tinh gọn `tests/` xuống `73` file / `1090 passed, 0 skipped` và `eval/tests/` `3` file / `26 passed`), đồng thời xác minh toàn bộ hệ thống (backend, eval/tests, simulator `180 passed`, frontend `103` tests & `build`, ruff, openapi, docs link). Nhả khoá cho Tech Lead nghiệm thu độc lập và **dừng lại tại G1** (chưa đụng G2–G9).

**Product Finalization G1 (02/12, Codex, `437bbb2`)** — Đã giữ khoá triển khai và hết quota khi đang thực hiện G1; bàn giao working tree chưa commit sang Gemini theo phê duyệt của Project Owner.

**Chuyển nhánh Product Finalization G0 (02/12, Codex, `16bf89c`)** — Đã cập nhật checkpoint trên `feature/demo-showcase` và nhả khoá nhận lúc 21:34 +07.

**Product Finalization G0 (02/12, Codex, `16bf89c`)** — Đã nhả khoá chỉnh sửa danh mục kịch bản, fixture hồi quy và các tham chiếu trực tiếp sau khi hoàn tất kiểm chứng.

**Hotfix V2 Final Patch — Option-Negation Follow-up (01/12, Antigravity — Senior AI/Software Engineer):** Nhận lại khoá sửa lúc 2026-12-01T22:32+07:00 trên `review/develop-fix-bug-ai` (`4ef8370` + working tree Hotfix V2 V3) để đóng hẹp finding P1 duy nhất còn lại từ review độc lập V3 của Tech Lead (phủ định lựa chọn option theo phạm vi mệnh đề). Đã tái sử dụng cùng cơ chế clause-scoped negation trong `src/services/copilot/negotiation_nl.py` cho `_OPT_ID_RE`/`_OPT_INDEX_RE`/`_OPT_FIRST_RE`/`_OPT_SECOND_RE`, thêm 11 regression tests mới (RED `10 failed` → GREEN `67 passed`), chạy lại trọn bộ Gate 1–4 (`1.268 passed, 8 skipped`, G4 `48/48`, blind holdout `40/40` SHA-256 bất biến, ruff/format/OpenAPI/docs PASS), cập nhật [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md), và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (2026-12-01T22:45+07:00). Không tự commit/push/merge/rebase.

**Hotfix V2 Final Patch (01/12, Antigravity — Senior AI/Software Engineer):** Tiếp quản phần còn lại từ Codex (lỗi P1 cuối cùng tại AI-1 G3 theo quyết định CONDITIONAL GO của Tech Lead), nhận khoá sửa lúc 2026-12-01T21:39+07:00 trên `review/develop-fix-bug-ai` (`4ef8370` + working tree Hotfix V2). Đã hoàn tất sửa code, 24 regression test mới (RED → GREEN), đủ Acceptance Gate 1–4 (`1.257 passed, 8 skipped`, G4 `48/48`, blind holdout `40/40` SHA-256 giữ nguyên, ruff/format/OpenAPI/docs PASS), lập [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md), và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (2026-12-01T22:04+07:00) để bàn giao Tech Lead nghiệm thu cuối cùng. Không tự commit/push/merge/rebase.

**Hotfix V2:** Codex nhận khoá sửa trong phạm vi Gate A–D tại 2026-12-01T20:39+07:00 trên `4ef8370` (đã chuyển giao phần P1 cuối cho Antigravity và đã nhả khoá chung).

**AI-1 Gate D / G4 — Evaluation, Benchmark & Ablation (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 22:20 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2/G3 đã PASS Gate A/B/C) theo `docs/ai1/AI1_G3_V2_ACCEPTANCE_REVIEW.md` và `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` Pha D. Đã hoàn tất harness đối chứng ghép cặp 48 lượt chạy (`B0`/`B1`/`B1+`/`B2`), bộ blind NL holdout 40 câu khóa hash trước khi chạy (`40/40` offline, Live LLM `NOT_RUN`), 2 luồng tích hợp đầu-cuối, benchmark độ trễ/overhead, báo cáo khoa học `docs/ai1/AI1_G4_EVALUATION_REPORT.md`, 7 test tự động G4, toàn bộ cổng kiểm chứng sạch (`1.139 passed, 8 skipped, 0 failed` trên clean export, 75/75 FE Vitest, FE lint/typecheck/build, ruff 267 file, OpenAPI, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (23:03 +07) để dừng lại chờ Tech Lead nghiệm thu Gate D. Không sửa `src/**`/`frontend/**`/`config/negotiation.yaml` (`auto_trigger_enabled: false`); giữ hoãn G5; không tự commit/push/merge.

**AI-1 Gate C / G3 Remediation V2 — C01a/C02a/C03a (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 21:46 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2/G3 V1) để vá nốt đúng 3 mục hẹp C01a, C02a, C03a theo `docs/ai1/AI1_G3_V1_REACCEPTANCE_REVIEW.md`. Đã hoàn tất RED→GREEN (4/4 RED → 20/20 G3 PASS), toàn bộ cổng kiểm chứng sạch (`1.132 passed, 8 skipped, 0 failed` trên clean export, 75/75 FE Vitest, FE lint/typecheck/build, ruff, OpenAPI, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (21:56 +07) để chờ Tech Lead nghiệm thu lại Gate C trước khi sang Gate 4. Chỉ sửa `negotiation_nl.py` + test + `HANDOFF.md`; giữ `auto_trigger_enabled: false`, chưa bắt đầu G4/G5.

**AI-1 Gate C / G3 Remediation C01–C03 (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 21:12 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2/G3) để đóng đúng 3 finding C01–C03 theo `docs/ai1/AI1_G3_ACCEPTANCE_REVIEW.md` (B01b đã PASS). Đã hoàn tất RED→GREEN (backend RED 5 failed → 16/16 PASS; frontend RED 3 failed → 9/9 + 75/75 Vitest PASS) và toàn bộ cổng kiểm chứng sạch (`1.128 passed, 8 skipped, 0 failed` trên clean export, FE lint/typecheck/build, ruff, OpenAPI/TS, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (21:28 +07) để dừng lại chờ Tech Lead nghiệm thu lại Gate C. Không viết lại G2, không bắt đầu G4/G5, giữ `auto_trigger_enabled: false`.

**AI-1 Gate B B01b + Gate C / G3 (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 20:10 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2) để đóng hẹp B01b (`AI1_G2_V2_ACCEPTANCE_REVIEW.md`) và triển khai Gate C (G3 — Natural-Language Negotiation & Structured Card UI/Chat) theo `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` và contract v3. Đã hoàn tất B01b RED→GREEN (3/3 mới, 16/16 B01/B01a/B01b PASS), G3 backend/chat/UI + holdout NL 25/25 (100,0%), toàn bộ cổng kiểm chứng sạch (`1.121 passed, 8 skipped, 0 failed` trên clean export, 70/70 FE Vitest, FE lint/typecheck/build, ruff, OpenAPI/TS, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (20:43 +07) để bàn giao Tech Lead nghiệm thu Gate C & xác nhận đóng B01b. Giữ `auto_trigger_enabled: false`; chưa triển khai G4/G5.

**AI-1 Gate B / G2 Remediation B01a (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 19:50 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2 + B01–B04) để đóng B01a (delayed recovery khi deadline đã qua) theo `docs/ai1/AI1_G2_REACCEPTANCE_REVIEW.md`. Đã hoàn tất RED→GREEN (7/7 ca B01a PASS) và toàn bộ cổng kiểm chứng sạch (`1.109 passed, 8 skipped, 0 failed` trên clean export, 66/66 FE Vitest, lint/typecheck/build, ruff, OpenAPI, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (19:59 +07) để bàn giao Tech Lead nghiệm thu lần cuối Gate B. Chưa triển khai G3; `auto_trigger_enabled: false`.

**AI-1 Gate B / G2 Remediation B01–B04 (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 19:15 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1/G2) để đóng B01–B04 theo `docs/ai1/AI1_G2_ACCEPTANCE_REVIEW.md`. Đã hoàn tất RED→GREEN (12/12 ca B01–B04) và toàn bộ cổng kiểm chứng sạch (1.102/1.102 Python clean export + 8 forecast skips, 66/66 FE Vitest, lint/typecheck/build, ruff, OpenAPI/TS, docs, offline eval 55/55) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (19:36 +07) để bàn giao Tech Lead nghiệm thu lại Gate B. Chưa triển khai G3; chưa bật `auto_trigger_enabled`.

**AI-1 Gate B / G2 (30/11, Antigravity — Senior Implementation Engineer).** Nhận khoá lúc 18:05 +07 trên `feature/ai-1-integration` (`8e62f8e` + working tree G0/G1) để xử lý R01–R04 và triển khai Gate G2. Đã hoàn tất kiểm chứng đầy đủ (1.090 Python tests clean export, 66 FE tests, build, ruff, OpenAPI, docs, offline eval) và **đã nhả khoá** ở trạng thái `HANDOFF_READY` (18:35 +07) để bàn giao Tech Lead nghiệm thu độc lập Gate B.

**AI-1 (29/11, Codex).** Nhận khoá Gate A lúc 21:57 +07 cho model/service, các điểm tích hợp, test, cấu hình và checkpoint. Đã nhả khoá sau khi kiểm chứng và bàn giao Gate A.

**G6B final remediation (2026-11-27, Codex).** Nhận khoá lúc 08:48 +07 và đã nhả sau bàn giao trên `64c85f1`. Cây V3 khớp bản vá Carbon qua reverse apply check. Gói bàn giao mới và vắng tệp chỉ thị review cũ được phân loại MINOR. Gói Tech Lead và chỉ thị Project Owner cung cấp phạm vi khắc phục hiện hành.

**G6B targeted remediation vòng 3 — V3 (2026-11-26).** Carbon đã hoàn tất xử lý `F01-R1-MT` / `F01-R2-MT` và vòng đời trạng thái làm rõ theo quyết định `APPROVED WITH CONDITIONS` của Tech Lead trên mirror `c519845`, xác minh toàn bộ cổng trên cây xuất sạch từ `64c85f1`, đóng gói lại bằng chứng và **đã nhả khoá** ở trạng thái `READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY`. Recovery G6B (lưu local, không kèm PR)

**G6B targeted remediation vòng 2 (2026-11-26).** Carbon đã hoàn tất xử lý `F01-R1`..`F01-R3` theo verdict `CONDITIONAL PASS` (`G6B_TECH_LEAD_REVIEW.md`, mirror `de82afe7`), xác minh toàn bộ cổng trên cây xuất sạch từ `64c85f1`, đóng gói lại bằng chứng và **đã nhả khoá** ở trạng thái `READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY`. Recovery G6B (lưu local, không kèm PR)

**G6B (2026-11-26).** Codex nhận khoá cập nhật quyết định G5 và implementation G6B gồm chat, services/models, API, frontend tích hợp, tests và tài liệu AI-4. Baseline local `64c85f1`, cây ban đầu sạch, một worktree, các khoá G5 đã nhả. Recovery G6B (lưu local, không kèm PR)

**G5 targeted remediation.** Codex đã nhận khoá F01–F04 theo review `9ecb1af`, đối chiếu đủ năm hash của patch cũ và chạy lại 10 cổng trên candidate mới. Chênh lệch checkpoint là RECOVERABLE. Đã nhả khoá sau HANDOFF_READY.

**AI-4 G5 (2026-11-26).** Codex nhận khoá implementation, tests, roadmap và evidence G5 trên `feature/ai-4-how-to` tại merged develop `0f877f1`. Đã nhả khoá sau HANDOFF_READY. Review độc lập chuyển Tech Lead. [Checkpoint G5](../ai4/PROJECT_STATE.md)

**X-02 (2026-11-25): Codex đã nhả khóa báo cáo `CROSS_BRANCH_INDEPENDENT_REVIEW.md` và checkpoint sau khi hoàn tất HANDOFF_READY. Không giữ khóa implementation hoặc tài liệu đã nghiệm thu; chưa có Agent nhận remediation X-02.**

| Vai | Agent | Thời điểm | Code đã kiểm |
|---|---|---|---|
| Implementation Phase 1 (P1-01…P1-11) | Claude Code, model `claude-opus-5-5`, phiên trên máy `<repo-root>` | 2026-11-24 | `ce23136` |
| Independent Review (P1-12) | Codex | 2026-11-24 18:18–18:28 (xong) | `ce23136` + working tree |
| Tự audit backend ↔ simulator (P1-12a) | Claude Code (`claude-opus-5-5`) | 2026-11-24 ~19:04 (xong) | `ce23136` |
| Re-review (P1-12c) | Codex | 2026-11-25: targeted N2/N3/N4 **xong, HANDOFF_READY, đã nhả khóa**; Technical Acceptance PASS, Formal Closure NOT_READY; không duyệt ADR/đóng Phase | `ce23136` |
| Sửa cơ chế bàn giao (P1-12d) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 | nhận khoá ~01:10, **nhả** khi xong | `ce23136` |
| Remediation (P1-12b) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 (Human duyệt chính thức) | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136` |
| Targeted Remediation N2/N3/N4 (P1-12e) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 (Human duyệt) | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136` |
| Ghi nhận quyết định Human (P1-13) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136` |
| Cross-branch audit (X-01) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 (Human giao) | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136`; `ai-4` `4658b1f`; `be-fe` `b92e61a` |
| Ownership / purpose audit (D-02) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 (Human giao) | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136` |
| Member mission / ownership proposal (D-03) | Claude Code (`claude-opus-5-5`), phiên 2026-11-25 (Human giao) | nhận khoá 25/11, **nhả** khi xong (25/11) | `ce23136` |

**Khoá chỉnh sửa (2026-11-25, sau P1-12b):**
- Tài liệu Phase 1 (registry, sơ đồ, ADR README, ARCHITECTURE, PRD, HACP, REVIEW_PHASE1, REMEDIATION_PHASE1):
  **đóng băng để Re-review** — không ai sửa cho tới khi Codex ghi kết quả Re-review. Sửa tiếp chỉ khi Human giao lượt
  Remediation mới.
- P1-13 (25/11, Claude): đã sửa registry §2 / §6 / §6.1, ADR README (sổ quyết định), `CLAUDE.md` / `ARCHITECTURE.md`
  (nhãn forecast), file này; **đã nhả khoá**. Không ai giữ khoá; tài liệu Phase 1 giữ đóng băng, sửa tiếp chỉ khi Human giao.
- `HANDOFF.md` §1 và báo cáo Re-review: Codex **đã nhả khóa** sau targeted N2/N3/N4 (25/11). Không có Agent đang nhận việc sửa tiếp. Technical Acceptance PASS không cấp quyền sửa implementation/ADR hoặc tự đóng Phase; bước tiếp thuộc Human theo §1.10.
- Không có Agent nào khác được xác định đang sửa (kiểm 25/11: mtime, `.ai-log/session.jsonl`, `git worktree list`).

### 1.10 Việc Agent tiếp theo cần làm

**G6-C.2 v2 — Independent Reviewer / Human.** Nghiệm thu độc lập delta hẹp R1–R2 và [báo cáo G6-C.2 §11](PRODUCT_FINALIZATION_G6C2_REPORT.md#11-g6-c2-v2-targeted-remediation-after-independent-review--debd8abb0dc7b481080204f9a62f9a2260c8e6ac). Sau khi G6-C.2 v2 được chấp thuận: (1) giao Hydrogen thực hiện G6-C.3 xử lý đủ **40 findings trên 8 tài liệu** theo clean checkout (`scripts/check_docs.py --product`), rồi bật `scripts/check_docs.py --all` trong CI; (2) real Docker build/run chuyển sang G6-C.4; (3) Human quyết các mục trì hoãn ở §9 (ngừng `frontend/public/chargepilot-replay.html`, Battle provenance trong Docker / public Showcase deployment, E09, R10). Dừng tại G6-C.2 v2.

**G6-C.1 — Independent Reviewer / Human (ACCEPTED @ mirror `5e28d0a`).** Duyệt quyết định và thứ tự trong [manifest](G6C_CLEANUP_MANIFEST.md). Gemini và Hydrogen thực thi phần được giao khi Human mở gate riêng. Docker/CI, hooks và relocation có điều kiện duyệt nêu trong manifest. Dừng tại C.1.

**G6-A v2 — Independent Reviewer (Tech Lead) và Human Supervisor nghiệm thu độc lập working tree hiện tại (`G6_A_READY_FOR_REVIEW`).** Chỉ mở G6-B sau khi G6-A được nghiệm thu chính thức; không tự commit/push/merge. [Báo cáo G6-A](PRODUCT_FINALIZATION_G6_REPORT.md)

**G5 v3 Hotfix R13 — Tech Lead nhận review độc lập trên working tree hiện tại.** G6 tiếp tục ở trạng thái chờ. [Bằng chứng G5](PRODUCT_FINALIZATION_G5_REPORT.md)

**G5 v3 trước hotfix — Review độc lập tại mirror `2edd9f9`.** R10–R12 đạt. R9 còn ca reconnect R13, đã xử lý ở lượt hotfix trên.

**Product Finalization G5 v2 — Review độc lập đã xong trên mirror `d5dee56`.** R1–R8 đạt. Verdict `REMEDIATION_REQUIRED` đã mở lượt sửa R9–R12 ở G5 v3. Baseline G5 v2 gồm 99 test frontend. [Báo cáo G5](PRODUCT_FINALIZATION_G5_REPORT.md)

**Product Finalization G4 v2 — ACCEPTED · CLOSED (mirror `a7feeb9`, Tech Lead PASS).** Xem [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md) §15.

**Product Finalization G3 — CLOSED (mirror `a97b573`, Tech Lead PASS).** Xem [báo cáo G3](PRODUCT_FINALIZATION_G3_REPORT.md). G2 v3 đã đóng trên mirror `d1eae7b`.

**Product Finalization G2 v2 — Targeted Remediation (03/12 — `G2_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Gemini đã đóng toàn bộ 7 finding P1-01..P1-04, P2-01..P2-03 trên working tree `feature/demo-showcase` (`437bbb2`), cập nhật [PRODUCT_FINALIZATION_G2_REPORT.md](PRODUCT_FINALIZATION_G2_REPORT.md) §12, nhả khoá tại §1.9 và **dừng lại tại G2 v2**. **Bước tiếp theo:** Tech Lead nghiệm thu độc lập G2 v2 (backend `1114 passed, 0 skipped`, simulator `180 passed`, frontend `111 passed` & `next build`, ruff/OpenAPI/docs PASS; PostgreSQL CI, Docker, Live LLM và Browser E2E `NOT_RUN`). Sau khi Tech Lead ký PASS G2 và Project Owner duyệt, mới được mở Gate tiếp theo (G3).

**Product Finalization G1 v3 Targeted Final Remediation (02/12 — READY_FOR_REVIEW · HANDOFF_READY).** Gemini đã hoàn tất T1–T6 trên working tree `feature/demo-showcase` (`437bbb2`), cập nhật [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md) §12, nhả khoá tại §1.9 và **dừng lại tại G1**. **Bước tiếp theo:** Tech Lead nghiệm thu độc lập đóng G1 v3 (backend `1102 passed, 0 skipped` trong `204.43s`, `make eval-test` `26 passed`, simulator `180 passed`, ruff/docs/OpenAPI PASS, frontend tái dùng kết quả G1 v2 do không đổi source/contract; PostgreSQL CI & Live LLM `NOT RUN`). Sau khi Tech Lead ký PASS G1 và Project Owner duyệt commit G1, mới được mở Gate tiếp theo (G2 — Simulation Clock Pause/Resume).

**Product Finalization G0** — Chủ dự án review phạm vi và kết quả G0 trên `feature/demo-showcase`. Bản snapshot StationConfig ở §1.4 là đầu vào đối chiếu cho lượt G1 khi được giao riêng.

**Hotfix V2 Final Patch (01/12, sau đóng nốt finding P1 option-selection):** Antigravity đã đóng cả lỗi deadline/SOC lẫn finding P1 option-selection từ review V3 của Tech Lead, hoàn tất đủ Gate 1–4 (`1.268 passed, 8 skipped`, G4 `48/48`, holdout `40/40`), cập nhật [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md), nhả khoá (`HANDOFF_READY`) và dừng lại. **Bước tiếp theo:** Tech Lead kiểm chứng lại nhanh finding option-selection + chạy CI xanh trên nhánh tích hợp thật (và smoke live LLM / DB thật trước showcase nếu yêu cầu) để ký đóng Hotfix V2 và tiến hành commit/PR/merge theo chỉ thị Project Owner. Không mở thêm vòng phát triển AI mới hay bật G5/auto-trigger mặc định.

**Hotfix V2 (lịch sử trước bản vá cuối):** Codex kiểm chứng đường lỗi chat, grounding, biên nhận Guard, quota và profile demo, rồi chạy toàn bộ Gate D.

**AI-1 (sau Gate D / G4 — Evaluation, Benchmark & Ablation, 30/11).** Antigravity đã hoàn tất toàn bộ Pha D (G4), xuất báo cáo khoa học `docs/ai1/AI1_G4_EVALUATION_REPORT.md`, nhả khoá (`HANDOFF_READY`) và **dừng lại chờ Tech Lead nghiệm thu Gate D** (không tự commit/push/merge, không bật `auto_trigger_enabled`, giữ hoãn G5). Bước tiếp theo: (1) Tech Lead / Independent Reviewer tái chạy `.simulator/bin/python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_latest` để đối chiếu độc lập số liệu 48 lượt ablation, SHA-256 blind holdout `ee252ceb...`, Demo 1 & Demo 2, và tùy chọn chạy live LLM smoke nếu môi trường có API key thật; (2) sau khi Tech Lead ký PASS Gate D, chờ quyết định của Project Owner/Human về việc commit/PR tích hợp G0–G4, cân nhắc bật `auto_trigger_enabled` ở bước vận hành riêng, hoặc lập kế hoạch G5 (hiện vẫn hoãn).

**AI-1 (sau Gate C Remediation V2 — C01a/C02a/C03a, 30/11).** Antigravity đã đóng nốt C01a/C02a/C03a, nhả khoá (`HANDOFF_READY`) và **dừng lại chờ Tech Lead nghiệm thu lại Gate C** (không bắt đầu G4, không commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer tái kiểm chứng C01a/C02a/C03a trên SQLite & PostgreSQL 16.2 để ký PASS chính thức Gate C; (2) sau khi Gate C PASS chính thức mới triển khai Pha D (**G4** — benchmark ablation `B0`/`B1`/`B1+`/`B2`, đo latency/overhead và đánh giá blind holdout NL tách riêng offline vs live LLM); (3) **G5** tiếp tục hoãn và `auto_trigger_enabled` giữ `false`.

**AI-1 (sau Gate C Remediation C01–C03, 30/11).** Antigravity đã đóng C01–C03, nhả khoá chỉnh sửa (`HANDOFF_READY`) và **dừng lại chờ Tech Lead nghiệm thu lại Gate C** (không bắt đầu G4, không commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer tái xác minh C01–C03 trên SQLite & PostgreSQL 16.2 (và live LLM smoke nếu có API key cấu hình) để ký PASS Gate C; (2) chỉ sau khi Tech Lead ký PASS Gate C mới bắt đầu Pha D (**G4** — benchmark ablation `B0`/`B1`/`B1+`/`B2`, đo latency/overhead và đánh giá blind holdout NL tách riêng offline vs live LLM); (3) **G5** tiếp tục hoãn và `auto_trigger_enabled` giữ `false`.

**AI-1 (sau B01b + Gate C / G3, 30/11).** Antigravity đã đóng B01b và hoàn tất Gate C / G3 ở trạng thái `HANDOFF_READY` (không tự commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer nghiệm thu độc lập B01b + Gate C (kiểm tra thêm trên PostgreSQL 16.2 thực và/hoặc live OpenAI smoke nếu môi trường có API key); (2) sau khi Tech Lead ký PASS Gate C mới xin GO triển khai Pha D (G4 — Evaluation & Ablation `B0`/`B1`/`B1+`/`B2` + báo cáo khoa học & đo latency/overhead); (3) G5 (multi-vehicle / batch / dynamic pricing) tiếp tục hoãn. Giữ `auto_trigger_enabled: false` tới khi có quyết định bật vận hành tự động (và hoàn tất kiểm chứng gắn lại `negotiation_hook` sau startup recovery thành công trong `run_forever`).

**AI-1 (sau Gate B Remediation B01a, 30/11).** Antigravity đã đóng B01a và bàn giao ở trạng thái `HANDOFF_READY` (không tự commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer nghiệm thu lần cuối Gate B (xác minh B01a delayed recovery trên SQLite + PostgreSQL 16.2 và ký PASS Gate B); (2) sau khi Tech Lead ký PASS Gate B mới xin GO triển khai Pha C (G3 — NL parser/chat tool/structured card UI) và Pha D (G4 — ablation B0/B1/B1+/B2 & holdout NL). Giữ `auto_trigger_enabled: false` tới khi duyệt bật vận hành tự động (kèm kiểm chứng follow-up gắn lại `negotiation_hook` sau startup recovery thành công trong `run_forever`).

**AI-1 (sau Gate B Remediation B01–B04, 30/11).** Antigravity đã đóng B01–B04 và bàn giao ở trạng thái `HANDOFF_READY` (không tự commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer nghiệm thu lại Gate B (đối chiếu B01–B04 + kiểm chứng PostgreSQL CI/staging nếu triển khai môi trường Postgres thực); (2) chỉ sau khi Tech Lead PASS chính thức Gate B mới xin GO triển khai Pha C (G3 — NL counter-offer parser, chat tool, structured card UI) và tiếp theo là Pha D (G4 — ablation B0/B1/B1+/B2 & holdout NL). `auto_trigger_enabled` giữ `false` mặc định trong `config/negotiation.yaml` cho tới khi Tech Lead/Owner duyệt bật.

**AI-1 (sau Gate B / G2, 30/11).** Antigravity đã hoàn tất và bàn giao Gate B (G2 + R01–R04) ở trạng thái `HANDOFF_READY` (không tự commit/push/merge). Bước tiếp theo: (1) Tech Lead / Independent Reviewer nghiệm thu độc lập Gate B (G2 + R01–R04), kiểm chứng thêm trên PostgreSQL thật nếu triển khai staging/production; (2) sau khi Tech Lead PASS Gate B, triển khai Pha C (G3 — Natural-Language Negotiation & counter-offer parser/chat/UI) rồi Pha D (G4 — Evaluation B0/B1/B1+/B2 & holdout NL). `auto_trigger_enabled` giữ `false` mặc định trong `config/negotiation.yaml` tới khi Tech Lead/Owner duyệt bật vận hành tự động.

**AI-1 (chỉ thị 29/11).** Codex bàn giao Gate A. G2 sẽ dùng bộ xác minh cặp để kiểm tra lại phương án trên snapshot mới trước phê duyệt, cùng lưu trạng thái, consent và khôi phục. SLA thiếu mẫu lịch sử hoặc nằm giữa hai bước có SOC thay đổi được báo unknown. Cửa sổ hiện bao phủ mọi cam kết hiệu lực có thể cạnh tranh trong cohort đã chụp. Các bước 15/30/60 phút và 5/10 điểm phần trăm là ngân sách tìm kiếm theo cấu hình.

**G6B final remediation (27/11) — STOP — WAITING_FOR_TECH_LEAD_FINAL_ACCEPTANCE.** Tech Lead đối chiếu ba ca hồi quy và checksum của candidate cuối để ra quyết định nghiệm thu. Báo cáo G6B (lưu local, không kèm PR)

**G6B — READY_FOR_FINAL_ACCEPTANCE.** Tech Lead thực hiện review nghiệm thu độc lập trên Báo cáo G6B (lưu local, không kèm PR) và verification-bundle.zip (lưu local, không kèm PR). Không triển khai G7, không commit/push/merge khi chưa có quyết định mới của Project Owner và Tech Lead.

1. **Human — việc duy nhất còn lại để đóng Phase 1:** chỉ thị P1-14 khi muốn đóng. Tuỳ chọn trước đó: giao reviewer
   (Codex) đối chiếu sổ quyết định §1.5 với chỉ thị 25/11 (chỉ đọc, không chặn). C-1 commit là chỉ thị riêng (nên cân
   nhắc trước hoặc cùng lúc đóng vì tài liệu chưa commit có rủi ro mất — §1.7).
2. **Cross-branch — Human cần quyết:** X-02 đã xong, xem `CROSS_BRANCH_INDEPENDENT_REVIEW.md` §1/§3/§4/§9. Giao (hoặc chưa giao) remediation **S02** fork mất hard-pending interlock, **S03** event timeline mất sau safety ack, **W01** WHY gọi minimum60kW là approved dù actual approved39kW; xác nhận phạm vi exception sửa lõi an toàn frozen. Sau remediation, review lại phản ví dụ trước khi port G1/WHY. Chọn port BE–FE theo component/contract nền core (báo cáo §6–§7), bảo toàn safety_holds/safety_pending và decision_lock ở approval. Không merge/cherry-pick tự động; claim merge ref develop cũ kéo lại code đã bị ancestry bác bỏ. H-1…H-5 chưa được coi là duyệt bởi báo cáo.
3. **Không Agent nào có việc implementation đang giao.** R-1…R-6 DEFERRED, chưa giao (registry §6.1). Không tự triển khai, không tự sửa
   header ADR, không commit / push / merge / deploy.
4. **Nếu Human đóng Phase 1:** Agent được giao ghi `CLOSED` vào §1.3 P1-14 và §1.11; lập kế hoạch Phase 2 theo G-auto
   (chỉ kế hoạch, implementation chưa duyệt).

### 1.11 Nhật ký checkpoint

- **03/12 21:55 +0700, Gemini, `bc1bae1`** — `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Đóng remediation hẹp R1–R2 sau review độc lập G6-C.2 v1 @ `debd8ab`: `eval/run_eval.py` fail thực thi exit `2` khi dataset rỗng/hỏng hoặc có exception (tách khỏi ngưỡng chất lượng `--strict` exit `1`), hợp nhất `--smoke` + `validate_report` + `snapshot_default_report`/`verify_default_report_unchanged` (bảo vệ `eval/results/report.md` cả khi có mặt lẫn clean-checkout vắng mặt) dùng chung giữa `.github/workflows/ci.yml` và `eval/tests/test_eval_scripts.py`, và ghi nhận chênh lệch clean-mirror **40 findings / 8 tài liệu** cho G6-C.3. Kiểm chứng: focused `11 passed` (`22.17s`), `make eval-test` `30 passed` (`54.01s`), CI smoke PASS, negative probe 10/10 exceptions → exit `2` + rejected, clean-checkout absence probe PASS, Ruff/`ci.yml` YAML/`git diff --check`/evidence SHA-256 PASS. Cập nhật [PRODUCT_FINALIZATION_G6C2_REPORT.md](PRODUCT_FINALIZATION_G6C2_REPORT.md) §11, nhả khoá §1.9 và dừng trước G6-C.3.

- **03/12 21:38 +0700, Gemini, `bc1bae1`** — `G6_C2_READY_FOR_REVIEW` · `HANDOFF_READY`. Hoàn tất G6-C.2 technical cleanup (F04 `.dockerignore`/`Dockerfile`/CI `docker-smoke` + staged image runtime smoke + `tests/test_docker_packaging.py`; R08 chuẩn bị dời `src/simulator/viewer/chargepilot-replay.html` + CLI export `/tmp` + giữ tạm public path chờ Human; R09 xoá 5 SVG mặc định; R11 `Makefile`/`scripts/setup.sh`; F01/F02 nâng cấp `eval/tests/test_eval_scripts.py` chạy thật offline + giữ CI boundaries + bỏ `Stub backlog`; F06 `scripts/check_docs.py --product/--all` + `tests/test_check_docs.py` + 26 lỗi docs cũ bàn giao Hydrogen; F05/E01–E09/R10 đối chiếu 12/12 G6-B + G5 + frozen SHA-256 & bảng quyết định). Full backend `1115 passed`, `eval/tests` `26 passed`, minimal simulator `180 passed`, frontend `107 passed` + Turbopack `18/18`, Ruff `269 files`, OpenAPI/offline eval/guidebook docs/`git diff --check` PASS; local `docker build` `NOT_RUN` (không có Docker daemon). Lưu [PRODUCT_FINALIZATION_G6C2_REPORT.md](PRODUCT_FINALIZATION_G6C2_REPORT.md), nhả khoá §1.9 và dừng trước G6-C.3.

- **03/12 21:10 +0700, Codex, `bc1bae1`** — `G6_C1_AUDIT_READY_FOR_REVIEW` · `HANDOFF_READY`. Lưu [G6C_CLEANUP_MANIFEST.md](G6C_CLEANUP_MANIFEST.md), kiểm docs và scope, đóng hai việc G6-B, nhả khoá.

- **03/12, Codex, `bc1bae1`** — manifest hoàn tất quyết định về docs, CI, test, evidence và deliverables. Kiểm profile simulator PASS. Backend venv cục bộ còn psycopg và psycopg-binary ngoài pin, giữ nguyên môi trường. Hai thư mục AI-4 evidence local-only được đánh dấu cần rà manifest trước khi bỏ raw trùng.

- **03/12, Codex, `bc1bae1`** — truy vết tài nguyên: Replay HTML trong public còn caller CLI simulator nên đề xuất chuyển kèm caller. Ba nhóm evidence lịch sử còn test checksum/golden. `trace_revision()` gọi Git, là rủi ro riêng khi chạy Battle trong image thiếu Git metadata.

- **03/12, Codex, `bc1bae1`** — audit phát hiện `.dockerignore` loại frozen baseline mà `/simulation/benchmark` đọc. Smoke Docker chỉ gọi `/health` và `/ready`. Sẽ đề xuất kiểm tài nguyên trong image và endpoint khi có duyệt, chưa đổi Docker/CI.

- **03/12, Codex, `bc1bae1`** — đóng hai việc housekeeping: ghi nghiệm thu độc lập G6-B và build 18/18, chỉnh đúng một ký tự newline EOF trong `comparison.md`.

- **03/12 21:05 +0700, Codex, `bc1bae1`** — tiếp nhận G6-C.1 theo phân công Human. Khớp 69 tracked + 6 untracked với bàn giao, đối chiếu 5 blob tại mirror G6-B và 12 SHA-256 lượt đo.

- **03/12, Codex, `bc1bae1`** — `G6_B_BLOCKED` · `HANDOFF_READY`. Hoàn tất parity, 1108 backend, 6 AI-1, 180 simulator, 107 frontend và các cổng tĩnh. Build mặc định còn chặn bởi quyền bind TCP loopback. Lưu [báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md), nhả khoá và bàn giao reviewer.

- **03/12, Codex, `bc1bae1`** — B5: hoàn tất 5 persona và 1 credential candidate. P95 Live khi Battle −25,4%, Battle p50 −43,4% và CPU −36,6%. Đã ghi comparison và manifest.

- **03/12, Codex, `bc1bae1`** — B3: sửa trace readback hẹp trong runner và adapter. Ruff hai tệp đạt, 14 test tập trung đạt. Cần chạy ngoài sandbox vì asyncio mặc định bị treo khi chờ worker AnyIO, trong khi harness uvloop hoạt động.

- **03/12, Codex, `bc1bae1`** — B2: trace readback chi phối chi phí, phương án và giới hạn đo đã ghi trong [báo cáo G6-B](PRODUCT_FINALIZATION_G6B_REPORT.md).

- **03/12, Codex, `bc1bae1`** — `G6_B_BASELINE_COMPLETE`: 5 persona + 1 credential đã lưu, harness và mã sản phẩm G6-A chưa đổi. Bắt đầu B2.

- **03/12 20:09 +07, Codex, `bc1bae1`** — nhận quyền G6-B sau nghiệm thu G6-A v2. Khóa Gemini đã nhả, bắt đầu B1.

- **03/12, Gemini, `bc1bae1` (G6-A v2 — `G6_A_READY_FOR_REVIEW` · `HANDOFF_READY`).** Hoàn tất R1–R4 trên nền working tree Codex (delta Gemini đúng 9 tệp), chạy đủ §8.1–§8.6 PASS (`98` targeted gồm `3/3` R1 & `6/6` R2, `1108` backend, `180` minimal simulator, `107` frontend Vitest, lint/typecheck/default Turbopack `18/18`, Ruff `265` files, OpenAPI/TS parity, `check_docs.py`, `git diff --check`, smoke persona harness), hoàn thiện [PRODUCT_FINALIZATION_G6_REPORT.md](PRODUCT_FINALIZATION_G6_REPORT.md) và nhả khóa §1.9 chờ nghiệm thu độc lập.

- **03/12, Gemini, `bc1bae1` (Takeover G6-A v2).** Tiếp nhận khóa từ Codex (16:12 +07, Human duyệt sau khi Codex hết quota/dừng). Đối chiếu `feature/demo-showcase` tại `bc1bae1` (RECOVERABLE so với `bb8c4a9`) + 62 tệp tracked & 4 mục untracked của Codex; bảo toàn nguyên trạng và bắt đầu khắc phục R1–R4.

- **03/12, Codex, `bb8c4a9`.** Đối chiếu working tree với mirror G5 `599050e`, lưu baseline diff và tiếp nhận khóa G6-A.

- **03/12, Codex, `bb8c4a9`, R13 — `HANDOFF_READY`.** Xác nhận RED/GREEN của reconnect probe. 37 test tập trung, 107 test frontend, lint, typecheck và default Turbopack build, docs và diff check đạt. Đối chiếu phạm vi xác nhận 4 tệp, 0 tệp ngoài phạm vi. Bàn giao review độc lập tại G5. [Báo cáo G5](PRODUCT_FINALIZATION_G5_REPORT.md)

- **03/12, Codex, `bb8c4a9`, G5 v3 — `HANDOFF_READY`.** Tiếp nhận khóa lúc 14:25 +07, nhả lúc 14:39 +07. Baseline 99/99, bảy probe RED trước sửa, 36 test tập trung và 106 toàn bộ frontend đạt sau sửa. Lint, typecheck, `next build` Turbopack 18/18 route, docs và diff đạt. Kiểm phạm vi ghi nhận 22 tệp delta, 0 tệp ngoài phạm vi. [Báo cáo G5 v3](PRODUCT_FINALIZATION_G5_REPORT.md)

- **03/12, Gemini, `bb8c4a9` (Product Finalization G5 v2 Targeted Frontend Remediation R1–R8 hoàn tất · `G5_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Khắc phục trọn bộ 8 findings R1–R8 từ nghiệm thu độc lập G5 v1 của Tech Lead tại mirror `74d667e` (không sửa backend/OpenAPI/simulator/renderer/config/deps/CI): (R1) tách chế độ chỉ đọc (Operator `station`, `approvals/blocked|log`; Resident `plan`/`profile`/`notifications` chỉ đọc; `Battle Mode`) khỏi interaction freeze, chỉ giữ clock hold trên quy trình tương tác (`copilot`, `approvals/pending`, Resident `chat`, `book`, sửa/huỷ lịch, phản hồi HITL/thương lượng, `interactionBusy`) và giải phóng ngay khi rời khỏi; (R2) ràng buộc `arrival_time < deadline` (kể cả qua nửa đêm) + validate theo giờ trạm trong `ResidentBookingForm`; (R3) khoá đóng/input/giữ lịch cũ khi pending trong `ChangeBookingDialog` và audit guard các view mutation; (R4) hiển thị `alternatives` (yêu cầu re-quote), `certainty="conditional"` (số chờ duyệt không lộ PII), `reasons`/`assumptions`; (R5) hiển thị tiến độ sạc thực tế (`soc_estimate` null-safe, `delivered_grid_kwh` tách điện pin) trong `ResidentPlanView`; (R6) khôi phục cursor pagination `"Tải thêm"` cho Guard-blocked & Decision Log trong `OperatorApprovalsView`; (R7) live polling `4s` cho các view chỉ đọc khi `liveReady` (không tạo WS thứ 2) và trạng thái tải/trống/lỗi/cũ rõ ràng; (R8) hiển thị đủ 5 trạng thái kết quả HITL (`approved+executed`, Guard chặn lần 2, chờ xác nhận, `rejected`, `expired`) cùng chi tiết công suất/khung hiệu lực/lý do. Kiểm chứng cuối: ESLint (`0/0`), TypeScript (`0`), full frontend **`22 files / 99 passed`** (`5.85s`), default Next.js 16.4.6 Turbopack build (`18/18` routes), `check_docs.py`, `git diff --check` PASS; browser smoke `NOT_RUN` (`NO_BROWSER_EXECUTABLE`); backend/simulator `NOT_RERUN — backend unchanged`. Bổ sung mục G5 v2 vào [PRODUCT_FINALIZATION_G5_REPORT.md](PRODUCT_FINALIZATION_G5_REPORT.md), nhả khoá §1.9 và dừng tại G5 v2.

- **03/12, Gemini, `25e7f15` (Product Finalization G5 hoàn tất · `G5_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Ghi nhận Tech Lead đã nghiệm thu PASS G4 v2 tại mirror `a7feeb9` (`116/116` frontend tests, lint/typecheck/Turbopack build PASS; backend/simulator giữ nguyên baseline G4 v1 `1123`/`180`; browser smoke `NOT_RUN`). Hoàn tất toàn bộ G5.1–G5.9: đưa `InteractiveShowcase` Live-only lên `/` làm ứng dụng frontend duy nhất (loại Replay/Experiment/static traces/manual incident injection), hợp nhất đầy đủ luồng Resident (`ResidentPhonePanel`: Trợ lý, Đặt lịch độc lập LLM, Lịch sạc + `ChangeBookingDialog` + huỷ, Thông báo + AI-1 `NegotiationCard` + phê duyệt, Hồ sơ) và Operator (`OperatorControlPanel`: Trạm & Lịch, Duyệt HITL + Guard chặn + Nhật ký, AI Copilot scoped + Battle Mode G4 v2) dùng scoped role sessions & `useApiClient()`, xoá hoàn toàn `components/demo/` & `lib/demo/`, retire 14 route cũ thành lightweight `redirect("/")`, tinh gọn bộ test frontend (`27 -> 22` files, `92 passed`). Kiểm chứng cuối: focused `7 files / 30 passed` (`2.56s`), full frontend **`22 files / 92 passed`** (`5.34s`), ESLint (`0` errors/`0` warnings), TypeScript (`0`), default Turbopack build (`18/18` routes), source search, `check_docs.py`, `git diff --check` PASS; browser smoke `NOT_RUN` (thiếu browser executable); backend/simulator `NOT_RERUN — backend unchanged`. Xuất [PRODUCT_FINALIZATION_G5_REPORT.md](PRODUCT_FINALIZATION_G5_REPORT.md), dọn trailing blank line cuối `PRODUCT_FINALIZATION_G4_REPORT.md`, nhả khoá §1.9 và dừng tại G5.

- **03/12, Gemini, `25e7f15` (Product Finalization G4 v2 Targeted Frontend Remediation hoàn tất · `G4_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Khắc phục trọn bộ R1–R3 từ nghiệm thu độc lập G4 v1 của Tech Lead trên mirror `778457f` (Backend Battle Architecture ACCEPTED; không sửa backend): (R1) `canOpenBattle` yêu cầu `liveActionReady && !interactionBusy` ở cả nút và `handleOpenBattle`; (R2) `battleModalOwner: { generation, attemptId } | null` tự xoá khi mất xác minh/WS/role/session (không tự mở lại sau re-login/reconnect) + `ownerGeneration` & `getDemoRoleSession("operator")?.generation` guard trong `BattleModeModal` cho cả catalog & Battle run + xử lý 401/403 theo đúng generation; (R3) tách `Đang sạc` (`powerKw > 0`) / `Đang cắm` / `Đang chờ`, highlight KPI đối xứng Pareto cho `MT2`/`MT4` và bỏ `%` khi `L.energyCostVnd <= 0`, playback theo elapsed real-time (`1x..60x = 1..60 phút/s`), hiển thị `Chi phí tích lũy` theo frame hiện hành. Kiểm chứng G4 v2: focused `2 files, 7 passed` (`4.55s`), full frontend **`27 files, 116 passed`** (`7.72s`), ESLint/TypeScript/default Turbopack build (`18/18` routes)/`check_docs.py`/`git diff --check` PASS; backend/simulator/OpenAPI/Ruff `NOT_RERUN — backend unchanged` (giữ baseline G4 v1 PASS của Tech Lead @ `778457f`). Cập nhật [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md) §15, hoàn thiện mục nghiệm thu độc lập Tech Lead @ `a97b573` trong [PRODUCT_FINALIZATION_G3_REPORT.md](PRODUCT_FINALIZATION_G3_REPORT.md), nhả khoá §1.9 và dừng tại G4 v2.

- **03/12, Gemini, `25e7f15` (Product Finalization G4 hoàn tất · `G4_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Triển khai hoàn chỉnh Independent Battle Mode & Dynamic Policy Selection: `src/services/battle_service.py` + `POST /api/v1/demo/battle` (chạy 2 simulator tách biệt hoàn toàn với Primary Live Runtime trên cùng workload/config/tariff/seed/incidents, `strict_incidents=True`, `sourceKind="battle"`, xác minh 4 hash đối chứng, chia sẻ `_run_slot` 429 `Retry-After: 2`, `Cache-Control: no-store`), phát hiện động Battle scenarios & PolicyRegistry (từ chối kịch bản Interactive 404 & policy trùng/không hợp lệ 422), `BattleModeModal.tsx` + `battleClient.ts` + nút `⚔️ Battle Mode` trên Operator Live Workspace (Config -> Executing -> Dual 3D đồng bộ + `BattleKpiModal`, không tự chạy khi mở/đổi dropdown, chống double-click & late response, không chạm Live WS/Clock/DB), đồng bộ `openapi.json`/`schema.d.ts`. Kiểm chứng cuối: focused backend `3 passed` (`1.61s`), focused frontend `2 files, 5 passed` (`4.54s`), full backend **`1123 passed, 0 failed, 0 skipped`** (`210.78s`), simulator **`180 passed`** (`7.97s`), frontend **`27 files, 114 passed`** (`8.11s`), ESLint/TypeScript/Turbopack build (`18/18` routes)/ruff (`277 files`)/OpenAPI/docs/`git diff --check` PASS, real-backend smoke (isolated SQLite + `typical_day` lifespan + `hybrid_evening` `B0 vs M3a` & `hybrid_power_drop` `M2b vs M3a`, `4.63s`/lượt, Live DB/Clock nguyên trạng) PASS; `0` byte trên vùng cấm; PostgreSQL/Docker/Live LLM/Browser E2E `NOT_RUN`. Xuất [PRODUCT_FINALIZATION_G4_REPORT.md](PRODUCT_FINALIZATION_G4_REPORT.md), cập nhật `config/README.md` & `docs/FEATURE_REGISTRY.md`, nhả khoá §1.9 và dừng tại G4.

- **03/12, Gemini, `25e7f15` (Step 0 — Takeover G4 & đóng checkpoint G3).** Nhánh `feature/demo-showcase` sạch tại `25e7f15`. Ghi nhận kết quả nghiệm thu độc lập G3 của Tech Lead trên mirror `a97b573` (PASS — backend 1120, simulator 180, frontend 112, Turbopack build/lint/typecheck/ruff/docs/OpenAPI PASS, 24h `typical_day` & cross-layer clock hold smoke đạt; kết quả do Tech Lead chạy, Gemini chưa tự chạy lại G3) và tiếp quản khoá chỉnh sửa G4 theo ủy quyền Chủ dự án.

- **03/12, Codex, `437bbb2` + working tree G2 v3.** Hoàn tất R1–R3. Tự kiểm 12 ca tập trung, 112 ca frontend, lint, typecheck và build Webpack đều đạt. Build mặc định Turbopack bị giới hạn mở cổng worker CSS. Ghi kết quả ở báo cáo G2 §13, nhả khoá và dừng tại G2.

- **03/12, Gemini, `437bbb2` (Product Finalization G2 v2 Targeted Remediation hoàn tất · `G2_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Đóng đủ 7 finding P1-01..P1-04, P2-01..P2-03 từ review độc lập mirror `ad52138`: (G2-R1) `acquire_clock_hold()` tôn trọng `_read_clock_paused`, freeze tại 1 target boundary duy nhất trước `simulator.step()` với rollback an toàn, `clock_status()` trả `simulator.now` khi `safety_hold`; (G2-R2) tách `sourceMode` khỏi `part` để Resident tương tác thật trên Live với resident JWT và ẩn bar Operator-only, viết lại `useDemoClockFreeze` (per-activation hold/token, deadline watchdog, heartbeat timeout, late-response cleanup), thêm `InteractionBusyProvider` chặn đóng/đổi role/logout khi booking/negotiation mutation đang chạy, sửa `handleLogout()` release đúng session trước khi clear; (G2-R3) sửa quick-fill qua nửa đêm (`arrivalDay` + `dayForHHMM`) và thêm `useLiveClockStatus` cho Workspace. Xác minh cuối: backend **`1114 passed, 0 failed, 0 skipped` (`214.47s`)** (gồm AI-1 scan, AI-4 WHAT-IF+HOW-TO 9 nhánh và Hard Safety khi frozen), simulator **`180 passed` (`8.58s`)**, frontend `lint`/`typecheck`/`111 passed`/`next build` PASS, ruff/format/docs/OpenAPI PASS; PostgreSQL/Docker/Live LLM/Browser E2E `NOT_RUN`. Cập nhật [PRODUCT_FINALIZATION_G2_REPORT.md](PRODUCT_FINALIZATION_G2_REPORT.md) §12, nhả khoá §1.9 và dừng tại G2 v2.

- **03/12, Gemini, `437bbb2` (Product Finalization G2 hoàn tất · `G2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`).** Hoàn tất G2-A..G2-K: `SimulationClock` monotonic + ref-counted hold leases (`src/services/simulation_clock.py`), tích hợp `StationRuntime` & `control_loop.py` (chặn time progression khi interaction-frozen nhưng giữ booking/replan/AI-1/AI-4/safety & cô lập fork/benchmark), API `/api/v1/demo/clock*` + `openapi.json`/`schema.d.ts`, đồng bộ `_turn_context()` và Live Demo UI (`StationClockContext`, `useDemoClockFreeze`, `DemoAssistantDrawer`, `DemoWorkspace`, `BookingControls`, `ChatPanel`, `NegotiationCard`). Kết quả kiểm chứng: backend **`1109 passed, 0 failed, 0 skipped` (`206.15s`)**, simulator **`180 passed` (`8.11s`)**, frontend `lint`/`typecheck`/`107 passed`/`next build` PASS, ruff/format/docs/OpenAPI PASS; PostgreSQL/Live LLM/Browser smoke `NOT_RUN`. Xuất [PRODUCT_FINALIZATION_G2_REPORT.md](PRODUCT_FINALIZATION_G2_REPORT.md), cập nhật `README.md`, nhả khoá §1.9 và dừng tại G2.

- **02/12, Gemini, `437bbb2` (G1 v3 Targeted Final Remediation hoàn tất · READY_FOR_REVIEW · HANDOFF_READY).** Đóng toàn bộ 6 finding T1–T6 từ nghiệm thu độc lập mirror `61b029f`: (T1) pure `build_station_cabinets`/`build_station_scenario` tại `src/simulator/hybrid_station.py`, dùng `Scenario` thật và validate `FixedBudgetCoordinator.output_kw` bằng `effective_limits` + `valid_kw` trong `src/services/hybrid_planner.py` (`catalog.py` truyền `station_config`, RED `9 failed` → GREEN `90 passed`); (T2) sửa discovery invariant theo `Settings` default thật; (T3) tách test độc lập `test_explicit_deadline_refusal_independently_invalidates_extension_options`; (T4) sửa pre-state hợp lệ `200 kW` + positive/negative controls tại `tests/test_guard/test_physical.py`; (T5) thêm `make eval-test` biệt lập (`26 passed in 50.42s`) và cập nhật `README.md`; (T6) sửa doc endpoint `/api/v1/catalog/stations` tại [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md) §8 & thêm §12. Xác minh cuối: backend **`1102 passed, 0 failed, 0 skipped` (`204.43s`)**, simulator **`180 passed` (`8.31s`)**, ruff/format/docs/OpenAPI/`git diff --check` PASS, frontend tái dùng kết quả G1 v2 (không đổi source/contract), PostgreSQL & Live LLM `NOT RUN`. Nhả khoá §1.9 và dừng tại G1.

- **02/12, Gemini, `437bbb2` (G1-R2A Test Suite Consolidation hoàn tất · READY_FOR_REVIEW · HANDOFF_READY).** Thực hiện chỉ thị Project Owner bổ sung G1-R2A: audit toàn bộ test suite (`KEEP` / `CONSOLIDATE` / `REFACTOR` / `MOVE TO EVAL` / `REMOVE`), chuyển 3 suite eval/tooling (`26` test) sang `eval/tests/`, loại bỏ 8 stub skip T2.3 và assertion trùng lặp/hằng số tầm thường, hợp nhất các cụm test AI-1/G2/WHY/Unified Copilot/Recommendation chồng lấn và tối ưu bcrypt/JWT fixture trong `test_copilot.py`. Kết quả sau tinh gọn: `tests/` giảm từ `82` file (`26,797` dòng, `1,154` collected / `1,146 passed, 8 skipped`, `290.35s`) xuống `73` file (`25,011` dòng, **`1090 passed, 0 failed, 0 skipped`**, **`208.56s`** — nhanh hơn `-81.79s` / `-28.2%`), giữ nguyên toàn bộ safety/privacy/architecture/contract invariants và `0` thay đổi thêm tại `src/`. `eval/tests/` đạt `26 passed` (`57.05s`), simulator `180 passed` (`9.03s`), frontend `typecheck`/103 tests/`lint`/`build` PASS, ruff `src/ tests/ eval/tests/` clean, `export_openapi.py --check` & `check_docs.py` PASS. Cập nhật §1.3, §1.4, §1.8–§1.11, [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md) và nhả khoá tại §1.9; dừng tại G1.

- **02/12, Gemini, `437bbb2` (G1-R1..G1-R4 hoàn tất · READY_FOR_REVIEW · HANDOFF_READY).** Hoàn tất toàn bộ remediation G1 trên `feature/demo-showcase` (`437bbb2` + working tree Codex G1 v1): G1-R2 phân loại và xử lý toàn bộ backend regressions (`historical` -> explicit 4-port `load_4port_fixture()`, `product`/`generic` -> `hybrid_9port`/dynamic, `contract` -> schema mới), full backend suite PASS (`1146 passed, 8 skipped`, 290.35s); cập nhật 4 historical 4-port evals (`ai1_g4`, `ai4_g3`, `what_if`, `why`) nạp explicit 4-port fixture và đồng bộ `station_config_sha256` với canonical G0 (`47a83f68...`), sau cập nhật hash ở `eval/ai1/run_g4_eval.py` đã re-run script G4 (`40/40` blind NL offline, `B2 22/25`) và re-run 2 test file liên quan (`test_ai1_g4_evaluation.py` + `test_hotfix_demo.py`: `12 passed`). G1-R3 tách mô tả synthetic `hybrid_evening` khỏi Replay Hero (`config/demo/s9.yaml` + `DemoTraceCollector`), tái sinh `frontend/openapi.json` + `schema.d.ts`, hoàn thiện `DemoLiveAdapter`/`demoConnection`/`DemoWorkspace` (`profileId` vs `stationId`, real `primaryPolicyId`, dynamic 7-port test), frontend `npm ci --offline && gen:api && typecheck && test && lint && build` PASS (`103` vitest, `18/18` routes). G1-R4 cập nhật `README.md`, `ARCHITECTURE.md`, tạo `config/README.md` và [PRODUCT_FINALIZATION_G1_REPORT.md](PRODUCT_FINALIZATION_G1_REPORT.md), chạy S9 Benchmark seed 42 (`workload_sha256=1c654803...`, `station_config_sha256=c59e194b...` khớp G0 `s9`), Replay S9 (1441 frames, shared `workloadHash`), Simulator (`180 passed`), agent/template evals (`55/55`, `10/10` offline), `ruff`/`OpenAPI`/`check_docs`/`dependencies` PASS; PostgreSQL & Live LLM ghi nhận `NOT RUN`. Nhả khoá §1.9, dừng tại G1.

- **02/12, Gemini, `437bbb2` (G1-R1 checkpoint).** Đã hoàn tất G1-R1: tách `validate_planning_config` thuần dữ liệu/registry vào `src/services/hybrid_planner.py`, bỏ import `src.simulator.core.algorithms.DC_MODELS` và bỏ khởi tạo `HybridStation`/`SimulatorScheduler` trong `src/services/catalog.py`; sửa key snapshot `s9` và kiểm thông báo lỗi profile/policy/parameter trong `tests/test_services/test_product_configuration.py`; bổ sung `_resolve_run_station` và validate explicit context trong `src/services/simulation_service.py`, `src/services/runtime.py`, `src/services/demo_scenario.py`; sửa ruff lint ở `src/api/{demo,routes}.py` và `catalog.py`. `test_architecture.py` + `test_product_configuration.py` = `79 passed`, `ruff check src/ tests/` PASS.

- **02/12, Gemini, `437bbb2` (tiếp quản Product Finalization G1 Remediation từ Codex).** Project Owner phê duyệt chuyển quyền triển khai G1 từ Codex (hết quota) sang Gemini trên `feature/demo-showcase` (`437bbb2` + working tree G1 v1). Đối chiếu kết quả mirror `ed46e4f` (`CHANGES_REQUIRED`) trên working tree cục bộ: ruff 3 errors + 4 files unformatted, frontend typecheck 9 errors (chưa chạy `gen:api`), backend full suite 128 failed / 1014 passed / 8 skipped (bao gồm 2 lỗi `test_product_configuration.py`, 1 lỗi `test_architecture.py`). Nhận khoá §1.9 để thực thi G1-R1 → G1-R4.

- **02/12, Codex, `16bf89c`, chuyển nhánh G0.** Chuyển sang `feature/demo-showcase` theo yêu cầu của Chủ dự án, đối chiếu thay đổi chưa commit theo §1.8 và nhả khoá checkpoint.

- **02/12, Codex, `16bf89c`, Product Finalization G0.** Đã thu hẹp danh mục về hai kịch bản hybrid, kiểm hồi quy legacy bằng fixture riêng, lưu `docs/handoff/g0-station-snapshots.json` và đối chiếu benchmark trước/sau. Kiểm backend, simulator và phạm vi diff đã chạy. Nhả khoá và bàn giao G0 để review.

- **01/12, Antigravity, `4ef8370` (Hotfix V2 Final Patch — Option-Negation Follow-up).** Đồng bộ review độc lập V3 của Tech Lead (V3 được chấp nhận đóng lỗi deadline/SOC; còn 1 finding P1 hẹp ở phủ định lựa chọn option). Tái hiện RED (`10 failed, 2 passed` trên 4 câu Tech Lead + biến thể ID/ordinal + service-level `option_selected`), tái sử dụng cùng cơ chế clause-scoped negation (`_clause_has_option_refusal` + `positive_option_ids -= negated_option_ids`) trong `src/services/copilot/negotiation_nl.py` cho cả 4 bộ khớp option và bảo toàn mệnh đề chọn dương độc lập (`"không chọn phương án 1, chọn phương án 2"`, `"Tôi không muốn phải chọn phương án 2, nhưng giảm còn 75% được"`). Chạy lại đủ Gate 1–4 PASS: Gate 1 `67 passed` (`16.85s`), Gate 2 `137 passed` (`94.40s`), Gate 3 G4 `48/48` (`0` dropped, B0/B1/B1+/B2 `0/9, 2/9, 6/9, 6/9`, Original `16/25`, Effective `16/25, 18/25, 22/25, 22/25`, safety/peer/privacy `0`, blind holdout `40/40` SHA-256 `ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`), Gate 4 `1268 passed, 8 skipped` (`224.16s`), `ruff check`/`ruff format --check`/`export_openapi.py --check`/`check_docs.py` PASS. Cập nhật [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md), nhả khoá tại §1.9 và dừng ở `HANDOFF_READY`.

- **01/12, Antigravity, `4ef8370` (Hotfix V2 Final Patch).** Tiếp quản lỗi P1 cuối cùng ở AI-1 G3 từ Codex theo CONDITIONAL GO của Tech Lead. Tái hiện RED (`14 failed, 10 passed` trên 24 test mới; `option_verified` sai trên cả nhánh mock LLM lẫn offline cho `"Tôi không muốn phải giảm xuống 50%"`), sau đó triển khai cơ chế clause-level masking & scoped negation dùng chung trong `src/services/copilot/negotiation_nl.py` cho cả deterministic parser và `_validate_and_harden_parsed`. Toàn bộ Gate 1–4 PASS: Gate 1 `56 passed` (`15.90s`), Gate 2 `126 passed` (`95.98s`), Gate 3 G4 `48/48` ablation (`0` dropped, B0/B1/B1+/B2 `0/9, 2/9, 6/9, 6/9`, Original `16/25`, Effective `16/25, 18/25, 22/25, 22/25`, safety/peer/privacy `0`, blind holdout `40/40` SHA-256 `ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`), Gate 4 `1257 passed, 8 skipped` (`222.53s`), `ruff check`/`ruff format --check`/`export_openapi.py --check`/`check_docs.py` PASS. Ghi [HOTFIX_V2_FINAL_PATCH_REPORT.md](HOTFIX_V2_FINAL_PATCH_REPORT.md), nhả khoá tại §1.9 và dừng ở `HANDOFF_READY` chờ Tech Lead nghiệm thu cuối cùng.

- **01/12, Codex, 4ef8370.** Đã ghi [báo cáo Hotfix V2](HOTFIX_V2_IMPLEMENTATION_REPORT.md) cùng bằng chứng Gate A/B, demo API và các bước kiểm cuối.

- **01/12, Codex, `4ef8370`.** Gate B: 100 test G2/G3/G4 và negotiation PASS trong 96,31 giây.

- **01/12, Codex, `4ef8370`.** Gate A: base có 3 RED và 7 probe tái hiện. Candidate có 174 test backend và 2 test giao diện PASS.

- **01/12, Codex, `4ef8370`.** Đối chiếu worktree riêng và hai tài liệu đầu vào, nhận khoá Hotfix V2.

**30/11 (vòng 7 — Gate D / G4: Evaluation, Benchmark & Ablation), Antigravity (Senior Implementation Engineer).** Tiếp nhận `AI1_G3_V2_ACCEPTANCE_REVIEW.md` (Gate C PASS, GO G4). Tạo và đóng băng hash bộ blind NL holdout 40 câu độc lập `eval/datasets/negotiation_nl_blind_holdout.jsonl` (`sha256=ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`, 0 trùng lặp bộ regression 25 câu) trước khi đánh giá; xây harness tái lập `eval/ai1/run_g4_eval.py` (12 kịch bản × 4 nhánh `B0`/`B1`/`B1+`/`B2` = 48 lượt chạy đầy đủ trên simulator thật, phủ `SIM_M3a`/`SIM_B0`/`SIM_M3b`, 0 hàng bỏ qua; Demo 1 power-drop `106→45 kW` + AI-4 WHY + AI-1 + G2 + Guard + Dual-SLA; Demo 2 infeasible `0` rollout + external FR8 drift fail-closed `proposal_expired`; benchmark latency & live control-loop overhead); viết báo cáo khoa học `docs/ai1/AI1_G4_EVALUATION_REPORT.md` và 7 test tự động `tests/test_services/test_ai1_g4_evaluation.py`. Kết quả thực đo: Original SLA bất biến `16/25 (64,0%)` cả 4 nhánh; Effective SLA `B0 16/25 → B1 18/25 → B1+ 22/25 == B2 22/25 (88,0%)`; Oracle `P=100%/R=100%`; `0` safety/peer/privacy violations; blind NL holdout `40/40 (100,0%)` offline / `NOT_RUN` live LLM; live loop overhead `+9,20 ms` p50 / `+17,00 ms` p95. Toàn bộ cổng kiểm chứng sạch đạt (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.139 passed, 8 skipped, 0 failed** (`238,00 s`) trên clean export, 75/75 FE Vitest, FE lint/typecheck/build, ruff (267 file), OpenAPI, docs, offline eval 55/55; `0` byte sửa đổi trên mã production G0–G3/Optimizer/Guard/AI-4/FE/`config/negotiation.yaml` (`auto_trigger_enabled: false`). **HANDOFF_READY**, đã nhả khoá và dừng lại chờ Tech Lead nghiệm thu Gate D (G5 giữ hoãn).

**30/11 (vòng 6 — Gate C Remediation V2: C01a/C02a/C03a), Antigravity (Senior Implementation Engineer).** Tiếp nhận `AI1_G3_V1_REACCEPTANCE_REVIEW.md` (G0/G1, G2/B01b, C01–C03 gốc PASS; còn 3 mục hẹp C01a/C02a/C03a). Tái hiện 4/4 RED trước khi sửa, sau đó vá gọn trong duy nhất `src/services/copilot/negotiation_nl.py`: (C01a) tách predicate dùng chung `_option_satisfies_constraints` + `_derive_grounded_constraints` cho cả nhánh tất định, grounding LLM và invalidation (chặn chọn option thật vi phạm `latest_deadline`/`minimum_soc`), tách `desired_soc_values` vs `minimum_soc_values` theo vai trò ngữ nghĩa (chặn làm yếu/bỏ sót `desired` hoặc `minimum`); (C02a) bỏ catch-all `_ANY_SOC_RE`, che chắn báo cáo trạng thái (`Pin hiện tại 50%, tình hình thế nào?`), phủ định chấp nhận (`Không chấp nhận 50%`), câu hỏi (`phương án 1/2 có khả thi không?`) và yêu cầu động từ chọn tường minh cho option; (C03a) gắn ngày độc lập `DD/MM/YYYY` / `YYYY-MM-DD` trong cùng mệnh đề với giờ (`05/12/2026 lúc 07:30` → `2026-12-05 07:30+07`) và chặn biên `_MAX_RELATIVE_EXTENSION_MINUTES` + bắt `(ValueError, OverflowError)` cho `dời 99999999999999999999 phút`. Toàn bộ kiểm chứng sạch đạt (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.132 passed, 8 skipped, 0 failed** (`197,28 s`), 20/20 G3 (gồm 25/25 bộ hồi quy parser offline), 75/75 FE Vitest (19 tệp), FE lint/typecheck/build (Next.js 16.4.6 Turbopack), ruff (264 file), OpenAPI, docs, offline eval 55/55. Live LLM smoke & PostgreSQL cục bộ: Not run. **HANDOFF_READY**, đã nhả khoá và dừng lại chờ Tech Lead nghiệm thu Gate C trước khi sang Gate 4.

**30/11 (vòng 5 — Gate C Remediation C01–C03), Antigravity (Senior Implementation Engineer).** Tiếp nhận `AI1_G3_ACCEPTANCE_REVIEW.md` (B01b PASS; Gate C `CHANGES_REQUIRED` cho C01–C03). Tái hiện RED chân thực trước khi sửa (backend 5 failed/2 passed; frontend 3 failed/5 passed), sau đó đóng gọn C01→C02→C03 mà không sửa `negotiation_lifecycle.py` hay lõi đóng băng: (C01) `_extract_raw_evidence` + server-side NL grounding trong `_validate_and_harden_parsed` chặn mọi quyền/số/option LLM bịa với 0 rollout và 0 biến đổi version/option, vẫn giữ nguyên đường biểu mẫu cấu trúc đã xác thực và ngôn ngữ tự nhiên có căn cứ; (C02) phân tích toàn câu cho phủ định chọn phương án, chọn có điều kiện mâu thuẫn, mâu thuẫn giờ/pin, phủ định giá trị, `"chọn 75%"`, preferred vs latest time, `"pin không thấp hơn 75%"` và xoá chọn sẵn trên `NegotiationCard` sau phản hồi từ chối/mơ hồ; (C03) validate lịch dương ở cả backend & `frontend/src/lib/negotiationTime.ts` (chặn `2026-02-30` không `ValueError`/overflow, `07:00 == 07:00` không `+24h` và `allow_deadline_extension=false`, từ chối `06:55` sớm mơ hồ, chỉ qua đêm ở ca thật `23:55 -> 00:10`) + `ResidentProposal.server_now` tránh lệch đồng hồ trình duyệt khi mô phỏng chạy tua thời gian. Toàn bộ kiểm chứng sạch đạt (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.128 passed, 8 skipped, 0 failed** (187,30 s), 16/16 G3 (gồm 25/25 bộ hồi quy parser offline), 75/75 FE Vitest (19 tệp), FE lint/typecheck/build (Next.js 16.4.6 Turbopack), ruff (264 file), OpenAPI/TS, docs, offline eval 55/55. Live LLM smoke & PostgreSQL cục bộ: Not run (không có key/Postgres trên máy P-019). **HANDOFF_READY**, đã nhả khoá và dừng lại chờ Tech Lead nghiệm thu lại Gate C (chưa bắt đầu G4).

**30/11 (vòng 4 — B01b + Gate C / G3), Antigravity (Senior Implementation Engineer).** Tiếp nhận `AI1_G2_V2_ACCEPTANCE_REVIEW.md` (B01a PASS, G2 CONDITIONAL PASS, GO G3). Đóng hẹp B01b trước (RED 3/3 → GREEN 16/16 B01/B01a/B01b): xác định Tx2 commit hoàn toàn bằng trạng thái bền atomic + attempt/option/consent, không dùng trùng khớp `(target_soc, deadline)`, bảo toàn FR8 và fail-closed khi `APPROVED` có revision `applied`. Triển khai đầy đủ Gate C / G3 (không refactor G2, không sửa Optimizer/Unified Core/Global Guard/AI-4): NL parser C06 (`negotiation_nl.py` + `prompts/negotiation_parser.md`), tri-state permissions, preference invalidation + CAS version bump, kiểm chứng đơn ứng viên `<= 1` rollout, `LLM_FALLBACK` + structured fallback, REST `/counter-offer`, tool `copilot_negotiation` chỉ cho cư dân trên LangGraph `/api/v1/chat`, đồng bộ OpenAPI/TS, thẻ `NegotiationCard.tsx` nối vào `/resident/notifications` và `ChatAdvisory.tsx` (1 đường xác nhận duy nhất qua G2 `/approve`), và holdout NL `eval/datasets/negotiation_nl_holdout.jsonl` (**25/25 = 100,0%**). Toàn bộ kiểm chứng sạch đạt (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.121 passed, 8 skipped, 0 failed** (187,99 s), 70/70 FE Vitest (19 tệp), FE lint/typecheck/build (Next.js 16.4.6 Turbopack), ruff, OpenAPI, docs, offline eval 55/55. Live LLM smoke: Not run (không có API key trong sandbox). **HANDOFF_READY**, đã nhả khoá chờ Tech Lead nghiệm thu Gate C & xác nhận B01b.

**30/11 (vòng 3 — Remediation B01a), Antigravity (Senior Implementation Engineer).** Tiếp nhận `AI1_G2_REACCEPTANCE_REVIEW.md` (B02–B04 PASS, B01 gốc PASS, chỉ còn B01a delayed recovery qua deadline). Tái hiện RED trước khi sửa (`4 failed, 2 passed` — đúng `ValueError: Revised departure must follow current time and arrival`), sau đó xử lý phạm vi cực hẹp tại `src/services/copilot/negotiation_lifecycle.py` (không sửa simulator guard, không đổi Optimizer/Guard/AI-4/schema): phân nhánh `_sync_runtime_to_durable_booking` cho exact seed / terminal booking / already `DEPARTED` / past-deadline withdraw qua `HybridStation.remove_vehicle()` + `COMPLETED` + `control_loop.on_event` / active future `revise_vehicle_commitment`, bảo toàn quyết định FR8/cancel mới hơn và xác minh `_verify_booking_runtime_consistent` trước khi nhả barrier. Toàn bộ kiểm chứng sạch đạt (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.109 passed, 8 skipped, 0 failed** (181,67 s), 7/7 B01a PASS, 66/66 FE Vitest, FE lint/typecheck/build, ruff, OpenAPI, docs, offline eval 55/55. **HANDOFF_READY**, đã nhả khoá chờ Tech Lead nghiệm thu lần cuối Gate B.

**30/11 (vòng 2 — Remediation B01–B04), Antigravity (Senior Implementation Engineer).** Tiếp nhận `CHANGES_REQUIRED` từ `docs/ai1/AI1_G2_ACCEPTANCE_REVIEW.md`. Tái hiện 10/10 probe RED trước khi sửa, sau đó đóng tuần tự B01→B02→B03→B04: (B01) disambiguate Tx2 commit trước rollback, CAS theo proposal/version/revision attempt trong `repository.py`, fail-closed recovery barrier + startup reconciliation giữ safety core hoạt động; (B02) `subject_fingerprint` riêng booking subject thay global `booking_version`; (B03) canonical `booking_lock -> decision_lock()` ở persistence boundary + SQL CAS cho expire/supersede; (B04) `ResidentOption.patch_sha256` + bắt buộc `NegotiationApprovalRequest.patch_sha256` + recheck dưới khoá + phân biệt historical replay với current booking (`current_booking_commitment`, `superseded_by_later_revision`) + đồng bộ OpenAPI/TS. Kiểm chứng đầy đủ trên clean export (`scipy 1.18.1` / `HiGHS 1.12.0`): **1.102 passed, 8 skipped, 0 failed** (169,27 s), 66/66 FE Vitest, FE lint/typecheck/build, ruff, OpenAPI, docs, offline eval 55/55. **HANDOFF_READY**, đã nhả khoá chờ Tech Lead nghiệm thu lại Gate B.

**30/11, Antigravity (Senior Implementation Engineer).** Tiếp quản AI-1 từ Codex sau `CONDITIONAL PASS` G0/G1 (`AI1_G0_G1_ACCEPTANCE_REVIEW.md`). Xác minh R01 trên cả `8e62f8e` và working HEAD (đều PASS trong `.simulator` venv `scipy 1.18.1`, root cause là LP tie-breaking có sẵn ở fixture AI-4; `.env.example` và `check_docs.py` PASS). Triển khai hoàn chỉnh Gate B (G2) và đóng R02–R04: Alembic `0005`, DB partial unique active (`PROPOSED`/`APPROVED`) + consent idempotency, `NegotiationCoordinator` coalescing/backpressure/cooldown/supersede, `HybridStation` R02 queue filtering + `restore_from_physics_seed`, safe apply 1 đường duy nhất với fresh T2 paired reverify + `booking_lock -> decision_lock()` + 2-stage commit/rollback/reconcile + official `control_loop`/Guard replan, API resident/operator, đồng bộ OpenAPI/TS. Toàn bộ kiểm chứng đạt: 1.090/1.090 Python clean export (+8 forecast skip), 66/66 FE Vitest, FE lint/typecheck/Next build, ruff, OpenAPI, docs, offline eval 55/55. **HANDOFF_READY**, đã nhả khoá chờ Tech Lead review độc lập Gate B.

**29/11, Codex.** Đọc đầy đủ kế hoạch AI-1 và PDF SC-16. Bản v3 không có trong workspace, dùng contract chi tiết trong kế hoạch. Gate 0A PASS trên HEAD tích hợp thật. Nhận khoá Gate A.

**29/11, Codex.** Gate A PASS trên bản xuất sạch `8e62f8e` kèm diff AI-1. F01–F05 chuyển RED → GREEN, kiểm chứng snapshot, an toàn, revision và projection theo vai trò. 1.066 test Python và 66 test frontend đạt. Bàn giao và nhả khoá.

**27/11, Codex.** Xác minh SHA-256 bản vá Tech Lead, reverse apply check của V3 và 50/51 blob so với mirror (chỉ khác `.gitignore`), lưu nguyên bản ZIP/patch V3 và áp dụng B1/B2. Kiểm chứng ba fail-before, ba pass-after và 21 cổng đạt. Đóng gói evidence từ candidate cuối, giữ log thô trong vùng Git bỏ qua, nhả khoá chờ Tech Lead nghiệm thu.

**26/11, Carbon (vòng 3 — V3).** Tiếp nhận review độc lập `c519845` (`F01-R1`..`F01-R3` đơn lượt PASS, duyệt thiết kế V3 `APPROVED WITH CONDITIONS` cho `F01-R1-MT`/`F01-R2-MT`), lưu trữ patch vòng 2 `fff02f47...`, tái hiện fail-before `2 failed, 2 passed` và hoàn tất bản V3 qua `11/11` cổng backend (`861 passed + 8 skips`, tập con G6B `23 passed`), `7/7` cổng frontend và `2/2` Chromium smokes (`0` diff trên Core, `frontend/**` và `prompts/**`). Đóng gói `candidate.patch` + `verification-bundle.zip` mới, đặt `READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY` và nhả khoá. Báo cáo G6B (lưu local, không kèm PR)

**26/11, Carbon (vòng 2).** Tiếp nhận review độc lập `de82afe7` (F02–F04 PASS, mở lại `F01-R1`..`F01-R3`), lưu trữ patch vòng 1 `dab76e32...`, tái hiện fail-before `3/3` và hoàn tất khắc phục `F01-R1`..`F01-R3` + 4 đối chứng dương tính qua `11/11` cổng backend (`857 passed + 8 skips`), `7/7` cổng frontend và `2/2` Chromium smokes. Đóng gói `candidate.patch` + `verification-bundle.zip` mới, đặt `READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY` và nhả khoá. Báo cáo G6B (lưu local, không kèm PR)

**26/11, Carbon.** Tiếp quản G6B từ Codex sau review `CONDITIONAL PASS` (`2c72e2b`), bảo tồn patch `85ba2959...` và raw logs lịch sử, tái hiện fail-before và hoàn tất remediation G6B-F01–F05 qua `11/11` cổng backend, `7/7` cổng frontend và `2/2` Chromium smokes. Đóng gói `candidate.patch` + `verification-bundle.zip`, đặt `READY_FOR_FINAL_ACCEPTANCE · HANDOFF_READY` và nhả khoá. Báo cáo G6B (lưu local, không kèm PR)

**26/11, Codex.** Ghi Tech Lead APPROVED cho G5. Đối chiếu candidate G5 với local HEAD và nhận khoá G6B.

**26/11, Codex.** Targeted remediation G5–F01–F04 đã qua 10 cổng. Hai file recommendation thay đổi, 24 tests trước
remediation khớp byte và thêm 6 tests. Đã đóng gói bằng chứng, ghi READY_FOR_FINAL_ACCEPTANCE và nhả khoá.
Báo cáo và bundle (lưu local, không kèm PR)

**26/11, Codex.** Đã khôi phục checkpoint từ merged develop, ghi quyết định roadmap, triển khai G5 và xác minh patch cuối.
**HANDOFF_READY**, nhả khoá và dừng chờ Tech Lead. Báo cáo G5 (lưu local, không kèm PR)

| Thời điểm | Agent | Sự kiện |
|---|---|---|
| 2026-11-24 | Claude Code (opus-5-5) | HACP áp dụng; personal `CLAUDE.md` rút gọn quy tắc giao tiếp |
| 2026-11-24 | Claude Code (opus-5-5) | Audit chỉ đọc; Human duyệt Giai đoạn 1 có điều kiện |
| 2026-11-24 | Claude Code (opus-5-5) | P1-01…P1-10 viết xong; test chạy lại @ `ce23136` (604/8, 180, 30) |
| 2026-11-24 | Claude Code (opus-5-5) | P1-11 cơ chế chuyển giao |
| 2026-11-24 | Claude Code (opus-5-5) | Human: không commit trước review; tạo `AGENTS.md`; Claude dừng implementation, khoá tài liệu, giao P1-12 cho Codex |
| 2026-11-24 18:28 | Codex | *(khôi phục sau sự kiện)* P1-12 xong: chưa đủ điều kiện đóng, F1–F5. Không cập nhật HANDOFF (đúng quy tắc cũ) |
| 2026-11-24 19:04 | Claude Code (opus-5-5) | *(khôi phục sau sự kiện)* P1-12a tự audit backend ↔ simulator; không ghi HANDOFF vì khoá (audit dòng 8–9) |
| 2026-11-25 01:00 | Codex | *(khôi phục sau sự kiện)* P1-12c Re-review dừng ở cổng: checkpoint lệch (N1) |
| 2026-11-25 ~01:10 | Claude Code (opus-5-5) | P1-12d: khôi phục checkpoint §1.12, RCA, bổ sung §0 (Completion Checkpoint, phân loại sai lệch, escalation); nhả khoá |
| 2026-11-25 | Human | Xác nhận chưa giao Remediation trước đó; duyệt chính thức P1-12b |
| 2026-11-25 | Claude Code (opus-5-5) | Nhận khoá P1-12b. Git khớp §1.8 (HEAD `ce23136`, không file lạ) |
| 2026-11-25 | Claude Code (opus-5-5) | P1-12b xong: kiểm chứng F1–F5 (5 đúng, 0 bác, 3 bổ sung), sửa registry / sơ đồ / ADR README / CLAUDE / ARCHITECTURE / brief, tạo `REMEDIATION_PHASE1.md`; G1/G2 + check_docs PASS. **HANDOFF_READY**; nhả khoá, chuyển Codex (P1-12c) |
| 2026-11-25 | Codex (Independent Reviewer) | P1-12c tiếp tục và xong: checkpoint khớp `ce23136`; F1/F3/F4 RESOLVED, F2/F5 PARTIALLY_RESOLVED; Technical Acceptance FAIL, Formal Closure NOT_READY. Báo cáo `REREVIEW_PHASE1_RESULT.md` §R0–R9; 3 targeted tests mới đạt, check_docs PASS; không chạy toàn suite/CI/benchmark mới. Đã đồng bộ các mục trạng thái được cấp quyền, **HANDOFF_READY**, nhả khóa; bước tiếp: Human giao remediation tài liệu N2/N3/N4. |
| 2026-11-25 | Human | Duyệt Targeted Remediation N2 / N3 / N4 (chỉ tài liệu governance) |
| 2026-11-25 | Claude Code (opus-5-5) | Nhận khoá P1-12e. Git khớp §1.8 (HEAD `ce23136`, không file lạ) |
| 2026-11-25 | Claude Code (opus-5-5) | P1-12e xong: N2 hạ nhãn nguyên nhân (MT1 / MT2, REMEDIATION F2); N3 vẽ lại A (vòng thử lại), B (phạm vi gộp), C (đổi trạng thái trước sự kiện) theo source; N4 tiêu chí + phụ thuộc R-1…R-6. F1 / F3 / F4 giữ nguyên. G1 / G2, check_docs PASS; render Mermaid **blocker** (không có renderer). SHA-256 ở §1.4. **HANDOFF_READY**; nhả khoá, chuyển Codex |

| 2026-11-25 | Codex (Independent Reviewer) | Targeted Independent Re-review N2/N3/N4 sau P1-12e: snapshot 4/4 MATCH; source/test/baseline không đổi @`ce23136`; N2/N3/N4 RESOLVED, F1/F3/F4 tái sử dụng hợp lệ, F2/F5 đóng về governance. Mermaid CLI12.2.0 cài cache tạm và Chrome headless chạy với quyền được cấp: 5/5 render thành công, đã xem đủ5 ảnh; check_docs PASS. **Technical Acceptance PASS; Formal Closure NOT_READY**. Báo cáo hiện hành `REREVIEW_PHASE1_RESULT.md` §T0–T5 (bảng quyết định Human ở T4); không chạy suite/benchmark/CI, không duyệt ADR/commit/đóng Phase. **HANDOFF_READY**, đã nhả khóa; chuyển Human quyết định hoặc ghi hoãn và xác nhận closure. |
| 2026-11-25 | Human | Chấp nhận Technical Acceptance PASS; quyết Q1–Q4, D-3…D-6, C-3, G-auto, backlog R-1…R-6 (P0 / P1 / P2); C-1, P1-14 chưa cho phép |
| 2026-11-25 | Claude Code (opus-5-5) | P1-13: nhận khoá; Git khớp §1.8, SHA-256 4 tài liệu khớp §1.4 trước khi sửa |
| 2026-11-25 | Claude Code (opus-5-5) | P1-13 xong: sổ quyết định §1.5, registry §2 / §6 / §6.1, ADR README, C-3. Readiness READY_FOR_HUMAN_CONFIRMATION (§1.13). check_docs PASS; SHA-256 mới ở §1.13. **HANDOFF_READY**; nhả khoá |
| 2026-11-25 | Human | Giao cross-branch audit `feature/ai-4`, `feature/be-fe-integration` (chỉ đọc) |
| 2026-11-25 | Claude Code (opus-5-5) | X-01 xong: ai-4 READY_WITH_CONDITIONS, be-fe NOT_READY; tái hiện độc lập R01–R05 của ai-4 trên `ce23136`; test ai-4 864 đạt / be-fe 623 + 44 FE đạt (trên nền riêng); merge thử: ai-4 sạch, be-fe 9 file xung đột. Không đổi Technical Acceptance Phase 1. **HANDOFF_READY**; nhả khoá |

| 2026-11-25 | Codex (Independent Reviewer) | **X-02 xong, HANDOFF_READY**: chỉ local refs ce23136/4658b1f/b92e61a/68692ee; xuất git archive Temp, không fetch/merge/reset/commit. Baseline14 fail/2 pass cùng16 assertions; AI-4 targeted130 pass, oracle31/31+8/8 mutation, BF6 API pass. Probes reviewer xác nhận baseline fork33kW/live0, final đã giữ hold nhưng còn pending-fork33kW (S02), event timeline mất sau safe readback (S03), WHY minimum60/approved39 (W01). Bỏ kwargs safety mô phỏng conflict làm G1-F03 quay lại. G1/G2 CHANGES_REQUIRED; BF/cross-integration NOT_READY. Develop là ancestor core nên claim merge develop khôi phục code cũ bị bác. Báo cáo mới `CROSS_BRANCH_INDEPENDENT_REVIEW.md`; source/tài liệu nghiệm thu không đổi, nhả khóa; chuyển Human quyết remediation/port phạm vi rõ. |
| 2026-11-25 | Claude Code (opus-5-5) | D-01 audit tài liệu chỉ đọc xong (ghi "Checkpoint cần đồng bộ" vì X-02 giữ khoá) — chép vào đây ở lượt D-02 |
| 2026-11-25 | Claude Code (opus-5-5) | D-02 xong: 4 thành viên + template + 3 tác nhân AI định danh; ownership 192 tài liệu; RACI 13 nhóm; tự merge 8/8 PR, 0 review người; "Tech Lead" ba nghĩa; dòng `LiveStation` trong tài liệu simulator do commit `c801084` (LufkyMama) chèn; HD-8…HD-14. Đính chính X-01 theo X-02 (merge `develop` không khôi phục code). **HANDOFF_READY**; nhả khoá |
| 2026-11-25 | Claude Code (opus-5-5) | D-03 xong: thẻ sứ mệnh 4 thành viên, RACI, owner module / tài liệu, việc W-S02 / S03 / W01 / G1 / CT / BF / MT9 / DOC / GOV gắn X-02, phụ thuộc, HD-8…HD-14 (PROPOSED; HaiVuu cần xác nhận). Không giao việc, không đổi ownership. **HANDOFF_READY**; nhả khoá |

### 1.12 Bản ghi khôi phục sau sự kiện (2026-11-25, Claude Code) — Remediation và nguyên nhân lệch checkpoint

Bản ghi này **tái dựng từ bằng chứng chỉ đọc**, không phải báo cáo do Agent làm việc lúc đó viết.

**Bằng chứng đã kiểm (25/11):**
- Git: branch `feature/unified-core`, HEAD `ce23136`, `git status --short` = danh sách §1.8. Không có commit mới.
- Thời điểm sửa cuối: mọi tài liệu Phase 1 ≤ 24/11 18:20:36 (`REVIEW_PHASE1.md`); `REVIEW_PHASE1_RESULT.md` 18:27:49;
  sau đó chỉ có `AUDIT_BACKEND_SIMULATOR_ALIGNMENT.md` (19:04) và `REREVIEW_PHASE1_RESULT.md` (25/11 01:00).
- Nội dung: registry vẫn ghi I-2 (F14) "chưa thấy test", I-3 (F10) "chưa tìm thấy test riêng" — đúng điều F4 yêu cầu
  sửa; `CLAUDE.md` / `ARCHITECTURE.md` vẫn ghi 9 bảng (F4: thực tế 10).
- Log prompt `.ai-log/session.jsonl` (Claude, repo này): sau 24/11 18:19 chỉ có câu hỏi optimizer (18:48), yêu cầu audit
  backend ↔ simulator (18:59), và yêu cầu này (25/11 01:06). Không có yêu cầu Remediation. Không tìm thấy file phiên
  Codex để đối chiếu. `git worktree list`: không worktree nào chứa tài liệu sửa sau review.

**Trạng thái F1–F5:**

| F | Nội dung review | Đã xử lý? | Chuyển thành |
|---|---|---|---|
| F1 | Baseline bỏ 40/160 sự cố (A05), trộn kịch bản legacy | Không có bằng chứng | Đề xuất task kỹ thuật riêng: dataset nghiệm thu sự cố (ngoài Phase 1, chưa giao) |
| F2 | "Khả thi từng xe" ≠ khả thi cả bãi; workload vượt năng lực | Không có bằng chứng | Gắn D-4 (§1.5) + audit B4; task kỹ thuật riêng (chưa giao) |
| F3 | Giá rẻ hơn chưa chứng minh M3a tốt nhất | Không có bằng chứng | Gắn Q3 (§1.5) — Human quyết |
| F4 | Registry bỏ sót test F10/F14, thiếu FR10–11/AC/MT, 9 vs 10 bảng | **Chưa** (đã kiểm nội dung) | P1-12b (sửa tài liệu) |
| F5 | Sơ đồ A/B/C sai thứ tự; phạm vi lời Guard | Không có bằng chứng | P1-12b (sửa tài liệu) |

Các cột "chuyển thành" là **đề xuất** của bản khôi phục, chưa có Agent hay Human nhận.

**Cập nhật sau Remediation P1-12b (2026-11-25, Claude Code)** — thay bảng trên; chi tiết `REMEDIATION_PHASE1.md`:

| F | Kiểm chứng lại | Governance đã sửa (tài liệu) | Chuyển task kỹ thuật (chưa giao) |
|---|---|---|---|
| F1 | Đúng + bổ sung: `connector_failure` trùng KPI `peak_evening` | Registry §2 F9, §3.1 MT4, §3.2 FR10; sơ đồ §1.3 F9, Tầng 4 | R-1 |
| F2 | Đúng + bổ sung: `hybrid_evening` seed 1 cũng vượt năng lực AC | Registry §2 F2, §3.1 MT1–MT2, §4 (B4), §5 I-1, §6 D-4 | R-2 (sau D-4) |
| F3 | Đúng + làm rõ: VND / kWh, M3b rẻ nhất theo kWh | Registry §3.1 MT3, §6 D-2; ADR README Q3 | R-3; Q3 vẫn chờ Human |
| F4 | Đúng | Registry §1.1, §2 F10 / F14, §3.2 FR17 / FR18 / FR42–44, §3.4 AC1–AC17, §5 I-2 / I-3 đóng; 10 bảng ở CLAUDE / ARCHITECTURE | — |
| F5 | Đúng | Sơ đồ luồng A / B / C theo code, §2.1, §2.4, Tầng 3 (consent); registry MT6; `CLAUDE.md` chokepoint; ADR README nhóm C = 6 | R-4 (sau D-6) |
| Audit B1–B4, U1–U3 | B1, B2, B4 kiểm lại đúng; B3, U1–U3 không kiểm lại | Registry §4, §5 I-7, §6 D-6; sơ đồ Tầng 3 | R-4, R-5, R-6 |

**Quyết định còn chờ Human:** §1.5 (Q1–Q4, D-3…D-5, G-auto, C-1, C-3) + mới: hướng Remediation (§1.10 mục 2) + câu hỏi
B1 của audit (consent là ràng buộc Planning Core hay business rule backend).

**Nguyên nhân checkpoint lệch (RCA):**

| Giả thuyết | Kết luận | Bằng chứng |
|---|---|---|
| HANDOFF bị khoá | **XÁC NHẬN** | §1.9 cũ: "KHOÁ — không ai sửa", trạng thái review "không ghi vào file này"; audit dòng 8–9 ghi rõ không cập nhật §1.11 vì khoá |
| Quy trình không có người chịu trách nhiệm cập nhật | **XÁC NHẬN** | §1.10 cũ giao đồng bộ cho "Implementation Agent (sau review)" nhưng không có điều kiện kích hoạt, không ai được giao; reviewer bị cấm sửa HANDOFF |
| Xong task nhưng chưa xong thủ tục bàn giao | **XÁC NHẬN** cho P1-12 và P1-12a | Hai file kết quả tồn tại, không có dòng §1.3 / §1.8 / §1.11 nào |
| Quy tắc chưa đủ rõ | **XÁC NHẬN một phần** | §0 không định nghĩa "xong" gồm bàn giao; mọi lệch đều buộc dừng, không phân loại |
| Agent quên cập nhật | **Không đủ bằng chứng** | Các Agent tuân đúng quy tắc khoá lúc đó |
| Remediation đã làm nhưng không ghi | **Không đủ bằng chứng; bằng chứng hiện có cho thấy chưa làm** trong workspace này | Mtime, nội dung registry, log prompt ở trên |

Khắc phục: §0 bổ sung "Checkpoint có thể khôi phục", "Hoàn tất bắt buộc" (`WORK_COMPLETED` ≠ `HANDOFF_READY`), mục
"Checkpoint cần đồng bộ" khi HANDOFF bị khoá, khoá review không chặn các mục trạng thái, phân loại sai lệch
MINOR / RECOVERABLE / BLOCKING và quy tắc escalation.


### 1.13 Kiểm tra Formal Closure Readiness (2026-11-25, Claude Code, P1-13)

**Kết luận: READY_FOR_HUMAN_CONFIRMATION** — đủ điều kiện để Human xác nhận đóng; Phase 1 **chưa đóng** (P1-14 chưa cho
phép ở lượt này).

| Điều kiện đóng | Trạng thái | Bằng chứng |
|---|---|---|
| Technical Acceptance độc lập | ĐẠT — PASS, Human chấp nhận 25/11 | `REREVIEW_PHASE1_RESULT.md` §T4 |
| F1–F5, N2–N4 | RESOLVED về governance | §T2; nguyên nhân kỹ thuật ở backlog R-1…R-6 |
| Quyết định Human bắt buộc | ĐẠT — mỗi mục có nhãn APPROVED / PROVISIONAL / DEFERRED và điều kiện xét lại | §1.5 |
| Mermaid render | ĐẠT (5/5, cục bộ) | §T3 |
| Chỉ sửa tài liệu | ĐẠT — HEAD `ce23136`; diff `src tests frontend config migrations .github eval/evidence` rỗng | kiểm 25/11 |
| Bàn giao | ĐẠT — HANDOFF_READY, không ai giữ khoá | §1.9 |
| Chỉ thị đóng của Human (P1-14) | **CHƯA** | — |

Không chặn đóng nhưng cần biết: (1) sổ quyết định do Implementation Agent ghi, chưa có reviewer đối chiếu; (2) tài liệu
chưa commit (C-1) — rủi ro mất nếu workspace bị reset; (3) CI chưa kiểm chứng (runner tắt chủ ý); (4) ADR nhóm B / D uỷ
quyền Tech Lead chưa xử lý, header 19 ADR giữ `Proposed`; (5) R-1…R-6 chưa giao ⇒ MT1, MT4 với sự cố, chọn policy **không**
được dùng để nghiệm thu sản phẩm.

Snapshot SHA-256 sau P1-13 (HANDOFF không tự chứa hash):
`docs/FEATURE_REGISTRY.md` `7f94dca1f7fe7e21d26b89da6b77a84916b69ee085c383ee6f2d116b0fcfadb8` · `docs/adr/README.md` `f90a42b77e9ecabea93a404f6dbacb941e575f87a66f24de404f8cabb201a51c` · `CLAUDE.md` `36ac0e23e81fadd5e78ea19bea26ef33c6b96303b44507b57283396a6e2e910a` · `ARCHITECTURE.md` `9f7e7766feb1068b466b0c3812948beb6f3d2f88903e9cb80e9709d192ea2ef4` · không đổi: `docs/architecture_diagram.md` `2a88672d…39db`, `docs/handoff/REMEDIATION_PHASE1.md` `9278931e…2f0b`. Không file `docs/adr/ADR-*.md` nào bị sửa.
---

## Trạng thái 24/11 (lịch sử gần nhất) — Unified Core đã nghiệm thu và ĐÓNG BĂNG

- Refactor kết thúc: `docs/refactor/FINAL_ACCEPTANCE_REPORT.md` (+ `FINAL_REVIEW_FIX_REPORT.md`). Không refactor thêm;
  việc tiếp theo là nghiên cứu MVP-3.5 (Tech Lead / Codex).
- `/simulation/benchmark` + S8 = baseline đóng băng `eval/evidence/2026-11-24-unified-core-frozen-baseline/`
  (provenance theo policy). S8 lấy danh sách policy từ `GET /simulation/policies`.
- `guard.after_apply_failsafe: true` mặc định; sự kiện của `sync_clock` không còn bị bỏ.
- Nhánh `feature/unified-core` đã push lên P-019 `origin` để mở PR vào `develop`. Nhánh `feature/be-fe-integration`
  (FE G1–G24) cần merge `develop` mới: lệch import `src.agents.*` → `src.llm_chat.*`, `quote_change` phải dùng
  admission async + consent thật, sơ đồ bãi G24 nên đọc `rt.store` và không phát trong bản fork / benchmark, `budget_kw`
  của G23 đang là trần vật lý (không phải ngân sách optimizer), frontend dùng `policy_id ?? strategy`.
- Chưa kiểm chứng: E2E Postgres thật, LLM thật, deploy Render sau refactor; một worker.
- Governance Giai đoạn 1: xem §1 ở đầu file.

## Trạng thái 23/11 (lịch sử) — refactor Unified Core, Phase 4

Đọc `docs/refactor/TECHLEAD_PHASE4_DECISIONS.md` + `docs/refactor/PHASE4_*_REPORT.md`. Hiện trạng kiến trúc (thay mọi
mô tả `LiveStation` / A–D ở mục 22/11 bên dưới):
- Backend = `HybridStation` trên **một kernel** `StationKernel` dùng chung với `HybridSimulator` (ADR-018, ADR-019).
  `LiveStation`, LP backend A–D (`lp_model`, `assignment`, `mpc`, `baselines`, `strategies`) **đã xoá**;
  `STATION_ENGINE` chỉ còn `hybrid`. `LIVE_STRATEGY` ∈ B0 / M2b / M3a / M3b (A–D bị từ chối khi đọc cấu hình).
- Quote / booking / đổi yêu cầu = admission trên bản fork của trạm (`src/services/admission.py`), trả **ước tính có
  điều kiện** (`ScheduleProposal.certainty`, `assumptions`, số phê duyệt chờ) — không phải SLA.
- (Lịch sử) S8 từng đọc baseline tạm `eval/evidence/2026-11-23-refactor-phase3-baseline/`; nay là baseline đóng băng ở trên. Bảng A–D cũ: archive deprecated ở
  `eval/results/archive/2026-11-22-pre-refactor/`.
- Alembic `0003` (`0003_drop_lp_strategy_plans.py`) xoá lịch lưu của A–D → sau deploy chạy `make migrate` / `alembic upgrade head`.

## Trạng thái 22/11 (lịch sử — kiến trúc `LiveStation` / A–D nay đã bỏ)

**Đã merge vào `develop`:** PR #8 (backend chạy thật: DB, auth, Guard, optimizer, `LiveStation`, WebSocket), PR #9
(job CI `deploy` qua Docker Hub + Render Deploy Hook), PR #10 (hiện trạng deploy, `docs/plan/56`).

**Đang chạy:** web https://p019-web.vercel.app (Vercel CLI, team *SWP391's projects*) → backend test
https://p019-backend-develop.onrender.com (Render Free, image `minhmama/p019-backend`) → Neon nhánh `dev`. CI chạy trên
runner `team-19` = VM `p019-runner` trên laptop (phải bật mới có CI / deploy). Chi tiết: `docs/plan/56` §0.

**Nhánh `fix/booking-charging-state`** (PR vào `develop`):
- `fix(optimizer)`: LP tôn trọng `consent.max_start_delay_minutes` (trước đó xe walk-in cắm cổng 0 kW hàng giờ).
- `feat(ops)`: deploy bật `CONTROL_LOOP_ENABLED=true` — trạm tự chạy theo thời gian; test hành vi cho `run_forever`.
- `docs`: rà toàn bộ tài liệu theo hiện trạng (backend dùng `LiveStation`, ADR-016); dọn tài liệu cũ.

**Nhánh `fix/guard-simulator-contract`** (PR vào `develop`): lớp vật lý của Guard backend gọi thẳng Guard của
HybridSimulator qua `src/guard/physical.py` (ADR-017) — trần vùng `physical_zone_cap_kw` 22/120 thay cho ngân sách 22/78, nguồn `independent`, không cấp điện
cổng trống / xe đầy, chỉ gán xe đang chờ. Benchmark A–D: 0 lệnh bị chặn, 0 vi phạm. Chưa làm: hạ trần tủ theo sự kiện,
công suất nhận theo đường sạc DC (cần nối HybridSimulator).

**Nhánh `feature/hybrid-backend`** (chưa commit, gồm cả phần Guard ở trên): backend chạy engine simulator (ADR-018) —
`src/simulator/hybrid_station.py` (trạm dựng từ QueueController + EV2GymAdapter, phát lại `mvp1` khớp HybridSimulator),
`src/services/hybrid_planner.py` (B0 / M2b / M3a / M3b từ `benchmark_mvp3.POLICIES`), `STATION_ENGINE` / `LIVE_STRATEGY`,
ev2gym `--no-deps` trong Dockerfile / CI / `make install`. Bằng chứng `eval/evidence/2026-11-23/`. Còn: đo RAM image trong
Docker, profile DC VinFast cho xe đến dần (đã làm ở Final Review 4.2), consent cư dân trong thuật toán simulator, nhóm chọn
`LIVE_STRATEGY` (M3a rẻ hơn nhưng đúng hạn thấp hơn A_edf trên kịch bản backend).

**Việc tiếp theo:**
1. Sau merge: Render → Environment đặt `CONTROL_LOOP_ENABLED=true` (service tạo từ image, không đọc `render.yaml`).
2. Nhóm chốt chính sách tạm dừng: với `allow_power_reduction=true`, LP sạc bước đầu rồi tạm dừng tới giờ thấp điểm
   (booking vẫn "đang sạc"). Chọn: giữ + sửa UI / mức công suất tối thiểu / mặc định không cho giảm.
3. ~~Nhóm duyệt ADR-016~~ — đã giải quyết: ADR-018 thay ADR-016, ADR-019 xoá `LiveStation` (differential test
   CLI ↔ backend thay cho "live = research").
4. Production: PR `develop` → `main`, service Render riêng (Starter trước demo), Neon nhánh `main`,
   `RENDER_DEPLOY_HOOK_PROD`, đổi `NEXT_PUBLIC_API_URL` Production trên Vercel (plan 56 §3.5).
5. Giới hạn tần suất `/chat` theo user; sửa regex phút trong `src/llm_chat/mock_llm.py` (nhận tới 99).
6. Runner: giữ VM laptop hay thuê VPS x86_64 (4 vCPU / 8 GB) — nhóm quyết.
7. Deliverable BTC: `README.md`, `JOURNAL.md`, `WORKLOG.md` đã điền theo dự án (22/11). Còn thiếu: mã sinh viên trong
   README, phần tuần 1 của JOURNAL ("[nhóm bổ sung]"), video demo, pitch deck, `eval/results/report.md` với LLM thật.
8. `docs/mockups/` + `docs/plan/22-ui-work-split.md`: bản thiết kế / kế hoạch UI đã xong, giữ làm **tham khảo**; UI thật
   là `frontend/`, spec là `docs/plan/21-ui-spec.md`.
9. Câu hỏi mở cho nhóm / mentor: Guard bao nhiêu luật, FR4a, FR23b, F15, F9 Should hay Must; redesign "đêm sạc" của
   mockup chưa vào spec 21 §1.1.

## Xác minh nhanh khi tiếp tục

```bash
git status --short && git log --oneline -5
.venv/Scripts/python.exe -m ruff check src tests && .venv/Scripts/python.exe -m ruff format --check src tests
.venv/Scripts/python.exe -m pytest tests/ -q                    # 24/11 @ce23136: 604 passed, 8 skipped
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/check_docs.py
curl https://p019-backend-develop.onrender.com/ready            # Free ngủ: lần đầu chờ ~50 s
cd frontend && npm run typecheck && npm test
```

## Bẫy đã gặp (lỗi + cách xử lý)

**Môi trường Windows / công cụ**
- `python` / `ruff` / `pytest` trên PATH không có package → luôn dùng `.venv/Scripts/python.exe -m …`.
- Console cp1258: đặt `PYTHONIOENCODING=utf-8` (`python -I` bỏ qua biến này → `python -I -X utf8`). `alembic.ini` phải ASCII.
- `.env` của máy dev trỏ Postgres local → `tests/__init__.py` ép SQLite tạm; chạy app local thì đặt `DATABASE_URL` cho phiên.
- Shell của công cụ có thể đổi thư mục sau `cd` → luôn `cd /d/VIN/P-019` ở đầu lệnh. Git Bash + `docker exec … sh -c
  '/đường/dẫn'` bị đổi đường dẫn → `MSYS_NO_PATHCONV=1`.
- Python trong `.venv` trên Windows là launcher: đo RAM / PID phải lấy process **con**.
- `ruff check .` báo lỗi sẵn có ở `scripts/` — CI chỉ kiểm `src/ tests/`.

**Backend**
- Autogenerate Alembic sinh `astext_type=Text()` thiếu `sa.` → sửa tay. Không có relationship ORM → flush user trước booking.
- Tool async của LangChain không hỗ trợ `.invoke` (raise NotImplementedError — dễ nhầm thành 501) → node dùng `ainvoke`.
- `eval/run_eval.py` ghi đè file được track trong `eval/results/` → chạy thử thì `--out` ra thư mục tạm.
  `eval/run_benchmark.py` ghi `eval/results/benchmark.{json,md}` (kind `generated`); S8 không đọc file này mà đọc
  baseline có version — muốn đổi baseline thì tạo thư mục `eval/evidence/<ngày>-...-baseline/` có `manifest.json`.
- HiGHS lỗi native khi đổi thread → mọi lần giải LP qua `src/services/solver.py` (một worker thread).
- Lỗi không phải `OpenAIError` trong `/chat/stream` làm luồng đứt im lặng (web chỉ thấy "Máy chủ gặp lỗi") → xem log Render.
  Ví dụ đã gặp: `OPENAI_API_KEY` còn chuỗi mẫu tiếng Việt → `UnicodeEncodeError: 'ascii'` khi dựng header.

**Deploy / CI**
- VM runner treo ở `Loading essential drivers` khi máy có Hyper-V và thiếu RAM → `VBoxManage controlvm p019-runner reset`;
  bật VM khi máy còn ≥ 6 GB trống. Lỗi mạng tạm (`DeadlineExceeded`, `ConnectionTimeout`) → `gh run rerun --failed`.
- Pip cache tải mãi `Received 0 of …` → `SEGMENT_DOWNLOAD_TIMEOUT_MINS=2` (đã có trong `ci.yml`).
- `pytest` trần không thấy package `src` ở `src/simulator/tests` → `pytest.ini` có `pythonpath = .`.
- Render *Existing Image*: tag dùng dấu `:`; báo "credential invalid" khi tag **chưa được push**; region không đổi được.
- Org BTC chặn GitHub App → Render / Vercel không nối repo; Vercel tạo team mới cần thẻ thanh toán.
- Secret (JWT, key, chuỗi Neon) không tạo / dán trong khung chat AI — hook ai-log gửi prompt lên server BTC.

**Frontend / tài liệu**
- Next 16 bật Cache Components: tham số động bọc `<Suspense>`; `LayoutProps<"/route">` cần `next typegen` trước `tsc`;
  đọc `frontend/AGENTS.md` trước khi viết code web. `frontend/.gitignore` chặn `.env*` → có `!.env.example`.
- `.dockerignore`: mẫu không có `**/` chỉ khớp ở thư mục gốc.
- Mermaid `sequenceDiagram`: không đặt alias participant là `OPT` / `ALT` / `LOOP` / `PAR` / `END` (trùng từ khoá).
- Mockup / xuất Figma (`docs/mockups/_figma/`): `export.mjs --only …` ghi đè `plugin/code.js` → chạy lại bản đầy đủ trước
  khi bàn giao; SVG không nhận biến CSS → dùng mã hex.
