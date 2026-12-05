"""Focused G8.1 contracts. No test connects to a product database or a live LLM."""

import http.client
import json
import socket
import sys
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from pydantic import ValidationError

from scripts import demo_launcher
from scripts.launcher import config, controller, database, processes


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        config,
        "dotenv_values",
        lambda _: {
            "APP_ENV": "production",
            "OPENAI_API_KEY": "fixture-api-secret",
            "GOOGLE_API_KEY": "fixture-voice-secret",
            "OPENAI_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "MODEL_GENERATE": "gemini-fixture",
            "MODEL_CLASSIFY": "gemini-fixture",
            "INTERACTIVE_RUN_ID": "stale",
            "LOCAL_OPERATOR_BOOTSTRAP": "true",
            "DATABASE_URL": "postgresql+psycopg://app:fixture-db%3Apass@127.0.0.1:55433/other_checkpoint",
            "POSTGRES_DB": "different_admin_db",
            "COMPOSE_PROJECT_NAME": "fixture-project",
            "NEGOTIATION_PROFILE": "demo",
        },
    )
    return config.Configuration()


@pytest.fixture
def control(settings, tmp_path):
    instance = controller.Controller(settings, tmp_path, auto_open=False)
    yield instance
    instance.close()


def test_discovery_and_safe_effective_configuration(settings, monkeypatch):
    choices = settings.defaults()
    assert (choices.profile, choices.scenario, choices.scale, choices.provider) == (
        "hybrid_9port",
        "typical_day",
        60,
        "gemini",
    )
    assert set(settings.profiles[choices.profile]["scenarios"]) == {"typical_day"}
    assert settings.profiles[choices.profile]["ports"] == 9
    assert settings.policies == {"B0": "1", "M2b": "1", "M3a": "1", "M3b": "1"}
    for name in (
        "APP_ENV",
        "LLM_PROVIDER",
        "INTERACTIVE_RUN_ID",
        "TEST_DATABASE_URL",
        "G7_TEST_SCHEMA",
        "PGHOSTADDR",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGOPTIONS",
        "LANGSMITH_API_KEY",
        "HTTP_PROXY",
    ):
        monkeypatch.setenv(name, "unrelated")
    chosen = settings.settings(choices, settings.base.database_url)
    env = config.backend_env(chosen)
    assert env["APP_ENV"] == "development"
    assert env["APP_HOST"] == "127.0.0.1"
    assert env["LLM_PROVIDER"] == "openai"
    assert env["CHARGEPILOT_DEMO_ENABLED"] == "1"
    assert env["G7_ISOLATED_CHECKPOINT"] == "True"
    assert env["LOCAL_OPERATOR_BOOTSTRAP"] == "False"
    assert env["CORS_ORIGINS"] == "http://localhost:3000"
    assert env["DATABASE_URL"] == settings.base.database_url
    assert not set(env) & {
        "INTERACTIVE_RUN_ID",
        "TEST_DATABASE_URL",
        "G7_TEST_SCHEMA",
        "PGHOSTADDR",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGOPTIONS",
        "LANGSMITH_API_KEY",
        "HTTP_PROXY",
    }
    assert settings.ai_status("gemini")[0] and not settings.ai_status("openai")[0]
    mock = settings.settings(choices.model_copy(update={"provider": "mock"}), settings.base.database_url)
    assert (mock.llm_provider, mock.openai_api_key) == ("mock", "")
    assert config.target_summary(chosen.database_url) == {
        "configured": True,
        "host": "127.0.0.1",
        "port": 55433,
        "name": "other_checkpoint",
    }


@pytest.mark.parametrize(
    "override",
    [
        {"mode": "public"},
        {"hold": False},
        {"warmup": 10},
        {"scale": 0},
        {"scale": 3601},
        {"scale": True},
        {"compose_project": "../outside"},
        {"start_compose": True, "compose_project": ""},
    ],
)
def test_choices_reject_unsupported_and_invalid_input(settings, override):
    with pytest.raises(ValidationError):
        config.Choices.model_validate(settings.defaults().model_dump() | override)


def test_registry_and_station_policy_precedence(settings):
    choices = settings.defaults()
    for update in ({"profile": "invalid"}, {"scenario": "hybrid_evening"}, {"policy": "invalid"}):
        with pytest.raises(config.LauncherError):
            settings.validate(choices.model_copy(update=update))
    settings.profiles[choices.profile]["policy"] = "M3b"
    assert settings.defaults().policy == "M3b"
    with pytest.raises(config.LauncherError, match="ưu tiên"):
        settings.validate(choices.model_copy(update={"policy": "B0"}))


def account(role, **kwargs):
    return {
        "role": role,
        "email": f"{role}@fixture.invalid",
        "name": role,
        "password": "fixture-pass/1",
        "confirm": "fixture-pass/1",
    } | kwargs


@pytest.mark.parametrize(
    "invalid",
    [
        {"password": "short", "confirm": "short"},
        {"confirm": "does-not-match"},
        {"password": "x" * 257, "confirm": "x" * 257},
        {"role": "operator", "model": "VINFAST_VF3_P001"},
    ],
)
def test_account_validation_before_start(invalid):
    with pytest.raises(ValidationError):
        config.Account.model_validate(account("resident") | invalid)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://role@elsewhere/db",
        "postgresql://role@localhost/chargepilot_test",
        "postgresql://role@localhost/db?hostaddr=1.2.3.4",
        "postgresql://role@localhost/db?options=-csearch_path%3Dtest",
    ],
)
def test_only_explicit_local_checkpoint_urls(url):
    with pytest.raises(config.LauncherError):
        config.local_url(url)


def test_fresh_pipeline_migrate_catalog_accounts_and_recheck_in_order(control, monkeypatch):
    choices = control.config.defaults()
    request = config.Start(
        choices=choices, accounts=[config.Account.model_validate(account(role)) for role in ("resident", "operator")]
    )
    users = [{"role": role, "email": f"{role}@fixture.invalid"} for role in ("resident", "operator")]
    snapshots = iter(
        [
            database.Checkpoint(migrate=True),
            database.Checkpoint("0011"),
            database.Checkpoint("0011", catalog=True),
            database.Checkpoint("0011", catalog=True, accounts=users),
        ]
    )
    order = []
    monkeypatch.setattr(control, "_read_db", lambda *_: next(snapshots))

    def run(label, args, **kwargs):
        order.append(label)
        assert kwargs["env"]["DATABASE_URL"] == "fixture-url"
        assert ("SEED_USERS_JSON" in kwargs["env"]) == (label == "Seed tài khoản")
        if label == "Seed tài khoản":
            assert {user["role"] for user in json.loads(kwargs["env"]["SEED_USERS_JSON"])} == {"resident", "operator"}
            assert kwargs["quiet"]

    monkeypatch.setattr(control.processes, "run", run)
    control._prepare_db(request, "fixture-url", {"DATABASE_URL": "fixture-url"})
    assert order == ["Alembic upgrade head", "Seed catalog", "Seed tài khoản"]


def test_used_checkpoint_reuses_existing_accounts_or_refuses_missing_roles(control, monkeypatch):
    choices = control.config.defaults()
    rows = [
        {"role": "resident", "email": "resident@fixture.invalid"},
        {"role": "operator", "email": "operator@fixture.invalid"},
    ]
    db = database.Checkpoint("0011", used=True, catalog=True, accounts=rows)
    monkeypatch.setattr(control, "_read_db", lambda *_: db)
    monkeypatch.setattr(
        control.processes, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected data-changing command")
    )
    control._prepare_db(config.Start(choices=choices), "fixture-url", {})
    rows.pop()
    with pytest.raises(config.LauncherError, match="DB đã có run.*thiếu credential"):
        control._prepare_db(config.Start(choices=choices), "fixture-url", {})
    db.in_use = True
    with pytest.raises(config.LauncherError, match="runtime sở hữu"):
        control._prepare_db(config.Start(choices=choices), "fixture-url", {})


def test_0010_existence_checks_only_operational_tables():
    queries = []
    connection = SimpleNamespace(scalar=lambda statement: queries.append(str(statement)) or False)
    assert database.unused_0010(connection)
    assert any("FROM runs" in query for query in queries)
    assert all("SELECT EXISTS (SELECT 1" in query and "runs.started_at" not in query for query in queries)
    assert all("FROM users" not in query and "FROM owned_vehicles" not in query for query in queries)
    assert not database.unused_0010(SimpleNamespace(scalar=lambda query: "FROM runs" in str(query)))


@pytest.mark.parametrize("missing", [None, "operator"])
def test_0010_upgrade_provisions_only_missing_roles(control, monkeypatch, missing):
    rows = [{"role": role, "email": f"{role}@fixture.invalid"} for role in ("resident", "operator")]
    request = config.Start(
        choices=control.config.defaults(), accounts=[config.Account.model_validate(account(missing))] if missing else []
    )
    existing = [row for row in rows if row["role"] != missing]
    snapshots = iter(
        [
            database.Checkpoint("0010", migrate=True, catalog=True, accounts=existing),
            database.Checkpoint("0011", catalog=True, accounts=existing),
            database.Checkpoint("0011", catalog=True, accounts=rows),
        ]
    )
    calls = []
    monkeypatch.setattr(control, "_read_db", lambda *_: next(snapshots))
    monkeypatch.setattr(control.processes, "run", lambda label, _args, **kwargs: calls.append((label, kwargs["env"])))
    control._prepare_db(request, "fixture-url", {})
    assert [label for label, _ in calls] == ["Alembic upgrade head"] + (["Seed tài khoản"] if missing else [])
    if missing:
        assert [row["role"] for row in json.loads(calls[1][1]["SEED_USERS_JSON"])] == [missing]


@pytest.mark.parametrize("existing, to_seed", [("vehicles", "tariff"), ("tariff", "vehicles")])
def test_checkpoint_seeds_only_missing_catalog_component(control, monkeypatch, existing, to_seed):
    rows = [{"role": role, "email": f"{role}@fixture.invalid"} for role in ("resident", "operator")]
    before = database.Checkpoint(
        "0011",
        models=["VINFAST_VF3_P001"] if existing == "vehicles" else [],
        accounts=rows,
        tariff=existing == "tariff",
    )
    snapshots = iter([before, database.Checkpoint("0011", catalog=True, accounts=rows)])
    calls = []
    monkeypatch.setattr(control, "_read_db", lambda *_: next(snapshots))
    monkeypatch.setattr(control.processes, "run", lambda label, args, **_: calls.append((label, args[2:])))
    control._prepare_db(config.Start(choices=control.config.defaults()), "fixture-url", {})
    assert calls == [("Seed catalog", ["--only", to_seed])]


def test_wrong_schema_or_privileged_role_is_rejected():
    target = config.local_url("postgresql://app@127.0.0.1/demo")
    for result in (
        ("demo", "app", "public", "app", True),
        ("demo", "app", "shadow", "app", False),
        ("demo", "app", "public", "different_owner", False),
    ):
        connection = SimpleNamespace(execute=lambda _: SimpleNamespace(one=lambda: result))
        with pytest.raises(config.LauncherError, match="schema public"):
            database.verify_identity(connection, target)


def test_compose_project_must_match_target_port_and_existing_healthy_is_reused(tmp_path):
    import unittest.mock

    runner = unittest.mock.Mock()
    metadata = '{"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55433"}]} running healthy'
    runner.capture.side_effect = ["2.0", "abcd1234ef56", metadata]
    database.compose_up(runner, "fixture-project", 55433, {"POSTGRES_DB": "admin_db"})
    runner.run.assert_not_called()
    assert "fixture-project" in runner.capture.call_args_list[1].args[1]
    runner.capture.side_effect = ["2.0", "abcd1234ef56", metadata]
    with pytest.raises(config.LauncherError, match="không khớp DATABASE_URL"):
        database.compose_up(runner, "wrong-project", 55434, {})
    runner.capture.side_effect = ["2.0", ""]
    with pytest.raises(config.LauncherError, match="Không tìm thấy"):
        database.compose_up(runner, "missing-project", 55433, {})
    runner.run.assert_not_called()


def test_process_timeout_and_redaction(tmp_path):
    owner = processes.Processes()
    secret = "fixture:a+b/[] token"
    owner.redact.protect([secret])
    owner.note("test", f"raw {secret} encoded {quote(secret, safe='')} low {quote(secret, safe='').lower()}")
    assert all(secret not in line and quote(secret, safe="") not in line for line in owner.recent_logs())
    with pytest.raises(config.LauncherError, match="quá thời gian"):
        owner.run(
            "fixture",
            [sys.executable, "-c", "import time; time.sleep(60)"],
            cwd=tmp_path,
            env=config.host_env(),
            timeout=0.2,
        )
    assert not owner.children


def wait_for(control, phase):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if control.snapshot()["phase"] == phase:
            return
        time.sleep(0.05)
    pytest.fail(f"Launcher phase did not reach {phase}")


@pytest.mark.parametrize("changed", ["database", "url", "project", "compose_flag", "installation"])
def test_restart_rejects_changed_checkpoint_before_stopping(control, monkeypatch, changed):
    choices = control.config.defaults().model_copy(update={"start_compose": True})
    if changed == "installation":
        choices = choices.model_copy(update={"database": "dedicated", "start_compose": False, "compose_project": ""})
        data = {
            "project": "owned-project",
            "app": "app",
            "app_password": "fixture",
            "port": 55433,
            "database": "original",
        }
        monkeypatch.setattr(control.installations, "current", lambda: data.copy())
    control._active_db = control._db_identity(choices, control._resolve_db(choices))
    control.phase = "ready"
    control.effective = {"run_id": "current"}
    calls = []
    monkeypatch.setattr(control.processes, "stop_all", lambda: calls.append("stop"))
    if changed == "database":
        choices = choices.model_copy(update={"database": "dedicated", "start_compose": False})
    elif changed == "url":
        control.config.base.database_url = control.config.base.database_url.replace(":55433/", ":55434/")
    elif changed == "project":
        choices = choices.model_copy(update={"compose_project": "other-project"})
    elif changed == "compose_flag":
        choices = choices.model_copy(update={"start_compose": False})
    else:
        data["database"] = "replacement"
    with pytest.raises(config.LauncherError, match="Stop trước"):
        control.launch("restart", config.Start(choices=choices, confirm_new_run=True))
    assert control.worker is None and not calls
    assert control.snapshot()["phase"] == "ready"
    assert control.snapshot()["effective"] == {"run_id": "current"}


def test_restart_uses_resolved_checkpoint_and_stop_allows_switch(control, monkeypatch):
    choices = control.config.defaults()
    original = control._resolve_db(choices)
    control._active_db = control._db_identity(choices, original)
    control.phase = "ready"
    control.effective = {"run_id": "current"}
    calls = []
    monkeypatch.setattr(control.processes, "stop_all", lambda: calls.append("stop"))

    def start(request, *, target=None):
        calls.append((request.choices.scale, target or control._resolve_db(request.choices)))
        control.effective = {"run_id": "new"}
        return "ready"

    monkeypatch.setattr(control, "_start", start)
    updated = choices.model_copy(update={"scale": 30})
    control.launch("restart", config.Start(choices=updated, confirm_new_run=True))
    wait_for(control, "ready")
    assert calls == ["stop", (30, original)]
    assert control.snapshot()["effective"] == {"run_id": "new"}
    control.launch("stop")
    wait_for(control, "stopped")
    assert control._active_db is None
    control.config.base.database_url = control.config.base.database_url.replace(":55433/", ":55434/")
    control.launch("start", config.Start(choices=choices))
    wait_for(control, "ready")
    assert calls[-1] == (choices.scale, control._resolve_db(choices)) and calls[-1][1] != original


def test_double_start_cancel_and_idempotent_stop(control, monkeypatch, tmp_path):
    started = threading.Event()
    child = None

    def paused(_):
        nonlocal child
        child = control.processes.spawn(
            "fixture", [sys.executable, "-c", "import time; time.sleep(60)"], cwd=tmp_path, env=config.host_env()
        )
        started.set()
        control.processes.cancel.wait(5)
        control.processes.checkpoint()

    monkeypatch.setattr(control, "_start", paused)
    request = config.Start(choices=control.config.defaults())
    control.launch("start", request)
    assert started.wait(5)
    with pytest.raises(config.LauncherError, match="Một thao tác"):
        control.launch("start", request)
    control.launch("stop")
    control.launch("stop")
    wait_for(control, "stopped")
    assert child.poll() is not None
    assert not control.processes.children
    control.launch("stop")
    assert control.snapshot()["phase"] == "stopped"


@pytest.mark.parametrize("failed_stage", ["postgres", "backend", "frontend"])
def test_partial_failure_cleans_owned_children(control, monkeypatch, tmp_path, failed_stage):
    started = []

    def fail(_):
        for label in ("postgres", "backend", "frontend"):
            control._stage(label, "running")
            if label != "postgres":
                started.append(
                    control.processes.spawn(
                        label,
                        [sys.executable, "-c", "import time; time.sleep(30)"],
                        cwd=tmp_path,
                        env=config.host_env(),
                    )
                )
            if label == failed_stage:
                raise config.LauncherError("fixture failure")
            control._stage(label, "success")

    monkeypatch.setattr(control, "_start", fail)
    control.launch("start", config.Start(choices=control.config.defaults()))
    wait_for(control, "error")
    assert control.snapshot()["stages"][failed_stage]["status"] == "error"
    assert all(child.poll() is not None for child in started)
    assert not control.processes.children


def test_port_conflict_preserves_unrelated_process(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        try:
            with pytest.raises(config.LauncherError, match="đang bận"):
                processes.free_port("127.0.0.1", port)
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                conn, _ = listener.accept()
                conn.close()
        finally:
            listener.close()


def test_local_http_rejects_host_origin_csrf_commands_and_secrets(control):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = f"127.0.0.1:{port}"
    origin = f"http://{host}"
    server = demo_launcher.serve(control, port)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()

    def request(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request(method, path, body, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    try:
        assert request("GET", "/api/bootstrap", Host="rebind.invalid")[0] == 403
        assert request("GET", "/api/bootstrap", Origin="https://elsewhere.invalid")[0] == 403
        code, headers, body = request("GET", "/api/bootstrap")
        assert code == 200 and headers["Cache-Control"] == "no-store" and "Access-Control-Allow-Origin" not in headers
        assert b"fixture-api-secret" not in body and b"fixture-voice-secret" not in body and b"fixture-db" not in body
        token = json.loads(body)["csrf"]
        valid = {"Origin": origin, "X-Launcher-CSRF": token, "Content-Type": "application/json"}
        for wrong in (
            {"Origin": "https://attacker.invalid"},
            {"X-Launcher-CSRF": "bad-token"},
            {"Host": "fake.invalid"},
        ):
            assert request("POST", "/api/stop", "{}", **(valid | wrong))[0] == 403
        assert request("POST", "/api/command", '{"exec":"sh"}', **valid)[0] == 404
        assert request("GET", "/../../.env")[0] == 404
        assert request("GET", "/api/stop")[0] == 404
        assert request("POST", "/api/stop", '{"path":"../../.env"}', **valid)[0] == 400
        assert request("POST", "/api/stop", " " * 17000, **valid)[0] == 400
        assert (
            request("POST", "/api/restart", json.dumps({"choices": control.config.defaults().model_dump()}), **valid)[0]
            == 409
        )
        assert request("POST", "/api/stop", "{}", **valid)[0] == 202
        control.processes.note("fixture", "stderr fixture-api-secret and fixture-db%3Apass")
        assert b"fixture-api-secret" not in request("GET", "/api/status")[2]
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()
