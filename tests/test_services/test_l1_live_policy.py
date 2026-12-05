"""PR-L1 — R&D policy as LIVE policy in the R&D environment only (LIVE_POLICY_ID, never production), M3a-RCL pack policy
(roadmap O4 item, QA-O4-02), and QA-R1-04: an event covered by RT3 coalescing still reaches the negotiation hook."""

import asyncio

import pytest

from src.config import Settings, get_settings
from src.models.events import EventType, StationEvent
from src.optimizer import registry
from src.services import control_loop, runtime
from tests.test_optimizer.test_o4_policy_packs import packs as packs  # noqa: F401 (fixture)


@pytest.fixture
def live_env(monkeypatch, packs):  # noqa: F811
    def configure(pack: str, live: str):
        monkeypatch.setenv("LIVE_POLICY_ID", live)
        packs(pack)  # clears the settings cache and registers the pack
        return runtime.primary_station_config()

    yield configure
    get_settings.cache_clear()


def test_live_policy_id_selects_a_registered_rnd_policy(live_env):
    config = live_env("operational_v2", "M3a-RCL")
    policy_id, _ = runtime.live_policy(config)
    assert policy_id == "M3a-RCL"


def test_live_policy_id_needs_its_pack(monkeypatch):
    monkeypatch.setenv("LIVE_POLICY_ID", "RT3-C2")
    monkeypatch.setenv("POLICY_PACKS", "")
    get_settings.cache_clear()
    try:
        if "RT3-C2" in registry.POLICIES:
            pytest.skip("RT3-C2 registered by another test in this process")
        with pytest.raises(ValueError, match="POLICY_PACKS"):
            runtime.live_policy(runtime.primary_station_config())
    finally:
        get_settings.cache_clear()


def test_live_policy_id_is_refused_in_production():
    with pytest.raises(ValueError, match="LIVE_POLICY_ID"):
        Settings(app_env="production", live_policy_id="RT3-C2", jwt_secret="x" * 64)


def test_default_live_policy_is_unchanged(monkeypatch):
    monkeypatch.delenv("LIVE_POLICY_ID", raising=False)
    get_settings.cache_clear()
    try:
        assert get_settings().live_policy_id == ""
        assert runtime.live_policy(runtime.primary_station_config())[0] == get_settings().live_strategy
    finally:
        get_settings.cache_clear()


def test_m3a_rcl_is_m3a_with_reclaim_and_no_deadline_path(packs):  # noqa: F811
    assert "M3a-RCL" in packs("operational_v2")
    spec = registry.policy_spec("M3a-RCL")
    assert spec.components == ("llf", "ac_rolling_lp", "rolling_lp", "reclaim_share") and spec.dispatch_ac == "fifo"
    assert registry.POLICIES["M3a"][:3] == spec.components[:3]  # same dispatch / optimizers as M3a
    assert "M3a-RCL" not in registry.DEADLINE_POLICIES  # measured in AB-1 without the deadline path
    assert packs("operational_v2").count("M3a-RCL") == 1  # idempotent


def test_m3a_rcl_runs_in_battle_behind_the_guard(packs):  # noqa: F811
    pytest.importorskip("ev2gym")
    from src.services import catalog, simulation_service

    packs("operational_v2")
    result = simulation_service.run_scenario(catalog.load_scenario("hybrid_evening"), "M3a-RCL")
    assert result.policy_id == "M3a-RCL"
    assert result.kpis.power_limit_violations == 0 and result.kpis.delivered_energy_kwh > 0


def test_coalesced_events_each_reach_the_negotiation_hook(packs):  # noqa: F811
    """QA-R1-04: before PR-L1 a waiter covered by the leader's replan returned early and skipped the hook."""
    pytest.importorskip("ev2gym")
    from tests.test_services.test_r1_deadline_fallback import _runtime

    packs("realtime_v3")
    rt = _runtime("RT3-C2")
    assert rt.scheduler.coalesces_replans() is True
    hooked = []
    rt.negotiation_hook = lambda _rt, event: hooked.append(event.event_id)

    async def burst():
        events = [StationEvent(type=EventType.TICK, occurred_at=rt.clock()) for _ in range(4)]
        await asyncio.gather(*(control_loop.on_event(e, rt) for e in events))
        return events

    events = asyncio.run(burst())
    assert "coalesced" in [row.get("outcome") for row in rt.recorder.decision_latency]
    assert sorted(hooked) == sorted(e.event_id for e in events)  # every event, once


def test_coalesced_hard_limit_event_does_not_trigger_negotiation(packs, monkeypatch):  # noqa: F811
    """QA-L1-01: a HARD_LIMIT event COVERED by a leader's replan reaches the hook path but never fires negotiation."""
    pytest.importorskip("ev2gym")
    from tests.test_services.test_r1_deadline_fallback import _runtime

    packs("realtime_v3")
    rt = _runtime("RT3-C2")
    monkeypatch.setattr(rt, "has_pending_safety", lambda: False)  # isolate the event-type exclusion
    hooked = []
    rt.negotiation_hook = lambda _rt, event: hooked.append(event.type)
    events = [StationEvent(type=EventType.TICK, occurred_at=rt.clock()) for _ in range(2)]
    hard = StationEvent(type=EventType.TICK, occurred_at=rt.clock()).model_copy(
        update={"type": EventType.HARD_LIMIT_VIOLATED}
    )

    async def burst():
        await asyncio.gather(*(control_loop.on_event(e, rt) for e in (*events, hard)))

    asyncio.run(burst())
    rows = {row["event_id"]: row.get("outcome") for row in rt.recorder.decision_latency}
    assert rows[hard.event_id] == "coalesced"  # the HARD_LIMIT event was covered by the second leader
    assert EventType.HARD_LIMIT_VIOLATED not in hooked and hooked.count(EventType.TICK) == 2


def test_live_policy_id_allowlist_and_frozen_production_strategy():
    """QA-L1-06 / QA-L1-04: only AB-3-evaluated R&D policies can be LIVE (env B); production runs a frozen policy."""
    assert Settings(live_policy_id="RT3-C2").live_policy_id == "RT3-C2"
    for battle_only in ("LAB2-BBF", "OV2-ACLA", "RT3-FAST"):
        with pytest.raises(ValueError, match="LIVE_POLICY_ID"):
            Settings(live_policy_id=battle_only)
    with pytest.raises(ValueError, match="LIVE_STRATEGY"):
        Settings(app_env="production", live_strategy="RT3-C2", jwt_secret="x" * 64)
