"""Lớp vật lý của Guard backend phải ĐI QUA Guard của HybridSimulator (ADR-017), không phải bản viết lại."""

import subprocess
import sys

from src.guard.physical import adapter as physical
from src.models.control import CommandType, GuardRule
from tests.test_guard.test_rules import _cmd, _ctx, _rules_hit, _state


def test_power_and_dispatch_checks_call_the_simulator_guard(monkeypatch):
    calls = []
    real_guard, real_dispatch = physical.simulator_guard, physical.validate_dispatch
    monkeypatch.setattr(physical, "simulator_guard", lambda *a, **k: calls.append("guard") or real_guard(*a, **k))
    monkeypatch.setattr(
        physical, "validate_dispatch", lambda *a, **k: calls.append("dispatch") or real_dispatch(*a, **k)
    )
    _rules_hit(_cmd("AC-01-1", 7), _ctx())
    _rules_hit(_cmd("AC-01-1", None, ctype=CommandType.ASSIGN_CONNECTOR, booking_id="b-new"), _ctx())
    assert "guard" in calls and "dispatch" in calls


def test_violation_detail_carries_the_simulator_reason():
    ctx = _ctx(_state(available=200, DC_01_1=60, DC_01_2=60))
    cfg = ctx.config.model_copy(update={"physical_zone_cap_kw": {"AC": 22.0, "DC": 100.0}})
    from dataclasses import replace

    from src.guard.checker import check

    verdict = check(_cmd("AC-01-1", 7), replace(ctx, config=cfg, batch=(_cmd("AC-01-1", 7),)))
    total = [v for v in verdict.violations if v.rule == GuardRule.TOTAL_POWER]
    assert total and "Zone limit exceeded: DC" in total[0].detail


def test_physical_layer_does_not_import_ev2gym():
    """Image Render không cài ev2gym: lớp vật lý chỉ dùng phần thuần Python của simulator."""
    code = "import sys; import src.guard.physical.adapter; print('ev2gym' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_guard_enforces_s9_product_limits():
    from dataclasses import replace

    from src.guard.checker import check
    from src.models.station import ConnectorState, ConnectorStatus, SessionProgress, StationState
    from src.services import catalog
    from tests.test_guard.test_rules import NOW, _booking

    s9 = catalog.load_station_config("hybrid_9port")
    active_dc = ("DC-01-1", "DC-01-2", "DC-02-1", "DC-02-2", "DC-03-1")
    conns = [
        ConnectorState(
            connector_id=spec.connector_id,
            status=ConnectorStatus.CHARGING if spec.connector_id.startswith("DC-") else ConnectorStatus.IDLE,
            power_kw=40.0 if spec.connector_id in active_dc else 0.0,
            max_power_kw=spec.max_power_kw,
            booking_id=f"b-{spec.connector_id}" if spec.connector_id.startswith("DC-") else None,
        )
        for spec in s9.connectors
    ]
    dc_conns = [c for c in conns if c.booking_id is not None]
    sessions = [
        SessionProgress(booking_id=c.booking_id, connector_id=c.connector_id, arrived_at=NOW, plugged_in_at=NOW)
        for c in dc_conns
    ]
    state = StationState(
        timestamp=NOW,
        available_power_kw=s9.grid_input_limit_kw,
        connectors=conns,
        sessions=sessions,
        schedule_version=3,
    )
    # Valid pre-state: 5 * 40 kW = 200 kW output (200 / 0.95 = 210.53 kW <= 248.21 kW grid input limit).
    base_ctx = replace(_ctx(state), config=s9, bookings={c.booking_id: _booking() for c in dc_conns})

    # Positive control: +10 kW on DC-03-2 -> 210 kW output (221.05 kW grid input <= 260 kW), cabinet 50 <= 120 kW.
    ok_cmd = _cmd("DC-03-2", 10.0, booking_id="b-DC-03-2")
    verdict_ok = check(ok_cmd, replace(base_ctx, batch=(ok_cmd,)))
    assert verdict_ok.passed and not verdict_ok.violations

    # Negative control: +55 kW on DC-03-2 -> 255 kW output (268.42 kW grid input > 248.21 kW), port 55 <= 60, cab 95 <= 120.
    bad_cmd = _cmd("DC-03-2", 55.0, booking_id="b-DC-03-2")
    verdict_bad = check(bad_cmd, replace(base_ctx, batch=(bad_cmd,)))
    assert not verdict_bad.passed
    assert {v.rule for v in verdict_bad.violations} == {GuardRule.TOTAL_POWER}
