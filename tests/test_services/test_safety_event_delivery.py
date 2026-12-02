"""Final Acceptance §1 — giao sự kiện an toàn (P0).

1. Mọi consumer gọi `rt.sync_clock()` (quote, session_view, queue_status, overview, …) KHÔNG bỏ sự kiện trạm: sự kiện
   vào `rt.outbox` và được giao cho control_loop (`deliver_pending`) — `hard_limit_violated` tới được fail-safe.
2. Catch-up nhiều phút dừng ĐÚNG ở phút vi phạm cứng; fail-safe chạy trước khi tích phân các phút còn lại.
3. `curtail_to_hard_limits` đưa trạm về trong MỌI trần (lưới / vùng / tủ).
4. Lỗi charging model (giảm tải tổng không sửa được) ⇒ ngắt công suất cổng của xe lỗi, giữ an toàn, ghi loại vi phạm
   trong sự kiện + DecisionTrace; các xe khác không bị co.
"""

import asyncio
import concurrent.futures
import dataclasses
from datetime import datetime, timedelta

import pytest

pytest.importorskip("ev2gym")

from src.guard import emergency  # noqa: E402
from src.guard.physical import adapter as physical  # noqa: E402
from src.models.charging import StrategyName  # noqa: E402
from src.models.control import CommandSource, CommandType, Role  # noqa: E402
from src.models.events import EventType, StationEvent, ViolationKind  # noqa: E402
from src.models.identity import UserRecord  # noqa: E402
from src.services import catalog, charging_service, control_loop, repository, runtime, station_service  # noqa: E402
from src.services.runtime import build_sim_runtime, visit_of  # noqa: E402
from tests.factories import NOW, VN, booking  # noqa: E402
from tests.factories import state as station_state  # noqa: E402

T0 = datetime(2026, 11, 23, 18, 0, tzinfo=NOW.tzinfo)
SILENT_LIMIT_KW = 30.0


def _fleet(now):
    return (
        booking("dc-a", zone="DC", kwh=40, hours=1.5, now=now),
        booking("dc-b", zone="DC", kwh=40, hours=1.5, now=now),
        booking("ac-a", zone="AC", kwh=20, hours=3, now=now),
    )


async def _wait_deliveries(rt) -> None:
    for future in list(rt.deliveries):
        if isinstance(future, concurrent.futures.Future):
            await asyncio.wrap_future(future)
        else:
            await future


# ---- 1. đường đọc → fail-safe (runtime live, đồng hồ điều khiển được) ----------------------------------------


@pytest.fixture
def live(monkeypatch, clean_db):
    clock = {"now": T0}
    monkeypatch.setattr(runtime, "_live_clock", lambda config: lambda: clock["now"])
    runtime.reset_runtime()
    rt = runtime.get_runtime()
    assert rt.config.guard.after_apply_failsafe is True  # config vận hành (Final Acceptance §1.1)
    return rt, clock


async def _charging_live(rt):
    for b in _fleet(rt.clock()):
        _save(b)
        rt.simulator.upsert_vehicle(visit_of(b, rt.clock()))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    assert rt.simulator.state().total_power_kw / rt.config.power_conversion_efficiency > SILENT_LIMIT_KW


def _save(b) -> None:
    repository.upsert_user(
        UserRecord(
            user_id=b.resident_id,
            email=f"{b.resident_id}@example.invalid",
            role=Role.RESIDENT,
            display_name=b.resident_id,
            created_at=T0,
        )
    )
    repository.save_booking(b)


def _nearly_full(now):
    """Xe AC 78 → 80 %, hạn 1 h: sạc xong trong vài phút (CHARGE_COMPLETED trước giờ rời)."""
    b = booking("ac-s", zone="AC", kwh=2, hours=1, now=now)
    return b.model_copy(update={"request": b.request.model_copy(update={"soc_now": 78})})


def _emergency_decisions():
    return [d for d in repository.list_decisions(limit=500) if d.command.source == CommandSource.EMERGENCY]


@pytest.mark.parametrize(
    "read",
    [
        lambda: charging_service.queue_status("res-nobody"),
        lambda: charging_service.session_view("res-dc-a"),
        lambda: station_service.overview(),
    ],
    ids=["queue_status", "session_view", "overview"],
)
async def test_event_from_a_read_path_reaches_the_failsafe(live, read):
    rt, clock = live
    await _charging_live(rt)
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW  # nguồn tụt "im lặng": không có POWER_LIMIT_CHANGED
    start, before = sim.minute, sim.applied_constraint_violation_count
    clock["now"] = T0 + timedelta(minutes=5)

    read()  # đường đọc: tiến đồng hồ → vi phạm → sự kiện vào outbox → lên lịch giao cho control_loop
    assert sim.minute == start + 1, "catch-up phải dừng ở phút vi phạm đầu tiên"
    assert [e.type for e in rt.outbox] == [EventType.HARD_LIMIT_VIOLATED]
    assert rt.deliveries, "sự kiện của đường đọc phải được đẩy tới control_loop"
    await _wait_deliveries(rt)

    assert not rt.outbox
    emergency_entries = _emergency_decisions()
    assert emergency_entries and all(d.executed for d in emergency_entries)
    assert sim.minute == start + 5  # các phút còn lại chạy SAU khi fail-safe đã giảm tải
    assert sim.applied_constraint_violation_count == before + 1  # chỉ đúng phút bị phát hiện
    assert sim.state().total_power_kw / rt.config.power_conversion_efficiency <= SILENT_LIMIT_KW + 1e-6
    kinds = {e.type.value for e in repository.list_events(limit=50)}
    assert EventType.HARD_LIMIT_VIOLATED.value in kinds


async def test_event_from_a_threadpool_read_path_reaches_the_failsafe(live):
    """Router đồng bộ chạy trong threadpool: giao về vòng sự kiện của runtime bằng run_coroutine_threadsafe."""
    rt, clock = live
    await _charging_live(rt)
    assert rt.loop is asyncio.get_running_loop()
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] = T0 + timedelta(minutes=3)
    await asyncio.to_thread(charging_service.queue_status, "res-nobody")
    await _wait_deliveries(rt)
    assert _emergency_decisions()
    assert rt.simulator.applied_constraint_violation_count == 1


async def test_runtime_built_in_threadpool_delivers_via_the_registered_app_loop(live, monkeypatch):
    """Runtime dựng trong threadpool (rt.loop = None), vòng nền tắt: lifespan đã ghi vòng của app ⇒ sự kiện của đường
    đọc vẫn tới fail-safe ngay, không nằm chờ outbox tới on_event kế tiếp."""
    rt, clock = live
    await _charging_live(rt)
    rt.loop = None
    monkeypatch.setattr(runtime, "_APP_LOOP", asyncio.get_running_loop())
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] = T0 + timedelta(minutes=3)
    await asyncio.to_thread(charging_service.queue_status, "res-nobody")
    assert rt.deliveries, "phải lên lịch giao trên vòng của app"
    await _wait_deliveries(rt)
    assert not rt.outbox and _emergency_decisions()


async def test_charge_completed_from_a_read_path_is_not_dropped(live):
    rt, clock = live
    short = _nearly_full(rt.clock())
    _save(short)
    rt.simulator.upsert_vehicle(visit_of(short, rt.clock()))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    clock["now"] = T0 + timedelta(minutes=50)
    charging_service.queue_status("res-nobody")
    assert EventType.CHARGE_COMPLETED in {e.type for e in rt.outbox}
    await _wait_deliveries(rt)
    assert not rt.outbox
    assert EventType.CHARGE_COMPLETED.value in {e.type.value for e in repository.list_events(limit=100)}


async def test_pending_events_are_taken_by_the_next_on_event_without_duplicates(live):
    """Không vòng sự kiện nào nhận (deliver=None): outbox chờ on_event kế tiếp; sự kiện truyền lại không bị ghi hai lần."""
    rt, clock = live
    rt.deliver = None
    short = _nearly_full(rt.clock())
    _save(short)
    rt.simulator.upsert_vehicle(visit_of(short, rt.clock()))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    clock["now"] = T0 + timedelta(minutes=50)
    events = rt.sync_clock()
    assert events and list(rt.outbox) == events
    await control_loop.on_minute(rt, events)  # người gọi tự giao (như test luồng) — outbox bỏ trùng theo event_id
    assert not rt.outbox
    recorded = [e.event_id for e in repository.list_events(limit=200)]
    assert len(recorded) == len(set(recorded))
    assert {e.event_id for e in events} <= set(recorded)


# ---- 2. catch-up dừng ở phút vi phạm ------------------------------------------------------------------------


async def _sim_runtime(failsafe: bool):
    config, tariff = catalog.load_station_config(), catalog.load_tariff()
    config = config.model_copy(update={"guard": config.guard.model_copy(update={"after_apply_failsafe": failsafe})})
    scenario = catalog.load_scenario("hybrid_evening")
    start = datetime.combine(datetime(2026, 11, 23).date(), scenario.start_time, tzinfo=VN)
    rt = build_sim_runtime(scenario, StrategyName.SIM_M3A, config, tariff, start)
    for b in _fleet(rt.clock()):
        rt.store.save_booking(b)
        rt.simulator.upsert_vehicle(visit_of(b, rt.clock()))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    await control_loop.on_minute(rt, rt.simulator.step(1))
    return rt


async def test_multi_minute_catch_up_stops_at_the_violation_minute():
    rt = await _sim_runtime(failsafe=True)
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    start, before = sim.minute, sim.applied_constraint_violation_count
    events = sim.step(10)
    assert sim.minute == start + 1  # 9 phút còn lại KHÔNG bị tích phân với setpoint đang vi phạm
    assert sim.applied_constraint_violation_count == before + 1
    (violation,) = [e for e in events if e.type == EventType.HARD_LIMIT_VIOLATED]
    assert violation.violation_kinds == [ViolationKind.AGGREGATE_POWER]
    assert violation.occurred_at == sim.now

    # Không ai xử lý (fail-safe chưa chạy) ⇒ lần sau cùng vi phạm: không dừng lại nữa (đồng hồ không bị treo),
    # vẫn phát sự kiện để fail-safe thử lại.
    events = sim.step(3)
    assert sim.minute == start + 4
    assert [e.type for e in events].count(EventType.HARD_LIMIT_VIOLATED) == 1


async def test_catch_up_without_failsafe_keeps_old_behaviour():
    rt = await _sim_runtime(failsafe=False)
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    start, before = sim.minute, sim.applied_constraint_violation_count
    events = sim.step(10)
    assert sim.minute == start + 10
    assert sim.applied_constraint_violation_count == before + 10
    assert not [e for e in events if e.type == EventType.HARD_LIMIT_VIOLATED]


async def test_failsafe_runs_before_the_clock_advances_in_on_event():
    """Sự kiện vi phạm tới on_event ⇒ giảm tải TRƯỚC `advance_clock`; phút kế tiếp không vi phạm."""
    rt = await _sim_runtime(failsafe=True)
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    events = sim.step(1)
    order: list[str] = []
    real_advance, real_failsafe = rt.advance_clock, control_loop._failsafe

    def advance():
        order.append("advance")
        return real_advance()

    async def failsafe(*args, **kwargs):
        order.append("failsafe")
        return await real_failsafe(*args, **kwargs)

    rt.advance_clock = advance
    control_loop._failsafe = failsafe
    try:
        await control_loop.on_minute(rt, events)
    finally:
        control_loop._failsafe = real_failsafe
    assert order[:2] == ["failsafe", "advance"]
    after = sim.applied_constraint_violation_count
    sim.step(5)
    assert sim.applied_constraint_violation_count == after


# ---- 3. curtail_to_hard_limits về trong mọi trần ----------------------------------------------------------------


def _powered(st, power: dict[str, float]):
    connectors = [c.model_copy(update={"power_kw": power.get(c.connector_id, 0.0)}) for c in st.connectors]
    return st.model_copy(update={"connectors": connectors})


def _with(config, **update):
    return config.model_copy(update=update)


@pytest.mark.parametrize("tier", ["grid", "zone", "cabinet"])
def test_curtail_to_hard_limits_brings_every_tier_back_within_its_cap(tier):
    config = catalog.load_station_config()
    plugged = {"AC-01-1": "ac-a", "AC-02-1": "ac-b", "DC-01-1": "dc-a", "DC-01-2": "dc-b"}
    power = {"AC-01-1": 11.0, "AC-02-1": 11.0, "DC-01-1": 60.0, "DC-01-2": 60.0}
    available = 200.0
    if tier == "grid":
        available = SILENT_LIMIT_KW
    elif tier == "zone":
        config = _with(config, physical_zone_cap_kw={"AC": 22.0, "DC": 80.0}, grid_input_limit_kw=200.0)
    else:
        cabinets = [
            c.model_copy(update={"output_limit_kw": 70.0}) if c.cabinet_id == "DC-01" else c for c in config.cabinets
        ]
        config = _with(config, cabinets=cabinets, grid_input_limit_kw=200.0)
    st = _powered(station_state(plugged, available=available), power)
    occupants = {c.connector_id: c.booking_id for c in st.connectors}
    assert physical.check_site_allocation(config, st, power, occupants) is not None, tier

    commands = emergency.curtail_to_hard_limits(st, config, NOW, tier)
    after = dict(power)
    for cmd in commands:
        assert cmd.source == CommandSource.EMERGENCY and cmd.type == CommandType.SET_POWER
        assert cmd.power_kw <= power[cmd.connector_id]
        after[cmd.connector_id] = cmd.power_kw
    assert physical.check_site_allocation(config, st, after, occupants) is None, tier


# ---- 4. lỗi charging model: giảm tải tổng không sửa được -----------------------------------------------------


async def test_charging_model_fault_is_isolated_not_curtailed():
    rt = await _sim_runtime(failsafe=True)
    sim = rt.simulator
    real_step = sim.adapter.step

    def broken_step(vehicle_id, cabinet, output_kw, minutes):
        delivered = real_step(vehicle_id, cabinet, output_kw, minutes)
        if vehicle_id == "dc-a" and output_kw > 0:
            return dataclasses.replace(delivered, battery_kwh=delivered.battery_kwh * 3)  # năng lượng ≠ SOC: model lỗi
        return delivered

    sim.adapter.step = broken_step
    before_power = {c.connector_id: c.power_kw for c in sim.state().connectors}
    dc_a_port = next(c.connector_id for c in sim.state().connectors if c.booking_id == "dc-a")
    start = sim.minute
    events = sim.step(5)
    assert sim.minute == start + 1  # dừng ở phút vi phạm
    (violation,) = [e for e in events if e.type == EventType.HARD_LIMIT_VIOLATED]
    assert violation.violation_kinds == [ViolationKind.CHARGING_MODEL]
    assert violation.violation_booking_ids == ["dc-a"]
    # Giảm tải tổng không giúp gì: trạm vẫn trong mọi trần tổng
    assert emergency.curtail_to_hard_limits(sim.state(), rt.config, rt.clock()) == []

    decisions: list = []
    original = rt.sinks.log_decision
    rt.sinks = rt.sinks.__class__(
        log_decision=lambda e: (decisions.append(e), original(e)),
        save_approval=rt.sinks.save_approval,
        notify=rt.sinks.notify,
    )
    await control_loop.on_minute(rt, events)
    stops = [d for d in decisions if d.command.source == CommandSource.EMERGENCY]
    assert [(d.command.connector_id, d.command.power_kw, d.executed) for d in stops] == [(dc_a_port, 0.0, True)]
    assert "charging_model" in stops[0].command.reason
    assert rt.safety_hold_booking_ids == {"dc-a"}
    trace = rt.open_trace["trace"]
    assert trace["safety"]["hard_limit_violations"][0]["kinds"] == ["charging_model"]
    assert trace["safety"]["held_booking_ids"] == ["dc-a"]
    others = {c.connector_id: c.power_kw for c in sim.state().connectors if c.booking_id not in (None, "dc-a")}
    assert all(kw > 0 for kw in others.values()) and set(others) <= set(before_power)

    # Lỗi đã cô lập: các phút sau không vi phạm, các lần tính lại không cấp lại công suất cho xe lỗi
    after = sim.applied_constraint_violation_count
    for _ in range(20):
        await control_loop.on_minute(rt, sim.step(1))
    assert sim.applied_constraint_violation_count == after
    assert next(c.power_kw for c in sim.state().connectors if c.booking_id == "dc-a") == 0.0
    closed = rt.recorder.decision_traces
    assert any(d["kind"] == "charging_model" for t in closed for d in t["applied"]["hard_violation_details"])


async def _trip_charging_model(rt):
    sim = rt.simulator
    original = sim.adapter.step

    def broken(vid, cabinet, kw, minutes):
        delivery = original(vid, cabinet, kw, minutes)
        return dataclasses.replace(delivery, battery_kwh=delivery.battery_kwh * 3) if vid == "dc-a" and kw else delivery

    sim.adapter.step = broken
    try:
        events = sim.step(5)
    finally:
        sim.adapter.step = original
    assert any(e.type == EventType.HARD_LIMIT_VIOLATED for e in events)
    await control_loop.on_minute(rt, events)
    return rt


async def test_foundation_fork_keeps_the_hold_after_a_real_trip():
    rt = await _trip_charging_model(await _sim_runtime(failsafe=True))
    fork = runtime.fork_runtime(rt, rt.store.active_bookings())
    assert fork.safety_hold_booking_ids == rt.safety_hold_booking_ids == {"dc-a"}
    assert fork.safety_hold_booking_ids is not rt.safety_hold_booking_ids
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=fork.clock()), fork)
    assert next(c.power_kw for c in fork.simulator.state().connectors if c.booking_id == "dc-a") == 0
    fork.safety_hold_booking_ids.clear()
    assert rt.safety_hold_booking_ids == {"dc-a"}


async def test_foundation_trace_distinguishes_hard_violation_and_no_samples():
    from src.services import decision_trace

    rt = await _trip_charging_model(await _sim_runtime(failsafe=True))
    violated = rt.recorder.decision_traces[-1]
    assert violated["applied"]["hard_violation_details"]
    assert violated["decision"]["guard"]["status"] == "violation"
    assert violated["validation"]["post_apply"] == "violation"
    zero = decision_trace.close_open(rt)
    assert zero["validation"]["post_apply"] == "no_samples"
    assert zero["decision"]["guard"]["status"] == "no_samples"
    assert zero["validation"]["fail_safe"]["status"] == "executed"
    assert zero["safety"]["hard_limit_violations"]


async def test_foundation_safety_hold_has_its_own_command_exclusion():
    rt = await _trip_charging_model(await _sim_runtime(failsafe=True))
    trace = rt.open_trace["trace"]
    assert not rt.store.pending_approvals()
    assert "dc-a" not in trace["held_for_pending_approval"]
    (row,) = [row for row in trace["command_exclusions"] if row["booking_id"] == "dc-a"]
    assert row["primary_reason"] == "SAFETY_HOLD"
    assert row["command_id"] and row["correlation_id"] == trace["correlation_id"]


async def test_threadpool_clock_cannot_step_past_pending_hard_violation(live):
    from threading import Barrier

    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None  # hold delivery until both read consumers have completed
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    before = sim.minute
    clock["now"] += timedelta(minutes=6)
    phase = Barrier(2, timeout=5)

    def first_read():
        saw_violation = any(e.type == EventType.HARD_LIMIT_VIOLATED for e in rt.sync_clock())
        phase.wait()
        return saw_violation

    def second_read():
        phase.wait()
        return rt.sync_clock()

    first, second = await asyncio.gather(asyncio.to_thread(first_read), asyncio.to_thread(second_read))
    assert first
    assert sim.minute == before + 1
    assert not second
    await control_loop.deliver_pending(rt)
    assert sim.state().total_power_kw / rt.config.power_conversion_efficiency <= SILENT_LIMIT_KW + 1e-7


async def test_threadpool_clock_cannot_move_a_trace_boundary_while_solver_waits(live, monkeypatch):
    from threading import Barrier

    from src.services import solver

    rt, clock = live
    await _charging_live(rt)
    before = rt.simulator.minute
    phase = Barrier(2, timeout=5)
    original = solver.run_async

    async def pause(fn, *args):
        await asyncio.to_thread(phase.wait)
        await asyncio.to_thread(phase.wait)
        return await original(fn, *args)

    monkeypatch.setattr(solver, "run_async", pause)

    def read():
        phase.wait()
        clock["now"] += timedelta(minutes=2)
        rt.sync_clock()
        observed = rt.simulator.minute
        phase.wait()
        return observed

    _, observed = await asyncio.gather(
        control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt),
        asyncio.to_thread(read),
    )
    assert observed == before
    assert rt.simulator.minute == before
    rt.sync_clock()
    assert rt.simulator.minute == before + 2


async def test_foundation_records_hold_precedence_and_keeps_emergency_reductions():
    from src.models.control import Approval, ApprovalKind, Command, GuardVerdict

    rt = await _sim_runtime(failsafe=True)
    command = Command(
        type=CommandType.SET_POWER,
        connector_id="DC-01-1",
        power_kw=9,
        booking_id="dc-a",
        source=CommandSource.AGENT,
        issued_by="synthetic",
        based_on_schedule_version=rt.plan.version,
        based_on_state_at=rt.clock(),
        created_at=rt.clock(),
        correlation_id="synthetic-decision",
    )
    rt.rejected_booking_ids.add("dc-a")
    rows = []
    assert control_loop._filter_held(rt, [command], rows) == []
    assert rows[0]["reasons"] == ["REJECTED_CONSENT"]
    rt.safety_hold_booking_ids.add("dc-a")
    rt.sinks.save_approval(
        Approval(
            kind=ApprovalKind.OPERATOR_REVIEW,
            command=command,
            verdict=GuardVerdict(command_id=command.command_id, passed=True, checked_at=rt.clock()),
            requested_from="operator",
            impact_summary="synthetic",
            created_at=rt.clock(),
        )
    )
    rows = []
    assert control_loop._filter_held(rt, [command], rows) == []
    assert rows[0]["primary_reason"] == "PENDING_APPROVAL"
    assert rows[0]["reasons"] == ["PENDING_APPROVAL", "SAFETY_HOLD", "REJECTED_CONSENT"]
    await _trip_charging_model(rt)
    assert any(
        entry["executed"] and entry["power_kw"] == 0 and entry["booking_id"] == "dc-a"
        for entry in rt.open_trace["trace"]["emergency_commands"]
    )


async def test_foundation_failed_safety_delivery_retries_before_clock_advances(live, monkeypatch):
    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    rt.sync_clock()
    minute = sim.minute

    async def interrupted(*_):
        raise RuntimeError("synthetic interruption")

    with monkeypatch.context() as patch:
        patch.setattr(control_loop, "_failsafe", interrupted)
        assert await control_loop.deliver_pending(rt) is None
    assert any(e.type == EventType.HARD_LIMIT_VIOLATED for e in rt.outbox)
    assert rt.sync_clock() == [] and sim.minute == minute
    assert await control_loop.deliver_pending(rt) is not None
    assert sim.minute > minute
    assert sim.state().total_power_kw / rt.config.power_conversion_efficiency <= SILENT_LIMIT_KW + 1e-7


@pytest.mark.parametrize("window", ["trace", "record", "notify", "cancel", "power_emergency"])
async def test_remediation_hard_event_survives_failure_window(live, monkeypatch, window):
    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    event = StationEvent(
        type=EventType.POWER_LIMIT_CHANGED if window == "power_emergency" else EventType.TICK,
        occurred_at=rt.clock(),
        new_power_limit_kw=SILENT_LIMIT_KW if window == "power_emergency" else None,
    )

    def fail(*_):
        raise RuntimeError("synthetic failure window")

    async def fail_async(*_):
        if window == "cancel":
            raise asyncio.CancelledError()
        fail()

    from src.services import decision_trace

    with monkeypatch.context() as patch:
        if window == "trace":
            patch.setattr(decision_trace, "close_open", fail)
        elif window == "record":
            patch.setattr(rt.store, "record_event", fail)
        elif window == "power_emergency":
            patch.setattr(control_loop, "_emergency", fail_async)
        else:
            patch.setattr(rt, "sinks", dataclasses.replace(rt.sinks, notify=fail_async))
        try:
            await control_loop.on_event(event, rt)
        except (RuntimeError, asyncio.CancelledError):
            pass

    assert _emergency_decisions() or any(e.type == EventType.HARD_LIMIT_VIOLATED for e in rt.outbox)
    await control_loop.deliver_pending(rt)
    rt.sync_clock()
    assert sim.minute == 4
    assert _emergency_decisions()


async def test_remediation_mixed_batch_keeps_hard_event_on_power_handler_failure(live, monkeypatch):
    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    (hard,) = [e for e in rt.sync_clock() if e.type == EventType.HARD_LIMIT_VIOLATED]
    power = StationEvent(type=EventType.POWER_LIMIT_CHANGED, occurred_at=rt.clock(), new_power_limit_kw=SILENT_LIMIT_KW)
    rt.queue_events([power])

    async def fail(*_):
        raise RuntimeError("synthetic power handling failure")

    with monkeypatch.context() as patch:
        patch.setattr(control_loop, "_emergency", fail)
        await control_loop.deliver_pending(rt)
    assert _emergency_decisions() or hard in rt.outbox
    await control_loop.deliver_pending(rt)
    rt.sync_clock()
    assert rt.simulator.minute == 4


async def test_remediation_ordinary_outbox_overflow_cannot_evict_hard_event(live):
    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    (hard,) = [e for e in rt.sync_clock() if e.type == EventType.HARD_LIMIT_VIOLATED]
    rt.queue_events([StationEvent(type=EventType.TICK, occurred_at=rt.clock()) for _ in range(runtime.OUTBOX_MAX + 1)])
    assert hard in rt.outbox


@pytest.mark.parametrize("response", ["blocked", "partial", "pending", "no_commands"])
async def test_remediation_unsafe_failsafe_dispatch_does_not_acknowledge(live, monkeypatch, response):
    from src.guard import dispatcher
    from src.models.control import DecisionLogEntry, GuardRule, GuardVerdict, Violation

    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    sim = rt.simulator
    sim.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    (hard,) = [e for e in rt.sync_clock() if e.type == EventType.HARD_LIMIT_VIOLATED]
    minute = sim.minute
    original = dispatcher.submit
    attempts = 0

    async def submit(commands, ctx, actuator, sinks, **kwargs):
        nonlocal attempts
        if not commands or commands[0].source != CommandSource.EMERGENCY:
            return await original(commands, ctx, actuator, sinks, **kwargs)
        attempts += 1
        applied = await original(commands[:1], ctx, actuator, sinks, **kwargs) if response == "partial" else []
        remaining = commands[1:] if response == "partial" else commands
        return [
            *applied,
            *[
                DecisionLogEntry(
                    timestamp=ctx.now,
                    command=cmd,
                    verdict=GuardVerdict(
                        command_id=cmd.command_id,
                        checked_at=ctx.now,
                        passed=response == "pending",
                        violations=[]
                        if response == "pending"
                        else [Violation(rule=GuardRule.PERMISSION, detail="synthetic block")],
                    ),
                    approval_id="synthetic-pending" if response == "pending" else None,
                    executed=False,
                )
                for cmd in remaining
            ],
        ]

    with monkeypatch.context() as patch:
        if response == "no_commands":
            patch.setattr(emergency, "curtail_to_hard_limits", lambda *_: [])
        else:
            patch.setattr(dispatcher, "submit", submit)
        for _ in range(5):
            await control_loop.deliver_pending(rt)
            assert hard in rt.outbox
            assert rt.sync_clock() == [] and sim.minute == minute
        if response != "no_commands":
            assert attempts == 3
    sim.available_power_kw = rt.config.grid_input_limit_kw
    await control_loop.deliver_pending(rt)
    assert hard not in rt.outbox
    assert sim.minute == 4


@pytest.mark.parametrize("sink", ["audit", "notification"])
async def test_remediation_rechecks_safety_when_sink_fails_after_apply(live, monkeypatch, sink):
    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    (hard,) = [e for e in rt.sync_clock() if e.type == EventType.HARD_LIMIT_VIOLATED]

    def fail(*_):
        raise RuntimeError("synthetic post-apply sink failure")

    async def fail_async(*_):
        fail()

    changes = {"log_decision": fail} if sink == "audit" else {"add_notification": fail}
    with monkeypatch.context() as patch:
        if sink == "audit":
            patch.setattr(rt, "sinks", dataclasses.replace(rt.sinks, **changes))
        else:
            patch.setattr(control_loop, "_notify_curtailed", fail_async)
        await control_loop.deliver_pending(rt)
    assert hard not in rt.outbox
    rt.sync_clock()
    assert rt.simulator.minute == 4


@pytest.mark.parametrize("operation", ["set_power", "assign_connector"])
async def test_remediation_held_booking_cannot_use_older_power_approval(live, operation):
    from src.models.control import Approval, ApprovalKind, Command, GuardVerdict

    rt, _ = live
    await _charging_live(rt)
    sim = rt.simulator
    connector = next(c for c in sim.state().connectors if c.booking_id == "dc-a")
    command = Command(
        type=CommandType(operation),
        connector_id=connector.connector_id,
        power_kw=40 if operation == "set_power" else None,
        booking_id="dc-a",
        source=CommandSource.AGENT,
        issued_by="synthetic",
        based_on_schedule_version=rt.plan.version,
        based_on_state_at=rt.clock(),
        created_at=rt.clock(),
    )
    approval = Approval(
        kind=ApprovalKind.OPERATOR_REVIEW,
        command=command,
        verdict=GuardVerdict(command_id=command.command_id, passed=True, checked_at=rt.clock()),
        requested_from="operator",
        impact_summary="synthetic approval",
        created_at=rt.clock(),
    )
    repository.save_approval(approval)
    await _trip_charging_model(rt)
    assert "dc-a" in rt.safety_hold_booking_ids
    if operation == "assign_connector":
        from src.models.simulation import Incident, IncidentType

        sim.inject_incident(Incident(type=IncidentType.CONNECTOR_FAULT, connector_id=connector.connector_id))
        sim.inject_incident(Incident(type=IncidentType.CONNECTOR_RESTORED, connector_id=connector.connector_id))
        assert "dc-a" in sim.state().queue
    await control_loop.resolve_approval(approval.approval_id, "approve", "operator", rt, Role.OPERATOR)
    decisions = [d for d in repository.list_decisions() if d.approval_id == approval.approval_id]
    assert len(decisions) == 1 and not decisions[0].executed
    assert sim.kernel.setpoints.get("dc-a", 0) == 0


@pytest.mark.parametrize("has_violation", [False, True])
async def test_remediation_sample_eviction_does_not_report_complete_pass(has_violation):
    from collections import deque

    from src.services import decision_trace

    rt = await _sim_runtime(failsafe=True)
    sim = rt.simulator
    sim._applied = deque(maxlen=1)
    if has_violation:
        sim.available_power_kw = SILENT_LIMIT_KW
    sim.step(1)
    sim.available_power_kw = rt.config.grid_input_limit_kw
    sim.step(1)
    trace = decision_trace.close_open(rt)
    assert trace["applied"]["coverage"]["dropped_minutes"] == 1
    assert trace["applied"]["coverage"]["status"] == "incomplete"
    assert trace["validation"]["post_apply"] == ("violation" if has_violation else "incomplete")


@pytest.mark.parametrize("failure", ["construction", "serialization"])
async def test_remediation_trace_construction_failure_keeps_failsafe_and_violation(live, monkeypatch, caplog, failure):
    from src.services import decision_trace

    rt, clock = live
    await _charging_live(rt)
    cid = rt.open_trace["trace"]["correlation_id"]
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)

    original = rt.simulator.decision_facts

    def fail(*args, **kwargs):
        if failure == "construction":
            raise ValueError("synthetic evidence construction failure")
        return {**original(*args, **kwargs), "invalid": float("nan")}

    monkeypatch.setattr(rt.simulator, "decision_facts", fail)
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    assert _emergency_decisions()
    trace = repository.get_full_decision_trace(cid)
    assert trace["validation"]["post_apply"] == "violation"
    assert trace["decision"] is None
    assert trace["applied"]["hard_violations"]
    assert "decision_trace_build_failed" in caplog.text
    decision_trace.close_open(rt)


async def test_remediation_cancellation_during_dispatch_preserves_hard_event(live, monkeypatch):
    from src.guard import dispatcher

    rt, clock = live
    await _charging_live(rt)
    rt.deliver = None
    rt.simulator.available_power_kw = SILENT_LIMIT_KW
    clock["now"] += timedelta(minutes=4)
    (hard,) = [e for e in rt.sync_clock() if e.type == EventType.HARD_LIMIT_VIOLATED]
    entered = asyncio.Event()

    async def pause(*_, **__):
        entered.set()
        await asyncio.Future()

    with monkeypatch.context() as patch:
        patch.setattr(dispatcher, "submit", pause)
        task = asyncio.create_task(control_loop.deliver_pending(rt))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert hard in rt.outbox and rt.simulator.minute == 1
    await control_loop.deliver_pending(rt)
    assert rt.simulator.minute == 4 and hard not in rt.outbox


async def test_emergency_curtailment_succeeds_when_runtime_clock_leads_snapshot(live):
    """H2 Tier 1 (Unit): internal _emergency aligns GuardContext.now with state.timestamp."""
    rt, clock = live
    await _charging_live(rt)
    clock["now"] += timedelta(minutes=5)
    entries = await control_loop._emergency(rt, 10.0, correlation_id="h2-unit")
    assert entries
    assert all(e.executed for e in entries), f"Expected all executed, got {[e.verdict.violations for e in entries]}"


async def test_normal_command_still_blocked_by_stale_state_when_clock_leads(live):
    """H2 Tier 2 (Integration): normal/increase commands still hit stale_state when snapshot is old."""
    from src.guard import dispatcher
    from src.models.control import Command, CommandSource, CommandType, GuardRule

    rt, clock = live
    await _charging_live(rt)
    state = rt.simulator.state()
    conn = next(c for c in state.connectors if c.booking_id is not None)
    clock["now"] += timedelta(minutes=5)
    cmd = Command(
        command_id="stale-normal-1",
        type=CommandType.SET_POWER,
        connector_id=conn.connector_id,
        booking_id=conn.booking_id,
        power_kw=conn.max_power_kw,
        source=CommandSource.OPTIMIZER,
        issued_by="optimizer",
        based_on_schedule_version=0,
        based_on_state_at=state.timestamp,
        created_at=rt.clock(),
    )
    entries = await dispatcher.submit([cmd], control_loop.build_guard_context(rt, None), rt.simulator, rt.sinks)
    assert len(entries) == 1
    assert not entries[0].executed
    assert any(v.rule == GuardRule.STALE_STATE for v in entries[0].verdict.violations)


async def test_power_limit_changed_emergency_curtails_under_pending_safety_clock_lag(live):
    """H2 Tier 3 (Regression): POWER_LIMIT_CHANGED during clock lag curtails power below new limit."""
    rt, clock = live
    await _charging_live(rt)
    rt.simulator.available_power_kw = 10.0
    clock["now"] += timedelta(minutes=5)
    event = StationEvent(
        type=EventType.POWER_LIMIT_CHANGED,
        occurred_at=rt.clock(),
        detail="grid drop to 10kW",
        new_limit_kw=10.0,
    )
    await control_loop.on_event(event, rt)
    setpoint_kw = sum(c.power_kw for c in rt.simulator.state().connectors) / rt.config.power_conversion_efficiency
    assert setpoint_kw <= 10.0 + 1e-6
