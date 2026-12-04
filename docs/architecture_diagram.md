# Sơ đồ kiến trúc ChargePilot (Interactive Showcase)

> Phản ánh kiến trúc hiện hành trên nhánh `feature/demo-showcase` (Single Primary Live Runtime, PostgreSQL + Alembic, Unified Core `StationKernel`, Operator-only Battle Mode, AI-1 & AI-4).
> Chi tiết module và ranh giới import: [`ARCHITECTURE.md`](../ARCHITECTURE.md).
>
> *Lưu ý xác minh:* Các khối Mermaid bên dưới được rà soát cú pháp theo mã nguồn hiện hành; việc render hình ảnh trình duyệt chưa được chạy lại trong đợt tài liệu G6-C.3 này.

---

## 1. Kiến trúc tổng thể (Frontend · Backend · Unified Core · PostgreSQL)

```mermaid
flowchart LR
    subgraph Web["Frontend — Next.js 16 (Route / duy nhất)"]
        UI["InteractiveShowcase (3D Scene + Live Status)"]
        ResUI["ResidentPhonePanel (Chat, Book, Plan, AI-1 Card)"]
        OpUI["OperatorControlPanel (Station, HITL, AI-4, Battle Modal)"]
        Store["Scoped Role Sessions + Clock Hold Lease"]
    end

    subgraph API["Backend — FastAPI (1 Worker · Loopback/JWT)"]
        REST["REST /api/v1 (auth, demo, resident, operator, copilot, simulation)"]
        WS["WebSocket /api/v1/ws/{resident,operator}"]
    end

    subgraph Runtime["Primary Live Runtime (Process-Local RAM)"]
        Clock["SimulationClock (Pause/Resume + Hold Leases)"]
        Loop["control_loop + event_bus"]
        Planner["HybridPlanner + PolicyRegistry (B0/M2b/M3a/M3b)"]
        Guard["Guard Dispatcher (7 Rules + Physical Validator + Fail-safe)"]
        LiveSim["HybridStation (StationKernel)"]
    end

    subgraph AI["AI Layer (Services Only — Không tạo Command)"]
        Chat["LangGraph Chat (src/llm_chat/)"]
        AI1["AI-1 Negotiation Lifecycle & NL Grounding"]
        AI4["AI-4 Copilot (WHY · WHAT-IF Sandbox · HOW-TO)"]
    end

    subgraph Battle["Battle Mode (Operator-Only · Cô lập RAM)"]
        BSvc["battle_service (1 Concurrent Slot)"]
        SimA["Isolated Memory Runtime — Policy A"]
        SimB["Isolated Memory Runtime — Policy B"]
    end

    subgraph Storage["Config & Persistence"]
        Cfg["config/ (trạm, kịch bản, seed catalogs)"]
        DB["PostgreSQL + Alembic 0011 (accounts/vehicles, run-scoped ops)"]
        Frozen["Frozen Baseline (eval/evidence/2026-11-24-.../)"]
    end

    UI --- ResUI
    UI --- OpUI
    ResUI --> Store
    OpUI --> Store
    Store -->|HTTP Bearer JWT| REST
    Store -->|WS| WS

    REST --> Clock
    REST --> Loop
    REST --> Chat
    REST --> AI1
    REST --> AI4
    REST --> BSvc
    REST --> Frozen
    WS <--> Runtime

    Loop --> Planner
    Planner --> Guard
    Guard --> LiveSim
    LiveSim --> DB
    Cfg --> Runtime
    Cfg --> Battle
    AI1 --> DB
    AI4 --> DB
    BSvc --> SimA
    BSvc --> SimB
```

---

## 2. Luồng A — Đặt lịch, Admission Fork & Kiểm soát an toàn Guard

```mermaid
sequenceDiagram
    participant R as Resident UI
    participant API as FastAPI (/api/v1/resident)
    participant Adm as Admission (Fork HybridStation)
    participant RT as StationRuntime (booking_lock)
    participant Loop as control_loop + HybridPlanner
    participant G as Guard Dispatcher
    participant Sim as HybridStation (StationKernel)
    participant DB as PostgreSQL

    R->>API: POST /demo/clock/holds (tạm dừng đồng hồ khi thao tác)
    R->>API: POST /resident/quotes
    API->>Adm: Mô phỏng trên bản fork độc lập (không đổi Live)
    Adm-->>R: Báo giá điều kiện + phương án thay thế
    R->>API: POST /resident/bookings (Idempotency-Key)
    API->>Adm: Kiểm chứng lại trên fork
    API->>RT: Acquire booking_lock + kiểm admission_fingerprint()
    RT->>DB: Lưu Booking + commit
    RT->>Loop: Phát BOOKING_CREATED qua event_bus
    Loop->>G: Kế hoạch từ PolicyRegistry (M3a)
    G->>G: 7 luật chính sách + Physical Validator
    G->>Sim: apply_commands() (chokepoint duy nhất)
    Sim-->>G: Trạng thái mới (kiểm after_apply_failsafe)
    G->>DB: Ghi DecisionTrace + Command (correlation_id)
    R->>API: DELETE /demo/clock/holds/{hold_id}
```

---

## 3. Luồng B — AI-1 Negotiation & AI-4 Decision Copilot

```mermaid
flowchart TD
    Trace["DecisionTrace + Atomic Snapshot (PostgreSQL + Live Runtime)"]

    subgraph AI4["AI-4 Decision Copilot"]
        WHY["WHY Engine (truy vết facts từ DecisionTrace)"]
        WHATIF["WHAT-IF Sandbox (fork cô lập, applied=false)"]
        HOWTO["HOW-TO Recommendation (kết hợp oracle + contract)"]
    end

    subgraph AI1["AI-1 SLA Negotiation"]
        Scan["NegotiationCoordinator (phát hiện hụt SLA)"]
        NL["NL Parser + Server-Side Grounding (chặn bịa số/quyền)"]
        Approve["Two-Stage Approve (proposal_version + patch_sha256 + Idempotency-Key)"]
    end

    Trace --> WHY
    Trace --> WHATIF
    Trace --> HOWTO
    Trace --> Scan
    Scan -->|Proposal trạng thái PROPOSED| NL
    NL -->|Counter-offer đã kiểm chứng <=1 rollout| Approve
    Approve -->|Re-verify tươi + booking_lock -> decision_lock| Replan["control_loop -> Guard Dispatcher"]
```

---

## 4. Luồng C — Operator Battle Mode & Biên nghiên cứu Standalone

```mermaid
flowchart LR
    subgraph Prod["Interactive Showcase (Backend)"]
        Op["Operator JWT"] -->|POST /api/v1/demo/battle| Slot["Single Battle Admission Slot (429 nếu bận)"]
        Slot --> Left["Memory Runtime Left (Policy A · strict_incidents)"]
        Slot --> Right["Memory Runtime Right (Policy B · strict_incidents)"]
        Left --> Compare["So sánh KPI + 4 Hash Provenance (không chạm PostgreSQL / Live WS / Clock)"]
        Right --> Compare
    end

    subgraph Standalone["Biên nghiên cứu độc lập (Profile simulator tối thiểu)"]
        CLI["python -m src.simulator.run"] --> HSim["HybridSimulator (cùng StationKernel)"]
        HSim --> Out["report.json · replay.json · events.json · CSV"]
        Tpl["src/simulator/viewer/chargepilot-replay.html"] --> View["viewer.html (offline research replay)"]
        HSim --> View
    end
```

---

## 5. Mô hình 4 tầng hiểu hệ thống

1. **Tầng nghiệp vụ:** Bài toán phân bổ công suất lưới chung AC/DC, giữ cam kết giờ rời (SLA) và bảo vệ quyền tự quyết của cư dân — xem [`docs/business-overview.md`](business-overview.md) và [`docs/PRD.md`](PRD.md).
2. **Tầng kiến trúc:** Ranh giới 3 trụ (AI · Optimizer · Guard), 1 worker, PostgreSQL, Battle cô lập và biên standalone — xem [`ARCHITECTURE.md`](../ARCHITECTURE.md) và các ADR tại [`docs/adr/README.md`](adr/README.md).
3. **Tầng nguyên lý & thuật toán:** `StationKernel`, 4 policy đóng băng (`B0`, `M2b`, `M3a`, `M3b`), Guard vật lý + 7 luật chính sách, Dual-SLA của AI-1 và sandbox đối chứng của AI-4 — xem [`src/simulator/README.md`](../src/simulator/README.md).
4. **Tầng kiểm chứng & bằng chứng:** 4 ranh giới kiểm thử (`tests/`, `eval/tests/`, `src/simulator/tests/`, `frontend/src/test/`), các lớp benchmark tách biệt và checksum SHA-256 — xem [`eval/README.md`](../eval/README.md) và [`eval/evidence/README.md`](../eval/evidence/README.md).
