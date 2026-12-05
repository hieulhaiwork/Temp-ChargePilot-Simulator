# Lịch sử phát triển ChargePilot

ChargePilot (SC-16, nhóm T019) mô phỏng một bãi sạc AC/DC để thử cách xếp lịch, điều phối công suất và xin đồng ý khi thay đổi cam kết sạc. [Yêu cầu](PRD.md) · [Kiến trúc hiện hành](../ARCHITECTURE.md).

Human duyệt G7.4 ngày 2026-12-04, gồm hotfix khi mất advisory lock. G7.5 có cổng review riêng. [Checkpoint](handoff/HANDOFF.md) · [Hồ sơ bàn giao](handoff/README.md) · [Bằng chứng từng tệp](../eval/evidence/FILE_INDEX.md).

## 1. SC-16, nghiên cứu và tích hợp ban đầu

| Mốc | Sản phẩm hoặc đóng góp kỹ thuật | Trạng thái và vai trò có nguồn |
|---|---|---|
| Khởi tạo · 2026-11-05 | Nhóm nhận template AI20K cho đề tài SC-16. | BTC tạo repo theo [WORKLOG 05/11](../WORKLOG.md#2026-11-05). |
| Thiết kế và skeleton · 2026-11-16–18 | Hợp đồng REST/WS, schema/Alembic, ba tầng AI–Optimizer–Guard và UI hai vai trò. | LufkyMama thiết kế và dựng skeleton/CI, LamBui mở rộng màn vận hành. [WORKLOG 16/11](../WORKLOG.md#2026-11-16) · [17/11](../WORKLOG.md#2026-11-17) · [18/11](../WORKLOG.md#2026-11-18). |
| MVP-1 và R&D · 2026-11-19–20 | Simulator EV2Gym hỗn hợp AC/DC, profile DC VinFast, replay nghiên cứu. R&D thử thương lượng, anomaly, learning và Copilot. | Le Hien Hieu triển khai simulator/replay, LufkyMama thử nghiệm R&D, LamBui triển khai UI và hook. [WORKLOG 19/11](../WORKLOG.md#2026-11-19) · [20/11](../WORKLOG.md#2026-11-20). |
| Căn chỉnh SC-16 · 2026-11-21 | Bãi hybrid, MVP-2 DC rolling LP, MVP-3 AC và điều phối hai vùng, Agent streaming và SiteMap. | LufkyMama tích hợp SC-16 và đối chiếu R&D, Le Hien Hieu triển khai optimizer, HaiVuu triển khai SSE và prompt, LamBui triển khai SiteMap/tích hợp phê duyệt. [WORKLOG 21/11](../WORKLOG.md#2026-11-21) · [R&D rerun](../eval/evidence/2026-11-21/RD_RERUN.md). |
| Backend và web thử nghiệm · 2026-11-22 | LiveStation, repo, JWT, Guard và control loop. Benchmark A–D và bảy ca F1 thủ công của bản thử. | LufkyMama triển khai backend/CI và tích hợp môi trường thử, HaiVuu sửa Agent/DB và bổ sung bằng chứng F1 theo [WORKLOG 22/11](../WORKLOG.md#2026-11-22) · [F1 thủ công](../eval/evidence/2026-11-22/AGENT_MANUAL_EVAL.md). |
| Hybrid backend · 2026-11-23 | HybridStation nối backend với simulator. Golden và replay dùng kiểm parity trước khi hợp nhất kernel. | Báo cáo tự kiểm của nhánh hybrid, chưa xác định cá nhân thực thi mỗi phép đo. [Báo cáo](../eval/evidence/2026-11-23/README.md). |
| Unified Core · 2026-11-23–24 | Hợp nhất policy registry, giao diện vật lý và StationKernel. Đóng băng 100 lượt gồm năm kịch bản, bốn policy và năm seed. | Nghiệm thu kỹ thuật refactor. Claude Code ghi vai trò implementation lớn trong [audit căn chỉnh](handoff/README.md#archive-audit_backend_simulator_alignment). [Manifest đóng băng](../eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json). |

Các benchmark MVP đo cấu hình bãi, seed và tập tải của thời điểm tạo. Dùng [hồ sơ simulator](../eval/evidence/2026-11-22/SIMULATOR_EVAL_EVIDENCE.md) để chọn đối chứng có cùng điều kiện.

## 2. AI, an toàn và review liên nhánh

| Mốc | Sản phẩm hoặc đóng góp kỹ thuật | Trạng thái và vai trò có nguồn |
|---|---|---|
| Governance Phase 1 · 2026-11-24–25 | Phân định PRD, hiện trạng code và baseline. Review phát hiện workload vượt năng lực và giới hạn khi dùng số liệu sự cố cho MT1/MT4. | Claude Code soạn và remediation. Codex review độc lập, re-review kỹ thuật PASS, closure thuộc Human. [Review](handoff/README.md#archive-review_phase1_result) · [Re-review](handoff/README.md#archive-rereview_phase1_result). |
| Audit liên nhánh · 2026-11-25 | Đối chiếu AI-4 và tích hợp web/backend với Unified Core, tìm rủi ro sandbox, consent và hợp đồng. | Claude Code tự audit X-01. Codex review độc lập X-02, candidate khi đó CHANGES_REQUIRED. [X-01](handoff/README.md#archive-cross_branch_alignment_audit) · [X-02](handoff/README.md#archive-cross_branch_independent_review). |
| AI-4 · 2026-11-24–26 | WHY đọc DecisionTrace theo vai trò, WHAT-IF chạy fork, HOW-TO trả gợi ý hữu hạn. Các gate bổ sung fixture, measurement và harness trình duyệt. | Vai trò và môi trường ghi theo từng mốc trong [chỉ mục AI-4](../eval/evidence/FILE_INDEX.md) và [JOURNAL](../JOURNAL.md). |
| AI-1 G0–G4 · 2026-11-26–12-01 | Thương lượng SLA, approval hai bước, idempotency và grounding NL. Hồ sơ ghi 48 lượt ablation và 40 câu holdout offline. | Tích hợp và kiểm thử theo journal, review độc lập có cổng riêng. [Registry](FEATURE_REGISTRY.md#2-registry-chức-năng) · [Hotfix re-acceptance](handoff/README.md#archive-chargepilot_hotfix_reacceptance). |
| Hotfix V2 · 2026-12-01 | Cô lập giới hạn đăng nhập trong test, ràng buộc thẻ xác nhận booking và sửa phủ định theo mệnh đề. | Codex triển khai/tự kiểm phần đầu, Antigravity tiếp quản phần AI-1 sau review. [Implementation](handoff/README.md#archive-hotfix_v2_implementation_report) · [Final patch](handoff/README.md#archive-hotfix_v2_final_patch_report). |

## 3. Demo 3D và Interactive Showcase

| Gate | Sản phẩm hoặc đóng góp kỹ thuật | Trạng thái và vai trò có nguồn |
|---|---|---|
| G0 · 2026-12-02 | Khoá baseline demo 3D, route và snapshot trước đổi topology. | Codex kiểm theo chỉ thị Human. [Tiến độ port](handoff/README.md#archive-demo_port_progress). |
| G1 · 2026-12-02 | Trạm sản phẩm hybrid_9port 260 kW, kiểm cấu hình và parity. | Codex dựng nền v1, Gemini tiếp quản remediation theo Human. [G1](handoff/README.md#archive-product_finalization_g1_report). |
| G2 · 2026-12-03 | SimulationClock thống nhất với hold lease và heartbeat. | Gemini triển khai và tự kiểm. [G2](handoff/README.md#archive-product_finalization_g2_report). |
| G3 · 2026-12-03 | typical_day đưa nhu cầu và sự cố vào Live, kèm REST/WS metadata. | Commit 25e7f15 ghi hoàn tất. [G3](handoff/README.md#archive-product_finalization_g3_report). |
| G4 · 2026-12-03 | Battle Operator-only chạy hai simulator độc lập trên cùng đầu vào. | Gemini triển khai và kiểm chứng. [G4](handoff/README.md#archive-product_finalization_g4_report). |
| G5 · 2026-12-03 | Hợp nhất tính năng và hai vai trò trên route /, giữ redirect tương thích. | Gemini triển khai, accepted mirror 599050e theo bản lưu. [G5](handoff/README.md#archive-product_finalization_g5_report). |
| G6-A · 2026-12-03 | Phiên bản SQLite riêng từng run và persona loopback, rút các chế độ cũ. | Codex v1, Gemini remediation v2, accepted tại 2dff9d3. [G6-A](handoff/README.md#archive-product_finalization_g6_report). |
| G6-B · 2026-12-03 | Tối ưu trace readback với 12 lượt đo G6-A/B bằng SQLite WAL và mock. | Codex triển khai và đo, Human quyết phạm vi. [G6-B](handoff/README.md#archive-product_finalization_g6b_report) · [Bảng đo](../eval/evidence/g6-b-showcase/comparison.md). |
| G6-C.1–C.3 · 2026-12-03 | Inventory, đóng gói Docker, template smoke và hợp nhất tài liệu sản phẩm. | C.1, C.2 v2, C.3 v2 accepted. Gemini thực hiện C.3/remediation. Human hoãn C.4 tới G7.6. [C.1](handoff/README.md#archive-g6c_cleanup_manifest) · [C.2](handoff/README.md#archive-product_finalization_g6c2_report) · [C.3](handoff/README.md#archive-product_finalization_g6c3_report). |

## 4. Nền dữ liệu và quản trị bằng chứng

| Gate | Sản phẩm hoặc đóng góp kỹ thuật | Trạng thái và vai trò có nguồn |
|---|---|---|
| G7.0 · 2026-12-04 | Thiết kế PostgreSQL, run scope, versioned catalogs và tài khoản bền. | ChatGPT thiết kế, Human cho triển khai G7.1 cô lập. [Thiết kế](handoff/README.md#archive-product_finalization_g7_design) · [ADR-023 Proposed](adr/ADR-023-postgresql-data-foundation.md). |
| G7.1 · 2026-12-04 | PostgreSQL migration 0001–0006, schema test riêng, checkpoint trung gian một run. | ChatGPT v1, Codex remediation v2. Human duyệt tiếp G7.2. [G7.1](handoff/README.md#archive-product_finalization_g7_1_report). |
| G7.2 · 2026-12-04 | Revision VF3/VF8/VF9, ghim catalog, tách provider sản phẩm và benchmark lịch sử. | Copilot v2, ChatGPT hoàn thiện v3, Human chọn profile DC và xác nhận PASS. [G7.2](handoff/README.md#archive-product_finalization_g7_2_report). |
| G7.3 · 2026-12-04 | Migration 0008, biểu giá tuần theo ngày mô phỏng, chi phí điện lưới theo bản ghim. | Human xác nhận local verification và mở G7.4. [G7.3](handoff/README.md#archive-product_finalization_g7_3_report). |
| G7.4A/B1 · 2026-12-04 | Scope cho 13 bảng vận hành, credential và nhiều xe theo chủ sở hữu. | Human xác nhận hai checkpoint trước B2. [G7.4A](handoff/README.md#archive-product_finalization_g7_4a_report) · [B1](handoff/README.md#archive-product_finalization_g7_4b1_report). |
| G7.4B2 · 2026-12-04 | Run tuần tự và fence request/job, snapshot cuối. Hotfix đảm bảo rollback khi advisory lock mất giữa thao tác. | Human quyết D7-02. ChatGPT triển khai B2, Codex tái hiện/sửa hotfix, Human duyệt sau review độc lập. [B2](handoff/README.md#archive-product_finalization_g7_4b2_report) · [Hotfix](handoff/README.md#archive-handoff_history_2026-12-04_g74). |
| G7.5 · 2026-12-04 | Dọn residue persona/SQLite, CI PostgreSQL, measurement credential và chỉ mục hồ sơ. | Human giao gate; Codex v1 triển khai/tự kiểm, ChatGPT tiếp quản v2 sau hết quota để sửa index sạch/CI và hoàn tất kiểm chứng. Review độc lập và phê duyệt G7.5 còn mở. [G7.5](handoff/CURRENT_REPORT.md). |
| G7.5B · 2026-12-04 | Verifier v2 local PASS được đối chiếu với working tree. Archive byte-identical, ledger đóng góp, chính sách artifact và kiểm thử theo tầng. | Human giao lại Codex. Tình trạng ma trận và quyết định di dời xem [checkpoint](handoff/HANDOFF.md). |
| G7.5B v2 · 2026-12-04 | Archive handoff nguyên byte, sửa verifier độc lập, trạm CP-01 248,21 kW. | Human chốt cấu hình, ChatGPT sửa candidate; Human cung cấp full verifier exit 0, mirror 20d7fc8. [Báo cáo](handoff/CURRENT_REPORT.md). |
| G7.6 · 2026-12-04 | Tích hợp cuối (C.4): provenance Docker, restart, backup/restore, Chromium, đo PostgreSQL và đối chứng lịch sử. | Human giao ChatGPT thực hiện, Codex kiểm lại Browser E2E và Docker final trên v2. Human duyệt G7.6 trước khi mở G8.1. [G7.6](handoff/CURRENT_REPORT.md#g76-v2) · [Roadmap](handoff/README.md#archive-product_finalization_g7_design). |
| G8.1 · 2026-12-05 | Demo Launcher cục bộ cho Presentation, checkpoint PostgreSQL và vòng đời Showcase. | Human chốt phạm vi, Codex triển khai và tự kiểm. [Bàn giao](handoff/HANDOFF.md). |

## Tra nhanh theo thành viên (tên trong WORKLOG)

| Thành viên theo nguồn | Đóng góp có bằng chứng trực tiếp | Nguồn đối chiếu |
|---|---|---|
| Le Hien Hieu | Simulator hybrid EV2Gym, profile DC VinFast, replay, MVP-2 DC và MVP-3 AC/Global Optimizer, hướng dẫn BE tích hợp. | [WORKLOG 19/11](../WORKLOG.md#2026-11-19), [21/11](../WORKLOG.md#2026-11-21), PR #7; [evidence simulator](../eval/evidence/2026-11-22/SIMULATOR_EVAL_EVIDENCE.md). |
| LufkyMama | Thiết kế contract/skeleton, backend, Guard, auth, LiveStation, tích hợp hybrid, chạy lại R&D, CI và deploy thử ở giai đoạn đầu. | [WORKLOG 16/11](../WORKLOG.md#2026-11-16), [17/11](../WORKLOG.md#2026-11-17), [19/11](../WORKLOG.md#2026-11-19), [21/11](../WORKLOG.md#2026-11-21), [22/11](../WORKLOG.md#2026-11-22); PR #1, #2, #5, #8–10. |
| HaiVuu | Agent SSE, quick reply, prompt hybrid; sửa các vấn đề Agent/DB và evidence F1 thủ công (WIP tại ngày ghi). | [WORKLOG 21/11](../WORKLOG.md#2026-11-21), [22/11](../WORKLOG.md#2026-11-22); PR #6, #12; [F1](../eval/evidence/2026-11-22/AGENT_MANUAL_EVAL.md). |
| LamBui | Màn vận hành desktop/hybrid, SiteMap, khôi phục tích hợp approval, UI fixes và hook thu AI log. | [WORKLOG 18/11](../WORKLOG.md#2026-11-18), [20/11](../WORKLOG.md#2026-11-20), [21/11](../WORKLOG.md#2026-11-21); PR #3, #4. |

Sau 22/11, WORKLOG có tổng kết cấp đội theo giai đoạn, không gắn cá nhân cho mọi gate. Không suy ra người sở hữu toàn bộ AI-1, AI-4, Unified Core, UI 3D hay Product G0–G7 từ tên agent hoặc tác giả commit mirror. Cần đối chiếu PR/assignment gốc và xác nhận thành viên để bổ sung attribution chi tiết. Tóm tắt theo người ở đây không bao gồm phần đóng góp chưa có nguồn xác minh và không phải bảng chấm điểm.

## Cách truy nguồn đóng góp

| Nguồn ghi tên | Vai trò có bằng chứng | Mốc và nguồn trực tiếp |
|---|---|---|
| LufkyMama | Thiết kế skeleton và CI, tích hợp SC-16, implementation backend, triển khai môi trường thử tại mốc 22/11 | [16/11](../WORKLOG.md#2026-11-16) · [17/11](../WORKLOG.md#2026-11-17) · [21/11](../WORKLOG.md#2026-11-21) · [22/11](../WORKLOG.md#2026-11-22) |
| Le Hien Hieu | Implementation simulator hybrid, profile VinFast và replay. Sau đó phát triển optimizer MVP-2/MVP-3 | [19/11](../WORKLOG.md#2026-11-19) · [21/11](../WORKLOG.md#2026-11-21) · [Evidence simulator](../eval/evidence/2026-11-22/SIMULATOR_EVAL_EVIDENCE.md) |
| LamBui | Implementation UI vận hành, SiteMap, hook Antigravity và tích hợp phê duyệt | [18/11](../WORKLOG.md#2026-11-18) · [19/11](../WORKLOG.md#2026-11-19) · [20/11](../WORKLOG.md#2026-11-20) · [21/11](../WORKLOG.md#2026-11-21) |
| HaiVuu | Implementation SSE/prompt hybrid và bằng chứng F1 thủ công theo worklog. PR #12 còn mở tại mốc ghi | [21/11](../WORKLOG.md#2026-11-21) · [22/11](../WORKLOG.md#2026-11-22) · [F1 thủ công](../eval/evidence/2026-11-22/AGENT_MANUAL_EVAL.md) |
| Human Supervisor | Quyết định phạm vi và phê duyệt checkpoint. G7.4 D7-02 về run tuần tự và dữ liệu bền | [Bản lưu G7.4](handoff/README.md#archive-handoff_history_2026-12-04_g74) · [Checkpoint](handoff/HANDOFF.md) |
| Tác giả, agent và reviewer theo từng báo cáo sau 22/11 | Triển khai, tự kiểm và review độc lập ghi theo từng gate. UNKNOWN khi chưa có nguồn gắn công việc cụ thể với thành viên | [Chỉ mục handoff](handoff/README.md) · [JOURNAL](../JOURNAL.md) |

1. [WORKLOG](../WORKLOG.md) và [JOURNAL](../JOURNAL.md) ghi tên/handle theo nhiệm vụ và thời điểm tích hợp.
2. [Chỉ mục handoff](handoff/README.md) phân biệt người quyết định, người thực hiện và reviewer. Báo cáo người thực hiện mô tả kết quả tự kiểm.
3. [Chỉ mục evidence](../eval/evidence/FILE_INDEX.md) đưa đến tệp raw theo giai đoạn và môi trường. Thuộc tính tác giả của mirror chỉ nhận diện snapshot.

Các mốc local PostgreSQL đã được Human xác nhận theo từng bước có điều kiện phụ thuộc ghi trong báo cáo. [Các checkpoint đã nghiệm thu](handoff/README.md#archive-handoff_history_2026-12-04_g74).
