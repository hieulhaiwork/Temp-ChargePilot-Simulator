"""PR-SAFE-1b — an approved setpoint that completes its vehicle within the interval is sent exactly as approved.

SAFE-1 (strict setpoints) removed the stale setpoint above the plan that used to deliver the remainder the 0.001 kW
command quantum stranded when it rounded a completing setpoint down. These tests lock the planner-side fix: exact
completing setpoints, never above the Guard-approved value; non-completing setpoints keep the round-down quantum.
"""

import pytest

from src.models.control import CommandType, quantize_kw
from src.models.events import EventType, StationEvent
from src.services import control_loop, hybrid_planner
from src.services.runtime import visit_of
from tests.test_services.test_what_if import _add, _rt

REQUIRED_KWH = 0.6013  # 1 % of a VF8 (60.13 kWh): 20 % -> 21 %
B0_COMPLETING_KW = REQUIRED_KWH / 0.98 / 0.25  # spread over the first 15-minute interval (efficiency 0.98)


async def _run(rt, minutes):
    sent = []
    original = control_loop.diff_commands

    def spy(previous, new, state, **kw):
        commands = original(previous, new, state, **kw)
        sent.extend((state.timestamp, c.connector_id, c.power_kw) for c in commands if c.type == CommandType.SET_POWER)
        return commands

    control_loop.diff_commands = spy
    try:
        await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
        for _ in range(minutes):
            await control_loop.on_minute(rt, rt.simulator.step(1))
    finally:
        control_loop.diff_commands = original
    return sent


def _vehicle_at_21(rt):
    b = _add(rt)
    b.request.soc_target = 21
    rt.simulator.upsert_vehicle(visit_of(b, rt.clock()))
    return b


async def test_completing_setpoint_is_sent_exactly_and_the_vehicle_finishes_in_its_interval():
    rt = _rt()
    b = _vehicle_at_21(rt)
    sent = await _run(rt, 15)
    first = sent[0][2]
    assert first == pytest.approx(B0_COMPLETING_KW, rel=1e-12)  # exactly the approved value ...
    assert first <= B0_COMPLETING_KW + 1e-12  # ... never above it
    assert first != quantize_kw(first)  # not rounded onto the 0.001 kW grid
    assert rt.simulator.queue.sessions[b.booking_id].state == "FINISHED"


async def test_without_exact_completing_the_quantum_strands_the_remainder(monkeypatch):
    monkeypatch.setattr(hybrid_planner, "EXACT_COMPLETING", False)
    rt = _rt()
    b = _vehicle_at_21(rt)
    sent = await _run(rt, 15)
    assert sent[0][2] == quantize_kw(B0_COMPLETING_KW)
    assert rt.simulator.queue.sessions[b.booking_id].state == "CHARGING"  # SAFE-1 alone: remainder stranded


def test_completing_setpoints_select_only_vehicles_finished_within_the_interval():
    from types import SimpleNamespace

    vehicles = {
        "done": SimpleNamespace(remaining_kwh=REQUIRED_KWH),
        "long": SimpleNamespace(remaining_kwh=30.0),
        "idle": SimpleNamespace(remaining_kwh=1.0),
    }
    observation = SimpleNamespace(vehicles=vehicles, scenario=SimpleNamespace(efficiency=0.98))
    approved = SimpleNamespace(
        proposal=SimpleNamespace(observation=observation, interval_minutes=15),
        setpoints_kw={"done": B0_COMPLETING_KW, "long": 11.0, "idle": 0.0},
    )
    result = hybrid_planner._completing_setpoints(approved)
    assert result == {"done": pytest.approx(B0_COMPLETING_KW)}
    assert result["done"] == approved.setpoints_kw["done"]  # exactly the approved value, never above it
