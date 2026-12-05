"""Cửa DUY NHẤT của tầng ứng dụng tới dữ liệu bền vững (ADR-005).

Vì sao một module: mọi chỗ ghi/đọc dữ liệu đi qua đây; bên dưới là SQLAlchemy 2 (src/db/),
PostgreSQL cho dữ liệu cần lưu. Đáp ứng NFR "simulator mất trạng thái:
giữ lịch gần nhất và cảnh báo" — lịch và booking được khôi phục từ đây.

Quy ước (docs/plan/40-database.md §5):
  - Vào và ra đều là model Pydantic của src/models/; KHÔNG lớp ORM nào lọt ra ngoài.
  - Mỗi hàm là một giao dịch ngắn. Việc cần nguyên tử thì gộp vào một hàm.
  - Không tìm thấy → None hoặc danh sách rỗng, không ném lỗi.
  - Truy cập ĐỒNG BỘ. Code async gọi qua asyncio.to_thread để không chặn event loop.
  - decision_log là CHỈ-THÊM (FR14): module này không có hàm sửa/xoá bảng đó.

Chỉ module này (và src/db/**) được import sqlalchemy / src.db — tests/test_architecture.py.

Owner: TV3. Task: T1.6.
"""

import re
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from os import getenv
from pathlib import Path
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from alembic.script import ScriptDirectory
from sqlalchemy import delete, inspect, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from src.config import get_settings
from src.db import mappers
from src.db import session as db_session
from src.db.base import Base
from src.db.tables import (
    ACTIVE_PROPOSAL_STATUSES,
    ApprovalRow,
    BookingRow,
    DecisionLogRow,
    DecisionTraceBookingRow,
    DecisionTraceRow,
    IdempotencyKeyRow,
    LoadPointRow,
    NegotiationConsentRow,
    NegotiationProposalRow,
    NotificationRow,
    OwnedVehicleRow,
    RunRow,
    RunVehicleRevisionRow,
    SchedulePlanRow,
    StationEventRow,
    TariffPeriodRow,
    TariffVersionRow,
    UserRow,
    VehicleModelRevisionRow,
    VehicleModelRow,
    VehicleRevisionRow,
)
from src.models.api import ErrorCode, Notification, OwnedVehicle
from src.models.charging import Booking, BookingStatus, SchedulePlan
from src.models.control import Approval, ApprovalStatus, DecisionLogEntry, Role
from src.models.decision_trace import DecisionTraceSummary
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord, demo_account_kind
from src.models.negotiation import (
    NegotiationConsentRecord,
    ProposalRecord,
    ProposalStatus,
    VehicleRevisionRecord,
)
from src.models.run import RunOwnershipLostError, RunOwnershipUnavailableError, RunScope
from src.models.station import LoadPoint, WeeklyTariff
from src.services.errors import DomainError
from src.services.vehicle_catalog import ALIASES, CatalogSnapshot, VehicleDefinition

PLAN_HISTORY_LIMIT = 200  # NFR: giữ 200 phiên bản lịch gần nhất
ACTIVE_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)

# ---- Vòng đời ---------------------------------------------------------------------------


def init(database_url: str | None = None, *, scope: RunScope | None = None) -> None:
    """Tạo engine (lười, an toàn khi gọi lại). database_url=None → settings.database_url.

    KHÔNG tạo bảng: schema do Alembic quản lý (`alembic upgrade head`).
    """
    db_session.configure(get_settings().database_url if database_url is None else database_url, scope)


def dispose() -> None:
    """Đóng pool kết nối — gọi lúc tắt app và giữa các test."""
    db_session.dispose()


def _expected_heads() -> set[str]:
    return set(ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations")).get_heads())


def _require_migrated(connection: Connection) -> None:
    if set(inspect(connection).get_table_names()) != {*Base.metadata.tables, "alembic_version"}:
        raise ValueError("G7.1 yêu cầu schema PostgreSQL mới đã migrate đầy đủ.")
    if set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars()) != _expected_heads():
        raise ValueError("G7.1 yêu cầu Alembic head hiện hành.")


def _test_schema_name(url: str) -> str:
    """A fixture-only escape hatch, never a public or .env-driven app startup."""
    schema = getenv("G7_TEST_SCHEMA", "")
    test_url = getenv("TEST_DATABASE_URL", "")
    if not re.fullmatch(r"cp_test_[0-9a-f]{32}", schema) or not test_url:
        raise ValueError("G7 test startup requires an explicit isolated test schema.")
    base = db_session.postgresql_url(test_url)
    active = db_session.postgresql_url(url)
    expected = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    if active != expected or base.database != "chargepilot_test" or base.username != "chargepilot_test":
        raise ValueError("G7 test startup requires TEST_DATABASE_URL for the dedicated test database and role.")
    if set(base.query) - db_session.SAFE_CONNECTION_OPTIONS:
        raise ValueError("G7 test startup refused unsupported connection options.")
    return schema


def _require_test_schema(connection: Connection, schema: str) -> None:
    actual = connection.execute(
        text(
            "SELECT current_database(), current_user, current_schema(), "
            "(SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname = current_user)"
        )
    ).one()
    if tuple(actual) != ("chargepilot_test", "chargepilot_test", schema, False):
        raise ValueError("G7 test startup refused a non-isolated database/schema/role.")


def validate_test_startup(url: str) -> None:
    schema = _test_schema_name(url)
    engine = db_session.make_engine(url, dedicated=True)
    try:
        with engine.connect() as connection:
            _require_test_schema(connection, schema)
            _require_migrated(connection)
    finally:
        engine.dispose()


_CATALOG_TABLES = {"vehicle_models", "vehicle_model_revisions", "tariff_versions", "tariff_periods"}


def _checkpoint_schema(connection: Connection, *, schema: str | None, url: str) -> None:
    if schema is not None:
        _require_test_schema(connection, schema)
        return
    expected = db_session.checkpoint_url(url)
    actual = connection.execute(
        text(
            "SELECT current_database(), current_user, current_schema(), "
            "(SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname = current_user)"
        )
    ).one()
    if tuple(actual) != (expected.database, expected.username, "public", False):
        raise ValueError("G7.2 requires a dedicated public schema and non-admin application role.")


def _ensure_unused_checkpoint(connection: Connection) -> None:
    _require_migrated(connection)
    if connection.execute(select(RunRow.run_id).limit(1)).first():
        raise ValueError("G7.2 checkpoint đã được dùng. Không được chạy lại trước G7.4.")
    for table in Base.metadata.sorted_tables:
        if (
            table.name not in _CATALOG_TABLES | {"users", "owned_vehicles"}
            and connection.execute(select(table).limit(1)).first()
        ):
            raise ValueError("G7.2 checkpoint không rỗng; không tự động xoá hoặc migrate dữ liệu cũ.")


def _published_vehicles(connection: Connection) -> list[VehicleDefinition]:
    models = VehicleModelRow.__table__
    revisions = VehicleModelRevisionRow.__table__
    result = connection.execute(
        select(models, revisions)
        .select_from(
            models.outerjoin(
                revisions, (models.c.model_id == revisions.c.model_id) & (revisions.c.status == "published")
            )
        )
        .where(models.c.status == "active")
        .order_by(models.c.model_code)
    ).mappings()
    entries = []
    for row in result:
        if row[revisions.c.model_revision_id] is None:
            raise ValueError("Active vehicle model is missing its published revision")
        entries.append(
            VehicleDefinition(
                vehicle_model=row[models.c.model_code],
                model_id=row[models.c.model_id],
                model_revision_id=row[revisions.c.model_revision_id],
                manufacturer=row[models.c.manufacturer],
                commercial_model=row[models.c.commercial_model],
                display_name=row[models.c.display_name],
                model_year=row[models.c.model_year],
                variant=row[models.c.variant],
                legacy_code=row[models.c.legacy_code],
                legacy_label=row[models.c.legacy_label],
                visual_asset_key=row[models.c.visual_asset_key],
                revision_no=row[revisions.c.revision_no],
                usable_capacity_kwh=row[revisions.c.usable_capacity_kwh],
                max_ac_power_kw=row[revisions.c.max_ac_power_kw],
                max_dc_kw=row[revisions.c.max_dc_kw],
                charging_efficiency=row[revisions.c.charging_efficiency],
                dc_curve=row[revisions.c.curve_id],
                curve_version=row[revisions.c.curve_version],
                provenance=row[revisions.c.field_provenance],
                source=row[revisions.c.source],
                verified=row[revisions.c.verified],
                content_hash=row[revisions.c.content_hash],
            ).validate_revision()
        )
    return entries


def seed_vehicle_catalog(url: str, entries: list[VehicleDefinition], *, test_schema: bool = False) -> tuple[int, str]:
    """Publish the bootstrap manifest transactionally. An identical rerun verifies only."""
    entries = [entry.validate_revision() for entry in entries]
    if len(entries) != len(ALIASES) or {entry.vehicle_model for entry in entries} != set(ALIASES.values()):
        raise ValueError("Bootstrap catalog requires the three approved canonical models")
    requested = CatalogSnapshot(entries)
    schema = _test_schema_name(url) if test_schema else None
    if schema is None:
        db_session.checkpoint_url(url)
        settings = get_settings()
        if settings.app_env != "development" or not settings.g7_isolated_checkpoint:
            raise ValueError("Vehicle seed requires explicit development and G7_ISOLATED_CHECKPOINT=true")
    engine = db_session.make_engine(url, dedicated=True)
    try:
        with engine.begin() as connection:
            _checkpoint_schema(connection, schema=schema, url=url)
            if not connection.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(current_schema()::text, 701019))")
            ):
                raise ValueError("Checkpoint is in use by another process")
            _ensure_unused_checkpoint(connection)
            models, revisions = VehicleModelRow.__table__, VehicleModelRevisionRow.__table__
            connection.execute(text("LOCK TABLE vehicle_models, vehicle_model_revisions IN SHARE ROW EXCLUSIVE MODE"))
            if any(connection.execute(select(table).limit(1)).first() for table in (models, revisions)):
                existing = _published_vehicles(connection)
                if (
                    len(connection.execute(select(models.c.model_id)).all()) != len(entries)
                    or len(connection.execute(select(revisions.c.model_revision_id)).all()) != len(entries)
                    or not existing
                    or CatalogSnapshot(existing).digest != requested.digest
                ):
                    raise ValueError("Seed conflicts with existing vehicle definitions; use a new explicit revision")
                return 0, requested.digest
            now = datetime.now(UTC)
            for entry in entries:
                connection.execute(
                    models.insert().values(
                        model_id=entry.model_id,
                        model_code=entry.vehicle_model,
                        manufacturer=entry.manufacturer,
                        commercial_model=entry.commercial_model,
                        display_name=entry.display_name,
                        model_year=entry.model_year,
                        variant=entry.variant,
                        visual_asset_key=entry.visual_asset_key,
                        legacy_code=entry.legacy_code,
                        legacy_label=entry.legacy_label,
                        status="active",
                        created_at=now,
                    )
                )
                connection.execute(
                    revisions.insert().values(
                        model_revision_id=entry.model_revision_id,
                        model_id=entry.model_id,
                        revision_no=entry.revision_no,
                        usable_capacity_kwh=entry.usable_capacity_kwh,
                        max_ac_power_kw=entry.max_ac_power_kw,
                        max_dc_kw=entry.max_dc_kw,
                        charging_efficiency=entry.charging_efficiency,
                        curve_id=entry.dc_curve,
                        curve_version=entry.curve_version,
                        field_provenance=entry.model_dump(mode="json")["provenance"],
                        source=entry.source,
                        verified=entry.verified,
                        content_hash=entry.content_hash,
                        status="published",
                        created_at=now,
                        published_at=now,
                    )
                )
            return len(entries), requested.digest
    finally:
        engine.dispose()


def _read_tariff_version(connection: Connection, row) -> WeeklyTariff:
    periods = TariffPeriodRow.__table__
    version = WeeklyTariff.model_validate(
        {
            **row["definition"],
            "periods": [
                dict(p)
                for p in connection.execute(
                    select(
                        periods.c.weekday,
                        periods.c.start_minute,
                        periods.c.end_minute,
                        periods.c.name,
                        periods.c.price_per_kwh,
                    )
                    .where(periods.c.version_id == row["version_id"])
                    .order_by(periods.c.weekday, periods.c.start_minute)
                ).mappings()
            ],
        }
    )
    for key in (
        "version_id",
        "tariff_key",
        "version",
        "timezone",
        "voltage_category",
        "effective_from",
        "effective_to",
        "content_hash",
    ):
        if getattr(version, key) != row[key]:
            raise ValueError("Published tariff metadata/content hash mismatch")
    return version


def publish_tariff_version(url: str, tariff: WeeklyTariff, *, test_schema: bool = False) -> tuple[int, str]:
    """Explicit offline provisioning; serialized per catalog. Used checkpoints remain forbidden outside tests."""
    tariff = WeeklyTariff.model_validate(tariff.definition())
    schema = _test_schema_name(url) if test_schema else None
    if schema is None:
        db_session.checkpoint_url(url)
        settings = get_settings()
        if settings.app_env != "development" or not settings.g7_isolated_checkpoint:
            raise ValueError("Tariff seed requires isolated development checkpoint")
    engine = db_session.make_engine(url, dedicated=True)
    try:
        with engine.begin() as conn:
            _checkpoint_schema(conn, schema=schema, url=url)
            _require_migrated(conn)
            if schema is None:
                if not conn.scalar(
                    text("SELECT pg_try_advisory_xact_lock(hashtextextended(current_schema()::text, 701019))")
                ):
                    raise ValueError("Checkpoint is in use")
                _ensure_unused_checkpoint(conn)
            conn.execute(text("LOCK TABLE tariff_versions, tariff_periods IN SHARE ROW EXCLUSIVE MODE"))
            versions, periods = TariffVersionRow.__table__, TariffPeriodRow.__table__
            existing = (
                conn.execute(select(versions).where(versions.c.version_id == tariff.version_id))
                .mappings()
                .one_or_none()
            )
            if existing:
                if (
                    existing["status"] != "published"
                    or _read_tariff_version(conn, existing).content_hash != tariff.content_hash
                ):
                    raise ValueError("Tariff version conflicts with published identity")
                return 0, tariff.content_hash
            if conn.execute(
                select(versions.c.version_id).where(
                    versions.c.tariff_key == tariff.tariff_key,
                    versions.c.status == "published",
                    or_(versions.c.effective_to.is_(None), versions.c.effective_to > tariff.effective_from),
                    *([versions.c.effective_from < tariff.effective_to] if tariff.effective_to is not None else []),
                )
            ).first():
                raise ValueError("Tariff effective intervals overlap")
            definition = tariff.definition()
            definition.pop("periods")
            conn.execute(
                versions.insert().values(
                    version_id=tariff.version_id,
                    tariff_key=tariff.tariff_key,
                    version=tariff.version,
                    timezone=tariff.timezone,
                    voltage_category=tariff.voltage_category,
                    effective_from=tariff.effective_from,
                    effective_to=tariff.effective_to,
                    definition=definition,
                    content_hash=tariff.content_hash,
                    status="draft",
                )
            )
            conn.execute(
                periods.insert(), [{"version_id": tariff.version_id, **p.model_dump()} for p in tariff.periods]
            )
            conn.execute(versions.update().where(versions.c.version_id == tariff.version_id).values(status="published"))
            return 1, tariff.content_hash
    finally:
        engine.dispose()


def _select_tariff(connection: Connection, day: date, timezone: str) -> WeeklyTariff:
    versions = TariffVersionRow.__table__
    connection.execute(text("LOCK TABLE tariff_versions, tariff_periods IN SHARE MODE"))
    rows = (
        connection.execute(
            select(versions).where(
                versions.c.tariff_key == "EVN_EV_CHARGING_LV",
                versions.c.timezone == timezone,
                versions.c.voltage_category == "low_voltage",
                versions.c.status == "published",
                versions.c.effective_from <= day,
                or_(versions.c.effective_to.is_(None), versions.c.effective_to > day),
            )
        )
        .mappings()
        .all()
    )
    if len(rows) != 1:
        raise ValueError("Exactly one published effective tariff required for simulation reference date")
    return _read_tariff_version(connection, rows[0]).pin(day, postgres=True)


# PR-R4 (D-22, source ccc1bc7 as in f6c109d): transient DB contention / connectivity is "busy, retry" (503), not an internal
# fault (500). Adapter: SQLAlchemy pool checkout timeout counts as transient too (already "unavailable" for run ownership).
_TRANSIENT_DB = ("database is locked", "database is busy", "could not connect", "connection refused", "timeout",
                 "server closed the connection", "too many connections")  # fmt: skip


def is_transient_db_error(exc: BaseException) -> bool:
    if isinstance(exc, PoolTimeoutError):
        return True
    if not isinstance(exc, OperationalError):
        return False
    message = str(getattr(exc, "orig", exc)).lower()
    return any(marker in message for marker in _TRANSIENT_DB)


@contextmanager
def _ownership_probe():
    try:
        yield
    except (OperationalError, PoolTimeoutError) as exc:
        raise RunOwnershipUnavailableError("PostgreSQL ownership probe failed") from exc


class RunClaim:
    """Holds a dedicated session lock; the committed singleton is never deleted by the app."""

    def __init__(
        self, engine: Engine, connection: Connection, snapshot: CatalogSnapshot, fence: str, tariff: WeeklyTariff
    ) -> None:
        self._engine = engine
        self._connection = connection
        self.snapshot = snapshot
        self.tariff = tariff
        self.run_id = snapshot.run_id
        self._fence = fence
        self._terminal = False
        self.scope = RunScope(self.run_id, fence, connection.scalar(text("SELECT pg_backend_pid()")))
        connection.commit()

    def _set_status(self, status: str, *, finished: bool = False, reason: str | None = None) -> None:
        # Never reconnect transparently: a lost session cannot retain ownership.
        if self._connection.invalidated or self._connection.closed:
            raise RunOwnershipLostError("Lost G7 run claim connection")
        result = self._connection.execute(
            update(RunRow)
            .where(RunRow.run_id == self.run_id, RunRow.owner_fence == self._fence)
            .where(RunRow.status.in_(("created", "active")) if finished else RunRow.status == "created")
            .values(
                status=status,
                **(
                    {"finished_at": datetime.now(UTC), "finish_reason": reason}
                    if finished
                    else {"started_at": datetime.now(UTC), "heartbeat_at": datetime.now(UTC)}
                ),
            )
        )
        if result.rowcount != 1:
            self._connection.rollback()
            raise RunOwnershipLostError("Lost G7 run ownership")
        self._connection.commit()
        self._terminal = finished

    def heartbeat(self) -> None:
        # A separate short transaction observes the original dedicated lock.
        # Never use a reconnected claim connection as evidence of ownership.
        with _ownership_probe(), db_session.bind_run(self.scope), db_session.run_session_scope() as session:
            session.execute(
                update(RunRow)
                .where(RunRow.run_id == self.run_id, RunRow.owner_fence == self._fence)
                .values(heartbeat_at=datetime.now(UTC))
            )

    def complete(self) -> None:
        self._set_status("completed", finished=True, reason="horizon_complete")

    def activate(self) -> None:
        self._set_status("active")

    def close(self, *, failed: bool, reason: str | None = None) -> None:
        """`reason` (PR-C1): finish reason of a non-failed close — "graceful_shutdown" (default) or "operator_reset"."""
        try:
            if not self._terminal:
                self._set_status(
                    "failed" if failed else "stopped",
                    finished=True,
                    reason="runtime_failure" if failed else (reason or "graceful_shutdown"),
                )
        finally:
            # NullPool physically closes the connection and releases the session lock.
            try:
                self._connection.close()
            finally:
                self._engine.dispose()


def claim_interactive_run(
    url: str,
    run_id: str,
    *,
    reference_at: datetime,
    station_timezone: str | None = None,
    station_efficiency: float | None = None,
    test_schema: bool = False,
    allow_reuse: bool = False,
    run_inputs: dict | None = None,
) -> RunClaim:
    """Claim one fresh run; a prior run is never resumed or deleted."""
    schema = _test_schema_name(url) if test_schema else None
    if schema is None:
        db_session.checkpoint_url(url)
    if reference_at.utcoffset() is None:
        raise ValueError("Run reference must be an aware datetime")
    if station_efficiency is None or station_timezone is None:
        from src.services.catalog import load_station_config

        config = load_station_config()
        if station_efficiency is None:
            station_efficiency = config.default_charging_efficiency
        if station_timezone is None:
            station_timezone = config.timezone
    reference_date = reference_at.astimezone(ZoneInfo(station_timezone)).date()
    engine = db_session.make_engine(url, dedicated=True)
    connection = None
    try:
        connection = engine.connect()
        _checkpoint_schema(connection, schema=schema, url=url)
        # Stable for each schema, independently of run_id; fixed product schema = fixed DB lock.
        acquired = connection.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended(current_schema()::text, 701019))")
        ).scalar_one()
        if not acquired:
            raise ValueError("G7.1 checkpoint đã có tiến trình sở hữu.")
        if allow_reuse:
            _require_migrated(connection)
            # The prior process no longer owns the advisory lock. Retain all operational
            # records rather than attempting to resume its unavailable physical state.
            connection.execute(
                update(RunRow)
                .where(RunRow.status.in_(("created", "active")))
                .values(status="failed", finished_at=datetime.now(UTC), finish_reason="interrupted_owner")
            )
        else:
            _ensure_unused_checkpoint(connection)
        connection.execute(text("LOCK TABLE vehicle_models, vehicle_model_revisions IN SHARE MODE"))
        entries = _published_vehicles(connection)
        snapshot = CatalogSnapshot(entries, run_id=run_id, station_efficiency=station_efficiency)
        tariff = _select_tariff(connection, reference_date, station_timezone)
        fence = uuid4().hex
        now = datetime.now(UTC)
        connection.execute(
            RunRow.__table__.insert().values(
                run_id=run_id,
                single_use_slot=1,
                owner_fence=fence,
                status="created",
                created_at=now,
                run_inputs=run_inputs,
                catalog_digest=snapshot.digest,
                vehicle_catalog_manifest=snapshot.manifest(),
                tariff_version_id=tariff.version_id,
                tariff_digest=tariff.content_hash,
                tariff_manifest=tariff.model_dump(mode="json"),
            )
        )
        connection.execute(
            RunVehicleRevisionRow.__table__.insert(),
            [
                {
                    "run_id": run_id,
                    "model_id": entry.model_id,
                    "model_revision_id": entry.model_revision_id,
                    "selected_at": now,
                }
                for entry in entries
            ],
        )
        connection.commit()
        return RunClaim(engine, connection, snapshot, fence, tariff)
    except BaseException:
        try:
            if connection is not None:
                connection.close()
        finally:
            engine.dispose()
        raise


def ping() -> bool:
    """Kiểm DB trả lời được (GET /ready). Tự init nếu chưa. Lỗi kết nối → raise, không nuốt."""
    _ensure()
    with db_session.run_session_scope() as session:
        session.execute(text("SELECT 1"))
    return True


def _ensure() -> None:
    if not db_session.is_configured():
        init()


# ---- Tài khoản (FR1, F8) ----------------------------------------------------------------


def get_user_by_email(email: str) -> UserRecord | None:
    _ensure()
    with db_session.session_scope() as s:
        row = s.scalars(select(UserRow).where(UserRow.email == email.strip().lower())).first()
        return mappers.row_to_user(row) if row else None


def get_user(user_id: str) -> UserRecord | None:
    _ensure()
    with db_session.session_scope() as s:
        row = s.get(UserRow, user_id)
        return mappers.row_to_user(row) if row else None


def upsert_user(record: UserRecord) -> None:
    """Tạo mới hoặc cập nhật theo email — dùng cho seed tài khoản demo (idempotent).

    Khi đã có: giữ user_id cũ (khoá ngoại của booking / notification trỏ vào nó).
    """
    _ensure()
    new = mappers.user_to_row(record)
    with db_session.session_scope() as s:
        row = s.scalars(select(UserRow).where(UserRow.email == new.email)).first() or s.get(UserRow, new.user_id)
        if row is None:
            s.add(new)
            return
        for col in (
            "email",
            "password_hash",
            "role",
            "display_name",
            "vehicle_model",
            "default_soc_target",
            "consent",
            "deleted_at",
        ):
            setattr(row, col, getattr(new, col))


def require_explicit_run_scope() -> None:
    db_session.require_explicit_run_scope()


def current_run_scope() -> RunScope:
    return db_session.current_scope()


def bind_run(scope: RunScope, validator=None, *, on_ownership_lost=None):
    return db_session.bind_run(scope, validator, on_ownership_lost=on_ownership_lost)


def assert_run_owner(scope: RunScope) -> None:
    with _ownership_probe():
        db_session.assert_owner(scope)


def assert_completed_owner(scope: RunScope) -> None:
    with _ownership_probe():
        db_session.assert_completed_owner(scope)


def current_run_id() -> str:
    return db_session.current_scope().run_id


def _add_background_resident(session, record: UserRecord) -> None:
    if record.account_kind != "background" or record.origin_run_id != current_run_id():
        raise ValueError("Background identity must belong to the current run")
    session.add(mappers.user_to_row(record))


def insert_background_resident(record: UserRecord) -> None:
    """Insert a run-owned identity without updating a seeded account on collision."""
    _ensure()
    with db_session.run_session_scope() as s:
        _add_background_resident(s, record)


@contextmanager
def unused_account_provisioning(url: str):
    """Explicit CLI guard; no writes to a running or previously used product DB."""
    db_session.checkpoint_url(url)
    engine = db_session.make_engine(url, dedicated=True)
    try:
        with engine.connect() as conn:
            _checkpoint_schema(conn, schema=None, url=url)
            if not conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(current_schema()::text, 701019))")):
                raise ValueError("Checkpoint already owned")
            _ensure_unused_checkpoint(conn)
            if not _published_vehicles(conn):
                raise ValueError("Seed the published vehicle catalog first")
            conn.commit()
            init(url)
            try:
                yield
            finally:
                dispose()
    finally:
        engine.dispose()


@contextmanager
def _demo_account_admin(url: str):
    """Dedicated local checkpoint transaction; serialized with the primary runtime."""
    parsed = db_session.checkpoint_url(url)
    engine = db_session.make_engine(url, dedicated=True)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            _checkpoint_schema(conn, schema=None, url=url)
            owner, privileged = conn.execute(
                text("""
                SELECT pg_get_userbyid((SELECT datdba FROM pg_database WHERE datname = current_database())),
                       EXISTS (SELECT 1 FROM pg_roles WHERE pg_has_role(current_user, oid, 'MEMBER')
                           AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
                           OR (rolname LIKE 'pg\\_%' AND rolname <> 'pg_database_owner')))
            """)
            ).one()
            if owner != parsed.username or privileged:
                raise ValueError("Not a dedicated application role")
            if not conn.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(current_schema()::text, 701019))")
            ):
                raise ValueError("Checkpoint already owned")
            _require_migrated(conn)
            yield conn
    finally:
        engine.dispose()


def _valid_demo_hash(password_hash: str) -> bool:
    return bool(re.fullmatch(r"scrypt[$]16384[$]8[$]1[$][A-Za-z0-9_-]{22}[$][A-Za-z0-9_-]{43}", password_hash))


def reset_demo_password(url: str, role: str, email: str, password_hash: str) -> None:
    """Local launcher only. Preserve identity and all history; serialize with runtime ownership."""
    if not demo_account_kind(email, role) or not _valid_demo_hash(password_hash):
        raise ValueError("Not a demo credential")
    with _demo_account_admin(url) as conn:
        result = conn.execute(
            update(UserRow)
            .where(
                UserRow.email == email.lower(),
                UserRow.role == role,
                UserRow.account_kind == "account",
                UserRow.deleted_at.is_(None),
            )
            .values(password_hash=password_hash)
        )
        if result.rowcount != 1:
            raise ValueError("Demo account not found")


def create_demo_operator(url: str, email: str, display_name: str, password_hash: str) -> None:
    """Local Launcher provisioning only, including an already-used stopped checkpoint."""
    if demo_account_kind(email, "operator") != "demo" or not _valid_demo_hash(password_hash):
        raise ValueError("Not a demo operator credential")
    record = UserRecord(
        user_id=uuid4().hex,
        email=email.lower(),
        display_name=display_name,
        role=Role.OPERATOR,
        password_hash=password_hash,
        created_at=datetime.now(UTC),
    )
    with _demo_account_admin(url) as conn:
        result = conn.execute(
            pg_insert(UserRow.__table__)
            .values(
                user_id=record.user_id,
                email=record.email,
                role=record.role.value,
                display_name=record.display_name,
                password_hash=record.password_hash,
                consent=record.consent.model_dump(mode="json"),
                created_at=record.created_at,
                account_kind="account",
            )
            .on_conflict_do_nothing(index_elements=[UserRow.email])
            .returning(UserRow.user_id)
        )
        if result.scalar_one_or_none() is None:
            raise ValueError("Account already exists")


def create_seed_account(record: UserRecord, *, require_catalog: bool = False) -> bool:
    return bool(create_seed_accounts([record], require_catalog=require_catalog))


def create_seed_accounts(records: list[UserRecord], *, require_catalog: bool = False) -> int:
    """Create-only provisioning, atomic across the entire manifest."""
    _ensure()
    with db_session.session_scope() as s:
        s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema()::text, 701020))"))
        return sum(_create_seed_account(s, record, require_catalog=require_catalog) for record in records)


def _create_seed_account(s, record: UserRecord, *, require_catalog: bool) -> bool:
    by_id = s.get(UserRow, record.user_id)
    by_email = s.scalar(select(UserRow).where(UserRow.email == record.email.lower()))
    if by_id is not None or by_email is not None:
        existing = by_id or by_email
        if (
            existing.user_id != record.user_id
            or (by_email is not None and by_email.user_id != record.user_id)
            or existing.account_kind != record.account_kind
            or existing.role != record.role.value
            or (existing.deleted_at is None and existing.email != record.email.lower())
        ):
            raise ValueError("Seed account identity or role conflict")
        return False
    row = mappers.user_to_row(record)
    model = None
    if record.vehicle_model:
        code = ALIASES.get(record.vehicle_model, record.vehicle_model)
        model = s.scalar(
            select(VehicleModelRow).where(VehicleModelRow.model_code == code, VehicleModelRow.status == "active")
        )
        if require_catalog and model is None:
            raise ValueError("Seed vehicle model is not published in the catalog")
        if model is not None:
            row.vehicle_model = None  # actual preference derives from owned vehicles
    s.add(row)
    s.flush()
    if model is not None:
        s.add(
            OwnedVehicleRow(
                vehicle_id=uuid4().hex,
                owner_id=row.user_id,
                model_id=model.model_id,
                nickname=model.display_name[:80],
                is_default=True,
                created_at=datetime.now(UTC),
            )
        )
    return True


def update_profile_fields(user_id: str, changes: dict) -> UserRecord:
    """Patch only profile fields; never write back an old password, kind, role or deletion flag."""
    if set(changes) - {"display_name", "vehicle_model", "default_soc_target", "consent"}:
        raise ValueError("Invalid account profile field")
    _ensure()
    with db_session.session_scope() as s:
        row = s.scalar(select(UserRow).where(UserRow.user_id == user_id).with_for_update())
        if row is None or row.deleted_at is not None or row.account_kind != "account":
            raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy tài khoản")
        for key, value in changes.items():
            setattr(row, key, value)
        s.flush()
        return mappers.row_to_user(row)


def list_owned_vehicles(owner_id: str) -> list[OwnedVehicle]:
    _ensure()
    with db_session.session_scope() as s:
        return [
            mappers.row_to_owned_vehicle(row, model)
            for row, model in s.execute(
                select(OwnedVehicleRow, VehicleModelRow)
                .join(VehicleModelRow, VehicleModelRow.model_id == OwnedVehicleRow.model_id)
                .where(OwnedVehicleRow.owner_id == owner_id, OwnedVehicleRow.archived_at.is_(None))
                .order_by(OwnedVehicleRow.is_default.desc(), OwnedVehicleRow.created_at, OwnedVehicleRow.vehicle_id)
            )
        ]


def _lock_resident(s, owner_id: str) -> None:
    row = s.scalar(select(UserRow).where(UserRow.user_id == owner_id).with_for_update())
    if row is None or row.deleted_at is not None or row.account_kind != "account" or row.role != "resident":
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy tài khoản cư dân")


def _clear_default(s, owner_id: str) -> None:
    s.execute(
        update(OwnedVehicleRow)
        .where(OwnedVehicleRow.owner_id == owner_id, OwnedVehicleRow.is_default.is_(True))
        .values(is_default=False)
    )


def add_owned_vehicle(owner_id: str, model_id: str, nickname: str, is_default: bool) -> OwnedVehicle:
    _ensure()
    with db_session.session_scope() as s:
        _lock_resident(s, owner_id)
        model = s.get(VehicleModelRow, model_id)
        if model is None or model.status != "active":
            raise DomainError(ErrorCode.NOT_FOUND, "Không có mẫu xe trong danh mục")
        if is_default:
            _clear_default(s, owner_id)
        row = OwnedVehicleRow(
            vehicle_id=uuid4().hex,
            owner_id=owner_id,
            model_id=model_id,
            nickname=nickname,
            is_default=is_default,
            created_at=datetime.now(UTC),
        )
        s.add(row)
        s.flush()
        return mappers.row_to_owned_vehicle(row, model)


def update_owned_vehicle(
    owner_id: str, vehicle_id: str, *, nickname: str | None, is_default: bool | None
) -> OwnedVehicle:
    _ensure()
    with db_session.session_scope() as s:
        _lock_resident(s, owner_id)
        row = s.get(OwnedVehicleRow, vehicle_id)
        if row is None or row.owner_id != owner_id or row.archived_at is not None:
            raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy xe")
        if nickname is not None:
            row.nickname = nickname
        if is_default is True and not row.is_default:
            _clear_default(s, owner_id)
            row.is_default = True
        elif is_default is False:
            row.is_default = False
        s.flush()
        return mappers.row_to_owned_vehicle(row, s.get(VehicleModelRow, row.model_id))


def archive_owned_vehicle(owner_id: str, vehicle_id: str) -> None:
    _ensure()
    with db_session.run_session_scope() as s:
        _lock_resident(s, owner_id)
        row = s.get(OwnedVehicleRow, vehicle_id)
        if row is None or row.owner_id != owner_id or row.archived_at is not None:
            raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy xe")
        if (
            s.scalar(
                select(BookingRow.booking_id)
                .where(
                    BookingRow.owned_vehicle_id == vehicle_id,
                    BookingRow.status.in_([st.value for st in ACTIVE_STATUSES]),
                )
                .limit(1)
            )
            is not None
        ):
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Không thể lưu trữ xe đang có lịch sạc")
        row.is_default = False
        row.archived_at = datetime.now(UTC)


def anonymize_user(user_id: str, at: datetime) -> None:
    """NFR riêng tư: email → giá trị vô nghĩa, xoá password_hash, đặt deleted_at. Giữ user_id giả danh."""
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.scalar(select(UserRow).where(UserRow.user_id == user_id).with_for_update())
        if row is None:
            return
        if (
            s.scalar(
                select(BookingRow.booking_id)
                .where(
                    BookingRow.resident_id == user_id,
                    BookingRow.status.in_([status.value for status in ACTIVE_STATUSES]),
                )
                .limit(1)
            )
            is not None
        ):
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Cần hủy lịch đang hiệu lực trước khi xóa tài khoản")
        s.execute(
            update(OwnedVehicleRow)
            .where(OwnedVehicleRow.owner_id == user_id, OwnedVehicleRow.archived_at.is_(None))
            .values(is_default=False, archived_at=at)
        )
        s.execute(update(OwnedVehicleRow).where(OwnedVehicleRow.owner_id == user_id).values(nickname="Xe đã ẩn danh"))
        row.consent = {}
        row.email = f"deleted-{user_id}@invalid"
        row.password_hash = None
        row.display_name = "Tài khoản đã xoá"
        row.vehicle_model = None
        row.default_soc_target = None
        row.deleted_at = at


# ---- Booking (FR2, FR8) -----------------------------------------------------------------


def save_booking(
    booking: Booking,
    *,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
    background_resident: UserRecord | None = None,
    creation_events: tuple[StationEvent, ...] = (),
) -> None:
    """Ghi (thêm hoặc cập nhật) booking. Có idempotency_key thì ghi khoá CÙNG giao dịch.

    Vi phạm "một booking hiệu lực / cư dân" (index duy nhất, Q6) → DomainError BOOKING_CONFLICT.
    """
    _ensure()
    try:
        with db_session.run_session_scope() as s:
            if background_resident is not None:
                if background_resident.user_id != booking.resident_id:
                    raise ValueError("Background identity must own the booking")
                _add_background_resident(s, background_resident)
                s.flush()
            if booking.request.owned_vehicle_id is not None and booking.status in ACTIVE_STATUSES:
                _lock_resident(s, booking.resident_id)
                car = s.get(OwnedVehicleRow, booking.request.owned_vehicle_id)
                if (
                    car is None
                    or car.owner_id != booking.resident_id
                    or car.archived_at is not None
                    or booking.vehicle_pin is None
                    or car.model_id != booking.vehicle_pin.model_id
                ):
                    raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy xe")
            s.merge(mappers.booking_to_row(booking))
            s.flush()
            for event in creation_events:
                s.add(mappers.event_to_row(event))
            if idempotency_key:
                s.add(
                    IdempotencyKeyRow(
                        key=idempotency_key,
                        resident_id=booking.resident_id,
                        request_hash=request_hash or "",
                        booking_id=booking.booking_id,
                        created_at=datetime.now(UTC),
                    )
                )
    except IntegrityError as exc:
        # Chỉ vi phạm UNIQUE (Q6) mới là "đã có lịch hiệu lực"; khoá ngoại / lỗi khác ném lại nguyên trạng.
        if is_unique_violation(exc, "uq_bookings_one_active_per_resident"):
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Bạn đang có một lịch sạc hiệu lực khác") from exc
        if is_unique_violation(exc, "pk_idempotency_keys"):
            # Composite receipt collision is local to this run and resident.
            raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác") from exc
        raise


def is_unique_violation(exc: IntegrityError, *constraints: str) -> bool:
    """Match PostgreSQL 23505 and, for domain mappings, the exact constraint name."""
    return getattr(exc.orig, "sqlstate", None) == "23505" and (
        not constraints or getattr(getattr(exc.orig, "diag", None), "constraint_name", None) in constraints
    )


def booking_id_exists(booking_id: str) -> bool:
    """Collision check only; never reveal payload or ownership of historical records."""
    _ensure()
    with db_session.session_scope() as s:
        return s.scalar(select(BookingRow.booking_id).where(BookingRow.booking_id == booking_id)) is not None


def get_booking(booking_id: str) -> Booking | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(BookingRow, booking_id)
        return mappers.row_to_booking(row) if row else None


def list_bookings(resident_id: str | None = None, statuses: tuple[BookingStatus, ...] | None = None) -> list[Booking]:
    """Sắp theo deadline tăng dần (thứ tự EDF tự nhiên của hàng chờ)."""
    _ensure()
    q = select(BookingRow)
    if resident_id is not None:
        q = q.where(BookingRow.resident_id == resident_id)
    if statuses:
        q = q.where(BookingRow.status.in_([st.value for st in statuses]))
    q = q.order_by(BookingRow.deadline, BookingRow.created_at)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_booking(r) for r in s.scalars(q)]


def active_booking(resident_id: str) -> Booking | None:
    """Booking đang hiệu lực (confirmed | queued | charging) của cư dân — tối đa một (mặc định Q6)."""
    found = list_bookings(resident_id, ACTIVE_STATUSES)
    return found[0] if found else None


def find_idempotent(key: str, resident_id: str, request_hash: str) -> Booking | None:
    """Tra biên nhận đã ghi cho khoá này. Khoá đã sử dụng được giữ sau khi huỷ lịch."""
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(IdempotencyKeyRow, (s.scope.run_id, resident_id, key))
        if row is None or row.resident_id != resident_id:
            return None
        if row.request_hash != request_hash:
            raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác")
        booking = s.get(BookingRow, row.booking_id)
        if booking is None or booking.status == BookingStatus.CANCELLED.value:
            raise DomainError(
                ErrorCode.BOOKING_CONFLICT, "Yêu cầu này đã được xử lý. Hãy dùng yêu cầu mới để đặt lại lịch."
            )
        return mappers.row_to_booking(booking)


# ---- Lịch (NFR khả dụng) ----------------------------------------------------------------


def save_plan(plan: SchedulePlan) -> None:
    """Giữ lịch gần nhất để khôi phục (NFR); cắt còn PLAN_HISTORY_LIMIT bản bằng một câu DELETE duy nhất."""
    _ensure()
    with db_session.run_session_scope() as s:
        s.merge(mappers.plan_to_row(plan))
        s.flush()
        keep_versions = (
            select(SchedulePlanRow.version)
            .where(SchedulePlanRow.run_id == s.scope.run_id)
            .order_by(SchedulePlanRow.version.desc())
            .limit(PLAN_HISTORY_LIMIT)
        )
        s.execute(delete(SchedulePlanRow).where(SchedulePlanRow.version.not_in(keep_versions)))


def latest_plan() -> SchedulePlan | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.scalars(select(SchedulePlanRow).order_by(SchedulePlanRow.version.desc()).limit(1)).first()
        return mappers.row_to_plan(row) if row else None


def get_plan(version: int) -> SchedulePlan | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(SchedulePlanRow, (s.scope.run_id, version))
        return mappers.row_to_plan(row) if row else None


# ---- Phê duyệt (FR13, AC4) --------------------------------------------------------------


def save_approval(approval: Approval) -> None:
    _ensure()
    with db_session.run_session_scope() as s:
        s.merge(mappers.approval_to_row(approval))


def get_approval(approval_id: str) -> Approval | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(ApprovalRow, approval_id)
        return mappers.row_to_approval(row) if row else None


def list_approvals(status: ApprovalStatus | None = None, requested_from: str | None = None) -> list[Approval]:
    """Mới nhất trước."""
    _ensure()
    q = select(ApprovalRow)
    if status is not None:
        q = q.where(ApprovalRow.status == status.value)
    if requested_from is not None:
        q = q.where(ApprovalRow.requested_from == requested_from)
    q = q.order_by(ApprovalRow.created_at.desc())
    with db_session.run_session_scope() as s:
        return [mappers.row_to_approval(r) for r in s.scalars(q)]


def overdue_approvals(now: datetime) -> list[Approval]:
    """PENDING có expires_at ≤ now — guard.approval.expire_overdue đánh dấu EXPIRED (KHÔNG thực thi)."""
    _ensure()
    q = (
        select(ApprovalRow)
        .where(ApprovalRow.status == ApprovalStatus.PENDING.value)
        .where(ApprovalRow.expires_at.is_not(None))
        .where(ApprovalRow.expires_at <= now)
        .order_by(ApprovalRow.expires_at)
    )
    with db_session.run_session_scope() as s:
        return [mappers.row_to_approval(r) for r in s.scalars(q)]


# ---- Nhật ký quyết định (FR14) — CHỈ THÊM -----------------------------------------------


def append_decision(entry: DecisionLogEntry) -> None:
    """FR14 — append-only, không sửa/xoá bản ghi cũ."""
    _ensure()
    with db_session.run_session_scope() as s:
        s.add(mappers.decision_to_row(entry))


def list_decisions(
    limit: int = 100, blocked_only: bool = False, before: int | None = None, booking_id: str | None = None
) -> list[DecisionLogEntry]:
    """Mới nhất trước. `before` = con trỏ seq để phân trang; `booking_id` cho charging_service.explain."""
    _ensure()
    q = select(DecisionLogRow)
    if blocked_only:
        q = q.where(DecisionLogRow.guard_passed.is_(False))
    if before is not None:
        q = q.where(DecisionLogRow.seq < before)
    if booking_id is not None:
        q = q.where(DecisionLogRow.booking_id == booking_id)
    q = q.order_by(DecisionLogRow.seq.desc()).limit(limit)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_decision(r) for r in s.scalars(q)]


# ---- DecisionTrace backend (ADR-019 Phase 4, quyết định 6) ------------------------------


def save_decision_trace(summary: DecisionTraceSummary, full_payload: dict | None = None) -> None:
    """Upsert evidence and its subject index together; a closed trace stays closed on retries."""
    _ensure()
    values = mappers.trace_columns(summary)
    condition = DecisionTraceRow.closed.is_(False)
    if full_payload is None:
        condition &= DecisionTraceRow.full_payload.is_(None)
    else:
        values["full_payload"] = full_payload
    with db_session.run_session_scope() as s:
        values["run_id"] = s.scope.run_id
        stmt = pg_insert(DecisionTraceRow.__table__).values(**values)
        written = s.execute(
            stmt.on_conflict_do_update(
                index_elements=[DecisionTraceRow.correlation_id],
                set_={key: stmt.excluded[key] for key in values if key not in {"correlation_id", "run_id"}},
                where=condition & (DecisionTraceRow.run_id == s.scope.run_id),
            ).returning(DecisionTraceRow.correlation_id)
        ).scalar_one_or_none()
        booking_ids = full_payload.get("booking_ids", []) if full_payload else []
        if written and booking_ids:
            s.execute(
                pg_insert(DecisionTraceBookingRow.__table__)
                .values(
                    [
                        {
                            "run_id": s.scope.run_id,
                            "booking_id": booking_id,
                            "correlation_id": written,
                            "decided_at": summary.decided_at,
                        }
                        for booking_id in booking_ids
                    ]
                )
                .on_conflict_do_nothing()
            )


def get_decision_trace(correlation_id: str) -> DecisionTraceSummary | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(DecisionTraceRow, correlation_id)
        return mappers.row_to_trace(row) if row else None


def get_full_decision_trace(correlation_id: str) -> dict | None:
    """Return versioned evidence, or None for missing and historical summary-only records."""
    _ensure()
    with db_session.run_session_scope() as s:
        return s.scalar(select(DecisionTraceRow.full_payload).where(DecisionTraceRow.correlation_id == correlation_id))


def list_full_decision_traces(
    start: datetime, end: datetime, *, booking_id: str | None = None, closed: bool | None = None, limit: int = 50
) -> list[dict]:
    """Internal lookup over a bounded, half-open interval. Caller handles authorization."""
    if start.utcoffset() is None or end.utcoffset() is None or not timedelta(0) < end - start <= timedelta(days=31):
        raise ValueError("Trace window must be timezone-aware, positive and at most 31 days")
    if not 1 <= limit <= 100:
        raise ValueError("Trace limit must be between 1 and 100")
    _ensure()
    time_column = DecisionTraceRow.decided_at
    q = select(DecisionTraceRow.full_payload).where(DecisionTraceRow.full_payload.is_not(None))
    if booking_id is not None:
        time_column = DecisionTraceBookingRow.decided_at
        q = q.join(DecisionTraceBookingRow, DecisionTraceBookingRow.correlation_id == DecisionTraceRow.correlation_id)
        q = q.where(DecisionTraceBookingRow.booking_id == booking_id)
    if closed is not None:
        q = q.where(DecisionTraceRow.closed.is_(closed))
    q = q.where(time_column >= start, time_column < end)
    with db_session.run_session_scope() as s:
        return list(s.scalars(q.order_by(time_column.desc(), DecisionTraceRow.correlation_id.desc()).limit(limit)))


def list_decision_traces(limit: int = 100) -> list[DecisionTraceSummary]:
    """Mới nhất trước."""
    _ensure()
    q = select(DecisionTraceRow).order_by(DecisionTraceRow.decided_at.desc()).limit(limit)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_trace(r) for r in s.scalars(q)]


def list_decision_traces_for_temporal_lookup(
    start: datetime,
    end: datetime,
    *,
    booking_id: str | None = None,
    inclusive_end: bool = False,
    lookback: timedelta = timedelta(days=1),
    limit: int = 100,
    cursor: tuple[datetime, int, str] | None = None,
) -> dict:
    """Indexed candidate fetch for G1-F06 / G2-F04 temporal overlap & as-of resolution (no schema migration).

    Separates in-window ascending pagination from prior-boundary lookup so non-overlapping
    historical traces never starve `limit`. Always returns station-wide superseding timeline
    metadata so booking-filtered queries see station-level superseding decisions.
    """
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("Trace lookup boundaries must be timezone-aware")
    if end < start or end - start > timedelta(days=31):
        raise ValueError("Trace lookup window must satisfy 0 <= end - start <= 31 days")
    if lookback < timedelta(0):
        raise ValueError("lookback must be non-negative")
    if not 1 <= limit <= 100:
        raise ValueError("Trace limit must be between 1 and 100")

    _ensure()

    def _base_query():
        if booking_id is not None:
            return (
                select(
                    DecisionTraceRow.correlation_id,
                    DecisionTraceRow.decided_at,
                    DecisionTraceRow.schedule_version,
                    DecisionTraceRow.closed,
                    DecisionTraceRow.full_payload,
                )
                .join(
                    DecisionTraceBookingRow,
                    DecisionTraceBookingRow.correlation_id == DecisionTraceRow.correlation_id,
                )
                .where(DecisionTraceBookingRow.booking_id == booking_id),
                DecisionTraceBookingRow.decided_at,
            )
        return (
            select(
                DecisionTraceRow.correlation_id,
                DecisionTraceRow.decided_at,
                DecisionTraceRow.schedule_version,
                DecisionTraceRow.closed,
                DecisionTraceRow.full_payload,
            ),
            DecisionTraceRow.decided_at,
        )

    with db_session.run_session_scope() as s:
        # 1. In-window query ordered ASC (with optional keyset cursor) so prior traces never consume `limit`
        q, time_col = _base_query()
        upper = time_col <= end if inclusive_end else time_col < end
        in_window_q = q.where(time_col >= start, upper)
        if cursor is not None:
            c_dt, c_ver, c_cid = cursor
            in_window_q = in_window_q.where(
                (time_col > c_dt)
                | ((time_col == c_dt) & (DecisionTraceRow.schedule_version > c_ver))
                | (
                    (time_col == c_dt)
                    & (DecisionTraceRow.schedule_version == c_ver)
                    & (DecisionTraceRow.correlation_id > c_cid)
                )
            )
        in_window_q = in_window_q.order_by(
            time_col.asc(), DecisionTraceRow.schedule_version.asc(), DecisionTraceRow.correlation_id.asc()
        ).limit(limit + 1)
        window_rows = list(s.execute(in_window_q).all())
        truncated = len(window_rows) > limit
        if truncated:
            window_rows = window_rows[:limit]

        # 2. Prior-boundary query (only on first page): latest decided_at strictly before `start`
        prior_rows = []
        if cursor is None:
            prior_q, prior_col = _base_query()
            latest_prior = s.execute(
                prior_q.where(prior_col < start)
                .order_by(
                    prior_col.desc(),
                    DecisionTraceRow.schedule_version.desc(),
                    DecisionTraceRow.correlation_id.desc(),
                )
                .limit(1)
            ).first()
            if latest_prior is not None:
                prior_ties_q, prior_ties_col = _base_query()
                prior_rows = list(
                    s.execute(
                        prior_ties_q.where(prior_ties_col == latest_prior.decided_at)
                        .order_by(DecisionTraceRow.schedule_version.asc(), DecisionTraceRow.correlation_id.asc())
                        .limit(20)
                    ).all()
                )

        seen_cids: set[str] = set()
        traces: list[dict] = []
        legacy_summary_only_ids: list[str] = []
        earliest_dt: datetime | None = None
        for row in [*prior_rows, *window_rows]:
            if row.correlation_id in seen_cids:
                continue
            seen_cids.add(row.correlation_id)
            if earliest_dt is None or row.decided_at < earliest_dt:
                earliest_dt = row.decided_at
            if row.full_payload is None:
                legacy_summary_only_ids.append(row.correlation_id)
            else:
                traces.append(row.full_payload)

        # 3. Station-wide superseding timeline (uses ix_decision_traces_decided)
        timeline_start = earliest_dt if earliest_dt is not None else start
        timeline_upper = DecisionTraceRow.decided_at <= end if inclusive_end else DecisionTraceRow.decided_at < end
        station_timeline_rows = list(
            s.execute(
                select(
                    DecisionTraceRow.correlation_id,
                    DecisionTraceRow.decided_at,
                    DecisionTraceRow.schedule_version,
                )
                .where(DecisionTraceRow.decided_at >= timeline_start, timeline_upper)
                .order_by(
                    DecisionTraceRow.decided_at.asc(),
                    DecisionTraceRow.schedule_version.asc(),
                    DecisionTraceRow.correlation_id.asc(),
                )
                .limit(500)
            ).all()
        )
        station_timeline = [
            {
                "correlation_id": r.correlation_id,
                "decided_at": r.decided_at,
                "schedule_version": r.schedule_version,
            }
            for r in station_timeline_rows
        ]

        after_cond = DecisionTraceRow.decided_at > end if inclusive_end else DecisionTraceRow.decided_at >= end
        next_row = s.execute(
            select(
                DecisionTraceRow.correlation_id,
                DecisionTraceRow.decided_at,
                DecisionTraceRow.schedule_version,
            )
            .where(after_cond)
            .order_by(
                DecisionTraceRow.decided_at.asc(),
                DecisionTraceRow.schedule_version.asc(),
                DecisionTraceRow.correlation_id.asc(),
            )
            .limit(1)
        ).first()
        latest_row = s.execute(
            select(
                DecisionTraceRow.correlation_id,
                DecisionTraceRow.decided_at,
                DecisionTraceRow.schedule_version,
            )
            .order_by(
                DecisionTraceRow.decided_at.desc(),
                DecisionTraceRow.schedule_version.desc(),
                DecisionTraceRow.correlation_id.desc(),
            )
            .limit(1)
        ).first()

    return {
        "traces": traces,
        "legacy_summary_only_ids": legacy_summary_only_ids,
        "truncated": truncated,
        "station_timeline": station_timeline,
        "next_trace": (
            {
                "correlation_id": next_row.correlation_id,
                "decided_at": next_row.decided_at,
                "schedule_version": next_row.schedule_version,
            }
            if next_row is not None
            else None
        ),
        "latest_trace": (
            {
                "correlation_id": latest_row.correlation_id,
                "decided_at": latest_row.decided_at,
                "schedule_version": latest_row.schedule_version,
            }
            if latest_row is not None
            else None
        ),
    }


# ---- Thông báo (FR15) -------------------------------------------------------------------


def list_notifications(resident_id: str) -> list[Notification]:
    """Mới nhất trước."""
    _ensure()
    q = (
        select(NotificationRow)
        .where(NotificationRow.resident_id == resident_id)
        .order_by(NotificationRow.created_at.desc())
    )
    with db_session.run_session_scope() as s:
        return [mappers.row_to_notification(r) for r in s.scalars(q)]


def add_notification(resident_id: str, notification: Notification) -> None:
    _ensure()
    with db_session.run_session_scope() as s:
        s.merge(mappers.notification_to_row(resident_id, notification))


def mark_notification_read(notification_id: str, resident_id: str) -> Notification | None:
    """Đánh dấu đã đọc; None nếu không có hoặc không thuộc cư dân này (không lộ thông báo người khác)."""
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(NotificationRow, notification_id)
        if row is None or row.resident_id != resident_id:
            return None
        if row.read_at is None:
            row.read_at = datetime.now(UTC)
        return mappers.row_to_notification(row)


def mark_all_notifications_read(resident_id: str) -> int:
    """G18 — đánh dấu tất cả thông báo chưa đọc của cư dân là đã đọc; trả số lượng đã cập nhật."""
    _ensure()
    now = datetime.now(UTC)
    with db_session.run_session_scope() as s:
        rows = s.scalars(
            select(NotificationRow)
            .where(NotificationRow.resident_id == resident_id)
            .where(NotificationRow.read_at.is_(None))
        ).all()
        for r in rows:
            r.read_at = now
        return len(rows)


# ---- Chuỗi thời gian cho S5 (FR16) ------------------------------------------------------


def append_event(event: StationEvent) -> None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = mappers.event_to_row(event)
        if event.type not in (EventType.HARD_LIMIT_VIOLATED, EventType.BOOKING_CREATED, EventType.VEHICLE_ARRIVED):
            s.add(row)
            return
        values = {
            column.key: getattr(row, column.key) for column in StationEventRow.__table__.columns if column.key != "seq"
        }
        s.execute(
            pg_insert(StationEventRow.__table__)
            .values(**{**values, "run_id": s.scope.run_id})
            .on_conflict_do_nothing(index_elements=["run_id", "event_id"])
        )


def list_events(limit: int = 50, before: int | None = None) -> list[StationEvent]:
    """Mới nhất trước; `before` = con trỏ seq."""
    _ensure()
    q = select(StationEventRow)
    if before is not None:
        q = q.where(StationEventRow.seq < before)
    q = q.order_by(StationEventRow.seq.desc()).limit(limit)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_event(r) for r in s.scalars(q)]


def append_load_point(point: LoadPoint) -> None:
    _ensure()
    with db_session.run_session_scope() as s:
        s.merge(mappers.load_point_to_row(point))


def list_load_points(since: datetime) -> list[LoadPoint]:
    """Tăng dần theo thời gian."""
    _ensure()
    q = select(LoadPointRow).where(LoadPointRow.ts >= since).order_by(LoadPointRow.ts)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_load_point(r) for r in s.scalars(q)]


# ---- AI-1 Gate G2: Negotiation proposals, consents, and vehicle revisions ----------------


PersistProposalOutcome = Literal[
    "created", "superseded", "kept_existing", "cooldown", "blocked_approved", "stale_conflict"
]


def _subject_commitment_changed(existing: ProposalRecord, candidate: ProposalRecord) -> bool:
    """Compare subject-only commitment & constraints (never station-global booking_version — B02)."""
    if existing.subject_fingerprint is not None and candidate.subject_fingerprint is not None:
        return existing.subject_fingerprint != candidate.subject_fingerprint
    return (
        existing.conflict.effective.target_soc_pct != candidate.conflict.effective.target_soc_pct
        or existing.conflict.effective.deadline != candidate.conflict.effective.deadline
    )


def _expire_overdue_in_session(s, now: datetime, *, booking_id: str | None = None) -> list[ProposalRecord]:
    q = (
        select(NegotiationProposalRow)
        .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
        .where(NegotiationProposalRow.expires_at <= now)
    )
    if booking_id is not None:
        q = q.where(NegotiationProposalRow.booking_id == booking_id)
    expired: list[ProposalRecord] = []
    for row in s.scalars(q).all():
        existing = mappers.row_to_negotiation_proposal(row)
        record = existing.model_copy(
            update={"status": ProposalStatus.EXPIRED, "updated_at": now, "status_reason": "ttl_expired"}
        )
        cols = mappers.negotiation_proposal_columns(record)
        update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
        result = s.execute(
            update(NegotiationProposalRow)
            .where(NegotiationProposalRow.proposal_id == existing.proposal_id)
            .where(NegotiationProposalRow.version == existing.version)
            .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
            .where(NegotiationProposalRow.expires_at <= now)
            .values(**update_values)
        )
        if result.rowcount == 1:
            expired.append(record)
    if expired:
        s.flush()
    return expired


def expire_overdue_negotiation_proposals(now: datetime, *, booking_id: str | None = None) -> list[ProposalRecord]:
    """Atomically expire PROPOSED negotiation proposals whose TTL has elapsed at `now`."""
    _ensure()
    with db_session.run_session_scope() as s:
        return _expire_overdue_in_session(s, now, booking_id=booking_id)


def invalidate_open_negotiation_proposals(
    booking_id: str, *, now: datetime, reason: str = "booking_changed"
) -> list[ProposalRecord]:
    """Supersede open PROPOSED negotiation proposals for a booking after FR8 change/cancel."""
    _ensure()
    with db_session.run_session_scope() as s:
        q = (
            select(NegotiationProposalRow)
            .where(NegotiationProposalRow.booking_id == booking_id)
            .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
        )
        updated: list[ProposalRecord] = []
        for row in s.scalars(q).all():
            existing = mappers.row_to_negotiation_proposal(row)
            record = existing.model_copy(
                update={"status": ProposalStatus.SUPERSEDED, "updated_at": now, "status_reason": reason}
            )
            cols = mappers.negotiation_proposal_columns(record)
            update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
            res = s.execute(
                update(NegotiationProposalRow)
                .where(NegotiationProposalRow.proposal_id == existing.proposal_id)
                .where(NegotiationProposalRow.version == existing.version)
                .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
                .values(**update_values)
            )
            if res.rowcount == 1:
                updated.append(record)
        if updated:
            s.flush()
        return updated


def persist_negotiation_proposal(
    proposal: ProposalRecord,
    *,
    now: datetime,
    cooldown_minutes: int,
    deterioration_kwh: float,
) -> tuple[PersistProposalOutcome, ProposalRecord]:
    """Persist a server-verified proposal enforcing C10 unique active, cooldown, and escalation."""
    if proposal.status != ProposalStatus.PROPOSED:
        raise ValueError("Only PROPOSED negotiation records may be persisted as new proposals")
    _ensure()
    booking_id = proposal.conflict.booking_id
    new_shortfall = proposal.conflict.effective.shortfall_kwh or 0.0
    try:
        with db_session.run_session_scope() as s:
            _expire_overdue_in_session(s, now, booking_id=booking_id)
            active_row = s.scalars(
                select(NegotiationProposalRow)
                .where(NegotiationProposalRow.booking_id == booking_id)
                .where(NegotiationProposalRow.status.in_(ACTIVE_PROPOSAL_STATUSES))
                .limit(1)
            ).first()
            if active_row is not None:
                existing = mappers.row_to_negotiation_proposal(active_row)
                if existing.status == ProposalStatus.APPROVED:
                    return "blocked_approved", existing
                old_shortfall = existing.conflict.effective.shortfall_kwh or 0.0
                deteriorated = (new_shortfall - old_shortfall) >= deterioration_kwh
                commitment_changed = _subject_commitment_changed(existing, proposal)
                if not (deteriorated or commitment_changed):
                    return "kept_existing", existing
                superseded = existing.model_copy(
                    update={
                        "status": ProposalStatus.SUPERSEDED,
                        "updated_at": now,
                        "superseded_by_proposal_id": proposal.proposal_id,
                        "status_reason": "deterioration_escalated" if deteriorated else "commitment_changed",
                    }
                )
                sup_values = {
                    k: v for k, v in mappers.negotiation_proposal_columns(superseded).items() if k != "proposal_id"
                }
                result = s.execute(
                    update(NegotiationProposalRow)
                    .where(NegotiationProposalRow.proposal_id == existing.proposal_id)
                    .where(NegotiationProposalRow.version == existing.version)
                    .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
                    .values(**sup_values)
                )
                if result.rowcount != 1:
                    latest_row = s.get(NegotiationProposalRow, existing.proposal_id)
                    current = mappers.row_to_negotiation_proposal(latest_row) if latest_row else existing
                    return "stale_conflict", current
                s.flush()
                replacement = proposal.model_copy(
                    update={
                        "version": existing.version + 1,
                        "supersedes_proposal_id": existing.proposal_id,
                        "updated_at": now,
                    }
                )
                s.add(mappers.negotiation_proposal_to_row(replacement))
                return "superseded", replacement

            latest_row = s.scalars(
                select(NegotiationProposalRow)
                .where(NegotiationProposalRow.booking_id == booking_id)
                .where(NegotiationProposalRow.status != ProposalStatus.SUPERSEDED.value)
                .order_by(NegotiationProposalRow.created_at.desc(), NegotiationProposalRow.version.desc())
                .limit(1)
            ).first()
            if latest_row is not None:
                latest = mappers.row_to_negotiation_proposal(latest_row)
                anchor = (
                    latest.decided_at
                    if latest.decided_at and latest.decided_at >= latest.created_at
                    else latest.created_at
                )
                within_cooldown = (now - anchor) < timedelta(minutes=cooldown_minutes)
                old_shortfall = latest.conflict.effective.shortfall_kwh or 0.0
                deteriorated = (new_shortfall - old_shortfall) >= deterioration_kwh
                commitment_changed = _subject_commitment_changed(latest, proposal)
                if within_cooldown and not deteriorated and not commitment_changed:
                    return "cooldown", latest

            created = proposal.model_copy(update={"updated_at": now})
            s.add(mappers.negotiation_proposal_to_row(created))
            return "created", created
    except IntegrityError as exc:
        if not is_unique_violation(exc, "uq_negotiation_proposals_one_active_per_booking"):
            raise
        active = get_active_negotiation_proposal(booking_id)
        if active is not None:
            return ("blocked_approved" if active.status == ProposalStatus.APPROVED else "kept_existing"), active
        raise


def get_negotiation_proposal(proposal_id: str) -> ProposalRecord | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(NegotiationProposalRow, proposal_id)
        return mappers.row_to_negotiation_proposal(row) if row else None


def get_active_negotiation_proposal(booking_id: str) -> ProposalRecord | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.scalars(
            select(NegotiationProposalRow)
            .where(NegotiationProposalRow.booking_id == booking_id)
            .where(NegotiationProposalRow.status.in_(ACTIVE_PROPOSAL_STATUSES))
            .limit(1)
        ).first()
        return mappers.row_to_negotiation_proposal(row) if row else None


def list_negotiation_proposals(
    *,
    owner_id: str | None = None,
    station_id: str | None = None,
    booking_id: str | None = None,
    status: ProposalStatus | None = None,
    limit: int = 100,
) -> list[ProposalRecord]:
    """Newest first."""
    _ensure()
    q = select(NegotiationProposalRow)
    if owner_id is not None:
        q = q.where(NegotiationProposalRow.owner_id == owner_id)
    if station_id is not None:
        q = q.where(NegotiationProposalRow.station_id == station_id)
    if booking_id is not None:
        q = q.where(NegotiationProposalRow.booking_id == booking_id)
    if status is not None:
        q = q.where(NegotiationProposalRow.status == status.value)
    q = q.order_by(NegotiationProposalRow.created_at.desc(), NegotiationProposalRow.version.desc()).limit(limit)
    with db_session.run_session_scope() as s:
        return [mappers.row_to_negotiation_proposal(r) for r in s.scalars(q)]


def list_recovery_required_proposals(
    *, station_id: str | None = None, include_all_approved: bool = False
) -> list[ProposalRecord]:
    _ensure()
    if include_all_approved:
        condition = or_(
            NegotiationProposalRow.recovery_required.is_(True),
            NegotiationProposalRow.status == ProposalStatus.APPROVED.value,
        )
    else:
        condition = NegotiationProposalRow.recovery_required.is_(True)
    q = select(NegotiationProposalRow).where(condition)
    if station_id is not None:
        q = q.where(NegotiationProposalRow.station_id == station_id)
    q = q.order_by(NegotiationProposalRow.created_at.asc())
    with db_session.run_session_scope() as s:
        return [mappers.row_to_negotiation_proposal(r) for r in s.scalars(q)]


def get_vehicle_revision(revision_id: str) -> VehicleRevisionRecord | None:
    _ensure()
    with db_session.run_session_scope() as s:
        row = s.get(VehicleRevisionRow, revision_id)
        return mappers.row_to_vehicle_revision(row) if row else None


def find_negotiation_consent_by_idempotency(resident_id: str, idempotency_key: str) -> NegotiationConsentRecord | None:
    _ensure()
    q = (
        select(NegotiationConsentRow)
        .where(NegotiationConsentRow.resident_id == resident_id)
        .where(NegotiationConsentRow.idempotency_key == idempotency_key)
        .limit(1)
    )
    with db_session.run_session_scope() as s:
        row = s.scalars(q).first()
        return mappers.row_to_negotiation_consent(row) if row else None


def list_negotiation_consents(
    *, proposal_id: str | None = None, booking_id: str | None = None
) -> list[NegotiationConsentRecord]:
    _ensure()
    q = select(NegotiationConsentRow)
    if proposal_id is not None:
        q = q.where(NegotiationConsentRow.proposal_id == proposal_id)
    if booking_id is not None:
        q = q.where(NegotiationConsentRow.booking_id == booking_id)
    q = q.order_by(NegotiationConsentRow.recorded_at.desc())
    with db_session.run_session_scope() as s:
        return [mappers.row_to_negotiation_consent(r) for r in s.scalars(q)]


def list_vehicle_revisions(
    *, booking_id: str | None = None, proposal_id: str | None = None
) -> list[VehicleRevisionRecord]:
    _ensure()
    q = select(VehicleRevisionRow)
    if booking_id is not None:
        q = q.where(VehicleRevisionRow.booking_id == booking_id)
    if proposal_id is not None:
        q = q.where(VehicleRevisionRow.proposal_id == proposal_id)
    q = q.order_by(VehicleRevisionRow.applied_at.desc())
    with db_session.run_session_scope() as s:
        return [mappers.row_to_vehicle_revision(r) for r in s.scalars(q)]


def update_negotiation_proposal_options(
    proposal: ProposalRecord,
    *,
    expected_version: int,
) -> ProposalRecord | None:
    """Atomically persist counter-offer option addition / preference invalidation with version bump (G3/C06)."""
    if proposal.status != ProposalStatus.PROPOSED or proposal.version != expected_version + 1:
        raise ValueError("update_negotiation_proposal_options requires PROPOSED with version == expected_version + 1")
    _ensure()
    cols = mappers.negotiation_proposal_columns(proposal)
    update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
    with db_session.run_session_scope() as s:
        result = s.execute(
            update(NegotiationProposalRow)
            .where(NegotiationProposalRow.proposal_id == proposal.proposal_id)
            .where(NegotiationProposalRow.version == expected_version)
            .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
            .values(**update_values)
        )
        if result.rowcount != 1:
            return None
        return proposal


def reject_negotiation_proposal(
    proposal: ProposalRecord,
    *,
    expected_version: int,
    consent: NegotiationConsentRecord,
) -> ProposalRecord | None:
    """Atomically transition PROPOSED -> REJECTED and record consent; returns None on CAS miss."""
    if proposal.status != ProposalStatus.REJECTED:
        raise ValueError("reject_negotiation_proposal requires a REJECTED target record")
    _ensure()
    cols = mappers.negotiation_proposal_columns(proposal)
    update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
    try:
        with db_session.run_session_scope() as s:
            result = s.execute(
                update(NegotiationProposalRow)
                .where(NegotiationProposalRow.proposal_id == proposal.proposal_id)
                .where(NegotiationProposalRow.version == expected_version)
                .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
                .values(**update_values)
            )
            if result.rowcount != 1:
                return None
            s.add(mappers.negotiation_consent_to_row(consent))
            return proposal
    except IntegrityError as exc:
        if is_unique_violation(exc, "uq_negotiation_consents_resident_idempotency"):
            raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác") from exc
        raise


def begin_negotiation_apply(
    proposal: ProposalRecord,
    *,
    expected_version: int,
    consent: NegotiationConsentRecord,
    revision: VehicleRevisionRecord,
) -> ProposalRecord | None:
    """Stage 1 durable intent: PROPOSED -> APPROVED (recovery_required=True) + consent + pending revision."""
    if proposal.status != ProposalStatus.APPROVED or not proposal.recovery_required:
        raise ValueError("begin_negotiation_apply requires APPROVED with recovery_required=True")
    if revision.status != "recovery_pending":
        raise ValueError("begin_negotiation_apply requires a recovery_pending revision record")
    _ensure()
    cols = mappers.negotiation_proposal_columns(proposal)
    update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
    try:
        with db_session.run_session_scope() as s:
            result = s.execute(
                update(NegotiationProposalRow)
                .where(NegotiationProposalRow.proposal_id == proposal.proposal_id)
                .where(NegotiationProposalRow.version == expected_version)
                .where(NegotiationProposalRow.status == ProposalStatus.PROPOSED.value)
                .values(**update_values)
            )
            if result.rowcount != 1:
                return None
            s.add(mappers.negotiation_consent_to_row(consent))
            s.flush()
            s.add(mappers.vehicle_revision_to_row(revision))
            return proposal
    except IntegrityError as exc:
        if is_unique_violation(exc, "uq_negotiation_consents_resident_idempotency"):
            raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác") from exc
        raise


def complete_negotiation_apply(
    booking: Booking,
    proposal: ProposalRecord,
    revision: VehicleRevisionRecord,
) -> ProposalRecord:
    """Stage 2 atomic DB commit: CAS APPROVED -> APPLIED + pending revision -> applied + revised Booking."""
    if proposal.status != ProposalStatus.APPLIED or proposal.recovery_required or not proposal.applied:
        raise ValueError("complete_negotiation_apply requires APPLIED with recovery_required=False")
    if revision.status != "applied":
        raise ValueError("complete_negotiation_apply requires an applied revision record")
    _ensure()
    cols = mappers.negotiation_proposal_columns(proposal)
    update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
    rev_values = {k: v for k, v in mappers.vehicle_revision_columns(revision).items() if k != "revision_id"}
    with db_session.run_session_scope() as s:
        prop_res = s.execute(
            update(NegotiationProposalRow)
            .where(NegotiationProposalRow.proposal_id == proposal.proposal_id)
            .where(NegotiationProposalRow.version == proposal.version)
            .where(NegotiationProposalRow.status == ProposalStatus.APPROVED.value)
            .where(NegotiationProposalRow.chosen_option_id == proposal.chosen_option_id)
            .values(**update_values)
        )
        if prop_res.rowcount != 1:
            raise RuntimeError("Proposal left APPROVED state before apply completion")
        rev_res = s.execute(
            update(VehicleRevisionRow)
            .where(VehicleRevisionRow.revision_id == revision.revision_id)
            .where(VehicleRevisionRow.proposal_id == proposal.proposal_id)
            .where(VehicleRevisionRow.status == "recovery_pending")
            .values(**rev_values)
        )
        if rev_res.rowcount != 1:
            raise RuntimeError("Revision attempt left recovery_pending state before apply completion")
        s.merge(mappers.booking_to_row(booking))
        return proposal


def fail_negotiation_apply(
    proposal: ProposalRecord,
    revision: VehicleRevisionRecord | None = None,
) -> tuple[bool, ProposalRecord | None]:
    """Attempt-safe CAS compensation: APPROVED -> APPLY_FAILED and pending revision -> rolled_back (B01).

    Never overwrites a terminal proposal or revision record if the CAS on APPROVED misses.
    """
    if proposal.status != ProposalStatus.APPLY_FAILED or proposal.applied:
        raise ValueError("fail_negotiation_apply requires APPLY_FAILED with applied=False")
    _ensure()
    cols = mappers.negotiation_proposal_columns(proposal)
    update_values = {k: v for k, v in cols.items() if k != "proposal_id"}
    with db_session.run_session_scope() as s:
        stmt = (
            update(NegotiationProposalRow)
            .where(NegotiationProposalRow.proposal_id == proposal.proposal_id)
            .where(NegotiationProposalRow.version == proposal.version)
            .where(NegotiationProposalRow.status == ProposalStatus.APPROVED.value)
        )
        if proposal.chosen_option_id is not None:
            stmt = stmt.where(NegotiationProposalRow.chosen_option_id == proposal.chosen_option_id)
        result = s.execute(stmt.values(**update_values))
        if result.rowcount != 1:
            current_row = s.get(NegotiationProposalRow, proposal.proposal_id)
            current = mappers.row_to_negotiation_proposal(current_row) if current_row is not None else None
            return False, current
        if revision is not None:
            rev_values = {k: v for k, v in mappers.vehicle_revision_columns(revision).items() if k != "revision_id"}
            s.execute(
                update(VehicleRevisionRow)
                .where(VehicleRevisionRow.revision_id == revision.revision_id)
                .where(VehicleRevisionRow.proposal_id == proposal.proposal_id)
                .where(VehicleRevisionRow.status == "recovery_pending")
                .values(**rev_values)
            )
        return True, proposal
