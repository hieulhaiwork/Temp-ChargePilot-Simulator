"""LAB2-BBF algorithm proof properties (ported from tests/test_optimizer/test_bbf.py @ f6c109d, PR-O2).

Policy-pack registration, fork isolation and production-refusal tests of the same source file move with the pack (PR-O4).
Original docstring: LAB2-BBF controlled integration (ADR-023): proof properties, frozen-path invariants, registration, fork isolation.

The research proof tests (CYCLE3/test_cycle2_bbf.py) are re-expressed against the integrated code with an INDEPENDENT
brute-force exact-tail oracle written here (no research code imported). Research-only stop rules (fedf / incumbent,
max_evals) are not ported, so their tests have no counterpart; `test_only_frozen_stop_rule_exists` guards that.
"""

import random
from dataclasses import fields
from types import MappingProxyType

import pytest

from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.dispatch import DispatchObservation
from src.models.scheduling.observations import VehicleObservation
from src.models.simulation_core import Vehicle
from src.optimizer.dispatch.bbf import BBFDispatch
from src.optimizer.dispatch.interval_tail import opt_idle

N = 300


def rand_obs(rng):
    """Same random instance family as research CYCLE2/c1_pruning_safety.obs (re-written)."""
    now = 600
    n_wait = rng.choice([1, 2, 3, 5, 8, 12, 20, 30, 60])
    n_empty = rng.randint(1, 3)
    busy = rng.randint(0, 3)
    ports = [f"AC-{k + 1:02d}/P1" for k in range(n_empty + busy)]
    rows, wait = {}, []
    for k in range(busy):
        v = Vehicle(f"b{k}", "AC", now - 50, now + rng.randint(1, 600), 60.13, 0.5, 0.9, 11.0, "X")
        rows[v.id] = VehicleObservation(v, rng.choice(["CHARGING", "FINISHED"]), 0.6, ports[k], now - 50, None)
    for i in range(n_wait):
        a = now - rng.randint(0, 300)
        v = Vehicle(
            f"w{i:03d}",
            "AC",
            a,
            a + rng.randint(60, 800),
            rng.choice([18.64, 60.13, 123.0]),
            rng.uniform(0.15, 0.7),
            rng.choice([0.8, 0.9, 1.0]),
            11.0,
            "X",
        )
        rows[v.id] = VehicleObservation(v, "QUEUED", v.initial_soc, None, None, None)
        wait.append(v.id)
    return DispatchObservation(
        now,
        "AC",
        tuple(ports[busy:]),
        tuple(wait),
        MappingProxyType(rows),
        MappingProxyType({p: 11.0 for p in ports}),
        0.98,
    )


def _ctx(o):
    d = BBFDispatch()
    now = o.minute
    lst = {v: d._latest_start(o, v, 11.0) for v in o.waiting}
    dep = {v: o.vehicles[v].vehicle.departure for v in o.waiting}
    arr = {v: o.vehicles[v].vehicle.arrival for v in o.waiting}
    busy = [r.vehicle.departure for r in o.vehicles.values() if r.state in ("CHARGING", "FINISHED")]
    return now, lst, dep, arr, busy


def brute_exact_tail(o):
    """Exhaustive exact-tail: port by port, the waiting vehicle maximising (value, -dep, -arr, id)."""
    now, lst, dep, arr, busy = _ctx(o)
    pool = list(o.waiting)
    plan = {}
    empty = list(o.empty_ports)
    for k, port in enumerate(empty):
        if not pool:
            break
        others = [now] * (len(empty) - k - 1)
        best = max(
            pool,
            key=lambda c: (
                (1 if now <= lst[c] else 0)
                + opt_idle([(now, lst[v], dep[v]) for v in pool if v != c], busy + [dep[c]] + others),
                -dep[c],
                -arr[c],
                c,
            ),
        )
        plan[port] = best
        pool.remove(best)
        busy.append(dep[best])
    return plan


def test_theorem_upper_bound_attained():
    rng = random.Random(101)
    for _ in range(N):
        o = rand_obs(rng)
        now, lst, dep, _, busy = _ctx(o)
        others = [now] * (len(o.empty_ports) - 1)
        ub = opt_idle([(now, lst[v], dep[v]) for v in o.waiting], busy + [now] + others)
        vals = [
            (1 if now <= lst[c] else 0)
            + opt_idle([(now, lst[x], dep[x]) for x in o.waiting if x != c], busy + [dep[c]] + others)
            for c in o.waiting
        ]
        assert max(vals) == ub and all(v <= ub for v in vals)


def test_bbf_equals_bruteforce_exact_tail():
    rng = random.Random(103)
    for _ in range(N):
        o = rand_obs(rng)
        assert BBFDispatch(time_cap_s=1e9)(o) == brute_exact_tail(o)


def test_tie_breaking_arrival_then_larger_id():
    now = 600
    rows, wait = {}, []
    for vid, arr in (("w_a", 400), ("w_b", 400), ("w_c", 450)):
        v = Vehicle(vid, "AC", arr, 900, 60.13, 0.5, 0.6, 11.0, "X")
        rows[vid] = VehicleObservation(v, "QUEUED", 0.5, None, None, None)
        wait.append(vid)
    o = DispatchObservation(
        now, "AC", ("AC-01/P1",), tuple(wait), MappingProxyType(rows), MappingProxyType({"AC-01/P1": 11.0}), 0.98
    )
    assert BBFDispatch(time_cap_s=1e9)(o)["AC-01/P1"] == "w_b"


def test_plan_is_valid_assignment():
    rng = random.Random(106)
    for _ in range(N):
        o = rand_obs(rng)
        p = BBFDispatch(time_cap_s=1e9)(o)
        assert set(p) <= set(o.empty_ports) and set(p.values()) <= set(o.waiting)
        assert len(set(p.values())) == len(p) == min(len(o.empty_ports), len(o.waiting))


def test_frozen_parameters_and_only_frozen_stop_rule_exists():
    d = BBFDispatch()
    assert (d.time_cap_s, d.deadline_share, d.kpi_tol_kwh, d.version) == (0.2, 0.25, 0.0, "lab2-0.2")
    names = {f.name for f in fields(BBFDispatch)}
    assert not names & {"stop_rule", "max_evals", "order", "full", "mode", "tie_energy"}  # research hooks not ported


def test_early_stop_keeps_best_evaluated_head_and_fills_rest_by_fedf(monkeypatch):
    """Frozen stop rule "current": budget exhausted after the first evaluation ⇒ first port keeps the best evaluated
    head (the first candidate in tie order), the other ports take the FEDF order. Reported in last_stats (D-15)."""
    rng = random.Random(7)
    seen = 0
    for _ in range(1500):
        o = rand_obs(rng)
        if len(o.empty_ports) < 2 or len(o.waiting) < 3:
            continue
        d = BBFDispatch(time_cap_s=-1.0)  # any elapsed time exceeds the budget once a head exists
        plan = d(o)
        # expected under the frozen rule: per port evaluate the first candidate of the tie order; if it is proved
        # optimal (value == ub) take it and continue, otherwise stop: keep it, remaining ports by FEDF order.
        now, lst, dep, arr, busy = _ctx(o)
        pool = sorted(o.waiting, key=lambda v: (0 if now <= lst[v] else 1, dep[v], arr[v], v))
        empty = list(o.empty_ports)
        expect, stopped = {}, False
        for k, port in enumerate(empty):
            if not pool:
                break
            others = [now] * (len(empty) - k - 1)
            ub = opt_idle([(now, lst[v], dep[v]) for v in pool], busy + [now] + others)
            head = sorted(sorted(pool, reverse=True), key=lambda v: (dep[v], arr[v]))[0]
            value = (1 if now <= lst[head] else 0) + opt_idle(
                [(now, lst[v], dep[v]) for v in pool if v != head], busy + [dep[head]] + others
            )
            expect[port] = head
            pool.remove(head)
            busy.append(dep[head])
            if value != ub and len(pool) + 1 > 1:
                stopped = True
                for port2, v in zip(empty[k + 1 :], pool):
                    expect[port2] = v
                break
        assert plan == expect
        assert d.last_stats["stopped_early"] == int(stopped)
        seen += stopped
    assert seen >= 5  # unproved first candidates are rare in this family; plan equality is checked on every instance


def test_completed_search_reports_no_stop():
    o = rand_obs(random.Random(3))
    d = BBFDispatch(time_cap_s=1e9)
    d(o)
    assert d.last_stats["stopped_early"] == 0 and d.last_stats["candidates_evaluated"] >= 1


def test_compute_scale_scales_time_cap_only():
    d = BBFDispatch()
    assert d._budget_s() == pytest.approx(0.2)
    with decision_deadline.scaled_compute(10.0):
        assert d._budget_s() == pytest.approx(2.0)
    live = decision_deadline.DecisionDeadline(decision_deadline.clock(), 1.0, 0.15)
    with decision_deadline.activate(live):
        assert d._budget_s() <= 0.25 * 0.85 + 1e-9  # deadline share of the remaining budget still binds


def test_no_module_level_mutable_state():
    import src.optimizer.dispatch.bbf as mod

    mutable = [k for k, v in vars(mod).items() if not k.startswith("__") and isinstance(v, (dict, list, set))]
    assert mutable == []  # research STATS accumulator removed (D-QA-02 / R6)
