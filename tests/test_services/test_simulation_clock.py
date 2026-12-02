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
