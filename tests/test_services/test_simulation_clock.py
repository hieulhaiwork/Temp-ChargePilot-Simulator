"""Focused tests for SimulationClock, Primary Runtime interaction freeze, and fork isolation (G2)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from src.models.api import ErrorCode
from src.models.charging import ChargeRequest
from src.models.control import (
    Approval,
    ApprovalKind,
    ApprovalStatus,
    Command,
    CommandSource,
    CommandType,
    GuardVerdict,
    Role,
)
from src.models.events import EventType, StationEvent
from src.services import catalog, charging_service, control_loop, repository, runtime
from src.services.copilot import negotiation_lifecycle
from src.services.errors import DomainError
from src.services.simulation_clock import SimulationClock

VN = ZoneInfo("Asia/Ho_Chi_Minh")


class FakeMonotonic:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_simulation_clock_scale_pause_resume_no_catchup_and_midnight_rollover():
    mono = FakeMonotonic(100.0)
    origin = datetime(2026, 12, 2, 23, 50, tzinfo=VN)
    clock = SimulationClock(origin_station_time=origin, time_scale=60.0, monotonic=mono)

    # A1: Running at 60x -> 10 real seconds = 10 simulated minutes -> 00:00 next day.
    mono.advance(10.0)
    assert clock.now() == datetime(2026, 12, 3, 0, 0, tzinfo=VN)
    assert not clock.is_paused()

    # A2 & A5: Pause across 5 real minutes with heartbeat renewal (would be +5 sim hours at 60x) -> stays at 00:00.
    hold = clock.acquire_hold(
        owner_user_id="res-1", owner_role="resident", reason="resident_interaction", ttl_seconds=120
    )
    assert clock.is_paused()
    for _ in range(5):
        mono.advance(60.0)
        clock.renew_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident")
    assert clock.now() == datetime(2026, 12, 3, 0, 0, tzinfo=VN)

    # A3: Resume -> no catch-up; next 5 real seconds add exactly 5 sim minutes.
    assert clock.release_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident") is True
    assert not clock.is_paused()
    assert clock.now() == datetime(2026, 12, 3, 0, 0, tzinfo=VN)
    mono.advance(5.0)
    assert clock.now() == datetime(2026, 12, 3, 0, 5, tzinfo=VN)

    # A4: Second pause/resume cycle remains exact.
    hold2 = clock.acquire_hold(owner_user_id="op-1", owner_role="operator", reason="operator_copilot")
    mono.advance(60.0)
    assert clock.now() == datetime(2026, 12, 3, 0, 5, tzinfo=VN)
    clock.release_hold(hold2.hold_id, owner_user_id="op-1", owner_role="operator")
    mono.advance(2.0)
    assert clock.now() == datetime(2026, 12, 3, 0, 7, tzinfo=VN)


def test_simulation_clock_multi_hold_idempotency_ownership_and_ttl_expiry():
    mono = FakeMonotonic(0.0)
    origin = datetime(2026, 12, 2, 18, 30, tzinfo=VN)
    clock = SimulationClock(origin_station_time=origin, time_scale=1.0, monotonic=mono, hold_ttl_seconds=120.0)

    # A6 & A7: Acquire two holds + idempotent retry on same hold_id.
    h1 = clock.acquire_hold(owner_user_id="res-1", owner_role="resident", hold_id="h-res-1")
    h1_retry = clock.acquire_hold(owner_user_id="res-1", owner_role="resident", hold_id="h-res-1")
    assert h1_retry.hold_id == h1.hold_id
    assert clock.active_hold_count() == 1

    h2 = clock.acquire_hold(owner_user_id="op-1", owner_role="operator", hold_id="h-op-1")
    assert clock.active_hold_count() == 2

    # Ownership enforced on renew/release.
    with pytest.raises(DomainError) as exc_info:
        clock.release_hold(h1.hold_id, owner_user_id="op-1", owner_role="operator")
    assert exc_info.value.code == ErrorCode.FORBIDDEN

    with pytest.raises(DomainError) as exc_info:
        clock.renew_hold(h1.hold_id, owner_user_id="op-1", owner_role="operator")
    assert exc_info.value.code == ErrorCode.FORBIDDEN

    # Releasing h1 does not resume while h2 is still active.
    assert clock.release_hold(h1.hold_id, owner_user_id="res-1", owner_role="resident") is True
    assert clock.release_hold(h1.hold_id, owner_user_id="res-1", owner_role="resident") is False  # idempotent
    assert clock.is_paused() and clock.active_hold_count() == 1

    # TTL expiry automatically resumes without background loop and without catching up the 120s pause.
    mono.advance(130.0)  # 120s paused + 10s elapsed after TTL expiry
    assert not clock.is_paused()
    assert clock.active_hold_count() == 0
    assert clock.now() == origin + timedelta(seconds=10)
    assert h2.hold_id == "h-op-1"


async def test_primary_runtime_freeze_blocks_progression_preserves_booking_ai1_and_fork_isolation(clean_db):
    repository.upsert_user(
        repository.UserRecord(
            user_id="res-1",
            email="res-1@test.local",
            password_hash="x",
            role=Role.RESIDENT,
            display_name="Res 1",
            vehicle_model="VF8_NEW_2026",
            created_at=datetime(2026, 12, 2, 18, 0, tzinfo=VN),
        )
    )
    rt = runtime.get_runtime()
    mono = FakeMonotonic(100.0)
    start = rt.simulator.now
    sim_clock = SimulationClock(origin_station_time=start, time_scale=60.0, monotonic=mono, hold_ttl_seconds=300.0)
    rt.simulation_clock = sim_clock
    rt.clock = sim_clock.now

    # Acquire interaction freeze on Primary Runtime.
    hold, status = rt.acquire_clock_hold(owner_user_id="res-1", owner_role="resident", reason="resident_interaction")
    assert status.paused is True and status.pause_reason == "interaction_freeze" and status.active_hold_count == 1
    frozen_now = rt.simulator.now

    # B1-B4: Advance monotonic wall clock 5 real minutes with heartbeat -> physics MUST NOT step.
    mono.advance(150.0)
    rt.renew_clock_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident")
    mono.advance(150.0)
    assert rt.advance_clock() == []
    assert rt.advance_clock(minutes=15) == []
    assert rt.sync_clock() == []
    assert rt.simulator.now == frozen_now
    assert rt.clock() == frozen_now

    # B5: Booking confirmation still works while frozen and updates station at the frozen timestamp.
    req = ChargeRequest(
        mode="walk_in",
        vehicle_model="VF8_NEW_2026",
        zone="AC",
        soc_now=30,
        soc_target=80,
        deadline=frozen_now + timedelta(hours=4),
    )
    booking = await charging_service.book(req, resident_id="res-1")
    assert booking.booking_id
    assert rt.simulator.now == frozen_now  # on_event replanned without stepping physics

    # B6: AI-1 lifecycle does NOT confuse interaction freeze with internal decision lock (_read_clock_paused).
    decision_now = negotiation_lifecycle._sync_runtime_clock(rt, for_decision=True)
    assert decision_now == frozen_now

    # B7: Station-clock approval expiry does NOT expire while frozen.
    cmd = Command(
        type=CommandType.SET_POWER,
        connector_id=rt.config.connectors[0].connector_id,
        booking_id=booking.booking_id,
        power_kw=7.0,
        source=CommandSource.OPTIMIZER,
        issued_by="scheduler",
        based_on_schedule_version=1,
        based_on_state_at=frozen_now,
        created_at=frozen_now,
    )
    approval = Approval(
        approval_id="appr-frozen",
        kind=ApprovalKind.RESIDENT_CONSENT,
        requested_from="res-1",
        booking_id=booking.booking_id,
        command=cmd,
        verdict=GuardVerdict(command_id=cmd.command_id, passed=True, checked_at=frozen_now),
        impact_summary="Giảm công suất tạm thời",
        created_at=frozen_now,
        expires_at=frozen_now + timedelta(minutes=10),
        status=ApprovalStatus.PENDING,
    )
    repository.save_approval(approval)
    assert control_loop.expire_overdue_approvals(rt) == []
    assert repository.get_approval("appr-frozen").status == ApprovalStatus.PENDING

    # B9 / G2-H: Fork runtime advances independently while Primary Runtime stays frozen.
    fork = runtime.fork_runtime(rt, [booking])
    assert fork.is_interaction_frozen() is False
    assert fork.simulation_clock is None
    fork.advance_clock(minutes=60)
    assert fork.simulator.now == frozen_now + timedelta(minutes=60)
    assert rt.simulator.now == frozen_now
    assert rt.is_interaction_frozen() is True
    assert rt.clock_status().active_hold_count == 1

    # Release freeze -> resumes cleanly from frozen_now without catching up the 5 frozen real minutes.
    released, after_status = rt.release_clock_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident")
    assert released is True and after_status.paused is False and after_status.active_hold_count == 0
    assert rt.advance_clock() == []
    assert rt.simulator.now == frozen_now
    mono.advance(2.0)  # 2 real sec * 60x = 2 sim minutes
    rt.advance_clock()
    assert rt.simulator.now == frozen_now + timedelta(minutes=2)


def test_pending_safety_blocks_consistent_pause_and_reports_safety_hold(clean_db):
    rt = runtime.get_runtime()
    hard_event = StationEvent(
        type=EventType.HARD_LIMIT_VIOLATED,
        occurred_at=rt.simulator.now,
        detail="Simulated hard safety violation",
    )
    rt.retain_safety_events([hard_event])

    with pytest.raises(DomainError) as exc_info:
        rt.acquire_clock_hold(owner_user_id="op-1", owner_role="operator", reason="operator_copilot")
    assert exc_info.value.code == ErrorCode.COPILOT_NOT_READY
    assert rt.has_pending_safety() is True
    assert rt.is_interaction_frozen() is False

    status = rt.clock_status()
    assert status.safety_hold is True
    assert status.pause_reason == "safety_hold"
    assert status.active_hold_count == 0
    # Cleanup for isolation
    rt.acknowledge_safety([hard_event])
    assert rt.clock_status().safety_hold is False
    assert catalog.station_profile_id() == "hybrid_9port"


def _fake_clock_runtime(mono: FakeMonotonic):
    rt = runtime.get_runtime()
    sim_clock = SimulationClock(
        origin_station_time=rt.simulator.now, time_scale=60.0, monotonic=mono, hold_ttl_seconds=300.0
    )
    rt.simulation_clock = sim_clock
    rt.clock = sim_clock.now
    return rt


async def test_acquire_respects_decision_lock_and_is_retryable_without_phantom_hold(clean_db):
    mono = FakeMonotonic(100.0)
    rt = _fake_clock_runtime(mono)
    before = rt.simulator.now

    # P1-01: a decision is in progress -> acquire must not step physics; it fails retryably and creates no hold.
    async with rt.decision_lock():
        mono.advance(3.0)  # 3 real sec x 60 = 3 simulated minutes of pressure
        assert rt.sync_clock() == []
        with pytest.raises(DomainError) as exc_info:
            rt.acquire_clock_hold(owner_user_id="op-1", owner_role="operator")
        assert exc_info.value.code == ErrorCode.COPILOT_NOT_READY
        assert rt.simulator.now == before
        assert rt.simulation_clock.active_hold_count() == 0
        assert rt.is_interaction_frozen() is False

    # After the decision ends, acquire succeeds normally and syncs the physics to the frozen target.
    hold, status = rt.acquire_clock_hold(owner_user_id="op-1", owner_role="operator")
    assert status.paused and status.active_hold_count == 1
    assert 0 <= (status.station_now - rt.simulator.now).total_seconds() < 60
    assert rt.simulator.now == before + timedelta(minutes=3)
    rt.release_clock_hold(hold.hold_id, owner_user_id="op-1", owner_role="operator")


async def test_acquire_freezes_at_one_target_even_when_step_is_slow_and_does_not_catch_up(clean_db):
    mono = FakeMonotonic(100.0)
    rt = _fake_clock_runtime(mono)
    mono.advance(10.5)  # 630 simulated seconds: 10 whole minutes + 30 s remainder
    target = rt.clock()
    real_step = rt.simulator.step

    def slow_step(minutes):
        mono.advance(2.5)  # processing time of the real step (= 150 simulated seconds at 60x)
        return real_step(minutes)

    rt.simulator.step = slow_step
    hold, status = rt.acquire_clock_hold(owner_user_id="res-1", owner_role="resident")
    rt.simulator.step = real_step

    # P1-02: the frozen instant is the SAME target the simulator was synced to (no re-read after step()).
    assert status.station_now == target
    gap = (status.station_now - rt.simulator.now).total_seconds()
    assert 0 <= gap < 60 and gap == 30  # only the sub-minute remainder, no skipped physical minute
    frozen_physics = rt.simulator.now

    # Paused: nothing moves, including decision time.
    mono.advance(200.0)  # within the 300 s lease
    assert rt.clock() == target and rt.advance_clock() == [] and rt.sync_clock() == []
    assert rt.simulator.now == frozen_physics
    assert negotiation_lifecycle._decision_now(rt) == frozen_physics

    # Resume: only elapsed-after-resume counts (2 s x 60 = 2 min) on top of the preserved 30 s remainder.
    rt.release_clock_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident")
    mono.advance(2.0)
    rt.advance_clock()
    assert rt.clock() == target + timedelta(minutes=2)
    assert rt.simulator.now == frozen_physics + timedelta(minutes=2)


async def test_acquire_interrupted_by_safety_rolls_back_without_losing_events(clean_db):
    mono = FakeMonotonic(100.0)
    rt = _fake_clock_runtime(mono)
    ordinary = StationEvent(type=EventType.TICK, occurred_at=rt.simulator.now)
    rt.queue_events([ordinary])
    hard = StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.simulator.now, detail="probe")
    real_step = rt.simulator.step
    mono.advance(2.0)

    def step_with_safety(minutes):
        return [*real_step(minutes), hard]

    rt.simulator.step = step_with_safety
    with pytest.raises(DomainError) as exc_info:
        rt.acquire_clock_hold(owner_user_id="op-1", owner_role="operator")
    rt.simulator.step = real_step

    assert exc_info.value.code == ErrorCode.COPILOT_NOT_READY
    assert rt.simulation_clock.active_hold_count() == 0 and rt.is_interaction_frozen() is False
    assert [e.event_id for e in rt.inspect_pending_safety()] == [hard.event_id]  # safety kept for emergency handling
    assert ordinary.event_id in {e.event_id for e in rt.inspect_ordinary_outbox()}  # ordinary outbox kept
    status = rt.clock_status()
    assert status.safety_hold and status.pause_reason == "safety_hold"
    assert status.station_now == rt.simulator.now  # reports processed physics, not the running clock target


async def test_frozen_primary_runtime_supports_real_ai1_and_ai4_what_if_how_to(clean_db):
    from src.models.copilot import ActorContext
    from src.models.recommendation import MaxSocByDeadline
    from src.models.what_if import ReviseVehicle
    from src.services.copilot.negotiation_lifecycle import NegotiationCoordinator
    from src.services.copilot.recommendation import run_recommendation
    from src.services.copilot.snapshot import capture_atomic_snapshot
    from src.services.copilot.what_if import run_what_if

    mono = FakeMonotonic(100.0)
    rt = _fake_clock_runtime(mono)
    repository.upsert_user(
        repository.UserRecord(
            user_id="res-cap",
            email="res-cap@test.local",
            password_hash="x",
            role=Role.RESIDENT,
            display_name="Resident Cap",
            vehicle_model="VF8_NEW_2026",
            created_at=rt.simulator.now,
        )
    )
    # Acquire freeze BEFORE creating booking and running AI-1 + AI-4
    hold, status = rt.acquire_clock_hold(owner_user_id="res-cap", owner_role="resident", reason="resident_interaction")
    assert status.paused and status.active_hold_count == 1
    frozen_now = rt.simulator.now

    booking = await charging_service.book(
        ChargeRequest(
            mode="walk_in",
            vehicle_model="VF8_NEW_2026",
            zone="AC",
            soc_now=20,
            soc_target=80,
            deadline=frozen_now + timedelta(hours=5),
        ),
        resident_id="res-cap",
    )
    mono.advance(120.0)
    rt.renew_clock_hold(hold.hold_id, owner_user_id="res-cap", owner_role="resident")
    state_before = rt.simulator.state()

    # 16.1: Real AI-1 negotiation scan lifecycle runs cleanly while frozen without advancing physics
    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, booking.booking_id)
    finally:
        await coordinator.close()
    assert scan is not None
    assert rt.simulator.now == frozen_now
    assert negotiation_lifecycle.expire_overdue_proposals(rt) == []

    # 16.2: Real AI-4 snapshot + WHAT-IF + HOW-TO complete independently while Primary Runtime stays frozen
    snapshot = await capture_atomic_snapshot(rt)
    actor = ActorContext(actor_id="res-cap", role=Role.RESIDENT, station_id=rt.config.station_id)
    what_if_res = await run_what_if(
        snapshot,
        actor,
        ReviseVehicle(op="revise_vehicle", booking_id=booking.booking_id, target_soc=65.0),
    )
    assert what_if_res.status == "completed"

    how_to_res = await run_recommendation(
        snapshot,
        actor,
        MaxSocByDeadline(
            goal="max_soc_by_deadline",
            booking_id=booking.booking_id,
            deadline=frozen_now + timedelta(hours=3),
            min_target_soc=30.0,
            max_target_soc=80.0,
            allow_lower_target=True,
            allow_later_deadline=False,
            allow_subject_original_sla_regression=True,
        ),
    )
    assert how_to_res.search_status in {"found", "partial", "no_feasible_candidate"}
    assert len(how_to_res.candidates) > 0 and how_to_res.branch_execution_count > 0

    # Primary Runtime time, physical state, and interaction hold remain untouched
    assert rt.simulator.now == frozen_now
    state_after = rt.simulator.state()
    assert [(c.connector_id, c.power_kw, c.status) for c in state_after.connectors] == [
        (c.connector_id, c.power_kw, c.status) for c in state_before.connectors
    ]
    assert rt.is_interaction_frozen() is True
    assert rt.clock_status().active_hold_count == 1
    rt.release_clock_hold(hold.hold_id, owner_user_id="res-cap", owner_role="resident")


async def test_frozen_primary_runtime_processes_hard_safety_event(clean_db):
    from src.models.events import ViolationKind

    mono = FakeMonotonic(100.0)
    rt = _fake_clock_runtime(mono)
    hold, status = rt.acquire_clock_hold(owner_user_id="op-1", owner_role="operator", reason="operator_copilot")
    assert status.paused and status.active_hold_count == 1
    frozen_now = rt.simulator.now
    mono.advance(90.0)

    # 16.3: Hard safety event is delivered and handled via control_loop while Primary Runtime is frozen
    hard_event = StationEvent(
        type=EventType.HARD_LIMIT_VIOLATED,
        occurred_at=frozen_now,
        detail="Over-limit aggregate power during interaction freeze",
        violation_kinds=[ViolationKind.AGGREGATE_POWER],
    )
    plan = await control_loop.on_event(hard_event, rt)
    assert plan is not None
    assert rt.simulator.now == frozen_now  # physics never stepped during freeze
    assert rt.has_pending_safety() is False  # emergency handling processed & acknowledged safety event
    assert rt.is_interaction_frozen() is True
    assert rt.clock_status().active_hold_count == 1
    rt.release_clock_hold(hold.hold_id, owner_user_id="op-1", owner_role="operator")


async def test_continuous_no_holds_book_change_cancel_with_real_clock(clean_db):
    from src.models.api import BookingChangeRequest
    from src.models.charging import BookingStatus

    repository.upsert_user(
        repository.UserRecord(
            user_id="res-1",
            email="res-1@test.local",
            password_hash="x",
            role=Role.RESIDENT,
            display_name="Res 1",
            vehicle_model="VF8_NEW_2026",
            created_at=datetime(2026, 12, 2, 18, 0, tzinfo=VN),
        )
    )
    rt = runtime.get_runtime()
    mono = FakeMonotonic()
    rt.interaction_mode = "continuous"
    origin = rt.simulator.now
    rt.simulation_clock = SimulationClock(origin_station_time=origin, time_scale=60.0, monotonic=mono)
    rt.clock = rt.simulation_clock.now
    with pytest.raises(DomainError):
        rt.acquire_clock_hold(owner_user_id="res-1", owner_role="resident")
    mono.advance(2)
    rt.sync_clock()
    assert rt.simulator.now == origin + timedelta(minutes=2)
    request = ChargeRequest(
        mode="walk_in",
        vehicle_model="VF8_NEW_2026",
        zone="AC",
        soc_now=30,
        soc_target=40,
        deadline=origin + timedelta(hours=5),
    )
    b = await charging_service.book(request, "res-1")
    mono.advance(2)
    rt.sync_clock()
    changed = await charging_service.change(b.booking_id, BookingChangeRequest(soc_target=45), "res-1")
    assert changed.request.soc_target == 45
    mono.advance(2)
    cancelled = await charging_service.cancel(b.booking_id, "res-1")
    assert cancelled.status == BookingStatus.CANCELLED
    assert rt.clock_status().active_hold_count == 0
    assert rt.simulator.now == origin + timedelta(minutes=6)


async def test_continuous_rejects_expired_booking_during_admission(clean_db, monkeypatch):
    rt = runtime.get_runtime()
    mono = FakeMonotonic()
    rt.interaction_mode = "continuous"
    origin = rt.simulator.now
    rt.simulation_clock = SimulationClock(origin_station_time=origin, time_scale=60.0, monotonic=mono)
    rt.clock = rt.simulation_clock.now
    request = ChargeRequest(
        mode="walk_in",
        vehicle_model="VF8_NEW_2026",
        zone="DC",
        soc_now=30,
        soc_target=40,
        deadline=origin + timedelta(hours=1),
    )
    original = charging_service._what_if

    async def delayed(*args, **kwargs):
        result = await original(*args, **kwargs)
        mono.advance(61)
        return result

    monkeypatch.setattr(charging_service, "_what_if", delayed)
    with pytest.raises(DomainError) as error:
        await charging_service.book(request, "res-1")
    assert error.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert repository.active_booking("res-1") is None
    assert rt.clock_status().active_hold_count == 0
