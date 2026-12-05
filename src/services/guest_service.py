"""Interactive walk-in admission on the existing runtime and guarded planner."""

import asyncio
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from src.models.api import ErrorCode
from src.models.charging import (
    Booking,
    BookingSource,
    BookingStatus,
    ChargeMode,
    ChargeRequest,
    ConsentScope,
    ServiceClass,
)
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.models.scheduling import deadline as decision_deadline
from src.models.station import ConnectorStatus
from src.services import admission, catalog, charging_service, control_loop, repository, solver
from src.services.errors import DomainError
from src.services.runtime import StationRuntime, fork_runtime, visit_of

# S9 represents three physical waiting spaces across AC/DC. Legacy reservations retain their own rules.
S9_WAITING_CAPACITY = 3
FORECAST_TIMEOUT_SECONDS = 12
FORECAST_MAX_MINUTES = 24 * 60
# A projected commit may only cross a short, event-free physical interval.
PROJECT_MAX_MINUTES = 15
PROJECT_WAIT_SECONDS = 8
DECISION_SETTLE_SECONDS = 2
CONTINUOUS_KIOSK_ATTEMPTS = 5


class GuestRejectedError(DomainError):
    """A validated attempt was declined by the current station conditions."""


def _reject(detail: str) -> DomainError:
    return DomainError(ErrorCode.PROPOSAL_EXPIRED, detail)


def _indeterminate() -> DomainError:
    """Feasible / infeasible / INDETERMINATE are distinct: a forecast without a reliable verdict is retryable."""
    return DomainError(
        ErrorCode.ADMISSION_INDETERMINATE,
        "Trạm chưa tính xong khả năng tiếp nhận (đang tải cao); chưa có kết luận — vui lòng thử lại sau ít giây.",
        retry_after=admission.ADMISSION_RETRY_AFTER_S,
    )


def _fingerprint(rt: StationRuntime) -> tuple:
    sim = rt.simulator
    return (
        rt.admission_fingerprint(),
        sim.now,
        sim.kernel.state_version,
        rt.plan.version if rt.plan else None,
        tuple(sim.state().queue),
        tuple(event.event_id for event in rt.outbox),
        tuple(sorted(a.approval_id for a in rt.store.pending_approvals())),
        catalog.current_vehicle_catalog(),
    )


def _planning_inputs(rt: StationRuntime) -> tuple:
    """Exact non-physics inputs read by the planner/Guard, not just booking IDs."""
    return (
        rt.booking_version,
        rt.config.model_dump_json(),
        rt.tariff.model_dump_json(),
        rt.scheduler.name,
        rt.plan.model_dump_json() if rt.plan else None,
        tuple(sorted(b.model_dump_json() for b in rt.store.active_bookings())),
        tuple(sorted(a.model_dump_json() for a in rt.store.pending_approvals())),
        tuple(cmd.model_dump_json() for cmd in rt.recent_commands),
        frozenset(rt.rejected_booking_ids),
        frozenset(rt.safety_hold_booking_ids),
        rt.interactive.next_at if rt.interactive else None,
        catalog.current_vehicle_catalog(),
    )


def _physics(rt: StationRuntime) -> tuple:
    # Ground-truth snapshot is used only for equality/readback, never as optimizer input.
    # Include the actual observation exposed to the planner as well.
    return rt.simulator.snapshot_physics_state(), rt.simulator.state()


@dataclass(frozen=True)
class _Projection:
    at: datetime
    inputs: tuple
    physics: tuple

    def matches(self, rt: StationRuntime) -> bool:
        return (
            rt.simulator.now == self.at
            and not rt.outbox
            and not rt.has_pending_safety()
            and _planning_inputs(rt) == self.inputs
            and _physics(rt) == self.physics
        )


def _project_forward(rt: StationRuntime, active: list[Booking], lead: int) -> tuple[StationRuntime, _Projection] | None:
    """Preview a future exact commit minute without modifying the live clock.

    No decisions, events, approval expiry, or scenario releases may be crossed.
    Physics still advances minute by minute in the existing fork; if even one
    event appears the projection is discarded. At commit we require exact
    readback of both physical/observation state and all planning inputs.
    """
    if not 0 < lead <= PROJECT_MAX_MINUTES or rt.outbox:
        return None
    assert rt.interactive is not None
    sim = rt.simulator
    at = sim.now + timedelta(minutes=lead)
    boundaries = (
        sim.next_decision_at,
        rt.interactive.next_at,
        rt.interactive.start + timedelta(minutes=rt.interactive.duration_minutes),
    )
    # A missing decision boundary means a replan may be due immediately.
    if sim.next_decision_at is None or any(boundary is not None and boundary <= at for boundary in boundaries):
        return None
    if any(a.expires_at is not None and a.expires_at <= at for a in rt.store.pending_approvals()):
        return None
    inputs = _planning_inputs(rt)
    projected = fork_runtime(rt, active)
    projected.advance_clock(minutes=lead)
    if projected.outbox or projected.simulator.now != at:
        return None
    return projected, _Projection(at, inputs, _physics(projected))


async def _wait_for_projection(rt: StationRuntime, at: datetime) -> bool:
    """Wait for the wall clock, not a hold or lock. Never commit ahead of physics."""
    clock = rt.simulation_clock
    if clock is None:
        return False
    until = time.monotonic() + PROJECT_WAIT_SECONDS
    while True:
        rt.check_authority()
        if rt.has_pending_safety() or rt.horizon_reached():
            return False
        seconds = (at - clock.now()).total_seconds() / clock.time_scale
        if seconds <= 0:
            return True
        remaining = until - time.monotonic()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(seconds, remaining, 0.05))


async def _await_nearby_boundary(rt: StationRuntime, lead: int) -> None:
    """Allow the real control loop to finish an imminent decision before a retry.

    Never advance past a live boundary by hand, hold the clock, or wait with
    the runtime lock. A blocked decision remains subject to ordinary freshness
    and safety checks after this bounded wait.
    """
    if not 0 < lead <= PROJECT_MAX_MINUTES:
        return
    with rt._clock_lock:
        boundary = rt._interactive_boundary()
        now = rt.simulator.now
    if boundary is None or boundary > now + timedelta(minutes=lead):
        return
    if not await _wait_for_projection(rt, boundary):
        return
    until = time.monotonic() + DECISION_SETTLE_SECONDS
    while time.monotonic() < until:
        rt.check_authority()
        if rt.has_pending_safety() or rt.horizon_reached():
            return
        rt.sync_clock()
        with rt._clock_lock:
            next_boundary = rt._interactive_boundary()
            if rt.simulator.now >= boundary and (next_boundary is None or next_boundary > boundary) and not rt.outbox:
                return
        await asyncio.sleep(0.05)


def _arrival_events(events: list[StationEvent], event: StationEvent) -> list[StationEvent]:
    return [
        existing.model_copy(
            update={
                "event_id": uuid5(NAMESPACE_URL, f"{event.event_id}/arrival/{index}").hex,
                "detail": event.detail,
            }
        )
        for index, existing in enumerate(events)
    ]


def _admission_open(rt: StationRuntime, source: BookingSource) -> None:
    if rt.interactive is None or rt.interactive.failed or rt.horizon_reached():
        raise _reject("Trạm đã kết thúc lượt mô phỏng hoặc chưa sẵn sàng.")
    if rt.has_pending_safety():
        raise _reject("Trạm đang xử lý an toàn. Vui lòng thử lại sau.")
    if source == BookingSource.KIOSK_WALK_IN and rt.interactive.due(rt.simulator.now):
        raise _reject("Trạm đang xử lý xe hoặc sự kiện kịch bản. Vui lòng thử lại sau.")


async def admit(
    rt: StationRuntime,
    *,
    identity: UserRecord,
    source: BookingSource,
    receipt_key: str,
    request_hash: str,
    vehicle_model: str,
    zone: str,
    soc_now: float,
    soc_target: float,
    departure_at: datetime | None = None,
    stay_minutes: int | None = None,
) -> Booking:
    """Compare two forks before committing one immediate, best-effort visit."""
    if source not in (BookingSource.KIOSK_WALK_IN, BookingSource.SCENARIO_WALK_IN):
        raise ValueError("Guest admission requires an interactive walk-in source")
    event = None
    forecast_seconds = 0.0
    booking_id = charging_service._new_booking_id()
    # A relative departure is based on the station clock of the accepted attempt.
    attempts = (
        CONTINUOUS_KIOSK_ATTEMPTS
        if rt.interaction_mode == "continuous" and source == BookingSource.KIOSK_WALK_IN
        else charging_service.BOOKING_COMMIT_ATTEMPTS
    )
    for _attempt in range(attempts):
        old = repository.find_idempotent(receipt_key, identity.user_id, request_hash)
        if old is not None:
            return old
        rt.sync_clock()
        # A stale first forecast can land just before a reservation arrival or
        # scheduled decision. Let that actual decision settle before recapturing.
        if forecast_seconds and rt.interaction_mode == "continuous" and source == BookingSource.KIOSK_WALK_IN:
            if rt.simulation_clock is not None:
                lead = math.ceil((forecast_seconds + 0.4) * rt.simulation_clock.time_scale / 60) + 1
                await _await_nearby_boundary(rt, lead)
        async with rt.lock:
            with rt._clock_lock:
                rt.check_authority()
                rt.sync_clock()
                _admission_open(rt, source)
                scenario = rt.interactive
                active = rt.store.active_bookings()
                # After a stale immediate forecast, predict a *specific* later minute within
                # the current decision interval. Continuous still progresses normally.
                projection = None
                base = rt
                if (
                    forecast_seconds
                    and rt.interaction_mode == "continuous"
                    and source == BookingSource.KIOSK_WALK_IN
                    and rt.simulation_clock is not None
                ):
                    lead = math.ceil((forecast_seconds + 0.4) * rt.simulation_clock.time_scale / 60) + 1
                    projected = _project_forward(rt, active, lead)
                    if projected is not None:
                        base, projection = projected
                arrival = base.simulator.now
                horizon = scenario.start + timedelta(minutes=scenario.duration_minutes)
                declared = arrival + timedelta(minutes=stay_minutes) if stay_minutes is not None else departure_at
                deadline = declared or horizon
                if deadline <= arrival or deadline > horizon:
                    raise GuestRejectedError(
                        ErrorCode.PROPOSAL_EXPIRED, "Giờ rời phải sau giờ trạm hiện tại và nằm trong lượt mô phỏng."
                    )
                request = ChargeRequest(
                    vehicle_model=vehicle_model,
                    zone=zone,
                    soc_now=soc_now,
                    soc_target=soc_target,
                    arrival_time=arrival,
                    deadline=deadline,
                    mode=ChargeMode.WALK_IN,
                )
                try:
                    candidate = charging_service._hypothetical(rt, request, identity.user_id, booking_id)
                except DomainError as exc:
                    if exc.code != ErrorCode.NOT_FOUND:
                        raise
                    raise GuestRejectedError(exc.code, "Mẫu xe hoặc vùng sạc hiện không tương thích.") from None
                candidate = candidate.model_copy(
                    update={
                        "source": source,
                        "service_class": ServiceClass.BEST_EFFORT,
                        "declared_departure_at": declared,
                        "status": BookingStatus.QUEUED,
                        "created_at": arrival,
                        # No promised start; the kiosk consent covers waiting and load reduction.
                        "consent": ConsentScope(max_start_delay_minutes=scenario.duration_minutes),
                    }
                )
                zone_ports = {c.connector_id for c in rt.config.connectors if c.zone == zone}
                if not any(
                    c.connector_id in zone_ports and c.status != ConnectorStatus.FAULT
                    for c in rt.simulator.state().connectors
                ):
                    raise GuestRejectedError(ErrorCode.PROPOSAL_EXPIRED, f"Khu {zone} hiện không có cổng hoạt động.")
                seen = _fingerprint(rt) if projection is None else None
                committed = [
                    b for b in active if b.service_class == ServiceClass.COMMITTED and b.request.deadline > arrival
                ]
                if any(
                    base.simulator.minute_of(b.request.deadline) - base.simulator.minute > FORECAST_MAX_MINUTES
                    for b in committed
                ):
                    raise _reject("Trạm chưa xác minh được các cam kết trong giới hạn mô phỏng.")
                baseline = fork_runtime(base, active) if committed else None
                with_guest = fork_runtime(base, [*active, candidate])
                pending = list(base.outbox)
                waiting_before = len(base.simulator.state().queue)
        event = StationEvent(
            event_id=(
                receipt_key
                if source == BookingSource.SCENARIO_WALK_IN
                else uuid5(NAMESPACE_URL, f"chargepilot/guest/{repository.current_run_id()}/{receipt_key}").hex
            ),
            type=EventType.BOOKING_CREATED,
            booking_id=booking_id,
            occurred_at=arrival,
            detail=source.value,
        )
        arrivals = _arrival_events(with_guest.simulator.upsert_vehicle(visit_of(candidate, arrival)), event)
        if len(arrivals) != 1 or arrivals[0].type != EventType.VEHICLE_ARRIVED:
            raise _reject("Trạm chưa xác minh được trạng thái xe đến.")
        started = time.monotonic()
        try:
            # R&D solver priority: both kiosk rollouts are background compute (queue behind live decisions, what-if
            # compute budget) — a kiosk forecast must never make the live optimizer miss its decision deadline.
            with solver.background(), decision_deadline.scaled_compute(admission.ADMISSION_COMPUTE_SCALE):
                async with asyncio.timeout(FORECAST_TIMEOUT_SECONDS):
                    prior, _ = await admission.guest_rollout(baseline, pending, committed) if baseline else ({}, False)
                    after, waits = await admission.guest_rollout(
                        with_guest,
                        [*pending, *arrivals, event],
                        committed,
                        guest_id=booking_id,
                    )
        except TimeoutError:
            # Not enough compute time is not "infeasible": INDETERMINATE (503 + Retry-After), nothing committed.
            raise _indeterminate() from None
        except admission.GuestForecastUnavailableError:
            raise _reject("Trạm chưa xác minh được khả năng tiếp nhận an toàn. Vui lòng thử lại sau.") from None
        degraded = {
            k
            for fork in (baseline, with_guest)
            if fork is not None
            for k in getattr(fork.scheduler, "simulation_degraded", {})
            if k != "decisions"
        }
        if degraded:  # a solver cap was hit inside the forecast ⇒ no reliable verdict
            raise _indeterminate()

        forecast_seconds = time.monotonic() - started
        if projection is not None and not await _wait_for_projection(rt, projection.at):
            continue
        async with rt.booking_lock, rt.booking_commit_boundary():
            rt.sync_clock()
            old = repository.find_idempotent(receipt_key, identity.user_id, request_hash)
            if old is not None:
                return old
            _admission_open(rt, source)
            matches = projection.matches(rt) if projection is not None else _fingerprint(rt) == seen
            if not matches:
                continue
            if repository.booking_id_exists(booking_id):
                booking_id = charging_service._new_booking_id()
                continue
            if waits and waiting_before >= S9_WAITING_CAPACITY:
                raise GuestRejectedError(
                    ErrorCode.PROPOSAL_EXPIRED, "Khu chờ đã đầy (3 ô) và xe chưa thể vào cổng ngay."
                )
            tolerance = charging_service.UNMET_TOL_KWH
            if any(
                deficit > (tolerance if prior[bid] <= tolerance else prior[bid] + tolerance)
                for bid, deficit in after.items()
            ):
                raise GuestRejectedError(
                    ErrorCode.PROPOSAL_EXPIRED, "Trạm cần giữ các cam kết sạc hiện có. Chưa thể tiếp nhận xe này."
                )
            repository.save_booking(
                candidate,
                idempotency_key=receipt_key,
                request_hash=request_hash,
                background_resident=identity.model_copy(
                    update={
                        "vehicle_model": candidate.request.vehicle_model,
                        "created_at": arrival,
                        "consent": candidate.consent,
                    }
                ),
                creation_events=(*arrivals, event),
            )
            try:
                arrived = _arrival_events(rt.simulator.upsert_vehicle(visit_of(candidate, arrival)), event)
                if arrived != arrivals:
                    raise RuntimeError("Guest arrival differed from the verified station state")
            except Exception:
                if rt.authority is not None:
                    rt.authority.invalidate()
                raise
            rt.booking_version += 1
            rt.queue_events([*arrived, event])
        await control_loop.on_event(event, rt)
        return repository.get_booking(booking_id) or candidate
    raise _reject("Trạng thái trạm vừa thay đổi. Vui lòng thử lại.")
