"""Real PostgreSQL claim and startup guards for the G7.1 isolated checkpoint."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from sqlalchemy import select, text

from scripts.pg_test_schema import alembic_config
from scripts.seed_catalog import load_manifest, load_tariff_manifest
from src.db.session import make_engine
from src.db.tables import RunRow
from src.services import repository


@pytest.fixture
def claim_url(monkeypatch, fresh_pg_url):
    schema = parse_qs(urlparse(fresh_pg_url).query)["options"][0].split("=")[1]
    monkeypatch.setenv("G7_TEST_SCHEMA", schema)
    return fresh_pg_url


def test_unmigrated_and_wrong_head_are_rejected(claim_url):
    with pytest.raises(ValueError, match="migrate"):
        repository.claim_interactive_run(
            claim_url, "new", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
        )
    command.upgrade(alembic_config(claim_url), "head")
    repository.seed_vehicle_catalog(claim_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(claim_url, load_tariff_manifest(), test_schema=True)
    engine = make_engine(claim_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num='0005'"))
        with pytest.raises(ValueError, match="Alembic head"):
            repository.claim_interactive_run(
                claim_url, "new", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
            )
    finally:
        engine.dispose()


def test_preprovisioned_account_is_not_erased(claim_url):
    command.upgrade(alembic_config(claim_url), "head")
    repository.seed_vehicle_catalog(claim_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(claim_url, load_tariff_manifest(), test_schema=True)
    engine = make_engine(claim_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (user_id,email,role,display_name,consent,created_at) "
                    "VALUES ('old','old@example.invalid','resident','Old','{}'::jsonb,now())"
                )
            )
        claim = repository.claim_interactive_run(
            claim_url, "new", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
        )
        try:
            with engine.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 1
                assert conn.execute(text("SELECT count(*) FROM runs")).scalar_one() == 1
        finally:
            claim.close(failed=False)
    finally:
        engine.dispose()


def test_concurrent_claims_and_crash_cannot_reuse_database(claim_url):
    command.upgrade(alembic_config(claim_url), "head")
    repository.seed_vehicle_catalog(claim_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(claim_url, load_tariff_manifest(), test_schema=True)
    barrier = Barrier(2)

    def claim(run_id):
        barrier.wait(timeout=5)
        try:
            return repository.claim_interactive_run(
                claim_url, run_id, reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
            )
        except ValueError as exc:
            assert "tiến trình sở hữu" in str(exc) or "đã được dùng" in str(exc)
            return None

    with ThreadPoolExecutor(2) as executor:
        claims = list(executor.map(claim, ("run-a", "run-b")))
    assert sum(c is not None for c in claims) == 1
    owner = next(c for c in claims if c is not None)
    engine = make_engine(claim_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(select(RunRow.run_id, RunRow.status)).one() == (owner.run_id, "created")
        # Abrupt physical disconnection before seed/status update simulates process loss.
        owner._connection.close()
        owner._engine.dispose()
        with pytest.raises(ValueError, match="đã được dùng"):
            repository.claim_interactive_run(
                claim_url, "run-c", reference_at=datetime(2026, 11, 23, tzinfo=UTC), test_schema=True
            )
    finally:
        engine.dispose()


def test_test_bypass_rejects_unrelated_url_before_connecting(monkeypatch):
    monkeypatch.setenv("G7_TEST_SCHEMA", "cp_test_" + "a" * 32)
    with pytest.raises(ValueError, match="dedicated test database"):
        repository.validate_test_startup("postgresql://unrelated:secret@invalid.invalid/other")


@pytest.mark.parametrize("mode", ["production", "development"])
async def test_noninteractive_nonfixture_lifespan_rejects_before_seed(monkeypatch, mode):
    from src.config import get_settings
    from src.main import app, lifespan
    from src.services import auth

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", mode)
    monkeypatch.setattr(settings, "interactive_scenario", "")
    monkeypatch.setattr(settings, "g7_isolated_checkpoint", True)

    def must_not_seed():
        pytest.fail("Blocked startup must not seed")

    monkeypatch.setattr(auth, "ensure_seed_users", must_not_seed)
    with pytest.raises(ValueError, match="G7.1"):
        async with lifespan(app):
            pytest.fail("Blocked startup")


@pytest.mark.parametrize("provider", [None, "synthetic_taper_v1", "missing"])
async def test_invalid_product_provider_preflight_prevents_claim(monkeypatch, claim_url, provider):
    from dataclasses import replace

    from src.config import get_settings
    from src.main import app, lifespan
    from src.models.station import PlanningPolicyConfig
    from src.services import catalog, runtime
    from src.services.interactive_scenario import resolve_interactive_inputs

    command.upgrade(alembic_config(claim_url), "head")
    repository.seed_vehicle_catalog(claim_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(claim_url, load_tariff_manifest(), test_schema=True)
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", claim_url)
    monkeypatch.setattr(settings, "g7_isolated_checkpoint", True)
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "control_loop_enabled", True)
    monkeypatch.setattr(settings, "interactive_scenario", "typical_day")
    monkeypatch.setattr(settings, "interactive_run_id", "preflight-test")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    valid = resolve_interactive_inputs(settings)
    config = valid.config.model_copy(
        update={"planning": PlanningPolicyConfig(dc_charging_model=provider) if provider is not None else None}
    )
    import src.main as main

    monkeypatch.setattr(main, "resolve_interactive_inputs", lambda _settings: replace(valid, config=config))
    engine = make_engine(claim_url)
    try:
        with pytest.raises(ValueError, match="vinfast_profiles_v0_1"):
            async with lifespan(app):
                pytest.fail("Invalid provider startup must not yield")
        with engine.connect() as conn:
            for table in ("runs", "run_vehicle_revisions", "bookings", "users"):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        monkeypatch.setattr(main, "resolve_interactive_inputs", resolve_interactive_inputs)
        async with lifespan(app):
            assert runtime.get_runtime().simulator.dc_model_name == "vinfast_profiles_v0_1"
            assert catalog.current_vehicle_catalog().run_id == "preflight-test"
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT status FROM runs")) == "stopped"
    finally:
        engine.dispose()


async def test_live_checkpoint_denies_remote_or_forwarded_http_and_ws(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from src.main import G7LocalCheckpointMiddleware, app

    monkeypatch.setattr(app.state, "g7_checkpoint_local", True, raising=False)
    for addr, headers, status in (
        ("127.0.0.1", {}, 200),
        ("192.0.2.1", {}, 403),
        ("127.0.0.1", {"X-Forwarded-For": "192.0.2.1"}, 403),
    ):
        transport = ASGITransport(app=app, client=(addr, 1234))
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            assert (await client.get("/health", headers=headers)).status_code == status

    messages = []

    async def send(message):
        messages.append(message)

    async def must_not_reach_app(*args):
        pytest.fail("Remote websocket reached application")

    await G7LocalCheckpointMiddleware(must_not_reach_app)(
        {"type": "websocket", "app": app, "client": ("192.0.2.1", 1234), "headers": []},
        None,
        send,
    )
    assert messages == [{"type": "websocket.close", "code": 1008}]


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:password@db.invalid/pg",
        "postgresql://user:password@localhost/pg?host=db.invalid",
        "postgresql://user:password@localhost/pg?dbname=other",
        "postgresql://user:password@localhost/pg?options=-csearch_path%3Dother",
        "postgresql://user:password@localhost/chargepilot_test",
    ],
)
def test_checkpoint_rejects_remote_redirected_or_test_db_before_connecting(url):
    with pytest.raises(ValueError, match="single local loopback"):
        repository.claim_interactive_run(url, "not-allowed", reference_at=datetime(2026, 11, 23, tzinfo=UTC))
