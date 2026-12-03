# Báo cáo Hoàn thiện Sản phẩm — G2: Unified Simulation Clock & Interaction Freeze

- **Trạng thái:** `G2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW`
- **Nhánh / Base commit:** `feature/demo-showcase` · HEAD `437bbb2` (`feat: Complete G0`) + working tree G1 v3 → G2 (chưa commit/push/merge)
- **Người thực hiện:** Gemini (Senior Implementation Engineer)
- **Ngày:** 2026-12-03

---

## 1. Base commit và phạm vi

- Branch làm việc: `feature/demo-showcase` trên base commit `437bbb2` (giữ nguyên toàn bộ thay đổi hợp lệ của G1 v3, không mở lại G1, không triển khai G3–G9).
- Không thay đổi thuật toán optimizer, coordinator, dispatch policy, simulator kernel, Guard rules, AI-1/AI-4 algorithms, DB migrations hay cấu hình CI/Docker.

---

## 2. Giải thích thay đổi bằng ngôn ngữ nghiệp vụ

Khi người dùng tương tác trực tiếp với trạm Live trong Interactive Showcase (cư dân mở khung chat/đặt lịch AI-1 hoặc Ban quản lý mở Copilot AI-4), thời gian mô phỏng của Primary Runtime được **đóng băng thực sự trên backend**:

- Ví dụ: trạm đang ở `18:30`, cư dân mở khung tương tác và mất 5 phút thật để nhập yêu cầu, xem đề xuất hoặc thương lượng SLA. Trong suốt 5 phút đó, trạm vẫn giữ đúng `18:30` — SOC không tự tăng, năng lượng/chi phí không tự tích luỹ, xe không tự đến/rời, hạn phê duyệt và hạn đề xuất AI-1 không tự trôi.
- Các thao tác nghiệp vụ hợp lệ (quote, tạo/xác nhận booking, replan, AI-1 scan/thương lượng, AI-4 WHY/WHAT-IF/HOW-TO, HITL approve/reject, xử lý sự cố an toàn) vẫn hoạt động bình thường ngay tại mốc `18:30`.
- Khi người dùng đóng giao diện (và không còn tương tác nào khác giữ lease), trạm tiếp tục từ đúng `18:30` mà **không bù** 5 phút thật đã tạm dừng.
- Nếu trình duyệt tắt đột ngột hoặc mất kết nối, lease hết hạn theo TTL (mặc định `120s` thật) giúp trạm tự động chạy lại và không bao giờ đóng băng vĩnh viễn.

---

## 3. Kiến trúc đồng hồ trước và sau G2

### Trước G2
- Primary Live Runtime dùng closure `_live_clock()` tính `origin + (datetime.now(UTC) - origin) * sim_time_scale` — không có trạng thái pause/resume, phụ thuộc trực tiếp wall-clock `datetime.now()`.
- `StationRuntime` chỉ có `_read_clock_paused` (khoá nội bộ ngắn trong `decision_lock()`) và `_pending_safety` (chặn tiến đồng hồ khi có vi phạm an toàn).
- `src/api/routes.py::_turn_context()` cấp `now` từ `datetime.now()` thay vì đồng hồ trạm; các helper thời gian ở `BookingControls`, `ChatPanel` và `NegotiationCard` dựa vào `new Date()` / `setInterval` theo giây thật.

### Sau G2
- Tách thành phần độc lập [`src/services/simulation_clock.py`](file:///home/lehieu/Projects/P-019/src/services/simulation_clock.py) (`SimulationClock`, `ClockHold`, `ClockStatus`) dùng elapsed monotonic time (`time.monotonic`, có thể inject cho test) và giữ nguyên timezone của trạm.
- Tách bạch hoàn toàn 3 trạng thái trên `StationRuntime`:
  1. **Internal decision lock** (`_read_clock_paused` / `decision_lock()`): khoá ngắn bảo vệ ranh giới lập lịch.
  2. **Interaction freeze** (`simulation_clock.is_paused()`): đóng băng theo lease từ tương tác Live Demo; không ảnh hưởng tới `negotiation_lifecycle._sync_runtime_clock(for_decision=True)`.
  3. **Pending safety hold** (`_pending_safety`): giữ nguyên semantics an toàn; nếu có pending safety hoặc phát sinh vi phạm an toàn khi đồng bộ trước lúc pause, `acquire_clock_hold()` từ chối với lỗi rõ ràng (`COPILOT_NOT_READY`) thay vì báo pause giả hoặc xoá safety hold.
- Mọi đường tiến thời gian trên Primary Runtime (`advance_clock`, `sync_clock`, `on_event`, `run_forever`) đều kiểm tra `is_interaction_frozen()` và bỏ qua periodic `TICK` dư thừa khi đang đóng băng.
- **Xử lý phần lẻ dưới 1 phút:** trước khi đóng băng, `acquire_clock_hold()` đồng bộ toàn bộ phút nguyên của `simulator.step(minutes)` tới `clock.now()`, rồi giữ nguyên phần lẻ giây trong `_frozen_at`. Nhờ đó thời gian nghiệp vụ không bao giờ chạy lùi và không bỏ sót phút vật lý khi resume.
- **Cô lập hoàn toàn runtime phụ:** `_memory_runtime` (benchmark `build_sim_runtime`, admission/WHAT-IF/HOW-TO `fork_runtime`) có `live=False`, `simulation_clock=None`, không sao chép pause leases và tiếp tục `advance_clock(minutes=...)` độc lập kể cả khi Primary Runtime đang đóng băng.

---

## 4. Lifecycle pause/resume và timeout cleanup

- **Acquire (`POST /api/v1/demo/clock/holds`):** chỉ hoạt động khi `require_demo_backend()` đạt (`APP_ENV != production` và `CHARGEPILOT_DEMO_ENABLED=1`) và user đã xác thực JWT (`CurrentUser`). Không nhận `user_id`/`role` từ request body (`extra="forbid"`). Cùng `hold_id` của cùng owner có tính idempotent (gia hạn thay vì tạo trùng).
- **Heartbeat (`PATCH /api/v1/demo/clock/holds/{hold_id}`):** client gia hạn định kỳ mỗi `30s` thật (TTL mặc định `120s`, phạm vi hợp lệ `[5s, 300s]`). Kiểm ownership (`user_id` + `role`, sai chủ trả `403`, hết hạn trả `404`). Nếu mất lease, UI lập tức huỷ trạng thái `frozen` và hiện cảnh báo thay vì hiển thị pause giả.
- **Release (`DELETE /api/v1/demo/clock/holds/{hold_id}`):** có tính idempotent (`200`, `released: false` nếu đã giải phóng/hết hạn); kiểm ownership (`403` nếu khác chủ). Chỉ khi lease cuối cùng được giải phóng, đồng hồ mới rebase `_anchor_station = _frozen_at`, `_anchor_mono = now_mono` để tiếp tục mà không catch-up.
- **TTL cleanup không phụ thuộc vòng nền:** `_prune_expired_locked()` tự động dọn lease hết hạn ở mọi thao tác đọc/ghi đồng hồ (kể cả khi `CONTROL_LOOP_ENABLED=false`) và rebase `_anchor_mono = min(now_mono, latest_expiry)` để không bù khoảng thời gian đã tạm dừng.
- **UI lifecycle (`useDemoClockFreeze`):** chỉ kích hoạt ở Live mode (`sourceMode === "live"`) khi có phiên đăng nhập hợp lệ trong drawer (Operator Copilot hoặc Resident real booking/chat); không bao giờ gọi API clock ở Replay mode. Cổng `<ChatPanel>` chỉ mở khi backend xác nhận `clock.paused === true`. Dọn dẹp an toàn khi đóng drawer, unmount, đổi role, đăng xuất, thoát Live hoặc race khi acquire đang in-flight.

---

## 5. Phân biệt station time với real time

| Loại thời gian | Nguồn | Áp dụng cho |
|---|---|---|
| **Station time** (chịu `SIM_TIME_SCALE` và dừng khi interaction-frozen) | `SimulationClock` / `rt.clock()` / `rt.simulator.now` + `StationClockContext` trên FE | Tiến độ vật lý simulator, booking/replan/arrival/departure, AI `_turn_context()` (`now`, `station_now`), approval/proposal expiry thuộc trạm, form đặt lịch (`BookingControls`, `ChatPanel`) và countdown thẻ thương lượng (`NegotiationCard`). |
| **Real time** (wall clock / monotonic thực, KHÔNG dừng khi freeze) | `datetime.now(UTC)` / `time.monotonic()` | JWT expiration, LLM/API timeout, rate limiting, job timeout/retention, benchmark elapsed runtime, pause lease TTL (`120s`) & heartbeat (`30s`), quote confirmation TTL bảo mật (`act_node`, `human_review_node`, `charging_service`). |

---

## 6. Danh sách file thay đổi trong G2 và lý do

### Backend
- [`src/services/simulation_clock.py`](file:///home/lehieu/Projects/P-019/src/services/simulation_clock.py) *(mới)*: `SimulationClock`, `ClockHold`, `ClockStatus` — đồng hồ monotonic hỗ trợ pause/resume, ref-counted holds, ownership và TTL cleanup.
- [`src/services/runtime.py`](file:///home/lehieu/Projects/P-019/src/services/runtime.py): gắn `SimulationClock` vào Primary Live Runtime, thêm `is_interaction_frozen()`, `clock_status()`, `acquire_clock_hold()`, `renew_clock_hold()`, `release_clock_hold()`, chặn `advance_clock()` khi frozen, giữ tương thích monkeypatch `_live_clock`.
- [`src/services/control_loop.py`](file:///home/lehieu/Projects/P-019/src/services/control_loop.py): bỏ qua periodic `TICK` lặp vô ích trong `run_forever()` khi `rt.is_interaction_frozen()`.
- [`src/api/demo.py`](file:///home/lehieu/Projects/P-019/src/api/demo.py): thêm 4 endpoint `GET /api/v1/demo/clock`, `POST /api/v1/demo/clock/holds`, `PATCH /api/v1/demo/clock/holds/{hold_id}`, `DELETE /api/v1/demo/clock/holds/{hold_id}` với `require_demo_backend()`, `CurrentUser`, `Cache-Control: no-store`.
- [`src/api/routes.py`](file:///home/lehieu/Projects/P-019/src/api/routes.py): đồng bộ `_turn_context()` theo đồng hồ trạm (`rt.clock()` / `rt.simulator.now`).

### Frontend & Contract
- [`frontend/openapi.json`](file:///home/lehieu/Projects/P-019/frontend/openapi.json), [`frontend/src/lib/api/schema.d.ts`](file:///home/lehieu/Projects/P-019/frontend/src/lib/api/schema.d.ts): xuất OpenAPI và sinh lại TypeScript types.
- [`frontend/src/lib/stationClock.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/lib/stationClock.tsx) *(mới)*: `StationClockContext` dùng chung một nguồn giờ trạm và helper tính ngày/giờ theo offset trạm (hỗ trợ qua nửa đêm).
- [`frontend/src/lib/demo/clockClient.ts`](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/clockClient.ts) *(mới)*: hook `useDemoClockFreeze` quản lý acquire/heartbeat/release/race-cleanup trên Live mode.
- [`frontend/src/components/demo/DemoAssistantDrawer.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoAssistantDrawer.tsx): tích hợp `useDemoClockFreeze`, banner trạng thái/lỗi pause, chặn mở tương tác trước khi backend xác nhận freeze, bọc `StationClockContext.Provider`.
- [`frontend/src/components/demo/DemoWorkspace.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoWorkspace.tsx): hiển thị badge `⏸ Đã tạm dừng` / `▶ Đang chạy` cạnh giờ trạm Live.
- [`frontend/src/components/resident/BookingControls.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/resident/BookingControls.tsx), [`frontend/src/components/resident/ChatPanel.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/resident/ChatPanel.tsx), [`frontend/src/components/resident/NegotiationCard.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/resident/NegotiationCard.tsx): đồng bộ `nowRoundedMinutes`, `slotToIso`, quick-fill mốc giờ và `ExpiryCountdown` theo `StationClockContext`.

### Tests & Docs
- [`tests/test_services/test_simulation_clock.py`](file:///home/lehieu/Projects/P-019/tests/test_services/test_simulation_clock.py) *(mới)*, [`tests/test_api/test_demo_clock.py`](file:///home/lehieu/Projects/P-019/tests/test_api/test_demo_clock.py) *(mới)*, [`frontend/src/test/demo-clock-freeze.test.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-clock-freeze.test.tsx) *(mới)*.
- [`README.md`](file:///home/lehieu/Projects/P-019/README.md), [`docs/handoff/PRODUCT_FINALIZATION_G2_REPORT.md`](file:///home/lehieu/Projects/P-019/docs/handoff/PRODUCT_FINALIZATION_G2_REPORT.md) *(mới)*, [`docs/handoff/HANDOFF.md`](file:///home/lehieu/Projects/P-019/docs/handoff/HANDOFF.md).

---

## 7. Bảng Acceptance Criteria (AC01–AC12)

| AC | Yêu cầu | Trạng thái | Bằng chứng |
|---|---|---|---|
| **AC01** | Primary Runtime chạy bình thường khi không có freeze | **PASS** | `test_simulation_clock_scale_pause_resume_no_catchup_and_midnight_rollover`, full backend `1109 passed` |
| **AC02** | Pause thực sự chặn time progression của simulator, không chỉ FE | **PASS** | `test_primary_runtime_freeze_blocks_progression_preserves_booking_ai1_and_fork_isolation` (`advance_clock`, `sync_clock`, `on_event` giữ nguyên `simulator.now`) |
| **AC03** | Resume không bù thời gian đã tạm dừng | **PASS** | `test_simulation_clock_scale_pause_resume_no_catchup_and_midnight_rollover` & `test_simulation_clock_multi_hold_idempotency_ownership_and_ttl_expiry` |
| **AC04** | Resident booking/confirmation vẫn hoạt động khi paused | **PASS** | `charging_service.book()` thành công và replan ngay tại mốc `frozen_now` trong `test_simulation_clock.py` |
| **AC05** | AI-1 và AI-4 không mất chức năng do interaction pause | **PASS** | `negotiation_lifecycle._sync_runtime_clock(rt, for_decision=True)` pass khi frozen; toàn bộ test AI-1/AI-4 trong `tests/` pass (`1109/1109`) |
| **AC06** | WHAT-IF/HOW-TO và benchmark runtime độc lập | **PASS** | `fork_runtime` có `is_interaction_frozen() is False`, `fork.advance_clock(minutes=60)` không làm đổi `rt.simulator.now` hay holds |
| **AC07** | Safety processing và Guard không bị bypass | **PASS** | `test_pending_safety_blocks_consistent_pause_and_reports_safety_hold` (`acquire_clock_hold` trả `COPILOT_NOT_READY`, không xoá `_pending_safety`); `git diff --stat -- src/guard` rỗng |
| **AC08** | Form, chat và countdown dùng station time phù hợp | **PASS** | `test_turn_context_uses_authoritative_station_clock` (BE) & `C8` trong `demo-clock-freeze.test.tsx` (FE `BookingControls` qua nửa đêm + `NegotiationCard` dừng countdown khi paused) |
| **AC09** | Nhiều interaction không resume sớm; mất browser không freeze vĩnh viễn | **PASS** | Multi-hold + idempotent retry/release + TTL expiry cleanup không cần background loop trong `test_simulation_clock.py` & `test_demo_clock.py` |
| **AC10** | Clock control API giữ đúng auth và demo isolation | **PASS** | `test_demo_clock.py`: 404 khi tắt demo hoặc `APP_ENV=production`, 403 khác chủ, 422 spoof body, `Cache-Control: no-store`, không lộ user_id |
| **AC11** | Không có regression ngoài phạm vi | **PASS** | Backend `1109 passed, 0 failed, 0 skipped`; Simulator `180 passed`; Frontend `107 passed` & `next build` PASS; Architecture/Ruff/OpenAPI/Docs PASS |
| **AC12** | Không mở rộng sang G3/G4/G5/G6 | **PASS** | Chỉ triển khai clock, lease, clock API và tích hợp Live Demo tối thiểu; chưa load Interactive Scenario (G3) hay Battle Mode mới (G4) |

---

## 8. Kết quả kiểm chứng cuối

| Bộ kiểm tra | Lệnh | Kết quả | Thời gian |
|---|---|---|---|
| **Backend full regression** | `APP_ENV=test OPENAI_API_KEY=test-key LANGCHAIN_TRACING_V2=false .local/phase01-backend/bin/python -m pytest tests/ -q --tb=short -p no:cacheprovider` | **`1109 passed, 1 warning`** (`0` failed, `0` skipped; bao gồm `test_architecture.py`) | `206.15s` (`0:03:26`) |
| **Simulator standalone** | `.local/phase01-simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider` | **`180 passed`** | `8.11s` |
| **Static checks (Python)** | `ruff check src/ tests/ eval/tests/` · `ruff format --check src/ tests/ eval/tests/` | **`All checks passed!`** · **`273 files already formatted`** | < 2s |
| **Docs & OpenAPI** | `scripts/check_docs.py` · `scripts/export_openapi.py --check` · `git diff --check` | **PASS** (`50` md files, `131` links; `openapi.json` khớp code; `0` whitespace errors) | < 2s |
| **Frontend CI** | `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` | **PASS** (`eslint` 0 errors, `tsc` 0 errors, **`26 files / 107 passed`**, `next build` 18/18 routes) | `~25s` (`vitest` `9.74s`) |
| **PostgreSQL / Docker CI** | — | **`NOT_RUN`** (host không cài PostgreSQL/Docker; kiểm trên GitHub CI khi mở PR) | — |
| **Live LLM & Browser E2E smoke** | — | **`NOT_RUN`** (không có `OPENAI_API_KEY` thật và không dựng browser framework mới theo §12) | — |

---

## 9. Test được thêm / sửa và mục đích

- **Thêm mới (11 tests, không xoá test cũ):**
  - [`tests/test_services/test_simulation_clock.py`](file:///home/lehieu/Projects/P-019/tests/test_services/test_simulation_clock.py) (`4` tests): kiểm chứng `SimulationClock` (scale, pause/resume không catch-up, qua nửa đêm, multi-hold, ownership, TTL expiry), tích hợp Primary Runtime (chặn progression, cho phép booking/replan/AI-1/approval, cô lập fork) và pending safety conflict.
  - [`tests/test_api/test_demo_clock.py`](file:///home/lehieu/Projects/P-019/tests/test_api/test_demo_clock.py) (`3` tests): kiểm chứng demo gating/production block, ownership/idempotency/no-store/no-private-leak và `_turn_context()` theo giờ trạm.
  - [`frontend/src/test/demo-clock-freeze.test.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-clock-freeze.test.tsx) (`4` tests): kiểm chứng acquire/release trên Live drawer, không gọi API trên Replay, fail-closed khi acquire lỗi, `BookingControls` qua nửa đêm và `NegotiationCard` dừng countdown khi paused.

---

## 10. Hạn chế, rủi ro và backlog ngoài phạm vi G2

1. **Một worker trong RAM:** Pause lease nằm trong RAM của Primary Runtime theo invariant 1 worker hiện hành; triển khai đa worker nằm ngoài phạm vi G2.
2. **Resident trên Live trong `DemoWorkspace`:** Hiện `DemoWorkspace.tsx` dòng 189 định nghĩa `effectiveSourceMode = "live"` khi đang ở góc nhìn `operator` đã đăng nhập; mở rộng flow Resident trực tiếp trên Interactive Live Scenario thuộc **G3 / G5** (được ghi backlog, không thay đổi semantics cũ của `DemoWorkspace` trong G2).
3. **Standalone legacy pages (`/resident/book`, `/resident`, `/operator`):** Giữ nguyên hoạt động độc lập, không tự đóng băng Primary Runtime theo yêu cầu §9.1.
4. **PostgreSQL / Live LLM / Browser smoke:** `NOT_RUN` cục bộ do giới hạn môi trường (đã nêu rõ ở §8).

---

## 11. Handoff cho Tech Lead

- Đã nhả khoá chỉnh sửa tại [`docs/handoff/HANDOFF.md`](file:///home/lehieu/Projects/P-019/docs/handoff/HANDOFF.md) §1.9 ở trạng thái `HANDOFF_READY`.
- Không tự commit, push, merge và **dừng lại tại G2** (chưa bắt đầu G3).

```text
G2_IMPLEMENTATION_COMPLETE
READY_FOR_INDEPENDENT_REVIEW
```

---

## 12. G2 v2 — Independent Review Remediation

### 12.1. Base commit và branch
- **Branch:** `feature/demo-showcase`
- **Base commit:** `437bbb2` (`feat: Complete G0`) + working tree G1 v3 → G2 v1 → G2 v2 (chưa commit/push/merge; tham chiếu mirror G2 v1 `ad52138`).

### 12.2. Các finding P1/P2, root cause, giải pháp và regression

| ID | Finding | Root cause | Giải pháp thực tế | Regression chứng minh | Status |
|---|---|---|---|---|---|
| **P1-01** | Acquire bypass `decision_lock()` | `acquire_clock_hold()` gọi `simulator.step()` dưới `_clock_lock` mà không kiểm `_read_clock_paused`. | Kiểm `_read_clock_paused` dưới `_clock_lock` trước khi chạm simulator; trả `DomainError(ErrorCode.COPILOT_NOT_READY)` (HTTP 503 retryable) không tạo hold giả, không giữ thread lock qua `await`, giữ nguyên thứ tự lock `booking_lock -> decision_lock -> _clock_lock -> simulator.lock`. | `test_acquire_respects_decision_lock_and_is_retryable_without_phantom_hold` (`tests/test_services/test_simulation_clock.py`) | **PASS** |
| **P1-02** | Freeze target và physics không đồng nhất | `acquire_clock_hold()` đọc clock → `simulator.step()` → gọi `acquire_hold()` đọc lại monotonic lần 2 nên thời gian xử lý trong `step()` tạo lệch giữa physics và frozen clock. | Đóng băng đồng hồ tại 1 mốc mục tiêu `target` duy nhất trước khi `simulator.step(minutes)` tới `target` (bảo toàn phần lẻ < 1 phút); nếu `step()` lỗi hoặc phát sinh `_pending_safety`, rollback hold không catch-up và giữ nguyên mọi safety/ordinary events trong outbox. | `test_acquire_freezes_at_one_target_even_when_step_is_slow_and_does_not_catch_up` & `test_acquire_interrupted_by_safety_rolls_back_without_losing_events` (`tests/test_services/test_simulation_clock.py`) | **PASS** |
| **P1-03** | Resident không tương tác được với Live Runtime | `DemoWorkspace.tsx` ràng `effectiveSourceMode` với `part === "operator"` và `switchPart("resident")` gọi `handleExitLive()`. | Tách `sourceMode` khỏi `part` (`effectiveSourceMode = sourceMode === "live" && operatorGeneration !== undefined ? "live" : "replay"`); đổi sang Resident giữ nguyên kết nối Live, ẩn toàn bộ nút Operator-only (`Sự cố trạm LIVE`), Resident drawer mặc định tab `real` và acquire bằng `resident` JWT; ẩn link standalone `/resident/book`, `/resident/plan` khi `embedded`. | `F1 + P1-03 + P2-03` trong `frontend/src/test/demo-page-ui.test.tsx` (chuyển Resident giữ WS mở, acquire/release bằng `Bearer res-f1-jwt`, ẩn bar Operator) | **PASS** |
| **P1-04** | Frontend giữ trạng thái `frozen` giả & đóng UI giữa chừng khi mutation đang chạy | (A) Heartbeat treo không có watchdog/timeout nên frontend vẫn giữ `frozen` quá TTL; (B) Reactivate cùng `requestKey` dùng lại `resolved` cũ; (C) Drawer đóng được ngay khi `PATCH /chat/sessions/{id}` hoặc negotiation approve/reject đang chạy. | Viết lại `useDemoClockFreeze` trong `clockClient.ts`: mỗi activation có `holdId` + `token` chốt cứng + deadline bảo thủ (`sent + ttl_seconds * 1000` theo `performance.now()`) + watchdog cục bộ + heartbeat tuần tự có timeout (`10s`) + `visibilitychange` revalidation + cleanup xoá `resolved` & release khi response đến muộn. Thêm `InteractionBusyProvider`/`useReportInteractionBusy` chặn đóng drawer / đổi role / logout / thoát Live khi booking confirm hoặc negotiation mutation đang chạy. | `T03`, `T04 & T05`, `T06 & T07` trong `frontend/src/test/demo-clock-freeze.test.tsx` | **PASS** |
| **P2-01** | Logout không release lease | `clearDemoRoleSession()` xoá session trước khi hook cleanup gọi `DELETE`, khiến `isSameSession()` trả `false` và bỏ qua `DELETE`. | `handleLogout()` kiểm `exitBlocked`, gọi `await freeze.release()` dùng đúng `token` đã chốt của activation (timeout hữu hạn `4s`), sau đó mới gọi `clearDemoRoleSession(role)` và `onClockRefresh()`. | `T06 & T07` trong `frontend/src/test/demo-clock-freeze.test.tsx` (xác nhận `DELETE` gửi kèm `Bearer op-jwt-logout` trước khi session bị xoá) | **PASS** |
| **P2-02** | Quick-fill gửi sai ngày qua nửa đêm | `ChatPanel.tsx` chỉ lưu `arrivalHHMM` và hardcode `"hôm nay"` khi gửi. | Lưu cặp `(arrivalHHMM, arrivalDay)` từ `addMinutesHHMM(30, stationClock?.stationNowIso)` + helper `dayForHHMM()` khi user sửa giờ; gửi đúng `"đặt lịch hẹn đến lúc ${arrivalHHMM} ${arrivalDay}"`. | `P2-02` trong `frontend/src/test/demo-clock-freeze.test.tsx` (station `23:45` +30p gửi đúng `"00:15 ngày mai"`, không chứa `"hôm nay"`) | **PASS** |
| **P2-03** | Workspace clock status chưa authoritative | `DemoWorkspace.tsx` nhận status qua callback drawer; khi drawer đóng thì đặt `null` và mặc định hiện `"Đang chạy"`. | Thêm hook `useLiveClockStatus` poll `GET /api/v1/demo/clock` khi ở Live (có in-flight guard, timeout `6s`, stale threshold `15s`, Replay không poll); phân biệt rõ `⏳ Chưa xác minh đồng hồ`, `🛑 Giữ an toàn`, `⏸ Đã tạm dừng`, `▶ Đang chạy`; `clock_status()` backend trả `simulator.now` khi `safety_hold` chặn physics. | `F1 + P1-03 + P2-03` trong `frontend/src/test/demo-page-ui.test.tsx` (đóng drawer nhưng backend còn hold khác ⇒ workspace vẫn hiển thị `Đã tạm dừng`) & `test_acquire_interrupted_by_safety_rolls_back_without_losing_events` | **PASS** |

### 12.3. Kiểm tra bảo toàn năng lực (Mục 16)
- **Booking & AI-1 (`test_frozen_primary_runtime_supports_real_ai1_and_ai4_what_if_how_to`):** Tạo booking thật (`charging_service.book`), chạy `NegotiationCoordinator.run_scan(rt, booking_id)` và `expire_overdue_proposals(rt)` khi Primary Runtime đang frozen → hoàn tất sạch, `simulator.now` đứng yên, không bypass quote TTL.
- **AI-4 (`test_frozen_primary_runtime_supports_real_ai1_and_ai4_what_if_how_to`):** Chạy `capture_atomic_snapshot(rt)` → `run_what_if(...)` (`completed`) và `run_recommendation(...)` (`MaxSocByDeadline`, đánh giá `9` nhánh) khi Primary Runtime frozen → thời gian, trạng thái vật lý và interaction hold của Primary Runtime hoàn toàn bất biến.
- **Safety (`test_frozen_primary_runtime_processes_hard_safety_event`):** Đưa `EventType.HARD_LIMIT_VIOLATED` (`AGGREGATE_POWER`) qua `control_loop.on_event(hard_event, rt)` khi frozen → xử lý an toàn & acknowledge sạch mà không làm tiến physics và không mất interaction hold.

### 12.4. Danh sách file thay đổi trong G2 v2
- **Backend:** [`src/services/runtime.py`](file:///home/lehieu/Projects/P-019/src/services/runtime.py) (`acquire_clock_hold` tôn trọng `_read_clock_paused` + 1 target boundary + rollback; `clock_status()` trả `simulator.now` khi `safety_hold`).
- **Frontend:**
  - [`frontend/src/lib/demo/interactionBusy.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/interactionBusy.tsx) *(mới)*: context báo trạng thái mutation đang chạy.
  - [`frontend/src/lib/demo/useLiveClockStatus.ts`](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/useLiveClockStatus.ts) *(mới)*: polling `GET /api/v1/demo/clock` ở cấp Workspace cho Live mode.
  - [`frontend/src/lib/demo/clockClient.ts`](file:///home/lehieu/Projects/P-019/frontend/src/lib/demo/clockClient.ts): viết lại vòng đời lease (per-activation `holdId`/token, conservative deadline + watchdog, heartbeat tuần tự có timeout, `visibilitychange`, explicit `release()`).
  - [`frontend/src/components/demo/DemoAssistantDrawer.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoAssistantDrawer.tsx): `InteractionBusyProvider`, `handleLogout()` release trước khi clear session, chặn đóng/đổi role khi busy, mặc định tab `real` khi Live.
  - [`frontend/src/components/demo/DemoWorkspace.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/demo/DemoWorkspace.tsx): tách `sourceMode` khỏi `part`, giữ Live khi đổi sang Resident, ẩn bar Operator-only với Resident, hiển thị authoritative clock status từ `useLiveClockStatus`.
  - [`frontend/src/components/resident/ChatPanel.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/resident/ChatPanel.tsx): báo `resume.isPending` qua `useReportInteractionBusy`, lưu `arrivalDay` + `dayForHHMM`, ẩn link standalone khi `embedded`.
  - [`frontend/src/components/resident/NegotiationCard.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/components/resident/NegotiationCard.tsx): báo `busy` qua `useReportInteractionBusy`.
- **Tests & Docs:**
  - [`tests/test_services/test_simulation_clock.py`](file:///home/lehieu/Projects/P-019/tests/test_services/test_simulation_clock.py) (+5 tests: P1-01, P1-02 slow step, P1-02 safety rollback, AI-1/AI-4 WHAT-IF+HOW-TO frozen, Hard Safety frozen).
  - [`frontend/src/test/demo-clock-freeze.test.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-clock-freeze.test.tsx) (+4 tests: T03 heartbeat treo, T04/T05 reactivate & late acquire race, T06/T07 logout JWT & busy guard, P2-02 cross-midnight quick-fill).
  - [`frontend/src/test/demo-page-ui.test.tsx`](file:///home/lehieu/Projects/P-019/frontend/src/test/demo-page-ui.test.tsx) (cập nhật F1 cho P1-03 Resident Live + P2-03 S1).
  - [`docs/handoff/PRODUCT_FINALIZATION_G2_REPORT.md`](file:///home/lehieu/Projects/P-019/docs/handoff/PRODUCT_FINALIZATION_G2_REPORT.md), [`docs/handoff/HANDOFF.md`](file:///home/lehieu/Projects/P-019/docs/handoff/HANDOFF.md).

### 12.5. Bảng kiểm chứng cuối G2 v2

| Bộ kiểm tra | Kết quả | Thời gian |
|---|---|---|
| **Backend (`tests/`, gồm `test_architecture.py`)** | **`1114 passed, 1 warning`** (`0` failed, `0` skipped; +5 tests từ `1109`) | `214.47s` (`0:03:34`) |
| **Simulator (`src/simulator/tests/`)** | **`180 passed`** (`0` failed, `0` skipped) | `8.58s` |
| **Frontend (`lint`, `typecheck`, `vitest`, `next build`)** | **PASS** (`eslint` 0 errors, `tsc` 0 errors, **`26 files / 111 passed`** (+4 từ `107`), `next build` 18/18 routes) | `vitest` `8.82s` |
| **Static & Contract** | `ruff check` PASS, `ruff format --check` (`273` files) PASS, `check_docs.py` (`50` md, `131` links) PASS, `export_openapi.py --check` PASS, `git diff --check` PASS; `0` thay đổi tại `src/optimizer/`, `src/guard/`, `src/simulator/core/`, `eval/evidence/` | < 3s |
| **AC01–AC12** | **12/12 PASS** (bảo toàn toàn bộ AC G2 v1 + đóng 7/7 finding P1/P2) | — |
| **NOT_RUN** | PostgreSQL CI, Docker, Real LLM smoke, Browser E2E (môi trường host không có Postgres/Docker/`OPENAI_API_KEY` thật/browser harness) | — |

### 12.6. Rủi ro còn lại và backlog ngoài phạm vi G2
- Giao diện điện thoại hoàn chỉnh và form đặt lịch Live chuyên biệt thuộc **G5**; load Interactive Scenario thuộc **G3**; Battle Mode mới thuộc **G4**; xoá Replay/standalone dashboards thuộc **G6**.
- Pause lease nằm trong RAM 1 worker theo invariant hiện hành (đa worker nằm ngoài phạm vi G2).

```text
G2_V2_IMPLEMENTATION_COMPLETE
READY_FOR_INDEPENDENT_REVIEW
HANDOFF_READY
```

## 13. G2 v3 — Final Frontend Remediation

Bản sửa dùng working tree G2 v2 tại `feature/demo-showcase` / `437bbb2`. Mirror nghiệm thu `fdbfa6e` không có trong Git cục bộ. Ba finding dưới đây đến từ lượt review G2 v2 có kết luận **CONDITIONAL PASS**.

| Finding | Nguyên nhân gốc | Xử lý | Kiểm thử hồi quy |
|---|---|---|---|
| R1 · P1-03 · Live tự chuyển sang Replay | UI suy ra nguồn từ phiên Operator và một số nhánh lỗi ghi đè lựa chọn nguồn. | Giữ lựa chọn Live qua đổi vai, mất phiên và lỗi kết nối. Chỉ hiển thị dữ liệu đã qua xác minh WebSocket và đánh dấu rõ dữ liệu cũ khi kết nối gián đoạn. Tạm khóa tương tác Live, dùng form đăng nhập hiện có hoặc kết nối lại để phục hồi, và chỉ trở về Replay khi người dùng chọn thoát. | `demo-page-ui.test.tsx` kiểm hai phiên độc lập, WS rớt, mã 4401/4403, lỗi khởi động, đăng nhập/kết nối lại, trợ lý Cư dân bị khóa rồi phục hồi, và thoát Live chủ động. |
| R2 · P1-04 · Trợ lý còn mở trong lúc nhả lease | Trợ lý dựa vào trạng thái freeze cũ cho tới khi DELETE trả về. Heartbeat đang chờ có thể cập nhật trạng thái và đặt lại timer. | Khóa UI trước khi gửi DELETE, dừng gia hạn ngay, bỏ qua phản hồi đến muộn và dùng JWT đã chốt của lease. Nếu kết nối mất trong lúc mutation được bảo vệ đang chạy, ẩn và khóa chat nhưng giữ lease cho tới khi mutation hoàn tất. | `demo-clock-freeze.test.tsx` giữ DELETE ở trạng thái chờ, trả heartbeat cũ rồi cho DELETE thất bại. Kiểm trợ lý bị khóa trước DELETE, JWT gốc, chặn đóng/đổi vai/đăng xuất khi bận, và lease mới sau lần đăng nhập tiếp theo. |
| R3 · P2-03 · Đồng hồ có thể hiện trạng thái quá hạn | Chỉ polling thành công đặt timer hết hạn. Status qua `apply()` có thể tồn tại vô hạn. | Dùng chung thời điểm quan sát và hạn 15 giây cho GET và acquire/heartbeat. Timer chỉ có thể xóa status đã tạo ra nó. Bỏ kết quả từ kết nối hoặc phiên cũ. Khi thiếu xác nhận, hiển thị **Chưa xác minh đồng hồ**. | `demo-clock-freeze.test.tsx` dùng thời gian kỹ thuật giả để kiểm polling lỗi, hạn được làm mới, và phản hồi thuộc kết nối cũ. `demo-page-ui.test.tsx` kiểm đồng hồ có thể vẫn tạm dừng sau khi đóng trợ lý. |

### Kiểm chứng G2 v3

| Lệnh | Kết quả thực thi |
|---|---|
| `npx vitest run src/test/demo-clock-freeze.test.tsx src/test/demo-page-ui.test.tsx` | PASS · 12 ca trên 2 tệp |
| `npm run lint` · `npm run typecheck` | PASS |
| `npm run test` | PASS · 112 ca trên 26 tệp |
| `npm run build` | BLOCKED · Turbopack không thể mở cổng nội bộ cho worker CSS (`EPERM`), kể cả khi chạy lại với quyền mở rộng |
| `npm run build -- --webpack` | PASS với quyền mở rộng · tạo 18/18 trang. Build mặc định dùng bộ xử lý Tailwind riêng cho Turbopack, nên kết quả Webpack chỉ là kiểm tra bổ sung. |
| `python scripts/check_docs.py` · `git diff --check` | PASS |
| `git status --short` · `git diff --stat` | Đã đối chiếu với working tree lúc tiếp nhận. G2 v3 chỉ sửa bốn tệp frontend, hai tệp test và hai tệp handoff đã giao. |
| Backend · simulator tối giản · G2/architecture | Chưa chạy lại. Baseline nghiệm thu G2 v2 do reviewer cung cấp lần lượt là 1114, 180 và 55 ca đạt. Hồi quy xuyên tầng thuộc cổng CI cuối. |

Đã bảo toàn backend, API contract, simulator, optimizer, Guard, AI-1/AI-4, cấu hình, dependencies, CI, Docker và benchmark evidence theo đối chiếu với working tree đầu vào. Các probe G2 v3 dùng mô phỏng phản hồi mạng trong frontend. Khi nhả lease thất bại, TTL backend vẫn là cơ chế dọn cuối cùng.

**BLOCKED tại bước xác minh bản build mặc định.** Cả ba bản sửa đã có kiểm thử hồi quy đạt. Chờ chạy `npm run build` trong môi trường cho phép worker Turbopack mở cổng nội bộ, sau đó chuyển Tech Lead nghiệm thu độc lập G2. G3 chưa bắt đầu.

## 14. Nghiệm thu độc lập G2 v3

Chủ dự án xác nhận mirror `d1eae7b` đã được nghiệm thu độc lập. Frontend đạt 112 ca và 5 probe bổ sung. ESLint, typecheck, kiểm tra tài liệu và diff đều đạt. Build mặc định Turbopack đạt 18/18 trang trên đúng mirror. Mã nguồn chạy với lệnh build mặc định, không cần workaround. Baseline backend 1114 ca và simulator tối giản 180 ca giữ hiệu lực.

**G2_ACCEPTANCE = APPROVED · G2_STATUS = CLOSED.**
