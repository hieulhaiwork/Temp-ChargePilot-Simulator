# CLAUDE.md — Project context cho Claude Code (C4/C5)

> Inspire team 001 (PROJECT_CONTEXT Quick Rehydrate) + team 008 (CLAUDE.md structure).

## Quick Rehydrate (≤ 60s)

Đọc nhanh khi mất context:
- **Đây là**: ChargePilot (đề tài SC-16, nhóm T019) — AI Agent tối ưu lịch sạc EV cho 1 bãi **mô phỏng** hỗn hợp
  AC + DC (fixture `mvp1`: 2 cổng AC 11 kW + 2 cổng DC 60 kW, lưới 106 kW — `config/station.yaml`, ADR-010).
  Dựng trên AI20K Agent Template.
- **Stack**: Python 3.12, FastAPI, LangGraph 1.x, LangChain 1.x, Pydantic v2, SQLAlchemy 2 + Alembic;
  web Next.js 16 + TypeScript trong `frontend/`.
- **Trạng thái**: backend chạy thật (DB, auth, Guard, optimizer, `HybridStation`, WebSocket, chat). Stub còn lại
  (`raise NotImplementedError("[Txx] …")` → 501) chỉ là F12 dự báo (= "F6 cũ"), đang hoãn (ADR-015).
  Backlog: `grep -rn 'NotImplementedError("\[T' src/ --include=*.py`.
- **Simulator là gốc** (ADR-018, ADR-019 Unified Core): backend chạy `HybridStation` (`src/simulator/hybrid_station.py`)
  dựng từ engine simulator, với policy `M3a` (mặc định) / `M3b` / `M2b` / `B0` (`src/services/hybrid_planner.py`).
  Nguồn policy duy nhất là `src/optimizer/registry.py`: B0–M3b đóng băng (version `"1"`); policy mới đăng ký bằng
  `register_policy(PolicySpec(...))` là chạy được trên backend, chọn qua `policy_id` (API / CLI / khoá tuỳ chọn
  `planning.policy_id` trong `config/station.yaml`); `StrategyName` chỉ là đường tương thích; danh sách hợp lệ:
  `GET /api/v1/simulation/policies`. DC model backend chọn theo tên `DC_MODELS` (mặc định `SyntheticTaperV1`).
  Refactor Unified Core **đã kết thúc và đóng băng** (2026-11-24, `docs/refactor/FINAL_ACCEPTANCE_REPORT.md`); việc tiếp
  theo là nghiên cứu MVP-3.5, không refactor thêm. Code gốc MVP-1/2/3 chỉ
  được **di chuyển** (thuật toán: `src/optimizer/{dispatch,zones,coordination,registry.py}`; Physical Guard:
  `src/guard/physical/validator.py`; hợp đồng: `src/models/{simulation_core,scheduling,physical_*,charging_physics}`),
  logic giữ nguyên và chứng minh bằng `scripts/refactor/compare_ast_manifest.py`. Gói cũ `src/simulator/src/` và mọi
  shim đã xoá (Phase 4). KHÔNG sửa thuật toán, objective, tham số solver hay vật lý để cho khớp backend — sửa backend.
  Simulator phải chạy standalone (không FastAPI / DB / LLM). **Một kernel** `StationKernel`
  (`src/simulator/core/kernel.py`, `observe/propose/approve/apply_approved/advance`; vật lý / sự kiện ở
  `src/simulator/core/{ev2gym_adapter,charging_models,queue}`) cho cả `HybridSimulator` (`src/simulator/hybrid.py`) và
  `HybridStation`; quote / booking chạy cùng kernel trên bản fork (`src/services/admission.py`). Fork chỉ dùng chung
  thành phần khai báo stateless (`src/simulator/core/isolation.py`); thành phần có trạng thái phải có `fork()` (hoặc bị
  deep copy). Optimizer chỉ thấy trạng thái quan sát / ước lượng qua `observation_model` của kernel (mặc định
  `PerfectObservation`); vật lý và KPI dùng ground truth — không cho optimizer đọc SOC thật. LP backend A–D và
  `LiveStation` đã xoá (`docs/refactor/DELETION_MANIFEST.md`).
- **LLM**: `LLM_PROVIDER=openai` (OpenAI, hoặc Gemini / OpenRouter qua `OPENAI_BASE_URL`) · `local` · `mock` (chỉ
  dev/test, cấm ở production). Test và eval offline dùng LLM giả; để `OPENAI_API_KEY` RỖNG khi chưa có key (chuỗi
  placeholder bị coi là key thật).
- **Deploy**: bản test đang chạy — [`docs/plan/56-deploy-render-image.md`](docs/plan/56-deploy-render-image.md) §0.
- **Chạy server**: `make migrate && make run` → http://localhost:8000/docs
- **Chạy web**: `cd frontend && npm run dev` → http://localhost:3000
- **Chạy check**: `make check` (ruff + format + pytest + docs) · `make check-all` · `make web-check`
- **Đang làm dở?** Làm theo "Tiếp nhận công việc" ngay dưới đây.

## Tiếp nhận công việc (bắt buộc cho mọi Agent / session / tài khoản)

Trạng thái bền của Phase hiện tại nằm ở `docs/handoff/HANDOFF.md` §1 (checkpoint); giao thức đầy đủ ở §0 của file đó.
- Trước mọi việc: đọc HANDOFF §0–§1 → kiểm `git status --short`, `git diff --stat`, `git rev-parse --abbrev-ref HEAD`,
  `git rev-parse --short HEAD` → đối chiếu với §1.8. Lệch ⇒ phân loại MINOR / RECOVERABLE / BLOCKING (HANDOFF §0),
  repository thắng checkpoint; chỉ dừng thao tác bị ảnh hưởng. Mọi agent dùng
  chung một workspace; thay đổi chưa commit là trạng thái hợp lệ, không cần commit để bàn giao.
- Tiếp tục task chưa xong gần nhất trong §1.3; chỉ trong phạm vi §1.2 và quyết định đã duyệt §1.5. Không làm lại audit
  khi bằng chứng §1.4 còn hiệu lực; không tin kết luận cũ nếu thiếu bằng chứng kèm commit.
- Nhận khoá chỉnh sửa ở §1.9 trước khi sửa; mỗi task một Agent. Không `reset` / `clean` / `stash` / `checkout` /
  `restore` / `merge` / ghi đè thay đổi chưa commit của Agent khác. Làm song song ⇒ worktree / branch riêng.
- Independent Reviewer chỉ đọc, chạy test phù hợp, ghi file kết quả; không sửa tài liệu đang review.
- Cập nhật checkpoint (§1.3, §1.8, §1.10, §1.11) ngay sau mỗi task / quyết định / rủi ro / lần test / trước khi đổi Phase
  hoặc chuyển Agent. Checkpoint không đồng nghĩa commit; commit / push / merge chỉ khi được duyệt.
- Task chỉ "xong" khi `HANDOFF_READY` (kết quả + bằng chứng + trạng thái + việc tiếp + nhả khoá), không chỉ
  `WORK_COMPLETED`. Mọi file tạo trong `docs/handoff/` phải ghi vào §1.8 / §1.11 (HANDOFF khoá ⇒ ghi "Checkpoint cần
  đồng bộ" ở đầu file kết quả).
- Agent viết code / tài liệu không tự review độc lập phần của mình.

## Giao tiếp với người giám sát (bắt buộc)

Chi tiết + kiểm thử: `docs/communication/HUMAN_AGENT_COMMUNICATION.md` (HACP). Áp cho mọi AI coding agent báo cáo cho
người, không áp cho Agent chat cư dân. Quy tắc quản trị / bảo mật luôn đứng trên HACP.
- Câu đầu trả lời đúng câu hỏi: số lượng, trạng thái, hoặc có / không / chưa đủ thông tin. Không mở đầu bằng quá trình
  tìm kiếm, tên file hay log.
- Chọn chế độ theo ý định câu hỏi (trả lời nhanh / trạng thái / tiến độ / giải thích / quyết định / rủi ro / kiểm tra
  tổng thể / chuyên sâu), mỗi chế độ có ngân sách độ dài riêng. Chỉ vượt ngân sách để cảnh báo rủi ro hoặc tránh hiểu nhầm.
- Tiếng Việt dễ hiểu. Mã nội bộ (task ID, ADR, tên file / hàm) chỉ để ở dòng `Tham chiếu:` cuối, hoặc đặt sau lời giải thích.
- Thứ tự nội dung: cần quyết → rủi ro → kết quả → việc tiếp → tham chiếu kỹ thuật.
- Hỏi trạng thái / số việc ⇒ tự đối chiếu chỉ đọc (code, handoff, ADR, git, test). Không có stub ≠ đã xong. Không đoán
  số; tách rõ phần đã xác minh và phần chưa xác minh.
- Trạng thái theo hai trục: công việc (chưa làm / đang làm / đang hoãn / bị chặn / cần duyệt / xong) và bằng chứng
  (Planned → Implemented → Tested → Validated → Deployed). Không đưa % tiến độ khi không có nguồn.
- Chỉ hỏi khi cần quyết. Khi hỏi, theo khung quyết định của HACP §6 và kết thúc bằng một câu hỏi.

## Current Invariants (để không drift)

- **Source of truth kỹ thuật**: code trong `src/`. File `.md` (kể cả file này) chỉ là
  tóm tắt — khi mâu thuẫn, CODE WINS (inspire team 011 source-of-truth rule).
- **3 trụ**: Agent hiểu yêu cầu (chat cư dân `src/llm_chat/`) → Optimizer tính lịch (`src/optimizer/`) → Guard kiểm soát mọi lệnh
  (`src/guard/`). Ranh giới import khoá bằng `tests/test_architecture.py`; nới ranh giới phải viết ADR trong `docs/adr/`.
- **Chỉ `src/guard/dispatcher.py` gửi lệnh tới trạm** (`StationActuator.apply_commands`) — ADR-002.
- **DecisionTrace backend** (AI-4.0): `src/services/decision_trace.py` ghi trace có version riêng, nối `Command` qua
  `correlation_id`. Bảng `decision_traces` giữ summary và full payload, có lookup theo booking và thời gian.
  `DECISION_TRACE_DIR` bật JSONL debug export. Standalone dùng DecisionTrace v2. [Contract](docs/ai4/FOUNDATION_CONTRACT.md)
- **Ba loại sai lệch công suất** tách riêng: deadband lệnh 0,01 kW / cổng (lượng tử hoá, làm tròn xuống), lệch assigned budget của Coordinator (ghi + replan), vi phạm trần cứng (Physical Guard, TOL 1e-7). Lệnh giảm tải cần cho an toàn không bị anti-flapping / HITL giữ lại.
  Lô áp một phần (lệnh bị chặn / chờ duyệt): dispatcher kiểm lại lệnh tăng trên đúng tập sẽ áp.
- **Fail-safe sau khi áp** (`guard.after_apply_failsafe: true` trong `config/station.yaml`; thiếu khoá = tắt): vi phạm
  cứng ⇒ trạm dừng catch-up ở phút vi phạm, phát `hard_limit_violated` kèm `violation_kinds`. `aggregate_power` ⇒ co
  đều về trần (`guard/emergency.curtail_to_hard_limits`); `charging_model` / `acceptance` ⇒ ngắt cổng xe lỗi
  (`stop_faulty_vehicles`) + giữ an toàn (`rt.safety_hold_booking_ids`) + báo vận hành — luôn qua dispatcher.
- **Không bỏ sự kiện trạm**: mọi consumer tiến đồng hồ bằng `rt.sync_clock()`; sự kiện vào `rt.outbox` và tới
  control_loop (`deliver_pending` qua vòng sự kiện của app — `runtime.register_app_loop` ở lifespan — / `on_event` /
  `run_forever`).
- **Booking đồng thời** (một worker, khoá trong RAM — nhiều worker cần ràng buộc DB, chưa làm): `book` / `change` chạy
  admission ngoài khoá, commit dưới `StationRuntime.booking_lock` + kiểm `admission_fingerprint()` (booking, nguồn,
  cổng lỗi, policy); đổi ⇒ chạy lại có giới hạn / `PROPOSAL_EXPIRED`. `change` / `cancel` kiểm lại trạng thái dưới khoá.
  `book` / `change` dùng consent thật; `quote` ghi rõ giả định consent.
- **Provenance thí nghiệm**: `planning.parameters` chỉ áp cho policy live (`runtime.policy_parameters`); live, benchmark,
  admission cùng policy ⇒ cùng tham số. Mỗi run benchmark ghi `experiment` (cấu hình đã resolve + fingerprint,
  `src/services/experiment.py`) và `violations` (vi phạm cứng thật của kernel) — tách khỏi KPI MT4
  `power_limit_violations` (phút vượt lấy mẫu). Baseline đóng băng: `eval/evidence/2026-11-24-unified-core-frozen-baseline/`
  (`/simulation/benchmark` trả bảng này); evidence cũ không sửa.
- **Agent graph** (chat cư dân): `src/llm_chat/graph.py` — ReAct harness: guardrail → reason → act (tools, HITL
  interrupt cho risky tools, gồm `confirm_booking`) → assess → finalize (escape hatch max-iterations). Đừng thêm node mà
  không cập nhật state schema (`src/llm_chat/state.py`). Chỉ `src/api/routes.py` import `src.llm_chat.graph`. LLM
  provider dùng chung ở `src/services/llm.py`. `src/agents/` dành cho AI-1 / AI-4 (chưa có code): chỉ qua services,
  không tạo `Command`, không DB / actuator.
- **kWh do code tính** (`src/services/energy.py`, FR3), không do LLM. **`resident_id` lấy phía server**
  (JWT → `config["configurable"]`), không là tham số tool, LLM không đọc / ghi được (ADR-006).
- **Prompts**: nằm ở `prompts/*.md` (external file, `{{placeholder}}`). KHÔNG nhúng prompt dài trong Python string.
- **Tham số mô phỏng** ở `config/*.yaml` (ADR-003), không hardcode.
- **Persistence**: ORM chỉ ở `src/db/` và `src/services/repository.py`; schema chỉ đổi qua Alembic (ADR-005).
  `src/models/` là Pydantic thuần, không phụ thuộc ORM.
- **API**: router chỉ gọi `src/services`; lỗi theo envelope `{detail, code, request_id}` (ADR-008). Đổi model /
  endpoint → `python scripts/export_openapi.py` rồi `npm run gen:api` trong `frontend/` (ADR-009).
- **Dependency**: lúc chạy ở `requirements-runtime.txt`, dev/test ở `requirements.txt`. Thêm gói phải ghi lý do + task.
- **Safety guardrail**: 2 lớp — prompt (`prompts/charging_safeguards.md`) và code (`src/llm_chat/guardrails.py`);
  lệnh trạm do Guard 7 luật kiểm (`src/guard/`), không phụ thuộc LLM.
- **Logging hooks**: `.claude/.cursor/.codex/.gemini/.github` auto-log prompt vào
  `.ai-log/`. KHÔNG disable, KHÔNG bypass `--no-verify`. Luôn mở AI tool ở repo root, không mở trong `frontend/`.
- **Git**: `feature/<tên>` → `develop` → `main`; commit dạng `type(scope): mô tả`.

## Commands hay dùng

```bash
make check         # ruff check + ruff format --check + pytest + check_docs
make check-all     # + OpenAPI snapshot + eval Agent offline
make run           # uvicorn (make migrate trước lần đầu)
make migrate       # alembic upgrade head
make openapi       # ghi lại frontend/openapi.json
make eval-agent    # python eval/run_agent_eval.py --offline
make benchmark     # benchmark B0 / M2b / M3a / M3b (exit 2 khi pipeline còn stub)
                   #   nghiên cứu: python eval/run_benchmark.py --strict-incidents (sự cố không hợp lệ ⇒ exit 3)
make web-check     # lint + typecheck + test + build của frontend/
```

## Kiến trúc

```
src/
  models/      # hợp đồng dữ liệu Pydantic (không import tầng nào khác) + hợp đồng core thuần stdlib (ADR-019):
               #   simulation_core, scheduling/, decisions, physical_constraints, physical_limits, charging_physics,
               #   station_protocols; planning (PlanningContext, Pydantic)
  llm_chat/    # Trụ 1 (chat cư dân): graph.py, state.py, schemas.py, nodes/, tools/charging.py, guardrails.py, prompts.py
  agents/      # dành cho AI-1 negotiation / AI-4 decision copilot (ADR-019) — chưa có code
  services/    # tầng ứng dụng: charging_service, admission, hybrid_planner, station_service, control_loop, runtime, event_bus,
               #   realtime, auth, repository, catalog, energy, llm, errors
  optimizer/   # Trụ 2: dispatch/, zones/ (AC/DC LP), coordination/, registry.py (nguồn policy; B0–M3b đóng băng) — gốc simulator;
               #   (LP backend A–D cũ đã xoá ở Phase 3)
  forecast/    # F12 (= "F6 cũ"): dự báo lúc rút đầu nối (cấm feature unplug_time)
  guard/       # Trụ 3: rules (7 luật), checker, approval, emergency, dispatcher (chokepoint);
               #   physical/validator.py (Physical Guard gốc) + physical/adapter.py (map DTO backend)
  simulator/   # core/ (StationKernel, queue, EV2Gym, charging_models, algorithms) · hybrid.py · evaluation/ · hybrid_station.py
  db/          # SQLAlchemy: tables (10 bảng), session, mappers
  api/         # REST /api/v1 + WebSocket: auth, catalog, resident, operations, simulation, routes (/chat), ws
config/        # station.yaml, vehicles.yaml, tariff.yaml, scenarios/
prompts/       # reason.md, finalize.md, charging_domain.md, charging_safeguards.md
migrations/    # Alembic
frontend/      # Next.js: src/app (13 route), src/lib/api (type sinh từ openapi.json)
eval/          # run_agent_eval.py, run_benchmark.py, datasets/, thresholds.yaml
docs/          # plan/, adr/, handoff/, architecture_diagram.md
```

Chi tiết: `ARCHITECTURE.md` (sườn thư mục, ranh giới, truy vết FR → module → test).

## Quyết định kỹ thuật (ADR ngắn)

Bản đầy đủ: `docs/adr/` (ADR-001 … ADR-020).

- **Contract-first, stub trả 501** (ADR-004): app luôn khởi động được, `/docs` đủ endpoint, việc còn lại đọc được từ code.
- **Guard là chokepoint** (ADR-002): mọi lệnh tới trạm trên backend (live, fork admission, benchmark `/simulation/run`) đi qua
  `guard/dispatcher.py`; simulator R&D standalone (`HybridSimulator`) áp qua kernel, chỉ có Guard vật lý.
- **External prompt files**: tách prompt khỏi code → mentor review được, diff rõ.
- **Defence-in-depth safety**: guardrail ở cả prompt LẪN code → chống jailbreak bỏ qua 1 lớp.
- **Retry loop trong graph**: dùng conditional edge thay vì try/except đệ quy.
- **`StationRuntime` là composition root** (ADR-007): chạy thật và benchmark dùng chung `control_loop.on_event`.
- **Một worker**: trạng thái trạm, WebSocket, checkpoint chat nằm trong RAM của process.
- **Vòng nền** (`control_loop.run_forever`): deploy bật `CONTROL_LOOP_ENABLED=true` để trạm tự chạy theo thời gian;
  local mặc định tắt. Người chỉ duyệt khi lệnh vượt consent cư dân hoặc do Agent đề xuất (`guard/approval.py`).
- **Guard theo hợp đồng an toàn của simulator** (ADR-017): trần vùng = `physical_zone_cap_kw` (22/120), ngân sách
  22/78 chỉ là phân bổ của optimizer; không cấp điện cổng trống / xe đầy; chỉ gán xe đang chờ ở bãi.
- **Backend chạy engine simulator** (ADR-018, thay ADR-016): trạm `HybridStation` + `SimulatorScheduler`; lệnh vẫn qua
  `guard/dispatcher.py`. Cài: `make install` (ev2gym `--no-deps`).

<!-- BEGIN P019-DISTILLATION-LOCAL-RULES -->
## Agent Knowledge Library (external, local only)
Distilled agent-framework knowledge from this project was migrated on 2026-11-19 to
`D:\VIN\Agent-Knowledge-Library` (outside this repo; the former `agent-distillation/` directory was removed).
Before using, adapting, recommending, extending, implementing or integrating any distilled mechanism or framework
(M-001…M-022, including M-005 action-authorization-gate), follow
`D:\VIN\Agent-Knowledge-Library\SOURCE_USE_POLICY.md`, then read
`D:\VIN\Agent-Knowledge-Library\integration-guides\P-019.md`. Do not copy the library into this repo.
M-005 v1.1.0-rc is RESTRICTED_PILOT / NOT_VALIDATED / NOT_PRODUCTION_READY; integration needs separate owner
approval plus prerequisites PR-1…PR-6 and PR-D3.
Never run git add, git commit, git push, merge, rebase, checkout, reset, cherry-pick,
stash, or create PRs for that program. Read-only Git inspection is permitted.
Never modify existing product source on the program's behalf.
Do not publish or upload library artifacts without explicit approval.
<!-- END P019-DISTILLATION-LOCAL-RULES -->
