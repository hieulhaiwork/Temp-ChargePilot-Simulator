"""Real PostgreSQL + real credential and transport boundaries for sequential live runs."""

import json
from contextvars import copy_context
from datetime import timedelta
from threading import Event
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

from scripts.pg_test_schema import alembic_config
from scripts.seed_catalog import load_manifest, load_tariff_manifest
from src.config import get_settings
from src.db import session as db
from src.main import app
from src.models.run import StaleRunScopeError
from src.services import repository, runtime

PREFIX = "/api/v1"


@pytest.fixture
def shared_checkpoint(monkeypatch, fresh_pg_url):
    url = fresh_pg_url
    schema = parse_qs(urlparse(url).query)["options"][0].split("=")[1]
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    command.upgrade(alembic_config(url), "head")
    repository.seed_vehicle_catalog(url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(url, load_tariff_manifest(), test_schema=True)
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    settings = get_settings()
    for key, value in {
        "app_env": "test",
        "app_host": "127.0.0.1",
        "database_url": url,
        "g7_isolated_checkpoint": True,
        "interactive_scenario": "typical_day",
        "interactive_run_id": "fence-a",
        "control_loop_enabled": True,
        "agent_demo_services": False,
        "live_strategy": "M3a",
        "sim_time_scale": 1,
        "seed_users_json": json.dumps(
            [
                {"email": "a@example.invalid", "password": "resident-secret-a", "vehicle_model": "VF3"},
                {"email": "b@example.invalid", "password": "resident-secret-b", "vehicle_model": "VF3"},
                {"email": "operator@example.invalid", "password": "operator-secret", "role": "operator"},
            ]
        ),
    }.items():
        monkeypatch.setattr(settings, key, value)
    return settings, url


def login(client, email, password, run_id):
    reply = client.post(PREFIX + "/auth/login", json={"email": email, "password": password})
    assert reply.status_code == 200, reply.text
    return {
        "Authorization": "Bearer " + reply.json()["access_token"],
        "X-Expected-Run-ID": run_id,
    }


def ws_auth(ws, headers):
    ws.send_json(
        {
            "type": "auth",
            "token": headers["Authorization"].split()[1],
            "expected_run_id": headers["X-Expected-Run-ID"],
        }
    )
    snapshot = ws.receive_json()
    assert snapshot["run_id"] == headers["X-Expected-Run-ID"]
    return snapshot


def receive_kind(ws, kind):
    # All sockets immediately received an initial snapshot. No indefinite wait
    # on a negative assertion: ping creates a deterministic end marker.
    ws.send_json({"type": "ping"})
    for _ in range(30):
        message = ws.receive_json()
        if message["type"] == kind:
            return message
        if message["type"] == "pong":
            return None
    pytest.fail("WS did not reach pong")


def test_shared_account_and_station_restart(shared_checkpoint):
    settings, url = shared_checkpoint
    with TestClient(app) as client:
        cap = client.get(PREFIX + "/demo/capability").json()
        assert cap["run_id"] == "fence-a" and cap["run_status"] == "active"
        a = login(client, "a@example.invalid", "resident-secret-a", "fence-a")
        a2 = login(client, "a@example.invalid", "resident-secret-a", "fence-a")
        b = login(client, "b@example.invalid", "resident-secret-b", "fence-a")
        op = login(client, "operator@example.invalid", "operator-secret", "fence-a")
        assert a["Authorization"] != a2["Authorization"]
        assert (
            client.get(PREFIX + "/resident/profile", headers={"Authorization": a["Authorization"]}).status_code == 409
        )
        stale = {**a, "X-Expected-Run-ID": "unknown"}
        assert client.get(PREFIX + "/resident/profile", headers=stale).json()["code"] == "stale_run"
        with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(PREFIX + "/ws/resident") as bad:
            bad.send_json({"type": "auth", "token": a["Authorization"].split()[1], "expected_run_id": "stale"})
            bad.receive_json()
        assert exc.value.code == 4409
        car = client.get(PREFIX + "/resident/vehicles", headers=a).json()[0]
        old_scope = app.state.run_authority.scope
        old_runtime = runtime._live
        old_station = client.get(PREFIX + "/operator/station", headers=op)
        assert old_station.headers["X-Run-ID"] == "fence-a"
        with (
            client.websocket_connect(PREFIX + "/ws/resident") as ws1,
            client.websocket_connect(PREFIX + "/ws/resident") as ws2,
            client.websocket_connect(PREFIX + "/ws/resident") as wb,
        ):
            for ws, headers in ((ws1, a), (ws2, a2), (wb, b)):
                assert ws_auth(ws, headers)["type"] == "schedule_changed"
            resp = client.put(PREFIX + "/resident/profile", headers=a, json={"display_name": "Shared account"})
            assert resp.status_code == 200, resp.text
            for ws in (ws1, ws2):
                changed = receive_kind(ws, "account_changed")
                assert changed is not None and changed["payload"] == {}
            assert receive_kind(wb, "account_changed") is None
            assert client.get(PREFIX + "/resident/profile", headers=a2).json()["display_name"] == "Shared account"
            assert client.get(PREFIX + "/resident/profile", headers=b).json()["display_name"] != "Shared account"
            hold = client.post(
                PREFIX + "/demo/clock/holds",
                headers=a,
                json={"hold_id": "test-shared-hold", "reason": "resident_interaction"},
            )
            assert hold.status_code == 200, hold.text
            assert client.patch(PREFIX + "/demo/clock/holds/test-shared-hold", headers=a2, json={}).status_code == 403
            assert client.delete(PREFIX + "/demo/clock/holds/test-shared-hold", headers=a2).status_code == 403
            assert client.delete(PREFIX + "/demo/clock/holds/test-shared-hold", headers=a).json()["released"] is True
            req = {
                "vehicle_model": "VF3",
                "owned_vehicle_id": car["vehicle_id"],
                "soc_now": 20,
                "soc_target": 35,
                "deadline": (old_runtime.clock() + timedelta(hours=4)).isoformat(),
                "mode": "walk_in",
                "zone": "AC",
            }
            response = client.post(
                PREFIX + "/resident/bookings", headers={**a, "Idempotency-Key": "same-key"}, json=req
            )
            assert response.status_code == 201, response.text
            old_booking = response.json()["booking_id"]
            assert client.get(PREFIX + "/resident/bookings/current", headers=a2).json()["booking_id"] == old_booking
            assert client.get(PREFIX + "/resident/bookings/current", headers=b).json() is None
            public = client.get(PREFIX + "/resident/site-map", headers=b).json()
            assert old_booking not in json.dumps(public)
            assert old_booking in json.dumps(client.get(PREFIX + "/operator/bookings", headers=op).json())
    settings.seed_users_json = ""
    settings.interactive_run_id = "fence-b"
    with TestClient(app) as client:
        assert client.get(PREFIX + "/demo/capability").json()["run_id"] == "fence-b"
        assert client.get(PREFIX + "/resident/bookings/current", headers=a).status_code == 409
        fresh = {**a, "X-Expected-Run-ID": "fence-b"}
        assert client.get(PREFIX + "/auth/me", headers=fresh).json()["display_name"] == "Shared account"
        assert client.get(PREFIX + "/resident/vehicles", headers=fresh).json()[0]["vehicle_id"] == car["vehicle_id"]
        assert client.get(PREFIX + "/resident/bookings/current", headers=fresh).json() is None
        assert client.delete(PREFIX + f"/resident/bookings/{old_booking}", headers=fresh).status_code == 404
        with pytest.raises(RuntimeError, match="Stale run scope"):
            with db.bind_run(old_scope):
                pass
        with pytest.raises(Exception, match="Run không còn hiệu lực"):
            old_runtime.store.active_bookings()
        with pytest.raises(RuntimeError, match="explicit run scope"):
            repository.list_bookings()
        response = client.post(
            PREFIX + "/resident/bookings",
            headers={**fresh, "Idempotency-Key": "same-key"},
            json={**req, "deadline": (runtime._live.clock() + timedelta(hours=4)).isoformat()},
        )
        assert response.status_code == 201, response.text
        assert response.json()["booking_id"] != old_booking
    engine = db.make_engine(url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT run_id,status FROM runs ORDER BY created_at")).all() == [
                ("fence-a", "stopped"),
                ("fence-b", "stopped"),
            ]
            assert conn.scalar(text("SELECT count(*) FROM bookings WHERE booking_id=:id"), {"id": old_booking}) == 1
            assert conn.scalar(text("SELECT count(DISTINCT run_id) FROM bookings")) == 2
    finally:
        engine.dispose()


def test_lost_owner_never_serves_and_next_owner_marks_failure(shared_checkpoint):
    settings, url = shared_checkpoint
    engine = db.make_engine(url)
    try:
        with TestClient(app) as client:
            a = login(client, "a@example.invalid", "resident-secret-a", "fence-a")
            authority = app.state.run_authority
            rt = runtime._live
            with engine.begin() as conn:
                assert conn.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": authority.scope.lock_pid})
            rejected = client.get(PREFIX + "/resident/profile", headers=a)
            assert rejected.status_code in (409, 503), rejected.text
            assert client.get("/ready").status_code == 503
            assert client.get(PREFIX + "/demo/capability").json()["run_status"] == "failed"
            previous = rt.simulator.now
            assert rt.advance_clock(minutes=10) == []
            assert rt.simulator.now == previous
            with pytest.raises(Exception, match="Run không còn hiệu lực"):
                rt.store.active_bookings()
        settings.seed_users_json = ""
        settings.interactive_run_id = "fence-b"
        with TestClient(app) as client:
            assert client.get("/ready").status_code == 200
            with engine.connect() as conn:
                assert conn.execute(text("SELECT status,finish_reason FROM runs WHERE run_id='fence-a'")).one() == (
                    "failed",
                    "interrupted_owner",
                )
            assert client.get(PREFIX + "/resident/profile", headers=a).status_code == 409
    finally:
        engine.dispose()


@pytest.fixture
def controlled_heartbeat(monkeypatch):
    """Wait for the initial real heartbeat and leave subsequent detection to the tested path."""
    from src.services import run_authority

    beat = Event()
    heartbeat = repository.RunClaim.heartbeat

    def initial_heartbeat(claim):
        heartbeat(claim)
        beat.set()

    monkeypatch.setattr(run_authority, "HEARTBEAT_INTERVAL", 3600)
    monkeypatch.setattr(repository.RunClaim, "heartbeat", initial_heartbeat)
    return beat


def terminate_owner(engine, authority):
    with engine.connect() as conn:
        # The timeout makes PostgreSQL wait for termination before we inspect pg_locks.
        assert conn.scalar(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": authority.scope.lock_pid})
        assert not conn.scalar(
            text("SELECT 1 FROM pg_locks WHERE pid=:pid AND locktype='advisory' AND granted"),
            {"pid": authority.scope.lock_pid},
        )


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_owner_lost_at_final_account_transaction_check(shared_checkpoint, controlled_heartbeat, monkeypatch, method):
    from src.services.simulation_clock import SimulationClock
    from tests.test_services.test_simulation_clock import FakeMonotonic

    settings, url = shared_checkpoint
    mono = FakeMonotonic()
    monkeypatch.setattr(
        runtime, "_live_clock", lambda config, origin=None: SimulationClock(origin_station_time=origin, monotonic=mono)
    )
    engine = db.make_engine(url)
    try:
        with TestClient(app) as client:
            assert controlled_heartbeat.wait(timeout=5)
            authority = app.state.run_authority
            rt = runtime._live
            with authority.bind():
                old_context = copy_context()
            workers_stopped = Event()
            close_copilot = app.state.copilot.close

            async def close_workers():
                await close_copilot()
                workers_stopped.set()

            monkeypatch.setattr(app.state.copilot, "close", close_workers)
            headers = login(client, "a@example.invalid", "resident-secret-a", authority.run_id)
            profile_url = PREFIX + "/resident/profile"
            original_name = client.get(profile_url, headers=headers).json()["display_name"]
            attempted_name = "Must be rolled back"
            row_to_user = repository.mappers.row_to_user
            terminated = False

            def convert_user(row):
                nonlocal terminated
                user = row_to_user(row)
                # The mapper runs after the ownership check and DB read (GET auth),
                # or after flushing the profile update (PUT), before the final check.
                if row.email == "a@example.invalid" and (method == "GET" or row.display_name == attempted_name):
                    assert authority.status == "active"
                    terminate_owner(engine, authority)
                    terminated = True
                return user

            with monkeypatch.context() as hook:
                hook.setattr(repository.mappers, "row_to_user", convert_user)
                request_body = {"json": {"display_name": attempted_name}} if method == "PUT" else {}
                rejected = client.request(method, profile_url, headers=headers, **request_body)
            assert terminated
            assert rejected.status_code in (409, 503), rejected.text
            assert rejected.json()["code"] in ("stale_run", "run_not_ready")
            assert rejected.headers["X-Run-ID"] == authority.run_id
            assert rejected.headers["Cache-Control"] == "no-store"
            if method == "PUT":
                with engine.connect() as conn:
                    assert (
                        conn.scalar(text("SELECT display_name FROM users WHERE email='a@example.invalid'"))
                        == original_name
                    )
            assert authority.status == "failed"
            assert workers_stopped.wait(timeout=5)
            assert client.get("/ready").status_code == 503
            assert client.get(PREFIX + "/demo/capability").json()["run_status"] == "failed"
            previous = rt.simulator.now
            mono.advance(600)
            assert rt.simulation_clock.now() > previous
            assert rt.advance_clock(minutes=10) == []
            assert rt.simulator.now == previous

        settings.seed_users_json = ""
        settings.interactive_run_id = "fence-b"
        with TestClient(app) as client:
            new_authority = app.state.run_authority
            assert new_authority.scope != authority.scope
            with engine.connect() as conn:
                assert conn.execute(
                    text("SELECT status,finish_reason FROM runs WHERE run_id=:id"), {"id": authority.run_id}
                ).one() == ("failed", "interrupted_owner")
            assert client.get(profile_url, headers=headers).status_code == 409
            assert client.put(profile_url, headers=headers, json={"display_name": attempted_name}).status_code == 409
            with pytest.raises(StaleRunScopeError):
                old_context.run(repository.assert_run_owner, authority.scope)
            assert new_authority.status == "active"
            fresh = {**headers, "X-Expected-Run-ID": new_authority.run_id}
            assert client.get(profile_url, headers=fresh).json()["display_name"] == original_name
            assert client.get("/ready").status_code == 200
    finally:
        engine.dispose()


@pytest.mark.parametrize("function", ["assert_run_owner", "get_user"])
def test_programming_error_is_not_run_loss(shared_checkpoint, monkeypatch, function):
    def broken(*args):
        raise RuntimeError("unexpected application failure")

    with TestClient(app, raise_server_exceptions=False) as client:
        authority = app.state.run_authority
        headers = login(client, "a@example.invalid", "resident-secret-a", authority.run_id)
        with monkeypatch.context() as hook:
            hook.setattr(repository, function, broken)
            response = client.get(PREFIX + "/resident/profile", headers=headers)
        assert response.status_code == 500
        assert response.json()["code"] == "internal_error"
        assert authority.status == "active"
        assert client.get("/ready").status_code == 200


def test_sse_does_not_send_chunk_after_lock_loss(shared_checkpoint, controlled_heartbeat, monkeypatch):
    import asyncio

    from src.api import routes

    _, url = shared_checkpoint
    engine = db.make_engine(url)
    try:
        with TestClient(app) as client:
            assert controlled_heartbeat.wait(timeout=5)
            authority = app.state.run_authority
            headers = login(client, "a@example.invalid", "resident-secret-a", authority.run_id)

            async def stream(*args, **kwargs):
                yield "updates", {"guardrail": {"stage": "guardrail"}}
                await asyncio.to_thread(terminate_owner, engine, authority)
                yield "updates", {"reason": {"stage": "reason"}}

            monkeypatch.setattr(routes.agent, "astream", stream)
            response = client.post(
                PREFIX + "/chat/stream", headers=headers, json={"message": "Chào", "session_id": "owner-loss-stream"}
            )
            assert response.status_code == 200
            assert response.headers["X-Run-ID"] == authority.run_id
            chunks = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line]
            assert [(chunk["type"], chunk["stage"]) for chunk in chunks] == [("status", "guardrail")]
            assert authority.status == "failed"
    finally:
        engine.dispose()


@pytest.mark.parametrize("phase", ["authentication", "revalidation", "snapshot"])
def test_websocket_closes_on_owner_loss(shared_checkpoint, controlled_heartbeat, monkeypatch, phase):
    from src.api import ws as ws_api

    _, url = shared_checkpoint
    engine = db.make_engine(url)
    try:
        with TestClient(app) as client:
            assert controlled_heartbeat.wait(timeout=5)
            authority = app.state.run_authority
            headers = login(client, "a@example.invalid", "resident-secret-a", authority.run_id)
            row_to_user = repository.mappers.row_to_user
            resident_snapshot = ws_api._resident_snapshot

            def convert_user(row):
                user = row_to_user(row)
                if row.email == "a@example.invalid":
                    terminate_owner(engine, authority)
                return user

            def snapshot(user):
                message = resident_snapshot(user)
                terminate_owner(engine, authority)
                return message

            if phase == "snapshot":
                monkeypatch.setattr(ws_api, "_resident_snapshot", snapshot)
            with client.websocket_connect(PREFIX + "/ws/resident") as ws:
                if phase == "revalidation":
                    assert ws_auth(ws, headers)["type"] == "schedule_changed"
                if phase != "snapshot":
                    monkeypatch.setattr(repository.mappers, "row_to_user", convert_user)
                with pytest.raises(WebSocketDisconnect) as exc:
                    if phase == "revalidation":
                        ws.send_json({"type": "ping"})
                        ws.receive_json()
                    else:
                        ws_auth(ws, headers)
                assert exc.value.code == 4409
            assert authority.status == "failed"
    finally:
        engine.dispose()


async def test_sse_stops_even_when_generator_has_no_next_chunk(shared_checkpoint):
    import asyncio

    from src.api.run_fence import RunFenceMiddleware
    from src.main import lifespan

    _, url = shared_checkpoint
    async with lifespan(app):
        authority = app.state.run_authority
        started = asyncio.Event()
        cleaned = asyncio.Event()
        messages = []

        async def stream(scope, receive, send):
            try:
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"first", "more_body": True})
                started.set()
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        async def send(message):
            messages.append(message)

        task = asyncio.create_task(
            RunFenceMiddleware(stream)(
                {
                    "type": "http",
                    "path": PREFIX + "/chat/stream",
                    "method": "POST",
                    "app": app,
                    "headers": [(b"x-expected-run-id", b"fence-a")],
                },
                None,
                send,
            )
        )
        await asyncio.wait_for(started.wait(), timeout=5)
        engine = db.make_engine(url)
        try:
            with engine.begin() as conn:
                assert conn.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": authority.scope.lock_pid})
            await asyncio.wait_for(task, timeout=8)
        finally:
            engine.dispose()
        assert cleaned.is_set()
        assert messages[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
        assert authority.status == "failed"


def test_horizon_final_snapshot_is_read_only(shared_checkpoint, monkeypatch):
    import time
    from dataclasses import replace

    import src.main as main
    from src.services.simulation_clock import SimulationClock
    from tests.test_services.test_simulation_clock import FakeMonotonic

    settings, url = shared_checkpoint
    settings.sim_time_scale = 600
    resolve = main.resolve_interactive_inputs

    def short_inputs(settings):
        inputs = resolve(settings)
        return replace(
            inputs,
            scenario=inputs.scenario.model_copy(
                update={
                    "duration_hours": 1,
                    "n_vehicles": 1,
                    "incidents": [],
                }
            ),
        )

    monkeypatch.setattr(main, "resolve_interactive_inputs", short_inputs)
    mono = FakeMonotonic()
    monkeypatch.setattr(
        runtime,
        "_live_clock",
        lambda config, origin=None: SimulationClock(
            origin_station_time=origin,
            monotonic=mono,
            time_scale=settings.sim_time_scale,
        ),
    )
    engine = db.make_engine(url)
    try:
        with TestClient(app) as client:
            a = login(client, "a@example.invalid", "resident-secret-a", "fence-a")
            op = login(client, "operator@example.invalid", "operator-secret", "fence-a")
            rt = runtime._live
            mono.advance(1000)
            end = time.monotonic() + 25
            while time.monotonic() < end:
                status = client.get(PREFIX + "/demo/capability").json()["run_status"]
                if status == "completed":
                    break
                assert status == "active", status
                time.sleep(0.2)
            else:
                pytest.fail(f"Horizon not completed, scenario now {rt.simulator.now}")
            assert rt.simulator.now == rt.interactive.start + timedelta(hours=1)
            assert rt.advance_clock(minutes=60) == []
            assert client.post(PREFIX + "/operator/schedule/replans", headers=op).status_code == 503
            final = client.get(PREFIX + "/demo/final-station", headers=op)
            assert final.status_code == 200, final.text
            assert final.headers["X-Run-ID"] == "fence-a"
            assert final.json()["station"]["interactive_scenario"]["status"] == "horizon_complete"
            assert client.get(PREFIX + "/demo/final-station", headers=a).status_code == 403
            assert client.get(PREFIX + "/demo/final-site-map", headers=a).status_code == 200
            assert (
                client.get(PREFIX + "/demo/final-station", headers={**op, "X-Expected-Run-ID": "wrong"}).status_code
                == 409
            )
            for path in ("/simulation/policies", "/simulation/scenarios"):
                assert client.get(PREFIX + path, headers=op).status_code == 200
                assert client.get(PREFIX + path, headers=a).status_code == 403
                assert client.get(PREFIX + path, headers={**op, "X-Expected-Run-ID": "wrong"}).status_code == 409
            payload = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}
            assert client.post(PREFIX + "/demo/battle", headers=a, json=payload).status_code == 403
            before = rt.simulator.now
            battle = client.post(PREFIX + "/demo/battle", headers=op, json=payload)
            assert battle.status_code == 200, battle.text[:500]
            assert battle.headers["X-Run-ID"] == "fence-a"
            assert (
                battle.json()["left"]["provenance"]["workloadHash"]
                == battle.json()["right"]["provenance"]["workloadHash"]
            )
            assert rt.simulator.now == before
            assert client.post(PREFIX + "/operator/schedule/replans", headers=op).status_code == 503
            authority = app.state.run_authority
            row_to_user = repository.mappers.row_to_user

            def convert_user(row):
                user = row_to_user(row)
                if row.email == "operator@example.invalid":
                    terminate_owner(engine, authority)
                return user

            with monkeypatch.context() as hook:
                hook.setattr(repository.mappers, "row_to_user", convert_user)
                rejected = client.get(PREFIX + "/demo/final-station", headers=op)
            assert rejected.status_code in (409, 503), rejected.text
            assert rejected.json()["code"] in ("stale_run", "run_not_ready")
            assert rejected.headers["X-Run-ID"] == authority.run_id
            assert rejected.headers["Cache-Control"] == "no-store"
            assert authority.status == "failed"
        with engine.connect() as conn:
            assert conn.execute(text("SELECT status,finish_reason FROM runs")).one() == (
                "completed",
                "horizon_complete",
            )
    finally:
        engine.dispose()


def test_g83_observation_and_resident_self_registration(shared_checkpoint):
    """Anonymous read-only projection, explicit run fence, no privilege escalation."""
    with TestClient(app) as client:
        headers = {"X-Expected-Run-ID": "fence-a"}
        observation = PREFIX + "/demo/observation"
        path = PREFIX + "/auth/register"
        assert client.get(observation).status_code == 409
        assert client.get(observation, headers={"X-Expected-Run-ID": "wrong"}).status_code == 409
        reply = client.get(observation, headers=headers)
        assert reply.status_code == 200, reply.text
        assert reply.headers["X-Run-ID"] == "fence-a"
        assert reply.headers["Cache-Control"] == "no-store"
        body = reply.json()
        assert len(body["bays"]) == 9
        assert set(body) == {
            "station_id",
            "timezone",
            "timestamp",
            "scenario",
            "bays",
            "queue_counts",
            "grid_input_kw",
            "grid_input_limit_kw",
            "clock",
            "completed",
        }
        for bay in body["bays"]:
            assert set(bay) == {
                "connector_id",
                "cabinet_id",
                "scene_bay_id",
                "zone",
                "max_power_kw",
                "status",
                "occupied",
            }
        assert client.get(PREFIX + "/operator/station", headers=headers).status_code == 401
        data = {
            "email": "new-resident@example.com",
            "display_name": "G8.3 Resident",
            "password": "test123",
            "confirm_password": "test123",
        }
        for invalid in (
            {**data, "role": "operator"},
            {**data, "email": "operator@example.demo.invalid"},
            {**data, "confirm_password": "wrong-password"},
            {**data, "password": "short", "confirm_password": "short"},
        ):
            failure = client.post(path, headers=headers, json=invalid)
            assert failure.status_code == 422
            assert invalid["password"] not in failure.text
        created = client.post(path, headers=headers, json=data)
        assert created.status_code == 201, created.text
        assert created.headers["Cache-Control"] == "no-store"
        assert created.json()["role"] == "resident"
        duplicate = client.post(path, headers=headers, json=data)
        assert duplicate.status_code == 409
        res = {**headers, "Authorization": f"Bearer {created.json()['access_token']}"}
        assert client.get(PREFIX + "/operator/station", headers=res).status_code == 403
        assert client.get(PREFIX + "/resident/profile", headers=res).status_code == 200
        assert client.get(PREFIX + "/demo/clock", headers=res).status_code == 200
        assert client.get(observation, headers=headers).status_code == 200
