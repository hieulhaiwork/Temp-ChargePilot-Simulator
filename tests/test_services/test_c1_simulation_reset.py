"""PR-C1 (D-02 step 1, amendment 6): an operator reset closes the current simulation run — status stopped, finish_reason
operator_reset, its history kept in the run-scoped storage — and claims a fresh run in the SAME process (no restart);
the run fence answers RUN_NOT_READY in between. Off unless SIMULATION_RESET_ENABLED."""

import asyncio
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import create_engine, text
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from src.main import RunSupervisor, app, lifespan
from src.models.api import ErrorCode
from src.services import runtime
from src.services.errors import DomainError
from tests.test_services.test_interactive_scenario import _migrate
from tests.test_services.test_interactive_scenario import scenario_settings as scenario_settings  # noqa: F401
from tests.test_services.test_interactive_scenario import scenario_time as scenario_time  # noqa: F401


def _prepare(monkeypatch, url, settings):
    schema = parse_qs(urlparse(url).query)["options"][0].split("=")[1]
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    _migrate(url)
    from scripts.seed_catalog import load_manifest, load_tariff_manifest
    from src.services import repository

    repository.seed_vehicle_catalog(url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(url, load_tariff_manifest(), test_schema=True)
    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "g7_isolated_checkpoint", True)
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "live_strategy", "M3a")


def _rows(url, sql, **params):
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(text(sql), params).all()
    finally:
        engine.dispose()


async def test_operator_reset_closes_the_run_with_history_and_starts_a_fresh_one(
    monkeypatch,
    fresh_pg_url,
    scenario_settings,
    scenario_time,  # noqa: F811
):
    _prepare(monkeypatch, fresh_pg_url, scenario_settings)
    monkeypatch.setattr(scenario_settings, "simulation_reset_enabled", True)
    async with lifespan(app):
        supervisor = app.state.run_supervisor
        first_rt = runtime.get_runtime()
        first = app.state.run_authority.run_id
        assert first == "test-run" and supervisor.cycles == 1
        events_before = _rows(fresh_pg_url, "SELECT count(*) FROM station_events WHERE run_id = :r", r=first)[0][0]
        assert events_before > 0  # the first run produced history

        monkeypatch.setattr(scenario_settings, "interactive_run_id", "test-run-2")  # test env: fixed run ids
        assert await asyncio.to_thread(supervisor.request_reset) == first  # also callable from a worker thread
        with pytest.raises(DomainError) as twice:
            supervisor.request_reset()  # one reset at a time
        assert twice.value.code == ErrorCode.RUN_NOT_READY
        await asyncio.to_thread(supervisor.trigger_reset)  # in production: background task after the 202 response
        await supervisor.wait_cycle(timeout=60)

        assert supervisor.cycles == 2 and not supervisor.resetting and supervisor.failed is None
        assert app.state.run_authority.run_id == "test-run-2" and app.state.run_authority.status == "active"
        with pytest.raises(DomainError) as stale:
            runtime.get_runtime()  # a context still bound to the closed run is refused, never served the new run
        assert stale.value.code == ErrorCode.STALE_RUN
        second_rt = runtime._live
        assert second_rt is not first_rt and second_rt.interactive.run_id == "test-run-2"
        assert second_rt.simulator.now == second_rt.interactive.start  # fresh simulation clock

        runs = dict((r[0], (r[1], r[2])) for r in _rows(fresh_pg_url, "SELECT run_id, status, finish_reason FROM runs"))
        assert runs[first] == ("stopped", "operator_reset")
        assert runs["test-run-2"][0] == "active"
        # history of the closed run is kept, never resumed nor deleted
        assert (
            _rows(fresh_pg_url, "SELECT count(*) FROM station_events WHERE run_id = :r", r=first)[0][0] >= events_before
        )
        # QA-C1-02: a finished scenario ("completed") can be reset too
        app.state.run_authority.set_status("completed")
        monkeypatch.setattr(scenario_settings, "interactive_run_id", "test-run-3")
        assert supervisor.request_reset() == "test-run-2"
        supervisor.trigger_reset()
        await supervisor.wait_cycle(timeout=60)
        assert app.state.run_authority.run_id == "test-run-3" and supervisor.cycles == 3
        assert supervisor.last_reset_summary.get("skipped", "").startswith("run already completed")
    runs = dict((r[0], (r[1], r[2])) for r in _rows(fresh_pg_url, "SELECT run_id, status, finish_reason FROM runs"))
    assert runs["test-run-2"] == ("stopped", "operator_reset")
    assert runs["test-run-3"] == ("stopped", "graceful_shutdown")  # shutdown closes the current run as before
    assert runtime._live is None


async def test_reset_is_refused_when_disabled(monkeypatch, fresh_pg_url, scenario_settings, scenario_time):  # noqa: F811
    _prepare(monkeypatch, fresh_pg_url, scenario_settings)
    async with lifespan(app):
        with pytest.raises(DomainError) as err:
            app.state.run_supervisor.request_reset()
        assert err.value.code == ErrorCode.FORBIDDEN
        assert app.state.run_supervisor.cycles == 1


def test_fence_answers_run_not_ready_while_resetting():
    from src.api.run_fence import RunFenceMiddleware

    inner = Starlette(routes=[Route("/api/v1/x", lambda r: PlainTextResponse("reached"))])
    inner.state.run_authority = None
    supervisor = RunSupervisor.__new__(RunSupervisor)
    supervisor.resetting, supervisor.failed = True, None
    inner.state.run_supervisor = supervisor
    inner.add_middleware(RunFenceMiddleware)
    client = TestClient(inner)
    res = client.get("/api/v1/x")
    assert res.status_code == 503 and res.json()["code"] == "run_not_ready" and res.headers["Retry-After"] == "2"
    supervisor.resetting = False
    assert client.get("/api/v1/x").text == "reached"


def test_reset_endpoint_is_an_operator_route():
    operation = app.openapi()["paths"]["/api/v1/operator/simulation/resets"]["post"]
    assert "202" in operation["responses"] and "operator" in operation["tags"]


def test_reset_flag_defaults_off():
    from src.config import Settings

    assert Settings(_env_file=None).simulation_reset_enabled is False


async def test_supervisor_waits_are_bounded():
    supervisor = RunSupervisor.__new__(RunSupervisor)
    supervisor._cycle_ready = asyncio.Event()
    with pytest.raises(TimeoutError):
        await supervisor.wait_cycle(timeout=0.01)


async def test_shutdown_during_a_reset_claims_no_new_run(
    monkeypatch,
    fresh_pg_url,
    scenario_settings,
    scenario_time,  # noqa: F811
):
    """QA-C1-06: a shutdown requested while a reset is in progress closes the run and does not claim another one."""
    _prepare(monkeypatch, fresh_pg_url, scenario_settings)
    monkeypatch.setattr(scenario_settings, "simulation_reset_enabled", True)
    async with lifespan(app):
        supervisor = app.state.run_supervisor
        monkeypatch.setattr(scenario_settings, "interactive_run_id", "never-claimed")
        supervisor.request_reset()
        supervisor._stop.set()  # shutdown arrives together with the reset
        supervisor.trigger_reset()
    ids = {r[0] for r in _rows(fresh_pg_url, "SELECT run_id FROM runs")}
    assert "never-claimed" not in ids and runtime._live is None


async def test_reset_endpoint_triggers_only_after_the_response():
    """QA-C1-01: the endpoint accepts and returns; the reset itself is a background task run after the 202."""
    from fastapi import BackgroundTasks

    from src.api.operations import reset_simulation

    calls = []

    class Supervisor:
        def request_reset(self):
            calls.append("accepted")
            return "run-1"

        def trigger_reset(self):
            calls.append("triggered")

    class Request:
        class app:  # noqa: N801
            class state:  # noqa: N801
                run_supervisor = Supervisor()

    background = BackgroundTasks()
    accepted = await reset_simulation(None, Request(), background)
    assert accepted.previous_run_id == "run-1" and calls == ["accepted"]  # nothing closed before the response
    await background()
    assert calls == ["accepted", "triggered"]


async def test_reset_refuses_during_battle():
    from types import SimpleNamespace

    from fastapi import BackgroundTasks, HTTPException

    from src.api.demo import _run_slot
    from src.api.operations import reset_simulation

    calls = []
    supervisor = SimpleNamespace(request_reset=lambda: calls.append("reset"), trigger_reset=lambda: None)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(run_supervisor=supervisor)))
    assert _run_slot.acquire(blocking=False)
    try:
        with pytest.raises(HTTPException) as exc:
            await reset_simulation(None, request, BackgroundTasks())
        assert exc.value.status_code == 429 and calls == []
    finally:
        _run_slot.release()


def test_an_accepted_reset_that_never_triggered_stops_blocking():
    import time as _time

    supervisor = RunSupervisor.__new__(RunSupervisor)

    class Authority:
        status, run_id = "active", "run-1"

    class State:
        run_authority = Authority()

    class App:
        state = State()

    class Settings:
        simulation_reset_enabled = True

    supervisor.app, supervisor.settings = App(), Settings()
    supervisor.resetting, supervisor._reset = False, asyncio.Event()
    supervisor._reset_pending, supervisor._pending_at = True, _time.monotonic()
    with pytest.raises(DomainError):
        supervisor.request_reset()
    supervisor._pending_at -= RunSupervisor.RESET_ACCEPT_TIMEOUT_S + 1
    assert supervisor.request_reset() == "run-1"


async def test_reset_ends_the_closed_runs_bookings_with_a_reason(
    monkeypatch,
    fresh_pg_url,
    scenario_settings,
    scenario_time,  # noqa: F811
):
    """PR-C1b (QA-C1-03): active bookings of the closed run end CANCELLED (never COMPLETED) with a simulation_reset
    BOOKING_CANCELLED event; pending approvals expire unexecuted; nothing is deleted; the new run starts clean."""
    from src.services import control_loop

    _prepare(monkeypatch, fresh_pg_url, scenario_settings)
    monkeypatch.setattr(scenario_settings, "simulation_reset_enabled", True)
    async with lifespan(app):
        supervisor = app.state.run_supervisor
        first = app.state.run_authority.run_id
        rt = runtime.get_runtime()
        for _ in range(240):  # let the interactive scenario's background requests book through the real path
            active = _rows(
                fresh_pg_url,
                "SELECT count(*) FROM bookings WHERE run_id = :r AND status IN ('confirmed','queued','charging')",
                r=first,
            )[0][0]
            if active:
                break
            scenario_time.advance(5)
            await control_loop.advance_live(rt)
        before = dict(_rows(fresh_pg_url, "SELECT booking_id, status FROM bookings WHERE run_id = :r", r=first))
        was_active = {b for b, st in before.items() if st in ("confirmed", "queued", "charging")}
        assert was_active, "the scenario produced no active booking to close"

        monkeypatch.setattr(scenario_settings, "interactive_run_id", "test-run-2")
        supervisor.request_reset()
        supervisor.trigger_reset()
        await supervisor.wait_cycle(timeout=60)

        after = dict(_rows(fresh_pg_url, "SELECT booking_id, status FROM bookings WHERE run_id = :r", r=first))
        assert set(after) == set(before)  # nothing deleted
        assert all(after[b] == "cancelled" for b in was_active)  # ended, never reported as completed
        assert all(after[b] == before[b] for b in set(before) - was_active)  # finished bookings untouched
        events = _rows(
            fresh_pg_url,
            "SELECT booking_id, payload->>'detail' FROM station_events WHERE run_id = :r AND type = 'booking_cancelled'",
            r=first,
        )
        reasons = {b: d for b, d in events if d.startswith("simulation_reset")}
        assert set(reasons) == was_active
        assert sorted(supervisor.last_reset_summary["bookings_cancelled"]) == sorted(was_active)
        pending = _rows(
            fresh_pg_url, "SELECT count(*) FROM approvals WHERE run_id = :r AND status = 'pending'", r=first
        )
        assert pending[0][0] == 0
        assert not _rows(fresh_pg_url, "SELECT 1 FROM bookings WHERE run_id = 'test-run-2' LIMIT 1")  # clean new run
    runs = dict((r[0], (r[1], r[2])) for r in _rows(fresh_pg_url, "SELECT run_id, status, finish_reason FROM runs"))
    assert runs[first] == ("stopped", "operator_reset")
