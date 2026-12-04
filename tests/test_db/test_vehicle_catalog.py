"""PostgreSQL catalog provisioning, pinning and request-bound provenance."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from scripts.pg_test_schema import alembic_config
from scripts.seed_catalog import load_manifest
from src.db.session import make_engine
from src.models.charging import ChargeMode, ChargeRequest
from src.models.control import Role
from src.models.identity import UserRecord
from src.services import catalog, charging_service, repository, runtime
from tests.factories import NOW


@pytest.fixture
def empty_catalog_db(fresh_pg_url, monkeypatch):
    schema = parse_qs(urlparse(fresh_pg_url).query)["options"][0].removeprefix("-csearch_path=")
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    command.upgrade(alembic_config(fresh_pg_url), "head")
    return fresh_pg_url


def test_unseeded_run_refuses_atomically(empty_catalog_db):
    url = empty_catalog_db
    with pytest.raises(ValueError, match="Empty catalog"):
        repository.claim_interactive_run(url, "unseeded", reference_at=NOW, test_schema=True)
    engine = make_engine(url)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM runs")) == 0
            assert conn.scalar(text("SELECT count(*) FROM run_vehicle_revisions")) == 0
    finally:
        engine.dispose()


def test_concurrent_seed_is_idempotent_and_does_not_overwrite(empty_catalog_db):
    url = empty_catalog_db
    entries = load_manifest()
    barrier = Barrier(2)

    def seed(_):
        barrier.wait(timeout=5)
        try:
            return repository.seed_vehicle_catalog(url, entries, test_schema=True)
        except ValueError as exc:
            assert "in use" in str(exc)
            return None

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(seed, range(2)))
    assert sum(result[0] for result in outcomes if result is not None) == 3
    inserted, digest = repository.seed_vehicle_catalog(url, entries, test_schema=True)
    assert inserted == 0
    assert all(result[1] == digest for result in outcomes if result is not None)

    changed = entries[0].model_copy(update={"source": "changed provenance", "content_hash": None})
    with pytest.raises(ValueError, match="conflicts"):
        repository.seed_vehicle_catalog(url, [changed, *entries[1:]], test_schema=True)
    assert repository.seed_vehicle_catalog(url, entries, test_schema=True) == (0, digest)


def test_invalid_curve_does_not_seed_any_model(empty_catalog_db):
    entries = load_manifest()
    bad = entries[-1].model_copy(update={"curve_version": "9.9", "content_hash": None})
    with pytest.raises(ValueError, match="Unsupported DC curve"):
        repository.seed_vehicle_catalog(empty_catalog_db, [*entries[:-1], bad], test_schema=True)
    engine = make_engine(empty_catalog_db)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM vehicle_models")) == 0
    finally:
        engine.dispose()


def test_published_revision_and_run_pins_are_immutable(product_vehicle_catalog):
    claim, url = product_vehicle_catalog
    engine = make_engine(url)
    from src.services.vehicle_catalog import CatalogSnapshot

    seed = CatalogSnapshot(load_manifest()).provenance(0.98)
    pinned = claim.snapshot.provenance(0.98)
    assert seed.content_sha256 == pinned.content_sha256
    assert seed.revisions == pinned.revisions
    assert seed.source == "canonical-seed" and pinned.source == "postgresql-pinned"
    assert seed.manifest_sha256 != pinned.manifest_sha256
    try:
        for statement, constraint in (
            ("UPDATE vehicle_model_revisions SET max_ac_power_kw=19", "ck_vehicle_model_revisions_immutable_published"),
            ("UPDATE vehicle_models SET model_code='VINFAST_CAR_P009'", "ck_vehicle_models_immutable_identity"),
            ("DELETE FROM run_vehicle_revisions", "ck_run_vehicle_revisions_immutable_pin"),
            ("UPDATE runs SET catalog_digest='different'", "ck_runs_immutable_vehicle_manifest"),
        ):
            with pytest.raises(IntegrityError) as err, engine.begin() as conn:
                conn.execute(text(statement))
            assert err.value.orig.sqlstate == "23514"
            assert err.value.orig.diag.constraint_name == constraint
        with engine.begin() as conn:
            conn.execute(text("UPDATE vehicle_model_revisions SET status='retired'"))
            conn.execute(text("UPDATE vehicle_models SET status='retired'"))
        assert len(claim.snapshot.specs()) == 3
        assert claim.snapshot.get("VF3").vehicle_model == "VINFAST_VF3_P001"
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM run_vehicle_revisions")) == 3
            assert conn.scalar(text("SELECT catalog_digest FROM runs")) == claim.snapshot.digest
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("alias", "canonical", "profile", "curve"),
    [
        ("VF3", "VINFAST_VF3_P001", "VF3", "vf3_synthetic_v0_1"),
        ("VF8_NEW_2026", "VINFAST_VF8_P001", "VF8_NEW_2026", "vf8_shape_proxy_v0_1"),
        ("VF9_123", "VINFAST_VF9_P001", "VF9_123", "simolin_2025_generic"),
    ],
)
async def test_booking_alias_idempotency_and_live_physics_use_pinned_revision(
    product_vehicle_catalog, alias, canonical, profile, curve, monkeypatch
):
    claim, url = product_vehicle_catalog
    repository.init(url)
    monkeypatch.setattr(runtime, "_live_clock", lambda _config: lambda: NOW)
    try:
        repository.upsert_user(
            UserRecord(
                user_id="fixture-res",
                email="res@example.invalid",
                role=Role.RESIDENT,
                display_name="Fixture",
                created_at=NOW,
            )
        )
        car = repository.add_owned_vehicle("fixture-res", claim.snapshot.pin(canonical).model_id, "Test car", True)
        now = runtime.get_runtime().clock()
        request = ChargeRequest(
            owned_vehicle_id=car.vehicle_id,
            vehicle_model=alias,
            soc_now=20,
            soc_target=50,
            mode=ChargeMode.WALK_IN,
            deadline=now + timedelta(hours=2),
            zone="DC",
        )
        quote = charging_service.quote(request, "fixture-res")
        assert quote.feasible
        assert quote.vehicle_pin == claim.snapshot.pin(canonical)
        result = await charging_service.book(request, "fixture-res", idempotency_key="canonical-alias-fixture")
        same = await charging_service.book(
            request.model_copy(update={"vehicle_model": canonical}),
            "fixture-res",
            idempotency_key="canonical-alias-fixture",
        )
        assert result.booking_id == same.booking_id
        assert same.request.vehicle_model == canonical
        assert same.vehicle_pin == quote.vehicle_pin
        assert repository.get_booking(same.booking_id).vehicle_pin == quote.vehicle_pin
        rt = runtime.get_runtime()
        assert rt.simulator.adapter.dc_model.profiles[same.booking_id].model == profile

        from src.db.session import get_engine

        with get_engine().connect() as conn:
            assert conn.execute(text("SELECT current_database(), current_user")).one() == (
                "chargepilot_test",
                "chargepilot_test",
            )
            assert (
                conn.scalar(text("SELECT current_schema()"))
                == parse_qs(urlparse(url).query)["options"][0].split("=")[1]
            )
            row = conn.execute(
                text("SELECT vehicle_run_id, model_revision_id FROM bookings WHERE booking_id=:bid"),
                {"bid": same.booking_id},
            ).one()
            assert tuple(row) == (claim.run_id, quote.vehicle_pin.model_revision_id)
        statements = []
        engine = get_engine()

        def observe(_conn, _cursor, statement, *_args):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", observe)
        try:
            from src.models.events import EventType, StationEvent
            from src.services import control_loop
            from src.services.experiment import resolve_experiment

            fork = runtime.fork_runtime(rt, [same])
            # Boundary read of pending approvals and two owner-fence validations are expected.
            # No catalog query, write, or per-candidate SQL.
            assert len([sql for sql in statements if "approvals" in sql.lower()]) == 1
            assert len([sql for sql in statements if "pg_locks" in sql.lower()]) == 2
            assert all(
                ("approvals" in sql.lower() or "pg_locks" in sql.lower()) and sql.lstrip().upper().startswith("SELECT")
                for sql in statements
            )
            statements.clear()
            before = rt.simulator.snapshot_physics_state()
            assert fork.simulator.adapter.dc_model is not rt.simulator.adapter.dc_model
            assert fork.simulator.adapter.dc_model.profiles == rt.simulator.adapter.dc_model.profiles
            assert runtime.visit_of(same, now).curve_id == curve
            assert resolve_experiment(fork).fingerprint == resolve_experiment(rt).fingerprint
            await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=now), fork)
            fork.simulator.step(1)
            assert rt.simulator.snapshot_physics_state() == before
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        assert statements == []

        with pytest.raises(IntegrityError) as err, engine.begin() as conn:
            conn.execute(text("UPDATE bookings SET model_revision_id = NULL"))
        assert err.value.orig.diag.constraint_name == "ck_bookings_vehicle_pin_payload"
        # Other-run or mismatched model/revision cannot be persisted even with the same user.
        for statement in (
            "UPDATE bookings SET vehicle_run_id = 'different-run'",
            "UPDATE bookings SET model_revision_id = '00000000000000000000000000000000'",
        ):
            with pytest.raises(IntegrityError) as mismatch, engine.begin() as conn:
                conn.execute(text(statement))
            assert mismatch.value.orig.sqlstate in {"23514", "23503"}
        assert repository.get_booking(same.booking_id).vehicle_pin == same.vehicle_pin
        assert catalog.get_vehicle(alias).content_hash == same.vehicle_pin.content_hash

        from src.models.api import BookingChangeRequest
        from src.models.charging import BookingStatus
        from src.services.errors import DomainError

        with pytest.raises(DomainError):
            await charging_service.cancel(same.booking_id, "not-owner")
        changed = await charging_service.change(same.booking_id, BookingChangeRequest(soc_target=55), "fixture-res")
        assert changed.vehicle_pin == same.vehicle_pin
        assert repository.get_booking(same.booking_id).request.soc_target == 55
        cancelled = await charging_service.cancel(same.booking_id, "fixture-res")
        assert cancelled.status == BookingStatus.CANCELLED
        assert repository.get_booking(same.booking_id).vehicle_pin == same.vehicle_pin
    finally:
        repository.dispose()
