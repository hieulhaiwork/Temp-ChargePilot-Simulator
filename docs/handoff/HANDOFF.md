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
| **G6-C.3 v2** | `ACCEPTED` (independent acceptance được Human xác nhận trong prompt G7.0) | `86d10abad09206983dad6dcd90b9d49ef797a175` | [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12 |
| **G6-C.4** | `DEFERRED` vào G7.6 (Human-approved) | Không thực hiện riêng | Real Docker & final integration verification |
| **G7.1 v2** | `ACCEPTED_FOR_G7.2_ISOLATED_IMPLEMENTATION` | `56a0f061f15e667c31ca0e42ad3b7ce2bf379dc1` | Human xác nhận review độc lập 451 ca, F1 offline/mock và Uvicorn PostgreSQL local. G7.1 local full suite tại [report](PRODUCT_FINALIZATION_G7_1_REPORT.md#5-remediation-v2-trên-cây-local-human). |

| **G7.2 v3** | `ACCEPTED_FOR_G7.3_ISOLATED_IMPLEMENTATION` | Mirror `3c89e8e` + exact G7.2 v3 completion patch; Human local verify PASS và phê duyệt G7.3 | [G7.2 Report](PRODUCT_FINALIZATION_G7_2_REPORT.md) |

| **G7.4A** | `ACCEPTED_FOR_G7.4B_ISOLATED_IMPLEMENTATION` | `58301c5f81d18e9b8abbb6f663e5e15012ee2cc4`; Human local full verification PASS | [G7.4A Report](PRODUCT_FINALIZATION_G7_4A_REPORT.md) |
| **G7.3** | `ACCEPTED_FOR_G7.4_ISOLATED_IMPLEMENTATION` | `06bf22b6e12b554470553461321c98f5b5b95a90`; Human local full verification PASS | [G7.3 Report](PRODUCT_FINALIZATION_G7_3_REPORT.md) |

---

## 2. Phạm vi gate hiện tại — G7.4B2 (Shared local run, lifecycle and fencing)

- **Human-approved direction:** G7 Data Foundation: PostgreSQL-only + shared logical run scope, versioned vehicle/tariff catalogs, resident credential auth; preserve Interactive Showcase, Primary Live Runtime, Battle/sandbox isolation, Guard/AI/physics invariants. Chi tiết [G7 Design](PRODUCT_FINALIZATION_G7_DESIGN.md) và [ADR-023 Proposed](../adr/ADR-023-postgresql-data-foundation.md); không tự nâng ADR Accepted.
- **G7.0 review:** `ACCEPTED_FOR_G7.1_ISOLATED_IMPLEMENTATION`; Human áp dụng patch G7.0 (doc-check PASS) và cho phép G7.1. Chỉ triển khai fresh isolated PG checkpoint, không migration dữ liệu lịch sử.
- **G7.1:** driver, explicit PG URL + schema/migration 0001→0006, JSONB/TIMESTAMPTZ/SQLSTATE + native upsert, Compose local/test, fixture PG, durable singleton run claim trước seed + advisory session lock, direct loopback only. Báo cáo [G7.1 Report](PRODUCT_FINALIZATION_G7_1_REPORT.md).
- **G7.2 v3 hoàn thiện:** Human đã chốt 3 mã canonical và profile DC; PG migration 0007 + seed bất biến + pin, explicit product provider, terminal residual đã qua Guard, isolated Battle/AI, benchmark lịch sử/canonical tách biệt. Xem [G7.2 Report](PRODUCT_FINALIZATION_G7_2_REPORT.md). Human đã gửi local verification PASS và cho phép G7.3; mirror chưa có commit G7.2 hoàn thiện.
- **G7.3:** migration 0008, immutable weekly tariff seed/pin theo ngày mô phỏng, aware lookup, AC projection, phí điện lưới, chat/tool và API/FE, benchmark legacy parity. [G7.3 Report](PRODUCT_FINALIZATION_G7_3_REPORT.md). Human local verification PASS và đã phê duyệt triển khai G7.4; mirror `06bf22b`.
- **G7.4A:** migration 0009 và server-owned DB scope, kiểm thử hai run trên schema test. [Báo cáo G7.4A](PRODUCT_FINALIZATION_G7_4A_REPORT.md). G7.4A accepted sau local verification và mirror exact.
- **G7.4B1:** migration 0010, persistent accounts/owned cars, credential auth, trusted local operator, owner-bound booking and role UI. [Báo cáo G7.4B1](PRODUCT_FINALIZATION_G7_4B1_REPORT.md). Human local verification PASS; mirror `910e1fa` byte-exact 856 files; accepted cho G7.4B2.
- **G7.4B2:** D7-02 Human approved; migration 0011, shared sequential runs on same local DB, server-generated UUID, lifecycle/heartbeat, explicit bound store, REST/WS/SSE/jobs/FE fencing, account sync and final read-only horizon. [Report](PRODUCT_FINALIZATION_G7_4B2_REPORT.md).
- **Ranh giới còn giữ:** độc quyền một active runtime, local loopback, không public; YAML lịch sử chỉ fixture; G7.5 cleanup docs/scripts/CI; G6-C.4 deferred vào G7.6. Không commit/push/merge/deploy, không xoá/import DB.

---

## 3. Trạng thái kiểm chứng gần nhất

- **G7.4B2 hotfix `HANDOFF_READY`, chờ review độc lập và Human duyệt.** Verifier đầy đủ PASS. Backend 1200, lifecycle/fence 145, eval 37, simulator 183, frontend 111, build 18/18 và 16 benchmark PASS. Ca gốc PASS 10/10 trên schema riêng. Xem §9 cho nguyên nhân, rollback và log. [Báo cáo G7.4B2 trước hotfix](PRODUCT_FINALIZATION_G7_4B2_REPORT.md).

- **G7.4B1: HUMAN LOCAL ACCEPTED (mirror `910e1fa` exact)** · `G7_4B1_READY_FOR_REVIEW` · `HANDOFF_READY` (G7.4 INCOMPLETE).** Backend 1188 PASS, focused 87 PASS, eval 37, minimal simulator 183, FE 109, build 18/18, F1 4 × 55, 16 benchmark parity, zero test schemas, static checks PASS. Real local PG16.2/Uvicorn credential + explicit seed + origin + reuse refusal PASS. 220 protected files identical; Human local verification PASS. [Report](PRODUCT_FINALIZATION_G7_4B1_REPORT.md).

- **G7.4A: `G7_4A_READY_FOR_REVIEW` · `HANDOFF_READY` (G7.4 INCOMPLETE).** Backend 1186 PASS, eval 37, focused PostgreSQL 40 and Copilot 56 PASS, simulator 183, frontend 109, build 18/18; F1 4 × 55, 16 benchmark parity, zero test schemas, lint/format/docs/OpenAPI PASS. Actual PG16.2/Uvicorn upgrade unused 0008→0009 + idempotent seeds + scoped plan + reuse refused. 320 protected files identical; no product DB/import/deploy. [Report](PRODUCT_FINALIZATION_G7_4A_REPORT.md). Human local PASS, mirror `58301c5` exact; G7.4A đã accepted cho G7.4B.

- **G7.3: `G7_3_READY_FOR_REVIEW` · `HANDOFF_READY`.** Backend 1183 PASS, eval 37, minimal simulator 183, frontend 109, F1 4 × 55 offline/mock PASS; lint/format/docs/OpenAPI/build PASS. PG16.2/Uvicorn smoke upgrade 0007→0008, vehicle seed preserved, tariff 1/0 inserts 26 periods; Sunday 2700 / Monday 4212; 3 vehicle pins + tariff pin, stopped, reuse refused exit 3. 16 benchmark runs safety 0, historical and Monday parity, Sunday cost lower. [Report](PRODUCT_FINALIZATION_G7_3_REPORT.md). Human local verify PASS và G7.3 đã accepted cho G7.4. Docker image/CI NOT_RUN.

- **G7.2 v3 hoàn thiện trên mirror `3c89e8e`: `G7_2_V3_READY_FOR_REVIEW` · `HANDOFF_READY`.** ChatGPT takeover sau khi Human dừng Luna. Python 3.12.16 + PG16.2 dedicated: backend **1166 PASS**, final PG **38 PASS** (subset, sau bổ sung test assertions), eval **37 PASS**, minimal simulator **183 PASS**, frontend **108 PASS**, typecheck/lint/build 18/18 pages PASS. F1 4 × 55 offline/mock PASS. Actual Uvicorn: G7.1 0006 → 0007, seed 3/0, HTTP200 + FR3, marker stopped, 3 pins, refused DB reuse exit 3. Benchmark 16 matched runs (exact G7.1, historical, canonical seed, PG pinned) safety 0; history parity exact, PG/seed parity exact trừ thời gian; SLA không giảm, unmet tăng nhẹ. Broader Ruff scripts còn 8 lỗi pre-existing riêng log scripts (không sửa); project lint/format/docs/API PASS. [Báo cáo](PRODUCT_FINALIZATION_G7_2_REPORT.md). Human đã apply và chạy verify local PASS, cho phép gate kế tiếp.

- **G7.1 v2 local**: `G7_1_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Đóng 24 lỗi cũ. R1 dùng DEMO-60 fixture có scope và kiểm catalog sản phẩm riêng. R2 cấp tariff fixture cho các oracle WHAT-IF/KPI, kiểm riêng biểu giá sản phẩm. R3 giữ 55 ca và ngưỡng, chọn fixture explicit cho offline/mock. R4 chặn môi trường bẩn trước pip và kiểm hai venv Python 3.12.3 mới. Docker Compose test Healthy, PostgreSQL 16.16, tập trung R1–R4 **199 PASS**, PostgreSQL **82 PASS**, full backend **1.141 PASS**, eval **31 PASS**, simulator **180 PASS**, frontend unit **107 PASS**. F1 offline/mock **55/55 PASS** mỗi chế độ, Ruff/docs/OpenAPI-gen **PASS**. Real Uvicorn loopback **PASS**, exact head 0006, catalog/tariff sản phẩm, persona, marker `stopped`, từ chối reuse và DB không rỗng. [Báo cáo v2, lệnh và hash](PRODUCT_FINALIZATION_G7_1_REPORT.md#5-remediation-v2-trên-cây-local-human).
- **G7.1 v1 mirror**: `G7_1_READY_FOR_HUMAN_VALIDATION` trên snapshot mirror. PostgreSQL 16.2, focused 54, full backend 1.134, eval 30, minimal simulator 180 và frontend 107 PASS. Independent source review ban đầu có hai P1, sửa và re-review xong ở v1. Log Human sau patch ghi backend 1.112 PASS / 22 FAIL, eval 28 PASS / 2 FAIL; đó là baseline của remediation v2. [Bằng chứng mirror và local](PRODUCT_FINALIZATION_G7_1_REPORT.md).

- **G7.0 (`G7_0_READY_FOR_REVIEW` · `HANDOFF_READY`):** targeted code audit @ mirror `86d10ab`, proposed design + ADR-023. `git status --short`, `git diff --stat`, `git diff --check`, `python scripts/check_docs.py --all` **PASS** (51 guidebook + 25 product docs, 179 product links, 4 anchors, 619 repo paths). Hai tài liệu mới chưa nằm trong PRODUCT_REQUIRED_DOCS; targeted local links/root paths review **PASS** (56 links trên 4 file, các path hiện hành tồn tại, 20 proposed paths phân biệt rõ). Tự kiểm scope: chỉ 2 file tracked đổi + 2 file mới cho phép, không operational/migration/config/dependency/test/evidence change; no commit/push. Full regression, PostgreSQL/DB/Docker, real LLM: **NOT_RUN** (design-only). Không tự nghiệm thu độc lập G7.0.

- **G6-C.3 v2 (`G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`):** Đã hoàn tất 4 mục khắc phục mục tiêu **R1–R4** (chi tiết tại [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12):
  - **R1 (P0):** `docs/README.md` phân định `RESEARCH-SC-16.pdf` là tài liệu nghiên cứu cục bộ/ngoài kho mã (không theo dõi trong Git); `scripts/check_docs.py --all` đạt **0 lỗi** trên cả cây cục bộ lẫn **strict clean projected tree** (`822` tệp sạch, loại `275` tệp khớp `.gitignore` qua `git check-ignore --no-index` kể cả `docs/research/RESEARCH-SC-16.pdf` và `eval/results/report.md`, loại `86` tệp đã xoá; kiểm `51` guidebook md + `25` product md, `171` links, `4` anchors, `619` declared repo paths).
  - **R2 (P1):** Đồng bộ nhất quán `docs/FEATURE_REGISTRY.md` §§0–7 (AI-1 G0–G4, AI-4/DecisionTrace, SQLite-only + 6 bảng audit/trace/negotiation đã xác minh, Interactive Showcase `/`, rút Forecast/stubs, bảo lưu nguyên nhãn quyết định Human 25/11 ở §5–§6, cập nhật §7 G2).
  - **R3 (P2):** Chuẩn hoá lệnh venv cô lập `.simulator` và phân định rõ quy định AI log hook (người dùng cục bộ vs cộng tác viên phát triển AI) trong `README.md`.
  - **R4 (P2):** Dọn **comment-only** tham chiếu `docs/mockups/` trong 4 tệp frontend (`globals.css`, `Icon.tsx`, `blocks.tsx`, `status.tsx` — 0 thay đổi hành vi/CSS/JSX; `0` hit còn lại) và làm rõ khung lịch sử mở đầu `PRD.md`, `business-overview.md`, `SIMULATOR_INTEGRATION_CONTRACT.md`.
  - `tests/test_check_docs.py` (`5/5`), `git diff --check`, và SHA-256 `HANDOFF_HISTORY_2026-12-03.md` / frozen baseline / G5 baseline đều **PASS**.
- **Mốc đã nghiệm thu trước đó (G6-C.2 v2 @ `3a3b3ab` — không chạy lại trong G6-C.3 v2):** Backend `1115/1115`, `eval/tests` `30/30`, minimal simulator `180/180`, frontend `107/107` + Turbopack `18/18` (kiểm chứng xuyên tầng + Docker thật từng thuộc G6-C.4, nay deferred vào G7.6).

---

## 4. Blocker & Quyết định Human đang trì hoãn

| Mục | Trạng thái | Ghi chú |
|---|---|---|
| Real `docker build` / `docker-smoke` image backend và CI test provisioning | **NOT_RUN / DEFERRED** | Compose test và Uvicorn local đã PASS. CI backend provisioning cần Human authorization. Docker image smoke cũ dùng production, chưa chạy ở v2. G7.6 full smoke |
| Human backup/checksum/restore và G7.1 acceptance | **CHỜ HUMAN** | Kiểm kê chỉ đọc workspace và Compose project đã ghi trong report v2. Dữ liệu lịch sử bên ngoài phạm vi kiểm kê và review độc lập chờ Human. D7-01…D7-07 còn quyết theo gate |
| Public Showcase deployment & Battle provenance trong Docker | **DEFERRED** | `trace_revision()` yêu cầu Git; không copy `.git` vào image, không nới loopback/persona |
| Ngừng URL công khai `frontend/public/chargepilot-replay.html` (R08) | **CHỜ HUMAN** | CLI đã dùng `src/simulator/viewer/chargepilot-replay.html`; chỉ xoá file public khi Human duyệt |
| Xử lý local-only AI-4 raw bundles (`eval/evidence/2026-11-26-ai4-g{5,6b}/`, E09) | **CHỜ HUMAN** | Chưa xoá bất kỳ raw evidence nào |
| Hồ sơ nộp BTC còn thiếu (Pitch deck `.pptx`, Video demo, Live URL, AI logs portal receipt) | **CHỜ TEAM / HUMAN** | Ghi trung thực trạng thái `INCOMPLETE` / `NOT_VERIFIED` trong `docs/DELIVERABLES.md` |

---

## 5. Trạng thái Git hiện tại

- **Remote implementation trước takeover:** detached exact mirror `910e1fa056d06397a76cda7405394368f9e443c7` cộng patch G7.4B2.
- **Workspace hotfix:** `feature/demo-showcase` tại `81c1ce5577909556f405c9414b6e04b0ca31ade3`. `RECOVERABLE` vì checkpoint ghi mirror trong khi local đã có patch đang làm. Trạng thái cuối gồm 102 tệp tracked đã sửa, 22 tệp untracked và index trống, cùng tập đường dẫn như lúc takeover. Hotfix chỉnh trên các tệp đã có trong patch. `git diff --check` PASS và toàn bộ `git status --short` lưu tại `/tmp/chargepilot-g74b2-hotfix.P019/isolated/final-git-status.txt`.
- **Protected:** revisions 0001–0010, seed catalog/tariff, curve/physics/Guard/optimizer, frozen evidence, CI/logging hooks giữ nguyên. Frontend chỉ lifecycle/run scope, account invalidation, final snapshot và contracts/tests liên quan.

---

## 6. Agent & Khoá chỉnh sửa

- **Codex ĐÃ NHẢ KHOÁ hotfix G7.4B2 (04/12/2026)** — Human duyệt sửa race mất quyền sở hữu run và kiểm chứng trên DB test cô lập. `RECOVERABLE` tại takeover, patch đang làm được giữ lại. `HANDOFF_READY` sau khi verifier đầy đủ PASS. G7.4B2 chờ review độc lập và Human duyệt. G7.5 chờ nghiệm thu G7.4B2.

- **ChatGPT ĐÃ NHẢ KHOÁ G7.4B2 (04/12/2026)** — Human local G7.4B1 PASS, mirror `910e1fa056d06397a76cda7405394368f9e443c7` byte exact (856 files), RECOVERABLE. D7-02 approved: new run on restart, preserve accounts/history, one shared station, multi-session account sync. No commit/push/deploy/import/CI change.

- **ChatGPT ĐÃ NHẢ KHOÁ G7.4B1 (04/12/2026)** — Human local G7.4A PASS, mirror `58301c5f81d18e9b8abbb6f663e5e15012ee2cc4` exact 851 files; RECOVERABLE handoff. G7.4B1 READY_FOR_REVIEW; identity checkpoint, lifecycle/fencing pending. No commit/push/deploy/import historical data/CI changes.

- **ChatGPT ĐÃ NHẢ KHOÁ G7.4A (04/12/2026)** — Human xác nhận local G7.3 PASS (1183 backend, 37 eval, 183 simulator, 109 FE, 16 benchmark, zero test schemas); mirror 06bf22b matches G7.3 byte-for-byte. G7.4A partial implementation `G7_4A_READY_FOR_REVIEW`; G7.4 overall INCOMPLETE. no commit/push/deploy/import historical data/CI change.

- **ChatGPT ĐÃ NHẢ KHOÁ G7.3 (04/12/2026)** — Human xác nhận G7.2 local PASS và phê duyệt G7.3. RECOVERABLE: mirror vẫn 3c89e8e; baseline patch G7.2 đã apply clean và đối chiếu local log. G7_3_READY_FOR_REVIEW · HANDOFF_READY; chỉ G7.3, no commit/push/deploy/CI changes.

- **ChatGPT ĐÃ NHẢ KHÓA G7.2 v3 (04/12/2026)** — Human dừng Luna và trực tiếp chuyển giao; RECOVERABLE, checkout mirror detached sạch tại `3c89e8e`. V3-0–V3-6 hoàn thiện trên cây riêng, test PostgreSQL cô lập; HANDOFF_READY chờ Human apply/review, không commit/push/deploy.

- **Copilot Coding Agent GIỮ KHÓA G7.2 v2 (04/12/2026)** — takeover remediation theo Human-approved prompt. Local branch `feature/demo-showcase` @ `b05054f`, existing G7.1/G7.2 v1 dirty work kept. Report IN_PROGRESS tại [PRODUCT_FINALIZATION_G7_2_REPORT.md](PRODUCT_FINALIZATION_G7_2_REPORT.md). Lock is limited to R0–R4 G7.2 v2; no commit/push/deploy.
- **Copilot Coding Agent ĐÃ NHẢ KHOÁ G7.2 v2 (04/12/2026)** — stopped at `G7_2_V2_PARTIAL_R1`. Explicit product provider and benchmark provider split implemented. Docker/PostgreSQL test environment is unavailable in the current shell, so R2–R4 are NOT_RUN and remain for the next agent.
- **Copilot Coding Agent ĐÃ DỪNG / KHOÁ ĐƯỢC HUMAN CHUYỂN GIAO G7.2 v3 (04/12/2026)** — takeover focused remediation v3. Independent review baseline `CHANGES_REQUIRED`; lock limited to V3-0–V3-6 and evidence updates; no commit/push/deploy/CI changes.
- **Codex G7.2 — khoá lịch sử đã được supersede qua v2/v3 (04/12/2026 +0700)** — Human duyệt implementation và kiểm thử checkpoint PostgreSQL cô lập. Local `feature/demo-showcase` @ `b05054f`, 51 tracked dirty và 9 untracked, index trống. `RECOVERABLE`: mirror riêng, trạng thái checkout khớp handoff G7.1 v2, đủ bốn hash đầu vào. Diff check sạch, không xung đột khóa.
- **Codex ĐÃ NHẢ KHOÁ G7.1 v2 (04/12/2026 +0700)** — `G7_1_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Human duyệt remediation R1–R4, kiểm thử và smoke cục bộ trên DB dùng một lần riêng. Kết quả local và các điểm chờ review ghi ở §3–§5.
- **ChatGPT ĐÃ NHẢ KHOÁ G7.1 (04/12/2026 +0700)** — `G7_1_READY_FOR_HUMAN_VALIDATION` · `HANDOFF_READY`. Human đã cho phép G7.1; G7.0 review accepted isolated implementation; G7.1 independent source re-review không còn P1, real PG regression xanh; Docker/CI/Human inventory và final acceptance pending. Không commit/push/deploy hoặc đụng DB thật.
- **G6-C.3 v2 (R1–R4) — Gemini ĐÃ NHẢ KHOÁ lúc 22:48 +0700 ngày 03/12/2026.**
- **G6-C.3 v1 — Gemini ĐÃ NHẢ KHOÁ lúc 22:25 +0700 ngày 03/12/2026** (`CHANGES_REQUIRED @ mirror 2bf614b` — đã đóng toàn bộ R1–R4 trong G6-C.3 v2).

---

## 7. Việc tiếp theo

1. **Human / Independent Reviewer:** review độc lập hotfix G7.4B2 và bằng chứng §9 trên workspace hiện tại. G7.5 chờ nghiệm thu G7.4B2. CI provisioning và Docker image smoke dành cho các gate sau.
2. **Human Supervisor:** hoàn tất kiểm kê dữ liệu lịch sử ngoài workspace, backup có checksum và diễn tập restore trước khi duyệt migration/import.
3. **G7.4B–6:** hoàn thiện scope/auth và nghiệm thu G7.4, G7.5 cleanup, cuối cùng G7.6 real Docker smoke & regression xuyên tầng (postponed G6-C.4). Public deployment, replay HTML, raw evidence và deliverable còn thiếu vẫn quyết định riêng (§4).

---

## 8. Nhật ký checkpoint gần nhất

- **04/12/2026, Codex, local `81c1ce5` + patch** — tái hiện và sửa race khi advisory lock mất trước khi commit giao dịch. Xác minh rollback, dừng workers, REST/SSE/WS và snapshot cuối. Backend 1200, test gốc 10/10, verifier đầy đủ PASS. `HANDOFF_READY`, nhả khóa, chờ Human.

- **04/12/2026, ChatGPT, mirror `910e1fa` + patch** — G7.4B1 local accepted; G7.4B2 migration 0011, run UUID/ownership/heartbeat, REST/WS/SSE/AI/FE fences, account sync/horizon. Backend 1192, focused 70, FE 111; real PG/Uvicorn restart/concurrent/crash PASS. READY_FOR_REVIEW, nhả khóa; no push/deploy/import/CI change. [Report](PRODUCT_FINALIZATION_G7_4B2_REPORT.md).

- **04/12/2026, ChatGPT, mirror `58301c5` + patch** — G7.4A accepted, G7.4B1 partial identity checkpoint; migration 0010, credential auth/owned cars, isolated PG verification PASS. 1188 backend, 87 focused, 37 eval, 183 simulator, 109 FE. G7.4B2 pending; one-run-ever and non-public retained. [Report](PRODUCT_FINALIZATION_G7_4B1_REPORT.md). Nhả khóa; no push.

- **04/12/2026, ChatGPT, mirror `06bf22b` + patch** — G7.4A partial checkpoint, G7.3 accepted. Migration 0009, 13 operational tables run-scoped, server fence, shared DB chỉ test; product one-run-ever. [Report](PRODUCT_FINALIZATION_G7_4A_REPORT.md). Nhả khóa; no push.

- **04/12/2026, ChatGPT, mirror `3c89e8e` + patch** — G7.2 v3 `READY_FOR_REVIEW`, `HANDOFF_READY`, 4 lỗi v2 đóng, Luna adapter không an toàn được revert, actual PG matrix, provenance benchmark + Battle API, 16 matched runs, full verification và smoke. Nhả khóa, không push. [Report](PRODUCT_FINALIZATION_G7_2_REPORT.md).

- **04/12/2026, Codex, local `b05054f`** — R1–R4 đã kiểm trên PostgreSQL test 16.16 qua Docker Compose, Uvicorn smoke qua PostgreSQL riêng. `G7_1_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Đóng 24 lỗi local v1, giữ hash cấu hình, labels/thresholds và frozen evidence. Chờ Human review độc lập.

- **04/12/2026, ChatGPT, mirror `86d10ab`** — `G7_0_READY_FOR_REVIEW` · `HANDOFF_READY`. Human xác nhận snapshot và cung cấp prompt G7.0, independent G6-C.3 v2 acceptance, G6-C.4 deferred. Audit 14 bảng ORM, run scope/global constraints, curve identity, weekly tariff/auth/pinning, roadmap G7.1–G7.6; tạo [G7 Design](PRODUCT_FINALIZATION_G7_DESIGN.md) + [ADR-023 Proposed](../adr/ADR-023-postgresql-data-foundation.md), index/HANDOFF. Chỉ design; checker/path/scope self-verification PASS, full regression NOT_RUN, khoá nhả; chờ independent review và Human authorization.

- **03/12 22:48 +0700, Gemini, `bc1bae1`** — `G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`. Hoàn tất khắc phục mục tiêu **G6-C.3 v2 (R1–R4)** sau review `2bf614b`: R1 sửa `docs/README.md` line 51 (tách `RESEARCH-SC-16.pdf` thành tài liệu cục bộ/ngoài kho mã), R2 đồng bộ `docs/FEATURE_REGISTRY.md` §§0–7 (AI-1 G0–G4, AI-4/DecisionTrace, SQLite-only + 6 bảng đã xác minh, Interactive Showcase, rút Forecast stubs, giữ nguyên nhãn quyết định Human 25/11), R3 sửa lệnh `.simulator` venv & ghi chú AI log hook trong `README.md`, R4 dọn comment-only `docs/mockups/` ở 4 tệp frontend + khung lịch sử mở đầu `PRD.md`/`business-overview.md`/`SIMULATOR_INTEGRATION_CONTRACT.md`. Xác minh `check_docs.py --all` PASS trên cả cây cục bộ và strict clean projected tree (loại `275` tệp gitignored bằng `git check-ignore --no-index`, xác nhận vắng `RESEARCH-SC-16.pdf` & `eval/results/report.md`), `tests/test_check_docs.py` `5/5`, `git diff --check` PASS. Cập nhật [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) §12 và nhả khoá.

- **03/12 22:25 +0700, Gemini, `bc1bae1`** — `G6_C3_READY_FOR_REVIEW` · `HANDOFF_READY`. Hoàn tất G6-C.3 (C.3.1–C.3.5): hợp nhất `AGENTS.md` + adapter `CLAUDE.md`/`GEMINI.md` + `PROJECT_CONTEXT.md` + `HANDOFF_HISTORY_2026-12-03.md`; viết lại toàn bộ tài liệu sản phẩm hiện hành (`README.md`, `ARCHITECTURE.md`, `docs/architecture_diagram.md`, `PRD.md`, `FEATURE_REGISTRY.md`, `business-overview.md`, `config/frontend/eval/simulator` READMEs); thêm `ADR-021`/`ADR-022`, phân loại toàn bộ ADR, tạo `docs/README.md`, `eval/evidence/README.md`, `docs/DELIVERABLES.md`; chuyển `README_boilerplate.md` sang `docs/guide/templates/`, xoá `docs/mockups/` (60 tệp) và 4 prompt cũ (đều khôi phục được từ `bc1bae1`); mở rộng `scripts/check_docs.py` (25 docs + `DOCUMENTED_GENERATED_PATHS`, `5/5` tests), đạt **0 lỗi** trên cả cây cục bộ và clean projected tree, kích hoạt `python scripts/check_docs.py --all` trong CI. Lưu [`PRODUCT_FINALIZATION_G6C3_REPORT.md`](PRODUCT_FINALIZATION_G6C3_REPORT.md) và nhả khoá.
- **03/12 21:55 +0700, Gemini, `bc1bae1`** — `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY` (đã nghiệm thu độc lập tại mirror `3a3b3ab`).
- **Lịch sử đầy đủ trước 03/12 22:11:** xem [`HANDOFF_HISTORY_2026-12-03.md`](HANDOFF_HISTORY_2026-12-03.md).

---

## 9. Hotfix G7.4B2 — Mất quyền sở hữu run giữa hai lần kiểm tra

Human verifier ban đầu **FAIL** tại `test_lost_owner_never_serves_and_next_owner_marks_failure` với `1 failed, 136 passed, 1 warning in 48.55s`. Log ở `/tmp/chargepilot-g74b2-verify.fc0uurEL/terminal.log`. Ca GET có hook PostgreSQL tái hiện cùng `RuntimeError` tại lần kiểm tra cuối của `session_scope()` sau khi preflight, xác thực JWT và truy vấn tài khoản đã vào giao dịch. Log trước sửa ở `/tmp/chargepilot-g74b2-hotfix.P019/reproduction-before.log`.

PostgreSQL nhả advisory lock của kết nối claim sau khi kết nối bị terminate. Truy vấn fence trước commit vẫn kiểm tra PID giữ lock, run ID, owner fence và trạng thái dưới row lock. Kết quả trống từng sinh `RuntimeError` ngoài nhánh xử lý của middleware. Khi lỗi xác minh phát sinh trong lúc gửi SSE hoặc snapshot cuối, Starlette còn có thể báo lỗi vì response đã được đánh dấu bắt đầu ở tầng router. Ca tái hiện hai đường gửi này được ghi tại `/tmp/chargepilot-g74b2-hotfix.P019/focused-first-attempt.log`.

| Tệp | Thay đổi |
|---|---|
| `src/models/run.py` | Khai báo lỗi riêng cho mất quyền đã xác nhận, scope cũ và probe không khả dụng. Các kiểu vẫn kế thừa `RuntimeError`. |
| `src/db/session.py` | Dùng lỗi có kiểu cho kiểm tra ownership, giữ cả hai lần xác minh, SQL fence và rollback. Sau rollback, báo cho authority được capture cùng scope. |
| `src/services/repository.py` | Chuyển callback theo scope. Giữ đường claim chuyên dụng và phân biệt lỗi kết nối/pool của probe với mất quyền đã xác nhận. |
| `src/services/run_authority.py` | Chuyển trạng thái process-local sang failed dưới lock, đánh thức lifecycle qua event, giữ trạng thái terminal khi probe trả muộn và xác minh riêng snapshot hoàn tất. |
| `src/api/run_fence.py` | Trả structured 409/503 trước header với `X-Run-ID` và `Cache-Control: no-store`. Kiểm tra trước khi gửi response hoặc chunk, kết thúc stream đã mở và thu hồi task. Lỗi lập trình tiếp tục qua đường internal error. |
| `src/api/ws.py` | Ràng buộc scope cho xác thực JWT và revalidation. Đóng 4409 khi mất authority trong quá trình xác thực hoặc giao snapshot, giữ mã đóng của các lỗi xác thực/phân quyền. |
| `src/api/routes.py` | Chuyển lỗi ownership của chat SSE tới run fence, kèm cleanup sẵn có. |
| `tests/test_api/test_run_fence.py` | Thêm ca xác định cho GET/PUT, lỗi lập trình, SSE và ba điểm WebSocket. Bổ sung mất quyền trước khi gửi snapshot cuối vào ca horizon. Hàm test được Human báo lỗi giữ nguyên. |
| `docs/handoff/HANDOFF.md` | Ghi takeover, kết quả kiểm chứng, trạng thái Git và bàn giao. |

Ca PUT terminate claim sau khi `flush()` và trước xác minh cuối. Kết quả được đối chiếu bằng `SELECT` độc lập ngay sau phản hồi và đọc lại bằng API ở run B. Ca GET/PUT xác minh authority failed, Copilot shutdown, readiness 503, capability failed và simulator đứng yên dù đồng hồ giả đã tiến. Run B có scope mới và ghi run A failed với `interrupted_owner`. Request và context cũ bị từ chối trong khi run B vẫn active.

`src/main.py`, `src/services/runtime.py` và `src/services/control_loop.py` tiếp tục dùng chu trình shutdown, kiểm trạng thái trước bước simulator, ràng buộc giao dịch và kiểm quyền trước các bước chạy nền sẵn có. `AdminShutdown` trên kết nối claim đã chết vẫn được ghi log. Run kế tiếp giữ trách nhiệm đánh dấu run bị ngắt.

### Kiểm chứng

Các lượt chẩn đoán đầu để Pydantic đọc fallback `.env`. Pytest trong các lượt đó vẫn đặt `DATABASE_URL` thành URL của schema test trước khi import app. Kết quả bàn giao lấy từ lần chạy lại với `.env` được che bằng `/dev/null` trong mount namespace riêng. Docker Compose chỉ khởi động `postgres-test` qua `--env-file /dev/null`. Verifier xác nhận PostgreSQL 16.16, DB và role `chargepilot_test`, role không có quyền quản trị.

| Hạng mục | Kết quả | Log |
|---|---|---|
| Backend dependencies và PostgreSQL test | **PASS** | `/tmp/chargepilot-g74b2-hotfix.P019/isolated/dependencies.log`, `/tmp/chargepilot-g74b2-hotfix.P019/isolated/postgres-start.log` |
| Bộ tập trung, gồm tái hiện xác định và rollback | **PASS** · 78 pass, 1 warning, 38.41 s | `/tmp/chargepilot-g74b2-hotfix.P019/isolated/focused.log` |
| Ca gốc lặp độc lập | **PASS** · 10/10, mỗi lượt một tiến trình pytest và schema tạo mới | `/tmp/chargepilot-g74b2-hotfix.P019/isolated/repetitions.log`, `/tmp/chargepilot-g74b2-hotfix.P019/isolated/repeat-01.log` đến `repeat-10.log` cùng thư mục |
| Ruff lint, format, tài liệu và OpenAPI | **PASS** | `/tmp/chargepilot-g74b2-hotfix.P019/isolated/lint.log`, `format.log`, `docs.log`, `openapi.log` cùng thư mục |
| Verifier đầy đủ, bộ lifecycle/fence đầu tiên | **PASS** · 145 pass, 1 warning, 54.96 s | `/tmp/chargepilot-g74b2-verify.3JqAG0u3/run-scope.log` |
| Verifier đầy đủ | **PASS** · exit 0, backend 1200 pass, eval 37 pass, simulator 183 pass, F1 legacy/canonical offline + mock 55 ca mỗi lượt đạt ngưỡng, 16 benchmark PASS, frontend 111 pass trên 24 tệp, gen:api/lint/typecheck/build PASS, 18/18 trang, 0 schema test còn lại và checksum PASS | `/tmp/chargepilot-g74b2-verify.3JqAG0u3/terminal.log` |
| Trạng thái Git cuối và whitespace | **PASS** · index trống, `git diff --check` exit 0 | `/tmp/chargepilot-g74b2-hotfix.P019/isolated/final-git-status.txt`, `/tmp/chargepilot-g74b2-hotfix.P019/isolated/final-git-diff-check.log` |
| Independent review, Human acceptance, live LLM, public deploy và CI | **NOT_RUN** trong hotfix | Review và phê duyệt thuộc Human/Independent Reviewer. Eval dùng offline/mock. |

| Lượt | Kết quả | Thời gian |
|---|---|---:|
| 01 | PASS · 1 pass, 1 warning | 1.68 s |
| 02 | PASS · 1 pass, 1 warning | 1.70 s |
| 03 | PASS · 1 pass, 1 warning | 1.71 s |
| 04 | PASS · 1 pass, 1 warning | 1.66 s |
| 05 | PASS · 1 pass, 1 warning | 1.66 s |
| 06 | PASS · 1 pass, 1 warning | 1.65 s |
| 07 | PASS · 1 pass, 1 warning | 1.70 s |
| 08 | PASS · 1 pass, 1 warning | 1.67 s |
| 09 | PASS · 1 pass, 1 warning | 1.64 s |
| 10 | PASS · 1 pass, 1 warning | 1.63 s |

Verifier được chạy nguyên trạng. Dòng mô tả cũ ở cuối log về “identity checkpoint” thuộc script gốc. Kết quả dựa trên exit 0, marker PASS và các ca kiểm tra lifecycle chi tiết. Lần thử kiểm chứng cô lập đầu gặp lỗi nạp Docker Compose do mount `/dev` và lần sau gặp Ruff N818. Log lần thử ở `/tmp/chargepilot-g74b2-hotfix.P019/isolated-console-first-attempt.log` và `/tmp/chargepilot-g74b2-hotfix.P019/isolated-before-lint-rename/lint.log`. Bản cuối chạy lại đầy đủ sau khi khắc phục.

Giới hạn bằng chứng là PostgreSQL test cục bộ, giao thức qua ASGI test client và dữ liệu eval offline/mock. G7.4B2 chờ nghiệm thu độc lập.
