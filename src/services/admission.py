"""Admission / feasibility cho quote, booking, đổi yêu cầu — CÙNG Planning Core + Physical Core với thực thi.

Vì sao tồn tại (ADR-019 Phase 3, PHASE0_FINDINGS §3): trước đây quote tính bằng LP backend riêng (bước 15', không DC
taper, không coordinator, gán cổng EDF) nên có thể hứa SLA mà policy thực thi (M3a…) không đạt. Ở đây:

    runtime.fork_runtime(rt)           bản sao sâu của trạm + cùng policy, control_loop, Guard (store trong bộ nhớ)
    fork.upsert_vehicle(xe giả định)   trạm live không đổi
    control_loop.on_minute / fork.advance_clock(minutes=1) tới deadline của xe

rồi đọc thời điểm cắm / bắt đầu / đầy, năng lượng giao trước deadline (cùng quy tắc KPI `outcomes()`), chi phí theo
giá TOU từng phút, vị trí hàng chờ. Khác thực thi thật (ghi trong PHASE3_REPORT): không biết xe chưa đặt lịch, sự cố
tương lai, và phê duyệt HITL của cư dân (lệnh cần duyệt coi như chưa thực thi, như benchmark).

Kết quả là ƯỚC TÍNH CÓ ĐIỀU KIỆN, không phải SLA (Tech Lead, quyết định Phase 4 số 5): `ASSUMPTIONS` liệt kê giả định;
mọi phê duyệt HITL còn chờ trong lúc chạy bản fork (kế thừa từ trạm live hoặc phát sinh trong fork) được đếm vào
`approvals_for_candidate` / `approvals_for_others` để API / UI báo "phụ thuộc phê duyệt". Không mô hình xác suất đồng ý.
"""

import asyncio
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from src.guard.approval import expire_overdue
from src.models.charging import Booking
from src.models.decisions import ReasonCode
from src.models.events import EventType, StationEvent
from src.models.scheduling import deadline as decision_deadline
from src.models.station import WeeklyTariff
from src.optimizer import registry
from src.services import control_loop, solver
from src.services.runtime import StationRuntime, fork_runtime, visit_of

EPS_KWH = 1e-9
# Giả định của mọi kết quả admission (code sinh, không phải LLM) — API trả nguyên văn trong ScheduleProposal.
ASSUMPTIONS = (
    "Chỉ tính các xe đã đặt lịch / đang ở bãi; xe đến sau mà chưa đặt lịch không được biết trước",
    "Không tính sự cố tương lai (đầu nối lỗi, nguồn giảm); có sự cố thì lịch được tính lại",
    "Lệnh cần phê duyệt (HITL) mà chưa được duyệt được coi là chưa thực thi",
)
# PR-R3 (RT3-CONTRACT 1.2, cycle 3 D-15; D-04 one INDETERMINATE contract with ARDM F03-DESIGN): result validity.
# DETERMINISTIC = the answer depends only on the snapshot, the request, the policy and its configuration (never on how many
# what-ifs share the solver). INDETERMINATE = a wall-clock solver cap was hit in some simulated decision, or the rollout
# exceeded its computation budget ⇒ the answer must not be used as a feasibility verdict (F03: never feasible=True).
VALIDITY_DETERMINISTIC = "DETERMINISTIC"
VALIDITY_INDETERMINATE = "INDETERMINATE"
ADMISSION_COMPUTE_SCALE = 10.0  # solver caps x10 in what-ifs (AC LP v2 0.5 -> 5 s); live keeps 1.0
ADMISSION_ROLLOUT_BUDGET_S = 120.0  # wall budget of ONE rollout (queue wait included); exceeded ⇒ INDETERMINATE
ADMISSION_RETRY_AFTER_S = 5  # RT3-CONTRACT 1.2 §5.5: client waits at least this before retrying an indeterminate quote
SIMULATION_ASSUMPTION = (
    "Mỗi quyết định trong mô phỏng được coi là tính xong đúng hạn (không mô phỏng trễ hạn / fallback do tải máy)"
)


@dataclass(frozen=True)
class Admission:
    """Kết quả what-if của MỘT xe, đo trên bản fork chạy đúng policy thực thi."""

    policy: str
    connector_id: str | None
    plugged_at: datetime | None
    charge_start: datetime | None
    charge_end: datetime | None
    completed: bool
    delivered_kwh: float
    unmet_kwh: float
    cost_vnd: float | None
    queue_position: int | None
    decisions: int
    approvals_for_candidate: int = 0  # phê duyệt HITL chờ trong lúc mô phỏng, lệnh của chính xe này
    approvals_for_others: int = 0  # ... lệnh của xe khác (có thể đổi kết quả của xe này khi được duyệt)
    safety_interrupted: bool = False
    validity: str = VALIDITY_DETERMINISTIC
    indeterminate_reasons: tuple[str, ...] = ()

    @property
    def depends_on_approval(self) -> bool:
        return self.approvals_for_candidate + self.approvals_for_others > 0


async def evaluate(rt: StationRuntime, candidate: Booking, *, exclude: str | None = None) -> Admission:
    """Chạy bản fork tới deadline của `candidate`. `exclude` = booking cũ được thay (đổi yêu cầu)."""
    # PR-R2 (ab4b16d): what-if solves queue behind live decisions (same single solver thread).
    # PR-R3 (ccc1bc7, D-15): separate computation budget for what-ifs (deadline-policy solver caps x ADMISSION_COMPUTE_SCALE).
    with solver.background(), decision_deadline.scaled_compute(ADMISSION_COMPUTE_SCALE):
        return await _evaluate(rt, candidate, exclude=exclude)


async def _evaluate(rt: StationRuntime, candidate: Booking, *, exclude: str | None = None) -> Admission:
    # A Continuous clock may progress on a read-side worker while a quote is captured.
    # Serialize only the short fork capture, never the rollout.
    with rt._clock_lock:
        others = [b for b in rt.store.active_bookings() if b.booking_id not in {candidate.booking_id, exclude}]
        frt = fork_runtime(rt, [*others, candidate])
    sim = frt.simulator
    cid = candidate.booking_id
    tz = ZoneInfo(rt.config.timezone)
    events = sim.upsert_vehicle(visit_of(candidate, sim.now))
    kind = EventType.BOOKING_CHANGED if exclude else EventType.BOOKING_CREATED
    events.append(StationEvent(type=kind, occurred_at=sim.now, booking_id=cid))
    deadline = sim.minute_of(candidate.request.deadline)
    connector = plugged = start = end = None
    queue_position = None
    cost = 0.0
    decisions = 0
    first = True
    pending: dict[str, str | None] = {}  # approval_id → booking_id, mọi phê duyệt chờ thấy trong lúc chạy
    started = time.perf_counter()
    budget_exhausted = False
    while sim.minute < deadline:
        if time.perf_counter() - started > ADMISSION_ROLLOUT_BUDGET_S:
            budget_exhausted = True  # stop: a partial rollout is never reported as a verdict
            break
        if await control_loop.on_minute(frt, events) is not None:
            decisions += 1
        await control_loop.settle_rollout_safety(frt)
        if frt.has_pending_safety():
            break
        pending.update({a.approval_id: a.command.booking_id for a in frt.store.pending_approvals()})
        session = sim.queue.sessions.get(cid)
        if first:
            first = False
            waiting = [v for v in sim.queue.waiting[candidate.request.zone] if sim.queue.sessions[v].state == "QUEUED"]
            queue_position = waiting.index(cid) + 1 if cid in waiting else None
        if session is None or session.state == "DEPARTED":
            break
        if session.connector is not None and connector is None:
            connector, plugged = sim.connector_of(session.connector), sim.now
        at = sim.now
        before = sim.kernel.output_kwh.get(cid, 0.0)
        frt.advance_clock(minutes=1)
        events = frt.take_events()
        delivered = sim.kernel.output_kwh.get(cid, 0.0) - before
        if delivered > EPS_KWH:
            start = start or at
            end = sim.now
            # G7.3 procurement tariff prices grid input, not charger output.
            # Historical oracle remains output-based for frozen fixture parity.
            priced_kwh = (
                delivered / rt.config.power_conversion_efficiency if isinstance(rt.tariff, WeeklyTariff) else delivered
            )
            cost += priced_kwh * rt.tariff.price_at(at.astimezone(tz))
        if session.completed_at is not None:
            break
    await control_loop.settle_rollout_safety(frt)
    safety_interrupted = frt.has_pending_safety()
    reasons = tuple(sorted(k for k in getattr(frt.scheduler, "simulation_degraded", {}) if k != "decisions"))
    if budget_exhausted:
        reasons = ("rollout_budget_exhausted", *reasons)
    outcome = next((o for o in sim.outcomes() if o.booking_id == cid), None)
    delivered_kwh = outcome.delivered_kwh_by_deadline if outcome else 0.0
    need = candidate.energy.grid_energy_kwh
    session = sim.queue.sessions.get(cid)
    completed = session is not None and session.completed_at is not None
    return Admission(
        policy=getattr(frt.scheduler, "policy_id", None) or str(frt.scheduler.name),
        connector_id=None if safety_interrupted else connector,
        plugged_at=None if safety_interrupted else plugged,
        charge_start=None if safety_interrupted else start,
        charge_end=None if safety_interrupted else end,
        completed=completed and not safety_interrupted,
        delivered_kwh=delivered_kwh,
        unmet_kwh=max(need - delivered_kwh, 0.0),
        cost_vnd=round(cost) if start is not None else None,
        queue_position=queue_position,
        decisions=decisions,
        approvals_for_candidate=sum(1 for b in pending.values() if b == cid),
        approvals_for_others=sum(1 for b in pending.values() if b != cid),
        safety_interrupted=safety_interrupted,
        validity=VALIDITY_INDETERMINATE if reasons else VALIDITY_DETERMINISTIC,
        indeterminate_reasons=reasons,
    )


def assumes_on_time_decisions(policy_id: str | None) -> bool:
    """PR-R3 adapter: the what-if of a decision-deadline policy (RT3 / BBF) assumes every simulated decision finishes in
    time (simulation mode: no wall-clock deadline, no Fallback E). B0–M3b / OV2 have no deadline path ⇒ nothing to state."""
    return policy_id in registry.DEADLINE_POLICIES


async def guest_rollout(
    fork: StationRuntime,
    events: list[StationEvent],
    committed: list[Booking],
    *,
    guest_id: str | None = None,
) -> tuple[dict[str, float], bool]:
    """Measure committed deficits at their own deadlines and the arrival's guarded queue state."""
    sim = fork.simulator
    end = max((sim.minute_of(b.request.deadline) for b in committed), default=sim.minute)
    first = True
    guest_waits = False
    while first or sim.minute < end:
        if first and guest_id is not None:
            await control_loop.on_event(events[-1], fork, batch=tuple(events[:-1]))
            diagnostics = getattr(fork.scheduler, "last_diagnostics", {})
            if ReasonCode.REJECTED_BEFORE_APPLY in diagnostics.get("reason_codes", ()):
                raise GuestForecastUnavailableError
        else:
            await control_loop.on_minute(fork, events)
        await control_loop.settle_rollout_safety(fork)
        if fork.has_pending_safety():
            raise GuestForecastUnavailableError
        # Match live expiry without applying the proposed command or changing a live approval.
        for expired in expire_overdue(fork.store.pending_approvals(), sim.now):
            fork.sinks.save_approval(expired)
        if first and guest_id is not None:
            session = sim.queue.sessions.get(guest_id)
            if session is None or session.state not in ("QUEUED", "CHARGING", "FINISHED"):
                raise GuestForecastUnavailableError
            guest_waits = session.state == "QUEUED"
        first = False
        if sim.minute >= end:
            break
        previous_minute = sim.minute
        fork.advance_clock(minutes=1)
        if sim.minute <= previous_minute:
            raise GuestForecastUnavailableError
        events = fork.take_events()
    delivered = {row.booking_id: row.delivered_kwh_by_deadline for row in sim.outcomes()}
    return {
        b.booking_id: max(0.0, b.energy.grid_energy_kwh - delivered.get(b.booking_id, 0.0)) for b in committed
    }, guest_waits


class GuestForecastUnavailableError(Exception):
    """The isolated rollout could not confirm an admissible physical state."""


def run_sync(coro):
    """Chạy coroutine từ code đồng bộ — kể cả khi đang ở trong event loop (chạy ở thread riêng)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    box: dict = {}

    def target() -> None:
        try:
            box["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001 — chuyển lỗi về thread gọi
            box["error"] = exc

    worker = threading.Thread(target=target)
    worker.start()
    worker.join()
    if "error" in box:
        raise box["error"]
    return box["value"]
