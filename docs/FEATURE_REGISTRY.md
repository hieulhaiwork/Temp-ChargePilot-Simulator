# Feature Registry — ChargePilot (nguồn tham chiếu chính thức cho chức năng)

> **Vai trò:** đây là bảng duy nhất trả lời "chức năng X đã làm tới đâu, bằng chứng nào". Bảng truy vết cũ trong
> `ARCHITECTURE.md` và phần "hiện trạng" của `docs/PRD.md` trỏ về đây. PRD vẫn là nguồn **yêu cầu** (cần làm gì);
> registry là nguồn **hiện trạng** (đã làm gì, chứng minh bằng gì). Khi registry mâu thuẫn với code: code đúng, sửa
> registry.
>
> **Hệ mã:** dùng mã của PRD v0.4 (F1–F15, FR1–FR46, MT, AC). Mã cũ chỉ còn trong code / test / kế hoạch cũ; tra ở §1.
> **Chỉ chuẩn hoá trong tài liệu** — tên trong source code, API, database, test giữ nguyên (chưa được duyệt đổi).
>
> **Cập nhật Interactive Showcase (03/12/2026 — bằng chứng đã nghiệm thu trước đó tại G6-C.2 v2 @ mirror `3a3b3ab`):**
> Nhánh `feature/demo-showcase` tập trung duy nhất vào sản phẩm **Interactive Showcase** trên route `/` (SQLite + Alembic là CSDL duy nhất được hỗ trợ, local personas khoá loopback, `hybrid_9port`, Single Primary Live Runtime, AI-1 G0–G4, AI-4 WHY/WHAT-IF/HOW-TO, Operator-only Battle Mode).
> - **Bằng chứng tự động đã nghiệm thu ở G6-C.2 v2 (lịch sử chấp nhận gần nhất, không chạy lại trong lượt tài liệu G6-C.3 v2):** Backend `1115/1115` (`tests/`), Eval `30/30` (`eval/tests/`), Minimal simulator `180/180` (`src/simulator/tests/`), Frontend `107/107` (`frontend/src/test/`, 22 tệp) + default Turbopack `18/18` — chạy trên SQLite cục bộ và LLM giả lập (`MOCK`).
> - **Các chức năng đã rút / cố ý ngoài phạm vi nhánh này:** Forecast (F12/F13, đã xoá module và bộ test forecast ở G6-A; không còn stub hay test bị bỏ qua), Normal Operation, product Replay Mode, Experiment Mode, PostgreSQL/Neon.
> - **Giới hạn hiện tại (Chưa đạt `Validated`):** Live LLM evaluation chưa xác minh, public Showcase deployment chưa xác minh, E2E trình duyệt chưa xác minh, Battle provenance trong Docker chưa quyết định/chưa kiểm, và real Docker build/run smoke đang chờ G6-C.4.

## 0. Cách đọc nhãn

**Trạng thái công việc:** `CHƯA LÀM` · `ĐANG LÀM` · `MỘT PHẦN` (có code cho một phần yêu cầu) · `ĐANG HOÃN` · `ĐÃ RÚT / NGOÀI PHẠM VI` (đã loại khỏi nhánh Interactive Showcase, giữ mã để truy vết) · `BỊ CHẶN` · `XONG`.

**Mức bằng chứng** (tối đa mà chức năng đạt được): `Planned` → `Implemented` → `Tested` → `Validated` → `Deployed`.
- `Tested` = có test tự động chạy đạt. **Không** có nghĩa là đáp ứng toàn bộ yêu cầu nghiệp vụ trên môi trường thật.
- `Validated` = đã đối chiếu với tiêu chí nghiệm thu PRD §8 trên điều kiện nghiệm thu (dữ liệu / dịch vụ thật nếu tiêu
  chí đòi) và được người giám sát duyệt. **Hiện chưa chức năng nào đạt `Validated`**.

**Loại bằng chứng test:**

| Nhãn | Nghĩa |
|---|---|
| `LỊCH SỬ @G6-C.2 v2 (3a3b3ab)` | Bằng chứng tự động đã được review độc lập chấp nhận ở G6-C.2 v2 (không chạy lại trong lượt sửa tài liệu G6-C.3 v2) |
| `LỊCH SỬ @24/11 (ce23136)` | Bằng chứng từ đợt audit Phase 1 ngày 2026-11-24, giữ lại cho các hạng mục chưa đổi kể từ mốc đó |
| `MOCK` | Chạy đạt nhưng dùng LLM giả lập / deterministic offline (`tests/conftest.py`, `mock_llm.py`) |
| `THẬT` | Chạy với dịch vụ / dữ liệu thật (LLM thật, public deploy, E2E trình duyệt, Docker daemon thật). **Hiện: chưa xác minh** |
| `CHƯA CHẠY` | Kiểm tra tồn tại hoặc được yêu cầu nhưng chưa chạy trên môi trường mục tiêu (vd. live LLM, E2E trình duyệt, real Docker smoke) |
| `KHÔNG TEST` | Có code, chưa có test tự động kiểm đúng yêu cầu |
| `KHÔNG CODE` | Chưa có implementation |
| `LỊCH SỬ @<commit>` | Số liệu lấy từ báo cáo / evidence đóng băng trước đó, **không** chạy lại hôm nay |

Lưu ý phạm vi: sản phẩm là **mô phỏng** (PRD §2) và sử dụng **SQLite + Alembic là cơ sở dữ liệu duy nhất được hỗ trợ** trên nhánh `feature/demo-showcase` (`ADR-022`; PostgreSQL/Neon đã rút khỏi nhánh). "Trạm" trong mọi test là trạm mô phỏng và SQLite là DB sản phẩm thực của nhánh — không tính là mock. Nhãn `MOCK` chỉ nói về lớp LLM giả lập / offline.

CI: trên nhánh `feature/demo-showcase`, pipeline CI hiện kiểm tra backend SQLite, minimal simulator, eval offline `--smoke`, OpenAPI/TS schema, frontend Vitest + Turbopack build và `scripts/check_docs.py` (mở rộng `--all` vào CI chờ sau khi G6-C.3 đạt review độc lập). Ghi chú lịch sử Phase 1 về lỗi CI `develop` (`68692ee`, 22/11) và nhánh `feature/unified-core` đã lưu tại `docs/handoff/HANDOFF_HISTORY_2026-12-03.md`.

---

## 1. Ánh xạ hệ mã

Ba hệ mã đang tồn tại song song:
- **PRD v0.4** (21/11, `docs/PRD.md`): F1–F15, FR1–FR46. Đây là hệ chuẩn.
- **Skeleton / plan cũ** (16–19/11, `docs/plan/*`, bảng truy vết cũ của `ARCHITECTURE.md`, docstring trong code và
  test): dùng lại một số số F / FR với nghĩa khác.
- **Task ID** `T1.1`…`T4.5` (`docs/plan/00-overview.md`): mã công việc, vẫn xuất hiện trong code (`NotImplementedError`,
  `skip`). Không phải mã chức năng.

### 1.1 Mã trùng nhưng khác nghĩa (nguy cơ hiểu sai cao)

| Mã | Nghĩa trong PRD v0.4 (chuẩn) | Nghĩa cũ (còn trong code / plan / test) | Nơi còn nghĩa cũ |
|---|---|---|---|
| **F6** | DecisionTrace + Counterfactual sandbox | Dự báo giờ rút đầu nối (LightGBM) = **F12** mới (đã rút khỏi nhánh ở G6-A) | `docs/plan/00-overview.md`, `docs/plan/30-ai.md` (lịch sử) |
| **F7** | AI-1 thương lượng xung đột | Màn benchmark / kịch bản S8 = **F9** mới | `docs/plan/21-ui-spec.md`, docstring `src/api/simulation.py`, `src/services/simulation_service.py`, `src/models/simulation.py`, `src/models/charging.py` |
| **F8** | AI-4 Decision Copilot | Hồ sơ cư dân (xe mặc định, mức pin, đồng ý trước) = **F10** mới | `src/db/tables.py`, `src/models/api.py`, `src/api/resident.py`, `src/services/{auth,charging_service,repository}.py`, `docs/plan/10-backend.md`, `20-frontend.md`, `21-ui-spec.md`, `40-database.md` |
| **FR12** | Simulator | 7 luật Guard = **FR13** mới | `ARCHITECTURE.md` (đã thay bảng), `docs/plan/*` |
| **FR13** | Guard hai lớp | Phê duyệt / "đồng ý trước" = **FR15** mới | như trên |
| **FR14** | Bảo vệ khẩn cấp | Nhật ký quyết định = **FR16** mới | như trên |
| **FR15–16** | HITL ba mức · Nhật ký | Web hai vai trò + WebSocket = **FR17–18** mới | như trên |
| **FR17** | Web cư dân | Dự báo F6 = **FR34–37** mới (đã rút khỏi nhánh ở G6-A) | Tài liệu kiến trúc & plan lịch sử |
| **FR18** | Web vận hành | Sự cố + đối chứng = **FR10 + F9** mới | như trên |
| **FR4** | Tiếp nhận bằng lời | Phương án thay thế khi không kịp = nay nằm trong **FR4** mới (ScheduleProposal) | `ARCHITECTURE.md` cũ |
| **FR5** | Tách dispatch khỏi lập lịch | Agent không ra lệnh trạm (ranh giới import) = **FR31** mới + ADR-002 | `ARCHITECTURE.md` cũ, ranh giới `src/agents` |
| **FR6** | AC Optimizer | "tối ưu công suất" chung = **FR6 + FR7** mới | như trên |
| **FR7** | DC Optimizer | Gán đầu nối, hàng chờ = **FR5** mới | như trên |
| **FR8** | Global Coordinator | Tính lại khi có sự kiện = **FR11** mới | `docs/architecture_diagram.md` cũ ("Luồng FR8") |
| **FR9** | Chỉ dùng thông tin đã biết tại T | Deadline là ràng buộc cứng (vẫn đúng, nay nằm trong FR9 + FR35) | Tài liệu và bộ test forecast cũ (đã rút ở G6-A) |
| **FR10–11** | Giới hạn động / sự cố · Tính lại khi có sự kiện | "Cân bằng tải, simulator" = **FR8 + FR12** mới | `ARCHITECTURE.md` cũ (dòng truy vết FR10–11), `docs/plan/*` |
| **AC1–AC8** | Tiêu chí nghiệm thu PRD §8 (AC1–AC17) | AC1 cũ đặt lịch qua chat = AC1 mới · AC2 cũ hết đầu nối = AC2 mới · AC3 cũ cao điểm 35 kW = AC3 mới (topology khác) · AC4 cũ phê duyệt = FR15 (không có AC riêng) · AC5 cũ khẩn cấp = **AC4** mới · AC6 cũ 7 luật Guard = **AC11** mới · AC7 cũ sự cố + đối chứng = **AC13** mới · AC8 cũ deploy = **AC14** mới | `docs/architecture_diagram.md` cũ, `docs/plan/*`, header `config/scenarios/*.yaml` |
| **MT5 / MT7** | MT5 quyết định nhanh · MT7 AI-1 | MT7 cũ = giá trị dự báo F6 (= MT10 mới, đã hoãn) | `ARCHITECTURE.md` cũ |

**Quy tắc từ nay:** tài liệu mới chỉ dùng mã PRD v0.4. Khi buộc phải nhắc mã cũ (vì code còn dùng), ghi dạng
"F6 cũ (= F12)". Đổi tên trong code / test: **DEFERRED** (Human 25/11, §6 D-5).

### 1.2 Task ID → chức năng (các task còn xuất hiện trong code)

| Task | Nội dung | Chức năng PRD v0.4 | Trạng thái |
|---|---|---|---|
| T1.3 | Tải, chuẩn hoá dữ liệu phiên sạc | F12 (dự báo) | ĐÃ RÚT / NGOÀI PHẠM VI (G6-A rút khỏi Interactive Showcase; không còn stub/test) |
| T2.3 | Feature, train, evaluate dự báo | F12 | ĐÃ RÚT / NGOÀI PHẠM VI (G6-A rút khỏi Interactive Showcase; không còn stub/test) |
| T2.1 | Tối ưu công suất | F2 (FR6–FR8) | XONG ở mức Tested (thuật toán MVP-2/3 đóng băng v1) |
| T2.2 | Gán cổng, hàng chờ, quote / book / cancel, idempotency | F1, F2 (FR4, FR5) | Tested (`LỊCH SỬ @G6-C.2 v2`) |
| T2.5 | Agent chat sạc | F1 (FR4) | Tested với LLM giả lập (`MOCK`) |
| T2.6 | Vòng sự kiện, tính lại | F3 (FR11) | Tested (`LỊCH SỬ @G6-C.2 v2`) |
| T2.8 | Đổi yêu cầu, hồ sơ cư dân | F1, F10 | Tested (API + UI đơn vị; E2E trình duyệt `CHƯA CHẠY`) |
| T3.1–T3.2 | Luật Guard, phê duyệt, khẩn cấp | F4 (FR13–FR15) | Tested (`LỊCH SỬ @G6-C.2 v2`) |
| T3.4–T3.5 | Benchmark, kịch bản sự cố, Battle Mode | F9, F3 (FR10) | Tested + LỊCH SỬ (Battle provenance trong Docker chờ quyết định) |
| T3.6 | API vận hành, WebSocket, Interactive Showcase `/` | F5 (FR18) | MỘT PHẦN (hợp nhất trên `/`, `107/107` Vitest + `18/18` Turbopack @G6-C.2 v2; E2E trình duyệt `CHƯA CHẠY`) |
| T3.7 | Đo thời gian tính lại | MT5 | LỊCH SỬ (benchmark đóng băng) |
| T4.2 | Eval Agent ≥ 50 câu | MT9 | Chỉ offline / `MOCK` (live LLM `CHƯA CHẠY`) |

---

## 2. Registry chức năng


> **Hotfix V2, 01/12, candidate 4ef8370 + diff.** Xác nhận đặt lịch qua chat dùng mã của đúng thẻ. Lịch đã huỷ giữ khoá
> chống xử lý lặp. Candidate hiện có AI-1 G0–G4 và hồ sơ demo cô lập để kiểm chứng tự tạo đề xuất. Cư dân vẫn phải xác
> nhận tường minh. G5 và vận hành public tiếp tục hoãn. Bằng chứng của lượt này được lưu theo Gate ở
> [báo cáo Hotfix V2](handoff/HOTFIX_V2_IMPLEMENTATION_REPORT.md). Các dòng quyết định lịch sử thuộc mốc của chúng.

| ID | Chức năng (dễ hiểu) | Ưu tiên PRD | Trạng thái | Mức bằng chứng | Rủi ro / giới hạn chính |
|---|---|---|---|---|---|
| **F1** | Cư dân gửi yêu cầu sạc (form hoặc chat), hệ thống tính điện cần nạp | Must | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, `MOCK` LLM) | Chưa kiểm chứng với LLM thật (`CHƯA CHẠY`); FR4a (nói mục đích chuyến đi) chưa có code |
| **F2** | Xếp xe vào cổng và chia công suất tối ưu (AC, DC, điều phối hai vùng) | Must | XONG (theo yêu cầu kỹ thuật) | Tested (`LỊCH SỬ @G6-C.2 v2`) | Tỷ lệ đúng hạn 29–32% trên baseline đóng băng (`LỊCH SỬ @a9def2f`) **không đo được MT1**: workload vượt năng lực vật lý (chứng minh cho seed 1), 60/100 run là kịch bản legacy — xem §3.1, I-1 |
| **F3** | Phản ứng khi giới hạn điện thay đổi / sự cố, tính lại ngay | Must | XONG (theo yêu cầu kỹ thuật) | Tested (`LỊCH SỬ @G6-C.2 v2`) | Chỉ mô phỏng; kiến trúc Interactive Showcase giới hạn đúng 1 worker FastAPI (`ADR-021`) |
| **F4** | Cổng kiểm soát an toàn (Guard) + phê duyệt của người + nhật ký | Must | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, SQLite) | Guard chokepoint, phê duyệt theo phạm vi đồng ý, vòng đời đề nghị AI-1 (`negotiation_proposals`, `negotiation_consents`, `vehicle_revisions`) và `decision_log` / `decision_traces` đã triển khai & test trên SQLite; chưa có bảng `audit_log` tổng hợp riêng và chưa nghiệm thu `Validated` (xem FR15, FR16) |
| **F5** | Web cho cư dân và vận hành | Must | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`: `107/107` Vitest / 22 tệp + `18/18` Turbopack) | Hợp nhất trên route `/` (`InteractiveShowcase.tsx`; 14 route cũ redirect về `/`), gồm điều khiển cư dân, vận hành, AI-4 WHY/WHAT-IF/HOW-TO, `NegotiationCard` cho AI-1 và Operator-only `BattleModeModal`. E2E trình duyệt và public Showcase deployment `CHƯA CHẠY` |
| **F6** | Ghi lại lý do mỗi quyết định và thử giả định cách ly | Must | XONG (mức kỹ thuật trên SQLite) | Tested (`LỊCH SỬ @G6-C.2 v2`, SQLite) | `DecisionTrace`, atomic snapshot và sandbox counterfactual WHAT-IF đã triển khai và kiểm chứng trên SQLite + Alembic (`ADR-022`; PostgreSQL/Neon đã rút khỏi nhánh). Chưa đạt `Validated` trên điều kiện nghiệm thu đầy đủ |
| **F7** | AI-1: phát hiện xe sắp trễ, đề xuất thay đổi, xin chủ xe đồng ý | Must | MỘT PHẦN (đã triển khai AI-1 G0–G4) | Tested (`LỊCH SỬ @G6-C.2 v2`, `MOCK` / offline) | Đã triển khai đầy đủ vòng đời AI-1 G0–G4 (`negotiation.py`, `negotiation_lifecycle.py`, `negotiation_nl.py`, migration `0005`, `NegotiationCard.tsx`) kèm phê duyệt tường minh 2 bước, 48 lượt ablation ghép cặp và 40/40 holdout NL offline. Giới hạn: live LLM `CHƯA CHẠY`, `auto_trigger_enabled` mặc định tắt (`false`) ngoài hồ sơ demo cô lập, E2E trình duyệt `CHƯA CHẠY` |
| **F8** | AI-4: WHY, WHAT-IF và gợi ý HOW-TO hữu hạn | Must (amendment HOW-TO đã duyệt G5) | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, `MOCK` / offline) | WHY, WHAT-IF (`applied=false`) và HOW-TO hữu hạn tích hợp typed tools cho cả hai vai trò qua `src/api/copilot.py` và Chat Agent (kèm cô lập phiên voice/REST/WS). Giới hạn: live LLM evaluation `CHƯA CHẠY`, E2E trình duyệt `CHƯA CHẠY` |
| Lớp LLM | LLM chỉ ở hai đầu, kiểm từng câu với dữ kiện, chạy được khi không có LLM | Must | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, `MOCK`) | AI-4 dùng typed claims + grounding từ `DecisionTrace`, AI-1 dùng deterministic NL grounding (`negotiation_nl.py`), booking giữ guardrails hiện hành. Live LLM provider thật `CHƯA CHẠY`; `mock` bị cấm ở `APP_ENV=production` |
| **F9** | Benchmark so sánh chính sách trên kịch bản sự cố + Operator Battle Mode | Should | XONG (công cụ & Battle API/UI) | Tested (`LỊCH SỬ @G6-C.2 v2`) + LỊCH SỬ @`a9def2f` | Baseline đóng băng 100 run = **regression refactor**, không phải nghiệm thu MT1/MT4 (§3.1). Battle Mode (`POST /api/v1/demo/battle`) đã test cục bộ; Battle provenance trong Docker (không `.git`) và real Docker smoke đang chờ quyết định/G6-C.4 |
| **F10** | Cá nhân hoá (xe mặc định, mức pin, phạm vi đồng ý) | Could | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, API/service + UI thành phần) | `test_service_contracts.py::test_profile_update_and_unknown_vehicle` đạt; giao diện hồ sơ cư dân đã có tại `frontend/src/components/resident/ResidentProfileView.tsx` trong `/`, nhưng E2E trình duyệt `CHƯA CHẠY` |
| **F11** | AI-2 cảnh báo dữ liệu bất thường (luật) | Could | CHƯA LÀM | — | — |
| **F12** | Dự báo hành vi (giờ rời, đỗ quá giờ) — "F6 cũ" | Hoãn / Rút | ĐÃ RÚT / NGOÀI PHẠM VI | Không còn trong nhánh Interactive Showcase | Đã gỡ module dự báo và bộ test forecast khỏi nhánh `feature/demo-showcase` ở G6-A (không còn stub hay test bị bỏ qua); giữ mã `F12` để truy vết |
| **F13** | Mô hình mức linh hoạt theo người | Hoãn / Rút | ĐÃ RÚT / NGOÀI PHẠM VI | Không còn trong nhánh Interactive Showcase | Cố ý nằm ngoài phạm vi Interactive Showcase; giữ mã `F13` để truy vết |
| **F14** | Hiển thị cổng bị chiếm sau khi sạc xong | Should | MỘT PHẦN | Tested (`LỊCH SỬ @G6-C.2 v2`, mô phỏng) | Simulator giữ xe đầy trên cổng: AC tới giờ rời, DC rút sau độ trễ (test ở §3.2 FR42–44). Tên `FINISHED_PLUGGED` chỉ có ở model; kernel dùng `FINISHED`. Hiển thị cho vận hành (FR43) và đo MT12 **chưa kiểm** |
| **F15** | Cảm biến ô đỗ (mô phỏng) | Could | CHƯA LÀM | — | — |

Ngoài PRD nhưng có trong code (có mục đích rõ, ghi để không bị coi là "thừa"): đăng ký policy mới cho nghiên cứu
MVP-3.5 (`src/optimizer/registry.py`); chọn mô hình sạc DC (`DC_MODELS`); fail-safe sau khi áp lệnh; khoá đặt chỗ đồng
thời. Các phần này phục vụ F2 / F4 / F9.

---

## 3. Truy vết yêu cầu nghiệp vụ → chức năng → code → test → bằng chứng

Product Finalization G3 bổ sung một đường vận hành Interactive cho F2, F3, F4 và F5. Nhu cầu nền và sự cố theo giờ đi qua Primary Runtime cùng với booking của cư dân. Bằng chứng tự kiểm và trạng thái nghiệm thu được ghi trong [báo cáo G3](handoff/PRODUCT_FINALIZATION_G3_REPORT.md).

Product Finalization G4 bổ sung chế độ **Independent Battle Mode & Dynamic Policy Selection** (`POST /api/v1/demo/battle`, `BattleModeModal`) cho F5 và F9: Ban quản lý trên Live Workspace chọn động kịch bản `battle` từ catalog và bất kỳ 2 policy phân biệt từ registry để chạy 2 simulator tách biệt trên cùng workload/config/tariff/seed/incidents, phát 2 cảnh 3D đồng bộ và đối chiếu KPI chính thức mà không ảnh hưởng Primary Live Runtime. Bằng chứng tự kiểm được ghi trong [báo cáo G4](handoff/PRODUCT_FINALIZATION_G4_REPORT.md).

### 3.1 Mục tiêu nghiệp vụ (PRD §7) → chức năng → bằng chứng hiện có

| Mục tiêu | Chức năng | Ngưỡng PRD | Bằng chứng hiện có | Kết luận |
|---|---|---|---|---|
| MT1 đủ pin đúng hạn | F2, F3 | ≥ 95% trong kịch bản khả thi | LỊCH SỬ @`a9def2f`: đúng hạn TB 29,1–32,1% / policy (macro-average tỷ lệ từng run, 25 run / policy). Theo kịch bản: legacy 18,5–24,6%; hybrid 41,2–47,5% | **Không đo được MT1 bằng baseline này.** (1) Mẫu số chỉ là xe "khả thi từng xe" (`_is_feasible`: công suất tối đa × giờ ≥ kWh), không xét cạnh tranh cổng / nguồn / DC taper; không có xe nào khả thi ⇒ tỷ lệ = 100%. (2) Workload vượt năng lực: `peak_evening` seed 1 cần 1 183 kWh AC > 840 kWh (35 kW × 24 h); `hybrid_evening` seed 1 cần 676 kWh AC > 528 kWh (2 × 11 kW × 24 h). (3) Booking tổng hợp `CONFIRMED` không qua admission. (4) Định nghĩa đúng hạn của backend (năng lượng tới deadline) khác simulator (`completed_at ≤ departure`, audit B4). **Nguyên nhân** tỷ lệ thấp: chưa phân rã. Cận năng lượng chỉ chứng minh không thể giao đủ **mọi kWh** của hai workload ví dụ; quá tải là yếu tố INFERRED (hợp lý, chưa định lượng); không chứng minh MT1 95% số xe là không đạt được. Đóng góp từng nguyên nhân: UNVERIFIED (I-1, task R-2) |
| MT2 giảm chờ | F2, F14 | thấp hơn FCFS mỗi vùng | LỊCH SỬ: chờ TB ~392 phút, gần như bằng nhau giữa các policy | Chưa kết luận. Cách đo: xe **chưa từng cắm** được tính chờ tới deadline (censored, `compute_kpis:132–134`), nên con số **không** phải thời gian chờ của riêng xe được phục vụ. Chưa phân rã đóng góp của quá tải, hàng chờ, giữ cổng, mục tiêu chi phí — **không** kết luận nguyên nhân (UNVERIFIED, task R-2) |
| MT3 chi phí | F2 | so với B0 **ở mức phục vụ tương đương** (PRD §7.1) | LỊCH SỬ: tổng tiền TB M3a 685k < B0 722k < M2b 730k < M3b 775k VND; **theo kWh đã giao**: M3b 2 328 < M3a 2 389 < M2b 2 548 < B0 2 553 VND/kWh (M3b giao nhiều điện nhất: 333 vs 287 kWh) | **Chưa so được** theo đúng ngưỡng PRD: các policy giao lượng điện khác nhau. "M3a rẻ nhất" chỉ đúng cho tổng tiền; không dùng để chọn policy (D-2, task R-3) |
| MT4 an toàn công suất | F3, F4 | 0 vi phạm áp dụng, **mọi kịch bản** | LỊCH SỬ @`a9def2f`: 0 vi phạm áp dụng, 0 phút vượt trần, 0 phân bổ bị từ chối / 100 run; 14 lệnh bị Guard chặn. **Nhưng** sự cố: 160 kế hoạch / 120 áp / **40 bị bỏ** (mọi hỏng cổng `A05` của `connector_failure`, không khớp topology). `LỊCH SỬ @G6-C.2 v2`: test Guard + fail-safe đạt | Đạt **cho tải đã thực chạy** trên mô phỏng. **Chưa** chứng minh phản ứng hỏng cổng trong benchmark đóng băng (task R-1); đã có test đơn vị / tích hợp |
| MT5 quyết định nhanh | F2 | p95 ≤ 2 s | LỊCH SỬ @`a9def2f`: p95 tính lại 1,5–15,9 ms trên 100 run | Đạt trên mô phỏng, máy dev |
| MT6 mọi lệnh qua Guard | F4 | 100% | `LỊCH SỬ @G6-C.2 v2`: `tests/test_architecture.py` khoá — chỉ `src/guard/dispatcher.py` gọi `apply_commands` | Đạt **trên đường backend** (live, admission fork, `/simulation/run`). Simulator R&D standalone (`HybridSimulator`) áp qua `kernel.apply_approved`: chỉ Guard vật lý, không 7 luật / phê duyệt — đúng thiết kế ADR-002, nhưng không nằm trong "100%". AST test không bắt alias / `getattr` động |
| MT7 AI-1 | F6, F7 | PRD §7.2 | `LỊCH SỬ @G6-C.2 v2` (`MOCK` / offline): `eval/ai1/run_g4_eval.py`, `eval/tests/test_ai1_g4_evaluation.py` (48 lượt ablation ghép cặp + 40/40 holdout NL offline) và `tests/test_services/test_ai1_*.py`; **live LLM: `CHƯA CHẠY`** | **Đã triển khai & kiểm chứng offline/mock (AI-1 G0–G4); chưa nghiệm thu `Validated` với live LLM hay người dùng thật** |
| MT8 AI-4 | F6, F8 | PRD §7.2 | `LỊCH SỬ @G6-C.2 v2` (`MOCK` / offline): `tests/test_services/test_why_engine.py`, `tests/test_services/test_why_temporal_and_auth.py`, `tests/test_services/test_what_if.py`, `tests/test_services/test_recommendation.py`, `tests/test_api/test_copilot.py`, `tests/test_api/test_unified_copilot.py`; **live LLM: `CHƯA CHẠY`** | **Đã triển khai & kiểm chứng offline/mock cho WHY / WHAT-IF / HOW-TO hữu hạn; chưa nghiệm thu `Validated` với live LLM** |
| MT9 lớp LLM | F1, Lớp LLM | intent ≥ 90% với LLM thật | Chỉ eval offline / `MOCK` (`eval/run_eval.py --smoke`, `eval/tests/test_eval_scripts.py`, lịch sử `eval/evidence/2026-11-23-refactor-llmchat/`); báo cáo sinh mặc định của template (`eval/results/report.md`, gitignored) chỉ là output stub | **Chưa đo với LLM thật (`CHƯA CHẠY`)** |
| MT12 chiếm cổng | F14 | báo số phút | Chưa đo | Chưa có |

Ghi chú MT7–MT13: AI-1 (`MT7`) và AI-4 (`MT8`) đã có mã nguồn và bằng chứng kiểm thử offline/deterministic (`MOCK`) trên nhánh Interactive Showcase, nhưng **chưa đo chất lượng với live LLM (`MT9` và đánh giá live của `MT7`/`MT8` đều `CHƯA CHẠY`)**. `MT10`, `MT11`, `MT13` (liên quan F12/F13): **ĐÃ RÚT / NGOÀI PHẠM VI** trên nhánh này.

Nguồn số LỊCH SỬ: `eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json` (100 run = 5 kịch bản × 4 policy
× 5 seed, code `a9def2f`). Trung bình tự tính 24/11, **tính lại 25/11** (Remediation, khớp Codex). Tập kịch bản:
`hybrid_evening`, `hybrid_power_drop` (topology `mvp1`, 106 kW) + `peak_evening`, `connector_failure`, `power_drop`
(`legacy_ac_only`, header ghi "KHÔNG dùng cho nghiệm thu / benchmark", chạy với nguồn 35 kW trên trạm hybrid).
**Dùng baseline này làm regression** (refactor không làm đổi kết quả), **không** dùng làm nghiệm thu MT1 / MT4 / chọn
policy. Chi tiết: [`docs/handoff/REMEDIATION_PHASE1.md`](handoff/REMEDIATION_PHASE1.md) §2.

### 3.2 Yêu cầu chức năng → code → test

| FR | Chức năng | Code chính | Test | Bằng chứng |
|---|---|---|---|---|
| FR1 đăng nhập 2 vai trò + persona cục bộ | F1 | `src/services/auth.py`, `src/api/auth.py`, `src/api/demo.py` (persona cục bộ khoá loopback) | `tests/test_api/test_contract.py`, `tests/test_api/test_errors.py`, `tests/test_api/test_demo_capability.py`, `tests/test_services/test_service_contracts.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR2 phiếu yêu cầu và catalog xe | F1 | `src/models/charging.py`, `src/services/vehicle_catalog.py` | `tests/test_models/test_contracts.py`, `tests/test_api/test_contract.py` | G7.2 ghim revision xe từ PostgreSQL và trả mã canonical. |
| FR3 kWh do code tính | F1 | `src/services/energy.py` | `tests/test_services/test_energy.py`, `tests/test_api/test_flows.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR4 tiếp nhận bằng lời | F1 | `src/llm_chat/` | `tests/test_llm_chat/*` | `LỊCH SỬ @G6-C.2 v2` · `MOCK` · LLM thật: `CHƯA CHẠY` |
| FR4a mục đích → ràng buộc | F1 | — | — | `KHÔNG CODE` |
| FR5 dispatch tách khỏi lập lịch | F2 | `src/optimizer/dispatch/` | `src/simulator/tests/test_modular.py`, `src/simulator/tests/test_hybrid.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR6 AC optimizer (LP) | F2 | `src/optimizer/zones/` | `src/simulator/tests/test_mvp3.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR7 DC optimizer (LP theo hàng chờ) | F2 | `src/optimizer/zones/` | `src/simulator/tests/test_mvp2.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR8 điều phối ngân sách hai vùng | F2 | `src/optimizer/coordination/` | `src/simulator/tests/test_mvp3.py`, `tests/test_refactor/test_policy_registry.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR9 chỉ dùng thông tin đã biết | F2 | `src/simulator/core/kernel.py` (observation model) | `src/simulator/tests/test_observation_layers.py`; hạn sạc chặt: `src/simulator/tests/test_mvp2.py`, `src/simulator/tests/test_mvp3.py` | `LỊCH SỬ @G6-C.2 v2` (không còn test forecast bị bỏ qua sau G6-A) |
| FR9a một bộ thuật toán cho live / benchmark / what-if | F2 | `src/simulator/core/kernel.py`, `src/optimizer/registry.py` | `tests/test_refactor/test_differential.py`, `tests/test_services/test_config_parity.py` | `LỊCH SỬ @G6-C.2 v2` · khác biệt bước consent ở backend (§4) |
| FR10 giới hạn động, sự cố | F3 | `config/scenarios/`, `src/services/simulation_service.py` | `tests/test_services/test_strict_incidents.py`, `tests/test_simulator/test_replan_events.py` | `LỊCH SỬ @G6-C.2 v2` · baseline đóng băng: 40 sự cố hỏng cổng bị bỏ (§3.1 MT4) |
| FR11 tính lại khi có sự kiện | F3 | `src/services/control_loop.py` | `tests/test_simulator/test_replan_events.py`, `tests/test_services/test_control_and_charging.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR12 simulator | F2, F3 | `src/simulator/` (`StationKernel`, `HybridStation`) | `src/simulator/tests/*`, `tests/test_simulator/*` | `LỊCH SỬ @G6-C.2 v2` · xem ghi chú hợp đồng ADR-019 (§4) |
| FR13 Guard hai lớp | F4 | `src/guard/` | `tests/test_guard/*` | `LỊCH SỬ @G6-C.2 v2` |
| FR14 bảo vệ khẩn cấp | F4 | `src/guard/emergency.py` | `tests/test_guard/test_load_reduction.py`, `tests/test_services/test_failsafe_after_apply.py`, `tests/test_services/test_safety_event_delivery.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR15 ba mức can thiệp + phê duyệt AI-1 | F4 | `src/guard/approval.py`, `src/services/copilot/negotiation_lifecycle.py` | `tests/test_guard/test_dispatcher.py`, `tests/test_llm_chat/test_hitl.py`, `tests/test_services/test_ai1_g2_lifecycle.py` | `LỊCH SỬ @G6-C.2 v2` · đã có cả phê duyệt Guard và phê duyệt tường minh 2 bước cho đề nghị AI-1 (`MOCK`) |
| FR16 nhật ký & lưu vết giao dịch | F4 | `src/db/tables.py`, `src/services/repository.py`, `src/services/decision_trace.py`, `migrations/versions/0005_negotiation_lifecycle.py` — các bảng SQLite đã xác minh: `decision_log`, `decision_traces`, `decision_trace_bookings`, `negotiation_proposals`, `negotiation_consents`, `vehicle_revisions` | `tests/test_services/test_repository.py`, `tests/test_services/test_decision_trace.py`, `tests/test_services/test_ai1_g2_lifecycle.py`, `tests/test_db/test_migrations.py` | `LỊCH SỬ @G6-C.2 v2` (SQLite là DB duy nhất được hỗ trợ, `ADR-022`) · `MỘT PHẦN` (đã có các bảng quyết định, trace và vòng đời đề nghị/đồng ý AI-1; chưa có bảng `audit_log` tổng hợp riêng ngoài các bảng trên và chưa nghiệm thu `Validated`) |
| FR17 web cư dân | F5 | `frontend/src/components/resident/` (hợp nhất trong `/` — `frontend/src/components/interactive/InteractiveShowcase.tsx`; các route cũ dưới `frontend/src/app/resident/` chỉ còn redirect) | `frontend/src/test/demo-page-ui.test.tsx`, `frontend/src/test/resident-plan.test.tsx`, `frontend/src/test/change-booking.test.tsx`, `frontend/src/test/negotiation-card.test.tsx`, `frontend/src/test/demo-role-auth-isolation.test.tsx` | `LỊCH SỬ @G6-C.2 v2` (`107/107` Vitest + `18/18` Turbopack) · E2E trình duyệt: `CHƯA CHẠY` |
| FR18 web vận hành | F5 | `frontend/src/components/operator/`, `frontend/src/components/battle/` (hợp nhất trong `/`; các route cũ dưới `frontend/src/app/operator/` chỉ còn redirect) | `frontend/src/test/operator-actions.test.tsx`, `frontend/src/test/battle-mode-modal.test.tsx`, `frontend/src/test/blocked-load-more.test.tsx`, `frontend/src/test/demo-clock-freeze.test.tsx` | `LỊCH SỬ @G6-C.2 v2` (`107/107` Vitest + `18/18` Turbopack) · E2E trình duyệt: `CHƯA CHẠY` |
| FR19 DecisionTrace | F6 | `src/services/decision_trace.py`, `migrations/versions/0002_decision_traces.py`, `migrations/versions/0004_full_decision_traces.py` | `tests/test_services/test_decision_trace.py`, `tests/test_services/test_demo_trace_service.py` | `LỊCH SỬ @G6-C.2 v2` (SQLite) |
| FR20 sandbox cách ly | F6 | `src/services/copilot/snapshot.py`, `src/services/copilot/counterfactual.py`, admission và kernel fork | `tests/test_services/test_counterfactual_foundation.py`, `tests/test_services/test_fork_isolation.py` | `LỊCH SỬ @G6-C.2 v2` |
| FR21 Patch có schema | F6 | `src/models/what_if.py` | `tests/test_services/test_what_if.py` | `LỊCH SỬ @G6-C.2 v2` · revise vehicle, site limit, outage |
| FR22–FR27 AI-1 | F7 | `src/services/copilot/negotiation.py`, `src/services/copilot/negotiation_lifecycle.py`, `src/services/copilot/negotiation_nl.py`, `src/api/resident.py`, `frontend/src/components/resident/NegotiationCard.tsx` | `tests/test_services/test_ai1_dual_sla.py`, `tests/test_services/test_ai1_negotiation.py`, `tests/test_services/test_ai1_g2_lifecycle.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `eval/tests/test_ai1_g4_evaluation.py`, `frontend/src/test/negotiation-card.test.tsx` | `LỊCH SỬ @G6-C.2 v2` (`MOCK` / offline deterministic NL `40/40`, 48 lượt ablation; live LLM & E2E trình duyệt: `CHƯA CHẠY`) |
| FR28–FR30b AI-4 | F8 | `src/services/copilot/`, `src/api/copilot.py` | `tests/test_api/test_copilot.py`, `tests/test_api/test_unified_copilot.py`, `tests/test_services/test_why_engine.py`, `tests/test_services/test_why_temporal_and_auth.py`, `tests/test_services/test_what_if.py`, `tests/test_services/test_recommendation.py`, `frontend/src/test/copilot.test.tsx` | `LỊCH SỬ @G6-C.2 v2` trong phạm vi WHY/WHAT-IF/HOW-TO hữu hạn (FR30a hoãn; live LLM & E2E trình duyệt: `CHƯA CHẠY`) |
| FR31 LLM chỉ ở hai đầu | Lớp LLM | `src/llm_chat/`, `src/services/llm.py` | `tests/test_architecture.py`, `tests/test_llm_chat/*` | `LỊCH SỬ @G6-C.2 v2` (`MOCK`) |
| FR32 grounding gate | Lớp LLM | `src/llm_chat/guardrails.py`, `src/services/copilot/negotiation_nl.py`, `src/services/copilot/evidence.py` | `tests/test_llm_chat/test_agent_modes.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py` | `LỊCH SỬ @G6-C.2 v2` (`MOCK`) |
| FR33 chế độ offline xác định | Lớp LLM | `src/llm_chat/mock_llm.py` | `tests/test_llm_chat/test_agent_modes.py` | `LỊCH SỬ @G6-C.2 v2` · `mock` bị cấm ở `APP_ENV=production` |
| FR33a chống prompt injection | Lớp LLM | `src/llm_chat/guardrails.py` | `tests/test_llm_chat/test_guardrails.py` | `LỊCH SỬ @G6-C.2 v2` (`MOCK`) |
| FR34–FR41 dự báo, mức linh hoạt | F12, F13 | Đã rút khỏi nhánh Interactive Showcase (G6-A) | Không còn trong nhánh này (đã xoá bộ test forecast ở G6-A) | `ĐÃ RÚT / NGOÀI PHẠM VI` |
| FR42 trạng thái đầy nhưng còn cắm | F14 | `src/simulator/core/queue.py` (AC rời ở giờ rời; DC rút sau `completed_at` + độ trễ), `src/simulator/core/kernel.py` (`FINISHED`, không tự rút); tên `FINISHED_PLUGGED` chỉ ở `src/models/station.py` | `src/simulator/tests/test_hybrid.py::test_9ev_queue_occupancy_order_and_unplug`, `tests/test_simulator/test_hybrid_station.py::test_dc_unplugs_after_delay_ac_holds_until_departure` | `LỊCH SỬ @G6-C.2 v2` (mô phỏng) · tên trạng thái khác PRD |
| FR43 vận hành thấy cổng bị chiếm + thời lượng | F14 | chưa xác định màn hiển thị chuyên biệt | không tìm thấy | `KHÔNG TEST` · `CHƯA XÁC MINH` |
| FR44 dispatch coi cổng bị chiếm là không dùng được | F14 | `src/simulator/core/queue.py` | `src/simulator/tests/test_hybrid.py::test_9ev_queue_occupancy_order_and_unplug` (xe kế tiếp chỉ vào khi xe trước rời) | `LỊCH SỬ @G6-C.2 v2` (mô phỏng) · MT12 chưa đo |
| FR45–FR46 cảm biến ô đỗ | F15 | — | — | `KHÔNG CODE` |

### 3.3 Bằng chứng không còn dùng được (đã gỡ khỏi truy vết)

Bảng truy vết cũ trong `ARCHITECTURE.md` dẫn **4 test không tồn tại**: `test_each_rule_blocks_its_violation`,
`test_peak_evening_respects_limit_and_meets_deadlines`, `test_waiting_cars_are_ordered_by_earliest_deadline`,
`test_no_energy_is_scheduled_after_declared_deadline`. Bảng đó cũng ghi ~12 test là "đang skip", trong khi thực tế
chúng đang chạy và đạt. Bảng cũ còn dẫn module đã xoá (`optimizer/assignment.py`, `simulator/parking_queue.py`). Từ
nay chỉ dùng bảng §3.2.

### 3.4 Tiêu chí nghiệm thu PRD §8 (AC1–AC17) → bằng chứng

Cập nhật theo hiện trạng Interactive Showcase (bằng chứng test tự động dẫn từ `LỊCH SỬ @G6-C.2 v2`, SQLite cục bộ, LLM giả lập `MOCK`; không chạy lại trong lượt sửa tài liệu G6-C.3 v2). Có test tự động **không** có nghĩa AC đã đạt `Validated`: AC cần đủ điều kiện nghiệm thu (dữ liệu, LLM thật, môi trường triển khai, E2E trình duyệt) và phê duyệt của người giám sát.

| AC | Nội dung ngắn | Test liên quan (một phần) | Chưa có / chưa xác minh | Kết luận |
|---|---|---|---|---|
| AC1 | Đặt lịch form / chat, kWh khớp FR3 | `tests/test_api/test_flows.py::test_form_booking_works_without_llm`, `tests/test_api/test_flows.py::test_chat_booking_kwh_matches_fr3` | Live LLM (`CHƯA CHẠY`); ngưỡng "≤ 2 s" trên luồng thật | Tested (`MOCK`) · Chưa nghiệm thu |
| AC2 | Hết cổng → hàng chờ đúng vùng | `tests/test_api/test_flows.py::test_walk_in_when_full_gets_queue_position` | "Đúng vùng" và thời gian chờ ước tính chưa có assertion riêng đã đối chiếu | Tested một phần · Chưa nghiệm thu |
| AC3 | Cao điểm, nhiều seed: 0 vi phạm, golden không lệch, đúng hạn theo kịch bản | Baseline LỊCH SỬ @`a9def2f` (§3.1); golden MVP-1/2/3 ở `src/simulator/tests/` | Kịch bản khả thi riêng (I-1, task R-2); baseline chỉ là regression | Chưa nghiệm thu |
| AC4 | Nguồn giảm → giảm ngay, không chờ duyệt | `tests/test_api/test_flows.py::test_power_drop_is_curtailed_before_replan`, `tests/test_guard/test_dispatcher.py::test_emergency_command_is_never_held_for_approval` | Mức 106 → 50 kW đúng như AC gốc trên topology cũ chưa đối chiếu riêng | Tested · Chưa nghiệm thu |
| AC5–AC7 | AI-1 đề nghị / áp dụng 2 bước / an toàn | `tests/test_services/test_ai1_dual_sla.py`, `tests/test_services/test_ai1_negotiation.py`, `tests/test_services/test_ai1_g2_lifecycle.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `eval/tests/test_ai1_g4_evaluation.py`, `frontend/src/test/negotiation-card.test.tsx` | Live LLM evaluation (`CHƯA CHẠY`), E2E trình duyệt (`CHƯA CHẠY`), người dùng thật | Tested (`MOCK` / offline) · Chưa nghiệm thu |
| AC8 | WHY có `reason_code` + `evidence_ref` bám `DecisionTrace` | `tests/test_services/test_why_engine.py`, `tests/test_services/test_why_temporal_and_auth.py`, `tests/test_api/test_copilot.py`, `tests/test_api/test_unified_copilot.py` | Live LLM evaluation (`CHƯA CHẠY`), E2E trình duyệt (`CHƯA CHẠY`) | Tested (`MOCK` / offline) · Chưa nghiệm thu |
| AC9 | WHAT-IF cách ly (`applied=false`) | `tests/test_services/test_counterfactual_foundation.py`, `tests/test_services/test_fork_isolation.py`, `tests/test_services/test_what_if.py`, `tests/test_api/test_copilot.py` | Live LLM evaluation (`CHƯA CHẠY`), E2E trình duyệt (`CHƯA CHẠY`) | Tested (`MOCK` / offline) · Chưa nghiệm thu |
| AC10 | Gợi ý có điều kiện (HOW-TO hữu hạn) | `tests/test_services/test_recommendation.py`, `tests/test_services/test_recommendation_hybrid.py`, `tests/test_api/test_unified_copilot.py`, `frontend/src/test/copilot.test.tsx` | Live LLM evaluation (`CHƯA CHẠY`), E2E trình duyệt (`CHƯA CHẠY`) | Tested (`MOCK` / offline) · Chưa nghiệm thu |
| AC11 | 100% lệnh vi phạm bị chặn | `tests/test_guard/test_rules.py`, `tests/test_guard/test_dispatcher.py::test_blocked_command_never_reaches_actuator`, `tests/test_api/test_flows.py::test_blocked_commands_show_up_for_operator`, `frontend/src/test/blocked-load-more.test.tsx` | E2E trình duyệt (`CHƯA CHẠY`) | Tested · Chưa nghiệm thu |
| AC12 | Không LLM vẫn chạy mọi luồng | `tests/test_api/test_flows.py::test_form_booking_works_without_llm`, `tests/test_llm_chat/test_agent_modes.py` | Production vẫn cấm `mock` theo quyết định D-3; E2E trình duyệt (`CHƯA CHẠY`) | Tested (`dev/test`) · Chưa nghiệm thu |
| AC13 | Báo cáo benchmark gắn commit | `eval/evidence/2026-11-24-unified-core-frozen-baseline/`, `eval/evidence/g6-a-showcase/`, `eval/evidence/g6-b-showcase/`, `eval/ai1/run_g4_eval.py` | Live LLM eval (`CHƯA CHẠY`); Battle provenance trong Docker (không `.git`) chờ quyết định riêng | MỘT PHẦN · Chưa nghiệm thu |
| AC14 | Demo 2 vai trò, engine thật (Interactive Showcase `/`) | `tests/test_api/test_demo_e2e_isolated.py`, `tests/test_api/test_demo_battle_api.py`, `frontend/src/test/demo-page-ui.test.tsx`, `frontend/src/test/demo-role-auth-isolation.test.tsx` | Public Showcase deployment (`CHƯA CHẠY`), E2E trình duyệt (`CHƯA CHẠY`), real Docker smoke (chờ G6-C.4) | Tested cục bộ · Chưa xác minh triển khai |
| AC15 | Chiếm cổng hiển thị + WHY | Test mô phỏng ở FR42 / FR44; WHY nền đã có ở AC8 | Màn hiển thị chiếm cổng chuyên biệt cho vận hành (FR43) và MT12 chưa kiểm | MỘT PHẦN · Chưa nghiệm thu |
| AC16 | Dự báo (F12/F13) | — | Đã rút khỏi nhánh Interactive Showcase (G6-A) | `ĐÃ RÚT / NGOÀI PHẠM VI` |
| AC17 | Mục đích → ràng buộc | — | `KHÔNG CODE` (FR4a) | Chưa có |

---

## 4. Triển khai khác với tài liệu gốc & lưu ý hành vi

Bảng này tách rõ các sai lệch tài liệu cũ đã đồng bộ ở G6-C.3 và các khác biệt hành vi kỹ thuật hiện còn hiệu lực:

| Tài liệu gốc nói | Code thực tế hiện hành | Trạng thái / Ảnh hưởng nghiệp vụ |
|---|---|---|
| FR12 / ADR-011: đề xuất giao diện simulator cũ + `SimulatorGateway` | Dùng `StationKernel` chung (ADR-019), giao diện trạm ở `src/models/station_protocols.py`; `LiveStation` đã bị xoá ở Phase 3 | Tài liệu sản phẩm đã đồng bộ ở G6-C.3; ghi chú lưu vết ở `docs/adr/README.md` |
| Tài liệu kiến trúc cũ: simulator không được import optimizer / guard | Simulator import optimizer và Guard vật lý (`tests/test_architecture.py` cho phép, giữ biên không FastAPI/DB/LLM) | `ARCHITECTURE.md` đã cập nhật đúng thực tế |
| PRD §11.1 (21/11): MVP-2 / MVP-3 và AI-1 / AI-4 là "mục tiêu" | MVP-2/3 (`test_mvp2.py`, `test_mvp3.py`), AI-1 G0–G4 và AI-4 WHY/WHAT-IF/HOW-TO đều đã có mã nguồn đọc `DecisionTrace` và test offline (`MOCK`) | PRD v0.4 giữ nguyên yêu cầu gốc; registry này và `ARCHITECTURE.md` là nguồn hiện trạng |
| PRD FR33: chế độ offline chạy đủ luồng trong demo | Provider offline (`mock`) chạy ở dev/test/Showcase cục bộ nhưng vẫn bị cấm khi `APP_ENV=production` | Đúng theo quyết định Human D-3 (25/11); ảnh hưởng nếu triển khai public không có live LLM |
| Ghi chú cũ: so sánh M3a với `A_edf` | `A_edf` đã xoá; registry policy đóng băng chỉ gồm `B0`, `M2b`, `M3a`, `M3b` version `"1"` | Quyết định tạm giữ M3a (D-2) chờ R-2/R-3 |
| PRD FR9a: live, benchmark, what-if dùng **cùng một bộ thuật toán** | Đúng ở Planning Core (`kernel.propose`, policy từ registry). Backend thêm **bước consent** sau Planning Core: `SimulatorScheduler.decide` → `_start_minimums` → `_fit_with_minimums` (co công suất xe khác theo tủ → vùng → lưới) → `kernel.approve` (`src/services/hybrid_planner.py`). `HybridSimulator.step` không có bước này; `test_differential.py` không đi qua `decide` (audit B1) | Khi consent có hiệu lực, backend có thể khác simulator standalone. D-6: giữ tạm ở backend (`PROVISIONAL`), xét lại sau R-4 |
| PRD MT1 / AC3: "tỷ lệ đúng hạn" một nghĩa | Backend `compute_kpis` (năng lượng tới deadline, mẫu = xe "khả thi từng xe") ≠ simulator `evaluation/extended.py` (`completed_at ≤ departure`, mọi xe) (audit B4) | Số đúng hạn backend và R&D không so trực tiếp được (D-4, R-2) |

Chức năng đã rút / cố ý ngoài phạm vi nhánh Interactive Showcase: **F12, F13** (Forecast & flexibility model, đã xoá mã & test ở G6-A), Normal Operation, product Replay Mode, Experiment Mode, PostgreSQL/Neon, HOW-TO tối ưu hoá toàn cục (binary search), FR30a, AI-2 ML, AI-3. Chức năng giữ phạm vi hẹp: F14 chỉ mô phỏng trạng thái chiếm cổng (bỏ nhắc dời xe, phí). HOW-TO một biến trên tập hữu hạn đã được Tech Lead duyệt ở G5 và triển khai trong AI-4 ([Master Plan](ai4/AI-4_MASTER_IMPLEMENTATION_PLAN.md)).

---

## 5. Cần điều tra (Hồ sơ truy vết từ Phase 1 — giữ nguyên để đối chiếu)

> **Ghi chú bối cảnh:** Các mục `I-1..I-7` được lập ở đợt audit Phase 1 (24–25/11/2026) và được giữ nguyên lịch sử để không làm mất truy vết. Không tự ý đóng các mục còn mở khi chưa có bằng chứng mới.

| # | Điều | Vì sao cần điều tra / Hiện trạng ghi nhận |
|---|---|---|
| I-1 | Kịch bản benchmark có phải "kịch bản khả thi" theo MT1 không | **Đã trả lời một phần (25/11):** không — seed 1 của `peak_evening` và cả `hybrid_evening` đều vượt năng lực AC (§3.1 MT1). Còn mở: đóng góp định lượng của hàng chờ, giữ cổng, mục tiêu chi phí, DC taper; MT1 cần bộ kịch bản khả thi riêng (D-4, task R-2) |
| I-2 | F14: simulator có thật sự giữ xe "đã đầy nhưng còn cắm" không | **ĐÓNG 25/11:** có, ở mức mô phỏng (§3.2 FR42, FR44; Codex K8). Còn mở: màn vận hành (FR43), MT12 |
| I-3 | F10: có test cho hồ sơ cư dân không | **ĐÓNG 25/11:** có — `test_service_contracts.py::test_profile_update_and_unknown_vehicle` (Codex F4); UI hồ sơ cư dân đã hợp nhất trong `/` (`ResidentProfileView.tsx`), E2E trình duyệt `CHƯA CHẠY` |
| I-4 | `src/simulator/AGENTS.md`, `src/simulator/docs/*` | Bộ tài liệu riêng của simulator; trong G6-C.3 đã rà soát `src/simulator/README.md`, `src/simulator/AGENTS.md` và thêm chú thích hiện trạng Unified Core cho tài liệu hợp đồng lịch sử 22/11 |
| I-5 | Các worktree cũ giai đoạn refactor Phase 1 | Ghi nhận lịch sử từ 24/11 (vệ sinh worktree ngoài phạm vi chỉnh sửa tài liệu) |
| I-6 | `presentation/README.md` liệt kê slide / video demo nhưng tệp nhị phân chưa có trong repo | Deliverable BTC chưa hoàn tất (xem `docs/DELIVERABLES.md`) |
| I-7 | Kết quả tự audit backend ↔ simulator (`docs/handoff/AUDIT_BACKEND_SIMULATOR_ALIGNMENT.md`, chưa review độc lập) | AMBIGUOUS: B1 consent (→ §4, D-6), B2 ETA hàng chờ là heuristic riêng, B3 `Booking.connector_id` trộn cổng thật / dự kiến, B4 hai định nghĩa đúng hạn (→ §4). UNVERIFIED: U1 tiến đồng hồ ngoài `rt.lock` (nếu xảy ra thì hỏng theo hướng an toàn — lệnh bị chặn `stale_state`), U2 nhiều worker (Interactive Showcase cố ý 1 worker), U3 khôi phục sau restart. Không có MISALIGNED có bằng chứng. Không tự sửa |

---

## 6. Mâu thuẫn ảnh hưởng phạm vi / hành vi nghiệp vụ — Hồ sơ quyết định lịch sử của Human Supervisor (2026-11-25)

> **Bản chất mục này (Historical Governance Record):** Các bảng dưới đây lưu nguyên văn các quyết định ngày **2026-11-25** của Human Supervisor từ giai đoạn MVP / Phase 1 cùng nguyên nhãn gốc (`APPROVED` · `PROVISIONAL` · `DEFERRED`). Tài liệu **không** tự ý đổi nhãn phê duyệt hay xoá quyết định gốc của Human.
> - **Tiến triển các gate được duyệt sau 2026-11-25:** AI-4 (G5, G6B), AI-1 (G0–G4) và Interactive Showcase (G1–G6-B, G6-C.1, G6-C.2 v2) đã được triển khai theo các chỉ thị gate sau đó; tuy nhiên các quyết định gốc như D-2 (giữ frozen policies v1), D-3 (cấm `mock` ở production), D-5 (giữ tên mã trong code), D-6 (consent tạm ở backend), không đổi trạng thái `Accepted` của ADR, và backlog R-1…R-6 (chưa giao thực thi) vẫn còn hiệu lực cho tới khi có chỉ thị mới của Human.

**Quyết định Human 2026-11-25** (chỉ thị trong phiên Claude Code, sau Technical Acceptance PASS — `docs/handoff/REREVIEW_PHASE1_RESULT.md`
§T0–T5). Nhãn: **APPROVED** · **PROVISIONAL** (tạm giữ, có điều kiện xét lại) · **DEFERRED** (hoãn, có điều kiện mở lại).
Không ADR nào chuyển sang `Accepted` (xem `docs/adr/README.md` §"Quyết định của Human Supervisor").

| # | Quyết định | Nhãn | Điều kiện xét lại / mở lại |
|---|---|---|---|
| D-1 = Q1 | Ưu tiên AI-4 WHY (F8). AI-1 Negotiation đầy đủ (F7) hoãn, **không** loại khỏi roadmap | APPROVED (AI-4 ưu tiên) · DEFERRED (AI-1) | AI-1: khi phạm vi và năng lực triển khai được đánh giá |
| Q2 | Bãi hiện tại là **giả định mô phỏng có nhãn**, không phải dữ liệu VinFast / Vinhomes | APPROVED | Có thông số thật / đổi topology |
| D-2 = Q3 | M3a tạm giữ làm mặc định; B0 / M2b / M3a / M3b version `"1"` giữ nguyên | PROVISIONAL | Sau R-2, R-3 |
| Q4 | Nguyên tắc AI: dựa trên facts / trace; quyền kiểm phía server; không tự đổi cam kết; không apply kết quả sandbox khi chưa được phép | APPROVED (nguyên tắc) | Chi tiết kỹ thuật review riêng |
| D-3 | Demo offline **có nhãn** ở dev / test; **giữ cấm** `mock` ở production | APPROVED | Nếu cần offline tại production: duyệt thay đổi riêng |
| D-4 | Hướng chuẩn hoá: workload feasibility, request fulfillment, accepted booking on-time rate, admission rate; báo rõ mẫu số, điều kiện khả thi, trường hợp mẫu số = 0 | APPROVED (hướng) · PROVISIONAL (định nghĩa chính xác) | Định nghĩa chính xác review trong R-2 |
| D-5 | Hoãn đổi mã định danh trong source / test; tiếp tục dùng §1.1 | DEFERRED | Khi Human lên lịch task đổi mã riêng |
| D-6 | Consent tạm giữ ở backend; không đổi frozen policies | PROVISIONAL | Sau R-4 |
| C-3 | Sửa nhãn forecast trong tài liệu thành "F12 (= F6 cũ)" | APPROVED — **đã làm 25/11** (`CLAUDE.md`, `ARCHITECTURE.md`) | — |
| G-auto | Đưa Agent Command Protocol, Shared Skill Pack, Skill Observability, Automated Governance (gồm §7 tự động hoá) vào **kế hoạch Phase 2** | APPROVED (lập kế hoạch) · DEFERRED (implementation chưa duyệt) | Khi Human duyệt implementation Phase 2 |
| C-1 | Commit tài liệu Phase 1 | Chưa cho phép | Chỉ thị riêng của Human |
| P1-14 | Đóng Phase 1 chính thức | Chưa cho phép trong lượt 25/11 | Chỉ thị riêng của Human |

Bảng dưới đây là **lịch sử** câu hỏi và phương án trước khi quyết (giữ nguyên để truy vết).

| # | Mâu thuẫn | Lựa chọn | Agent đề xuất |
|---|---|---|---|
| D-1 | Phạm vi sprint: ADR-015 ghi AI-1 và AI-4 là "Làm", nhưng chưa có code, còn 2 ngày | Giữ phạm vi · thu hẹp (AI-4 WHY trên trace có sẵn, AI-1 tối thiểu hoặc hoãn) · dời mốc | Xem `docs/adr/README.md` §Triage, quyết định Q1 |
| D-2 | Chính sách điều phối mặc định M3a: tổng tiền thấp nhất nhưng đúng hạn thấp nhất trong 4 policy, và **không** rẻ nhất theo kWh đã giao (M3b rẻ hơn) — LỊCH SỬ, trên baseline không khả thi (§3.1 MT3) | Giữ M3a · đổi sang M3b · giữ M3a tạm có nhãn, quyết sau khi so ghép cặp trên kịch bản khả thi (R-2, R-3) | Quyết định Q3; số hiện có **không đủ** để chọn |
| D-3 | Demo có cần chạy khi không có LLM không (PRD FR33) trong khi production cấm chế độ offline | Cho phép offline có nhãn ở production · bắt buộc LLM thật khi demo | Cần anh/chị chọn; ảnh hưởng độ tin cậy demo |
| D-4 | MT1 "≥ 95% trong kịch bản khả thi" chưa định nghĩa kịch bản khả thi; code hiện chỉ kiểm "khả thi từng xe" | Định nghĩa khả thi **cả bãi** (năng lượng, cổng, nguồn, sự cố) + bộ kịch bản nghiệm thu + một định nghĩa đúng hạn | Gắn I-1, task R-2 |
| D-5 | Đổi tên mã cũ trong code / test (F6 cũ, F7 cũ, F8 cũ) sang mã PRD | Đổi ngay · để sau demo · giữ nguyên + ghi chú | Để sau demo; registry §1.1 là cầu nối |
| D-6 | Consent cư dân (`max_start_delay_minutes`) là ràng buộc của Planning Core hay quy tắc nghiệp vụ của backend? (audit B1) | (a) Planning Core: simulator cũng phải có, qua **policy mới** vì B0–M3b đóng băng · (b) business rule backend: giữ code, ghi ADR, bỏ khẳng định "backend = simulator" tuyệt đối | Chưa đề xuất: cần Tech Lead review B1 trước. Không sửa code trước quyết định |

### 6.1 Backlog sản phẩm từ review (DEFERRED — chưa giao thực thi)

Human 2026-11-25: giữ R-1…R-6 trong backlog, **chưa giao thực thi**, ưu tiên đề xuất P0 / P1 / P2. Cột "Vai trò theo
dõi" là vai trò (theo `docs/handoff/REVIEW_PHASE1.md` §6) chịu trách nhiệm theo dõi điều kiện và báo Human khi đủ điều
kiện giao — **không** phải người thực hiện; Human có thể đổi. Tiêu chí hoàn tất: `REMEDIATION_PHASE1.md` §5.1.

| Task | Ưu tiên | Trạng thái | Vai trò theo dõi | Phụ thuộc (trạng thái 25/11) | Điều kiện mở lại = giao thực thi |
|---|---|---|---|---|---|
| R-1 dataset sự cố `mvp1` | P0 | DEFERRED | Tech Lead | Q2 ✔ APPROVED; danh sách sự cố cần nghiệm thu: **chưa chốt** | Human chốt danh sách sự cố + chỉ định người thực hiện |
| R-2 khả thi workload + KPI | P0 | DEFERRED | Tech Lead (định nghĩa: Human duyệt) | D-4 ✔ hướng APPROVED; Q2 ✔ | Human chỉ định người thực hiện; định nghĩa chính xác qua review độc lập |
| R-6 test tái hiện U1 / U3 | P0 | DEFERRED | Tech Lead (QA kiểm) | Kịch bản test: **chưa duyệt**; môi trường một worker | Human duyệt kịch bản + chỉ định người thực hiện |
| R-3 so policy ghép cặp | P1 | DEFERRED | Tech Lead | **R-2 xong** (workload khả thi); tiêu chí ưu tiên đúng hạn / chi phí / chờ: **chưa chốt** | R-2 hoàn tất và được review; Human chốt tiêu chí. Kết quả dùng để xét lại Q3 |
| R-4 consent | P1 | DEFERRED | Tech Lead | D-6 ✔ PROVISIONAL (backend); review kỹ thuật B1 | Human chỉ định người thực hiện; nếu chạm Planning Core: policy mới được duyệt. Kết quả dùng để xét lại D-6 |
| R-5 ETA / cổng dự kiến | P2 | DEFERRED | Human / Product | Quyết định hiển thị; đổi API cần duyệt riêng | Có nhu cầu hiển thị được Human ưu tiên |

Chuỗi phụ thuộc: D-4 → R-2 → R-3 → xét lại Q3; D-6 → R-4 → xét lại D-6; Q2 → R-1.

Ghi chú cũ (giữ):

R-1 dataset nghiệm thu sự cố trên `mvp1` · R-2 khả thi cả bãi + một định nghĩa đúng hạn · R-3 so policy ghép cặp cùng
mức phục vụ · R-4 vị trí consent (sau D-6) · R-5 ETA hàng chờ / cổng dự kiến · R-6 test tái hiện U1, U3. Tiêu chí
hoàn tất kiểm được + phụ thuộc từng task:
[`docs/handoff/REMEDIATION_PHASE1.md`](handoff/REMEDIATION_PHASE1.md) §5.1. Phụ thuộc chính: D-4 → R-2 → R-3; Q2 → R-1; D-6 → R-4.

---

## 7. Cổng kiểm soát tối thiểu (áp dụng thủ công từ nay)

Mỗi lần cập nhật registry hoặc tuyên bố trạng thái, người cập nhật (agent hoặc người) tự kiểm 6 tiêu chí:

| # | Tiêu chí | Cách kiểm thủ công |
|---|---|---|
| G1 | Test được dẫn phải tồn tại | `grep -rn "def <tên_test>" tests src` ra đúng một kết quả |
| G2 | Đường dẫn trong tài liệu phải tồn tại | chạy `python scripts/check_docs.py --all` (kiểm đồng thời `docs/guide/` và các tài liệu sản phẩm chính) |
| G3 | Mã chức năng không mâu thuẫn | chỉ dùng mã PRD v0.4; mã cũ ghi kèm "= mã mới" (§1.1) |
| G4 | Trạng thái phải có bằng chứng | mỗi ô trạng thái ≥ `Tested` có ít nhất một test `ĐẠT <ngày>` hoặc nhãn `LỊCH SỬ @<commit>` |
| G5 | Không `Validated` chỉ vì đã viết code | `Validated` cần tham chiếu tiêu chí PRD §8 + điều kiện nghiệm thu + người duyệt |
| G6 | Thay đổi quan trọng có review độc lập | thay đổi chạm F2 / F4 / F6 / dữ liệu / bảo mật: PR có reviewer khác agent viết code, ghi trong mô tả PR |

**Tự động hoá kiểm tài liệu (đã triển khai F06 ở G6-C.2/C.3):**
1. `scripts/check_docs.py --all` (và `tests/test_check_docs.py`) kiểm tự động toàn bộ liên kết, anchor heading và đường dẫn repo được khai báo trong các tài liệu sản phẩm chính (kể cả `docs/FEATURE_REGISTRY.md` và `ARCHITECTURE.md`) cùng bộ kiểm guidebook gốc.
2. Đề xuất trước đây về tách script kiểm registry riêng hoặc mẫu PR/CODEOWNERS riêng tiếp tục nằm ngoài phạm vi bắt buộc của Interactive Showcase.

---

## 8. Cập nhật registry

- Cập nhật cùng PR với thay đổi làm đổi trạng thái chức năng. Ghi ngày + commit ở dòng "Mốc bằng chứng".
- Không ghi `ĐẠT <ngày>` nếu không tự chạy test trong lần cập nhật đó; dùng `LỊCH SỬ @<commit>`.
- Khi sửa registry, trả lời 7 câu hỏi chuyển giao kiến thức trong
  [`docs/communication/HUMAN_AGENT_COMMUNICATION.md`](communication/HUMAN_AGENT_COMMUNICATION.md) §10.
