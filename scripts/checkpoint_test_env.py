"""Explicit synthetic credentials and catalog provisioning for checkpoint tooling."""

import json
import os
import re
from uuid import uuid4

from scripts.pg_test_schema import SCHEMA_PATTERN
from scripts.seed_catalog import load_manifest, load_tariff_manifest
from src.db.session import postgresql_url
from src.services import repository

OPERATOR = {"email": "operator@example.invalid", "password": "synthetic-operator-only", "role": "operator"}
RESIDENT = {
    "email": "resident@example.invalid",
    "password": "synthetic-resident-only",
    "role": "resident",
    "vehicle_model": "VINFAST_VF3_P001",
}


def seed_catalogs(url: str) -> None:
    repository.seed_vehicle_catalog(url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(url, load_tariff_manifest(), test_schema=True)


def checkpoint_environment(test_url: str, database_url: str, *, resident: bool = False) -> dict[str, str]:
    base = postgresql_url(test_url)
    scoped = postgresql_url(database_url)
    options = scoped.query.get("options", "")
    match = re.fullmatch(rf"-csearch_path=({SCHEMA_PATTERN})", str(options))
    if (
        match is None
        or (base.database, base.username) != ("chargepilot_test", "chargepilot_test")
        or scoped.difference_update_query(["options"]) != base
    ):
        raise ValueError("Expected an isolated schema in the declared PostgreSQL test database")
    return {
        "APP_ENV": "test",
        "APP_HOST": "127.0.0.1",
        "G7_ISOLATED_CHECKPOINT": "true",
        "CHARGEPILOT_DEMO_ENABLED": "1",
        "INTERACTIVE_SCENARIO": "typical_day",
        "INTERACTIVE_RUN_ID": uuid4().hex,
        "STATION_PROFILE": "hybrid_9port",
        "CONTROL_LOOP_ENABLED": "true",
        "DATABASE_URL": database_url,
        "TEST_DATABASE_URL": test_url,
        "G7_TEST_SCHEMA": match[1],
        "JWT_SECRET": uuid4().hex + uuid4().hex,
        "SEED_USERS_JSON": json.dumps([OPERATOR, RESIDENT] if resident else [OPERATOR]),
        "OPENAI_API_KEY": "",
        "OPENAI_BASE_URL": "",
        "GOOGLE_API_KEY": "",
        "LLM_PROVIDER": "mock",
        "ASR_PROVIDER": "mock",
        "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false",
        "LANGSMITH_TRACING_V2": "false",
    }


def configure_scratch_environment(test_url: str) -> None:
    """Drop inherited settings before importing or initializing the application."""
    os.environ.clear()
    os.environ.update(
        TEST_DATABASE_URL=test_url,
        APP_ENV="test",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_TRACING="false",
        LANGSMITH_TRACING_V2="false",
    )
