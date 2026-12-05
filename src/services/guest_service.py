"""Interactive walk-in admission on the existing runtime and guarded planner."""

import asyncio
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
from src.models.station import ConnectorStatus
from src.services import admission, catalog, charging_service, control_loop, repository
from src.services.errors import DomainError
from src.services.runtime import StationRuntime, fork_runtime, visit_of

# S9 represents three physical waiting spaces across AC/DC. Legacy reservations retain their own rules.
S9_WAITING_CAPACITY = 3
FORECAST_TIMEOUT_SECONDS = 12
FORECAST_MAX_MINUTES = 24 * 60


class GuestRejectedError(DomainError):
    """A validated attempt was declined by the current station conditions."""


def _reject(detail: str) -> DomainError:
    return DomainError(ErrorCode.PROPOSAL_EXPIRED, detail)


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
    booking_id = charging_service._new_booking_id()
    # A relative departure is based on the station clock of the accepted attempt.
    for _attempt in range(charging_service.BOOKING_COMMIT_ATTEMPTS):
        old = repository.find_idempotent(receipt_key, identity.user_id, request_hash)
        if old is not None:
            return old
        rt.sync_clock()
        async with rt.lock:
            with rt._clock_lock:
                _admission_open(rt, source)
                scenario = rt.interactive
                arrival = rt.simulator.now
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
                seen = _fingerprint(rt)
                active = rt.store.active_bookings()
                committed = [
                    b for b in active if b.service_class == ServiceClass.COMMITTED and b.request.deadline > arrival
                ]
                if any(
                    rt.simulator.minute_of(b.request.deadline) - rt.simulator.minute > FORECAST_MAX_MINUTES
                    for b in committed
                ):
                    raise _reject("Trạm chưa xác minh được các cam kết trong giới hạn mô phỏng.")
                baseline = fork_runtime(rt, active) if committed else None
                with_guest = fork_runtime(rt, [*active, candidate])
                pending = list(rt.outbox)
                waiting_before = len(rt.simulator.state().queue)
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
        try:
            async with asyncio.timeout(FORECAST_TIMEOUT_SECONDS):
                prior, _ = await admission.guest_rollout(baseline, pending, committed) if baseline else ({}, False)
                after, waits = await admission.guest_rollout(
                    with_guest,
                    [*pending, *arrivals, event],
                    committed,
                    guest_id=booking_id,
                )
        except (TimeoutError, admission.GuestForecastUnavailableError):
            raise _reject("Trạm chưa xác minh được khả năng tiếp nhận an toàn. Vui lòng thử lại sau.") from None

        async with rt.booking_lock, rt.booking_commit_boundary():
            rt.sync_clock()
            old = repository.find_idempotent(receipt_key, identity.user_id, request_hash)
            if old is not None:
                return old
            _admission_open(rt, source)
            if _fingerprint(rt) != seen:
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
