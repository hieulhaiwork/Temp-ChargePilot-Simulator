"""G7.4A: exercise real PostgreSQL scope and fencing before product cutover."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from scripts.pg_test_schema import alembic_config
from scripts.seed_catalog import load_manifest, load_tariff_manifest
from src.db.session import make_engine
from src.models.decision_trace import DecisionTraceSummary
from src.models.events import EventType, StationEvent
from src.services import catalog, repository
from tests.test_db.test_migrations import _proposal_row
from tests.test_services.test_repository import _approval, _booking, _decision, _notification, _plan, _user

NOW = datetime(2026, 11, 23, 8, tzinfo=UTC)


@pytest.fixture
def scope_url(fresh_pg_url, monkeypatch):
    schema = parse_qs(urlparse(fresh_pg_url).query)["options"][0].split("=")[1]
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    command.upgrade(alembic_config(fresh_pg_url), "head")
    repository.seed_vehicle_catalog(fresh_pg_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(fresh_pg_url, load_tariff_manifest(), test_schema=True)
    return fresh_pg_url


def claim(url, run_id, *, reuse=False):
    return repository.claim_interactive_run(url, run_id, reference_at=NOW, test_schema=True, allow_reuse=reuse)


def booking_for(owner, code, model, snapshot):
    booking = _booking(code, owner)
    request = booking.request.model_copy(update={"vehicle_model": model})
    from src.services.energy import estimate_energy

    energy = estimate_energy(snapshot.get(model), request.soc_now, request.soc_target)
    return booking.model_copy(update={"request": request, "energy": energy, "vehicle_pin": snapshot.pin(model)})


def test_two_runs_share_accounts_but_not_operations(scope_url):
    from src.models.station import LoadPoint

    owner = "res-a"
    first = claim(scope_url, "scope-first")
    first.activate()
    repository.init(scope_url, scope=first.scope)
    repository.upsert_user(_user())
    # Persist using the real pinned model, not synthetic legacy data.
    catalog.attach_run_catalog(first.snapshot)
    try:
        car = repository.add_owned_vehicle(owner, first.snapshot.pin("VF3").model_id, "Persistent car", True)
        a = booking_for(owner, "scope-booking-a", "VINFAST_VF3_P001", first.snapshot)
        a = a.model_copy(update={"request": a.request.model_copy(update={"owned_vehicle_id": car.vehicle_id})})
        repository.save_booking(a, idempotency_key="same", request_hash="hash")
        repository.save_plan(_plan(1))
        repository.append_load_point(LoadPoint(timestamp=NOW, total_power_kw=1, power_limit_kw=10))
        approval = _approval()
        repository.save_approval(approval)
        repository.append_decision(_decision(True))
        repository.add_notification(owner, _notification("scope-notice"))
        repository.append_event(StationEvent(event_id="scope-event", type=EventType.TICK, occurred_at=NOW))
        trace = DecisionTraceSummary(
            correlation_id="scope-trace",
            decided_at=NOW,
            trigger="tick",
            policy_id="M3a",
            policy_version="1",
            schedule_version=1,
        )
        payload = {"booking_ids": [a.booking_id]}
        repository.save_decision_trace(trace, payload)
        assert repository.get_full_decision_trace(trace.correlation_id) == payload
        assert repository.list_full_decision_traces(NOW, NOW + timedelta(hours=1), booking_id=a.booking_id) == [payload]
    finally:
        catalog.detach_run_catalog(first.snapshot)
        repository.dispose()
        first.close(failed=False)
    second = claim(scope_url, "scope-second", reuse=True)
    second.activate()
    repository.init(scope_url, scope=second.scope)
    catalog.attach_run_catalog(second.snapshot)
    try:
        assert repository.get_user(owner).user_id == owner
        assert repository.list_owned_vehicles(owner) == [car]
        assert repository.get_booking(a.booking_id) is None
        assert repository.booking_id_exists(a.booking_id)
        assert repository.find_idempotent("same", owner, "hash") is None
        assert repository.latest_plan() is None
        assert repository.get_approval(approval.approval_id) is None
        assert repository.list_approvals() == []
        assert repository.list_decisions() == []
        assert repository.list_notifications(owner) == []
        assert repository.mark_notification_read("scope-notice", owner) is None
        assert repository.list_events() == []
        assert repository.get_decision_trace(trace.correlation_id) is None
        assert repository.get_full_decision_trace(trace.correlation_id) is None
        assert repository.list_full_decision_traces(NOW, NOW + timedelta(hours=1), booking_id=a.booking_id) == []
        assert repository.list_load_points(NOW) == []
        b = booking_for(owner, "scope-booking-b", "VINFAST_VF3_P001", second.snapshot)
        b = b.model_copy(update={"request": b.request.model_copy(update={"owned_vehicle_id": car.vehicle_id})})
        repository.save_booking(b, idempotency_key="same", request_hash="hash")
        repository.save_plan(_plan(1))
        repository.append_load_point(LoadPoint(timestamp=NOW, total_power_kw=2, power_limit_kw=10))
        assert repository.list_bookings(owner) == [b]
        assert repository.find_idempotent("same", owner, "hash") == b
        assert repository.list_load_points(NOW)[0].total_power_kw == 2
        assert repository.get_plan(1) is not None
        # Even an accidentally supplied old global booking identity cannot overwrite history.
        with pytest.raises((ValueError, IntegrityError)):
            repository.save_booking(b.model_copy(update={"booking_id": a.booking_id}))
        engine = make_engine(scope_url)
        try:
            with engine.connect() as conn:
                for table in ("bookings", "schedule_plans", "load_points", "idempotency_keys"):
                    assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 2
                assert conn.scalar(text("SELECT count(*) FROM users")) == 1
                assert conn.scalar(text("SELECT count(*) FROM owned_vehicles")) == 1
                assert conn.scalar(text("SELECT count(DISTINCT owned_vehicle_id) FROM bookings")) == 1
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text("UPDATE bookings SET run_id='scope-second' WHERE booking_id='scope-booking-a'"))
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text("UPDATE schedule_plans SET strategy='B0' WHERE run_id='scope-first'"))
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text("UPDATE runs SET owner_fence='changed' WHERE run_id='scope-second'"))
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text("UPDATE runs SET status='active' WHERE run_id='scope-first'"))
            with pytest.raises(IntegrityError), Session(engine) as session:
                forged = _proposal_row("forged", a.booking_id, owner, "proposed")
                forged.run_id = second.scope.run_id
                session.add(forged)
                session.commit()
        finally:
            engine.dispose()
    finally:
        catalog.detach_run_catalog(second.snapshot)
        repository.dispose()
        second.close(failed=False)


def test_lost_advisory_connection_fences_repository(scope_url):
    first = claim(scope_url, "lost")
    first.activate()
    repository.init(scope_url, scope=first.scope)
    first._connection.close()
    first._engine.dispose()
    try:
        with pytest.raises(RuntimeError, match="ownership lost"):
            repository.list_bookings()
        with pytest.raises(RuntimeError, match="ownership lost"):
            repository.ping()
    finally:
        repository.dispose()
    next_run = claim(scope_url, "recovered", reuse=True)
    try:
        engine = make_engine(scope_url)
        try:
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT status FROM runs WHERE run_id='lost'")) == "failed"
        finally:
            engine.dispose()
    finally:
        next_run.close(failed=True)


def test_nonempty_0008_migration_refuses_without_altering_data(fresh_pg_url):
    cfg = alembic_config(fresh_pg_url)
    command.upgrade(cfg, "0008")
    engine = make_engine(fresh_pg_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (user_id,email,role,display_name,consent,created_at) VALUES ('old','old@example.invalid','resident','Old','{}'::jsonb,now())"
                )
            )
        with pytest.raises(ValueError, match="unused operational checkpoint"):
            command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0008"
            assert conn.scalar(text("SELECT count(*) FROM users")) == 1
    finally:
        engine.dispose()
