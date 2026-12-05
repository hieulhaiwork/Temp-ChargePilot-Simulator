"""PR-R1 — RT3 decision deadline, Fallback E and coalescing (ported from 8cf95f7 / 3147df6 into the Showcase loop).

Only registry.DEADLINE_POLICIES (RT3-* / LAB2-BBF, opt-in packs) enforce the deadline or coalesce replans; B0–M3b and
OV2 keep their previous behaviour. A deadline miss never leaves the station without a Guard-checked plan.
"""

import asyncio
import dataclasses

import pytest

pytest.importorskip("ev2gym")

from src.models.charging import StrategyName  # noqa: E402
from src.models.events import EventType, StationEvent  # noqa: E402
from src.optimizer import registry  # noqa: E402
from src.services import catalog, control_loop, hybrid_planner, simulation_service  # noqa: E402


@pytest.fixture
def rt3():
    from src.optimizer.operational_v2 import register_operational_v2_policies, unregister_operational_v2_policies
    from src.optimizer.realtime_v3 import register_realtime_v3_policies, unregister_realtime_v3_policies

    before = set(registry.POLICIES)
    register_operational_v2_policies()
    register_realtime_v3_policies()
    yield
    if "RT3-C2" not in before:
        unregister_realtime_v3_policies()
    if "OV2-ACLA" not in before:
        unregister_operational_v2_policies()


def _runtime(policy):
    from src.services.runtime import build_sim_runtime
    from tests.factories import NOW, load_4port_fixture, load_scenario_fixture

    return build_sim_runtime(
        load_scenario_fixture("hybrid_evening"), policy, load_4port_fixture(), catalog.load_tariff(), NOW
    )


@pytest.mark.parametrize("strategy", [StrategyName.SIM_B0, StrategyName.SIM_M3A, StrategyName.SIM_M3B])
def test_frozen_policies_neither_enforce_the_deadline_nor_coalesce(strategy):
    rt = _runtime(strategy)
    assert rt.scheduler.coalesces_replans() is False
    asyncio.run(control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt))
    deadline = rt.scheduler.last_diagnostics.get("deadline", {})
    assert deadline.get("enforced") is False and not deadline.get("fallback")


def test_frozen_policy_kpis_do_not_depend_on_the_deadline_constant(monkeypatch):
    scenario = catalog.load_scenario("hybrid_evening")
    normal = simulation_service.run_scenario(scenario, StrategyName.SIM_M3A)
    monkeypatch.setattr(hybrid_planner, "DECISION_DEADLINE_S", 1e-6)
    tiny = simulation_service.run_scenario(scenario, StrategyName.SIM_M3A)
    assert tiny.kpis.model_dump(exclude={"replan_p95_seconds"}) == normal.kpis.model_dump(
        exclude={"replan_p95_seconds"}
    )


def test_rt3_deadline_miss_takes_fallback_e_and_stays_safe(rt3, monkeypatch):
    """Every RT3 decision misses an (artificially) tiny deadline: Fallback E supplies a Guard-checked plan each time."""
    monkeypatch.setattr(hybrid_planner, "DECISION_DEADLINE_S", 1e-6)
    seen = []
    real = hybrid_planner.SimulatorScheduler.plan

    def spy(self, ctx):
        plan = real(self, ctx)
        seen.append(dict(self.last_diagnostics.get("deadline", {})))
        return plan

    monkeypatch.setattr(hybrid_planner.SimulatorScheduler, "plan", spy)
    result = simulation_service.run_scenario(catalog.load_scenario("hybrid_evening"), "RT3-C2")
    assert result.kpis.power_limit_violations == 0
    assert result.kpis.delivered_energy_kwh > 0  # tier 2 (B0 incumbent) keeps vehicles charging
    assert seen and all(d.get("enforced") and d.get("fallback") for d in seen)
    # QA-R1-05: the deadline (1 µs) is spent before planning starts ⇒ EVERY decision is late, never reported as met
    assert {d["decision_class"] for d in seen} <= {"fallback_late", "emergency_zero"}
    assert all(d["expired_before_fallback"] and d["fallback_late"] for d in seen)


def test_rt3_normal_deadline_runs_optimized_and_safe(rt3):
    result = simulation_service.run_scenario(catalog.load_scenario("hybrid_evening"), "RT3-C2")
    assert result.kpis.power_limit_violations == 0
    assert result.kpis.delivered_energy_kwh > 0


def test_rt3_coalesces_concurrent_events_and_records_each_once(rt3):
    rt = _runtime("RT3-C2")
    assert rt.scheduler.coalesces_replans() is True
    recorded = []
    rt.store = dataclasses.replace(rt.store, record_event=lambda e: recorded.append(e.event_id))

    async def burst():
        events = [StationEvent(type=EventType.TICK, occurred_at=rt.clock()) for _ in range(4)]
        await asyncio.gather(*(control_loop.on_event(e, rt) for e in events))
        return events

    events = asyncio.run(burst())
    outcomes = [row.get("outcome") for row in rt.recorder.decision_latency]
    assert "coalesced" in outcomes  # at least one waiter was covered by the leader's single replan
    assert sorted(recorded) == sorted(e.event_id for e in events)  # every event recorded exactly once


# ---- QA-R1-01: event t0 reaches the solver thread (port of f2e5797 copy_context) -------------------------------------


def test_solver_run_async_carries_the_event_t0_into_the_solver_thread():
    from src.models.scheduling import deadline as decision_deadline
    from src.services import solver

    async def main():
        with decision_deadline.receiving() as t0:
            return t0, await solver.run_async(decision_deadline.received_at)

    t0, seen = asyncio.run(main())
    assert seen == t0


def test_rt3_deadline_is_anchored_at_the_event_and_counts_the_lock_wait(rt3):
    rt = _runtime("RT3-C2")

    async def main():
        async with rt.decision_lock():  # another decision holds the lock while the event arrives
            task = asyncio.ensure_future(
                control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
            )
            await asyncio.sleep(0.1)
        await task

    asyncio.run(main())
    deadline = rt.scheduler.last_diagnostics["deadline"]
    assert deadline["anchor"] == "event"
    assert deadline["received_to_plan_ms"] >= 80  # the lock wait is part of the decision time
    assert deadline["elapsed_ms"] >= deadline["received_to_plan_ms"]


# ---- QA-R1-05: approve-time miss, held / B0 incumbent tiers, emergency zero ------------------------------------------


def _slow_decide(monkeypatch, sleep_s, calls=None):
    import time

    real = hybrid_planner.SimulatorScheduler.decide
    count = {"n": 0}

    def decide(self, station, ctx):
        count["n"] += 1
        if calls is None or count["n"] in calls:
            time.sleep(sleep_s)
        return real(self, station, ctx)

    monkeypatch.setattr(hybrid_planner.SimulatorScheduler, "decide", decide)


def _tick(rt):
    return asyncio.run(control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt))


def test_rt3_miss_at_approve_uses_fallback_e_on_time_and_guard_checked(rt3, monkeypatch):
    rt = _runtime("RT3-C2")
    rt.scheduler.deadline_s = 0.5
    _slow_decide(monkeypatch, 0.47)  # tier 1 returns with < DECISION_APPLY_MARGIN_S left ⇒ not applied
    _tick(rt)
    deadline = rt.scheduler.last_diagnostics["deadline"]
    assert deadline["fallback"] and deadline["fallback_stage"] == "before_approve"
    assert deadline["fallback_kind"] in {"b0_incumbent", "held_optimized"}
    assert deadline["decision_class"] == "fallback_on_time" and deadline["fallback_late"] is False
    approved = rt.scheduler.last_approved  # Fallback E went through kernel.approve (Physical Guard)
    assert approved is not None
    for vid, kw in rt.scheduler.last_terminal_setpoints.items():  # SAFE-1 / SAFE-1b never above the approved value
        assert kw <= approved.setpoints_kw[vid] + 1e-9


def test_rt3_miss_after_an_optimized_decision_can_hold_the_tier1_plan(rt3, monkeypatch):
    rt = _runtime("RT3-C2")
    rt.scheduler.deadline_s = 0.5
    _tick(rt)  # tier 1 on time ⇒ remembered for the bounded hold
    assert rt.scheduler.last_diagnostics["deadline"]["decision_class"] == "optimized_on_time"
    _slow_decide(monkeypatch, 0.47)
    _tick(rt)
    deadline = rt.scheduler.last_diagnostics["deadline"]
    assert deadline["fallback"] and deadline["decision_class"] == "fallback_on_time"
    assert deadline["fallback_kind"] in {"held_optimized", "b0_incumbent"}


def test_rt3_fallback_without_any_safe_plan_is_emergency_zero(rt3, monkeypatch):
    rt = _runtime("RT3-C2")
    monkeypatch.setattr(hybrid_planner, "DECISION_DEADLINE_S", 1e-6)
    rt.scheduler.deadline_s = 1e-6

    def boom(self, station, ctx):
        raise RuntimeError("B0 unavailable")

    monkeypatch.setattr(hybrid_planner.SimulatorScheduler, "_b0_proposal", boom)
    _tick(rt)
    deadline = rt.scheduler.last_diagnostics["deadline"]
    assert deadline["fallback_kind"] == "safe_zero" and deadline["decision_class"] == "emergency_zero"
    assert deadline["service"] == "emergency" and rt.scheduler.last_terminal_setpoints == {}


# ---- QA-R1-02: admission fork is a simulation (D-15) ------------------------------------------------------------------


def test_admission_fork_runs_without_a_wall_clock_deadline(rt3):
    from src.services.runtime import fork_runtime

    rt = _runtime("RT3-C2")
    frt = fork_runtime(rt, list(rt.store.active_bookings()))
    assert frt.scheduler.deadline_mode == hybrid_planner.DEADLINE_MODE_SIMULATION
    assert rt.scheduler.deadline_mode == hybrid_planner.DEADLINE_MODE_LIVE  # live unchanged


# ---- QA-R1-05: D-19 dedupe of a re-delivered event, OV2 unchanged ----------------------------------------------------


def test_rt3_redelivered_event_is_recorded_once(rt3):
    rt = _runtime("RT3-C2")
    recorded = []
    rt.store = dataclasses.replace(rt.store, record_event=lambda e: recorded.append(e.event_id))
    event = StationEvent(type=EventType.TICK, occurred_at=rt.clock())
    asyncio.run(control_loop.on_event(event, rt))
    asyncio.run(control_loop.on_event(event, rt))
    assert recorded == [event.event_id]


def test_ov2_neither_enforces_the_deadline_nor_coalesces(rt3):
    rt = _runtime("OV2-ACLA")
    assert rt.scheduler.coalesces_replans() is False
    _tick(rt)
    deadline = rt.scheduler.last_diagnostics.get("deadline", {})
    assert deadline.get("enforced") is False and not deadline.get("fallback")
