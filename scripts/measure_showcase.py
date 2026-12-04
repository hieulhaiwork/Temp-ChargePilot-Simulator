"""Measure the credential-authenticated local PostgreSQL Showcase over in-process ASGI."""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import platform
import re
import resource
import subprocess
import sys
from collections import defaultdict
from contextlib import ExitStack
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Lock
from time import perf_counter, process_time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.checkpoint_test_env import (  # noqa: E402
    OPERATOR,
    RESIDENT,
    checkpoint_environment,
    configure_scratch_environment,
    seed_catalogs,
)
from scripts.pg_test_schema import alembic_config, base_url, isolated_schema  # noqa: E402
from src.config import DEMO_LOOPBACK_HOSTS  # noqa: E402
from src.db.session import postgresql_url  # noqa: E402


def summarize(samples):
    return {
        "n": len(samples),
        "p50": round(median(samples), 4),
        "max": round(max(samples), 4),
        "p95": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 4) if len(samples) >= 5 else None,
        "samples": [round(value, 4) for value in samples],
    }


async def measure(test_url: str, *, smoke: bool):
    from alembic import command
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    from sqlalchemy.pool import Pool

    timings = defaultdict(list)
    sql = ContextVar("sql", default=None)
    query_counts = defaultdict(list)
    query_wall = defaultdict(list)
    catalog_counts = defaultdict(list)
    pool_lock = Lock()
    active_connections = 0
    peak_connections = 0
    catalog_pattern = re.compile(
        r"\b(vehicle_models|vehicle_model_revisions|run_vehicle_revisions|tariff_versions|tariff_periods)\b",
        re.IGNORECASE,
    )

    def checkout(*_args):
        nonlocal active_connections, peak_connections
        with pool_lock:
            active_connections += 1
            peak_connections = max(peak_connections, active_connections)

    def checkin(*_args):
        nonlocal active_connections
        with pool_lock:
            active_connections -= 1

    cpu = process_time()
    wall = perf_counter()

    def before_query(conn, cursor, statement, parameters, context, executemany):
        context.measure_started_at = perf_counter()

    def after_query(conn, cursor, statement, parameters, context, executemany):
        queries = sql.get()
        if queries is not None:
            queries.append(
                ((perf_counter() - context.measure_started_at) * 1000, bool(catalog_pattern.search(statement)))
            )

    async def call(client, label, method, path, warmup=False, **kwargs):
        queries = []
        token = sql.set(queries)
        before = perf_counter()
        try:
            response = await asyncio.wait_for(
                client.request(method, path, **kwargs), 45 if label == "battle_wall" else 10
            )
        finally:
            sql.reset(token)
        response.raise_for_status()
        expected = kwargs.get("headers", {}).get("X-Expected-Run-ID")
        if expected is not None and path != "/api/v1/auth/login":
            assert response.headers["X-Run-ID"] == expected
        if not warmup:
            timings[label].append((perf_counter() - before) * 1000)
            query_counts[label].append(len(queries))
            query_wall[label].append(sum(duration for duration, _ in queries))
            catalog_counts[label].append(sum(is_catalog for _, is_catalog in queries))
        return response

    provenance = {}
    resident_user_id = ""
    mock_tool_counts = []
    app = None
    repetitions = 1 if smoke else 5
    warmups = 0 if smoke else 2
    with ExitStack() as cleanup:
        for name, listener in (("checkout", checkout), ("checkin", checkin)):
            event.listen(Pool, name, listener)
            cleanup.callback(event.remove, Pool, name, listener)
        for name, listener in (("before_cursor_execute", before_query), ("after_cursor_execute", after_query)):
            event.listen(Engine, name, listener)
            cleanup.callback(event.remove, Engine, name, listener)

        for repetition in range(repetitions):
            with isolated_schema() as url:
                env = checkpoint_environment(test_url, url, resident=True)
                os.environ.update(env, SIM_TIME_SCALE="60")
                before = perf_counter()
                command.upgrade(alembic_config(url), "head")
                timings["fresh_alembic"].append((perf_counter() - before) * 1000)
                before = perf_counter()
                seed_catalogs(url)
                timings["seed_catalogs"].append((perf_counter() - before) * 1000)

                from src.config import get_settings

                get_settings.cache_clear()
                if app is None:
                    before = perf_counter()
                    from src.api import routes
                    from src.main import app
                    from src.models.events import WsMessage, WsMessageType
                    from src.services import realtime, runtime

                    timings["cold_app_import"].append((perf_counter() - before) * 1000)

                before = perf_counter()
                transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
                async with (
                    app.router.lifespan_context(app),
                    AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
                ):
                    ready = (await client.get("/ready")).raise_for_status()
                    assert ready.json()["status"] == "ok"
                    capability = (await client.get("/api/v1/demo/capability")).raise_for_status().json()
                    run_id = capability["run_id"]
                    assert capability["run_status"] == "active" and run_id == env["INTERACTIVE_RUN_ID"]
                    timings["lifespan_plus_ready"].append((perf_counter() - before) * 1000)
                    if repetition < repetitions - 1:
                        continue

                    headers = {}
                    for account in (RESIDENT, OPERATOR):
                        role = account["role"]
                        response = (
                            await call(
                                client,
                                "credential_login",
                                "POST",
                                "/api/v1/auth/login",
                                json={field: account[field] for field in ("email", "password")},
                            )
                        ).json()
                        assert response["role"] == role
                        if role == "resident":
                            resident_user_id = response["user_id"]
                        headers[role] = {
                            "Authorization": f"Bearer {response['access_token']}",
                            "X-Expected-Run-ID": run_id,
                        }
                    operator, resident = headers["operator"], headers["resident"]
                    vehicles = (
                        await call(client, "resident_vehicles", "GET", "/api/v1/resident/vehicles", headers=resident)
                    ).json()
                    assert len(vehicles) == 1 and vehicles[0]["vehicle_model"] == RESIDENT["vehicle_model"]
                    owned_vehicle = vehicles[0]
                    hold = (
                        await call(
                            client, "hold_acquire", "POST", "/api/v1/demo/clock/holds", headers=operator, json={}
                        )
                    ).json()
                    authority = app.state.run_authority
                    with authority.bind():
                        rt = runtime.get_runtime()
                    assert rt.interactive.scenario.seed == 42 and rt.scheduler.policy_id == "M3a"
                    provenance["station_now"] = hold["clock"]["station_now"]
                    provenance["interactive_seed"] = rt.interactive.scenario.seed
                    for label, path, actor in (
                        ("ready", "/ready", {}),
                        ("station", "/api/v1/operator/station", operator),
                        ("resident_session", "/api/v1/resident/session", resident),
                        ("resident_notifications", "/api/v1/resident/notifications", resident),
                        ("resident_profile", "/api/v1/resident/profile", resident),
                    ):
                        for i in range(1 if smoke else 32):
                            await call(client, label, "GET", path, headers=actor, warmup=i < warmups)
                    token = operator["Authorization"].removeprefix("Bearer ")
                    for i in range(1 if smoke else 32):
                        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
                        path = "/api/v1/ws/operator"
                        scope = {
                            "type": "websocket",
                            "asgi": {"version": "3.0", "spec_version": "2.4"},
                            "scheme": "ws",
                            "path": path,
                            "raw_path": path.encode(),
                            "query_string": b"",
                            "headers": [],
                            "client": ("127.0.0.1", 50001),
                            "server": ("localhost", 8000),
                            "subprotocols": [],
                        }
                        await incoming.put({"type": "websocket.connect"})
                        await incoming.put(
                            {
                                "type": "websocket.receive",
                                "text": json.dumps({"type": "auth", "token": token, "expected_run_id": run_id}),
                            }
                        )
                        before = perf_counter()
                        task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
                        try:
                            assert (await asyncio.wait_for(outgoing.get(), 5))["type"] == "websocket.accept"
                            snapshot = json.loads((await asyncio.wait_for(outgoing.get(), 5))["text"])
                            assert snapshot["type"] == "station_snapshot"
                            if i >= warmups:
                                timings["ws_authenticated_snapshot"].append((perf_counter() - before) * 1000)
                            update = WsMessage(
                                type=WsMessageType.STATION_SNAPSHOT,
                                payload=snapshot["payload"],
                                sent_at=datetime.now(UTC),
                            )
                            before = perf_counter()
                            await realtime.broadcast(update, run_id=run_id)
                            assert (
                                json.loads((await asyncio.wait_for(outgoing.get(), 5))["text"])["type"]
                                == "station_snapshot"
                            )
                            if i >= warmups:
                                timings["ws_broadcast_snapshot"].append((perf_counter() - before) * 1000)
                        finally:
                            await incoming.put({"type": "websocket.disconnect", "code": 1000})
                            await asyncio.wait_for(task, 5)

                    body = {
                        "mode": "walk_in",
                        "vehicle_model": owned_vehicle["vehicle_model"],
                        "owned_vehicle_id": owned_vehicle["vehicle_id"],
                        "zone": "AC",
                        "soc_now": 30,
                        "soc_target": 60,
                        "deadline": (rt.simulator.now + timedelta(hours=4)).isoformat(),
                    }
                    for i in range(1 if smoke else 32):
                        replan_start = len(rt.recorder.replan_durations_s)
                        quote = await call(
                            client,
                            "quote",
                            "POST",
                            "/api/v1/resident/quotes",
                            headers=resident,
                            json=body,
                            warmup=i < warmups,
                        )
                        assert quote.json()["feasible"]
                        booking = (
                            await call(
                                client,
                                "confirm",
                                "POST",
                                "/api/v1/resident/bookings",
                                json=body,
                                warmup=i < warmups,
                                headers={**resident, "Idempotency-Key": uuid4().hex},
                            )
                        ).json()
                        assert booking["request"]["owned_vehicle_id"] == owned_vehicle["vehicle_id"]
                        if i == warmups:
                            with authority.bind():
                                fork = rt.simulator.fork()
                            for tick in range(1 if smoke else 62):
                                before = perf_counter()
                                queries = []
                                token = sql.set(queries)
                                try:
                                    fork.step(1)
                                finally:
                                    sql.reset(token)
                                assert not queries, "Pure simulator step executed SQL"
                                if tick >= warmups:
                                    timings["simulator_step_1min"].append((perf_counter() - before) * 1000)
                        await call(
                            client,
                            "cancel",
                            "DELETE",
                            f"/api/v1/resident/bookings/{booking['booking_id']}",
                            headers=resident,
                            warmup=i < warmups,
                        )
                        if i >= warmups:
                            timings["replan_book_cancel"].extend(
                                t * 1000 for t in rt.recorder.replan_durations_s[replan_start:]
                            )
                    for i in range(1 if smoke else 32):
                        chat = await call(
                            client,
                            "resident_chat_mock",
                            "POST",
                            "/api/v1/chat",
                            headers=resident,
                            warmup=i < warmups,
                            json={"message": "Tôi muốn xem các xe được hỗ trợ sạc", "session_id": f"bench-{i}"},
                        )
                        thread = hashlib.sha256(
                            json.dumps(
                                [
                                    resident_user_id,
                                    "resident",
                                    resident["Authorization"][7:],
                                    chat.json()["session_id"],
                                    run_id,
                                ]
                            ).encode()
                        ).hexdigest()
                        state = await routes.agent.aget_state({"configurable": {"thread_id": thread}})
                        assert state.values
                        if i >= warmups:
                            mock_tool_counts.append(len(state.values.get("tool_trace", [])))

                    for i in range(1 if smoke else 32):
                        stream = await call(
                            client,
                            "resident_chat_mock_sse",
                            "POST",
                            "/api/v1/chat/stream",
                            headers=resident,
                            warmup=i < warmups,
                            json={"message": "Tôi muốn xem các xe được hỗ trợ sạc", "session_id": f"bench-sse-{i}"},
                        )
                        assert stream.headers["Content-Type"].startswith("text/event-stream")
                        events = [json.loads(line.removeprefix("data: ")) for line in stream.text.splitlines() if line]
                        assert events and events[-1]["type"] == "done" and events[-1]["data"]
                        assert all(event["type"] != "error" for event in events)

                    current = await client.get("/api/v1/resident/bookings/current", headers=resident)
                    assert current.raise_for_status().json() is None

                    battle_input = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}
                    # One warm-up Battle, then five measured runs. Sample concurrent reads at 5 Hz.
                    for i in range(1 if smoke else 6):
                        warm_battle = not smoke and i == 0
                        task = asyncio.create_task(
                            call(
                                client,
                                "battle_wall",
                                "POST",
                                "/api/v1/demo/battle",
                                headers=operator,
                                json=battle_input,
                                warmup=warm_battle,
                            )
                        )
                        try:
                            while not task.done():
                                await call(
                                    client,
                                    "station_during_battle",
                                    "GET",
                                    "/api/v1/operator/station",
                                    headers=operator,
                                    warmup=warm_battle,
                                )
                                await asyncio.sleep(0.2)
                            result = (await task).json()
                        finally:
                            if not task.done():
                                task.cancel()
                            # Observe any failure and drain the task before leaving the run/schema.
                            await asyncio.gather(task, return_exceptions=True)
                        provenance["battle"] = result["left"]["provenance"]
                        provenance["battle_policy_kpis"] = {
                            side: {
                                key: result[side]["finalKpis"][key]
                                for key in ("replanP95Seconds", "appliedConstraintViolations")
                            }
                            for side in ("left", "right")
                        }
                    end_clock = (await client.get("/api/v1/demo/clock", headers=operator)).raise_for_status().json()
                    assert (
                        end_clock["station_now"] == hold["clock"]["station_now"] and end_clock["active_hold_count"] == 1
                    )
                    release = await call(
                        client,
                        "hold_release",
                        "DELETE",
                        f"/api/v1/demo/clock/holds/{hold['hold_id']}",
                        headers=operator,
                    )
                    assert release.json()["released"]

    assert active_connections == 0, "Connection checkout leak"
    assert not any(catalog_counts["battle_wall"]), "Battle queried mutable catalog tables"
    metrics = {key: summarize(samples) for key, samples in timings.items() if samples}
    return {
        "metrics_ms": metrics,
        "db_pool": {
            "peak_concurrent_checkouts": peak_connections,
            "outstanding_at_end": active_connections,
            "scope": "all SQLAlchemy pools, includes dedicated lock and migration/seed phases",
        },
        "pure_step_sql_count": 0,
        "catalog_statement_count": {key: summarize(samples) for key, samples in catalog_counts.items()},
        "db_statement_count": {key: summarize(samples) for key, samples in query_counts.items()},
        "db_statement_wall_ms_per_request": {key: summarize(samples) for key, samples in query_wall.items()},
        "simulated_minutes_per_second": 1000
        * len(timings["simulator_step_1min"])
        / sum(timings["simulator_step_1min"]),
        "process_cpu_seconds": process_time() - cpu,
        "elapsed_seconds": perf_counter() - wall,
        "peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "mock_llm": {"remote_calls": 0, "tool_trace_counts": mock_tool_counts},
        "provenance": provenance,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New output JSON file (must not exist)")
    parser.add_argument(
        "--reference",
        required=True,
        help="Commit, mirror SHA, or candidate label for the measured source (never defaults to G5 baseline)",
    )
    parser.add_argument(
        "--auth-mode",
        choices=("credential",),
        default="credential",
        help="Authenticate synthetic, owned-vehicle test accounts using the current credential contract",
    )
    parser.add_argument("--smoke", action="store_true", help="One sample per workload on one fresh schema")
    args = parser.parse_args()
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Output already exists")
    if not out.parent.is_dir():
        parser.error("Output parent directory does not exist")
    try:
        test_url = base_url()
        if postgresql_url(test_url).host not in DEMO_LOOPBACK_HOSTS:
            raise ValueError("Measurement requires a dedicated PostgreSQL test service on loopback")
    except ValueError as exc:
        parser.error(str(exc))

    def git(*parts):
        return subprocess.check_output(["git", *parts], cwd=ROOT)

    meta = {
        "reference": args.reference,
        "auth_mode": args.auth_mode,
        "local_head": git("rev-parse", "HEAD").decode().strip(),
        "tracked_diff_sha256": hashlib.sha256(
            git("diff", "--binary", "HEAD", "--", "src/", "config/", "scripts/", "migrations/")
        ).hexdigest(),
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_count_logical": os.cpu_count(),
        "versions": {
            item: version(item) for item in ("sqlalchemy", "fastapi", "numpy", "scipy", "ev2gym", "langgraph")
        },
        "mode": "smoke" if args.smoke else "measurement",
        "reference_scope": "PostgreSQL credential checkpoint; do not compare product latency to G5/G6 timings",
        "fixture": "canonical v1 vehicles, weekly tariff v1, synthetic accounts, mock LLM/ASR",
        "profile": "hybrid_9port",
        "interactive": "typical_day",
        "live_policy": "M3a",
        "battle": {"scenario": "hybrid_evening", "seed": 42, "policies": ["B0", "M3a"]},
        "transport": "in-process ASGI; local scheduling/serialization, excludes TCP/network/browser",
        "db": "PostgreSQL, freshly migrated and seeded schema per lifespan; server-owned run scope",
        "event_loop": "uvloop",
    }
    executable_path = os.environ.get("PATH", os.defpath)
    configure_scratch_environment(test_url)
    os.environ.update(PATH=executable_path, GIT_OPTIONAL_LOCKS="0", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    meta["math_threads"] = {"OPENBLAS_NUM_THREADS": 1, "OMP_NUM_THREADS": 1}
    log = logging.getLogger("chargepilot")
    log.setLevel(logging.WARNING)
    with TemporaryDirectory(prefix="chargepilot-measure-") as scratch:
        from uvloop import run

        previous = Path.cwd()
        os.chdir(scratch)
        try:
            results = run(measure(test_url, smoke=args.smoke))
        finally:
            os.chdir(previous)
    with out.open("x", encoding="utf-8") as handle:
        json.dump({**meta, **results}, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
