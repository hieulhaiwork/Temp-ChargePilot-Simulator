"""Actual PG publication and run pin integration, never a mock database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import Barrier
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from scripts.pg_test_schema import alembic_config
from scripts.seed_catalog import load_manifest, load_tariff_manifest
from src.db.session import make_engine
from src.models.station import WeeklyTariff
from src.services import catalog, repository
from src.services.battle_service import BattleRequest, run_battle
from src.services.demo_trace_service import TraceRevision
from tests.factories import NOW


@pytest.fixture
def tariff_db(fresh_pg_url, monkeypatch):
    schema = parse_qs(urlparse(fresh_pg_url).query)["options"][0].removeprefix("-csearch_path=")
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    command.upgrade(alembic_config(fresh_pg_url), "head")
    repository.seed_vehicle_catalog(fresh_pg_url, load_manifest(), test_schema=True)
    return fresh_pg_url


def test_missing_and_wrong_date_leave_no_claim(tariff_db):
    with pytest.raises(ValueError, match="effective tariff"):
        repository.claim_interactive_run(tariff_db, "missing", reference_at=NOW, test_schema=True)
    tariff = load_tariff_manifest()
    assert repository.publish_tariff_version(tariff_db, tariff, test_schema=True) == (1, tariff.content_hash)
    assert repository.publish_tariff_version(tariff_db, tariff, test_schema=True) == (0, tariff.content_hash)
    with pytest.raises(ValueError, match="effective tariff"):
        repository.claim_interactive_run(
            tariff_db, "early", reference_at=datetime(2026, 10, 31, tzinfo=UTC), test_schema=True
        )
    engine = make_engine(tariff_db)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM runs")) == 0
            assert conn.scalar(text("SELECT count(*) FROM run_vehicle_revisions")) == 0
            assert conn.scalar(text("SELECT count(*) FROM tariff_periods")) == 26
    finally:
        engine.dispose()


def test_concurrent_publications_reject_overlapping_version(tariff_db):
    first = load_tariff_manifest()
    other = WeeklyTariff.model_validate({**first.definition(), "version": "overlap"})
    gate = Barrier(2)

    def publish(version):
        gate.wait(timeout=5)
        try:
            return repository.publish_tariff_version(tariff_db, version, test_schema=True)
        except ValueError as exc:
            assert "overlap" in str(exc)
            return None

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(publish, (first, other)))
    assert sum(r is not None for r in results) == 1
    engine = make_engine(tariff_db)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM tariff_versions WHERE status='published'")) == 1
            assert conn.scalar(text("SELECT count(*) FROM tariff_periods")) == 26
    finally:
        engine.dispose()


def test_pin_remains_old_even_when_successor_published(tariff_db):
    first = WeeklyTariff.model_validate({**load_tariff_manifest().definition(), "effective_to": "2026-12-01"})
    repository.publish_tariff_version(tariff_db, first, test_schema=True)
    claim = repository.claim_interactive_run(tariff_db, "pinned", reference_at=NOW, test_schema=True)
    claim.activate()
    engine = make_engine(tariff_db)
    try:
        successor_data = {
            **first.definition(),
            "version": "2026-12-01-test",
            "effective_from": "2026-12-01",
            "effective_to": None,
        }
        for p in successor_data["periods"]:
            p["price_per_kwh"] = 9999
        successor = WeeklyTariff.model_validate(successor_data)
        assert repository.publish_tariff_version(tariff_db, successor, test_schema=True)[0] == 1
        assert claim.tariff.reference_date == NOW.date()
        assert claim.tariff.price_at(datetime(2026, 12, 2, 12, tzinfo=UTC)) == 4212
        for statement in (
            "UPDATE tariff_periods SET price_per_kwh=1",
            "UPDATE tariff_versions SET content_hash='bad'",
            "DELETE FROM tariff_periods",
            "UPDATE runs SET tariff_digest='bad'",
            "UPDATE runs SET tariff_manifest='{}'::jsonb",
        ):
            with pytest.raises(IntegrityError) as exc, engine.begin() as conn:
                conn.execute(text(statement))
            assert exc.value.orig.sqlstate == "23514"
        with engine.connect() as conn:
            assert conn.execute(text("SELECT tariff_version_id,tariff_digest FROM runs")).one() == (
                first.version_id,
                first.content_hash,
            )
            assert conn.scalar(text("SELECT count(*) FROM tariff_versions")) == 2
    finally:
        engine.dispose()
        claim.close(failed=False)


@pytest.mark.parametrize("product_vehicle_catalog", [datetime(2026, 11, 29, 10, 30, tzinfo=UTC)], indirect=True)
async def test_product_api_battle_and_trace_share_sunday_pin(product_vehicle_catalog):
    import json

    from src.llm_chat.tools.charging import get_tariff_info
    from src.main import app

    claim, _ = product_vehicle_catalog
    tariff = claim.tariff
    assert tariff.reference_date == date(2026, 11, 29)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tariff")
        assert response.status_code == 200
        meta = response.json()
        assert meta["version_id"] == tariff.version_id and meta["content_hash"] == tariff.content_hash
        assert len(meta["periods"]) == 26 and meta["catalog_source"] == "postgresql-pinned"
        for at, expected in [("2026-11-29T10:30:00Z", 2700), ("2026-11-30T10:30:00Z", 4212)]:
            quote = await client.get("/api/v1/tariff/at", params={"at": at})
            assert quote.status_code == 200
            assert quote.json()["price_vnd_per_kwh"] == expected
        assert (await client.get("/api/v1/tariff/at", params={"at": "2026-11-29T17:30:00"})).status_code == 422
    assert (
        json.loads(get_tariff_info.invoke({"time_hhmm": "17:30", "date_iso": "2026-11-29"}))[
            "queried_price_vnd_per_kwh"
        ]
        == 2700
    )
    before = repository.list_bookings()
    battle = run_battle(
        BattleRequest(scenario_id="hybrid_evening", left_policy_id="B0", right_policy_id="M3a"), TraceRevision("a" * 40)
    )
    assert repository.list_bookings() == before
    for bundle in (battle["left"], battle["right"]):
        assert bundle["tariff"]["version"]["version_id"] == tariff.version_id
        frames = bundle["frames"]
        assert datetime.fromisoformat(frames[0]["stationNowIso"]).date() == tariff.reference_date
        cost = 0.0
        for frame in frames[:-1]:
            instant = datetime.fromisoformat(frame["stationNowIso"])
            assert frame["tariffPriceVndPerKwh"] == tariff.price_at(instant)
            cost += frame["gridInputKw"] / 60 * frame["tariffPriceVndPerKwh"]
        assert round(cost) == bundle["finalKpis"]["energyCostVnd"]
    assert battle["left"]["provenance"]["tariffHash"] == battle["right"]["provenance"]["tariffHash"]


@pytest.mark.parametrize("product_vehicle_catalog", [datetime(2026, 11, 29, 10, 30, tzinfo=UTC)], indirect=True)
async def test_quote_and_ai4_cost_are_grid_based_on_sunday(product_vehicle_catalog):
    from datetime import time, timedelta
    from zoneinfo import ZoneInfo

    from src.models.charging import ChargeMode, ChargeRequest
    from src.models.events import EventType, StationEvent
    from src.services import admission, charging_service, control_loop
    from src.services.copilot import capture_atomic_snapshot, run_sandbox_branch
    from src.services.experiment import resolve_experiment
    from src.services.runtime import build_sim_runtime, visit_of

    claim, _ = product_vehicle_catalog
    config = catalog.load_station_config()
    start = datetime.combine(claim.tariff.reference_date, time(17, 30), tzinfo=ZoneInfo(config.timezone))
    scenario = catalog.load_scenario("hybrid_evening").model_copy(update={"start_time": time(17, 30)})
    rt = build_sim_runtime(scenario, "M3a", config, claim.tariff, start)
    request = ChargeRequest(
        vehicle_model="VINFAST_VF8_P001",
        soc_now=50,
        soc_target=52,
        mode=ChargeMode.WALK_IN,
        deadline=start + timedelta(minutes=45),
        zone="AC",
    )
    candidate = charging_service._hypothetical(rt, request, "fixture-res", "tariff-cost")
    original = rt.simulator.snapshot_physics_state()
    quoted = await admission.evaluate(rt, candidate)
    assert rt.simulator.snapshot_physics_state() == original
    assert quoted.completed and quoted.delivered_kwh > 0
    assert quoted.cost_vnd == round(quoted.delivered_kwh / config.power_conversion_efficiency * 2700)
    rt.store.save_booking(candidate)
    rt.simulator.upsert_vehicle(visit_of(candidate, start))
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=start), rt)
    snapshot = await capture_atomic_snapshot(rt, horizon_minutes=45)
    branch = await run_sandbox_branch(snapshot)
    assert branch.status == "completed" and branch.outcome_ledger.horizon_grid_input_kwh > 0
    assert branch.outcome_ledger.horizon_energy_cost_vnd == pytest.approx(
        branch.outcome_ledger.horizon_grid_input_kwh * 2700, abs=0.03
    )
    assert round(branch.outcome_ledger.horizon_energy_cost_vnd) == quoted.cost_vnd
    experiment = resolve_experiment(rt)
    assert experiment.tariff_version["version_id"] == claim.tariff.version_id
    assert snapshot.experiment.tariff_version == experiment.tariff_version
    assert snapshot.envelope.tariff_sha256 == experiment.tariff_sha256
    assert snapshot.recompute_digest() == snapshot.envelope.snapshot_digest
