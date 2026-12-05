"""LAB2-BBF fork / quote isolation (ported from tests/test_optimizer/test_bbf.py @ f6c109d, PR-O4; QA-O4-03).

The stateful BBF dispatch must be isolated by StationKernel.fork, carry no instance wrappers into forks, and a quote
(admission what-if) must never mutate the live station.
"""

import pytest

from src.optimizer import registry
from src.optimizer.dispatch.bbf import BBFDispatch


@pytest.fixture
def bbf_registered():
    from src.optimizer.bbf import register_bbf_policies, unregister_bbf_policies
    from src.optimizer.operational_v2 import register_operational_v2_policies, unregister_operational_v2_policies
    from src.optimizer.realtime_v3 import register_realtime_v3_policies, unregister_realtime_v3_policies

    before = set(registry.POLICIES)
    register_operational_v2_policies()
    register_realtime_v3_policies()
    register_bbf_policies()
    yield
    unregister_bbf_policies()
    if "RT3-C2" not in before:
        unregister_realtime_v3_policies()
    if "OV2-ACLA" not in before:
        unregister_operational_v2_policies()


def test_fork_copies_bbf_dispatch(bbf_registered):
    """The stateful BBF dispatch is isolated by StationKernel.fork (public HybridStation.fork API)."""
    import asyncio

    pytest.importorskip("ev2gym")
    rt = asyncio.run(_bbf_live_runtime())
    live = rt.simulator.kernel.algorithms.dispatch["AC"]
    twin = rt.simulator.fork().kernel.algorithms.dispatch["AC"]
    assert isinstance(twin, BBFDispatch)
    assert twin is not live and twin._tm is not live._tm and twin.last_stats is not live.last_stats


# ---- D-QA-02 / clean quote (QA PROMOTION_RECOMMENDATION condition 2 + 3) -------------------------------------------
def _instance_callables(obj):
    """Callables stored on the INSTANCE (not the class): what `copy.copy` in fork() would carry over to the fork."""
    return sorted(k for k, v in vars(obj).items() if callable(v) and not isinstance(v, type) and hasattr(v, "__code__")
                  or hasattr(v, "__self__") and not isinstance(v, type))  # fmt: skip


async def _bbf_live_runtime():
    from datetime import datetime

    from src.models.events import EventType, StationEvent
    from src.services import catalog, control_loop
    from src.services.runtime import build_sim_runtime, visit_of
    from tests.factories import VN, booking

    config, tariff = catalog.load_station_config(), catalog.load_tariff()
    scenario = catalog.load_scenario("hybrid_evening")
    start = datetime.combine(datetime(2026, 11, 23).date(), scenario.start_time, tzinfo=VN)
    rt = build_sim_runtime(scenario, "LAB2-BBF", config, tariff, start)
    for b in (
        booking("ac-a", zone="AC", kwh=20, hours=8, now=rt.clock()),
        booking("ac-b", zone="AC", kwh=15, hours=6, now=rt.clock()),
        booking("ac-c", zone="AC", kwh=25, hours=9, now=rt.clock()),
        booking("dc-a", zone="DC", kwh=30, hours=2, now=rt.clock()),
    ):
        rt.store.save_booking(b)
        rt.simulator.upsert_vehicle(visit_of(b, rt.clock()))
    for _ in range(3):
        await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)
        rt.simulator.step(1)
    return rt


def _live_fingerprint(rt):
    k = rt.simulator.kernel
    return (k.state_version, k.now, tuple(sorted(b.booking_id for b in rt.store.active_bookings())),
            tuple(sorted((v, round(x, 9)) for v, x in k.setpoints.items())))  # fmt: skip


def test_bbf_runtime_has_no_instance_wrappers(bbf_registered):
    """D-QA-02: the integrated runtime installs no instance-level callables on station / kernel / dispatch objects
    (fork() starts with copy.copy, so such a wrapper would point back to the LIVE object inside a quote)."""
    import asyncio

    pytest.importorskip("ev2gym")
    rt = asyncio.run(_bbf_live_runtime())
    sim, kernel = rt.simulator, rt.simulator.kernel
    assert isinstance(kernel.algorithms.dispatch["AC"], BBFDispatch)
    # only product DI hook: kernel.emit, which StationKernel.fork(emit=...) rebinds explicitly (kernel.py fork)
    allowed = {id(kernel): ["emit"]}
    for obj in (sim, kernel, *kernel.algorithms.dispatch.values()):
        assert _instance_callables(obj) == allowed.get(id(obj), []), type(obj).__name__
    fork = sim.fork()
    assert fork.kernel.emit.__self__ is fork and fork.kernel.emit.__self__ is not sim


def test_instance_wrapper_would_leak_into_fork_canary(bbf_registered):
    """Canary for the D-QA-02 hazard: proves the scan above detects what QA found (a probe-style instance wrapper is
    copied into the fork and calls the live object). If fork() is ever changed to drop instance callables, update."""
    import asyncio

    pytest.importorskip("ev2gym")
    rt = asyncio.run(_bbf_live_runtime())
    live = rt.simulator
    live.apply_commands = live.apply_commands  # bound method of LIVE stored on the instance (research probe shape)
    try:
        assert "apply_commands" in _instance_callables(live)
        fork = live.fork()
        assert fork.apply_commands.__self__ is live  # the hazard: fork would actuate the live station
    finally:
        del live.apply_commands


def test_bbf_quote_never_mutates_live(bbf_registered):
    """Clean quote: AC and DC what-ifs on a LAB2-BBF live runtime leave the live kernel / store unchanged."""
    import asyncio

    pytest.importorskip("ev2gym")
    from src.services import admission
    from tests.factories import booking

    rt = asyncio.run(_bbf_live_runtime())
    before = _live_fingerprint(rt)
    for i, (zone, kwh, hours) in enumerate((("AC", 18, 7), ("DC", 25, 2), ("AC", 10, 4))):
        result = asyncio.run(admission.evaluate(rt, booking(f"q{i}", zone=zone, kwh=kwh, hours=hours, now=rt.clock())))
        assert result.decisions >= 1
        assert _live_fingerprint(rt) == before
