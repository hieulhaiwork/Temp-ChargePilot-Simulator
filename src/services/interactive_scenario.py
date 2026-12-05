"""Release configured inputs into the Primary Runtime at its existing clock boundaries."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from src.config import Settings, demo_backend_enabled
from src.models.api import ErrorCode, InteractiveScenarioStatus
from src.models.charging import Booking, BookingSource, ChargeMode
from src.models.control import Role
from src.models.events import EventType, StationEvent
from src.models.identity import SCENARIO_DOMAIN, UserRecord
from src.models.simulation import Scenario, ScenarioPurpose, ScheduledIncident
from src.models.station import StationConfig
from src.services import catalog, charging_service, guest_service, repository, simulation_service
from src.services.errors import DomainError

if TYPE_CHECKING:
    from src.services.runtime import StationRuntime

logger = logging.getLogger(__name__)
_RUN_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")


@dataclass(frozen=True)
class ScenarioInput:
    at: datetime
    event_id: str
    payload: Booking | ScheduledIncident


class InteractiveScenario:
    def __init__(self, run_id: str, profile: str, scenario: Scenario, config: StationConfig, start: datetime) -> None:
        self.run_id = run_id
        self.profile = profile
        self.scenario = scenario
        self.start = start
        self.duration_minutes = scenario.duration_hours * 60
        self._cursor = 0
        self._settlement = asyncio.Lock()
        self.failed = False

        # Benchmark order at the same minute: booking creation first, then incidents in YAML order.
        bookings = sorted(
            simulation_service.generate_bookings(scenario, config, start),
            key=lambda booking: (booking.created_at, booking.booking_id),
        )
        self._inputs = sorted(
            [ScenarioInput(b.created_at, self._id("request", b.booking_id), b) for b in bookings]
            + [
                ScenarioInput(start + timedelta(minutes=i.at_minute), self._id("incident", str(index)), i)
                for index, i in enumerate(scenario.incidents)
            ],
            key=lambda item: item.at,
        )

    def _id(self, kind: str, key: str) -> str:
        return uuid5(NAMESPACE_URL, f"chargepilot/interactive/{self.run_id}/{kind}/{key}").hex

    @property
    def next_at(self) -> datetime | None:
        cursor = self._cursor
        return self._inputs[cursor].at if cursor < len(self._inputs) else None

    def limit(self, target: datetime) -> datetime:
        boundary = self.next_at
        return min(target, boundary) if boundary is not None else target

    def due(self, now: datetime) -> bool:
        boundary = self.next_at
        return boundary is not None and now >= boundary

    def status(self, now: datetime, policy_id: str) -> InteractiveScenarioStatus:
        elapsed = min(self.duration_minutes, max(0, int((now - self.start).total_seconds() // 60)))
        return InteractiveScenarioStatus(
            station_profile_id=self.profile,
            scenario_id=self.scenario.scenario_id,
            name=self.scenario.name,
            policy_id=policy_id,
            started_at=self.start,
            duration_minutes=self.duration_minutes,
            elapsed_minutes=elapsed,
            status="blocked" if self.failed else "horizon_complete" if elapsed == self.duration_minutes else "running",
        )

    async def settle_due(self, rt: StationRuntime) -> None:
        """Drain inputs at the reached boundary. The cursor holds physics here across awaits."""
        async with self._settlement:
            while not self.failed and self.due(rt.simulator.now) and not rt.has_pending_safety():
                item = self._inputs[self._cursor]
                if rt.is_interaction_frozen():
                    return
                try:
                    if isinstance(item.payload, Booking):
                        await self._release_request(rt, item, item.payload)
                    else:
                        await simulation_service.apply_live_incident(rt, item.payload, scenario_event_id=item.event_id)
                except Exception:
                    # No automatic retry after an ambiguous write or failed safety readback.
                    self.failed = True
                    logger.exception("Interactive run %s stopped at %s (event %s)", self.run_id, item.at, item.event_id)
                    return
                self._cursor += 1

    async def _release_request(self, rt: StationRuntime, item: ScenarioInput, booking: Booking) -> None:
        resident_id = self._id("resident", booking.resident_id)
        identity = UserRecord(
            user_id=resident_id,
            email=f"background-{resident_id}@{SCENARIO_DOMAIN}",
            role=Role.RESIDENT,
            display_name=f"Xe nền {booking.resident_id.rsplit('-', 1)[-1]}",
            vehicle_model=booking.request.vehicle_model,
            consent=booking.consent,
            created_at=item.at,
            account_kind="background",
            origin_run_id=repository.current_run_id(),
        )
        request = booking.request
        walk_in = request.mode == ChargeMode.WALK_IN
        try:
            if walk_in:
                await guest_service.admit(
                    rt,
                    identity=identity,
                    source=BookingSource.SCENARIO_WALK_IN,
                    receipt_key=item.event_id,
                    request_hash=charging_service._request_hash(request),
                    vehicle_model=request.vehicle_model,
                    zone=request.zone,
                    soc_now=request.soc_now,
                    soc_target=request.soc_target,
                    departure_at=request.deadline,
                )
            else:
                repository.insert_background_resident(identity)
                await charging_service.book(request, resident_id, booking.consent, item.event_id, scheduled_at=item.at)
        except DomainError as exc:
            if exc.code != ErrorCode.PROPOSAL_EXPIRED:
                raise
            rt.store.record_event(
                StationEvent(
                    event_id=item.event_id,
                    type=EventType.BACKGROUND_REQUEST_REJECTED,
                    occurred_at=item.at,
                    detail=f"{'scenario_walk_in' if walk_in else 'scenario_reservation'}: {exc.detail}",
                )
            )


@dataclass(frozen=True)
class InteractiveScenarioInputs:
    run_id: str
    profile: str
    scenario: Scenario
    config: StationConfig
    start: datetime

    def build(self) -> InteractiveScenario:
        return InteractiveScenario(self.run_id, self.profile, self.scenario, self.config, self.start)


def resolve_interactive_inputs(
    settings: Settings, *, start_date: date | None = None
) -> InteractiveScenarioInputs | None:
    if not settings.interactive_scenario:
        return None
    if not demo_backend_enabled(settings) or not settings.control_loop_enabled or settings.agent_demo_services:
        raise ValueError(
            "INTERACTIVE_SCENARIO cần môi trường demo ngoài production, CONTROL_LOOP_ENABLED=true "
            "và AGENT_DEMO_SERVICES=false"
        )
    if settings.app_env != "test":
        from uuid import uuid4

        run_id = uuid4().hex
    else:
        run_id = settings.interactive_run_id
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("INTERACTIVE_SCENARIO cần INTERACTIVE_RUN_ID hợp lệ")
    profile = catalog.station_profile_id(settings.station_profile)
    config = catalog.load_station_config(profile)
    scenario = catalog.load_scenario(settings.interactive_scenario, profile, ScenarioPurpose.INTERACTIVE)
    if scenario.start_time.tzinfo is not None:
        raise ValueError("Interactive Scenario cần start_time theo giờ địa phương của trạm")
    zone = ZoneInfo(config.timezone)
    day = start_date or datetime.now(UTC).astimezone(zone).date()
    start = datetime.combine(day, scenario.start_time, tzinfo=zone)
    return InteractiveScenarioInputs(run_id, profile, scenario, config, start)


def resolve_interactive_scenario(settings: Settings, *, start_date: date | None = None) -> InteractiveScenario | None:
    inputs = resolve_interactive_inputs(settings, start_date=start_date)
    return inputs.build() if inputs is not None else None
