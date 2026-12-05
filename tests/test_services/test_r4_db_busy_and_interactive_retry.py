"""PR-R4: D-22 transient DB error ⇒ 503 database_unavailable + Retry-After (tests 1–2 ported from f6c109d
tests/test_policy_packs.py Track F), and QA-R3-01: an INDETERMINATE admission of an Interactive Scenario background request
is retried (bounded) at the same boundary instead of blocking the run for good."""

import sqlite3
from uuid import uuid4

from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from src.models.api import ErrorCode
from src.models.events import EventType
from src.services import charging_service, control_loop, interactive_scenario, repository
from src.services.errors import DomainError
from tests.test_services.test_interactive_scenario import _start
from tests.test_services.test_interactive_scenario import scenario_settings as scenario_settings  # noqa: F401
from tests.test_services.test_interactive_scenario import scenario_time as scenario_time  # noqa: F401


def _probe(exc):
    from src.main import app

    path = f"/__probe_db_error_{uuid4().hex}"
    probe = APIRouter()

    @probe.get(path)
    def boom():
        raise exc

    routes_before = list(app.router.routes)  # FastAPI ≥0.141 wraps an included router (no `.path` to filter on)
    app.include_router(probe)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            return client.get(path)
    finally:
        app.router.routes[:] = routes_before
        app.openapi_schema = None  # drop a schema cached while the probe route was mounted


def test_db_lock_maps_to_503_retryable():
    res = _probe(OperationalError("UPDATE bookings", {}, sqlite3.OperationalError("database is locked")))
    assert res.status_code == 503 and res.json()["code"] == "database_unavailable"
    assert res.headers.get("Retry-After") == "2" and res.json().get("request_id")


def test_non_transient_operational_error_stays_500():
    res = _probe(OperationalError("SELECT x", {}, sqlite3.OperationalError("no such table: x")))
    assert res.status_code == 500 and res.json()["code"] == "internal_error"


def test_postgres_connection_drop_and_pool_timeout_are_transient():
    dropped = OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly"))
    assert repository.is_transient_db_error(dropped)
    assert repository.is_transient_db_error(PoolTimeoutError("QueuePool limit reached, connection timed out"))
    assert not repository.is_transient_db_error(ValueError("timeout"))  # only DB errors
    assert _probe(PoolTimeoutError("QueuePool limit")).status_code == 503


# ---- QA-R3-01 ---------------------------------------------------------------------------------------------------------


def _indeterminate_book(monkeypatch, times):
    real = charging_service.book
    calls = {"indeterminate": 0, "total": 0}

    async def book(*args, **kwargs):
        calls["total"] += 1
        if times is None or calls["indeterminate"] < times:
            calls["indeterminate"] += 1
            raise DomainError(ErrorCode.ADMISSION_INDETERMINATE, "x", retry_after=0)
        return await real(*args, **kwargs)

    monkeypatch.setattr(charging_service, "book", book)
    monkeypatch.setattr(interactive_scenario, "INDETERMINATE_RETRY_DELAY_S", 0.0)
    return calls


async def _drive(rt, scenario_time, steps):
    for _ in range(steps):
        scenario_time.advance(1)
        await control_loop.advance_live(rt)
        if rt.interactive.failed:
            return


def _rejections():
    return [e for e in repository.list_events(limit=1000) if e.type == EventType.BACKGROUND_REQUEST_REJECTED]


async def test_indeterminate_background_request_is_retried_then_admitted(
    clean_db,
    scenario_settings,
    scenario_time,
    monkeypatch,  # noqa: F811
):
    calls = _indeterminate_book(monkeypatch, times=2)
    rt = await _start(scenario_settings)
    await _drive(rt, scenario_time, 60)
    assert calls["indeterminate"] == 2 and calls["total"] > 2  # the request reached the real booking path afterwards
    assert not rt.interactive.failed and not rt.interactive.retry_pending
    assert not _rejections()  # an INDETERMINATE answer is never recorded as a rejection


async def test_persistent_indeterminate_fails_closed_after_bounded_retries(
    clean_db,
    scenario_settings,
    scenario_time,
    monkeypatch,  # noqa: F811
):
    calls = _indeterminate_book(monkeypatch, times=None)
    rt = await _start_tolerant(scenario_settings)
    await _drive(rt, scenario_time, 60)
    assert rt.interactive.failed
    assert calls["total"] == interactive_scenario.INDETERMINATE_RETRY_MAX + 1
    assert not _rejections()


async def _start_tolerant(settings):
    """Like _start, but a request at the start boundary may already be failing: only the boot path is exercised."""
    from src.services import runtime
    from src.services.interactive_scenario import resolve_interactive_scenario
    from tests.test_services.test_interactive_scenario import DAY

    run = resolve_interactive_scenario(settings, start_date=DAY)
    rt = runtime.get_runtime(interactive=run)
    await run.settle_startup(rt)
    if rt.plan is None and not run.failed:
        from src.models.events import StationEvent

        await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=run.start), rt)
    rt.start_interactive_clock()
    return rt


async def test_startup_retry_loop_is_bounded(scenario_settings, monkeypatch):  # noqa: F811
    from src.services.interactive_scenario import resolve_interactive_scenario
    from tests.test_services.test_interactive_scenario import DAY

    run = resolve_interactive_scenario(scenario_settings, start_date=DAY)
    rounds = []

    async def stuck(rt):  # e.g. interaction frozen / safety pending: returns without progress
        rounds.append(1)
        run._retries = 1

    monkeypatch.setattr(run, "settle_due", stuck)
    monkeypatch.setattr(run, "due", lambda now: True)

    class Rt:
        class simulator:  # noqa: N801
            now = run.start

    await run.settle_startup(Rt())
    assert len(rounds) == interactive_scenario.INDETERMINATE_RETRY_MAX + 2
