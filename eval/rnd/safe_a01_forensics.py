# Provenance: SHOWCASE_RND_INTEGRATION Foundation harness (contract SRC-1.0, eval/rnd/CONTRACT_SRC-1.0.md).
"""SAFE-A-01 forensic reproduction (observation only; no application file modified).

Re-runs contract SRC-1.0 run S4_contention60 / seed 102 / M2b on the frozen baseline and records, around the violation:
station snapshots per minute, scheduler output + diagnostics per decision, commands submitted to the Guard dispatcher and the
returned decision-log entries (Guard verdicts), the exact inputs of the kernel post-apply Physical Guard check that raised
(candidates, actual kW, hard kW, effective limits), and the fail-safe safety delivery (commands/entries).
"""

import argparse
import asyncio
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WINDOW = (515, 545)


def dump(obj):
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if hasattr(obj, "__dataclass_fields__"):
        return {k: dump(getattr(obj, k)) for k in obj.__dataclass_fields__}
    if isinstance(obj, dict):
        return {str(k): dump(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [dump(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    try:
        return {k: dump(v) for k, v in vars(obj).items() if not k.startswith("_")}
    except TypeError:
        return repr(obj)


def run(record):
    from src.guard import dispatcher
    from src.models.simulation import ScenarioPurpose
    from src.services import catalog, control_loop, runtime, simulation_service
    from src.simulator.core import kernel as kmod

    profile = runtime.primary_station_profile_id()
    config = runtime.primary_station_config()
    scenario = catalog.load_scenario("hybrid_evening", profile, ScenarioPurpose.BATTLE).model_copy(
        update={"seed": 102, "n_vehicles": 60}
    )
    tariff = catalog.load_tariff().model_copy(deep=True)
    start = datetime.combine(
        getattr(tariff, "reference_date", None) or simulation_service.SIM_DATE,
        scenario.start_time,
        tzinfo=ZoneInfo(config.timezone),
    )
    workload = tuple(simulation_service.generate_bookings(scenario, config, start))
    st = {"rt": None}

    def minute_now():
        rt = st["rt"]
        return None if rt is None else rt.simulator.minute

    def in_window():
        m = minute_now()
        return m is not None and WINDOW[0] <= m <= WINDOW[1]

    orig_build = simulation_service.build_sim_runtime

    def build(*a, **k):
        rt = orig_build(*a, **k)
        st["rt"] = rt
        sched = rt.scheduler
        inner = sched.plan

        def plan(ctx):
            out = inner(ctx)
            if in_window():
                record["decisions"].append(
                    {
                        "minute": minute_now(),
                        "plan": dump(out),
                        "diagnostics": dump(getattr(sched, "last_diagnostics", {})),
                        "terminal_setpoints": dump(getattr(sched, "last_terminal_setpoints", None)),
                        "planning_context_limits": dump(getattr(ctx.state, "available_power_kw", None)),
                    }
                )
            return out

        sched.plan = plan
        return rt

    orig_submit = dispatcher.submit

    async def submit(commands, ctx, *a, **k):
        entries = await orig_submit(commands, ctx, *a, **k)
        if in_window():
            record["dispatcher_submits"].append(
                {
                    "minute": minute_now(),
                    "commands": dump(commands),
                    "guard_context": dump(ctx),
                    "decision_log_entries": dump(entries),
                }
            )
        return entries

    orig_safety = control_loop._deliver_safety

    async def deliver_safety(rt, events, correlation_id):
        before = dump(rt.simulator.safety_state())
        delivery = await orig_safety(rt, events, correlation_id)
        record["failsafe"].append(
            {
                "minute": rt.simulator.minute,
                "trigger_events": dump(events),
                "state_before": before,
                "delivery": dump(delivery),
                "state_after": dump(rt.simulator.safety_state()),
            }
        )
        return delivery

    orig_guard = kmod.guard

    def guard(cfg, candidates, actual, hard_kw, limits=None):
        try:
            return orig_guard(cfg, candidates, actual, hard_kw, limits=limits)
        except Exception as exc:
            k = st["rt"].simulator.kernel if st["rt"] is not None else None
            record["post_apply_guard_failures"].append(
                {
                    "kernel_minute": getattr(k, "now", None),
                    "error": str(exc),
                    "candidates": dump(candidates),
                    "actual_kw": dump(actual),
                    "sum_actual_kw": sum(actual.values()),
                    "hard_zone_kw": dump(hard_kw),
                    "effective_limits": dump(limits),
                    "held_setpoints_kw": dump(getattr(k, "setpoints", None)),
                    "active_setpoints_kw": dump(getattr(k, "active_setpoints_kw", None)),
                    "active_budget_kw": dump(getattr(k, "active_budget_kw", None)),
                }
            )
            raise

    class Obs:
        def on_frame(self, frame):
            if WINDOW[0] <= frame.minute <= WINDOW[1]:
                s = frame.station
                record["frames"].append(
                    {
                        "minute": frame.minute,
                        "timestamp": s.timestamp.isoformat(),
                        "available_power_kw": s.available_power_kw,
                        "total_power_kw": sum(c.power_kw for c in s.connectors),
                        "connectors": dump(s.connectors),
                        "queue": s.queue,
                        "events": dump(frame.events),
                    }
                )

        def on_complete(self, result, outcomes):
            record["result"] = {
                "kpis": dump(result.kpis),
                "violations": dump(result.violations),
                "experiment": dump(result.experiment),
                "inputs": dump(result.inputs),
            }

    simulation_service.build_sim_runtime = build
    dispatcher.submit = submit
    control_loop._deliver_safety = deliver_safety
    kmod.guard = guard
    try:
        simulation_service.run_scenario(
            scenario,
            "M2b",
            strict_incidents=True,
            trace_observer=Obs(),
            station_config=config.model_copy(deep=True),
            workload=tuple(b.model_copy(deep=True) for b in workload),
            station_profile_id=profile,
            scenario_purpose=ScenarioPurpose.BATTLE,
            tariff=tariff,
        )
    finally:
        simulation_service.build_sim_runtime = orig_build
        dispatcher.submit = orig_submit
        control_loop._deliver_safety = orig_safety
        kmod.guard = orig_guard
    record["station_config"] = dump(config)
    record["scenario"] = dump(scenario)


async def main_async(a):
    root = Path(a.root).resolve()
    sys.path.insert(0, str(root))
    os.chdir(root)
    pw = Path(a.pw_file).read_text().strip()
    test_url = f"postgresql+psycopg://chargepilot_test:{pw}@127.0.0.1:{a.port}/chargepilot_test"
    for n in [k for k in os.environ if k.startswith(("OPENAI", "LANGCHAIN", "LANGSMITH", "GOOGLE", "DATABASE"))]:
        os.environ.pop(n)
    os.environ.update(TEST_DATABASE_URL=test_url, APP_ENV="test")
    from alembic import command

    from scripts.checkpoint_test_env import checkpoint_environment, seed_catalogs
    from scripts.pg_test_schema import alembic_config, isolated_schema

    record = {
        "case": "SAFE-A-01",
        "run": "S4_contention60 seed=102 policy=M2b",
        "window_minutes": WINDOW,
        "commit": a.commit,
        "decisions": [],
        "dispatcher_submits": [],
        "failsafe": [],
        "post_apply_guard_failures": [],
        "frames": [],
    }
    with isolated_schema() as url:
        os.environ.update(checkpoint_environment(test_url, url, resident=False), SIM_TIME_SCALE="1")
        command.upgrade(alembic_config(url), "head")
        seed_catalogs(url)
        from src.config import get_settings

        get_settings.cache_clear()
        from src.main import app

        async with app.router.lifespan_context(app):
            with app.state.run_authority.bind():
                try:
                    await asyncio.to_thread(run, record)
                except Exception:
                    record["error"] = traceback.format_exc()
    Path(a.out).write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(
        json.dumps(
            {
                "decisions": len(record["decisions"]),
                "submits": len(record["dispatcher_submits"]),
                "failsafe": len(record["failsafe"]),
                "guard_failures": len(record["post_apply_guard_failures"]),
                "frames": len(record["frames"]),
                "violations": record.get("result", {}).get("violations"),
                "error": record.get("error", "")[-500:],
            },
            default=str,
        )
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    for k in ("--port", "--pw-file", "--out", "--commit"):
        ap.add_argument(k, required=True)
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
