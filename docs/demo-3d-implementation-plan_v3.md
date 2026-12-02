# Kế Hoạch Triển Khai v2: ChargePilot Experience — 3D Digital Twin & Battle Mode (`/demo`)

> **Trạng thái:** Bản v2 — Đã cập nhật trọn vẹn điều kiện phê duyệt của Tech Lead (`APPROVED WITH CONDITIONS`) và tối ưu tái sử dụng tài sản sẵn có trong repo (chưa bắt đầu viết code ứng dụng).  
> **Phạm vi:** Tuyến tách biệt hoàn toàn `/demo` trên `frontend/` + 1 script xuất trace đọc-chỉ (`scripts/export_demo_traces.py`, không sửa lõi mô phỏng).  
> **Bất biến được bảo toàn:** Không sửa đổi thuật toán tối ưu (`src/optimizer/`), Physical Guard (`src/guard/`), cấu hình cố định `config/station.yaml` (`ADR-010`), hay module AI-4 Copilot (`src/services/copilot/`).

---

## 1. Tổng quan, 3 Trụ cột Demo & Nguyên tắc Cốt lõi

### 1.1 Mục tiêu thực sự của buổi trình diễn (3–5 phút)
Mục tiêu không chỉ là dựng một bãi sạc 3D đẹp, mà là **chứng minh trực quan giá trị điều phối của ChargePilot** trước ban giám khảo qua 3 trụ cột liền mạch trên cùng một 3D Scene Engine:

| Trụ cột | Câu hỏi giám khảo cần thấy câu trả lời | Thành phần hiển thị |
|---|---|---|
| **1. Resident Experience** | ChargePilot giúp cư dân đặt lịch, tối ưu chi phí và xử lý xung đột dễ dàng ra sao? | 1 Nhân vật chính (*Hero Persona*, vd: *Nguyễn Minh Anh · VF8 · 52% → 85% trước 06:30*) sống trong luồng xe nền có seed cố định + Khung chat/đặt lịch trượt bên phải. |
| **2. Operator Digital Twin** | Trạm điều phối tải lưới `106 kW` và phản ứng với sự cố thật như thế nào? | Cảnh 3D 4 cổng chuẩn `ADR-010` + HUD tải lưới thời gian thực + nút bơm sự cố thật (`connector_fault`, `power_limit_change`). |
| **3. Battle Mode (P0)** | Tại sao bộ tối ưu `M3a` vượt trội hơn sạc đến trước dùng trước (`B0` FCFS)? | **2 cảnh 3D chạy song song** trên **cùng kịch bản, cùng seed, cùng giới hạn `106 kW` và cùng sự cố**: trái = `B0 (FCFS)`, phải = `M3a (ChargePilot)`, đối chiếu trực tiếp bảng KPI chuẩn `MT1–MT6`. |

### 1.2 4 Nguyên tắc bất di bất dịch (từ Review Tech Lead)
1. **Một nguồn sự thật duy nhất (No Frontend Simulator):** Tuyệt đối **không** viết logic phân bổ công suất, tính giá hay hàng đợi giả phía frontend. Frontend chỉ là lớp **biểu diễn trạng thái & hoạt ảnh** từ 2 nguồn chính thức:
   - `ReplayAdapter`: phát lại trace từng phút xuất trực tiếp từ Python `HybridSimulator` / `simulation_service.run_scenario`.
   - `LiveAdapter`: nối trực tiếp backend đang chạy qua REST + WebSocket.
   - Mọi màn hình luôn gắn nhãn nguồn minh bạch (`"Trực tiếp · Live Backend"` hoặc `"Replay từ Simulator · hybrid_evening"`), không bao giờ âm thầm chuyển sang giả lập mà giữ nhãn trực tiếp (`Q2`).
2. **Bảo toàn chuẩn `ADR-010`:** Ánh xạ chính xác **4 đầu nối hoạt động (`AC-01-1`, `AC-02-1`, `DC-01-1`, `DC-01-2`, trần lưới `106 kW`)** lên 4 ô sạc trung tâm của cảnh 3D; các ô đỗ xung quanh chỉ là bối cảnh khu dân cư tĩnh.
3. **Tách biệt trạng thái vật lý và trạng thái cấp điện:** Công suất `0 kW` **không** đồng nghĩa cổng trống; xe đạt pin mục tiêu (`finished`) vẫn chiếm cổng cho tới khi simulator báo rời cổng.
4. **3D Engine tái sử dụng đa màn hình:** Xây dựng engine độc lập với UI, khởi tạo được 1 hoặc 2 instance với 2 bộ trạng thái khác nhau và giải phóng sạch tài nguyên (`dispose()`) khi reset.

---

## 2. Kiến trúc Data-Driven & Tái sử dụng Hệ thống Hiện có

### 2.1 Sơ đồ kiến trúc tổng thể

```text
           Python Simulator / Backend (1 nguồn sự thật)
                               │
                 Snapshot + Minute Event Trace
                               │
                     DemoDataAdapter
              ┌────────────────┴────────────────┐
        ReplayAdapter                      LiveAdapter
   (JSON trace từ Python)              (REST + WebSocket)
              └────────────────┬────────────────┘
                               │
                   Snapshot Diff Detector
            (Tự sinh Thought Bubbles & Event Toasts)
                               │
          ┌────────────────────┼────────────────────┐
          ▼                    ▼                    ▼
  Resident Experience    Operator View         Battle Mode
    (3D + Drawer)          (3D + HUD)        (B0 vs M3a + KPI)
          └────────────────────┼────────────────────┘
                               ▼
                 Shared 3D Scene Engine (Three.js)
  ┌──────────────┬───────────────┬──────────────┬──────────────┐
  │ StationScene │ VehicleManager│ ChargerManager│ Camera/Anim  │
  └──────────────┴───────────────┴──────────────┴──────────────┘
```

### 2.2 Kế thừa `index.html` + 4 Tối ưu iGPU + Tối ưu Battle Mode trên Intel UHD 620
Chuyển thể trực tiếp nguyên mẫu `index.html` của đồng đội (VF3/VF8/VF9 với vòm bánh xe, lốp lathe, dây sạc cong `CatmullRomCurve3`, phòng điện, trạm biến áp, chung cư có cầu thang zic-zac, `CSS2DRenderer`) sang module Three.js + TypeScript thuần trong `frontend/src/components/demo/engine/`:

| # | Tối ưu bắt buộc | Chi tiết áp dụng |
|---|---|---|
| 1 | **Tắt post-processing nặng** | Bỏ `EffectComposer` 4x MSAA và `GTAOPass`; render trực tiếp `renderer.render(scene, camera)`. |
| 2 | **Hạ shadow map** | Giảm `sun.shadow.mapSize` từ `4096×4096` → **`1024×1024`** (chế độ đơn) và **`512×512`** hoặc bóng tiếp xúc phẳng ở chế độ Battle Mode. |
| 3 | **Bỏ `pointermove` raycasting** | Chỉ chạy raycaster khi `pointerup` (click thực sự). |
| 4 | **Giới hạn `pixelRatio`** | Khóa cứng `Math.min(window.devicePixelRatio, 1.25)` (chế độ Battle Mode khóa `1.0`). |
| 5 | **Single-Canvas Split-Screen (`setScissor`) + Shared Geometry Cache** | Ở Battle Mode, dùng **1 `WebGLRenderer` duy nhất** chia 2 viewport trái/phải bằng `setScissor`/`setViewport` và dùng chung `BufferGeometry`/`Material` giữa 2 scene (`B0` và `M3a`) — giảm ~40–50% VRAM & overhead trên laptop Intel UHD 620 / 7 GB RAM. |

### 2.3 Tái sử dụng trực tiếp tài sản đã có trong repo
Thay vì viết mới song song, `/demo` tái sử dụng trực tiếp các thành phần đã kiểm chứng của dự án:

| Tài sản sẵn có trong repo | Vị trí | Cách tái sử dụng trong `/demo` |
|---|---|---|
| **5 kịch bản chính thức** (`hybrid_evening`, `hybrid_power_drop`, `connector_failure`, `peak_evening`, `power_drop`) | `config/scenarios/*.yaml` & `GET /api/v1/simulation/scenarios` | Dropdown chọn kịch bản cho Battle Mode & Replay, đảm bảo seed cố định và số liệu khớp báo cáo đánh giá. |
| **Registry chiến lược & KPI chuẩn `MT1–MT6`** | `GET /api/v1/simulation/policies`, `GET /api/v1/simulation/benchmark`, `KpiReport`, `ViolationCounts` (`src/models/simulation.py`) | Màn hình đối chiếu cuối Battle Mode (`B0` vs `M3a`) dùng đúng công thức `on_time_rate`, `wait_mean/p90`, `energy_cost_vnd`, `power_limit_violations = 0` giống hệt màn S8. |
| **API bơm sự cố sẵn có** | `POST /api/v1/simulation/incidents` (`src/api/simulation.py`) | Gắn trực tiếp vào nút bấm sự cố trong Operator View (`connector_fault`, `connector_restored`, `power_limit_change`). |
| **Trạng thái trạm & đơn sạc thật** | `GET /api/v1/operator/station`, `GET /api/v1/operator/bookings`, WS `station_snapshot` | Đầu vào trực tiếp cho `LiveAdapter`. |
| **Component HUD & biểu đồ trạm** | `frontend/src/components/station/PowerTiers.tsx`, `LoadChart.tsx`, `status.tsx` | Tái sử dụng cho thanh tải lưới `kW` và biểu đồ công suất so sánh trong Battle Mode. |
| **WebSocket client có tự kết nối lại** | `frontend/src/lib/ws/client.ts` (`ReconnectingSocket`) | Làm lớp kết nối cho `LiveAdapter`. |
| **Render trực tiếp `<ChatPanel />` thay cho `<iframe>`** | `frontend/src/components/resident/ChatPanel.tsx` | Đặt trực tiếp trong slide-over drawer (~32% chiều rộng) thay vì nhúng same-origin `<iframe>` `/resident`: **loại bỏ xung đột `sessionStorage`**, chia sẻ React Query cache mượt, và tiết kiệm ~150–250 MB RAM trên máy thuyết trình. |

---

## 3. Quy tắc Nghiệp vụ Bắt buộc (Vật lý, Thời gian, Sự cố & Nhân vật)

### 3.1 Phân biệt Trạng thái Vật lý (Chiếm cổng) vs Trạng thái Cấp điện (`kW`)
Ánh xạ trung thực theo `src/models/station.py` (`ConnectorStatus`):

| Trạng thái xe (`physicalState`) | Chiếm dụng cổng 3D? | Nhận điện (`powerKw > 0`)? | Hành vi 3D bắt buộc |
|---|---|---|---|
| `queued` | Không (đứng ở làn chờ) | Không | Xếp hàng ở làn chờ, hiện icon `⏳`. |
| `driving_in` | Đang di chuyển vào ô | Không | Chạy theo waypoint cố định từ làn chờ vào ô, hiện vệt dẫn đường. |
| `plugged_charging` | **Có** | **Có** | Cắm dây cong, xung điện chạy theo tỷ lệ `powerKw / maxPowerKw`. |
| `plugged_paused` (`throttled` / chờ giá thấp điểm) | **Có** | Không (`0 kW`) | Xe **vẫn đứng nguyên trong ô**, dây vẫn cắm nhưng không có xung điện, icon `💸` hoặc `⏳`. |
| `plugged_finished` (`finished`) | **Có** | Không (`0 kW`) | Xe **KHÔNG tự biến mất** khi đạt pin mục tiêu; đứng nguyên trong ô với icon `✅` cho tới khi backend/trace giải phóng cổng (`dc_unplug_delay_minutes: 5` hoặc cư dân rời đi). |
| `driving_out` | Đang rời ô | Không | Rút dây sạc, chạy theo waypoint ra cổng thoát rồi giải phóng ô. |

### 3.2 Chiến lược Thời gian (Không bẻ logic từng phút của Simulator)
- **Trong Replay Mode & Battle Mode (P0):**
  - Trace được ghi lại theo **độ phân giải từng phút (`step_minutes = 1`)** từ chính vòng lặp `simulation_service.run_scenario` → bảo toàn 100% các sự kiện chen giữa (xe đến lúc `17:03`, sạc xong lúc `17:06`, rời cổng `17:08`, sụt áp `17:12`).
  - Cung cấp **Timeline Scrubber**: `Play / Pause`, tốc độ phát lại **`1x / 10x / 60x / 120x`**, và **kéo tua tự do** về bất kỳ phút nào để giải đáp Q&A cho giám khảo.
- **Trong Live Mode (P1):**
  - Đồng bộ theo đồng hồ thực của `StationRuntime` qua WebSocket; không ép nhảy lát 15 phút làm bỏ qua sự kiện từng phút hay làm lệch TTL phê duyệt (`approval_ttl_minutes: 15`).

### 3.3 Tách biệt Sự cố Lưới điện với Thời tiết
- Các sự cố kỹ thuật (`connector_fault`, `connector_restored`, `power_limit_change`) là hành động nghiệp vụ độc lập, dùng thẳng cơ chế `Incident` có sẵn của simulator.
- Thời tiết (mưa) nếu bổ sung ở P2 chỉ mang tính trang trí thị giác thuần túy — **không** ghép giả định "mưa → tự giảm công suất lưới".

### 3.4 Nhân vật chính + Xe nền có Seed cố định
- **Phiên bản đầu (P0–P1):** Tập trung **1 Nhân vật chính** (*Hero Persona*, đi qua luồng đặt lịch/chat AI thật ở Live Mode, hoặc được đánh dấu nổi bật bằng Plumbob ở Replay Mode) sống giữa luồng xe nền được sinh từ kịch bản có **seed cố định** (đảm bảo Battle Mode so sánh công bằng hai chiến lược trên cùng tập xe đầu vào).
- Không tốn thời gian xử lý chuyển đổi qua lại 3–5 Resident JWT ở P0/P1 (đưa về P2 nếu thực sự cần).

---

## 4. Hợp đồng Dữ liệu v2 (`frontend/src/lib/demo/contract.ts`)

Định nghĩa tách rõ trạng thái vật lý, nguồn dữ liệu, và hỗ trợ đồng thời 1 scene đơn lẫn 2 scene Battle Mode:

```ts
export type LiveConnectorId = "AC-01-1" | "AC-02-1" | "DC-01-1" | "DC-01-2";
export type SceneBayId = "AC-01" | "AC-02" | "DC-01-A" | "DC-01-B";
export type ConnectorStatus = "idle" | "charging" | "throttled" | "finished" | "fault";
export type VehicleModelCode = "VF3" | "VF8_NEW_2026" | "VF9_123";
export type DataSourceKind = "replay" | "live";

export type VehiclePhysicalState =
  | "queued"
  | "driving_in"
  | "plugged_charging"
  | "plugged_paused"
  | "plugged_finished"
  | "driving_out";

export interface ThoughtBubble {
  icon: "🔋" | "⏳" | "⚡" | "💸" | "✅" | "⚠️" | "🚨";
  label: string;
}

export interface DemoBayState {
  connectorId: LiveConnectorId;
  sceneBayId: SceneBayId;
  zone: "AC" | "DC";
  status: ConnectorStatus;
  occupiedBookingId: string | null;   // Tách riêng khỏi powerKw: 0 kW ≠ cổng trống!
  powerKw: number;
  maxPowerKw: number;                 // 11 (AC) hoặc 60 (DC)
}

export interface DemoVehicleState {
  bookingId: string;
  residentId: string;
  isHero: boolean;                    // True cho Nhân vật chính (gắn Plumbob + Camera follow)
  displayName: string;
  vehicleModel: VehicleModelCode;
  paintHex: number;
  zone: "AC" | "DC";
  connectorId: LiveConnectorId | null;
  physicalState: VehiclePhysicalState;
  socNowPct: number;
  socTargetPct: number;
  powerKw: number;
  deadlineIso: string;
  atRisk: boolean;
  thoughtBubble?: ThoughtBubble;
}

export interface DemoWorldSnapshot {
  sourceKind: DataSourceKind;         // Nhãn minh bạch bắt buộc (Q2)
  scenarioId?: string;
  policyId: string;                   // "B0" | "M2b" | "M3a" | "M3b"
  minuteIndex: number;                // Phút thứ mấy từ đầu kịch bản (dùng cho Scrubber)
  stationNowIso: string;              // Khớp StationOverview.state.timestamp
  gridInputKw: number;
  gridInputLimitKw: number;           // 106 kW (hoặc mức sau sự cố power_limit_change)
  utilizationPct: number;
  bays: DemoBayState[];               // Đúng 4 cổng ADR-010
  queueBookingIds: string[];
  vehicles: DemoVehicleState[];
  activeEvents: string[];             // Sự cố đang kích hoạt tại phút này
}

export interface DemoKpiSummary {
  onTimeRate: number;                 // MT1
  waitMeanMinutes: number;            // MT2
  waitP90Minutes: number;             // MT2
  energyCostVnd: number;              // MT3
  deliveredEnergyKwh: number;
  powerLimitViolations: number;       // MT4 (mục tiêu = 0)
  appliedConstraintViolations: number;
  blockedCommands: number;            // MT6
}

export interface ReplayTraceBundle {
  schemaVersion: "1";
  scenarioId: string;
  scenarioName: string;
  seed: number;
  policyId: string;
  stepMinutes: 1;
  frames: DemoWorldSnapshot[];
  finalKpis: DemoKpiSummary;
}

export interface BattleComparisonBundle {
  scenarioId: string;
  scenarioName: string;
  seed: number;
  left: ReplayTraceBundle;            // B0 (FCFS)
  right: ReplayTraceBundle;           // M3a (ChargePilot Optimizer)
}

export interface DemoDataAdapter {
  readonly kind: DataSourceKind;
  getCurrentSnapshot(): DemoWorldSnapshot;
  subscribe(listener: (snap: DemoWorldSnapshot, events: DemoUiToast[]) => void): () => void;
  reset(): Promise<void> | void;
  dispose(): void;
}
```

**Snapshot Diff Detector (Client-side):** Một hàm thuần `detectSnapshotDiff(prev, curr)` nằm ở tầng adapter so sánh 2 frame liên tiếp để tự động sinh `ThoughtBubble` (`⏳ Xếp hàng`, `⚡ Đang sạc`, `💸 Chờ giá thấp điểm`, `✅ Đầy pin — chưa rút`, `🚨 Trụ lỗi`) và `DemoUiToast` 2 dòng mà **không cần backend thêm loại event mới**.

---

## 5. Phân loại Ưu tiên (P0 / P1 / P2) & Lộ trình Triển khai

### 5.1 Ma trận Ưu tiên

| Mức độ | Tính năng |
|---|---|
| **P0 — Bắt buộc** | • Port `index.html` thành `StationScene3D` tái sử dụng + 4 tối ưu iGPU + `dispose()` sạch.<br>• Ánh xạ đúng 4 cổng `ADR-010` (`AC-01-1`, `AC-02-1`, `DC-01-1`, `DC-01-2`, `106 kW`).<br>• Xe đến → xếp hàng → vào cổng theo waypoint → sạc → giữ cổng khi `FINISHED` → rời cổng.<br>• `ReplayAdapter` chạy từ **Pre-baked Replay Traces** xuất trực tiếp từ Python `HybridSimulator` (`hybrid_evening`, `hybrid_power_drop`).<br>• **Battle Mode (`B0` vs `M3a`)** chạy 2 scene song song bằng Single-Canvas `setScissor` + bảng so sánh KPI `MT1–MT6` + Timeline Scrubber (`Play/Pause/1x/10x/60x`/tua) + nút Reset. |
| **P1 — Giá trị trải nghiệm cao** | • `LiveAdapter` nối Backend thật (`GET /api/v1/operator/{station,bookings}`, `ReconnectingSocket`, `POST /api/v1/simulation/incidents`).<br>• **Resident Experience Drawer** dùng trực tiếp `<ChatPanel />` + thẻ trạng thái Hero Car (không dùng `<iframe>`).<br>• 4 điểm nhấn *The Sims*: Plumbob đổi màu trên Hero Car, Glowing Road Guide Path, Thought Bubbles CSS2D, xung điện dây sạc theo `kW`.<br>• Camera bám theo Hero Car + nút Camera Reset + thông báo sự kiện 2 dòng kiểu *Cities: Skylines*. |
| **P2 — Chỉ làm nếu dư thời gian** | • Hiệu ứng mưa trang trí thuần túy (không gắn với giới hạn lưới).<br>• Chuyển đổi bầu trời ngày/đêm nâng cao & Radial Clock Dial kiểu *Genshin*.<br>• Chuyển đổi nhiều tài khoản cư dân & modal kiosk phức tạp. |

---

### 5.2 Checkpoint Đầu tiên (24 giờ — Kiểm chứng Kỹ thuật P0)
**Mục tiêu:** Giải tỏa sớm 2 rủi ro lớn nhất: **tích hợp dữ liệu thực (đúng nghiệp vụ vật lý)** và **khả năng chạy 2 scene Battle Mode mượt trên laptop demo Intel UHD 620**. Chưa làm Phone Drawer, thời tiết hay hiệu ứng cầu kỳ ở bước này.

**Cài đặt gói (1 gói duy nhất):**
- Trong `frontend/`: `npm install three @types/three` (Three.js thuần, không dùng `@react-three/fiber`).

**Các module xây dựng trong Checkpoint 24h:**
1. `frontend/src/lib/demo/contract.ts` — Hợp đồng dữ liệu v2 ở §4.
2. `frontend/src/components/demo/engine/`:
   - `sharedAssets.ts` — Cache dùng chung cho hình học & vật liệu VF3/VF8/VF9, trụ sạc, sân bãi.
   - `StationScene3D.ts` — Engine 3D tách biệt gồm `StationScene`, `VehicleManager`, `ChargerManager`, `CameraController`; nhận `applySnapshot(snap)` từ ngoài; có `reset()` và `dispose()`.
   - `DualCanvasRenderer.ts` — Quản lý 1 `WebGLRenderer` duy nhất hỗ trợ chế độ đơn (1 viewport) và chế độ Battle Mode (2 viewport qua `setScissor`).
3. `frontend/src/app/demo/page.tsx` — Trang thử nghiệm kỹ thuật cho phép bật chế độ đơn hoặc Battle Mode với 2 snapshot khác nhau + thanh đo FPS trực tiếp.

**Checklist nghiệm thu Checkpoint 24h (9/9 tiêu chí Tech Lead):**
- [ ] Đưa prototype 3D từ `index.html` vào `frontend/` (Next.js 16 / React 19) biên dịch xanh.
- [ ] Ánh xạ đúng 4 cổng `ADR-010` (`AC-01-1`, `AC-02-1`, `DC-01-1`, `DC-01-2`).
- [ ] Nhận `DemoWorldSnapshot` hoàn toàn từ bên ngoài (không tự tính logic sạc trong scene).
- [ ] Nhận diện đúng từng xe và cổng tương ứng (`occupiedBookingId`).
- [ ] Xe di chuyển mượt từ làn chờ vào cổng theo waypoint cố định khi đổi trạng thái.
- [ ] Xe ở trạng thái `plugged_finished` (`0 kW`) **vẫn chiếm cổng**, không tự biến mất hay cho xe khác đè lên.
- [ ] Khởi tạo và chạy đồng thời 2 scene (`B0` vs `M3a`) với 2 bộ trạng thái khác nhau trên cùng 1 trang.
- [ ] Kiểm tra hiệu năng thực tế trên máy demo (Intel UHD 620 / 7 GB RAM) đạt FPS ổn định (mục tiêu ≥ 30–45 FPS ở Battle Mode, ≥ 45–60 FPS ở chế độ đơn).
- [ ] Bấm Reset nhiều lần (≥ 10 lần liên tiếp) không báo lỗi console, không tăng số lượng WebGL context hay tích tụ bộ nhớ.

---

### 5.3 Giai đoạn P0 Hoàn chỉnh — Pre-baked Replay Traces & Battle Mode
**Backend (chỉ thêm script đọc-chỉ, không sửa lõi simulator):**
1. `scripts/export_demo_traces.py` — Chạy `simulation_service.run_scenario` cho `hybrid_evening` và `hybrid_power_drop` với 2 chiến lược `B0` và `M3a` (cùng seed cố định), ghi snapshot từng phút (`step_minutes = 1`) + `KpiReport` thật ra `frontend/public/demo/traces/{hybrid_evening,hybrid_power_drop}.battle.json` (~200–400 KB sau gzip).

**Frontend:**
2. `frontend/src/lib/demo/replayAdapter.ts` — `ReplayAdapter` đọc JSON trace tĩnh, hỗ trợ `Play / Pause / 1x / 10x / 60x / seek(minute)` và `detectSnapshotDiff`.
3. `frontend/src/components/demo/BattleView.tsx` — Giao diện chia đôi màn hình `B0 (FCFS)` | `M3a (ChargePilot)`, tái sử dụng `PowerTiers.tsx` & `LoadChart.tsx`, kèm bảng đối chiếu cuối kịch bản hiển thị `MT1–MT6` thật.
4. **Lợi ích thực chiến trên sân khấu:** Battle Mode khởi chạy **tức thì 0ms**, miễn nhiễm với mạng hội trường chập chờn hay cold-start của Render, trong khi 100% số liệu vẫn là kết quả xác thực từ Python simulator.

---

### 5.4 Giai đoạn P1 — Resident Experience, Operator Live Mode & 4 Điểm nhấn *The Sims*
1. `frontend/src/lib/demo/liveAdapter.ts` — Cài đặt `DemoDataAdapter` nối `GET /api/v1/operator/station`, `GET /api/v1/operator/bookings`, `ReconnectingSocket` (`/ws/operator`), `POST /api/v1/simulation/incidents`; giữ Operator JWT trong RAM để không đụng phiên cư dân.
2. `frontend/src/components/demo/ResidentDrawer.tsx` — Slide-over drawer (~32% chiều rộng bên phải) nhúng trực tiếp `<ChatPanel />` + thẻ tóm tắt Hero Car (*Nguyễn Minh Anh*) và trạng thái phê duyệt HITL.
3. `frontend/src/components/demo/engine/VisualEffects.ts` — Bổ sung 4 điểm nhấn trực quan *The Sims*:
   - **Rotating Plumbob** đổi màu (`Xanh` / `Vàng` / `Đỏ`) trên Hero Car.
   - **Glowing Road Guide Path** trên mặt đường khi xe được gán cổng.
   - **CSS2D Thought Bubbles** từ `detectSnapshotDiff`.
   - **Xung điện chạy dọc dây sạc `CatmullRomCurve3`** tỷ lệ theo `powerKw / maxPowerKw`.
4. `frontend/src/components/demo/DemoOverlays.tsx` — Floating Grid Load HUD, thanh sự cố Operator (`Sụt áp 65 kW`, `Lỗi DC-01-1`, `Khôi phục`), nút Camera Reset / Follow Hero Car, và thông báo 2 dòng kiểu *Cities: Skylines*.

---

### 5.5 Giai đoạn P2 — Tùy chọn nếu dư thời gian
- Hiệu ứng mưa trang trí thuần túy + bầu trời ngày/đêm nội suy mượt.
- Radial Clock Dial kiểu *Genshin* cho chế độ Replay/Live.
- Hỗ trợ chuyển đổi nhiều tài khoản cư dân.

---

## 6. Rủi ro & Biện pháp Kiểm soát (Risks & Mitigations)

| Rủi ro | Nguyên nhân | Biện pháp kiểm soát trong thiết kế v2 |
|---|---|---|
| **Lệch nguồn sự thật (Demo chạy khác Optimizer thật)** | Frontend tự viết logic chia tải giả. | **Loại bỏ hoàn toàn** simulator phía frontend; mọi frame đều đến từ Python trace (`ReplayAdapter`) hoặc Backend thật (`LiveAdapter`). |
| **Giật lag / tràn VRAM ở Battle Mode trên Intel UHD 620** | Chạy 2 WebGL context riêng + shadow 4K + `GTAOPass`. | Dùng **1 `WebGLRenderer` duy nhất + `setScissor`**, dùng chung `BufferGeometry`/`Material`, áp dụng đủ 4 tối ưu iGPU và preset `quality: "battle"` (`pixelRatio: 1.0`, shadow `512×512`). |
| **Sai nghiệp vụ chiếm dụng cổng (`0 kW` bị tưởng là trống)** | Chỉ kiểm tra `powerKw > 0` để vẽ xe trong ô. | Tách rõ `occupiedBookingId` và `powerKw` trong `DemoBayState`; giữ nguyên xe ở trạng thái `plugged_paused` & `plugged_finished` cho tới khi simulator giải phóng cổng. |
| **Xung đột phiên đăng nhập & tốn RAM do `<iframe>`** | Same-origin `<iframe>` dùng chung `sessionStorage` và tải lại cả ứng dụng Next.js thứ 2. | Bỏ `<iframe>`; render trực tiếp `<ChatPanel />` trong drawer, giữ Operator JWT riêng trong RAM ở `LiveAdapter`, tập trung 1 Hero Persona ở P0–P1. |
| **Rò rỉ bộ nhớ WebGL khi bấm Reset nhiều lần** | Không huỷ geometry/material/CSS2D node khi khởi tạo lại scene. | Bắt buộc cài đặt `dispose()` & `reset()` trên `StationScene3D`, tái sử dụng pool mesh xe thay vì tạo mới mỗi lần reset, kiểm thử 10 vòng reset ở Checkpoint 24h. |
| **Mạng hội trường chập chờn hoặc Render cold-start khi thuyết trình** | Phụ thuộc hoàn toàn vào backend online lúc demo Battle Mode. | Đóng gói sẵn JSON trace xuất từ Python simulator (`public/demo/traces/*.battle.json`) cho Battle Mode — chạy tức thì 0ms với nhãn minh bạch *"Replay từ Simulator"*. |

---

## 7. Phụ lục Kỹ thuật v2.1 — Chốt tích hợp Backend & Lộ trình 5 Gate

> **Mục đích:** Xử lý trọn vẹn các điểm cần bổ sung từ Review V2 của Tech Lead (`APPROVED FOR IMPLEMENTATION — G1`) để chốt nhanh hợp đồng với thành viên backend mà không cần viết lại toàn bộ tài liệu sang V3.

### A.1. Spec phối hợp Backend: `trace_observer` (Read-only)
Trong `src/services/simulation_service.py`, vòng lặp `_run()` hiện chỉ giữ `minute_load` và trả về `SimulationRunResult` (KPI + metadata), chưa xuất trạng thái từng phút. Để không sao chép `_run()` thành simulator thứ hai, đề xuất bổ sung 1 callback tùy chọn **chỉ đọc**:

```python
# src/services/simulation_service.py (mặc định None → giữ nguyên 100% hành vi hiện hành)
TraceObserver = Callable[[int, StationState, list[StationEvent], dict[str, Booking]], None]

def run_scenario(
    scenario: Scenario,
    strategy: StrategyName | str,
    *,
    strict_incidents: bool = False,
    trace_observer: TraceObserver | None = None,
) -> SimulationRunResult: ...
```

- **Điểm gọi duy nhất trong `_run()`:** Ngay sau `state = sim.state()` (trước `sim.step(1)`), gọi `if trace_observer is not None: trace_observer(minute, state, list(events), by_id)`.
- **Cam kết bất biến:** Không sửa thuật toán optimizer, không bypass Physical Guard, không thay đổi kết quả KPI hay số liệu benchmark khi `trace_observer=None`.
- **Script xuất file (`scripts/export_demo_traces.py`):** Truyền `trace_observer` để ghi từng frame + `SimulationRunResult` ra JSON tĩnh trong `frontend/public/demo/traces/`.
- **Chốt cặp Policy cho Battle Mode:** Frontend **không hardcode `M3a`**, đọc động `left.policyId` / `right.policyId` từ trace. Backend + Tech Lead chạy benchmark `B0` vs `M3a` vs `M3b` trên `hybrid_evening` và `hybrid_power_drop` để chốt policy đại diện (ví dụ `M3b` nếu muốn chứng minh rõ Dynamic Slack giữa AC/DC).

### A.2. Bổ sung Data Contract v2.1

```ts
export interface TraceProvenance {
  runId: string;
  gitCommit: string;
  policyId: string;                   // "B0" | "M2b" | "M3a" | "M3b" (không hardcode)
  policyVersion: string;
  scenarioId: string;
  scenarioHash: string;
  workloadHash: string;               // Phải trùng khớp tuyệt đối giữa left và right trong Battle Mode
  experimentFingerprint: string;      // Khớp ResolvedExperiment.fingerprint
  incidents: {
    planned: number;
    applied: number;
    skipped: number;
  };
}

export interface DemoEventRecord {
  eventId: string;
  type:
    | "vehicle_arrived"
    | "vehicle_departed"
    | "charge_completed"
    | "connector_fault"
    | "connector_restored"
    | "power_limit_changed"
    | "hard_limit_violated";
  occurredAtIso: string;
  connectorId?: LiveConnectorId | null;
  bookingId?: string | null;
  newPowerLimitKw?: number | null;
  detail?: string;
}

// Bổ sung đủ MT1–MT6 + chỉ số chất lượng phục vụ (lấy từ chính lượt chạy sinh trace)
export interface DemoKpiSummaryV2 {
  onTimeRate: number;                 // MT1
  waitMeanMinutes: number;            // MT2
  waitP90Minutes: number;             // MT2
  energyCostVnd: number;              // MT3
  deliveredEnergyKwh: number;
  powerLimitViolations: number;       // MT4
  appliedConstraintViolations: number;
  replanP95Seconds: number | null;    // MT5 (bổ sung)
  blockedCommands: number;            // MT6
  serviceRate: number;                // Bổ sung: tỷ lệ xe được phục vụ
  unmetEnergyKwh: number;             // Bổ sung: điện năng chưa đáp ứng
  peakLoadKw: number;                 // Bổ sung: công suất đỉnh
  servedCount: number;                // Bổ sung: số xe đã phục vụ
  onTimeCount: number;                // Bổ sung: số xe đạt mục tiêu đúng hạn
  totalFeasibleCount: number;         // Mẫu số của MT1
}
```

- **Quy tắc dùng sự kiện:** Mỗi `DemoWorldSnapshot` mang theo `events: DemoEventRecord[]` xuất trực tiếp từ `StationEvent` thật. `SnapshotDiffDetector` chỉ dùng cho chuyển động 3D (xe vào/ra ô), **không** tự suy diễn nguyên nhân quyết định của optimizer (vd không tự gán nhãn *"đang chờ giá thấp điểm"* chỉ vì thấy `0 kW`).
- **Presentation Mode (gói gọn 24h thành 3–5 phút pitching):** `ReplayTraceBundle` kèm danh sách `keyEventMinutes: number[]` (thời điểm có xe đến cao điểm, sự cố lưới/trụ, chuyển khung giá). Bộ phát hỗ trợ:
  - Tự tăng tốc qua đoạn vắng sự kiện, tự giảm tốc/tạm dừng tại mốc sự kiện chính.
  - Nút **`⏭ Sự kiện tiếp theo`** để nhảy thẳng sang tình huống đắt giá khi thuyết trình.
  - Giữ **Timeline Scrubber** phục vụ tua kiểm tra lúc Q&A.

### A.3. Ràng buộc kỹ thuật cho G1 (`setScissor`) & Lộ trình 5 Gate
- **Tách CSS2D & Material trong Single-Canvas Split-Screen:**
  - Dùng **1 `WebGLRenderer`** chia 2 viewport bằng `setScissor()`/`setViewport()`, nhưng dùng **2 container `CSS2DRenderer` độc lập** (`overflow: hidden`, mỗi bên `50%` chiều rộng) để nhãn 2D không tràn chéo giữa 2 cảnh.
  - Chỉ chia sẻ `BufferGeometry` & `Material` tĩnh (sân, nhà, lốp, kính); **clone riêng material trạng thái** (thân xe, đèn LED trụ, dây sạc) để đổi màu độc lập giữa `B0` và `M3a` và không giải phóng nhầm khi `dispose()` 1 scene.
  - Mọi mức giảm VRAM/tăng FPS sẽ **đo trực tiếp trên laptop demo** ở G1 thay vì dùng con số ước lượng.
- **Lộ trình 5 Gate chính thức:**

| Gate | Deliverable chính | Điều kiện qua gate |
|---|---|---|
| **G1 – Technical Spike (24h)** | Port `index.html` vào `frontend/src/components/demo/engine/`, 4 cổng `ADR-010`, waypoint, `plugged_finished` giữ cổng, Dual-scene `setScissor`, mock snapshot gắn nhãn rõ | Đạt 9/9 tiêu chí Checkpoint 24h + đo FPS & Reset ≥ 10 lần trên máy demo |
| **G2 – Data Integration** | Nối `ReplayAdapter` với JSON trace thật từ `trace_observer` + `DemoEventRecord` + `TraceProvenance` | Khớp 100% trạng thái xe, cổng, sự kiện với Python simulator |
| **G3 – Battle Mode** | 2 policy chạy song song trên cùng `workloadHash`, Presentation Mode + Timeline Scrubber, bảng `DemoKpiSummaryV2` (`MT1–MT6`) | Chạy trọn 24h trong 3–5 phút pitching, reset sạch |
| **G4 – Resident Experience** | Luồng nhập vai ngắn Hero Persona (*Nguyễn Minh Anh*), thẻ pin/lịch trình, chuyển mượt Resident → Operator → Battle Mode (gắn nhãn rõ Replay nếu chưa nối Live) | Hoàn chỉnh câu chuyện demo 3 phần |
| **G5 – Live & Polish** | `LiveAdapter` trên **môi trường demo biệt lập** (API client & WS riêng cho Operator JWT trong RAM), `<ChatPanel />` tương tác thật, 4 hiệu ứng *The Sims* | Kiểm thử tích hợp không xung đột phiên Resident/Operator |

