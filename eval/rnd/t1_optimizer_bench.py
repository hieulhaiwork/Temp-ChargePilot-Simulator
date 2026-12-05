# Provenance: SHOWCASE_RND_INTEGRATION Foundation harness (contract SRC-1.0, eval/rnd/CONTRACT_SRC-1.0.md).
"""T1 optimizer benchmark harness — contract SRC-1.0 (09_BASELINE_METRIC_CONTRACT.md).

Runs `simulation_service.run_scenario` (the Battle code path) inside a really claimed application lifespan, against a
disposable schema in the environment's own `chargepilot_test` PostgreSQL database. Measurement-only instrumentation:
wraps `build_sim_runtime` / `scheduler.plan` in this process to read latency + fallback diagnostics. No application file is
modified. Usage:
  python t1_optimizer_bench.py --root <worktree> --port <pg port> --pw-file <file> --out <jsonl> --label A [--policies B0,M3a]
"""

import argparse
import asyncio
import json
import math
import os
import platform
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PLAN = [  # (scenario key, base battle scenario id, n_vehicles override, seeds) — contract §3, fixed
    ("S1_evening16", "hybrid_evening", None, [42, *range(101, 111)]),
    ("S2_powerdrop16", "hybrid_power_drop", None, [42, *range(101, 111)]),
    ("S3_contention36", "hybrid_evening", 36, list(range(101, 111))),
    ("S4_contention60", "hybrid_evening", 60, list(range(101, 106))),
]
HOLDOUT = [  # contract §3 H — only with --holdout
    ("H_evening16", "hybrid_evening", None, list(range(201, 211))),
    ("H_powerdrop16", "hybrid_power_drop", None, list(range(201, 211))),
    ("H_contention36", "hybrid_evening", 36, list(range(201, 211))),
    ("H_contention60", "hybrid_evening", 60, list(range(201, 211))),
]
ON_TIME_TOL = 0.05
ZERO_TOL = 0.01


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


class Collector:
    def __init__(self):
        self.first_power = {}
        self.util = []
        self.result = None
        self.outcomes = None

    def on_frame(self, frame):
        st = frame.station
        total = sum(c.power_kw for c in st.connectors)
        plugged = [c for c in st.connectors if c.booking_id]
        for c in st.connectors:
            if c.booking_id and c.power_kw > 1e-9 and c.booking_id not in self.first_power:
                self.first_power[c.booking_id] = st.timestamp
        if plugged and st.available_power_kw > 0:
            self.util.append(total / st.available_power_kw)

    def on_complete(self, result, outcomes):
        self.result, self.outcomes = result, outcomes


def metrics(result, outcomes, workload, coll, latencies, fallbacks, horizon_end):
    zone = {b.booking_id: b.request.zone for b in workload}
    feas = [o for o in outcomes if o.feasible]
    minutes = lambda a, b: (b - a).total_seconds() / 60  # noqa: E731
    waits, censored_wait, ttfp, censored_ttfp = [], 0, [], 0
    for o in outcomes:
        if o.plug_in_time is not None:
            waits.append(minutes(o.arrival_time, o.plug_in_time))
        else:
            censored_wait += 1
            waits.append(minutes(o.arrival_time, min(o.deadline, horizon_end)))
        fp = coll.first_power.get(o.booking_id)
        if fp is not None:
            ttfp.append(minutes(o.arrival_time, fp))
        else:
            censored_ttfp += 1
            ttfp.append(minutes(o.arrival_time, min(o.deadline, horizon_end)))
    overtaking = 0
    inf = float("inf")
    for z in ("AC", "DC"):
        zs = [o for o in outcomes if zone.get(o.booking_id) == z]
        for i in zs:
            for j in zs:
                if i.arrival_time < j.arrival_time:
                    pi = i.plug_in_time.timestamp() if i.plug_in_time else inf
                    pj = j.plug_in_time.timestamp() if j.plug_in_time else inf
                    if pj < pi:
                        overtaking += 1
    ful = [min(o.delivered_kwh_by_deadline / o.requested_kwh, 1.0) if o.requested_kwh > 0 else 1.0 for o in feas]
    jain = (sum(ful) ** 2 / (len(ful) * sum(x * x for x in ful))) if ful and any(ful) else None
    k = result.kpis
    v = result.violations
    lat_ms = [x * 1000 for x in latencies]
    return {
        "arrived": len(outcomes),
        "feasible": len(feas),
        "on_time_rate": k.on_time_rate,
        "on_time_count": sum(1 for o in feas if o.requested_kwh - o.delivered_kwh_by_deadline <= ON_TIME_TOL),
        "on_time_count_tol1kwh": sum(1 for o in feas if o.requested_kwh - o.delivered_kwh_by_deadline <= 1.0),
        "energy_delivered_kwh": k.delivered_energy_kwh,
        "energy_shortfall_kwh": k.unmet_energy_kwh,
        "zero_energy_rate": (sum(1 for o in outcomes if o.delivered_kwh_by_deadline < ZERO_TOL) / len(outcomes))
        if outcomes
        else None,
        "wait_mean_min": statistics.fmean(waits) if waits else None,
        "wait_max_min": max(waits) if waits else None,
        "wait_censored": censored_wait,
        "kpi_wait_mean_min": k.wait_mean_minutes,
        "ttfp_mean_min": statistics.fmean(ttfp) if ttfp else None,
        "ttfp_p90_min": pct(ttfp, 0.9),
        "ttfp_censored": censored_ttfp,
        "overtaking_pairs": overtaking,
        "fairness_jain": jain,
        "fulfilment_p10": pct(ful, 0.1),
        "grid_utilization": statistics.fmean(coll.util) if coll.util else None,
        "energy_cost_vnd": k.energy_cost_vnd,
        "vnd_per_kwh": (k.energy_cost_vnd / k.delivered_energy_kwh) if k.delivered_energy_kwh else None,
        "service_rate": k.service_rate,
        "peak_load_kw": k.peak_load_kw,
        "decisions": len(lat_ms),
        "decision_ms_p50": pct(lat_ms, 0.5),
        "decision_ms_p95": pct(lat_ms, 0.95),
        "decision_ms_p99": pct(lat_ms, 0.99),
        "decision_ms_max": max(lat_ms) if lat_ms else None,
        "kpi_replan_p95_s": k.replan_p95_seconds,
        "hard_violations": v.applied_constraint_violation_count + v.rejected_allocation_count,
        "applied_constraint_violation_count": v.applied_constraint_violation_count,
        "rejected_allocation_count": v.rejected_allocation_count,
        "sampled_power_over_limit_minutes": v.sampled_power_over_limit_minutes,
        "blocked_commands": k.blocked_commands,
        "fallback_decisions": sum(1 for f in fallbacks if f),
        "fallback_frequency": (sum(1 for f in fallbacks if f) / len(fallbacks)) if fallbacks else None,
    }


def run_one(key, base_id, n_vehicles, seed, policy):
    from src.models.simulation import ScenarioPurpose
    from src.services import catalog, runtime, simulation_service

    profile = runtime.primary_station_profile_id()
    config = runtime.primary_station_config()
    scenario = catalog.load_scenario(base_id, profile, ScenarioPurpose.BATTLE)
    update = {"seed": seed}
    if n_vehicles is not None:
        update["n_vehicles"] = n_vehicles
    scenario = scenario.model_copy(update=update)
    catalog.validate_scenario(scenario, config)
    tariff = catalog.load_tariff().model_copy(deep=True)
    start = datetime.combine(
        getattr(tariff, "reference_date", None) or simulation_service.SIM_DATE,
        scenario.start_time,
        tzinfo=ZoneInfo(config.timezone),
    )
    workload = tuple(simulation_service.generate_bookings(scenario, config, start))
    captured = {"lat": None, "fb": []}
    original = simulation_service.build_sim_runtime

    def wrapped(*args, **kwargs):
        rt = original(*args, **kwargs)
        captured["rt"] = rt
        sched = rt.scheduler
        inner = sched.plan

        def plan(ctx):
            out = inner(ctx)
            diag = getattr(sched, "last_diagnostics", {}) or {}
            fb = any(isinstance(d, dict) and d.get("fallback_reason") for d in diag.values())
            dl = diag.get("deadline") if isinstance(diag.get("deadline"), dict) else None
            captured["fb"].append(bool(fb or (dl and dl.get("fallback"))))
            return out

        sched.plan = plan
        return rt

    simulation_service.build_sim_runtime = wrapped
    coll = Collector()
    t0 = time.perf_counter()
    try:
        result = simulation_service.run_scenario(
            scenario,
            policy,
            strict_incidents=True,
            trace_observer=coll,
            station_config=config.model_copy(deep=True),
            workload=tuple(b.model_copy(deep=True) for b in workload),
            station_profile_id=profile,
            scenario_purpose=ScenarioPurpose.BATTLE,
            tariff=tariff,
        )
    finally:
        simulation_service.build_sim_runtime = original
    wall = time.perf_counter() - t0
    rt = captured["rt"]
    from datetime import timedelta

    horizon_end = start + timedelta(hours=scenario.duration_hours)
    m = metrics(
        result, coll.outcomes, workload, coll, list(rt.recorder.replan_durations_s), captured["fb"], horizon_end
    )
    exp = result.experiment
    return {
        "scenario": key,
        "base_scenario": base_id,
        "n_vehicles": scenario.n_vehicles,
        "seed": seed,
        "policy": result.policy_id,
        "policy_version": result.policy_version,
        "workload_sha256": result.inputs.workload_sha256 if result.inputs else None,
        "scenario_sha256": result.inputs.scenario_sha256 if result.inputs else None,
        # workload_sha256 embeds run-specific identity (claimed catalog run); physical hash is the run-independent one
        "physical_workload_sha256": result.inputs.physical_workload_sha256 if result.inputs else None,
        "catalog_run_id": result.inputs.catalog_run_id if result.inputs else None,
        "station_config_sha256": getattr(exp, "station_config_sha256", None),
        "tariff_sha256": getattr(exp, "tariff_sha256", None),
        "experiment_fingerprint": getattr(exp, "fingerprint", None),
        "incidents": result.incidents.model_dump() if result.incidents else None,
        "wall_s": wall,
        **m,
    }


async def main_async(args):
    root = Path(args.root).resolve()
    sys.path.insert(0, str(root))
    os.chdir(root)
    pw = Path(args.pw_file).read_text().strip()
    test_url = f"postgresql+psycopg://chargepilot_test:{pw}@127.0.0.1:{args.port}/chargepilot_test"
    for name in [k for k in os.environ if k.startswith(("OPENAI", "LANGCHAIN", "LANGSMITH", "GOOGLE", "DATABASE"))]:
        os.environ.pop(name)
    os.environ.update(TEST_DATABASE_URL=test_url, APP_ENV="test", PYTHONIOENCODING="utf-8")
    from alembic import command

    from scripts.checkpoint_test_env import checkpoint_environment, seed_catalogs
    from scripts.pg_test_schema import alembic_config, isolated_schema

    policies = args.policies.split(",")
    plan = HOLDOUT if args.holdout else PLAN
    if args.only:
        plan = [p for p in plan if p[0] in args.only.split(",")]
    if args.seeds:
        keep = {int(x) for x in args.seeds.split(",")}
        plan = [(k, b, n, [s for s in ss if s in keep]) for k, b, n, ss in plan]
    out = Path(args.out)
    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done.add((r["scenario"], r["seed"], r["policy"]))
    with isolated_schema() as url:
        env = checkpoint_environment(test_url, url, resident=False)
        os.environ.update(env, SIM_TIME_SCALE="1")
        command.upgrade(alembic_config(url), "head")
        seed_catalogs(url)
        from src.config import get_settings

        get_settings.cache_clear()
        from src.main import app

        async with app.router.lifespan_context(app):
            authority = app.state.run_authority
            with authority.bind():
                for key, base, n, seeds in plan:
                    for seed in seeds:
                        for policy in policies:
                            if (key, seed, policy) in done:
                                continue
                            row = await asyncio.to_thread(run_one, key, base, n, seed, policy)
                            row.update(label=args.label, measured_at=datetime.now().isoformat(timespec="seconds"))
                            with out.open("a", encoding="utf-8") as fh:
                                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                            print(
                                f"{key} seed={seed} {policy} on_time={row['on_time_count']}/{row['feasible']} "
                                f"viol={row['hard_violations']} p99={row['decision_ms_p99']:.1f}ms wall={row['wall_s']:.1f}s",
                                flush=True,
                            )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--port", required=True)
    ap.add_argument("--pw-file", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--policies", default="B0,M2b,M3a,M3b")
    ap.add_argument("--only", default="")
    ap.add_argument("--holdout", action="store_true")
    ap.add_argument("--seeds", default="", help="reproduction only: restrict seeds (comma list)")
    args = ap.parse_args()
    print(json.dumps({"python": sys.version, "platform": platform.platform(), "cpu": os.cpu_count()}), flush=True)
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
