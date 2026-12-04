# Chỉ mục tài liệu ChargePilot (`docs/`)

> Tài liệu trung tâm điều hướng toàn bộ kho mã **ChargePilot Interactive Showcase** (nhánh `feature/demo-showcase`).
> Tài liệu lịch sử được tách rõ ở mục 5 và **không** đại diện cho hướng dẫn vận hành sản phẩm hiện hành.

---

## 1. Sản phẩm hiện hành (Current Product)

- [Lịch sử phát triển](DEVELOPMENT_HISTORY.md) — Các mốc từ SC-16, Unified Core và AI đến G7, kèm nguồn vai trò và bằng chứng.

- [`README.md`](../README.md) — Tổng quan sản phẩm, kiến trúc, benchmark và **Quick Start duy nhất** cho Interactive Showcase cục bộ.
- [`PROJECT_CONTEXT.md`](../PROJECT_CONTEXT.md) — Tóm tắt nhanh (≤ 60 giây) về sản phẩm, kiến trúc và bất biến.
- [`ARCHITECTURE.md`](../ARCHITECTURE.md) — Kiến trúc hệ thống, cấu trúc thư mục, ranh giới phụ thuộc và 4 lớp benchmark.
- [`docs/architecture_diagram.md`](architecture_diagram.md) — Sơ đồ tổng thể, 3 luồng runtime chính (Live/Guard, AI-1/AI-4, Battle/Standalone) và mô hình 4 tầng.
- [`docs/PRD.md`](PRD.md) — Yêu cầu gốc (PRD v0.4) kèm đối chiếu phạm vi Interactive Showcase hiện tại.
- [`docs/FEATURE_REGISTRY.md`](FEATURE_REGISTRY.md) — Bảng truy vết chức năng → code → test → bằng chứng.
- [`docs/business-overview.md`](business-overview.md) — Bối cảnh bài toán và mục tiêu nghiệp vụ.
- [`docs/DELIVERABLES.md`](DELIVERABLES.md) — Đánh giá trung thực 10 hạng mục nộp BTC.

---

## 2. Tài liệu phát triển, cấu hình, Simulator & Eval

- [`config/README.md`](../config/README.md) — Chọn/thêm station profile (`hybrid_9port`), kịch bản Interactive/Battle, policy, seed catalog và biểu giá.
- [`frontend/README.md`](../frontend/README.md) — Ứng dụng web Next.js 16 tại `/`, hợp đồng OpenAPI/TS và lệnh `make web-check`.
- [`src/simulator/README.md`](../src/simulator/README.md) — Unified Core `StationKernel`, CLI nghiên cứu `src/simulator/run.py` và viewer standalone `src/simulator/viewer/chargepilot-replay.html`.
- [`eval/README.md`](../eval/README.md) — Phân loại offline template smoke (`--smoke`), AI eval, research benchmark, performance benchmark và frozen baseline.
- [Chỉ mục bằng chứng từng tệp](../eval/evidence/FILE_INDEX.md) · [Điều hướng nhóm gốc](../eval/evidence/README.md).
- [Quick Start PostgreSQL test](../README.md#4-khởi-chạy-nhanh-quick-start) · [Các tầng kiểm thử và CI](../README.md#kiểm-thử-theo-tầng) · [Bàn giao reviewer](handoff/CURRENT_REPORT.md). Thiết lập runner từ giai đoạn đầu có trong [hồ sơ CI](plan/55-ci-runner.md).

---

## 3. Quy tắc cộng tác & Handoff cho Agent

- [`AGENTS.md`](../AGENTS.md) — Quy tắc hợp nhất duy nhất cho mọi AI coding agent (`CLAUDE.md` và `GEMINI.md` là adapter trỏ về đây).
- [`frontend/AGENTS.md`](../frontend/AGENTS.md) — Quy tắc riêng cho `frontend/` (bảo toàn khối Next.js).
- [`src/simulator/AGENTS.md`](../src/simulator/AGENTS.md) — Quy tắc riêng cho simulator & minimal isolation.
- [Checkpoint và khoá hiện hành](handoff/HANDOFF.md) · [Chỉ mục hồ sơ bàn giao từng tệp](handoff/README.md).
- [`docs/communication/HUMAN_AGENT_COMMUNICATION.md`](communication/HUMAN_AGENT_COMMUNICATION.md) — Giao thức báo cáo HACP giữa agent và người giám sát.

---

## 4. Quyết định kiến trúc (ADRs)

- [`docs/adr/README.md`](adr/README.md) — Bảng phân loại ADR-001 … ADR-023. [ADR-023](adr/ADR-023-postgresql-data-foundation.md) lưu đề xuất gốc. [Checkpoint hiện hành](handoff/HANDOFF.md) ghi triển khai và phạm vi Human duyệt.

---

## 5. Hồ sơ lịch sử & nghiên cứu (Historical — Không dùng làm hướng dẫn hiện hành)

- **Lịch sử bàn giao:** [Bản lưu trước G6-C.3](handoff/README.md#archive-handoff_history_2026-12-03) · [Bản lưu khi G7.4 kết thúc](handoff/README.md#archive-handoff_history_2026-12-04_g74) · [Từng báo cáo theo giai đoạn](handoff/README.md).
- **Nghiên cứu & hợp đồng tích hợp lịch sử:** `docs/ai1/` (kế hoạch, review & đánh giá AI-1 G0–G4), `docs/ai4/` (hợp đồng nền & báo cáo AI-4), `docs/refactor/` (báo cáo nghiệm thu Unified Core), `src/simulator/docs/` (hợp đồng tích hợp 22/11 & ghi chú MVP-2/3), và tài liệu nghiên cứu cục bộ/ngoài kho mã RESEARCH-SC-16.pdf (không theo dõi trong Git; chỉ lưu cục bộ khi cần tham khảo).
- **Kế hoạch & thiết kế giai đoạn đầu (Historical):** `docs/plan/` (trừ `55-ci-runner.md`; lưu ý [`docs/plan/56-deploy-render-image.md`](plan/56-deploy-render-image.md) là bối cảnh deploy thử nghiệm cũ, không đại diện cho public Showcase deployment hiện hành), `docs/design/`, `docs/ui-demo-integration/` (giữ lại báo cáo/review kỹ thuật; 3 prompt nhiệm vụ cũ đã được gỡ bỏ và có thể khôi phục từ Git commit `bc1bae1`).
- **Mockup UI cũ (đã gỡ bỏ trong G6-C.3):** Thư mục mockup cũ (60 tệp HTML/SVG/CSS của các màn hình tách rời cũ) đã bị loại khỏi nhánh Interactive Showcase vì không còn đại diện cho sản phẩm và không có phụ thuộc runtime/build/test; toàn bộ tệp gốc vẫn lưu trong lịch sử Git tại commit `bc1bae1`.

---

## 6. Tài liệu tham chiếu của BTC (Organizer Reference)

- [`docs/guide/README.md`](guide/README.md) — AI20K Technical Guidebook (giữ nguyên vẹn).
- [`docs/guide/deliverables/checklist.md`](guide/deliverables/checklist.md) — Checklist 10 hạng mục nộp bài.
- [`docs/guide/templates/README_boilerplate.md`](guide/templates/README_boilerplate.md) — Mẫu README gốc của BTC (chuyển từ thư mục gốc trong G6-C.3).
- [`JOURNAL.md`](../JOURNAL.md) · [`WORKLOG.md`](../WORKLOG.md) · [`presentation/README.md`](../presentation/README.md) — Nhật ký, worklog và khung bài thuyết trình.

Các báo cáo handoff cũ nằm ngoài repo theo [manifest archive](history-manifest.json). Các liên kết lịch sử nguyên byte trong hồ sơ cũ được tra theo original path; không dùng kết quả cũ làm bằng chứng candidate mới.
