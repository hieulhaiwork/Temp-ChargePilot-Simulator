# ChargePilot Product Finalization — Báo cáo Gate G5
# Unified Interactive Showcase & Frontend Consolidation

---

## A. Baseline và Implementation Status

- **Ngày:** 2026-12-03
- **Vai trò triển khai:** Senior Implementation Engineer (Gemini)
- **Repository / Nhánh / Local HEAD:** `/home/lehieu/Projects/P-019` · `feature/demo-showcase` · `25e7f15` (working tree tích luỹ G4 v1/v2 + G5 chưa commit; không commit/push/merge/reset)
- **Baseline đối chiếu:** Tech Lead đã nghiệm thu độc lập và chấp thuận **G4 v2** tại mirror commit `a7feeb9` (frontend `116/116` tests PASS, ESLint & TypeScript PASS, default Turbopack build PASS; backend/simulator unchanged so với baseline G4 v1 `1123 passed` / `180 passed`; browser smoke `NOT_RUN` do thiếu browser executable).
- **Trạng thái G5:** **`G5_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`** (dừng tại G5, không tự mở rộng sang G6).

---

## B. Feature Inventory (G5.1 — RETAIN / MIGRATE / RETIRE)

| Route cũ | Chức năng hiện có | Phân loại | Vị trí / Xử lý sau G5 |
|---|---|---|---|
| `/demo` | Interactive 3D Showcase (Live mode, role switcher, clock freeze, Battle Mode G4) | **RETAIN** (Live + Battle) / **RETIRE** (Replay mode, static gzip traces, story chapters, hero clone, manual incident injection) | Đưa lên làm entry chính thức tại `/` (`InteractiveShowcase`); `/demo` trở thành `redirect("/")`. |
| `/login` | Đăng nhập toàn cục lưu `sessionStorage` một vai trò | **RETIRE** | Thay bằng `RoleLoginForm` RAM-only tách biệt cho từng vai trò ngay trong Showcase; `/login` -> `redirect("/")`. |
| `/resident` | Tổng quan sạc cư dân, thông báo chờ duyệt, `ChatPanel`, `CopilotPanel` | **RETAIN** (`ChatPanel`) + **MIGRATE** (kế hoạch, hàng chờ, thông báo) | Hợp nhất vào `ResidentPhonePanel` trong Showcase (5 tab: Trợ lý, Đặt lịch, Lịch sạc, Thông báo, Hồ sơ); `/resident` -> `redirect("/")`. |
| `/resident/book` | Biểu mẫu đặt lịch sạc độc lập với LLM (`energy-estimates` -> `quotes` -> `bookings` kèm `Idempotency-Key`) | **MIGRATE** | Tích hợp thành tab **Đặt lịch** (`ResidentBookingForm`) sử dụng `BookingControls` + scoped `useApiClient()` + `useReportInteractionBusy()`; `/resident/book` -> `redirect("/")`. |
| `/resident/plan` | Xem lịch hiện tại, đổi yêu cầu (`ChangeBookingDialog`), huỷ lịch (`DELETE /resident/bookings/{id}`), hàng chờ | **MIGRATE** | Tích hợp thành tab **Lịch sạc** (`ResidentPlanView`) với `ChangeBookingDialog` đã chuẩn hoá sang `useApiClient()`; `/resident/plan` -> `redirect("/")`. |
| `/resident/notifications` & `/resident/notifications/[approvalId]` | Đề xuất thương lượng AI-1 (`NegotiationCard`), đề nghị phê duyệt của cư dân (`PATCH /resident/approvals/{id}`), hộp thư thông báo | **MIGRATE** | Tích hợp thành tab **Thông báo** (`ResidentNotificationsView`) hiển thị đồng thời AI-1 `NegotiationCard`, phê duyệt cư dân inline và hộp thư; route cũ -> `redirect("/")`. |
| `/resident/profile` | Xem & cập nhật tên hiển thị, xe mặc định, mức pin mặc định, `ConsentScope` (`PUT /resident/profile`) | **MIGRATE** | Tích hợp thành tab **Hồ sơ** (`ResidentProfileView`) qua scoped `useApiClient()`; `/resident/profile` -> `redirect("/")`. |
| `/resident/map` | Sơ đồ bãi 2D cư dân | **RETIRE** | Thay bằng không gian 3D Live thống nhất trong Showcase; `/resident/map` -> `redirect("/")`. |
| `/operator` | Giám sát trạm, đầu nối, công suất, sự kiện gần nhất, AI Copilot (`ChatPanel` + `CopilotPanel`) | **RETAIN** (3D HUD + `ChatPanel`) + **MIGRATE** (bảng KPI/đầu nối/sự kiện & `CopilotPanel` scoped) | Hợp nhất vào `OperatorControlPanel` (tab **Trạm & Lịch** + tab **AI Copilot**); `/operator` -> `redirect("/")`. |
| `/operator/approvals` | Phê duyệt HITL (`PATCH /operator/approvals/{id}` với khoá read-only cho `resident_consent`), lệnh bị Guard chặn, nhật ký quyết định | **MIGRATE** | Tích hợp thành tab **Duyệt HITL** (`OperatorApprovalsView`) qua scoped Operator JWT; `/operator/approvals` -> `redirect("/")`. |
| `/operator/schedule` | Hàng đợi và danh sách phiên lập lịch hiện hành | **MIGRATE** (giám sát hàng đợi & lịch) / **RETIRE** (thao tác ép xếp thủ công cũ) | Tích hợp vào tab **Trạm & Lịch** (`OperatorStationView`); `/operator/schedule` -> `redirect("/")`. |
| `/operator/map` | Sơ đồ bãi 2D vận hành | **RETIRE** | Thay bằng không gian 3D Live thống nhất; `/operator/map` -> `redirect("/")`. |
| `/operator/simulation` | Màn benchmark đơn policy & bơm sự cố thí nghiệm cũ | **RETIRE** | Thay bằng **Battle Mode** G4 (`BattleModeModal`); `/operator/simulation` -> `redirect("/")`. |

---

## C. Kiến trúc Frontend Trước và Sau G5

### Trước G5 (2 ứng dụng song song)
- **Operation App (`/login`, `/resident/*`, `/operator/*`):** dùng `RoleShell`, `AuthGate`, `SiteMap`, `sessionStorage` global JWT và singleton `api`.
- **Demo App (`/demo`):** nằm tách biệt tại `frontend/src/components/demo/` (bao gồm `DemoWorkspace.tsx` ~1600 dòng và `DemoAssistantDrawer.tsx` ~700 dòng chứa cả Replay Mode, static gzip trace loader, Story chapters, Hero clone và nút tiêm sự cố Live) + `frontend/src/lib/demo/`.

### Sau G5 (1 ứng dụng sản phẩm thống nhất tại `/`)

```text
frontend/src/
├── app/
│   ├── page.tsx                              # Canonical entry: render trực tiếp <InteractiveShowcase />
│   ├── layout.tsx, globals.css, error.tsx, not-found.tsx
│   └── demo/, login/, resident/*, operator/* # Chỉ còn lightweight redirect("/") — KHÔNG còn layout/dashboard riêng
├── components/
│   ├── interactive/                          # Điều phối chung Live-only: InteractiveShowcase, RoleLoginForm, SpotlightTour
│   ├── station/                              # 3D Scene Engine (StationSceneViewport + engine/*) & shared station widgets
│   ├── resident/                             # Giao diện điện thoại Cư dân: ResidentPhonePanel + 5 view (Chat, BookingForm, Plan, Notifications, Profile) + BookingControls, ChangeBookingDialog, ChatPanel, NegotiationCard
│   ├── operator/                             # Bảng điều khiển Ban quản lý: OperatorControlPanel + OperatorStationView, OperatorApprovalsView
│   ├── battle/                               # Battle Mode G4 v2: BattleModeModal, BattleKpiModal
│   ├── copilot/                              # ChatAdvisory, CopilotPanel (đã scoped qua useApiClient + useSessionScope)
│   ├── auth/, system/, ui/                   # BackendStatusBanner (không chạy global /health trên / và /demo), Providers, ErrorPanel, blocks
└── lib/
    ├── interactive/                          # contract, formatters, connection, sessionStore, RoleSessionProvider, liveAdapter, clockClient, useLiveClockStatus, interactionBusy, battleClient
    └── api/, auth/, booking/, ws/, vehicles.ts (scoped qua useApiClient), stationClock.tsx, format.ts, env.ts, negotiationTime.ts, policies.ts
```

- **Đã loại bỏ hoàn toàn:** `frontend/src/components/demo/` và `frontend/src/lib/demo/`.
- **Không còn production code nào** import từ `components/demo`, `lib/demo`, `replayAdapter`, tải `/demo/traces/`, gọi `/api/v1/demo/replay` hay `/api/v1/demo/incidents`.

---

## D. Danh sách Route và Folder đã Retire

- **Folder đã xoá:**
  - `frontend/src/components/demo/` (toàn bộ `DemoWorkspace`, `DemoAssistantDrawer`, `DemoPreview`, `previewFixture`, `engine/`, …)
  - `frontend/src/lib/demo/` (bao gồm `replayAdapter.ts` và `bookingMapper.ts`)
  - `frontend/src/components/site-map/` (`SiteMap.tsx`)
- **Component/layout vận hành cũ đã xoá:**
  - `frontend/src/app/resident/layout.tsx`
  - `frontend/src/app/operator/layout.tsx`
  - `frontend/src/app/resident/notifications/[approvalId]/ApprovalScreen.tsx`
  - `frontend/src/components/system/RoleShell.tsx`
  - `frontend/src/components/auth/LoginForm.tsx`
- **Route chuyển sang lightweight `redirect("/")` (14 route, không redirect loop, không giữ layout/provider riêng):**
  - `/demo`, `/login`
  - `/resident`, `/resident/book`, `/resident/plan`, `/resident/notifications`, `/resident/notifications/[approvalId]`, `/resident/profile`, `/resident/map`
  - `/operator`, `/operator/approvals`, `/operator/schedule`, `/operator/map`, `/operator/simulation`

---

## E. Các luồng sản phẩm đã hợp nhất

1. **Canonical `/` (Live-only):** `HomePage` trực tiếp render `InteractiveShowcase` sử dụng `LiveStationAdapter` (`DemoLiveAdapter`) làm nguồn dữ liệu duy nhất cho 3D scene, trạng thái xe, đầu nối, công suất, hàng đợi và đồng hồ mô phỏng (`useLiveClockStatus`). Khi mất kết nối/chưa xác minh: hiển thị rõ trạng thái chưa xác minh hoặc badge dữ liệu cũ (`Dữ liệu cũ (chưa xác minh lại WS)`), không tự tải static trace, không fallback Replay, không cho mutation.
2. **Giao diện điện thoại Cư dân (`ResidentPhonePanel`):** Đăng nhập/đăng xuất RAM-only độc lập; 5 tab đầy đủ (**Trợ lý AI** `ChatPanel`, **Đặt lịch** `ResidentBookingForm` hoạt động độc lập LLM qua `energy-estimates` -> `quotes` -> `bookings` kèm `Idempotency-Key`, **Lịch sạc** `ResidentPlanView` + `ChangeBookingDialog` + huỷ lịch, **Thông báo** AI-1 `NegotiationCard` + phê duyệt cư dân + hộp thư, **Hồ sơ** `ResidentProfileView`). Toàn bộ chạy dưới `RoleSessionProvider("resident")` + `StationClockContext` + `useDemoClockFreeze` (đóng băng đồng hồ thật, giữ lease khi mutation đang chạy, nhả an toàn khi đóng/đăng xuất).
3. **Bảng điều khiển Ban quản lý (`OperatorControlPanel`):** Đăng nhập/đăng xuất RAM-only độc lập; 3 tab (**Trạm & Lịch** `OperatorStationView`, **Duyệt HITL** `OperatorApprovalsView` hỗ trợ duyệt/từ chối `operator_review`, khoá read-only với `resident_consent`, xem Guard chặn & nhật ký quyết định, **AI Copilot** `ChatPanel` + `CopilotPanel` scoped) và nút mở **Battle Mode** G4 v2 (`BattleModeModal` + `BattleKpiModal`, giữ nguyên đầy đủ kiểm soát `canOpenBattle`, generation ownership `R1`/`R2` và hiển thị trung thực `R3`).
4. **Chuyển đổi vai trò & cô lập phiên:** Chuyển giữa `1. Cư dân` và `2. Ban quản lý` giữ nguyên một kết nối Live WebSocket duy nhất, không reset simulator/clock, không ghi đè JWT hay QueryClient cache của vai trò còn lại.

---

## F. Verification Matrix (G5.9)

| Check | Command | Actual result | Status | Ghi chú / Nguồn |
|---|---|---|---|---|
| Focused frontend G5 | `cd frontend && npx vitest run src/test/demo-page-ui.test.tsx src/test/battle-mode-modal.test.tsx src/test/demo-clock-freeze.test.tsx src/test/demo-live-adapter.test.ts src/test/demo-role-auth-isolation.test.tsx src/test/operator-actions.test.tsx src/test/resident-plan.test.tsx` | `7 passed (7)`, `30 passed (30)` (`2.56s`) | **PASS** | Gemini (G5) |
| Frontend ESLint | `cd frontend && npm run lint` | `0` errors, `0` warnings | **PASS** | Gemini (G5) |
| Frontend TypeScript | `cd frontend && npm run typecheck` | `next typegen && tsc --noEmit` — `0` errors | **PASS** | Gemini (G5) |
| Full frontend Vitest | `cd frontend && npm run test` | `22 passed (22)`, `92 passed (92)` (`5.34s`) | **PASS** | Gemini (G5) |
| Default Turbopack production build | `cd frontend && npm run build` | Next.js 16.4.6 Turbopack, compiled `2.6s`, TypeScript `6.2s`, `18/18` routes | **PASS** | Gemini (G5) |
| Source search (demo/replay/incident/legacy links) | `grep -rn 'components/demo\|lib/demo\|replayAdapter\|/demo/traces/\|/api/v1/demo/replay\|/api/v1/demo/incidents\|href="/resident\|href="/operator\|href="/login\|href="/demo' frontend/src/ --exclude-dir=test` | `0` kết quả trong mã ứng dụng (chỉ còn 2 dòng khai báo type sinh tự động trong `schema.d.ts` không được sửa ở G5) | **PASS** | Gemini (G5) |
| Docs check & Git diff hygiene | `.local/phase01-backend/bin/python scripts/check_docs.py && git diff --check` | `Checked 50 md files, 131 internal links` (`doc-check PASS`), `0` diff whitespace errors | **PASS** | Gemini (G5) |
| Runtime browser smoke (13 bước) | `which google-chrome chromium chromium-browser playwright` | `NO_BROWSER_EXECUTABLE` (không có trình duyệt cài sẵn trong sandbox; không cài thêm dependency mới) | **NOT_RUN** | Blocker môi trường sandbox |
| Backend full (`1123 passed`), Simulator (`180 passed`), Ruff, OpenAPI | — | Baseline G4 v1/v2 **PASS** (backend/simulator không đổi trong G4 v2 và G5) | **NOT_RUN** | `NOT_RERUN — backend unchanged` (Tech Lead nghiệm thu G4 v1/v2 @ `778457f` / `a7feeb9`) |
| PostgreSQL CI, Docker, Live LLM | — | Không thuộc phạm vi chạy cục bộ sandbox | **NOT_RUN** | — |

---

## G. Test Rationalization (G5.8)

### 1. KEEP (13 tệp giữ nguyên trọng tâm, cập nhật đường dẫn import khi cần)
- `api-client.test.ts`, `auth-gate.test.tsx`, `change-booking.test.tsx`, `chat-resume.test.tsx` (cập nhật assertion nút `onOpenBook` thay cho link `/resident/book` đã retire), `copilot.test.tsx` (bổ sung `getSession`/`clearSessionIfCurrent` vào mock cho `useSessionScope`), `load-chart.test.tsx`, `negotiation-card.test.tsx`, `not-implemented.test.tsx`, `power-tiers.test.tsx`, `session-401.test.ts`, `voice-session-isolation.test.tsx`, `ws-client.test.ts`, `s9-station-fixture.ts`.
- `battle-mode-modal.test.tsx` (`4` tests), `demo-live-adapter.test.ts` (`9` tests — bỏ 2 assertion gọi `injectLiveDemoIncident` đã retire), `demo-role-auth-isolation.test.tsx` (`3` tests — bỏ unit test `mapBookingToDemoHeroSpec` chỉ phục vụ clone sang Replay), `demo-scene.test.ts` (`3` tests — đổi `sourceKind: "live"`).

### 2. MIGRATE (6 tệp chuyển sang kiến trúc hợp nhất)
- `demo-page-ui.test.tsx` -> kiểm chứng đầu-cuối canonical `HomePage` (`/`) + 9 hành vi hồi quy G5.8 + G4 v2 R1/R2-A + redirect các route cũ.
- `demo-clock-freeze.test.tsx` (`8` tests) -> chuyển sang `OperatorControlPanel` & `lib/interactive/*`, giữ trọn bộ kiểm thử lease/watchdog/logout/busy/15s freshness/midnight rollover (bỏ test `C5: Replay mode` đã loại bỏ).
- `demo-backend-status.test.tsx` -> xác minh `BackendStatusBanner` không chạy global health check trên `/` và `/demo`.
- `operator-actions.test.tsx` -> chuyển sang `OperatorApprovalsView` (duyệt `operator_review` & khoá read-only `resident_consent`).
- `blocked-load-more.test.tsx` -> chuyển sang kiểm tra tab Guard chặn và Nhật ký quyết định trong `OperatorApprovalsView`.
- `resident-plan.test.tsx` -> chuyển sang `ResidentPlanView` (lịch hiện tại, hàng chờ, huỷ lịch, block nesting của `Notice`).

### 3. RETIRE (5 tệp loại bỏ cùng lý do rõ ràng)
- `demo-replay-adapter.test.ts`: chỉ kiểm thử `replayAdapter.ts` và gói static trace `.json.gz` đã loại bỏ khỏi production UI.
- `operator-map.test.tsx`: chỉ kiểm thử trang bản đồ 2D `/operator/map` đã retire.
- `resident-map.test.tsx`: chỉ kiểm thử trang bản đồ 2D `/resident/map` đã retire.
- `site-map.test.tsx`: chỉ kiểm thử component bản đồ 2D `SiteMap` đã retire.
- `simulation-policies.test.tsx`: chỉ kiểm thử trang benchmark cũ `/operator/simulation` đã retire (chọn động policy registry nay được bao phủ bởi `battle-mode-modal.test.tsx`).

### 4. New Regression Coverage (G5.8 — tích hợp gọn trong `demo-page-ui.test.tsx` & `demo-backend-status.test.tsx`)
1. `/` hiển thị `InteractiveShowcase` Live-only trực tiếp.
2. `0` lượt fetch `/demo/traces/` hay `/api/v1/demo/replay` khi khởi động lẫn khi mất kết nối (`4401`).
3. Chuyển đổi vai trò Cư dân ↔ Ban quản lý giữ nguyên 1 Live WebSocket duy nhất (`sockets.length === 1`, `close` không bị gọi).
4. Form đặt lịch Cư dân (`ResidentBookingForm`) dùng đúng `Bearer res-g5-jwt` và gửi thật `POST /api/v1/resident/quotes` -> `POST /api/v1/resident/bookings`.
5. Phê duyệt Ban quản lý (`OperatorApprovalsView`) dùng đúng `Bearer op-g5-jwt` qua `PATCH /api/v1/operator/approvals/{id}`.
6. Đóng băng & nhả đồng hồ Cư dân (`POST`/`DELETE /api/v1/demo/clock/holds` bằng `Bearer res-g5-jwt`) không regression.
7. Battle Mode chỉ xuất hiện ở Ban quản lý, bị khoá trước khi Live WS verified (R1), đóng khi 4401 và không tự mở lại sau re-login (R2-A), ẩn ở Cư dân.
8. Các route cũ `/demo`, `/login`, `/resident`, `/operator` đều gọi `redirect("/")` mà không dựng ứng dụng riêng.

---

## H. Scope Verification

Xác nhận **0 thay đổi mới trong G5** đối với mọi vùng cấm:
- Backend (`src/**`), Optimizer, Simulator core, Safety Guard, AI-1/AI-4, Live Runtime, Station clock backend, Battle backend service, Backend auth contracts: **không đổi**.
- API endpoints & OpenAPI (`frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`): **không đổi**.
- Config scenarios/workloads/policies (`config/**`), Dependencies/lockfiles (`package.json`, `package-lock.json`, `pyproject.toml`), CI/CD (`.github/**`), Docker, Benchmark/historical evidence (`eval/evidence/**`), DB migrations (`migrations/**`): **không đổi**.
- Renderer 3D (`DualCanvasRenderer.ts`, `StationScene3D.ts`, `sceneLayout.ts`, `sharedAssets.ts`): **giữ nguyên thuật toán render và animation** (chỉ di chuyển vị trí sang `components/station/engine/` và cập nhật đường dẫn import contract).

---

## I. Remaining Limitations & G6 Backlog

- **Browser E2E smoke:** `NOT_RUN` trong G5 do sandbox không có Chrome/Chromium/Playwright executable; cần chạy smoke trên môi trường có trình duyệt thật khi nghiệm thu tổng thể hoặc ở G6.
- **G6 Cleanup Backlog (chủ đích giữ ngoài phạm vi G5):**
  1. Quyết định giữ hay loại bỏ backend endpoints legacy (`/api/v1/demo/replay`, `/api/v1/demo/incidents`), thư mục static traces `frontend/public/demo/traces/*.gz` (hiện production UI không còn phụ thuộc) và các script export replay tương ứng.
  2. Dọn các helper/component legacy không còn route nào gọi (`frontend/src/components/auth/AuthGate.tsx`, `frontend/src/lib/booking/draft.ts`, `frontend/src/lib/api/queries.ts` các mục thừa) nếu không còn test nào cần.
  3. Tinh gọn tài liệu tổng thể (`README.md`, `ARCHITECTURE.md`), backend tests lịch sử và eval/evidence theo phạm vi G6.
- **Trạng thái bàn giao:** Đã nhả khoá chỉnh sửa tại [HANDOFF.md](HANDOFF.md) §1.9 (`HANDOFF_READY`). Dừng tại **G5**, chờ Tech Lead nghiệm thu độc lập.

---

## G5 v2 — Targeted Remediation R1–R8

### A. Implementation Status

- **Ngày:** 2026-12-03
- **Vai trò triển khai:** Senior Implementation Engineer (Gemini)
- **Repository / Nhánh / Local HEAD:** `/home/lehieu/Projects/P-019` · `feature/demo-showcase` · `bb8c4a9` (working tree G5 v1 + G5 v2 chưa commit; không commit/push/merge/reset)
- **Baseline đối chiếu:** Tech Lead nghiệm thu độc lập **G5 v1** tại mirror commit `74d667e` (đối chiếu G4 v2 `a7feeb9`) — kiến trúc Unified Interactive Showcase và phạm vi **APPROVED**, verdict **REMEDIATION_REQUIRED** cho 8 findings frontend **R1–R8** (4 independent regression probes FAIL).
- **Trạng thái G5 v2:** **`G5_V2_IMPLEMENTATION_COMPLETE` · `READY_FOR_INDEPENDENT_REVIEW` · `HANDOFF_READY`** (đã đóng đủ R1–R8, dừng tại G5 v2, không mở rộng sang G6).

### B. Remediation Matrix (R1–R8)

| ID | Mức độ | Vấn đề từ nghiệm thu G5 v1 | File đã sửa | Hành vi sau G5 v2 | Kiểm thử hồi quy (Vitest) |
|---|---|---|---|---|---|
| **R1** | P1 | Quan sát chỉ đọc (Operator "Trạm & Lịch", Resident "Lịch sạc"/"Thông báo"/"Hồ sơ") và Battle Mode giữ clock hold làm đóng băng Primary Live Runtime | `OperatorControlPanel.tsx`, `ResidentPhonePanel.tsx`, `InteractiveShowcase.tsx`, `OperatorApprovalsView.tsx`, `ResidentPlanView.tsx`, `ResidentNotificationsView.tsx` | Mặc định mở tab chỉ đọc (`station` cho Operator, `plan` cho Resident) **không tạo clock hold**. Chỉ acquire hold cho quy trình tương tác (`copilot`, `approvals` tab `pending`, Resident `chat`, `book`, mở `ChangeBookingDialog`/huỷ lịch, phản hồi HITL/thương lượng, hoặc khi `interactionBusy`). Chuyển về tab chỉ đọc hoặc mở `Battle Mode` (`battleOpen`) lập tức giải phóng hold; giữ nguyên toàn bộ bất biến lease G2 v3. | `demo-clock-freeze.test.tsx` (`C3/C4`, `R1` probe), `demo-page-ui.test.tsx` |
| **R2** | P1 | `ResidentBookingForm.tsx` cho phép gửi `arrival_time` sau `deadline` (hoặc khoảng sạc < 15 phút) | `ResidentBookingForm.tsx` | Tự động đẩy `deadlineSlot` sau `arrivalSlot` (kể cả qua nửa đêm sang `dayOffset: 1`, mặc định +30p DC / +60p AC, tối thiểu 15p) khi đổi `arrivalSlot`, `mode` hoặc `zone`; kiểm tra lại chặt bằng mốc ISO theo giờ trạm (`clockRef`) trước khi bật nút submit và trong `handleSubmitQuote`, không bao giờ gửi `arrival_time >= deadline`. | `demo-page-ui.test.tsx` (`R2` probe: 20:00 → 20:30→22:30 auto-adjust 23:00; 23:30→00:00 ngày mai) |
| **R3** | P1 | `ChangeBookingDialog.tsx` cho phép bấm Đóng (`✕`) hoặc "Giữ lịch cũ" khi `POST .../quotes` hoặc `PATCH` đang pending | `ChangeBookingDialog.tsx`, `ResidentPlanView.tsx`, `OperatorApprovalsView.tsx`, `ResidentNotificationsView.tsx`, `ResidentBookingForm.tsx` | Khoá nút Đóng (`✕`), "Giữ lịch cũ", input `socTarget`/`deadline`, nút submit khi `busy = quoteMutation.isPending \|\| applyMutation.isPending`; guard `handleClose`/`handleQuote`/`handleApply` chống đóng sớm & double-submit; giữ nguyên dialog mở trên `409 proposal_expired`; khoá chuyển sub-tab/huỷ khi mutation pending trên các view khác. | `change-booking.test.tsx` (`R3` probe), `operator-actions.test.tsx` |
| **R4** | P1 | `ResidentBookingForm.tsx` thiếu hiển thị `alternatives` khi `feasible=false` và thiếu thông báo `certainty="conditional"` | `ResidentBookingForm.tsx` | Dùng nhãn trung thực `"Ước tính kịp giờ lấy xe"` (không phải SLA), hiển thị `reasons`, `assumptions`, `queue_position`, `slack_minutes`; hiển thị rõ hộp `data-testid="proposal-conditional"` với số `approvals_pending_for_booking` và `approvals_pending_for_others` (không lộ PII xe khác); khi `feasible=false` hiển thị toàn bộ `alternatives` cùng nút `"Áp dụng để tính lại"` điền lại form và buộc re-quote (không bao giờ tự confirm). | `demo-page-ui.test.tsx` (`R4` probe: `feasible=false` + `"Giảm mục tiêu xuống 60%"` + `certainty="conditional"`) |
| **R5** | P2 | `ResidentPlanView.tsx` thiếu tiến độ sạc thực tế từ `GET /api/v1/resident/session` (`progress`, `soc_estimate`) | `ResidentPlanView.tsx` | Hiển thị khu vực tiến độ sạc tách bạch: `SOC lúc đăng ký`, `SOC hiện tại ước tính` (`soc_estimate` — hiển thị `"Chưa có dữ liệu"` khi `null`, tuyệt đối không giả `0%`), `SOC mục tiêu`, `Điện đã lấy từ lưới` (`progress.delivered_grid_kwh`, không gán nhầm là điện vào pin), `Điện dự kiến vào pin`, giờ cắm sạc, đầu nối/hàng chờ và `planned_end`. | `resident-plan.test.tsx` (`R5`: `soc_estimate=54.5`, `delivered_grid_kwh=12.4`, và case `null`) |
| **R6** | P2 | `OperatorApprovalsView.tsx` cắt cứng `.slice(0, 15)` và bỏ phân trang cursor (`next_cursor`, `has_more`) cho Guard-blocked & Decision Log | `OperatorApprovalsView.tsx` | Khôi phục nút `"Tải thêm"` phân trang theo `before: next_cursor` cho cả tab `Guard chặn` và `Nhật ký`, chống trùng theo `entry_id ?? seq`, neo theo `firstPage.next_cursor` mới nhất để khi trang đầu làm mới không dùng cursor cũ bỏ sót mục. | `blocked-load-more.test.tsx` (`R6`: cursor `10 → 8`, refresh trang đầu `12`, tải thêm dùng `before: 12` không dùng `8` + phân trang `decision-log`) |
| **R7** | P2 | Dữ liệu quan sát chỉ đọc không tự làm mới khi Live Runtime đang chạy | `OperatorStationView.tsx`, `OperatorApprovalsView.tsx`, `ResidentPlanView.tsx`, `ResidentNotificationsView.tsx` | Bật `refetchInterval: liveReady ? 4000 : false` (`refetchIntervalInBackground: false`, dừng khi đang tương tác/unmount, không tạo thêm WebSocket thứ 2); phân tách rõ trạng thái `Đang tải`, `Trống`, `Lỗi + Thử lại`, và cảnh báo dữ liệu cũ khi `!liveReady`. | `resident-plan.test.tsx` (`R7`: live refresh 50.0% → 62.5% sau 4s và dừng khi unmount) |
| **R8** | P2 | `ResidentNotificationsView.tsx` không hiển thị rõ kết quả sau khi trả lời HITL (`approved` vs `executed`) và thiếu chi tiết tác động | `ResidentNotificationsView.tsx`, `OperatorApprovalsView.tsx` | Lưu và hiển thị banner kết quả `data-testid="resident-hitl-outcome"` phân biệt đủ 5 trạng thái: `approved + executed=true` (thực thi thành công), `approved + executed=false` (Guard chặn kiểm tra an toàn lần 2 — không áp dụng), `approved + executed=null` (đang chờ trạm xác nhận), `rejected` (từ chối), `expired` (hết hạn); hiển thị đủ `current_power_kw → power_kw`, `effective_from–effective_until`, `command.reason`. Đồng bộ tương tự cho `OperatorApprovalsView.tsx`. | `resident-plan.test.tsx` (`R8`: đủ 5 case Resident), `operator-actions.test.tsx` (`R8`: `executed=false` & `executed=null`) |

### C. Verification (G5 v2)

| Check | Command | Actual result | Status | Ghi chú / Nguồn |
|---|---|---|---|---|
| Frontend ESLint | `cd frontend && npm run lint` | `0` errors, `0` warnings | **PASS** | Gemini (G5 v2) |
| Frontend TypeScript | `cd frontend && npm run typecheck` | `next typegen && tsc --noEmit` — `0` errors | **PASS** | Gemini (G5 v2) |
| Full frontend Vitest | `cd frontend && npm run test` | **`22 passed (22)`, `99 passed (99)`** (`5.85s`, tăng +7 test hồi quy R1–R8 so với 92 ở G5 v1) | **PASS** | Gemini (G5 v2) |
| Default Turbopack production build | `cd frontend && npm run build` | Next.js 16.4.6 Turbopack, compiled `1845ms`, TypeScript `5.0s`, `18/18` routes | **PASS** | Gemini (G5 v2) |
| Docs check & Git diff hygiene | `.local/phase01-backend/bin/python scripts/check_docs.py && git diff --check` | Chạy sau khi hoàn tất báo cáo & HANDOFF (`doc-check PASS`, `0` diff whitespace errors) | **PASS** | Gemini (G5 v2) |
| Runtime browser smoke | — | `NO_BROWSER_EXECUTABLE` (không có Chrome/Chromium/Playwright trong sandbox; không cài dependency mới) | **NOT_RUN** | Blocker môi trường sandbox |
| Backend full (`1123`), Simulator (`180`), Ruff, OpenAPI | — | Baseline G4 v1/v2 **PASS**; không đổi backend/simulator/OpenAPI trong G5 v1 & G5 v2 | **NOT_RUN** | `NOT_RERUN — backend unchanged` |

### D. Scope Verification (G5 v2)

Xác nhận **0 thay đổi** đối với mọi vùng cấm:
- Backend (`src/**`), Simulator core, Optimizer, Safety Guard, AI-1/AI-4, API/OpenAPI (`frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`), `config/**`, `package.json`/`package-lock.json`/`pyproject.toml`, `.github/**`, Docker, `eval/evidence/**`, `migrations/**`, 3D renderer (`components/station/engine/*`): **không đổi**.
- Không khôi phục Replay/Experiment Mode hay dashboard route độc lập; không mở rộng sang G6; không commit/push/merge/reset.

### E. Remaining Limitations

- **Browser E2E smoke:** tiếp tục `NOT_RUN` (`NO_BROWSER_EXECUTABLE` trong sandbox); cần chạy smoke trình duyệt thật ở bước kiểm thử tích hợp/nghiệm thu cuối khi có môi trường browser.
- **G6 Cleanup Backlog:** giữ nguyên như phần I ở trên, không thực hiện trong G5 v2.

### F. Handoff

- Đã nhả khoá chỉnh sửa tại [HANDOFF.md](HANDOFF.md) §1.9 ở trạng thái **`HANDOFF_READY`**.
- Dừng tại **G5 v2**, bàn giao Tech Lead nghiệm thu độc lập R1–R8.
