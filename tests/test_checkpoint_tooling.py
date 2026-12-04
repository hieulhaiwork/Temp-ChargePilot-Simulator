"""Regression tests for G7.5 provisioning boundaries (no real Docker daemon needed here)."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts.checkpoint_test_env import checkpoint_environment
from scripts.smoke_docker_checkpoint import smoke
from src.db.session import postgresql_url

ROOT = Path(__file__).resolve().parents[1]
BASE = "postgresql+psycopg://chargepilot_test:fixture@127.0.0.1:55000/chargepilot_test"
SCHEMA = "cp_test_" + "a" * 32
SCOPED = postgresql_url(BASE).set(query={"options": f"-csearch_path={SCHEMA}"})


def test_checkpoint_environment_binds_test_identity_and_credential_fixture() -> None:
    env = checkpoint_environment(BASE, SCOPED.render_as_string(hide_password=False), resident=True)
    assert env["G7_TEST_SCHEMA"] == SCHEMA
    assert env["APP_ENV"] == "test" and env["LLM_PROVIDER"] == "mock"
    assert env["OPENAI_API_KEY"] == ""
    assert {user["role"] for user in json.loads(env["SEED_USERS_JSON"])} == {"operator", "resident"}
    assert env["TEST_DATABASE_URL"] == BASE


@pytest.mark.parametrize(
    "url",
    [
        SCOPED.set(database="chargepilot_g71"),
        SCOPED.set(username="postgres"),
        SCOPED.set(port=55001),
        SCOPED.set(query={"options": "-csearch_path=public"}),
    ],
)
def test_checkpoint_environment_rejects_mismatched_database_or_scope(url) -> None:
    with pytest.raises(ValueError, match="isolated schema"):
        checkpoint_environment(BASE, url.render_as_string(hide_password=False))


def test_smoke_declines_unowned_image_before_any_schema_operation(monkeypatch) -> None:
    calls = []

    def docker(*args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="pg-id\n" if args[0] == "ps" else "other-owner\n")

    monkeypatch.setattr("scripts.smoke_docker_checkpoint.docker", docker)
    with pytest.raises(RuntimeError, match="image not owned"):
        smoke("cp-g75-test")
    assert [call[0] for call in calls] == ["ps", "image"]


@pytest.mark.parametrize("exit_code", [0, 9])
def test_ci_start_refuses_existing_project_or_daemon_error(tmp_path: Path, exit_code: int) -> None:
    # An explicitly fake CLI: verifies shell behavior, not actual PostgreSQL or Docker runtime.
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/bash\n"
        '[[ -z "${DOCKER_HOST+x}" && -z "${DOCKER_CONTEXT+x}" ]] || exit 87\n'
        'printf "%s\\n" "$*" >> "$HOME/calls"\n'
        f"echo foreign-container\nexit {exit_code}\n",
        encoding="utf-8",
    )
    docker.chmod(0o700)
    owner = tmp_path / "owner"
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/ci_postgres.sh"), "start", "cp-g75-test", str(owner)],
        env={
            **os.environ,
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "DOCKER_HOST": "tcp://invalid.example:2375",
            "DOCKER_CONTEXT": "foreign",
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0 and result.returncode != 87
    assert not owner.exists()
    calls = (tmp_path / "calls").read_text()
    assert "ps -aq" in calls and not any(
        line.startswith("compose ") or " compose --project-directory " in line for line in calls.splitlines()
    )


def test_ci_cleanup_declines_mismatched_state_before_running_docker(tmp_path: Path) -> None:
    state = tmp_path / "owner"
    state.write_text("other-project\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/ci_postgres.sh"), "stop", "cp-g75-test", str(state)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "ownership mismatch" in result.stderr
