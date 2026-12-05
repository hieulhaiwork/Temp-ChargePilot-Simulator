"""Fixture-only 0010 regression, invoked by smoke_launcher in an isolated snapshot."""

import json
import secrets
import sys

import psycopg
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from psycopg import sql
from sqlalchemy import text

from scripts.launcher import config, database
from src.db.session import make_engine


def fixtures(control, installation, results):
    choices = control.config.defaults()
    timezone = control.config.profiles[choices.profile]["timezone"]
    revision = ScriptDirectory(str(database.ROOT / "migrations")).get_revision("0011")
    accounts = {}
    for role in ("resident", "operator"):
        password = secrets.token_urlsafe(24)
        accounts[role] = config.Account(
            role=role,
            email=f"{role}@fixture.invalid",
            name=role,
            password=password,
            confirm=password,
            model="VINFAST_VF3_P001" if role == "resident" else None,
        )
    for case, roles in (("empty", ()), ("prepared", ("resident", "operator")), ("one_role", ("resident",))):
        data = installation | {"database": installation["database"] + "_" + case}
        with psycopg.connect(
            host="127.0.0.1",
            port=data["port"],
            dbname=installation["database"],
            user=data["admin"],
            password=data["admin_password"],
            connect_timeout=5,
            autocommit=True,
        ) as admin:
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(data["database"]), sql.Identifier(data["app"])
                )
            )
        url = database.Installations.url(data)
        control.processes.redact.protect([url])
        env = config.backend_env(control.config.settings(choices, url))
        control.processes.run(
            "Fixture head",
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=database.ROOT,
            env=env,
            timeout=90,
            quiet=True,
        )
        if roles:
            seed_fixture(control, [accounts[role] for role in roles], env)
        engine = make_engine(url, dedicated=True)
        try:
            with engine.begin() as connection:
                expected = retained_rows(connection)
                # Only these generated fixture DBs are downgraded. Reuse the exact 0011 operations.
                with Operations.context(MigrationContext.configure(connection)):
                    revision.module.downgrade()
                connection.execute(text("UPDATE alembic_version SET version_num = '0010'"))
            state = database.inspect_checkpoint(url, timezone)
            assert state.revision == "0010" and state.migrate and not state.used
            assert state.catalog == bool(roles) and set(row["role"] for row in state.accounts) == set(roles)
            if case == "empty":
                with engine.begin() as connection:
                    assert connection.scalar(database.OWNER_CHECK)
                    assert_refused(url, timezone)
                results["owner_lock_refusal"] = "PASS"
                with engine.connect() as connection:
                    connection.execute(
                        text(
                            "INSERT INTO runs (run_id, single_use_slot, owner_fence, status, created_at) VALUES ('fixture-history', 1, 'fixture-fence', 'created', now())"
                        )
                    )
                    # Commit so the read-only preflight can see the row. Restore the disposable fixture after the check.
                    connection.commit()
                    assert_refused(url, timezone)
                    connection.execute(text("DELETE FROM runs WHERE run_id = 'fixture-history'"))
                    connection.commit()
                results["operational_data_refusal"] = "PASS"
            missing = [value for role, value in accounts.items() if role not in roles]
            request = config.Provision(choices=choices, accounts=missing) if missing else config.Start(choices=choices)
            log_offset = len(control.processes.recent_logs())
            control._prepare_db(request, url, env)
            log = control.processes.recent_logs()[log_offset:]
            assert any("[Alembic upgrade head]" in row for row in log)
            assert any("[Seed catalog]" in row for row in log) == (not roles)
            assert any("[Seed tài khoản]" in row for row in log) == (len(roles) != 2)
            state = database.inspect_checkpoint(url, timezone)
            assert state.revision == "0011" and not state.migrate and state.catalog
            assert state.counts() == {"resident": 1, "operator": 1}
            with engine.connect() as connection:
                after = retained_rows(connection)
                assert all(set(rows) <= set(after[key]) for key, rows in expected.items())
                assert all(len(after[key]) == len(expected[key]) for key in expected if roles and key != "users")
                assert not connection.scalar(text("SELECT EXISTS (SELECT 1 FROM runs)"))
            log_offset = len(control.processes.recent_logs())
            control._prepare_db(config.Start(choices=choices), url, env)
            assert not any(
                tag in row
                for row in control.processes.recent_logs()[log_offset:]
                for tag in ("[Alembic upgrade head]", "[Seed catalog]", "[Seed tài khoản]")
            )
            results[case] = {"status": "PASS", "revision": state.revision, "head_reuse": "PASS"}
        finally:
            engine.dispose()


def seed_fixture(control, accounts, env):
    control.processes.run(
        "Fixture catalog",
        [sys.executable, "scripts/seed_catalog.py"],
        cwd=database.ROOT,
        env=env,
        timeout=90,
        quiet=True,
    )
    manifest = json.dumps(
        [
            {
                "role": item.role,
                "email": item.email,
                "vehicle_model": item.model,
                "password": item.password.get_secret_value(),
            }
            for item in accounts
        ]
    )
    control.processes.run(
        "Fixture account",
        [sys.executable, "scripts/seed_demo_accounts.py"],
        cwd=database.ROOT,
        env=env | {"SEED_USERS_JSON": manifest},
        timeout=90,
        quiet=True,
    )


def retained_rows(connection):
    queries = {
        "users": "SELECT user_id, email, role, password_hash FROM users",
        "vehicles": "SELECT vehicle_id, owner_id, model_id FROM owned_vehicles",
        "catalog": "SELECT model_revision_id, content_hash FROM vehicle_model_revisions",
        "tariffs": "SELECT version_id, content_hash FROM tariff_versions",
    }
    return {key: connection.execute(text(query)).all() for key, query in queries.items()}


def assert_refused(url, timezone):
    try:
        database.inspect_checkpoint(url, timezone)
    except config.LauncherError as exc:
        assert "Revision PostgreSQL không phù hợp" in str(exc)
    else:
        raise AssertionError("0010 preflight should refuse this fixture")
