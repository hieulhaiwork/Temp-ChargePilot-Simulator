"""Môi trường chạy Alembic — dùng chung engine và metadata với ứng dụng (ADR-005).

Thứ tự lấy chuỗi kết nối: `-x url=…` → `sqlalchemy.url` do code đặt (test) → settings.database_url.
PostgreSQL dùng DDL trực tiếp và transaction.
"""

import os
import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import inspect, text

from src.config import get_settings
from src.db import tables  # noqa: F401 — import để 9 bảng đăng ký vào Base.metadata
from src.db.base import Base
from src.db.session import SAFE_CONNECTION_OPTIONS, checkpoint_url, make_engine, postgresql_url
from src.db.types import UtcDateTime

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata
CHECKPOINT_0006_TABLES = {
    "users",
    "bookings",
    "idempotency_keys",
    "schedule_plans",
    "approvals",
    "decision_log",
    "notifications",
    "station_events",
    "load_points",
    "decision_traces",
    "decision_trace_bookings",
    "negotiation_proposals",
    "negotiation_consents",
    "vehicle_revisions",
    "runs",
}
VEHICLE_CATALOG_TABLES = {"vehicle_models", "vehicle_model_revisions"}
CHECKPOINT_0007_TABLES = CHECKPOINT_0006_TABLES | VEHICLE_CATALOG_TABLES | {"run_vehicle_revisions"}
CATALOG_TABLES = VEHICLE_CATALOG_TABLES | {"tariff_versions", "tariff_periods"}
CHECKPOINT_0008_TABLES = CHECKPOINT_0007_TABLES | {"tariff_versions", "tariff_periods"}


def _database_url() -> str:
    overrides = context.get_x_argument(as_dictionary=True)
    if "url" in overrides:
        return overrides["url"]
    configured = config.get_main_option("sqlalchemy.url")
    return configured if configured is not None else get_settings().database_url


def _render_item(type_: str, obj, autogen_context):
    """Revision KHÔNG import code ứng dụng: UtcDateTime được ghi thành kiểu gốc của nó."""
    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=postgresql_url(_database_url()),
        target_metadata=target_metadata,
        literal_binds=True,
        render_item=_render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def _online_test_schema(url: str) -> str | None:
    """Recognize an explicit generated fixture URL before attempting a connection."""
    parsed = postgresql_url(url)
    test_url = os.getenv("TEST_DATABASE_URL")
    options = parsed.query.get("options")
    if test_url and isinstance(options, str):
        match = re.fullmatch(r"-csearch_path=(cp_test_[0-9a-f]{32})", options)
        if match:
            base = postgresql_url(test_url)
            expected = base.set(query={**base.query, "options": options})
            if (
                parsed == expected
                and base.database == base.username == "chargepilot_test"
                and not (set(base.query) - SAFE_CONNECTION_OPTIONS)
            ):
                return match[1]
    return None


def _guard_online_target(url: str, connection, test_schema: str | None) -> None:
    """G7.1 can migrate generated fixture schemas or a fresh local checkpoint only."""
    parsed = postgresql_url(url)
    database, role, schema, privileged = connection.execute(
        text(
            "SELECT current_database(), current_user, current_schema(), "
            "(SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user)"
        )
    ).one()
    if test_schema is not None:
        if (database, role, schema, privileged) != ("chargepilot_test", "chargepilot_test", test_schema, False):
            raise ValueError("G7.1 refused a non-isolated test migration target.")
        return
    if database != parsed.database or role != parsed.username or schema != "public" or privileged:
        raise ValueError("G7.1 requires local dedicated database and non-admin role.")
    if not connection.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(current_schema()::text, 701019))")
    ):
        raise ValueError("Checkpoint is in use by another process")
    existing = set(inspect(connection).get_table_names())
    if not existing:
        return
    refusal = "G7.3 refuses to migrate historical PostgreSQL data; provision a fresh checkpoint."
    if "alembic_version" not in existing:
        raise ValueError(refusal)
    revisions = set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
    if revisions == {"0006"} and existing == CHECKPOINT_0006_TABLES | {"alembic_version"}:
        operational = CHECKPOINT_0006_TABLES
    elif revisions == {"0007"} and existing == CHECKPOINT_0007_TABLES | {"alembic_version"}:
        operational = CHECKPOINT_0007_TABLES - VEHICLE_CATALOG_TABLES
    elif revisions == {"0008"} and existing == CHECKPOINT_0008_TABLES | {"alembic_version"}:
        operational = CHECKPOINT_0008_TABLES - CATALOG_TABLES
    elif revisions == {"0009"} and existing == CHECKPOINT_0008_TABLES | {"alembic_version"}:
        operational = CHECKPOINT_0008_TABLES - CATALOG_TABLES
    elif revisions == {"0010"} and existing == {*target_metadata.tables, "alembic_version"}:
        operational = target_metadata.tables.keys() - CATALOG_TABLES - {"users", "owned_vehicles"}
    elif revisions == {context.get_head_revision()} and existing == {*target_metadata.tables, "alembic_version"}:
        # Already at head: no schema or data migration. The advisory lock still
        # excludes an active runtime. Never import a historical older revision.
        return
    else:
        raise ValueError(refusal)
    if any(connection.scalar(text(f'SELECT EXISTS (SELECT 1 FROM "{table}")')) for table in sorted(operational)):
        raise ValueError(refusal)


def run_migrations_online() -> None:
    url = _database_url()
    test_schema = _online_test_schema(url)
    if test_schema is None:
        checkpoint_url(url)
        settings = get_settings()
        if (
            settings.app_env != "development"
            or not settings.g7_isolated_checkpoint
            or context.get_revision_argument() != context.get_head_revision()
        ):
            raise ValueError("G7.1 online migration requires explicit local isolated checkpoint upgrade head.")
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            _guard_online_target(url, connection, test_schema)
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_item=_render_item,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
