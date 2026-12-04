"""Provision only generated, disposable PostgreSQL schemas in a dedicated test DB."""

import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from src.db.session import SAFE_CONNECTION_OPTIONS, make_engine, postgresql_url

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATTERN = r"cp_test_[0-9a-f]{32}"


def base_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        raise ValueError("Set TEST_DATABASE_URL to the dedicated chargepilot_test PostgreSQL database and role.")
    parsed = postgresql_url(url)
    if parsed.database != "chargepilot_test" or parsed.username != "chargepilot_test":
        raise ValueError("TEST_DATABASE_URL requires database and role chargepilot_test.")
    # Don't allow query parameters to redirect to a different database/user/search_path.
    if set(parsed.query) - SAFE_CONNECTION_OPTIONS:
        raise ValueError("TEST_DATABASE_URL contains unsupported connection options.")
    return parsed.render_as_string(hide_password=False)


def schema_url(schema: str) -> str:
    if not re.fullmatch(SCHEMA_PATTERN, schema):
        raise ValueError("Invalid isolated schema name")
    base = postgresql_url(base_url())
    return base.set(query={**base.query, "options": f"-csearch_path={schema}"}).render_as_string(hide_password=False)


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@contextmanager
def isolated_schema(schema: str | None = None, *, migrate: bool = False):
    schema = schema or f"cp_test_{uuid4().hex}"
    url = schema_url(schema)
    engine = make_engine(base_url(), dedicated=True)
    created = False
    try:
        with engine.begin() as conn:
            identity = conn.execute(
                text(
                    "SELECT current_database(), current_user, "
                    "(SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user)"
                )
            ).one()
            if tuple(identity) != ("chargepilot_test", "chargepilot_test", False):
                raise ValueError("Refusing non-test database or privileged test role.")
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        if migrate:
            command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        try:
            if created:
                with engine.begin() as conn:
                    conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            engine.dispose()


@contextmanager
def research_run_scope(url: str):
    """Explicit historical fixture scope for evaluation. Never a product startup path."""
    from src.models.run import RunScope

    parsed = postgresql_url(url)
    match = re.fullmatch(r"-csearch_path=(cp_test_[0-9a-f]{32})", str(parsed.query.get("options", "")))
    if match is None or parsed != postgresql_url(schema_url(match[1])):
        raise ValueError("Research run requires the designated isolated test schema")
    engine = make_engine(url, dedicated=True)
    try:
        with engine.connect() as conn:
            identity = conn.execute(
                text(
                    "SELECT current_database(), current_user, current_schema(), "
                    "(SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user)"
                )
            ).one()
            if tuple(identity) != ("chargepilot_test", "chargepilot_test", match[1], False):
                raise ValueError("Refusing non-test research scope")
            if not conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(current_schema()::text, 701019))")):
                raise ValueError("Research schema already owned")
            scope = RunScope(f"research-{uuid4().hex}", uuid4().hex, conn.scalar(text("SELECT pg_backend_pid()")))
            conn.execute(
                text(
                    "INSERT INTO runs (run_id,single_use_slot,owner_fence,status,created_at) "
                    "VALUES (:run_id,1,:fence,'active',now())"
                ),
                {"run_id": scope.run_id, "fence": scope.owner_fence},
            )
            conn.commit()
            yield scope
    finally:
        engine.dispose()
