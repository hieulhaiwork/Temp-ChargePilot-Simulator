"""PR-O3 — planner adapter for R&D dispatch/optimizers (OV2 step 1, 3668231): AC dispatch wiring, DC model binding,
consent lower bounds integrated in an AC LP that `accepts_minimums`. Frozen B0–M3b keep the repair path."""

from types import SimpleNamespace

import pytest

pytest.importorskip("ev2gym")

from src.models.charging import StrategyName  # noqa: E402
from src.optimizer import registry  # noqa: E402
from src.services import catalog, hybrid_planner, simulation_service  # noqa: E402

PROBE = registry.PolicySpec(
    "O3-probe",
    "test-1",
    "llf",
    "ac_rolling_lp_ci",
    "rolling_lp",
    "fixed_share",
    "O3 adapter probe",
    "ac_lookahead_fast",
)


@pytest.fixture
def probe_policy():
    spec = registry.register_policy(PROBE)
    yield spec
    registry.unregister_policy(PROBE.id)


def test_bind_dispatch_models_binds_only_dispatch_with_the_hook():
    bound = []
    hooked = SimpleNamespace(bind_charging_model=bound.append)
    algorithms = SimpleNamespace(dispatch={"AC": hooked, "DC": object()}, dc_charging_model="dc-model")
    hybrid_planner.bind_dispatch_models(algorithms)
    assert bound == ["dc-model"]


@pytest.mark.parametrize("strategy", [StrategyName.SIM_B0, StrategyName.SIM_M3A])
def test_frozen_policies_keep_the_repair_consent_path(strategy):
    from src.services.runtime import build_sim_runtime
    from tests.factories import NOW, load_4port_fixture, load_scenario_fixture

    rt = build_sim_runtime(
        load_scenario_fixture("hybrid_evening"), strategy, load_4port_fixture(), catalog.load_tariff(), NOW
    )
    assert not getattr(rt.scheduler.algorithms().optimizers["AC"], "accepts_minimums", False)


def test_registered_ac_dispatch_and_integrated_consent_run_end_to_end_behind_the_guard(probe_policy):
    scenario = catalog.load_scenario("hybrid_evening")
    result = simulation_service.run_scenario(scenario, PROBE.id)
    assert result.kpis.power_limit_violations == 0
    assert result.kpis.blocked_commands == 0
    assert result.kpis.delivered_energy_kwh > 0


async def _consent_probe_run(monkeypatch=None, fail_lp=False):
    """AC vehicle at the 18:00 peak whose resident allows no start delay: a consent lower bound exists."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from src.models.charging import ConsentScope
    from src.models.events import EventType, StationEvent
    from src.services import control_loop
    from src.services.runtime import build_sim_runtime, visit_of
    from tests.factories import booking

    config, tariff = catalog.load_station_config(), catalog.load_tariff()
    scenario = catalog.load_scenario("hybrid_evening")
    start = datetime.combine(datetime(2026, 11, 23).date(), scenario.start_time, tzinfo=ZoneInfo("Asia/Ho_Chi_Minh"))
    rt = build_sim_runtime(scenario, PROBE.id, config, tariff, start)
    if fail_lp:
        optimizer = rt.scheduler.algorithms().optimizers["AC"]
        real = type(optimizer).__call__

        def failing(self, *args, **kwargs):
            result = real(self, *args, **kwargs)
            if "minimums" in kwargs:  # only the consent-integrated solve fails
                result.diagnostics["fallback_reason"] = "solver_error"
            return result

        monkeypatch.setattr(type(optimizer), "__call__", failing)
    b = booking("ac1", zone="AC", kwh=10, hours=10, now=rt.clock()).model_copy(
        update={"consent": ConsentScope(max_start_delay_minutes=0)}
    )
    rt.store.save_booking(b)
    rt.simulator.upsert_vehicle(visit_of(b, rt.clock()))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
    power = next(c for c in rt.simulator.state().connectors if c.booking_id == "ac1").power_kw
    return rt.scheduler.last_diagnostics, power


async def test_consent_lower_bound_is_solved_inside_the_ac_lp(probe_policy):
    """QA-O3-01: the AC LP that accepts_minimums solves the consent bound itself; the vehicle starts charging."""
    diagnostics, power = await _consent_probe_run()
    assert diagnostics["consent_mode"] == "integrated"
    assert diagnostics["consent_forced_start_kw"]["ac1"] > 0
    assert power > 0


async def test_consent_lp_failure_falls_back_to_the_repair_path(probe_policy, monkeypatch):
    """QA-O3-01 / OV2 §6: a failed consent-integrated LP falls back to the existing repair path (still charging)."""
    diagnostics, power = await _consent_probe_run(monkeypatch, fail_lp=True)
    assert diagnostics["consent_mode"] == "repair"
    assert diagnostics["AC"]["fallback_reason"] == "solver_error"
    assert power > 0
