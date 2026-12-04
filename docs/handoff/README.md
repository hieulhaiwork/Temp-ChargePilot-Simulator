# Chỉ mục bàn giao và lưu trữ

[Checkpoint](HANDOFF.md) · [Báo cáo hiện hành](CURRENT_REPORT.md) · [G7.6](G7_RELEASE_PLAN.md) · [Timeline/đóng góp](../DEVELOPMENT_HISTORY.md) · [Manifest archive](../history-manifest.json).

| Tệp hiện hành | Vai trò |
|---|---|
| [HANDOFF.md](HANDOFF.md) | Trạng thái, scope, lock, bước tiếp. |
| [CURRENT_REPORT.md](CURRENT_REPORT.md) | Một báo cáo của gate đang chờ nghiệm thu. |
| [G7_RELEASE_PLAN.md](G7_RELEASE_PLAN.md) | Yêu cầu tích hợp cuối và tiêu chí duyệt. |

## Bản lưu (ngoài repo)

Archive **chargepilot-g75b-v2-handoff**, original path + size + SHA-256 trong manifest. Tệp gốc được bảo toàn nguyên byte; chỉ rút khỏi active tree khi bản sao bền vững đã được kiểm và Human chạy apply. Truy bằng original path; không cần thêm một station sản phẩm. Kết quả trong archive là lịch sử, không phải kết quả kiểm thử candidate mới.

<a id="archive-chargepilot-g7.5-codex-prompt"></a>
- **ChargePilot-G7.5-Codex-prompt.md** — Chỉ thị triển khai G7.5 và ràng buộc tại thời điểm giao gate..
<a id="archive-audit_backend_simulator_alignment"></a>
- **AUDIT_BACKEND_SIMULATOR_ALIGNMENT.md** — Phase 1 alignment · 2026-11 · audit · Đối chiếu hợp đồng, cấu hình vật lý, policy và flow backend/simulator. Phân loại aligned/misaligned/ambiguous và ghi câu hỏi về baseline cùng các phép kiểm cần lặp. · Claude Code tự audit, theo đầu tệp..
<a id="archive-chargepilot_hotfix_reacceptance"></a>
- **CHARGEPILOT_HOTFIX_REACCEPTANCE.md** — Hotfix develop · 2026-12-01 · partial · Review regression, phân loại 24 lỗi setup login 429 và ba lỗi test. Cho phép remediation V2, giữ hold các luồng mutation và chưa mở production. · Tech Lead independent review theo đầu tệp..
<a id="archive-cross_branch_alignment_audit"></a>
- **CROSS_BRANCH_ALIGNMENT_AUDIT.md** — X-01 · 2026-11-25 · audit · Đối chiếu hai nhánh AI-4/web với baseline Unified Core, phân loại sai lệch simulation/config và giao diện. Ghi các điểm cần người kiểm độc lập tái hiện. · Claude Code tự audit, Human giao theo đầu tệp..
<a id="archive-cross_branch_independent_review"></a>
- **CROSS_BRANCH_INDEPENDENT_REVIEW.md** — X-02 · 2026-11-25 · changes required · Review phản ví dụ ở AI-4 safety fork, WHY consent, hợp đồng tích hợp web/backend và blocker từng nhánh. Ghi test, tác động và điểm cần đóng trước merge. · Codex independent review theo đầu tệp..
<a id="archive-demo_integration_test_runbook"></a>
- **DEMO_INTEGRATION_TEST_RUNBOOK.md** — Demo port · historical · Liệt kê cách kiểm thủ công khi port demo 3D, cảnh S9 replay offline, policy và luồng tích hợp frontend/backend theo các route được dùng thời đó. · Vai trò cá nhân chưa xác định từ tệp..
<a id="archive-demo_port_progress"></a>
- **DEMO_PORT_PROGRESS.md** — G0 · 2026-12-02 · progress · Khoá đầu vào port 3D, kiểm route, cảnh, live adapter và điều kiện baseline trước khi đổi cấu hình sản phẩm. Ghi checkpoint và điều kiện bàn giao. · Codex kiểm theo chỉ thị Human ở phần đầu..
<a id="archive-documentation_rationalization_audit"></a>
- **DOCUMENTATION_RATIONALIZATION_AUDIT.md** — D-01 · 2026-11-25 · audit · Kiểm trùng lặp và sai lệch tài liệu, xếp nhóm nguồn hiện hành, lịch sử và tài liệu cần quyết định. Đề xuất cập nhật khi có khoá. · Claude Code audit chỉ đọc theo mở đầu..
<a id="archive-g6c_cleanup_manifest"></a>
- **G6C_CLEANUP_MANIFEST.md** — G6-C.1 · 2026-12-03 · accepted · Inventory file, disposition cleanup, dependency, artifact cần giữ và các quyết định đang chờ. Đầu vào cho việc dọn kỹ thuật và tài liệu của C.2/C.3. · Human xác nhận A/B và independent reviewer kiểm bộ C.1 theo §A..
<a id="archive-handoff"></a>
- **HANDOFF.md** — G7.5 · 2026-12-04 · checkpoint · Ghi phê duyệt G7.4, phạm vi G7.5, trạng thái Git và quyền chỉnh sửa. Tổng hợp ma trận mới nhất, các cổng hoãn và bước review độc lập trước khi Human quyết. · Human quyết định; Codex v1, ChatGPT tiếp quản v2. Report G7.5..
<a id="archive-handoff_history_2026-12-03"></a>
- **HANDOFF_HISTORY_2026-12-03.md** — Phase 1 đến G6-C.2 v2 · archive · Nhật ký dài gồm quyết định Human 25/11, audit integration, review, hotfix và các gate Showcase. Lưu ngữ cảnh và các khoá chỉnh sửa đã hết hiệu lực. · Human, agent và vai trò ghi theo từng entry..
<a id="archive-handoff_history_2026-12-04_g74"></a>
- **HANDOFF_HISTORY_2026-12-04_G74.md** — G7.4B2 · 2026-12-04 · archive · Bản lưu byte-identical trước G7.5. Chứa lịch sử chuyển giao G6/G7, quyết định Human và tái hiện race mất advisory lock bằng GET/PUT, SSE/WS. · Codex hotfix và tự kiểm, ChatGPT B2. Xem §6, §8 và §9..
<a id="archive-hotfix_v2_final_patch_report"></a>
- **HOTFIX_V2_FINAL_PATCH_REPORT.md** — Hotfix V2 · 2026-12-01 · bàn giao · Sửa phủ định theo mệnh đề trong parser AI-1 G3. Giữ đúng phạm vi consent và ghi test fail-before/pass-after, trạng thái review và điều kiện tiếp quản. · Antigravity tiếp quản từ Codex, Tech Lead review theo mở đầu..
<a id="archive-hotfix_v2_implementation_report"></a>
- **HOTFIX_V2_IMPLEMENTATION_REPORT.md** — Hotfix V2 · 2026-12-01 · candidate · Ràng buộc quote của đúng thẻ chat, giữ khoá idempotency sau hủy lịch, sửa tích hợp REST/SSE/OpenAPI. Ghi AI-1 G0–G4 và phạm vi verification của patch. · Codex implementation/tự kiểm theo đầu tệp..
<a id="archive-product_finalization_g1_report"></a>
- **PRODUCT_FINALIZATION_G1_REPORT.md** — G1 · 2026-12-02 · remediation · Chuyển profile sản phẩm và bố trí trạm sang chín cổng. Ràng buộc config, parity giữa các lớp và xử lý phát hiện review của G1 v1. · Codex xây nền, Gemini tiếp quản, Human duyệt phạm vi. Xem §1..
<a id="archive-product_finalization_g2_report"></a>
- **PRODUCT_FINALIZATION_G2_REPORT.md** — G2 · 2026-12-03 · implementation · Tích hợp SimulationClock với hold lease, TTL và heartbeat. Kiểm đồng bộ hiển thị thời gian và các đường bảo vệ trạm trong lúc người dùng sửa lịch. · Gemini implementation/tự kiểm theo đầu tệp..
<a id="archive-product_finalization_g3_report"></a>
- **PRODUCT_FINALIZATION_G3_REPORT.md** — G3 · 2026-12-03 · implementation · Đưa demand và incident typical_day vào runtime theo giờ địa phương, xử lý booking và xuất metadata REST/WS cho Live. Ghi kiểm scenario và parity. · Báo cáo tự kiểm. Attribution cá nhân chưa xác định từ tệp..
<a id="archive-product_finalization_g4_report"></a>
- **PRODUCT_FINALIZATION_G4_REPORT.md** — G4 · 2026-12-03 · implementation · Thay battle tĩnh bằng so sánh hai policy động trên cùng workload và profile. Ghi hợp đồng đối chứng, ranh giới read-only và cổng frontend/backend. · Gemini implementation và test tự báo cáo theo mở đầu..
<a id="archive-product_finalization_g5_report"></a>
- **PRODUCT_FINALIZATION_G5_REPORT.md** — G5 · 2026-12-03 · accepted · Gộp Live, Resident, Operator, Battle và Copilot vào route thống nhất. Ghi remediation role isolation, session, clock hold, kiểu sinh từ OpenAPI và redirect tương thích. · Gemini implementation theo §A, review ghi theo từng remediation..
<a id="archive-product_finalization_g6b_report"></a>
- **PRODUCT_FINALIZATION_G6B_REPORT.md** — G6-B · 2026-12-03 · accepted · Đo năm lượt persona và một credential mỗi bên, tối ưu trace readback, đối chiếu hash và chỉ số đọc trạm trong Battle. Bổ sung kết quả build frontend. · Codex implementation và đo, Human duyệt phạm vi theo §A–B..
<a id="archive-product_finalization_g6c2_report"></a>
- **PRODUCT_FINALIZATION_G6C2_REPORT.md** — G6-C.2 · 2026-12-03 · accepted v2 · Sửa đóng gói Docker bằng allowlist, tách research viewer, bổ sung template smoke fail-closed và bảo vệ file mặc định. Ghi cách xử lý chênh lệch mirror docs. · Implementation và independent review ghi mở đầu và §11..
<a id="archive-product_finalization_g6c3_report"></a>
- **PRODUCT_FINALIZATION_G6C3_REPORT.md** — G6-C.3 · 2026-12-03 · accepted v2 · Hợp nhất AGENTS và tài liệu sản phẩm, dọn mockup/truy vết, thêm chỉ mục evidence. Remediation v2 sửa chênh lệch giữa workspace có ignored files và cây sạch. · Gemini implementation/remediation. Independent findings ở §12..
<a id="archive-product_finalization_g6_report"></a>
- **PRODUCT_FINALIZATION_G6_REPORT.md** — G6-A · 2026-12-03 · accepted v2 · SQLite theo mỗi run và persona có gate loopback. Rút chế độ cũ, chỉnh origin/host và ghi regression cho setup cùng luồng tài khoản demo thời đó. · Codex v1, Gemini v2 theo bản lưu Dec 03..
<a id="archive-product_finalization_g7_1_report"></a>
- **PRODUCT_FINALIZATION_G7_1_REPORT.md** — G7.1 v1/v2 · 2026-12-04 · v2 accepted · Chuyển PostgreSQL, tạo schema test riêng và claim độc quyền. V2 sửa lỗi fixture catalog/tariff, F1 và profile dependencies sau khi Human chạy v1 trên workspace thật. · ChatGPT v1, Codex remediation v2, Human cung cấp log và phê duyệt..
<a id="archive-product_finalization_g7_2_report"></a>
- **PRODUCT_FINALIZATION_G7_2_REPORT.md** — G7.2 v2/v3 · 2026-12-04 · v3 accepted · Tách catalog sản phẩm và fixture lịch sử, chọn DC VinFast, đưa energy residual qua Guard và ghim xe. V3 xử lý bốn lỗi review và đối chiếu số đo. · Human chốt profile, Copilot v2, ChatGPT hoàn thiện v3. Xem V3-0…6..
<a id="archive-product_finalization_g7_3_report"></a>
- **PRODUCT_FINALIZATION_G7_3_REPORT.md** — G7.3 · 2026-12-04 · accepted for G7.4 · Migration 0008, seed 26 khung giờ, pin biểu giá theo ngày địa phương và tính chi phí điện lưới. Monday giữ parity legacy và Sunday giảm tiền trong 16 lượt mẫu. · Human xác nhận local verification. Xem §2, §3..
<a id="archive-product_finalization_g7_4a_report"></a>
- **PRODUCT_FINALIZATION_G7_4A_REPORT.md** — G7.4A · 2026-12-04 · partial · Migration 0009 đưa scope server vào 13 bảng vận hành và kiểm dữ liệu va chạm giữa hai run test. Checkpoint giữ ranh giới một run sản phẩm trước B. · Human xác nhận G7.3, ChatGPT ghi checkpoint tại bản lưu §8..
<a id="archive-product_finalization_g7_4b1_report"></a>
- **PRODUCT_FINALIZATION_G7_4B1_REPORT.md** — G7.4B1 · 2026-12-04 · identity checkpoint · Migration 0010, credential hash, xe theo chủ sở hữu, provisioning create-only và Operator bootstrap loopback. Kết quả local dùng PostgreSQL riêng và giữ policy một run trước B2. · Human xác nhận G7.4A. ChatGPT ghi checkpoint tại bản lưu G7.4 §8..
<a id="archive-product_finalization_g7_4b2_report"></a>
- **PRODUCT_FINALIZATION_G7_4B2_REPORT.md** — G7.4B2 · 2026-12-04 · implementation · Run UUID, quyền chủ runtime, heartbeat, server-bound stores và UI theo generation. Báo cáo smoke restart, concurrent owner và crash trên PostgreSQL với tài khoản giữ qua run. · Human quyết D7-02, ChatGPT implementation/verification theo đầu tệp..
<a id="archive-product_finalization_g7_5_report"></a>
- **PRODUCT_FINALIZATION_G7_5_REPORT.md** — G7.5 v1/v2/B · 2026-12-04 · implementation · Ghi consumer đã bỏ/giữ, CI PostgreSQL và image smoke, measurement credential, chỉ mục đóng góp, diff và kết quả kiểm thử từng cổng trên candidate. · Human giao gate; Codex v1 và ChatGPT v2 triển khai/tự kiểm riêng từng lượt..
<a id="archive-product_finalization_g7_design"></a>
- **PRODUCT_FINALIZATION_G7_DESIGN.md** — G7.0 · 2026-12-04 · design · Audit 14 bảng và đề xuất run scope, catalog/biểu giá có version, identity và lộ trình G7.1–G7.6. Tách chiến lược backup/import khỏi migration mới. · Human duyệt hướng, ChatGPT thiết kế. ADR-023..
<a id="archive-readme"></a>
- **README.md** — Chỉ thị triển khai G7.5 và ràng buộc tại thời điểm giao gate..
<a id="archive-remediation_phase1"></a>
- **REMEDIATION_PHASE1.md** — P1-12b · 2026-11-25 · remediation · Ghi patch tài liệu giới hạn phạm vi sau review Phase 1. Truy vết các phát hiện, bằng chứng sửa và tệp giữ nguyên trước đợt re-review. · Human giao, Claude Code implementation và tự kiểm..
<a id="archive-rereview_phase1_result"></a>
- **REREVIEW_PHASE1_RESULT.md** — P1-12c…e · 2026-11-25 · technical PASS · Kiểm lại N2/N3/N4 sau cập nhật tài liệu, xác nhận technical acceptance. Formal closure còn cần Human chốt các hạng mục hoãn và hoàn tất checklist. · Codex re-review độc lập theo đầu tệp..
<a id="archive-review_phase1"></a>
- **REVIEW_PHASE1.md** — Phase 1 · 2026-11-24 · review brief · Định nghĩa phạm vi và checklist kiểm độc lập cho tài liệu Phase 1, nguồn sự thật code, cách ghi bằng chứng và điều kiện bàn giao Human. · Claude soạn tài liệu, brief giao reviewer khác tác giả, Human quyết cuối..
<a id="archive-review_phase1_result"></a>
- **REVIEW_PHASE1_RESULT.md** — Phase 1 · 2026-11-24 · chưa đủ closure · Ghi phản ví dụ dùng benchmark cho nghiệm thu nghiệp vụ, tải vượt năng lực, topology và sự cố thiếu nhất quán. Đưa backlog sửa tài liệu trước re-review. · Codex independent review theo đầu tệp..
<a id="archive-g0-station-snapshots"></a>
- **g0-station-snapshots.json** — G0 · 2026-12-02 · raw JSON · JSON có baseline commit, quy tắc chuẩn hoá và hash của snapshot trạm trước khi đổi cấu hình sản phẩm. Dùng đối chiếu hợp đồng Live và bố trí đầu nối G0. · Nguồn được dẫn trong tiến độ port..
