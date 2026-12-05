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


def test_merged_optimizer_is_one_showcase_registry(settings):
    from src.services import catalog, runtime

    choices = settings.defaults()
    for policy in settings.policies:
        selected = choices.model_copy(update={"policy": policy})
        child = settings.settings(selected, settings.base.database_url)
        assert child.policy_packs == "bbf"
        assert child.live_policy_id == (policy if policy in config.RND_LIVE_POLICY_IDS else "")
        assert child.live_strategy == (policy if policy in config.FROZEN_LIVE_STRATEGIES else "M3a")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(runtime, "get_settings", lambda: child)
            assert runtime.live_policy(catalog.load_station_config(selected.profile))[0] == policy
    with pytest.raises(config.LauncherError, match="Live"):
        settings.settings(choices.model_copy(update={"policy": "LAB2-BBF"}), settings.base.database_url)
    # A previous .env LIVE_POLICY_ID must not silently win when the user selects a stable policy.
    settings.base = settings.base.model_copy(update={"live_policy_id": "RT3-C2"})
    assert settings.defaults().policy == "RT3-C2"
    child = settings.settings(choices.model_copy(update={"policy": "M3b"}), settings.base.database_url)
    assert child.live_policy_id == "" and child.live_strategy == "M3b"


def test_launcher_adopts_only_verified_reset_run(control, monkeypatch):
    from io import BytesIO

    choices = control.config.defaults()
    settings = control.config.settings(choices, control.config.base.database_url)
    control.phase = "ready"
    control.effective = {"run_id": "old", "run_status": "active", "policy": choices.policy}
    capability = {"run_id": "old", "run_status": "completed"}

    def open_response(req, **kwargs):
        if isinstance(req, str):
            return BytesIO(json.dumps(capability).encode())
        assert req.get_header("X-expected-run-id") == "new"
        return BytesIO(b'{"status":"ready"}')

    monkeypatch.setattr(controller.OPENER, "open", open_response)
    control._refresh_runtime(control.effective, choices, settings)
    assert control.effective["run_status"] == "completed"
    capability.update(run_id="new", run_status="active")

    def rejected(*args):
        raise config.LauncherError("not verified")

    monkeypatch.setattr(control, "_verify_effective", rejected)
    control._refresh_runtime(control.effective, choices, settings)
    assert control.effective["run_id"] == "old"

    def verified(chosen, actual_settings, info, agent):
        assert chosen == choices and actual_settings == settings
        assert info is not capability and info == capability and agent["status"] == "ready"
        return {"run_id": "new", "run_status": "active", "policy": choices.policy}

    monkeypatch.setattr(control, "_verify_effective", verified)
    control._refresh_runtime(control.effective, choices, settings)
    assert control.effective["run_id"] == "new"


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
    assert set(settings.policies) == {"B0", "M2b", "M3a", "M3b", "M3a-RCL", "RT3-C2"}
    assert "LAB2-BBF" not in settings.policies and "LAB2-BBF" in settings.battle_policies
    assert settings.base.policy_packs == "bbf" and settings.base.simulation_reset_enabled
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
        "email": f"{role}@example.demo.invalid",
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


@pytest.mark.parametrize("password", ["six123", "x" * 256, "ắ" * 6])
def test_account_accepts_password_boundaries(password):
    config.Account.model_validate(account("resident", password=password, confirm=password))


def test_credential_status_scoped_and_legacy_password_accepted(control, monkeypatch):
    from scripts.launcher import demo_credentials

    choices = control.config.defaults()
    url = control.config.base.database_url
    row = {"email": "resident@example.demo.invalid", "role": "resident"}
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint(accounts=[row]))
    monkeypatch.setattr(demo_credentials, "verify_demo_password", lambda *_: None)
    control._read_db(choices, url)
    assert control.metadata()["password_policy"] == {"min": 6, "max": 256}
    assert control.snapshot()["database"]["accounts"] == [{**row, "kind": "demo", "credential_saved": False}]
    short_legacy = "qz!7x"
    req = config.DemoCredentialRequest(choices=choices, **row, operation="store", password=short_legacy)
    control.credential(req)
    assert control.snapshot()["database"]["accounts"] == [{**row, "kind": "demo", "credential_saved": True}]
    assert short_legacy not in json.dumps(control.snapshot())
    control._read_db(choices, url.replace("other_checkpoint", "another_checkpoint"))
    assert control.snapshot()["database"]["accounts"] == [{**row, "kind": "demo", "credential_saved": False}]
    control._read_db(choices, url)
    control.credential(req.model_copy(update={"operation": "remove", "password": None}))
    assert control.snapshot()["database"]["accounts"] == [{**row, "kind": "demo", "credential_saved": False}]
    control.credentials.path.chmod(0o644)
    assert control.snapshot()["database"]["accounts"] == [{**row, "kind": "demo", "credential_saved": None}]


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
    request = config.Provision(
        choices=choices, accounts=[config.Account.model_validate(account(role)) for role in ("resident", "operator")]
    )
    monkeypatch.setattr(controller, "verify_demo_password", lambda *_: None)
    users = [{"role": role, "email": f"{role}@example.demo.invalid"} for role in ("resident", "operator")]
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
        {"role": "resident", "email": "resident@example.demo.invalid"},
        {"role": "operator", "email": "operator@example.demo.invalid"},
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
    rows = [{"role": role, "email": f"{role}@example.demo.invalid"} for role in ("resident", "operator")]
    request = (
        config.Provision(choices=control.config.defaults(), accounts=[config.Account.model_validate(account(missing))])
        if missing
        else config.Start(choices=control.config.defaults())
    )
    monkeypatch.setattr(controller, "verify_demo_password", lambda *_: None)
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
    rows = [{"role": role, "email": f"{role}@example.demo.invalid"} for role in ("resident", "operator")]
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
        assert request("POST", "/api/provision", "{}", **valid)[0] == 404
        assert request("POST", "/api/initialize-demo", "{}", **valid)[0] == 400
        provision = {"choices": control.config.defaults().model_dump(), "accounts": [account("resident")]}
        payload = json.dumps(provision)
        assert (
            request("POST", "/api/initialize-demo", payload, Origin=origin, **{"Content-Type": "application/json"})[0]
            == 403
        )
        assert request("POST", "/api/start", payload, **valid)[0] == 409
        assert request("POST", "/api/stop", "{}", **valid)[0] == 202
        control.processes.note("fixture", "stderr fixture-api-secret and fixture-db%3Apass")
        assert b"fixture-api-secret" not in request("GET", "/api/status")[2]
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()


def test_continuous_mode_is_explicit_and_restart_cannot_change_it(control, monkeypatch):
    choices = control.config.defaults()
    assert choices.interaction_mode == "freeze"
    continuous = choices.model_copy(update={"interaction_mode": "continuous"})
    assert config.backend_env(control.config.settings(continuous, ""))["INTERACTION_MODE"] == "continuous"
    control.phase = "ready"
    control.effective = {"run_id": "current", "interaction_mode": "freeze"}
    monkeypatch.setattr(control, "_schedule", lambda *_: pytest.fail("Must reject before stopping"))
    with pytest.raises(config.LauncherError, match="Stop trước"):
        control.launch("restart", config.Start(choices=continuous, confirm_new_run=True))


def test_discover_only_exact_local_repo_postgres(port=55433):
    from unittest.mock import Mock

    runner = Mock()
    bindings = {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}

    def metadata(name, path, bound, state="exited"):
        return " ".join(json.dumps(v) for v in [name, str(path), bound, state]) + " "

    runner.capture.side_effect = [
        "abcd1234ef56\nabcd1234ef57\nabcd1234ef58",
        metadata("chargepilot-g8", config.ROOT / "docker-compose.yml", bindings),
        metadata("foreign", config.ROOT.parent / "docker-compose.yml", bindings),
        metadata(
            "other-port",
            config.ROOT / "docker-compose.yml",
            {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "9999"}]},
        ),
    ]
    assert database.discover_projects(runner, port) == [
        {"name": "chargepilot-g8", "status": "stopped", "healthy": False}
    ]
    runner.run.assert_not_called()


def test_inspect_connects_first_and_starts_only_with_permission(control, monkeypatch):
    choices = control.config.defaults()
    calls = []
    monkeypatch.setattr(control, "_choose_db", lambda *args, start=False: calls.append(start) or "db")
    monkeypatch.setattr(
        control, "_read_db", lambda *_: (_ for _ in ()).throw(database.DatabaseUnavailableError("down"))
    )
    with pytest.raises(database.DatabaseUnavailableError):
        control._inspect(choices)
    assert calls == [False]
    calls.clear()
    reads = iter([None, database.Checkpoint(revision="0011")])

    def read(*_):
        item = next(reads)
        if item is None:
            raise database.DatabaseUnavailableError("down")
        return item

    monkeypatch.setattr(control, "_read_db", read)
    control._inspect(choices.model_copy(update={"start_compose": True}))
    assert calls == [False, True]


def test_check_dependencies_is_read_only_then_install_missing(control, monkeypatch):
    calls = []
    installed = {"backend": False, "frontend": False}

    def run(label, args, **kwargs):
        calls.append(label)
        if label == "Cài dependency backend":
            installed["backend"] = True
        elif label == "npm ci":
            installed["frontend"] = True
        elif not installed["backend"]:
            raise config.LauncherError("missing pin")

    monkeypatch.setattr(control.processes, "run", run)
    monkeypatch.setattr(
        control.processes, "capture", lambda label, *_args, **kw: "v22.1.0" if label == "Node" else "10.0"
    )
    monkeypatch.setattr(controller, "check_lockfile", lambda: installed["frontend"])
    control._check_dependencies(None)
    assert calls == ["Dependency backend"]
    assert control.snapshot()["dependency_report"]["missing"] == ["Backend dependencies", "Frontend dependencies"]
    control._install(None)
    assert calls == [
        "Dependency backend",
        "Dependency backend",
        "Cài dependency backend",
        "Dependency backend",
        "npm ci",
    ]
    assert not control.snapshot()["dependency_report"]["missing"]


def test_demo_credential_explicit_store_reveal_and_scope(control, monkeypatch):
    from scripts.launcher import demo_credentials

    password = "fixture-password-123"
    verify = []
    monkeypatch.setattr(demo_credentials, "verify_demo_password", lambda *args: verify.append(args))
    choices = control.config.defaults()
    req = config.DemoCredentialRequest(
        choices=choices, role="resident", email="resident@example.demo.invalid", operation="store", password=password
    )
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint())
    control._read_db(choices, control.config.base.database_url)
    assert control.credential(req) == {"stored": True}
    assert control.credentials.path.stat().st_mode & 0o777 == 0o600
    reveal = req.model_copy(update={"operation": "reveal", "password": None})
    assert control.credential(reveal) == {"password": password}
    assert len(verify) == 2
    assert password not in json.dumps(control.metadata())
    assert password not in json.dumps(control.snapshot())
    other = reveal.model_copy(update={"role": "operator"})
    with pytest.raises(config.LauncherError, match="Chưa lưu"):
        control.credential(other)
    assert control.credential(reveal.model_copy(update={"operation": "remove"})) == {"removed": True}
    with pytest.raises(config.LauncherError, match="Chưa lưu"):
        control.credential(reveal)


def test_provision_one_role_at_a_time_then_start_without_seeding(control, monkeypatch):
    choices = control.config.defaults()
    current = database.Checkpoint("0011", catalog=True)
    monkeypatch.setattr(control, "_read_db", lambda *_: current)
    commands, verified = [], []

    def run(label, _args, **kwargs):
        commands.append(label)
        assert label == "Seed tài khoản"
        for row in json.loads(kwargs["env"]["SEED_USERS_JSON"]):
            current.accounts.append({"email": row["email"], "role": row["role"]})
        assert kwargs["quiet"]

    monkeypatch.setattr(control.processes, "run", run)
    monkeypatch.setattr(controller, "verify_demo_password", lambda *args: verified.append(args))
    for role in ("resident", "operator"):
        req = config.Provision(choices=choices, accounts=[config.Account.model_validate(account(role))])
        control._prepare_db(req, "fixture-url", {})
        assert current.counts()[role] == 1
        with pytest.raises(config.LauncherError, match="vai trò còn thiếu"):
            control._prepare_db(req, "fixture-url", {})
        if role == "resident":
            with pytest.raises(config.LauncherError, match="Start không tạo"):
                control._prepare_db(config.Start(choices=choices), "fixture-url", {})
    assert len(verified) == 2 and commands == ["Seed tài khoản", "Seed tài khoản"]
    control._prepare_db(config.Start(choices=choices), "fixture-url", {})
    assert len(commands) == 2


@pytest.mark.parametrize("used,in_use", [(True, False), (False, True)])
def test_provision_rejects_used_or_owned_checkpoint(control, monkeypatch, used, in_use):
    monkeypatch.setattr(control, "_read_db", lambda *_: database.Checkpoint("0011", used=used, in_use=in_use))
    monkeypatch.setattr(control.processes, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected write"))
    request = config.Provision(
        choices=control.config.defaults(), accounts=[config.Account.model_validate(account("resident"))]
    )
    with pytest.raises(config.LauncherError, match="DB đã có run|runtime sở hữu"):
        control._prepare_db(request, "fixture-url", {})


def test_initialize_demo_worker_never_opens_runtime_or_frontend(control, monkeypatch):
    choices = control.config.defaults()
    calls = []
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint(migrate=True))
    control._read_db(choices, control.config.base.database_url)
    monkeypatch.setattr(control, "_prepare_db", lambda req, url, env: calls.append((req, url, env)))
    monkeypatch.setattr(control, "_check_tools", lambda *_args, **_kwargs: pytest.fail("Unexpected dependency check"))
    monkeypatch.setattr(control.processes, "spawn", lambda *_args, **_kwargs: pytest.fail("Unexpected spawn"))
    control.launch("initialize-demo", choices)
    control.worker.join(3)
    assert control.phase == "idle" and control.effective is None
    assert len(calls) == 1
    accounts = calls[0][0].accounts
    assert {a.email for a in accounts} == {"resident@example.demo.invalid", "operator@example.demo.invalid"}
    assert all(a.remember and len(a.password.get_secret_value()) >= 16 for a in accounts)
    assert accounts[0].password != accounts[1].password
    assert all(not calls[0][2][key] for key in ("OPENAI_API_KEY", "GOOGLE_API_KEY", "LOCAL_LLM_API_KEY", "JWT_SECRET"))
    control.phase = "ready"
    with pytest.raises(config.LauncherError, match="Showcase đang chạy"):
        control.launch("initialize-demo", choices)
    control.phase = "idle"


def test_provision_requires_nonempty_unique_roles(control):
    choices = control.config.defaults()
    resident = config.Account.model_validate(account("resident"))
    with pytest.raises(ValidationError):
        config.Provision(choices=choices, accounts=[])
    with pytest.raises(ValidationError):
        config.Provision(choices=choices, accounts=[resident, resident])


def test_provision_rejects_stale_dedicated_project(control, monkeypatch):
    choices = control.config.defaults().model_copy(
        update={"database": "dedicated", "compose_project": "cp-g81-0123456789abcdef"}
    )
    monkeypatch.setattr(control.installations, "current", lambda: {"project": "cp-g81-fedcba9876543210"})
    request = config.Provision(choices=choices, accounts=[config.Account.model_validate(account("resident"))])
    monkeypatch.setattr(control.processes, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected write"))
    with pytest.raises(config.LauncherError, match="không khớp"):
        control._initialize_demo(request.choices)


def test_inspect_restarts_only_selected_dedicated_db_after_connection_failure(control, monkeypatch):
    choices = control.config.defaults().model_copy(update={"database": "dedicated", "compose_project": ""})
    monkeypatch.setattr(control, "_resolve_db", lambda *_: ("fixture-url", {"project": "fixture"}))
    calls = []
    monkeypatch.setattr(control, "_choose_db", lambda *args, start=False: calls.append(start) or "fixture-url")
    db = database.Checkpoint("0011", catalog=True)

    def read(*_):
        if len(calls) == 1:
            raise database.DatabaseUnavailableError("down")
        return db

    monkeypatch.setattr(control, "_read_db", read)
    control._inspect(choices)
    assert calls == [False, True]


def test_demo_listing_excludes_real_and_lookalike_accounts():
    candidates = [
        ("resident", "a@example.demo.invalid"),
        ("operator", "operator@example.invalid"),
        ("resident", "resident@example.invalid"),
        ("resident", "operator@example.invalid"),
        ("operator", "person@example.invalid"),
        ("resident", "a@example.demo.invalid.evil"),
        ("resident", "normal@example.com"),
        ("resident", "a@b@example.demo.invalid"),
    ]
    db = database.Checkpoint(accounts=[{"email": email, "role": role} for role, email in candidates])
    summary = db.summary()
    assert {a["email"]: a["kind"] for a in summary["accounts"]} == {
        "a@example.demo.invalid": "demo",
        "operator@example.invalid": "legacy",
        "resident@example.invalid": "legacy",
    }
    assert sum(summary["counts"].values()) == len(candidates)


def test_reset_requires_confirmation_and_refuses_normal_or_owned_identity(control, monkeypatch):
    choices = control.config.defaults()
    row = {"email": "resident@example.demo.invalid", "role": "resident"}
    with pytest.raises(ValidationError):
        config.DemoCredentialRequest(choices=choices, **row, operation="reset")
    request = config.DemoCredentialRequest(choices=choices, **row, operation="reset", confirm_reset=True)
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint("0011", in_use=True))
    control._read_db(choices, control.config.base.database_url)
    monkeypatch.setattr(controller.repository, "reset_demo_password", lambda *_: pytest.fail("Unexpected write"))
    with pytest.raises(config.LauncherError, match="chỉ quản lý"):
        control.credential(request.model_copy(update={"email": "resident@example.com"}))
    with pytest.raises(config.LauncherError, match="runtime sở hữu"):
        control.credential(request)
    control.phase = "ready"
    with pytest.raises(config.LauncherError, match="Stop"):
        control.credential(request)
    control.phase = "idle"


def test_reset_returns_new_password_if_local_save_fails(control, monkeypatch):
    choices = control.config.defaults()
    row = {"email": "resident@example.invalid", "role": "resident"}
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint("0011", accounts=[row]))
    control._read_db(choices, control.config.base.database_url)
    hashes = []
    monkeypatch.setattr(controller.repository, "reset_demo_password", lambda *args: hashes.append(args[-1]))
    monkeypatch.setattr(control.credentials, "store", lambda *_: (_ for _ in ()).throw(OSError()))
    result = control.credential(
        config.DemoCredentialRequest(choices=choices, **row, operation="reset", confirm_reset=True)
    )
    assert result["reset"] and not result["stored"]
    assert controller.auth.verify_password(result["password"], hashes[0])
    assert result["password"] not in json.dumps(control.snapshot())


def test_create_initializes_two_roles_automatically(control, monkeypatch):
    calls = []
    installation = {"project": "cp-g81-fixture"}
    monkeypatch.setattr(control.installations, "create", lambda _: installation)
    monkeypatch.setattr(control.installations, "url", lambda _: control.config.base.database_url)
    monkeypatch.setattr(controller, "ensure_dedicated", lambda *_: None)
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint(migrate=True))
    monkeypatch.setattr(control, "_prepare_db", lambda request, *_: calls.append(request))
    control._create(55434)
    assert len(calls) == 1 and calls[0].choices.database == "dedicated"
    assert {a.role for a in calls[0].accounts} == {"resident", "operator"}
    assert all(a.email.endswith("@example.demo.invalid") and a.remember for a in calls[0].accounts)


def test_demo_jwt_revoked_on_hash_change_only_for_demo(monkeypatch):
    from datetime import UTC, datetime

    from src.models.identity import UserRecord
    from src.services import auth
    from src.services.errors import DomainError

    monkeypatch.setattr(auth, "_secret", lambda: "test-jwt-key-" * 5)
    monkeypatch.setattr(auth, "_default_vehicle", lambda _: (None, None))
    for email, revoke in [
        ("resident@example.demo.invalid", True),
        ("resident@example.invalid", True),
        ("real@example.invalid", False),
    ]:
        user = UserRecord(
            user_id="fixture",
            email=email,
            role="resident",
            display_name="Fixture",
            created_at=datetime.now(UTC),
            password_hash=auth.hash_password("fixture-old"),
        )
        monkeypatch.setattr(auth.repository, "get_user", lambda _: user)
        token = auth._issue_token(user)
        assert auth.decode_token(token).user_id == user.user_id
        user.password_hash = auth.hash_password("fixture-new")
        if revoke:
            with pytest.raises(DomainError, match="Phiên demo"):
                auth.decode_token(token)
        else:
            assert auth.decode_token(token).user_id == user.user_id
        assert auth.decode_token(auth._issue_token(user)).user_id == user.user_id


def test_g83_create_operator_requires_verified_stopped_checkpoint(control, monkeypatch):
    choices = control.config.defaults()
    request = config.CreateOperator(
        choices=choices, email="additional@example.demo.invalid", name="Additional Operator", confirm=True
    )
    with pytest.raises(config.LauncherError, match="Kiểm tra DB"):
        control.create_operator(request)
    monkeypatch.setattr(controller, "inspect_checkpoint", lambda *_: database.Checkpoint("0011", used=True))
    control._read_db(choices, control.config.base.database_url)
    control.phase = "ready"
    with pytest.raises(config.LauncherError, match="Stop Showcase"):
        control.create_operator(request)
    control.phase = "stopped"
    created = []
    from scripts.launcher import demo_credentials

    monkeypatch.setattr(demo_credentials, "verify_demo_password", lambda *_: None)
    monkeypatch.setattr(controller.repository, "create_demo_operator", lambda *args: created.append(args))
    assert control.create_operator(request) == {"created": True, "stored": True}
    assert created[0][:3] == (control.config.base.database_url, request.email, request.name)
    assert created[0][3].startswith("scrypt$")
    assert created[0][3] not in json.dumps(control.snapshot())
    assert control.credentials.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "invalid",
    [
        {"email": "real@example.com"},
        {"email": "operator@example.invalid"},
        {"confirm": False},
        {"name": "  "},
    ],
)
def test_g83_create_operator_requires_demo_domain_and_confirmation(control, invalid):
    with pytest.raises(ValidationError):
        config.CreateOperator.model_validate(
            {
                "choices": control.config.defaults(),
                "email": "additional@example.demo.invalid",
                "name": "Additional Operator",
                "confirm": True,
                **invalid,
            }
        )
