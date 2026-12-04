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
        repository.claim_interactive_run(url, "unseeded", test_schema=True)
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


async def test_booking_alias_idempotency_and_live_physics_use_pinned_revision(product_vehicle_catalog):
    claim, url = product_vehicle_catalog
    repository.init(url)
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
        now = runtime.get_runtime().clock()
        request = ChargeRequest(
            vehicle_model="VF3",
            soc_now=20,
            soc_target=50,
            mode=ChargeMode.WALK_IN,
            deadline=now + timedelta(hours=2),
            zone="DC",
        )
        quote = charging_service.quote(request, "fixture-res")
        assert quote.feasible
        assert quote.vehicle_pin == claim.snapshot.pin("VINFAST_VF3_P001")
        result = await charging_service.book(request, "fixture-res", idempotency_key="canonical-alias-fixture")
        same = await charging_service.book(
            request.model_copy(update={"vehicle_model": "VINFAST_VF3_P001"}),
            "fixture-res",
            idempotency_key="canonical-alias-fixture",
        )
        assert result.booking_id == same.booking_id
        assert same.request.vehicle_model == "VINFAST_VF3_P001"
        assert same.vehicle_pin == quote.vehicle_pin
        assert repository.get_booking(same.booking_id).vehicle_pin == quote.vehicle_pin
        rt = runtime.get_runtime()
        assert rt.simulator.adapter.dc_model.profiles[same.booking_id].model == "VF3"

        from src.db.session import get_engine

        statements = []
        engine = get_engine()

        def observe(_conn, _cursor, statement, *_args):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", observe)
        try:
            fork = rt.simulator.fork()
            assert (
                fork.adapter.dc_model.profiles[same.booking_id]
                == rt.simulator.adapter.dc_model.profiles[same.booking_id]
            )
            assert runtime.visit_of(same, now).curve_id == "vf3_synthetic_v0_1"
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        assert statements == []

        with pytest.raises(IntegrityError) as err, engine.begin() as conn:
            conn.execute(text("UPDATE bookings SET model_revision_id = NULL"))
        assert err.value.orig.diag.constraint_name == "ck_bookings_vehicle_pin_payload"
        assert catalog.get_vehicle("VF3").content_hash == same.vehicle_pin.content_hash
    finally:
        repository.dispose()
