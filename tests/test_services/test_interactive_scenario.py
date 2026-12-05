"""G3 integration on a real Primary Runtime and the existing booking, clock and Guard paths."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from shutil import copyfile, copytree
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config

from src.config import Settings, get_settings
from src.main import app, lifespan
from src.models.api import ErrorCode
from src.models.charging import BookingSource, ChargeMode, ChargeRequest, ServiceClass
from src.models.control import CommandSource, Role
from src.models.copilot import ActorContext
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.models.simulation import Incident, IncidentType
from src.models.station import ConnectorStatus
from src.models.what_if import ReviseVehicle
from src.services import (
    auth,
    catalog,
    charging_service,
    control_loop,
    repository,
    runtime,
    simulation_service,
    station_service,
)
from src.services.copilot.negotiation_lifecycle import NegotiationCoordinator
from src.services.copilot.snapshot import capture_atomic_snapshot
from src.services.copilot.what_if import run_what_if
from src.services.errors import DomainError
from src.services.interactive_scenario import resolve_interactive_scenario
from src.services.simulation_clock import SimulationClock
from src.services.simulation_service import generate_bookings
from tests.test_services.test_simulation_clock import FakeMonotonic

ROOT = Path(__file__).resolve().parents[2]
DAY = date(2026, 12, 2)
PROFILE = "hybrid_9port"


@pytest.fixture
def scenario_settings(monkeypatch):
    settings = get_settings()
    for key, value in {
        "app_env": "test",
        "station_profile": PROFILE,
        "interactive_scenario": "typical_day",
        "interactive_run_id": "test-run",
        "control_loop_enabled": True,
        "agent_demo_services": False,
        "negotiation_profile": "default",
        "sim_time_scale": 60,
        "live_strategy": "B0",
        "seed_users_json": "",
    }.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    return settings


@pytest.fixture
def boundary_scenario(tmp_path, monkeypatch, scenario_settings):
    product = tmp_path / "config"
    copytree(catalog.CONFIG_DIR, product)
    target = product / "scenarios" / PROFILE / "interactive" / "interactive_boundaries.yaml"
    copyfile(ROOT / "tests/fixtures/scenarios/interactive_boundaries.yaml", target)
    monkeypatch.setattr(catalog, "CONFIG_DIR", product)
    monkeypatch.setattr(scenario_settings, "interactive_scenario", target.stem)
    return target


@pytest.fixture
def scenario_time(monkeypatch):
    monotonic = FakeMonotonic()

    def fake_clock(config, origin=None):
        return SimulationClock(
            origin_station_time=origin, time_scale=get_settings().sim_time_scale, monotonic=monotonic
        )

    monkeypatch.setattr(runtime, "_live_clock", fake_clock)
    return monotonic


def _migrate(url: str) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


async def _start(settings: Settings) -> runtime.StationRuntime:
    run = resolve_interactive_scenario(settings, start_date=DAY)
    assert run is not None
    rt = runtime.get_runtime(interactive=run)
    await run.settle_due(rt)
    assert not run.failed
    if rt.plan is None:
        await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=run.start), rt)
    rt.start_interactive_clock()
    return rt


async def _reach(rt: runtime.StationRuntime, at_minute: int) -> None:
    """Execute the same iteration as the background loop up to a fixed fake-clock target."""
    target = rt.interactive.start + timedelta(minutes=at_minute)
    for _ in range(120):
        await control_loop.advance_live(rt)
        if rt.simulator.now == target and not rt.interactive.due(target):
            return
        assert rt.simulator.now <= target and not rt.interactive.failed
    pytest.fail(f"Runtime did not reach {target} from {rt.simulator.now}")


def test_selection_uses_interactive_catalog_and_rejects_invalid_profiles(
    monkeypatch, scenario_settings, boundary_scenario
):
    selected = resolve_interactive_scenario(scenario_settings, start_date=DAY)
    assert selected is not None
    assert selected.scenario.scenario_id == "interactive_boundaries"
    assert selected.start.isoformat() == "2026-12-02T17:00:00+07:00"
    original = boundary_scenario.read_text()
    boundary_scenario.write_text(original.replace("station_profile: hybrid_9port", "station_profile: another_profile"))
    with pytest.raises(ValueError, match="station_profile"):
        resolve_interactive_scenario(scenario_settings)
    boundary_scenario.write_text(original.replace("DC-01-2", "missing-connector"))
    with pytest.raises(ValueError, match="missing-connector"):
        resolve_interactive_scenario(scenario_settings)
    monkeypatch.setattr(scenario_settings, "interactive_scenario", "hybrid_evening")
    with pytest.raises(catalog.UnknownScenarioError, match="interactive/hybrid_evening"):
        resolve_interactive_scenario(scenario_settings)
    monkeypatch.setattr(scenario_settings, "control_loop_enabled", False)
    with pytest.raises(ValueError, match="CONTROL_LOOP_ENABLED=true"):
        resolve_interactive_scenario(scenario_settings)
    monkeypatch.setattr(scenario_settings, "control_loop_enabled", True)
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "0")
    with pytest.raises(ValueError, match="ngoài production"):
        resolve_interactive_scenario(scenario_settings)
    monkeypatch.setattr(scenario_settings, "interactive_scenario", "")
    assert resolve_interactive_scenario(scenario_settings) is None


async def test_typical_day_boots_through_lifespan_and_allows_fresh_run(
    monkeypatch, fresh_pg_url, scenario_settings, scenario_time
):
    url = fresh_pg_url
    schema = parse_qs(urlparse(url).query)["options"][0].split("=")[1]
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    _migrate(url)
    from scripts.seed_catalog import load_manifest, load_tariff_manifest

    repository.seed_vehicle_catalog(url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(url, load_tariff_manifest(), test_schema=True)
    monkeypatch.setattr(scenario_settings, "database_url", url)
    monkeypatch.setattr(scenario_settings, "g7_isolated_checkpoint", True)
    monkeypatch.setattr(scenario_settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(scenario_settings, "live_strategy", "M3a")

    async with lifespan(app):
        rt = runtime.get_runtime()
        run = rt.interactive
        assert run is not None
        assert rt.simulator.now == rt.clock() == run.start
        assert run.start.isoformat().split("T")[1] == "12:00:00+07:00"
        assert rt.simulation_clock.time_scale == 60
        assert rt.simulator.state().available_power_kw == run.scenario.power_limit_kw
        assert run.scenario.power_limit_kw == pytest.approx(248.21052631578948)
        assert rt.scheduler.policy_id == "M3a"
        assert repository.list_bookings() == []
        with pytest.raises(ValueError, match="tiến trình sở hữu"):
            repository.claim_interactive_run(
                url, "different-run", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
            )
    assert runtime._live is None
    monkeypatch.setattr(scenario_settings, "interactive_run_id", "test-run-2")
    async with lifespan(app):
        assert runtime.get_runtime().interactive.run_id == "test-run-2"
        assert repository.list_bookings() == []
    with pytest.raises(ValueError, match="đã được dùng"):
        repository.claim_interactive_run(
            url, "different-run", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
        )


async def test_generated_reservations_and_walk_ins_reach_real_station_on_time(
    clean_db, scenario_settings, scenario_time, client, as_role
):
    rt = await _start(scenario_settings)
    run = rt.interactive
    workload = generate_bookings(run.scenario, rt.config, run.start)
    repeated = generate_bookings(run.scenario, rt.config, run.start)
    assert workload == repeated and len(workload) == 16
    assert sum(b.request.mode == ChargeMode.RESERVATION for b in workload) == 7
    assert sum(b.request.mode == ChargeMode.WALK_IN and b.request.zone == "DC" for b in workload) == 6
    reservation = min((b for b in workload if b.request.mode == ChargeMode.RESERVATION), key=lambda b: b.created_at)
    walk_in = min((b for b in workload if b.request.mode == ChargeMode.WALK_IN), key=lambda b: b.created_at)

    def minute(when):
        return int((when - run.start).total_seconds() // 60)

    assert repository.list_bookings() == []
    scenario_time.advance(minute(reservation.created_at))
    await _reach(rt, minute(reservation.created_at))
    stored = repository.list_bookings()
    assert len(stored) == 1 and stored[0].request == reservation.request
    assert stored[0].source == BookingSource.SCENARIO_RESERVATION
    assert stored[0].service_class == ServiceClass.COMMITTED
    assert stored[0].created_at == reservation.created_at
    assert not rt.simulator.state().sessions
    assert repository.get_user(stored[0].resident_id).password_hash is None
    with pytest.raises(DomainError) as invalid_login:
        auth.authenticate(repository.get_user(stored[0].resident_id).email, "demo-password")
    assert invalid_login.value.code == ErrorCode.UNAUTHENTICATED

    scenario_time.advance(minute(reservation.request.arrival_time) - minute(reservation.created_at))
    await _reach(rt, minute(reservation.request.arrival_time))
    assert any(s.booking_id == stored[0].booking_id for s in rt.simulator.state().sessions)
    assert not any(b.request == walk_in.request for b in repository.list_bookings())
    as_role(Role.OPERATOR, user_id="operator-1")
    response = await client.get("/api/v1/operator/station")
    assert response.status_code == 200
    metadata = response.json()["interactive_scenario"]
    assert metadata["scenario_id"] == "typical_day"
    assert metadata["policy_id"] == "B0"
    assert metadata["elapsed_minutes"] == minute(reservation.request.arrival_time)
    assert "bookings" not in metadata

    scenario_time.advance(minute(walk_in.created_at) - minute(reservation.request.arrival_time))
    await _reach(rt, minute(walk_in.created_at))
    await asyncio.gather(control_loop.advance_live(rt), control_loop.advance_live(rt))
    arrivals = [b for b in repository.list_bookings() if b.request == walk_in.request]
    assert len(arrivals) == 1
    assert arrivals[0].source == BookingSource.SCENARIO_WALK_IN
    assert arrivals[0].service_class == ServiceClass.BEST_EFFORT
    assert arrivals[0].declared_departure_at == walk_in.request.deadline
    assert any(s.booking_id == arrivals[0].booking_id for s in rt.simulator.state().sessions)
    events = repository.list_events(limit=300)
    assert sum(e.type == EventType.BOOKING_CREATED and e.booking_id == arrivals[0].booking_id for e in events) == 1


async def test_boundaries_hold_physics_through_reads_acquire_and_best_effort_demand(
    clean_db, scenario_settings, boundary_scenario, scenario_time
):
    rt = await _start(scenario_settings)
    start = rt.interactive.start
    assert rt.simulator.state().available_power_kw == 180
    assert len(repository.list_bookings()) == 2
    pre_cut = rt.simulator.state().total_power_kw
    assert pre_cut > 5
    scenario_time.advance(2)
    hold, status = rt.acquire_clock_hold(owner_user_id="resident", owner_role="resident")
    assert status.station_now == start + timedelta(minutes=2)
    scenario_time.advance(60)
    await control_loop.advance_live(rt)
    assert rt.clock() == rt.simulator.now == status.station_now
    assert rt.simulator.state().available_power_kw == 180
    rt.release_clock_hold(hold.hold_id, owner_user_id="resident", owner_role="resident")
    assert rt.clock() == status.station_now

    scenario_time.advance(8)
    rt.sync_clock()
    assert rt.clock() == rt.simulator.now == start + timedelta(minutes=5)
    assert rt.simulator.state().available_power_kw == 180
    with pytest.raises(DomainError) as pending:
        rt.acquire_clock_hold(owner_user_id="resident", owner_role="resident")
    assert pending.value.code == ErrorCode.COPILOT_NOT_READY
    await control_loop.advance_live(rt)
    assert rt.simulator.now == start + timedelta(minutes=5)
    assert rt.simulator.state().available_power_kw == 5
    assert (
        next(c.status for c in rt.simulator.state().connectors if c.connector_id == "DC-01-2") == ConnectorStatus.FAULT
    )
    assert control_loop.site_allocation_safe(rt)
    assert any(d.executed and d.command.source == CommandSource.EMERGENCY for d in repository.list_decisions())

    with pytest.raises(DomainError) as crossed:
        rt.acquire_clock_hold(owner_user_id="resident", owner_role="resident")
    assert crossed.value.code == ErrorCode.COPILOT_NOT_READY
    assert rt.simulator.now == start + timedelta(minutes=8)
    assert rt.clock_status().active_hold_count == 0
    await control_loop.advance_live(rt)
    assert (
        next(c.status for c in rt.simulator.state().connectors if c.connector_id == "DC-01-2") == ConnectorStatus.IDLE
    )

    scenario_time.advance(135)
    await _reach(rt, 145)
    events = repository.list_events(limit=300)
    scheduled = [
        e
        for e in reversed(events)
        if e.type
        in {
            EventType.POWER_LIMIT_CHANGED,
            EventType.CONNECTOR_FAULT,
            EventType.CONNECTOR_RESTORED,
            EventType.BACKGROUND_REQUEST_REJECTED,
        }
    ]
    assert [(e.type, int((e.occurred_at - start).total_seconds() // 60)) for e in scheduled] == [
        (EventType.POWER_LIMIT_CHANGED, 5),
        (EventType.CONNECTOR_FAULT, 5),
        (EventType.CONNECTOR_RESTORED, 8),
    ]
    bookings = repository.list_bookings()
    assert len(bookings) == 3
    final_guest = next(b for b in bookings if b.created_at == start + timedelta(minutes=47))
    assert final_guest.service_class == ServiceClass.BEST_EFFORT
    assert sum(e.type == EventType.VEHICLE_ARRIVED and e.booking_id == final_guest.booking_id for e in events) == 1
    assert station_service.build_overview(rt).interactive_scenario.status == "horizon_complete"


async def test_scenario_walk_in_rejected_once_when_all_compatible_ports_are_faulted(
    clean_db,
    scenario_settings,
    scenario_time,
):
    rt = await _start(scenario_settings)
    run = rt.interactive
    walk_in = min(
        (b for b in generate_bookings(run.scenario, rt.config, run.start) if b.request.mode == ChargeMode.WALK_IN),
        key=lambda b: b.created_at,
    )
    for connector in rt.config.connectors:
        if connector.zone == walk_in.request.zone:
            await simulation_service.apply_live_incident(
                rt, Incident(type=IncidentType.CONNECTOR_FAULT, connector_id=connector.connector_id)
            )
    arrival_minute = int((walk_in.created_at - run.start).total_seconds() // 60)
    scenario_time.advance(arrival_minute)
    await _reach(rt, arrival_minute)
    await run.settle_due(rt)
    assert not any(b.request == walk_in.request for b in repository.list_bookings())
    matches = [e for e in repository.list_events(limit=300) if e.event_id == run._id("request", walk_in.booking_id)]
    assert len(matches) == 1 and matches[0].type == EventType.BACKGROUND_REQUEST_REJECTED
    assert matches[0].booking_id is None and "không có cổng hoạt động" in matches[0].detail


async def test_failed_incident_keeps_the_boundary_closed(
    clean_db, scenario_settings, boundary_scenario, scenario_time, monkeypatch
):
    rt = await _start(scenario_settings)
    calls = []

    def reject_incident(incident):
        calls.append(incident.type)
        raise ValueError("Unable to apply incident")

    monkeypatch.setattr(rt.simulator, "inject_incident", reject_incident)
    scenario_time.advance(10)
    await control_loop.advance_live(rt)
    await control_loop.advance_live(rt)
    rt.sync_clock()
    assert calls == ["power_limit_change"]
    assert rt.simulator.now == rt.interactive.start + timedelta(minutes=5)
    assert station_service.build_overview(rt).interactive_scenario.status == "blocked"
    assert rt.simulator.state().available_power_kw == 180


async def test_resident_booking_and_copilots_share_interactive_runtime_while_frozen(
    clean_db, scenario_settings, boundary_scenario, scenario_time
):
    rt = await _start(scenario_settings)
    now = rt.simulator.now
    background = {b.booking_id for b in repository.list_bookings()}
    assert len(background) == 2
    repository.upsert_user(
        UserRecord(
            user_id="res-demo",
            email="demo@example.invalid",
            display_name="Resident",
            role=Role.RESIDENT,
            password_hash=auth.hash_password("local-test-only"),
            created_at=now,
        )
    )
    resident = auth.authenticate("demo@example.invalid", "local-test-only")
    hold, _ = rt.acquire_clock_hold(owner_user_id=resident.user_id, owner_role="resident")
    booking = await charging_service.book(
        ChargeRequest(
            mode="walk_in", vehicle_model="VF3", zone="AC", soc_now=50, soc_target=60, deadline=now + timedelta(hours=4)
        ),
        resident.user_id,
        idempotency_key="resident-extra",
    )
    assert {b.booking_id for b in repository.list_bookings()} == background | {booking.booking_id}
    assert any(s.booking_id == booking.booking_id for s in rt.simulator.state().sessions)
    before = rt.simulator.state()
    scenario_time.advance(60)
    coordinator = NegotiationCoordinator()
    try:
        assert await coordinator.run_scan(rt, booking.booking_id) is not None
    finally:
        await coordinator.close()
    snapshot = await capture_atomic_snapshot(rt)
    result = await run_what_if(
        snapshot,
        ActorContext(actor_id=resident.user_id, role=Role.RESIDENT, station_id=rt.config.station_id),
        ReviseVehicle(op="revise_vehicle", booking_id=booking.booking_id, target_soc=55),
    )
    assert result.status == "completed"
    assert rt.simulator.state() == before
    assert rt.clock() == now and rt.is_interaction_frozen()
    assert control_loop.site_allocation_safe(rt)
    assert rt.release_clock_hold(hold.hold_id, owner_user_id=resident.user_id, owner_role="resident")
