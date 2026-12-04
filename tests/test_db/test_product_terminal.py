"""Positive sub-quantum DC residuals must pass through the real planner, Guard and physics."""

from datetime import timedelta

import pytest

from src.models.charging import ChargeMode, ChargeRequest
from src.models.control import CommandType
from src.models.events import EventType, StationEvent
from src.models.simulation import Incident, IncidentType
from src.services import catalog, charging_service, control_loop, runtime, simulation_service
from tests.factories import NOW


@pytest.mark.parametrize("code", ["VINFAST_VF3_P001", "VINFAST_VF8_P001", "VINFAST_VF9_P001"])
@pytest.mark.parametrize("remaining", [0.000175, 0.001225])
async def test_positive_terminal_residual_is_delivered_without_rounding(product_vehicle_catalog, code, remaining):
    claim, _ = product_vehicle_catalog
    config = catalog.load_station_config()
    vehicle = claim.snapshot.get(code)
    scenario = catalog.load_scenario("hybrid_evening")
    rt = runtime.build_sim_runtime(scenario, "M3a", config, catalog.load_tariff(), NOW)
    now = rt.clock()
    soc_start = 80 - remaining / vehicle.usable_capacity_kwh * 100
    request = ChargeRequest(
        vehicle_model=code,
        soc_now=soc_start,
        soc_target=80,
        mode=ChargeMode.WALK_IN,
        deadline=now + timedelta(hours=2),
        zone="DC",
    )
    booking = charging_service._hypothetical(rt, request, "resident-terminal", "terminal")
    rt.store.save_booking(booking)
    rt.simulator.upsert_vehicle(runtime.visit_of(booking, now))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=now), rt)
    approved = rt.scheduler.last_approved.setpoints_kw[booking.booking_id]
    assert 0 < approved < control_loop.POWER_TOL_KW
    setpoints = [
        c for c in rt.recent_commands if c.type == CommandType.SET_POWER and c.booking_id == booking.booking_id
    ]
    assert setpoints and setpoints[-1].power_kw == approved
    assert rt.simulator.kernel.setpoints[booking.booking_id] == approved
    assert rt.scheduler.last_terminal_setpoints == {booking.booking_id: approved}
    # Replanning before physical progress should not emit another sub-quantum command.
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=now), rt)
    assert [c for c in rt.recent_commands if c.type == CommandType.SET_POWER] == setpoints
    seen = []
    for _ in range(60):
        events = rt.simulator.step(1)
        seen.extend(events)
        await control_loop.on_minute(rt, events)
        if any(e.type == EventType.CHARGE_COMPLETED for e in seen):
            break
    assert sum(e.type == EventType.CHARGE_COMPLETED for e in seen) == 1
    session = rt.simulator.queue.sessions[booking.booking_id]
    assert session.delivered_battery_kwh == pytest.approx(remaining, abs=2e-8)
    assert rt.simulator.adapter.soc(booking.booking_id) == pytest.approx(0.8, abs=1e-10)
    assert rt.simulator.applied_constraint_violation_count == 0


async def test_terminal_power_does_not_bypass_fault_or_credit_undelivered_energy(product_vehicle_catalog):
    claim, _ = product_vehicle_catalog
    config = catalog.load_station_config()
    scenario = catalog.load_scenario("hybrid_evening")
    rt = runtime.build_sim_runtime(scenario, "M3a", config, catalog.load_tariff(), NOW)
    now = rt.clock()
    code = "VINFAST_VF8_P001"
    remaining = 0.000175
    v = claim.snapshot.get(code)
    request = ChargeRequest(
        vehicle_model=code,
        soc_now=80 - remaining / v.usable_capacity_kwh * 100,
        soc_target=80,
        mode=ChargeMode.WALK_IN,
        deadline=now + timedelta(hours=2),
        zone="DC",
    )
    b = charging_service._hypothetical(rt, request, "resident-terminal", "terminal")
    rt.store.save_booking(b)
    rt.simulator.upsert_vehicle(runtime.visit_of(b, now))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=now), rt)
    connector = next(c.connector_id for c in rt.simulator.state().connectors if c.booking_id == b.booking_id)
    await simulation_service.apply_live_incident(
        rt, Incident(type=IncidentType.CONNECTOR_FAULT, connector_id=connector)
    )
    # Make every DC connector unavailable so re-dispatch cannot legitimately charge the vehicle elsewhere.
    for c in config.connectors:
        if c.zone == "DC" and c.connector_id != connector:
            await simulation_service.apply_live_incident(
                rt, Incident(type=IncidentType.CONNECTOR_FAULT, connector_id=c.connector_id)
            )
    for _ in range(20):
        events = rt.simulator.step(1)
        assert not any(e.type == EventType.CHARGE_COMPLETED for e in events)
        await control_loop.on_minute(rt, events)
    assert rt.simulator.queue.sessions[b.booking_id].delivered_battery_kwh == 0
    assert rt.simulator.adapter.soc(b.booking_id) < 0.8
    assert rt.simulator.applied_constraint_violation_count == 0
