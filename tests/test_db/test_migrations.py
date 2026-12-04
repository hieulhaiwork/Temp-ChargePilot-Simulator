"""Migration Alembic phải khớp src/db/tables.py, và các ràng buộc mức DB phải có hiệu lực thật (ADR-005)."""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from src.db import tables
from src.db.base import Base
from src.db.session import make_engine

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 16, 19, 0, tzinfo=timezone(timedelta(hours=7)))


def _alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture
def migrated_engine(fresh_pg_url):
    url = fresh_pg_url
    command.upgrade(_alembic_config(url), "head")
    engine = make_engine(url)
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO runs (run_id,single_use_slot,owner_fence,status,created_at) VALUES ('test-run',1,'fixture','active',now())"
            )
        )
    yield engine
    engine.dispose()


def test_upgrade_head_creates_every_table(migrated_engine):
    assert set(inspect(migrated_engine).get_table_names()) >= set(Base.metadata.tables)


def test_head_matches_metadata(migrated_engine):
    """Sửa tables.py mà quên viết revision → test này đỏ (docs/plan/40-database.md §7)."""
    with migrated_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)
    assert diff == [], f"Schema lệch migration — chạy `alembic revision --autogenerate`: {diff}"


def test_downgrade_to_base_removes_tables(fresh_pg_url):
    url = fresh_pg_url
    cfg = _alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    engine = make_engine(url)
    try:
        assert not set(inspect(engine).get_table_names()) & set(Base.metadata.tables)
    finally:
        engine.dispose()


def _user(user_id: str) -> tables.UserRow:
    return tables.UserRow(
        user_id=user_id,
        email=f"{user_id}@example.invalid",
        password_hash=None,
        role="resident",
        display_name="Test",
        consent={},
        created_at=NOW,
    )


def _booking(booking_id: str, resident_id: str, status: str) -> tables.BookingRow:
    return tables.BookingRow(
        run_id="test-run",
        booking_id=booking_id,
        resident_id=resident_id,
        status=status,
        mode="walk_in",
        vehicle_model="DEMO-60",
        deadline=NOW + timedelta(hours=12),
        schedule_version=0,
        created_at=NOW,
        updated_at=NOW,
        payload={},
    )


def test_one_active_booking_per_resident_is_enforced_by_database(migrated_engine):
    """Mặc định Q6: hai request đồng thời cũng không tạo được 2 booking hiệu lực cho một cư dân."""
    with Session(migrated_engine) as session:
        session.add(_user("res-1"))
        session.flush()  # không khai báo relationship ORM → tự bảo đảm user được ghi trước booking
        session.add(_booking("b1", "res-1", "confirmed"))
        session.commit()
        session.add(_booking("b2", "res-1", "queued"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_finished_booking_does_not_block_a_new_one(migrated_engine):
    with Session(migrated_engine) as session:
        session.add(_user("res-1"))
        session.flush()
        session.add(_booking("b1", "res-1", "completed"))
        session.add(_booking("b2", "res-1", "cancelled"))
        session.add(_booking("b3", "res-1", "confirmed"))
        session.commit()
        assert len(session.scalars(select(tables.BookingRow)).all()) == 3


def test_foreign_keys_are_enforced_on_postgresql(migrated_engine):
    """PostgreSQL enforces references."""
    with Session(migrated_engine) as session:
        session.add(_booking("b1", "khong-co-user", "confirmed"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_utc_datetime_roundtrip_is_timezone_aware(migrated_engine):
    """PostgreSQL TIMESTAMPTZ preserves the instant; normalize to UTC."""
    with Session(migrated_engine) as session:
        session.add(_user("res-1"))
        session.commit()
    with Session(migrated_engine) as session:
        created = session.get(tables.UserRow, "res-1").created_at
    assert created.tzinfo is not None
    assert created == NOW
    assert created.utcoffset() == timedelta(0)


def test_naive_datetime_is_rejected_on_write(migrated_engine):
    with Session(migrated_engine) as session:
        row = _user("res-1")
        row.created_at = datetime(2026, 11, 16, 19, 0)  # thiếu múi giờ
        session.add(row)
        with pytest.raises(StatementError, match="múi giờ"):
            session.commit()


@pytest.mark.parametrize("url", ["", "invalid", "sqlite:///old.db", "postgresql://db.invalid/station"])
def test_invalid_database_is_rejected_before_connecting(url):
    with pytest.raises(ValueError, match="DATABASE_URL phải là PostgreSQL"):
        make_engine(url)
    with pytest.raises(ValueError, match="DATABASE_URL phải là PostgreSQL"):
        command.upgrade(_alembic_config(url), "head", sql=True)


def test_utc_constant_used_in_tests_is_utc():
    assert NOW.astimezone(UTC).hour == 12


def _plan_row(version: int, strategy: str) -> tables.SchedulePlanRow:
    return tables.SchedulePlanRow(
        version=version,
        strategy=strategy,
        created_at=NOW,
        horizon_start=NOW,
        step_minutes=15,
        solve_time_s=None,
        payload={},
    )


def test_revision_0003_drops_plans_of_removed_lp_strategies(fresh_pg_url):
    """Phase 4 quyết định 1: lịch lưu của A–D không đọc lại được (enum đã bỏ) → 0003 xoá, lịch B0–M3b giữ nguyên."""
    url = fresh_pg_url
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0001")
    engine = make_engine(url)
    try:
        from sqlalchemy import MetaData, Table, text

        with engine.begin() as conn:
            table = Table("schedule_plans", MetaData(), autoload_with=conn)
            for version, strategy in enumerate(["A_fcfs", "A_edf", "B", "C", "D", "B0", "M3a"], start=1):
                row = _plan_row(version, strategy)
                conn.execute(table.insert().values({column.name: getattr(row, column.name) for column in table.c}))
        command.upgrade(cfg, "0008")
        with engine.connect() as conn:
            kept = sorted(conn.execute(text("SELECT strategy FROM schedule_plans")).scalars())
        assert kept == ["B0", "M3a"]
    finally:
        engine.dispose()


def test_revision_0004_preserves_legacy_trace_summary_on_upgrade_and_downgrade(fresh_pg_url):
    from sqlalchemy import text

    url = fresh_pg_url
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0003")
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO decision_traces (correlation_id, decided_at, policy_id, schedule_version, "
                    "budget_deviation_kw_max, hard_violations, closed, payload) "
                    "VALUES ('legacy', '2026-11-24 10:00:00', 'M3a', 1, 0, 0, true, :summary)"
                ),
                {"summary": '{"correlation_id":"legacy","closed":true}'},
            )
        command.upgrade(cfg, "0008")
        with engine.connect() as connection:
            summary, full = connection.execute(
                text("SELECT payload, full_payload FROM decision_traces WHERE correlation_id='legacy'")
            ).one()
            assert summary == {"correlation_id": "legacy", "closed": True} and full is None
            assert connection.execute(text("SELECT COUNT(*) FROM decision_trace_bookings")).scalar_one() == 0
        command.downgrade(cfg, "0003")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT payload FROM decision_traces")).scalar_one() == summary
            assert "full_payload" not in {col["name"] for col in inspect(connection).get_columns("decision_traces")}
    finally:
        engine.dispose()


def _proposal_row(proposal_id: str, booking_id: str, owner_id: str, status: str) -> tables.NegotiationProposalRow:
    return tables.NegotiationProposalRow(
        run_id="test-run",
        proposal_id=proposal_id,
        station_id="mvp1",
        booking_id=booking_id,
        owner_id=owner_id,
        version=1,
        status=status,
        applied=status == "applied",
        recovery_required=False,
        snapshot_id="snap-1",
        snapshot_digest="0" * 64,
        state_version=1,
        booking_version=1,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=15),
        updated_at=NOW,
        payload={},
    )


def test_one_active_proposal_per_booking_enforced_by_database(migrated_engine):
    """C10 / R03: partial unique index locks BOTH PROPOSED and APPROVED per booking."""
    with Session(migrated_engine) as session:
        session.add(_user("res-1"))
        session.flush()
        session.add(_booking("b1", "res-1", "confirmed"))
        session.flush()
        session.add(_proposal_row("neg-1", "b1", "res-1", "proposed"))
        session.commit()

        session.add(_proposal_row("neg-2", "b1", "res-1", "proposed"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        session.add(_proposal_row("neg-3", "b1", "res-1", "approved"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Terminal states never block a fresh active proposal.
        first = session.get(tables.NegotiationProposalRow, "neg-1")
        first.status = "rejected"
        session.flush()
        session.add(_proposal_row("neg-4", "b1", "res-1", "superseded"))
        session.add(_proposal_row("neg-5", "b1", "res-1", "expired"))
        session.add(_proposal_row("neg-6", "b1", "res-1", "apply_failed"))
        session.add(_proposal_row("neg-7", "b1", "res-1", "approved"))
        session.commit()

        # APPROVED also blocks another PROPOSED for the same booking.
        session.add(_proposal_row("neg-8", "b1", "res-1", "proposed"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_negotiation_consent_idempotency_unique_per_resident(migrated_engine):
    with Session(migrated_engine) as session:
        session.add(_user("res-1"))
        session.add(_user("res-2"))
        session.flush()
        session.add(_booking("b1", "res-1", "confirmed"))
        session.add(_booking("b2", "res-2", "confirmed"))
        session.flush()
        session.add(_proposal_row("neg-1", "b1", "res-1", "proposed"))
        session.add(_proposal_row("neg-2", "b2", "res-2", "proposed"))
        session.flush()
        session.add(
            tables.NegotiationConsentRow(
                run_id="test-run",
                consent_id="c1",
                proposal_id="neg-1",
                proposal_version=1,
                station_id="mvp1",
                booking_id="b1",
                resident_id="res-1",
                decision="approve",
                idempotency_key="idem-shared-key",
                request_fingerprint="a" * 64,
                recorded_at=NOW,
                payload={},
            )
        )
        # Different resident may reuse the same key string; NULL keys may repeat.
        session.add(
            tables.NegotiationConsentRow(
                run_id="test-run",
                consent_id="c2",
                proposal_id="neg-2",
                proposal_version=1,
                station_id="mvp1",
                booking_id="b2",
                resident_id="res-2",
                decision="approve",
                idempotency_key="idem-shared-key",
                request_fingerprint="b" * 64,
                recorded_at=NOW,
                payload={},
            )
        )
        session.add(
            tables.NegotiationConsentRow(
                run_id="test-run",
                consent_id="c3",
                proposal_id="neg-1",
                proposal_version=1,
                station_id="mvp1",
                booking_id="b1",
                resident_id="res-1",
                decision="reject",
                idempotency_key=None,
                request_fingerprint="c" * 64,
                recorded_at=NOW,
                payload={},
            )
        )
        session.commit()

        # Duplicate (resident_id, idempotency_key) fails at DB level.
        session.add(
            tables.NegotiationConsentRow(
                run_id="test-run",
                consent_id="c4",
                proposal_id="neg-1",
                proposal_version=1,
                station_id="mvp1",
                booking_id="b1",
                resident_id="res-1",
                decision="approve",
                idempotency_key="idem-shared-key",
                request_fingerprint="d" * 64,
                recorded_at=NOW,
                payload={},
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_revision_0005_preserves_legacy_bookings_on_upgrade_and_downgrade(fresh_pg_url):
    from sqlalchemy import MetaData, Table, text

    url = fresh_pg_url
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0004")
    engine = make_engine(url)
    try:
        with engine.begin() as conn:
            for name, row in (
                ("users", _user("res-legacy")),
                ("bookings", _booking("b-legacy", "res-legacy", "confirmed")),
            ):
                table = Table(name, MetaData(), autoload_with=conn)
                conn.execute(table.insert().values({column.name: getattr(row, column.name) for column in table.c}))
            conn.execute(
                text(
                    "INSERT INTO notifications (notification_id, resident_id, kind, title, body, created_at) "
                    "VALUES ('n-legacy', 'res-legacy', 'info', 'Hi', 'Body', '2026-11-24 10:00:00')"
                )
            )
        command.upgrade(cfg, "0008")
        with engine.connect() as conn:
            assert {"negotiation_proposals", "negotiation_consents", "vehicle_revisions"} <= set(
                inspect(conn).get_table_names()
            )
            assert conn.execute(text("SELECT booking_id FROM bookings")).scalar_one() == "b-legacy"
            assert (
                conn.execute(
                    text("SELECT proposal_id FROM notifications WHERE notification_id='n-legacy'")
                ).scalar_one()
                is None
            )
        command.downgrade(cfg, "0004")
        with engine.connect() as conn:
            assert not (
                {"negotiation_proposals", "negotiation_consents", "vehicle_revisions"}
                & set(inspect(conn).get_table_names())
            )
            assert conn.execute(text("SELECT booking_id FROM bookings")).scalar_one() == "b-legacy"
            assert "proposal_id" not in {col["name"] for col in inspect(conn).get_columns("notifications")}
    finally:
        engine.dispose()


def test_provider_url_aliases_keep_options_without_connecting():
    from src.db.session import postgresql_url

    for scheme in ("postgres", "postgresql", "postgresql+psycopg"):
        url = postgresql_url(f"{scheme}://dbuser:example@db.invalid/station?sslmode=require")
        assert url.drivername == "postgresql+psycopg"
        assert url.query["sslmode"] == "require"


def test_real_pg_jsonb_timestamptz_and_partial_predicates(migrated_engine):
    from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP

    inspector = inspect(migrated_engine)
    columns = {c["name"]: c["type"] for c in inspector.get_columns("users")}
    assert isinstance(columns["consent"], JSONB)
    assert isinstance(columns["created_at"], TIMESTAMP) and columns["created_at"].timezone
    for table, name in (
        ("bookings", "uq_bookings_one_active_per_resident"),
        ("negotiation_proposals", "uq_negotiation_proposals_one_active_per_booking"),
        ("negotiation_consents", "uq_negotiation_consents_resident_idempotency"),
    ):
        index = next(i for i in inspector.get_indexes(table) if i["name"] == name)
        assert index["unique"] and index["dialect_options"]["postgresql_where"]


def test_two_transactions_race_for_one_active_booking(migrated_engine):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from src.services.repository import is_unique_violation

    with Session(migrated_engine) as session:
        session.add(_user("race-res"))
        session.commit()
    gate = Barrier(2)

    def reserve(booking_id):
        with Session(migrated_engine) as session:
            session.add(_booking(booking_id, "race-res", "queued"))
            gate.wait(timeout=5)
            try:
                session.commit()
                return "created"
            except IntegrityError as exc:
                session.rollback()
                assert is_unique_violation(exc, "uq_bookings_one_active_per_resident")
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(reserve, ("r1", "r2"))) == ["conflict", "created"]
