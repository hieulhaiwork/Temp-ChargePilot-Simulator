"""SAFE-A-01 regression: command generation must never leave a held setpoint above the plan.

Reproduces the evidence of SHOWCASE_RND_INTEGRATION/evidence/safe_a01 (S4 seed 102, M2b, minute 525 → 529): the plan lowered
DC-03-2 from 50.343 to 50.325 kW while the measured output (acceptance-limited) was 50.32597 kW; no SET_POWER was sent, the held
50.343 kW stayed in force and the site exceeded its grid input limit when acceptance recovered. The first five tests use only the
`diff_commands(previous, new, state, *, terminal_setpoints, held_dc_power)` signature of the frozen baseline (three of them are red
there on behaviour); the `held_state` tests use the parameter added by the fix (TypeError on the baseline). Production passes
`held_state`; `held_dc_power` is kept for these baseline-comparable tests.
"""

from datetime import UTC, datetime

from src.models.charging import PowerSlot, SchedulePlan, SessionPlan
from src.models.control import CommandType
from src.models.station import ConnectorState, ConnectorStatus, StationState
from src.services.control_loop import diff_commands

NOW = datetime(2026, 12, 5, 20, 45, tzinfo=UTC)


def _state(measured: dict[str, tuple[str, float]]) -> StationState:
    return StationState(
        timestamp=NOW,
        available_power_kw=248.21052631578948,
        connectors=[
            ConnectorState(
                connector_id=cid,
                status=ConnectorStatus.CHARGING,
                power_kw=kw,
                max_power_kw=60.0,
                booking_id=bid,
            )
            for cid, (bid, kw) in measured.items()
        ],
        queue=[],
        sessions=[],
        schedule_version=7,
    )


def _plan(desired: dict[str, tuple[str, float]]) -> SchedulePlan:
    return SchedulePlan(
        version=8,
        policy_id="M2b",
        created_at=NOW,
        horizon_start=NOW,
        step_minutes=15,
        sessions=[
            SessionPlan(booking_id=bid, connector_id=cid, slots=[PowerSlot(start=NOW, power_kw=kw)])
            for cid, (bid, kw) in desired.items()
        ],
        queue=[],
    )


def _set_power(commands):
    return {c.connector_id: c.power_kw for c in commands if c.type == CommandType.SET_POWER}


def test_safe_a01_decrease_below_held_setpoint_is_sent():
    """Exact SAFE-A-01 numbers: measured ≈ plan, held above plan ⇒ the decrease must be commanded."""
    state = _state({"DC-03-2": ("sim-102-032", 50.32597)})
    plan = _plan({"DC-03-2": ("sim-102-032", 50.325)})
    commands = diff_commands(None, plan, state, held_dc_power={"DC-03-2": 50.343})
    assert _set_power(commands) == {"DC-03-2": 50.325}


def test_small_held_excesses_do_not_accumulate_across_connectors():
    """Cumulative deadband: five held setpoints each +0.008 kW above plan (each below the 0.01 kW tolerance) must all be
    lowered, otherwise their sum (+0.04 kW) is delivered when acceptance recovers."""
    desired = {f"DC-0{i}-1": (f"b{i}", 40.0) for i in range(1, 6)}
    state = _state({cid: (bid, kw) for cid, (bid, kw) in desired.items()})
    held = {cid: kw + 0.008 for cid, (_bid, kw) in desired.items()}
    commands = diff_commands(None, _plan(desired), state, held_dc_power=held)
    assert _set_power(commands) == {cid: 40.0 for cid in desired}


def test_increase_within_tolerance_is_not_sent():
    """Increases keep the anti-chatter deadband: under-delivery by < 0.01 kW is safe."""
    state = _state({"AC-01-1": ("a1", 6.6)})
    plan = _plan({"AC-01-1": ("a1", 6.605)})
    assert _set_power(diff_commands(None, plan, state, held_dc_power={"AC-01-1": 6.6})) == {}


def test_decreases_are_ordered_before_increases():
    """Within one batch, power is released before it is taken (decrease commands precede increase commands)."""
    state = _state({"DC-01-1": ("up", 20.0), "DC-02-1": ("down", 50.0)})
    plan = _plan({"DC-01-1": ("up", 30.0), "DC-02-1": ("down", 40.0)})
    held = {"DC-01-1": 20.0, "DC-02-1": 50.0}
    order = [
        c.connector_id for c in diff_commands(None, plan, state, held_dc_power=held) if c.type == CommandType.SET_POWER
    ]
    assert order == ["DC-02-1", "DC-01-1"]


def test_held_setpoint_not_measured_output_is_the_reference_for_stopping():
    """Stale state: a port reported at 0 kW (acceptance-limited) but holding 12 kW must receive an explicit stop."""
    state = _state({"DC-01-1": ("s1", 0.0)})
    plan = _plan({"DC-01-1": ("s1", 0.0)})
    assert _set_power(diff_commands(None, plan, state, held_dc_power={"DC-01-1": 12.0})) == {"DC-01-1": 0.0}


def test_held_state_covers_every_zone_not_only_dc():
    """An AC port clipped by the vehicle (reads 6.0 kW, holds 7.4 kW) with plan 6.0 kW must be lowered to 6.0 kW."""
    state = _state({"AC-01-1": ("a1", 6.0)})
    held = _state({"AC-01-1": ("a1", 7.4)})
    plan = _plan({"AC-01-1": ("a1", 6.0)})
    assert _set_power(diff_commands(None, plan, state, held_state=held)) == {"AC-01-1": 6.0}


def test_sent_value_never_exceeds_plan_and_is_not_resent():
    """Rounding: the commanded value is rounded down; once held at that value the same plan sends nothing."""
    state = _state({"DC-01-1": ("d1", 40.0)})
    plan = _plan({"DC-01-1": ("d1", 39.12345)})
    sent = _set_power(diff_commands(None, plan, state, held_dc_power={"DC-01-1": 40.0}))
    assert sent == {"DC-01-1": 39.123}
    again = diff_commands(None, plan, _state({"DC-01-1": ("d1", 39.123)}), held_dc_power={"DC-01-1": 39.123})
    assert _set_power(again) == {}


def test_stale_planning_snapshot_sends_only_decreases():
    """Stale state: the live station has a different occupant on a port than the planning snapshot. The batch keeps only
    decreases on ports that still match; no assignment, no increase, nothing for the mismatched port."""
    state = _state({"DC-01-1": ("up", 20.0), "DC-02-1": ("down", 50.0), "DC-03-1": ("old", 10.0)})
    held = _state({"DC-01-1": ("up", 20.0), "DC-02-1": ("down", 50.0), "DC-03-1": ("new", 10.0)})
    plan = _plan({"DC-01-1": ("up", 30.0), "DC-02-1": ("down", 40.0), "DC-03-1": ("old", 0.0)})
    commands = diff_commands(None, plan, state, held_state=held)
    assert [(c.type, c.connector_id, c.power_kw) for c in commands] == [(CommandType.SET_POWER, "DC-02-1", 40.0)]
