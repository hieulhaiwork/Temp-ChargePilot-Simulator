# HANDOFF — ChargePilot (Current Checkpoint)

> **Trạng thái bền hiện hành của nhánh `feature/demo-showcase` (Interactive Showcase).**
> Toàn bộ lịch sử checkpoint trước G6-C.3 (từ Phase 1 đến G6-C.2 v2) được lưu nguyên bản tại [`HANDOFF_HISTORY_2026-12-03.md`](HANDOFF_HISTORY_2026-12-03.md).
> Quy tắc làm việc chung cho mọi agent ở [`../../AGENTS.md`](../../AGENTS.md); bối cảnh sản phẩm nhanh ở [`../../PROJECT_CONTEXT.md`](../../PROJECT_CONTEXT.md).

---

## 0. Giao thức tiếp nhận & kiểm soát xung đột

1. Đọc `AGENTS.md` và tệp này (`HANDOFF.md`) trước mọi thao tác.
2. Chạy `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`, `git rev-parse --short HEAD` và đối chiếu với §5. Nếu lệch, phân loại:
   - `MINOR`: thiếu tham chiếu nhỏ → ghi nhật ký và tiếp tục.
   - `RECOVERABLE`: checkpoint cũ hơn workspace → đối chiếu chỉ đọc, **repository thắng checkpoint**.
   - `BLOCKING`: xung đột khoá hoặc nguy cơ ghi đè công việc chưa commit → dừng thao tác bị ảnh hưởng và báo Human.
3. Mọi agent dùng chung một thư mục làm việc cục bộ; thay đổi chưa commit là trạng thái hợp lệ. **Cấm** `reset`, `clean`, `stash`, `checkout`/`restore`, `commit`, `push`, `merge`, `rebase` khi chưa có duyệt.
4. Ghi nhận khoá chỉnh sửa tại §6 trước khi sửa tệp; chỉ đạt `HANDOFF_READY` khi đã cập nhật kết quả, bằng chứng, trạng thái Git, việc tiếp theo và **nhả khoá**.

---

## 1. Các mốc đã nghiệm thu (Accepted Checkpoints)

| Gate | Trạng thái | Mirror / Ref đã nghiệm thu | Báo cáo / Bằng chứng |
|---|---|---|---|
| **G5 (v1–v3 + R13)** | `ACCEPTED` | `599050e` (Unified Interactive Showcase trên `/`) | [`PRODUCT_FINALIZATION_G5_REPORT.md`](PRODUCT_FINALIZATION_G5_REPORT.md) |
| **G6-A v2** | `ACCEPTED` | `2dff9d322cb8e3ab90a0b60d9828a398c5f4a9f2` (SQLite-only, local personas, retire Forecast/Replay/Experiment) | [`PRODUCT_FINALIZATION_G6_REPORT.md`](PRODUCT_FINALIZATION_G6_REPORT.md) |
| **G6-B v1** | `ACCEPTED` | `a38ed171571729c60dff7b643baa90331ab6b8da` (tối ưu trace readback, 12/12 JSON checksums, 18/18 Turbopack) | [`PRODUCT_FINALIZATION_G6B_REPORT.md`](PRODUCT_FINALIZATION_G6B_REPORT.md) |
| **G6-C.1** | `ACCEPTED` | `5e28d0a946c351d7f53053369fc7cc61edb539f6` (Cleanup Manifest & Inventory) | [`G6C_CLEANUP_MANIFEST.md`](G6C_CLEANUP_MANIFEST.md) |
| **G6-C.2 v2** | `ACCEPTED` | `3a3b3ab22b6c04116fc87b45c0cb461eb9a50ddf` (Docker F04, R08/R09/R11, F06 docs checker, R1–R2 eval `--smoke`) | [`PRODUCT_FINALIZATION_G6C2_REPORT.md`](PRODUCT_FINALIZATION_G6C2_REPORT.md) |

---

## 2. Phạm vi gate hiện tại — G6-C.3 (Documentation Cleanup & Repository Rationalization)

- **Mục tiêu:** Hợp nhất, viết lại, tổ chức lại và dọn tài liệu lỗi thời để kho mã phản ánh chính xác sản phẩm cuối **Interactive Showcase**; kích hoạt `python scripts/check_docs.py --all` trong CI sau khi clean-tree projection đạt 0 lỗi.
- **Trong phạm vi:**
  - C.3.1: `AGENTS.md` hợp nhất, adapter `CLAUDE.md`/`GEMINI.md`, `PROJECT_CONTEXT.md`, `frontend/AGENTS.md`, `src/simulator/AGENTS.md`, lưu trữ `HANDOFF_HISTORY_2026-12-03.md` và rút gọn `HANDOFF.md`, ghi nhận nghiệm thu G6-C.2 v2.
  - C.3.2: Viết lại toàn bộ tài liệu sản phẩm hiện hành (`README.md`, `ARCHITECTURE.md`, `docs/architecture_diagram.md`, `docs/PRD.md`, `docs/FEATURE_REGISTRY.md`, `docs/business-overview.md`, `config/README.md`, `frontend/README.md`, `eval/README.md`, `src/simulator/README.md`, `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md`).
  - C.3.3: Phân loại ADR (`docs/adr/README.md`, thêm `ADR-021`, `ADR-022`), dọn `docs/mockups/` và 4 prompt lỗi thời sau xác minh Git recovery, chuyển `README_boilerplate.md` sang `docs/guide/templates/README_boilerplate.md`, tạo chỉ mục `docs/README.md`.
  - C.3.4: Tạo `eval/evidence/README.md` và `docs/DELIVERABLES.md`, rà soát trung thực `JOURNAL.md`, `WORKLOG.md`, `presentation/README.md`.
  - C.3.5: Xử lý toàn bộ lỗi kiểm tài liệu trên clean projected tree, mở rộng allowlist `scripts/check_docs.py`, kích hoạt `python scripts/check_docs.py --all` trong `.github/workflows/ci.yml`, viết `docs/handoff/PRODUCT_FINALIZATION_G6C3_REPORT.md`.
- **Cấm trong G6-C.3:** Không đổi thuật toán optimizer, vật lý simulator, Guard, AI-1/AI-4, business logic backend, schema DB/migrations, auth, hành vi frontend, OpenAPI/TS schema, dependency versions, frozen evidence. Không triển khai public Showcase, không sửa Battle Docker provenance, không xoá `frontend/public/chargepilot-replay.html`, không bắt đầu G6-C.4, không commit/push/merge.

---

## 3. Trạng thái kiểm chứng gần nhất

- **G6-C.3 v2 (`G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`):** Đã hoàn tất 4 mục khắc phục mục tiêu **R1–R4** (chi tiết tại [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12):
  - **R1 (P0):** `docs/README.md` phân định `RESEARCH-SC-16.pdf` là tài liệu nghiên cứu cục bộ/ngoài kho mã (không theo dõi trong Git); `scripts/check_docs.py --all` đạt **0 lỗi** trên cả cây cục bộ lẫn **strict clean projected tree** (`822` tệp sạch, loại `275` tệp khớp `.gitignore` qua `git check-ignore --no-index` kể cả `docs/research/RESEARCH-SC-16.pdf` và `eval/results/report.md`, loại `86` tệp đã xoá; kiểm `51` guidebook md + `25` product md, `171` links, `4` anchors, `619` declared repo paths).
  - **R2 (P1):** Đồng bộ nhất quán `docs/FEATURE_REGISTRY.md` §§0–7 (AI-1 G0–G4, AI-4/DecisionTrace, SQLite-only + 6 bảng audit/trace/negotiation đã xác minh, Interactive Showcase `/`, rút Forecast/stubs, bảo lưu nguyên nhãn quyết định Human 25/11 ở §5–§6, cập nhật §7 G2).
  - **R3 (P2):** Chuẩn hoá lệnh venv cô lập `.simulator` và phân định rõ quy định AI log hook (người dùng cục bộ vs cộng tác viên phát triển AI) trong `README.md`.
  - **R4 (P2):** Dọn **comment-only** tham chiếu `docs/mockups/` trong 4 tệp frontend (`globals.css`, `Icon.tsx`, `blocks.tsx`, `status.tsx` — 0 thay đổi hành vi/CSS/JSX; `0` hit còn lại) và làm rõ khung lịch sử mở đầu `PRD.md`, `business-overview.md`, `SIMULATOR_INTEGRATION_CONTRACT.md`.
  - `tests/test_check_docs.py` (`5/5`), `git diff --check`, và SHA-256 `HANDOFF_HISTORY_2026-12-03.md` / frozen baseline / G5 baseline đều **PASS**.
- **Mốc đã nghiệm thu trước đó (G6-C.2 v2 @ `3a3b3ab` — không chạy lại trong G6-C.3 v2):** Backend `1115/1115`, `eval/tests` `30/30`, minimal simulator `180/180`, frontend `107/107` + Turbopack `18/18` (kiểm chứng xuyên tầng + Docker thật thuộc G6-C.4).

---

## 4. Blocker & Quyết định Human đang trì hoãn

| Mục | Trạng thái | Ghi chú |
|---|---|---|
| Real `docker build` / `docker-smoke` | Chờ **G6-C.4** | Host WSL2 không chạy Docker daemon (`/var/run/docker.sock` vắng) |
| Public Showcase deployment & Battle provenance trong Docker | **DEFERRED** | `trace_revision()` yêu cầu Git; không copy `.git` vào image, không nới loopback/persona |
| Ngừng URL công khai `frontend/public/chargepilot-replay.html` (R08) | **CHỜ HUMAN** | CLI đã dùng `src/simulator/viewer/chargepilot-replay.html`; chỉ xoá file public khi Human duyệt |
| Xử lý local-only AI-4 raw bundles (`eval/evidence/2026-11-26-ai4-g{5,6b}/`, E09) | **CHỜ HUMAN** | Chưa xoá bất kỳ raw evidence nào |
| Hồ sơ nộp BTC còn thiếu (Pitch deck `.pptx`, Video demo, Live URL, AI logs portal receipt) | **CHỜ TEAM / HUMAN** | Ghi trung thực trạng thái `INCOMPLETE` / `NOT_VERIFIED` trong `docs/DELIVERABLES.md` |

---

## 5. Trạng thái Git hiện tại

- **Nhánh / Local HEAD:** `feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129` (không commit/push/merge).
- **Trạng thái cuối G6-C.3 v2:** `173` tệp tracked thay đổi/xoá + `20` mục untracked (`+4` tệp tracked so với G6-C.3 v1 do 4 tệp frontend sửa comment-only). Mirror `3a3b3ab` / `2bf614b` không tồn tại cục bộ (`RECOVERABLE`, không checkout mirror).

---

## 6. Agent & Khoá chỉnh sửa

- **KHÔNG CÓ AGENT ĐANG GIỮ KHOÁ** (`G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`).
- **G6-C.3 v2 (R1–R4) — Gemini ĐÃ NHẢ KHOÁ lúc 22:48 +0700 ngày 03/12/2026.**
- **G6-C.3 v1 — Gemini ĐÃ NHẢ KHOÁ lúc 22:25 +0700 ngày 03/12/2026** (`CHANGES_REQUIRED @ mirror 2bf614b` — đã đóng toàn bộ R1–R4 trong G6-C.3 v2).

---

## 7. Việc tiếp theo

1. **Independent Reviewer:** Nghiệm thu độc lập delta G6-C.3 v2 (R1–R4) trên clean checkout (`python scripts/check_docs.py --all`) và [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12.
2. **G6-C.4 (chỉ sau khi G6-C.3 v2 được nghiệm thu):** Thực thi real `docker build` / `docker-smoke` trên máy có Docker daemon và kiểm chứng hồi quy xuyên tầng cuối cùng.
3. **Human Supervisor:** Quyết các mục trì hoãn ở §4 (URL công khai `frontend/public/chargepilot-replay.html`, public Showcase deployment & Battle provenance trong Docker, lưu trữ local-only AI-4 raw bundles, bổ sung Student IDs và các deliverable còn thiếu trong `docs/DELIVERABLES.md`).

---

## 8. Nhật ký checkpoint gần nhất

- **03/12 22:48 +0700, Gemini, `bc1bae1`** — `G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Hoàn tất khắc phục mục tiêu **G6-C.3 v2 (R1–R4)** sau review `2bf614b`: R1 sửa `docs/README.md` line 51 (tách `RESEARCH-SC-16.pdf` thành tài liệu cục bộ/ngoài kho mã), R2 đồng bộ `docs/FEATURE_REGISTRY.md` §§0–7 (AI-1 G0–G4, AI-4/DecisionTrace, SQLite-only + 6 bảng đã xác minh, Interactive Showcase, rút Forecast stubs, giữ nguyên nhãn quyết định Human 25/11), R3 sửa lệnh `.simulator` venv & ghi chú AI log hook trong `README.md`, R4 dọn comment-only `docs/mockups/` ở 4 tệp frontend + khung lịch sử mở đầu `PRD.md`/`business-overview.md`/`SIMULATOR_INTEGRATION_CONTRACT.md`. Xác minh `check_docs.py --all` PASS trên cả cây cục bộ và strict clean projected tree (loại `275` tệp gitignored bằng `git check-ignore --no-index`, xác nhận vắng `RESEARCH-SC-16.pdf` & `eval/results/report.md`), `tests/test_check_docs.py` `5/5`, `git diff --check` PASS. Cập nhật [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12 và nhả khoá.

- **03/12 22:25 +0700, Gemini, `bc1bae1`** — `G6_C3_READY_FOR_REVIEW` · `HANDOFF_READY`. Hoàn tất G6-C.3 (C.3.1–C.3.5): hợp nhất `AGENTS.md` + adapter `CLAUDE.md`/`GEMINI.md` + `PROJECT_CONTEXT.md` + `HANDOFF_HISTORY_2026-12-03.md`; viết lại toàn bộ tài liệu sản phẩm hiện hành (`README.md`, `ARCHITECTURE.md`, `docs/architecture_diagram.md`, `PRD.md`, `FEATURE_REGISTRY.md`, `business-overview.md`, `config/frontend/eval/simulator` READMEs); thêm `ADR-021`/`ADR-022`, phân loại toàn bộ ADR, tạo `docs/README.md`, `eval/evidence/README.md`, `docs/DELIVERABLES.md`; chuyển `README_boilerplate.md` sang `docs/guide/templates/`, xoá `docs/mockups/` (60 tệp) và 4 prompt cũ (đều khôi phục được từ `bc1bae1`); mở rộng `scripts/check_docs.py` (25 docs + `DOCUMENTED_GENERATED_PATHS`, `5/5` tests), đạt **0 lỗi** trên cả cây cục bộ và clean projected tree, kích hoạt `python scripts/check_docs.py --all` trong CI. Lưu [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) và nhả khoá.
- **03/12 21:55 +0700, Gemini, `bc1bae1`** — `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY` (đã nghiệm thu độc lập tại mirror `3a3b3ab`).
- **Lịch sử đầy đủ trước 03/12 22:11:** xem [`HANDOFF_HISTORY_2026-12-03.md`](HANDOFF_HISTORY_2026-12-03.md).
