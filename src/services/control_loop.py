"""Vòng điều khiển MPC — chạy ngay khi có sự kiện, và theo bước LP nếu bật vòng nền (FR6, FR8).

    StationEvent ─► [POWER_LIMIT_CHANGED: guard.emergency.curtail_to_limit → dispatcher.submit NGAY]
                 ─► [HARD_LIMIT_VIOLATED (guard.after_apply_failsafe, bật trong station.yaml — Final Acceptance §1):
                     TRƯỚC khi tiến đồng hồ; aggregate_power → guard.emergency.curtail_to_hard_limits,
                     charging_model / acceptance → guard.emergency.stop_faulty_vehicles + giữ an toàn → dispatcher.submit]

Sự kiện trạm của MỌI consumer gọi `rt.sync_clock()` nằm ở `rt.outbox` tới khi on_event / run_forever /
deliver_pending nhận (Final Acceptance §1.2) — không đường nào bỏ sự kiện.
                 ─► build_planning_context(rt) ─► rt.scheduler.plan() → SchedulePlan v+1
                 ─► diff_commands() → Command[] (chỉ bước t=0 — receding horizon)
                 ─► guard.dispatcher.submit(commands, ctx, rt.simulator, rt.sinks)
                 ─► lưu lịch + WebSocket: schedule_changed / command_blocked / approval_request

Hai cách on_event được gọi (ADR-007):
  1. NGAY TRONG REQUEST: service phát sự kiện qua event_bus.publish → on_event chạy xong rồi
     request mới trả. Đặt lịch xong là có lịch mới, không phụ thuộc vòng nền (Render free ngủ).
  2. Vòng nền run_forever: chỉ lo việc theo THỜI GIAN (bước simulator, TICK, hết hạn phê duyệt).
     Bật bằng CONTROL_LOOP_ENABLED, mặc định tắt.

Benchmark (simulation_service) gọi CÙNG on_event với runtime mô phỏng — số đo offline phản
ánh đúng code production (MT4, MT5).

Owner: TV3 (khung) + TV1 (gọi optimizer). Task: T2.6; phê duyệt T3.2; đo MT5 ở T3.7.
"""

import asyncio
import dataclasses
import logging
import time
from datetime import timedelta
from typing import Literal
from uuid import uuid4

from src.guard import approval as approval_rules
from src.guard import dispatcher, emergency
from src.guard.physical import adapter as physical
from src.guard.rules import GuardContext
from src.models.api import ErrorCode, Notification, NotificationKind
from src.models.charging import BookingStatus, SchedulePlan, ServiceClass
from src.models.control import (
    Approval,
    ApprovalStatus,
    Command,
    CommandSource,
    CommandType,
    DecisionLogEntry,
    Role,
    quantize_kw,
)
from src.models.events import EventType, StationEvent, ViolationKind, WsMessage, WsMessageType
from src.models.physical_constraints import TOL
from src.models.planning import PlanningContext
from src.models.station import LoadPoint, StationState
from src.services import decision_trace, solver
from src.services.errors import DomainError
from src.services.hybrid_planner import POWER_TOL_KW
from src.services.runtime import SAFETY_ATTEMPT_LIMIT, StationRuntime

logger = logging.getLogger(__name__)


def _ws(kind: WsMessageType, payload, rt: StationRuntime) -> WsMessage:
    return WsMessage(type=kind, payload=payload.model_dump(mode="json"), sent_at=rt.clock())


async def on_event(event: StationEvent, rt: StationRuntime, *, batch: tuple[StationEvent, ...] = ()) -> SchedulePlan:
    with rt.bind_run():
        rt.check_authority()
        return await _on_event(event, rt, batch=batch)


async def _on_event(event: StationEvent, rt: StationRuntime, *, batch: tuple[StationEvent, ...] = ()) -> SchedulePlan:
    """Tính lại lịch cho một sự kiện, tuần tự dưới rt.lock. Mục tiêu p95 ≤ 2 s (MT5).

    `batch`: các sự kiện khác của CÙNG thời điểm (đã xảy ra, ghi nhận + đồng bộ trạng thái booking) — gộp vào một lần
    tính lại thay vì replan trùng (ADR-019 Phase 3). Việc nặng (solver) chạy trên thread solver duy nhất
    (services/solver.py) để không chặn WebSocket.
    """
    rt.retain_safety_events((*batch, event))
    async with rt.decision_lock():
        if rt.plan is not None and not batch and event.event_id in rt._delivered_mutation_events:
            return rt.plan
        plan = await _on_event_locked(event, rt, batch)
    if (
        rt.negotiation_hook is not None
        and event.type != EventType.HARD_LIMIT_VIOLATED
        and not any(e.type == EventType.HARD_LIMIT_VIOLATED for e in batch)
        and not rt.has_pending_safety()
    ):
        try:
            rt.negotiation_hook(rt, event)
        except Exception:
            logger.exception("control_loop.negotiation_hook: lỗi kích hoạt quét thương lượng")
    return plan


async def _on_event_locked(event: StationEvent, rt: StationRuntime, batch: tuple[StationEvent, ...]) -> SchedulePlan:
    started = time.perf_counter()
    _remember_loop(rt)
    correlation_id = uuid4().hex  # DecisionTrace của lần tính lại này; gắn vào mọi Command nó sinh ra
    emergency_entries: list[DecisionLogEntry] = []
    safety_deliveries: list[SafetyDelivery] = []
    incoming = _merge_pending(rt, (*batch, event))
    violated = [e for e in incoming if e.type == EventType.HARD_LIMIT_VIOLATED]
    if violated:
        safety_deliveries.append(await _deliver_safety(rt, violated, correlation_id))
    rt.advance_clock()
    incoming_ids = {e.event_id for e in incoming}
    fresh = tuple(e for e in _merge_pending(rt, ()) if e.event_id not in incoming_ids)
    violated_now = [e for e in fresh if e.type == EventType.HARD_LIMIT_VIOLATED]
    if violated_now:
        safety_deliveries.append(await _deliver_safety(rt, violated_now, correlation_id))
    for delivery in safety_deliveries:
        emergency_entries.extend(delivery.entries)
    side_events = (*[e for e in incoming if e.event_id != event.event_id], *fresh)
    decision_trace.close_open_safely(rt)
    for e in (*side_events, event):
        rt.store.record_event(e)
        await rt.sinks.notify(_ws(WsMessageType.EVENT, e, rt), None)
    for e in (*side_events, event):
        if e.type == EventType.POWER_LIMIT_CHANGED and e.new_power_limit_kw is not None:
            emergency_entries += await _emergency(rt, e.new_power_limit_kw, correlation_id)
    _sync_booking_status(rt, (*side_events, event))

    ctx = build_planning_context(rt)
    plan = await solver.run_async(rt.scheduler.plan, ctx)
    rt.check_authority()
    version = max(rt.plan.version if rt.plan else 0, ctx.state.schedule_version) + 1
    plan = plan.model_copy(update={"version": version})
    terminal_setpoints = getattr(rt.scheduler, "last_terminal_setpoints", None)
    held_dc_power = {}
    if getattr(rt.simulator, "dc_model_name", None) == "vinfast_profiles_v0_1":
        dc_ports = {c.connector_id for c in ctx.config.connectors if c.zone == "DC"}
        held_dc_power = {
            c.connector_id: c.power_kw
            for c in rt.simulator.safety_state().connectors
            if c.connector_id in dc_ports and c.booking_id
        }
    wanted = [
        c.model_copy(update={"correlation_id": correlation_id})
        for c in diff_commands(
            rt.plan,
            plan,
            ctx.state,
            terminal_setpoints=terminal_setpoints,
            held_dc_power=held_dc_power,
        )
    ]
    exclusions: list[dict] = []
    commands = _filter_held(rt, wanted, exclusions) if not rt.has_pending_safety() else []
    entries = []
    if commands:
        rt.check_authority()
        entries = await dispatcher.submit(
            commands,
            build_guard_context(rt, None),
            rt.simulator,
            rt.sinks,
            approval_ttl_minutes=rt.config.guard.approval_ttl_minutes,
        )
    decision_trace.open_trace_safely(
        rt,
        correlation_id=correlation_id,
        event=event,
        batch=side_events,
        plan=plan,
        entries=entries,
        emergency=emergency_entries,
        command_exclusions=exclusions,
        failsafe=[entry for delivery in safety_deliveries for entry in delivery.entries],
        safety_outcomes=[delivery.evidence for delivery in safety_deliveries],
    )
    rt.plan = plan
    rt.store.save_plan(plan)
    if rt.live:
        rt._delivered_mutation_events.extend(
            item.event_id
            for item in (*side_events, event)
            if item.type
            in {
                EventType.BOOKING_CREATED,
                EventType.BOOKING_CHANGED,
                EventType.BOOKING_CANCELLED,
                EventType.CONNECTOR_FAULT,
                EventType.CONNECTOR_RESTORED,
                EventType.POWER_LIMIT_CHANGED,
            }
        )
    _sync_booking_status(rt, (*side_events, event))
    _record_load(rt)
    rt.recorder.replan_durations_s.append(time.perf_counter() - started)
    await rt.sinks.notify(_ws(WsMessageType.SCHEDULE_CHANGED, plan, rt), None)
    if rt.live:
        from src.services import station_service  # tránh vòng import lúc nạp module

        await rt.sinks.notify(_ws(WsMessageType.STATION_SNAPSHOT, station_service.build_overview(rt), rt), None)
    return plan


def decision_due(simulator, now) -> bool:
    """Tới mốc quyết định kế tiếp do kernel tính (boundary: TOU, xe đến / rời, rút DC, trần 15'), hoặc chưa có."""
    due = getattr(simulator, "next_decision_at", None)
    return due is None or now >= due


async def on_minute(rt: StationRuntime, events: list[StationEvent]) -> SchedulePlan | None:
    """Một phút của vòng điều khiển mô phỏng (benchmark + admission): MỘT lần tính lại cho mọi sự kiện cùng phút.

    Không có sự kiện mà tới mốc quyết định → TICK. Sự cố nguồn đi trước để bảo vệ khẩn cấp chạy ngay (AC5).
    """
    events = list(events)
    if any(e.type == EventType.HARD_LIMIT_VIOLATED for e in events):
        return await on_event(events[-1], rt, batch=tuple(events[:-1]))
    if not events and decision_due(rt.simulator, rt.clock()):
        events.append(StationEvent(type=EventType.TICK, occurred_at=rt.clock()))
    plan = None
    for event in (e for e in events if e.type == EventType.POWER_LIMIT_CHANGED):
        plan = await on_event(event, rt)
    rest = [e for e in events if e.type != EventType.POWER_LIMIT_CHANGED]
    if rest:
        plan = await on_event(rest[-1], rt, batch=tuple(rest[:-1]))
    return plan


async def settle_rollout_safety(rt: StationRuntime) -> None:
    """Retry pending safety at the current fork minute using the G1 delivery and readback."""
    if rt.live:
        raise ValueError("Rollout safety retries require an isolated runtime")
    while rt.has_pending_safety() and rt._safety_attempts < SAFETY_ATTEMPT_LIMIT:
        await on_minute(rt, list(rt.inspect_pending_safety()))


async def run_forever(stop: asyncio.Event, rt: StationRuntime) -> None:
    if stop.is_set():
        return
    with rt.bind_run():
        await _run_forever(stop, rt)


async def _run_forever(stop: asyncio.Event, rt: StationRuntime) -> None:
    """Vòng nền: simulator.step, phát TICK ở mốc quyết định kế tiếp của kernel (boundary: TOU, xe đến / rời, rút DC;
    trần planning_step_minutes), approval.expire_overdue — tới khi `stop` được set."""
    from src.config import get_settings
    from src.services import event_bus

    tick_every = timedelta(minutes=rt.config.optimizer.planning_step_minutes)
    last_tick = rt.clock()
    sleep_s = min(max(60 / get_settings().sim_time_scale, 1.0), 30.0)
    while not stop.is_set():
        try:
            rt.check_authority()
            plan = await advance_live(rt)
            if rt.horizon_reached() and not rt.has_pending_safety() and not rt.outbox:
                assert rt.interactive is not None and rt.authority is not None
                if not rt.interactive.failed and not rt.interactive.due(rt.simulator.now):
                    await _complete_run(rt)
                    stop.set()
                    return
            if not rt.is_interaction_frozen() and not (rt.interactive and rt.interactive.due(rt.simulator.now)):
                now = rt.clock()
                if plan is not None:
                    last_tick = now
                elif now - last_tick >= tick_every or decision_due(rt.simulator, now):
                    await event_bus.publish(StationEvent(type=EventType.TICK, occurred_at=now))
                    last_tick = now
            expire_overdue_approvals(rt)
            from src.services.copilot import negotiation_lifecycle

            if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
                await negotiation_lifecycle.reconcile_pending_negotiations(rt)
            if not rt.negotiation_recovery_blocked and not rt.unresolved_negotiation_applies:
                negotiation_lifecycle.expire_overdue_proposals(rt)
        except Exception:
            if rt.authority is not None and rt.authority.status not in ("created", "active"):
                stop.set()
                return
            logger.exception("control_loop.run_forever: lỗi một vòng, tiếp tục")
        try:
            await asyncio.wait_for(stop.wait(), timeout=sleep_s)
        except TimeoutError:
            pass


async def _complete_run(rt: StationRuntime) -> None:
    from src.services import decision_trace, station_service

    assert rt.authority is not None
    async with rt.booking_lock, rt.lock:
        rt.check_authority()
        decision_trace.close_open_safely(rt)
        # Preserve a final station snapshot before terminalizing the durable
        # records. No further data or command writes are legal afterwards.
        from src.models.run import DemoFinalStation
        from src.services import repository

        rt.authority.final_snapshot = DemoFinalStation(
            station=station_service.build_overview(rt),
            bookings=repository.list_bookings(),
            events=repository.list_events(limit=20),
            config=rt.config,
            policy_id=rt.scheduler.policy_id,
        )
        rt.authority.final_site_map = station_service.site_map_for(rt, None)
        rt.authority.set_status("stopping")
        try:
            rt.authority.claim.complete()
        except Exception:
            rt.authority.set_status("failed")
            raise
        rt.authority.set_status("completed")


async def advance_live(rt: StationRuntime) -> SchedulePlan | None:
    """Run the physics and event-delivery portion of the existing background loop."""
    async with rt.lock:
        _remember_loop(rt)
        rt.advance_clock()
    scenario = rt.interactive
    if scenario is None:
        return await deliver_pending(rt)
    was_blocked = scenario.failed
    await scenario.settle_due(rt)
    plan = await deliver_pending(rt)
    now = rt.simulator.now
    if scenario.failed and not was_blocked:
        from src.services import station_service

        await rt.sinks.notify(_ws(WsMessageType.STATION_SNAPSHOT, station_service.build_overview(rt), rt), None)
    if (
        not scenario.due(now)
        and not rt.is_interaction_frozen()
        and not rt.has_pending_safety()
        and decision_due(rt.simulator, now)
    ):
        plan = await on_event(StationEvent(type=EventType.TICK, occurred_at=now), rt)
    return plan


def expire_overdue_approvals(rt: StationRuntime) -> list[Approval]:
    """AC4: yêu cầu quá hạn → EXPIRED, ghi nhật ký executed=False — KHÔNG thực thi. Vòng nền gọi mỗi lượt."""
    from src.services import repository

    now = rt.clock()
    expired = approval_rules.expire_overdue(repository.overdue_approvals(now), now)
    for approval in expired:
        repository.save_approval(approval)
        repository.append_decision(
            DecisionLogEntry(
                timestamp=now,
                command=approval.command,
                verdict=approval.verdict,
                approval_id=approval.approval_id,
                executed=False,
                note="Hết hạn phê duyệt — không thực thi (AC4)",
            )
        )
    return expired


async def resolve_approval(
    approval_id: str,
    decision: Literal["approve", "reject"],
    actor_id: str,
    rt: StationRuntime | None = None,
    actor_role: Role | None = None,
) -> Approval:
    """Xử lý quyết định Đồng ý / Từ chối của cư dân (S4) hoặc vận hành (S7) — AC4.

    approve → guard.approval.decide → guard.dispatcher.execute_approved (kiểm Guard lần 2).
    reject  → ghi nhật ký executed=False → on_event(REPLAN_REQUESTED), với booking đó nằm trong
              PlanningContext.hard_consent_booking_ids để không đề xuất lại đúng lệnh cũ.
    rt=None nghĩa là runtime live (services.runtime.get_runtime()). Router gọi hàm này, KHÔNG
    gọi thẳng src.guard (tests/test_architecture.py). actor_role do router truyền (lấy từ token).
    """
    from src.services import repository
    from src.services.runtime import get_runtime

    rt = rt or get_runtime()
    pending = repository.get_approval(approval_id)
    if pending is None:
        raise DomainError(ErrorCode.NOT_FOUND, "Không có yêu cầu phê duyệt này")
    if actor_role is None:
        user = repository.get_user(actor_id)
        if user is None:
            raise DomainError(ErrorCode.FORBIDDEN, "Không xác định được vai trò người duyệt")
        actor_role = user.role
    if actor_role == Role.RESIDENT and pending.requested_from != actor_id:
        raise DomainError(ErrorCode.NOT_FOUND, "Không có yêu cầu phê duyệt này")  # không lộ approval của người khác
    async with rt.decision_lock():
        rt.advance_clock()  # keep pending events in the outbox
        rt.check_authority()
        pending = repository.get_approval(approval_id)
        if pending is None or (actor_role == Role.RESIDENT and pending.requested_from != actor_id):
            raise DomainError(ErrorCode.NOT_FOUND, "Không có yêu cầu phê duyệt này")
        decided = approval_rules.decide(pending, decision, actor_id, actor_role, rt.clock())
        repository.save_approval(decided)
        if decided.status == ApprovalStatus.APPROVED:
            entry = await dispatcher.execute_approved(
                decided,
                build_guard_context(rt, None),
                rt.simulator,
                rt.sinks,
                safety_holds=frozenset(rt.safety_hold_booking_ids),
                safety_pending=rt.has_pending_safety(),
            )
            decided = decided.model_copy(update={"executed": bool(entry.executed)})
            repository.save_approval(decided)
        else:
            repository.append_decision(
                DecisionLogEntry(
                    timestamp=rt.clock(),
                    command=decided.command,
                    verdict=decided.verdict,
                    approval_id=decided.approval_id,
                    approved_by=actor_id,
                    executed=False,
                    note="Bị từ chối — không thực thi (AC4)",
                )
            )
            decided = decided.model_copy(update={"executed": False})
            repository.save_approval(decided)
            if decided.command.booking_id:
                rt.rejected_booking_ids.add(decided.command.booking_id)
    await on_event(StationEvent(type=EventType.REPLAN_REQUESTED, occurred_at=rt.clock(), detail="Sau phê duyệt"), rt)
    return decided


def build_planning_context(rt: StationRuntime) -> PlanningContext:
    """Gom dữ kiện cho optimizer: trạng thái, booking còn hiệu lực và biểu giá."""
    return PlanningContext(
        now=rt.clock(),
        state=rt.simulator.state(),
        bookings=tuple(rt.store.active_bookings()),
        config=rt.config,
        tariff=rt.tariff,
        hard_consent_booking_ids=frozenset(rt.rejected_booking_ids),
    )


def build_guard_context(rt: StationRuntime, actor_role: Role | None) -> GuardContext:
    """Gom dữ kiện cho 7 luật: state mới nhất, booking, lệnh gần đây. actor_role=None = hệ thống."""
    return GuardContext(
        now=rt.clock(),
        state=rt.simulator.state(),
        config=rt.config,
        actor_role=actor_role,
        bookings={b.booking_id: b for b in rt.store.active_bookings()},
        recent_commands=tuple(rt.recent_commands),
    )


def diff_commands(
    previous: SchedulePlan | None,
    new: SchedulePlan,
    state: StationState,
    *,
    terminal_setpoints: dict[str, float] | None = None,
    held_dc_power: dict[str, float] | None = None,
) -> list[Command]:
    """So lịch mới với trạng thái trạm → lệnh cho bước ĐẦU: ASSIGN_CONNECTOR rồi SET_POWER.

    Chỉ áp bước t=0 (receding horizon). Xe đang chờ chỉ được gán khi lịch cho nó cổng NGAY (không còn trong
    new.queue) và cổng đó đang trống. Công suất 0 = dừng (SET_POWER 0), nên luật anti_flapping vẫn áp.
    `previous` không dùng để quyết lệnh — trạng thái thật của trạm mới là gốc so sánh.
    """
    first_power = {
        s.booking_id: next((slot.power_kw for slot in s.slots if slot.start == new.horizon_start), 0.0)
        for s in new.sessions
    }
    planned_connector = {s.booking_id: s.connector_id for s in new.sessions if s.connector_id}
    occupant = {c.connector_id: c.booking_id for c in state.connectors}
    waiting = set(state.queue) - set(new.queue)

    def command(ctype: CommandType, connector_id: str, booking_id: str | None, power: float | None = None) -> Command:
        return Command(
            type=ctype,
            connector_id=connector_id,
            power_kw=power,
            booking_id=booking_id,
            source=CommandSource.OPTIMIZER,
            issued_by="optimizer",
            based_on_schedule_version=state.schedule_version,
            based_on_state_at=state.timestamp,
            created_at=state.timestamp,
            reason=f"Lịch v{new.version} ({new.policy_id})",
        )

    commands: list[Command] = []
    for booking_id in sorted(waiting):
        connector_id = planned_connector.get(booking_id)
        if connector_id and occupant.get(connector_id) is None:
            commands.append(command(CommandType.ASSIGN_CONNECTOR, connector_id, booking_id))
            occupant[connector_id] = booking_id
    for conn in state.connectors:
        booking_id = occupant.get(conn.connector_id)
        desired = first_power.get(booking_id, 0.0) if booking_id else 0.0
        current = conn.power_kw if conn.booking_id == booking_id else 0.0
        terminal = (terminal_setpoints or {}).get(booking_id)
        held = (held_dc_power or {}).get(conn.connector_id, current)
        if terminal is not None and 0 < desired == terminal:
            # Compare to exact held command, not clipped/rounded display readback.
            if desired != held:
                commands.append(command(CommandType.SET_POWER, conn.connector_id, booking_id, desired))
        elif abs(desired - current) > POWER_TOL_KW or (
            desired == 0 and conn.connector_id in (held_dc_power or {}) and held > 0
        ):
            commands.append(command(CommandType.SET_POWER, conn.connector_id, booking_id, quantize_kw(desired)))
    return commands


# ---- nội bộ ------------------------------------------------------------------------------


async def _emergency(
    rt: StationRuntime, new_limit_kw: float, correlation_id: str | None = None
) -> list[DecisionLogEntry]:
    """AC5: hạ công suất NGAY, độc lập optimizer; báo cư dân SAU. Trả nhật ký lệnh (cho DecisionTrace)."""
    state = rt.simulator.state()
    # Align GuardContext.now with state.timestamp (matching _failsafe) for internal load-reduction emergency
    # commands so clock lag / pending_safety pauses never block AC5 curtailment via stale_state.
    now = state.timestamp
    commands = emergency.curtail_to_limit(state, new_limit_kw, now, rt.config.power_conversion_efficiency)
    if not commands:
        return []
    commands = [c.model_copy(update={"correlation_id": correlation_id}) for c in commands]
    ctx = dataclasses.replace(build_guard_context(rt, None), now=now)
    rt.check_authority()
    entries = await dispatcher.submit(commands, ctx, rt.simulator, rt.sinks)
    await _notify_curtailed(rt, entries)
    return entries


async def deliver_pending(rt: StationRuntime) -> SchedulePlan | None:
    with rt.bind_run():
        rt.check_authority()
        return await _deliver_pending(rt)


async def _deliver_pending(rt: StationRuntime) -> SchedulePlan | None:
    """Final Acceptance §1.2: giao sự kiện còn trong `rt.outbox` (do consumer bất kỳ gọi `sync_clock`) cho control_loop —
    MỘT lần tính lại như `on_minute` (fail-safe chạy trước khi tiến đồng hồ). Outbox rỗng (đã có người nhận) ⇒ không làm gì.
    """
    async with rt.decision_lock():
        events = rt.take_events()
        if not events:
            return None
        try:
            return await _on_event_locked(events[-1], rt, tuple(events[:-1]))
        except Exception:
            logger.exception("control_loop.deliver_pending: lỗi khi giao %d sự kiện trạm", len(events))
            return None


def _remember_loop(rt: StationRuntime) -> None:
    """Vòng sự kiện sở hữu `rt.lock` — để đường đọc đồng bộ (threadpool) lên lịch giao sự kiện về đúng vòng này."""
    if rt.loop is None:
        rt.loop = asyncio.get_running_loop()


def _merge_pending(rt: StationRuntime, given: tuple[StationEvent, ...]) -> tuple[StationEvent, ...]:
    """Sự kiện chưa giao trong outbox (bỏ trùng với sự kiện được truyền vào, theo event_id) rồi tới `given`."""
    ids = {e.event_id for e in given}
    return (*[e for e in rt.take_events() if e.event_id not in ids], *given)


@dataclasses.dataclass(frozen=True)
class SafetyDelivery:
    entries: list[DecisionLogEntry]
    evidence: dict


def _safety_requirements(events: list[StationEvent]) -> tuple[set[str], bool]:
    faults: set[str] = set()
    known = True
    for event in events:
        vehicle_fault = any(kind != ViolationKind.AGGREGATE_POWER for kind in event.violation_kinds)
        if vehicle_fault:
            faults.update(event.violation_booking_ids)
        if not event.violation_kinds or (vehicle_fault and not event.violation_booking_ids):
            known = False
    return faults, known


def _safety_resolved(rt: StationRuntime, events: list[StationEvent]) -> bool:
    faults, known = _safety_requirements(events)
    if not known or not faults <= rt.safety_hold_booking_ids:
        return False
    return site_allocation_safe(rt)


def site_allocation_safe(rt: StationRuntime) -> bool:
    """Verify the applied setpoints against the existing Guard limits."""
    state = rt.simulator.safety_state()
    if any(c.booking_id in rt.safety_hold_booking_ids and c.power_kw > 0 for c in state.connectors):
        return False
    power = {c.connector_id: c.power_kw for c in state.connectors}
    occupants = {c.connector_id: c.booking_id for c in state.connectors}
    return physical.check_site_allocation(rt.config, state, power, occupants) is None and all(
        c.power_kw <= c.max_power_kw + TOL for c in state.connectors
    )


def _dispatch_status(entries: list[DecisionLogEntry]) -> str:
    if not entries:
        return "no_commands"
    executed = sum(entry.executed for entry in entries)
    if executed == len(entries):
        return "executed"
    if executed:
        return "partially_executed"
    return "pending" if any(entry.approval_id for entry in entries) else "blocked"


async def _deliver_safety(rt: StationRuntime, events: list[StationEvent], correlation_id: str) -> SafetyDelivery:
    entries: list[DecisionLogEntry] = []
    attempt = None
    delivery = "not_needed"
    dispatch = "not_attempted"
    resolved = _safety_resolved(rt, events)
    if not resolved:
        attempt = rt.begin_safety_attempt()
        delivery = "retry_exhausted"
        if attempt is not None:
            try:
                entries = await _failsafe(rt, events, correlation_id)
                delivery, dispatch = "completed", _dispatch_status(entries)
            except (Exception, asyncio.CancelledError) as exc:
                resolved = _safety_resolved(rt, events)
                if resolved:
                    rt.acknowledge_safety(events)
                logger.error(
                    "safety_delivery_failed correlation_id=%s attempt=%d resolved=%s error_type=%s",
                    correlation_id,
                    attempt,
                    resolved,
                    type(exc).__name__,
                )
                if not resolved or isinstance(exc, asyncio.CancelledError):
                    raise
                delivery, dispatch = "failed", "unknown"
            else:
                resolved = _safety_resolved(rt, events)
        if not resolved and attempt is not None:
            logger.error(
                "safety_unresolved clock_paused=true correlation_id=%s attempt=%d retry_limit=%d dispatch=%s",
                correlation_id,
                attempt,
                SAFETY_ATTEMPT_LIMIT,
                dispatch,
            )
        elif not resolved and attempt is None:
            logger.error(
                "safety_retry_exhausted degraded=true clock_paused=true correlation_id=%s retry_limit=%d",
                correlation_id,
                SAFETY_ATTEMPT_LIMIT,
            )
    if resolved:
        rt.acknowledge_safety(events)
    return SafetyDelivery(
        entries,
        {
            "event_ids": [event.event_id for event in events],
            "attempt": attempt,
            "delivery": delivery,
            "dispatch": dispatch,
            "resolution": "resolved" if resolved else "unresolved",
        },
    )


async def _failsafe(
    rt: StationRuntime, events: list[StationEvent], correlation_id: str | None = None
) -> list[DecisionLogEntry]:
    """Final Review §4.5b + Final Acceptance §1.4: trạm báo vi phạm cứng SAU khi áp ⇒ xử lý an toàn NGAY qua
    guard/dispatcher.py (ADR-002), độc lập optimizer; sau đó on_event tính lại lịch như mọi sự kiện.

    - charging_model / acceptance (giảm tải tổng không sửa được): ngắt công suất cổng của xe lỗi (SET_POWER 0,
      EMERGENCY), giữ booking trong `rt.safety_hold_booking_ids` (không cấp lại công suất / gán cổng), log ERROR để báo
      vận hành; sự kiện (có `violation_kinds`) đã tới WebSocket vận hành và DecisionTrace.
    - aggregate_power (tủ / vùng / lưới) hoặc chưa phân loại: co đều về trong mọi trần (`curtail_to_hard_limits`).
    Trả nhật ký lệnh (DecisionTrace: emergency).
    """
    state = rt.simulator.safety_state()
    # Thời điểm của TRẠM (= rt.clock() khi trạm đã bắt kịp): fail-safe có thể chạy khi catch-up đang dừng ở phút vi
    # phạm (§1.3) — lệnh dựa trên đúng trạng thái đó, không bị luật stale_state coi là cũ so với đồng hồ runtime.
    now = state.timestamp
    detail = events[-1].detail
    faulty, _ = _safety_requirements(events)
    kinds = list(dict.fromkeys(k for e in events for k in e.violation_kinds))
    commands: list[Command] = []
    if faulty:
        new_holds = faulty - rt.safety_hold_booking_ids
        rt.safety_hold_booking_ids |= faulty
        commands += emergency.stop_faulty_vehicles(state, faulty, now, kinds, detail, force=new_holds)
        if new_holds:
            logger.error(
                "fail-safe sau khi áp: lỗi %s của xe %s — giảm tải không sửa được: ngắt công suất cổng, cần vận hành "
                "kiểm tra (correlation_id=%s)",
                ", ".join(kinds),
                ", ".join(sorted(new_holds)),
                correlation_id,
            )
    stopped = {c.connector_id for c in commands}
    commands += [
        c for c in emergency.curtail_to_hard_limits(state, rt.config, now, detail) if c.connector_id not in stopped
    ]
    logger.warning(
        "fail-safe sau khi áp: %s — %d lệnh an toàn (correlation_id=%s)", detail, len(commands), correlation_id
    )
    if not commands:
        return []
    commands = [c.model_copy(update={"correlation_id": correlation_id}) for c in commands]
    ctx = dataclasses.replace(build_guard_context(rt, None), now=now)
    rt.check_authority()
    entries = await dispatcher.submit(commands, ctx, rt.simulator, rt.sinks)
    await _notify_curtailed(rt, entries, "Đã giảm công suất sạc để trạm về trong giới hạn an toàn")
    return entries


async def _notify_curtailed(
    rt: StationRuntime, entries: list[DecisionLogEntry], title: str = "Đã giảm công suất sạc do nguồn điện giảm"
) -> None:
    """Báo cư dân SAU khi lệnh giảm tải khẩn cấp đã áp (AC5)."""
    bookings = {b.booking_id: b for b in rt.store.active_bookings()}
    for entry in entries:
        booking = bookings.get(entry.command.booking_id or "")
        if not entry.executed or booking is None or booking.service_class == ServiceClass.BEST_EFFORT:
            continue
        note = Notification(
            notification_id=entry.entry_id,
            kind=NotificationKind.EMERGENCY_CURTAILMENT,
            title=title,
            body=f"Công suất còn {entry.command.power_kw:g} kW. Lịch sẽ được tính lại để giữ cam kết nếu còn khả thi.",
            created_at=rt.clock(),
        )
        rt.store.add_notification(booking.resident_id, note)
        await rt.sinks.notify(_ws(WsMessageType.NOTIFICATION, note, rt), booking.resident_id)


def _filter_held(rt: StationRuntime, commands: list[Command], exclusions: list[dict] | None = None) -> list[Command]:
    """Keep existing dispatch behavior and record every applicable reason in precedence order."""
    if not commands:
        return commands
    held = {a.command.booking_id for a in rt.store.pending_approvals() if a.command.booking_id}
    bookings = {b.booking_id: b for b in rt.store.active_bookings()}
    kept = []
    for cmd in commands:
        reasons = []
        if cmd.booking_id in held:
            reasons.append("PENDING_APPROVAL")
        if cmd.booking_id in rt.safety_hold_booking_ids and not _stops_power(cmd):
            reasons.append("SAFETY_HOLD")
        if cmd.booking_id in rt.rejected_booking_ids and approval_rules.requires_approval(
            cmd, bookings.get(cmd.booking_id)
        ):
            reasons.append("REJECTED_CONSENT")
        if not reasons:
            kept.append(cmd)
        elif exclusions is not None:
            exclusions.append(
                {
                    "command_id": cmd.command_id,
                    "correlation_id": cmd.correlation_id,
                    "booking_id": cmd.booking_id,
                    "connector_id": cmd.connector_id,
                    "type": cmd.type.value,
                    "requested_output_kw": cmd.power_kw,
                    "primary_reason": reasons[0],
                    "reasons": reasons,
                }
            )
    return kept


def _stops_power(cmd: Command) -> bool:
    return cmd.type == CommandType.STOP or (cmd.type == CommandType.SET_POWER and (cmd.power_kw or 0.0) <= 0.0)


def _sync_booking_status(rt: StationRuntime, events) -> None:
    """Trạng thái booking theo trạng thái vật lý của trạm: cắm → CHARGING, chờ → QUEUED, rời → COMPLETED."""
    state = rt.simulator.state()
    plugged = {c.booking_id: c.connector_id for c in state.connectors if c.booking_id}
    waiting = set(state.queue)
    departed = {e.booking_id for e in events if e.type == EventType.VEHICLE_DEPARTED and e.booking_id}
    faulted_connectors = {e.connector_id for e in events if e.type == EventType.CONNECTOR_FAULT and e.connector_id}
    present = {s.booking_id for s in state.sessions}
    now = rt.clock()
    for booking in rt.store.active_bookings():
        status, connector = booking.status, booking.connector_id
        committed = booking.service_class == ServiceClass.COMMITTED
        if booking.booking_id in departed or (booking.booking_id not in present and booking.request.deadline <= now):
            status = BookingStatus.COMPLETED
        elif booking.booking_id in plugged:
            status, connector = BookingStatus.CHARGING, plugged[booking.booking_id]
        elif booking.booking_id in waiting:
            status = BookingStatus.QUEUED
            if not committed:
                connector = None
        if committed and rt.plan and booking.booking_id not in plugged:
            session = next((s for s in rt.plan.sessions if s.booking_id == booking.booking_id), None)
            connector = session.connector_id if session and session.connector_id else connector
        if committed and rt.live and booking.connector_id and booking.connector_id in faulted_connectors:
            rt.store.add_notification(
                booking.resident_id,
                Notification(
                    notification_id=f"ntf-{uuid4().hex[:12]}",
                    kind=NotificationKind.EMERGENCY_CURTAILMENT,
                    title="Sự cố cổng sạc",
                    body=(
                        f"Cổng {booking.connector_id} gặp sự cố kỹ thuật — "
                        f"hệ thống đang tự động điều phối lại lịch sạc cho mã {booking.booking_id}."
                    ),
                    created_at=now,
                ),
            )
        if (status, connector) != (booking.status, booking.connector_id):
            rt.store.save_booking(booking.model_copy(update={"status": status, "connector_id": connector}))
            if rt.live and committed:
                if booking.status != BookingStatus.CHARGING and status == BookingStatus.CHARGING:
                    rt.store.add_notification(
                        booking.resident_id,
                        Notification(
                            notification_id=f"ntf-{uuid4().hex[:12]}",
                            kind=NotificationKind.INFO,
                            title="Xe đã bắt đầu sạc",
                            body=(
                                f"Xe của bạn đang sạc tại cổng {connector or 'trạm'} "
                                f"(mã {booking.booking_id}), mục tiêu {booking.request.soc_target}%."
                            ),
                            created_at=now,
                        ),
                    )
                elif booking.status != BookingStatus.COMPLETED and status == BookingStatus.COMPLETED:
                    rt.store.add_notification(
                        booking.resident_id,
                        Notification(
                            notification_id=f"ntf-{uuid4().hex[:12]}",
                            kind=NotificationKind.INFO,
                            title="Phiên sạc đã hoàn tất",
                            body=f"Xe của bạn đã hoàn tất phiên sạc {booking.booking_id}. Bạn có thể kiểm tra ở mục Lịch sạc.",
                            created_at=now,
                        ),
                    )


def _record_load(rt: StationRuntime) -> None:
    state = rt.simulator.state()
    rt.store.record_load(
        LoadPoint(
            timestamp=state.timestamp, total_power_kw=state.total_power_kw, power_limit_kw=state.available_power_kw
        )
    )
