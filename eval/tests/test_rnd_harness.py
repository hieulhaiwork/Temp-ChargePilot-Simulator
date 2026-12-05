"""Unit tests for the pure parts of the Showcase R&D measurement harness (eval/rnd, contract SRC-1.0)."""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from eval.rnd import t1_optimizer_bench as t1
from eval.rnd import t1_summarize as summ

T0 = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def _outcome(bid, arr, plug, deadline, req, delivered, feasible=True):
    return SimpleNamespace(
        booking_id=bid,
        arrival_time=T0 + timedelta(minutes=arr),
        plug_in_time=None if plug is None else T0 + timedelta(minutes=plug),
        deadline=T0 + timedelta(minutes=deadline),
        requested_kwh=req,
        delivered_kwh_by_deadline=delivered,
        feasible=feasible,
    )


def _result():
    kpis = SimpleNamespace(
        on_time_rate=0.5,
        delivered_energy_kwh=30.0,
        unmet_energy_kwh=10.0,
        wait_mean_minutes=5.0,
        energy_cost_vnd=90000.0,
        service_rate=1.0,
        peak_load_kw=22.0,
        replan_p95_seconds=0.02,
        blocked_commands=0,
    )
    violations = SimpleNamespace(
        applied_constraint_violation_count=0, rejected_allocation_count=0, sampled_power_over_limit_minutes=0
    )
    return SimpleNamespace(kpis=kpis, violations=violations)


def test_contract_file_is_the_locked_version():
    path = Path(__file__).resolve().parents[1] / "rnd" / "CONTRACT_SRC-1.0.md"
    content = path.read_bytes().replace(b"\r\n", b"\n")  # independent of checkout line endings
    digest = hashlib.sha256(content).hexdigest()
    assert digest == "b7d77dde5f88d205a4f30831e101ce4e64ea12dbca733a722e7587915909b6e0"


def test_percentile_interpolates_and_handles_empty():
    assert t1.pct([], 0.5) is None
    assert t1.pct([1, 2, 3, 4], 0.5) == 2.5
    assert t1.pct([10], 0.99) == 10


def test_metrics_waits_overtaking_zero_energy_and_on_time():
    workload = [SimpleNamespace(booking_id=b, request=SimpleNamespace(zone="AC")) for b in ("a", "b", "c")]
    outcomes = [
        _outcome("a", 0, 30, 300, 10.0, 10.0),  # on time, plugged after b ⇒ overtaken once
        _outcome("b", 10, 10, 300, 10.0, 9.97),  # within 0.05 kWh tolerance ⇒ on time
        _outcome("c", 20, None, 120, 10.0, 0.0),  # never plugged ⇒ censored wait, zero energy, overtakes no one
    ]
    coll = t1.Collector()
    coll.first_power = {"a": T0 + timedelta(minutes=31), "b": T0 + timedelta(minutes=12)}
    coll.util = [0.5, 1.0]
    m = t1.metrics(
        _result(), outcomes, workload, coll, [0.01, 0.02, 0.03], [False, True, False], T0 + timedelta(hours=24)
    )
    assert m["on_time_count"] == 2
    assert m["zero_energy_rate"] == 1 / 3
    assert m["wait_censored"] == 1
    assert m["wait_max_min"] == 100  # c: min(deadline, horizon) - arrival
    assert m["overtaking_pairs"] == 1  # only (a, b): b arrived later but plugged first; unplugged c overtakes no one
    assert m["ttfp_censored"] == 1
    assert m["fallback_frequency"] == 1 / 3
    assert m["decision_ms_max"] == 30
    assert m["grid_utilization"] == 0.75


def test_paired_ci_is_symmetric_and_none_for_single_sample():
    assert summ.ci([1.0]) is None
    lo, hi = summ.ci([1.0, 2.0, 3.0])
    assert lo < 2.0 < hi and abs((lo + hi) / 2 - 2.0) < 1e-9


def test_gate_compare_checks_fallback_and_reports_one_sided_and_missing_rows():
    from eval.rnd import gate_compare as gc

    ref = [{"scenario": "S1", "seed": 1, "policy": "B0", "decisions": 10, "fallback_decisions": 0, "wall_s": 1.0}]
    same = [{**ref[0], "wall_s": 9.0}]
    assert gc.compare(ref, same)["identical"] == 1

    regressed = [{**ref[0], "fallback_decisions": 2}]
    res = gc.compare(ref, regressed)
    assert res["identical"] == 0 and res["differences"][0][1] == {"fallback_decisions": (0, 2)}

    extra = [{**ref[0], "physical_workload_sha256": "x"}, {**ref[0], "seed": 2}]
    res = gc.compare(ref, extra)
    assert res["one_sided_fields"] == {"physical_workload_sha256": "candidate_only"}
    assert res["missing_reference"] == [("S1", 2, "B0")]
    assert gc.compare(ref + ref, same)["duplicate_keys"] == [("reference", "S1", 1, "B0")]
    assert gc.main([]) == 2
