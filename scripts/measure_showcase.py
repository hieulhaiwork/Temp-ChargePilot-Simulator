"""Measure the local Showcase with a fresh SQLite DB and ASGI test transport."""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import platform
import resource
import subprocess
import sys
from collections import defaultdict
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
from uuid import uuid4

import uvloop

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ORIGIN = "http://localhost:3000"


def summarize(samples):
    return {
        "n": len(samples),
        "p50": round(median(samples), 4),
        "p95": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 4) if len(samples) >= 5 else None,
        "samples": [round(value, 4) for value in samples],
    }


async def measure(auth_mode: str = "persona"):
    from alembic import command
    from alembic.config import Config
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    started = perf_counter()
    from src.api import routes
    from src.config import get_settings
    from src.main import app
    from src.models.events import WsMessage, WsMessageType
    from src.services import realtime, runtime

    timings = defaultdict(list)
    sql = ContextVar("sql", default=None)
    query_counts = defaultdict(list)
    query_wall = defaultdict(list)
    cpu = process_time()
    wall = perf_counter()
    timings["cold_app_import"].append((wall - started) * 1000)

    @event.listens_for(Engine, "before_cursor_execute")
    def before_query(conn, cursor, statement, parameters, context, executemany):
        context.g6_sent = perf_counter()

    @event.listens_for(Engine, "after_cursor_execute")
    def after_query(conn, cursor, statement, parameters, context, executemany):
        queries = sql.get()
        if queries is not None:
            queries.append((perf_counter() - context.g6_sent) * 1000)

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
        if not warmup:
            timings[label].append((perf_counter() - before) * 1000)
            query_counts[label].append(len(queries))
            query_wall[label].append(sum(queries))
        return response

    provenance = {}
    resident_user_id = ""
    mock_tool_counts = []
    for repetition in range(3):
        run_id = f"g6-measure-{repetition}"
        database = Path("data/interactive-runs") / run_id / "station.db"
        settings = get_settings()
        settings.interactive_run_id = run_id
        settings.database_url = f"sqlite:///{database}"
        migration = Config(ROOT / "alembic.ini")
        migration.set_main_option("script_location", str(ROOT / "migrations"))
        before = perf_counter()
        command.upgrade(migration, "head")
        timings["fresh_alembic"].append((perf_counter() - before) * 1000)
        before = perf_counter()
        transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
        ):
            ready = (await client.get("/ready")).raise_for_status()
            assert ready.json()["status"] == "ok"
            timings["lifespan_plus_ready"].append((perf_counter() - before) * 1000)
            if repetition < 2:
                continue
            headers = {}
            for role in ("resident", "operator"):
                if auth_mode == "credential":
                    response = (
                        await call(
                            client,
                            "credential_login",
                            "POST",
                            "/api/v1/auth/login",
                            json={"email": f"{role}@baseline.invalid", "password": "benchmark-fixture"},
                        )
                    ).json()
                else:
                    origin_headers = {"Origin": LOCAL_ORIGIN}
                    personas = (
                        await call(
                            client,
                            "persona_list",
                            "GET",
                            "/api/v1/demo/personas",
                            headers=origin_headers,
                            params={"role": role},
                        )
                    ).json()
                    assert personas, f"No local demo persona configured for role={role}"
                    response = (
                        await call(
                            client,
                            "persona_session",
                            "POST",
                            "/api/v1/demo/session",
                            headers=origin_headers,
                            json={"role": role, "persona_id": personas[0]["persona_id"]},
                        )
                    ).json()
                if role == "resident":
                    resident_user_id = response["user_id"]
                headers[role] = {"Authorization": f"Bearer {response['access_token']}"}
            operator, resident = headers["operator"], headers["resident"]
            hold = (
                await call(client, "hold_acquire", "POST", "/api/v1/demo/clock/holds", headers=operator, json={})
            ).json()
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
                for i in range(22):
                    await call(client, label, "GET", path, headers=actor, warmup=i < 2)
            print("Baseline progress: token", file=sys.stderr)
            token = operator["Authorization"].removeprefix("Bearer ")
            for i in range(7):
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
                await incoming.put({"type": "websocket.receive", "text": json.dumps({"type": "auth", "token": token})})
                before = perf_counter()
                task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
                try:
                    assert (await asyncio.wait_for(outgoing.get(), 5))["type"] == "websocket.accept"
                    snapshot = json.loads((await asyncio.wait_for(outgoing.get(), 5))["text"])
                    assert snapshot["type"] == "station_snapshot"
                    if i >= 2:
                        timings["ws_authenticated_snapshot"].append((perf_counter() - before) * 1000)
                    update = WsMessage(
                        type=WsMessageType.STATION_SNAPSHOT, payload=snapshot["payload"], sent_at=datetime.now(UTC)
                    )
                    before = perf_counter()
                    await realtime.broadcast(update)
                    assert json.loads((await asyncio.wait_for(outgoing.get(), 5))["text"])["type"] == "station_snapshot"
                    if i >= 2:
                        timings["ws_broadcast_snapshot"].append((perf_counter() - before) * 1000)
                finally:
                    await incoming.put({"type": "websocket.disconnect", "code": 1000})
                    await asyncio.wait_for(task, 5)

            print("Baseline progress: body", file=sys.stderr)
            body = {
                "mode": "walk_in",
                "vehicle_model": "VF3",
                "zone": "AC",
                "soc_now": 30,
                "soc_target": 60,
                "deadline": (rt.simulator.now + timedelta(hours=4)).isoformat(),
            }
            for i in range(10):
                print(f"Baseline booking sample {i + 1}/10", file=sys.stderr)
                replan_start = len(rt.recorder.replan_durations_s)
                quote = await call(
                    client, "quote", "POST", "/api/v1/resident/quotes", headers=resident, json=body, warmup=i < 2
                )
                assert quote.json()["feasible"]
                booking = (
                    await call(
                        client,
                        "confirm",
                        "POST",
                        "/api/v1/resident/bookings",
                        json=body,
                        warmup=i < 2,
                        headers={**resident, "Idempotency-Key": uuid4().hex},
                    )
                ).json()
                if i == 2:
                    fork = rt.simulator.fork()
                    for tick in range(62):
                        before = perf_counter()
                        fork.step(1)
                        if tick >= 2:
                            timings["simulator_step_1min"].append((perf_counter() - before) * 1000)
                await call(
                    client,
                    "cancel",
                    "DELETE",
                    f"/api/v1/resident/bookings/{booking['booking_id']}",
                    headers=resident,
                    warmup=i < 2,
                )
                if i >= 2:
                    timings["replan_book_cancel"].extend(
                        t * 1000 for t in rt.recorder.replan_durations_s[replan_start:]
                    )
            for i in range(7):
                chat = await call(
                    client,
                    "resident_chat_mock",
                    "POST",
                    "/api/v1/chat",
                    headers=resident,
                    warmup=i < 2,
                    json={"message": "Tôi muốn xem các xe được hỗ trợ sạc", "session_id": f"bench-{i}"},
                )
                thread = hashlib.sha256(
                    json.dumps(
                        [resident_user_id, "resident", resident["Authorization"][7:], chat.json()["session_id"]]
                    ).encode()
                ).hexdigest()
                state = await routes.agent.aget_state({"configurable": {"thread_id": thread}})
                assert state.values
                if i >= 2:
                    mock_tool_counts.append(len(state.values.get("tool_trace", [])))

            print("Baseline progress: battle_input", file=sys.stderr)
            battle_input = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}
            # One warm-up Battle, then two measured runs. Sample concurrent reads at 5 Hz.
            for i in range(3):
                task = asyncio.create_task(
                    call(
                        client,
                        "battle_wall",
                        "POST",
                        "/api/v1/demo/battle",
                        headers=operator,
                        json=battle_input,
                        warmup=i == 0,
                    )
                )
                while not task.done():
                    await call(
                        client,
                        "station_during_battle",
                        "GET",
                        "/api/v1/operator/station",
                        headers=operator,
                        warmup=i == 0,
                    )
                    await asyncio.sleep(0.2)
                result = (await task).json()
                provenance["battle"] = result["left"]["provenance"]
                provenance["battle_policy_kpis"] = {
                    side: {
                        key: result[side]["finalKpis"][key]
                        for key in ("replanP95Seconds", "appliedConstraintViolations")
                    }
                    for side in ("left", "right")
                }
            print("Baseline progress: end_clock", file=sys.stderr)
            end_clock = (await client.get("/api/v1/demo/clock", headers=operator)).raise_for_status().json()
            assert end_clock["station_now"] == hold["clock"]["station_now"] and end_clock["active_hold_count"] == 1

    metrics = {key: summarize(samples) for key, samples in timings.items() if samples}
    return {
        "metrics_ms": metrics,
        "db_statement_count": {key: summarize(samples) for key, samples in query_counts.items()},
        "db_statement_wall_ms_per_request": {key: summarize(samples) for key, samples in query_wall.items()},
        "simulated_minutes_per_second": 60000 / sum(timings["simulator_step_1min"]),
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
        choices=("persona", "credential"),
        default="persona",
        help="Session acquisition mode: 'persona' (local Showcase persona API) or 'credential' (G5 /auth/login parity)",
    )
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        parser.error("Output already exists")
    command = [
        sys.executable,
        "-m",
        "scripts.measure_showcase",
        "--out",
        str(args.out),
        "--reference",
        args.reference,
        "--auth-mode",
        args.auth_mode,
    ]
    seed_users_json = (
        json.dumps(
            [
                {
                    "email": f"{role}@baseline.invalid",
                    "password": "benchmark-fixture",
                    "role": role,
                    "display_name": role,
                }
                for role in ("resident", "operator")
            ]
        )
        if args.auth_mode == "credential"
        else ""
    )
    environment = {
        "APP_ENV": "test",
        "APP_HOST": "127.0.0.1",
        "CORS_ORIGINS": LOCAL_ORIGIN,
        "CHARGEPILOT_DEMO_ENABLED": "1",
        "CONTROL_LOOP_ENABLED": "true",
        "AGENT_DEMO_SERVICES": "false",
        "STATION_PROFILE": "hybrid_9port",
        "LIVE_STRATEGY": "M3a",
        "INTERACTIVE_SCENARIO": "typical_day",
        "SIM_TIME_SCALE": "60",
        "NEGOTIATION_PROFILE": "default",
        "LLM_PROVIDER": "mock",
        "ASR_PROVIDER": "mock",
        "ASR_FALLBACK_PROVIDER": "none",
        "OPENAI_API_KEY": "",
        "GOOGLE_API_KEY": "",
        "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false",
        "DECISION_TRACE_DIR": "",
        "JWT_SECRET": "",
        "SEED_USERS_JSON": seed_users_json,
    }

    def git(*parts):
        return subprocess.check_output(["git", *parts], cwd=ROOT)

    meta = {
        "reference": args.reference,
        "auth_mode": args.auth_mode,
        "local_head": git("rev-parse", "HEAD").decode().strip(),
        "tracked_diff_sha256": hashlib.sha256(git("diff", "--binary", "HEAD", "--")).hexdigest(),
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_count_logical": os.cpu_count(),
        "versions": {
            item: version(item) for item in ("sqlalchemy", "fastapi", "numpy", "scipy", "ev2gym", "langgraph")
        },
        "command": command,
        "profile": "hybrid_9port",
        "interactive": "typical_day",
        "live_policy": "M3a",
        "battle": {"scenario": "hybrid_evening", "seed": 42, "policies": ["B0", "M3a"]},
        "transport": "in-process ASGI; local scheduling/serialization, excludes TCP/network/browser",
        "db": "fresh SQLite per lifespan, WAL",
        "event_loop": "uvloop",
        "math_threads": {k: os.getenv(k) for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")},
    }
    os.environ.update(environment)
    log = logging.getLogger("chargepilot")
    log.setLevel(logging.WARNING)
    with TemporaryDirectory(prefix="chargepilot-measure-") as scratch:
        os.chdir(scratch)
        try:
            asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
            results = asyncio.run(measure(auth_mode=args.auth_mode))
        finally:
            os.chdir(ROOT)
    with out.open("x", encoding="utf-8") as handle:
        json.dump({**meta, **results}, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
