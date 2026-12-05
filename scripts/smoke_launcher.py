"""Run the real G8.1 Launcher and Chromium against a disposable Compose checkpoint."""

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.launcher.database import compose_command  # noqa: E402
from scripts.launcher.processes import Processes, free_port  # noqa: E402
from src.services.build_provenance import write_manifest  # noqa: E402


def ephemeral_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stage_snapshot(root, *, browser=True):
    ignore = shutil.ignore_patterns(".env*", "__pycache__", ".next", "node_modules", "*.tsbuildinfo", ".pytest_cache")
    folders = ("src", "config", "migrations", "scripts", "prompts") + (("frontend",) if browser else ())
    for folder in folders:
        shutil.copytree(ROOT / folder, root / folder, ignore=ignore)
    for filename in ("alembic.ini", "requirements.txt", "docker-compose.yml"):
        shutil.copyfile(ROOT / filename, root / filename)
    if not browser:
        return
    shutil.copytree(
        ROOT / "frontend/node_modules", root / "frontend/node_modules", symlinks=True, copy_function=os.link
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    write_manifest(root, commit, None)


def fixture_container(root, env, project):
    command = compose_command(project)
    command[command.index("-f") + 1] = str(root / "docker-compose.yml")
    container = subprocess.check_output([*command, "ps", "-a", "-q", "postgres"], env=env, cwd=root, text=True).strip()
    if not re.fullmatch(r"[a-f0-9]{12,64}", container):
        raise RuntimeError("Expected a single fixture container")
    owner = subprocess.check_output(
        [
            "docker",
            "inspect",
            "--format",
            '{{index .Config.Labels "com.docker.compose.project.working_dir"}}',
            container,
        ],
        env=env,
        cwd=root,
        text=True,
    ).strip()
    if owner != str(root):
        raise RuntimeError("Fixture ownership does not match the disposable checkout")
    return command, container


def stop_fixture(root, environment, installation):
    command, _ = fixture_container(root, environment, installation["project"])
    subprocess.run([*command, "down", "-v", "--timeout", "5"], cwd=root, env=environment, check=True, timeout=60)
    remaining = subprocess.check_output(
        ["docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={installation['project']}", "-q"],
        env=environment,
        cwd=root,
        text=True,
    ).strip()
    if remaining:
        raise RuntimeError("Fixture volume remains after teardown")


def await_launcher(child, url):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("Launcher exited before readiness")
        try:
            with opener.open(url + "/api/bootstrap", timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            time.sleep(0.3)
    raise RuntimeError("Launcher readiness timed out")


def wait_ports():
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            free_port("127.0.0.1", 8000)
            free_port("127.0.0.1", 3000)
            free_port("::1", 3000)
            return
        except RuntimeError:
            time.sleep(0.2)
    raise RuntimeError("Owned backend or frontend port is still in use")


def checkpoint_0010_smoke(output):
    from scripts.launcher import config, controller, database, smoke_checkpoint

    results = {}
    (ROOT / ".local").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="g81-0010-", dir=ROOT / ".local") as folder:
        root = Path(folder)
        stage_snapshot(root, browser=False)
        state = root / ".local/launcher"
        state.mkdir(parents=True, mode=0o700)
        with (
            chdir(root),
            patch.dict(os.environ, config.host_env(), clear=True),
            patch.object(config, "ROOT", root),
            patch.object(database, "ROOT", root),
            patch.object(controller, "ROOT", root),
        ):
            (root / ".env").write_text("LLM_PROVIDER=mock\nASR_PROVIDER=mock\n")
            control = controller.Controller(config.Configuration(), state, auto_open=False)
            installation = control.installations.create(ephemeral_port())
            try:
                database.ensure_dedicated(control.processes, installation)
                smoke_checkpoint.fixtures(control, installation, results)
            except Exception as exc:
                # Fixture assertion or database errors must not print connection details.
                results["error"] = type(exc).__name__
                raise RuntimeError("0010 fixture did not pass. See sanitized evidence.") from None
            finally:
                control.close()
                try:
                    stop_fixture(root, config.host_env() | {"POSTGRES_PORT": str(installation["port"])}, installation)
                    results["owned_compose_teardown"] = "PASS"
                finally:
                    (output / "checkpoint-0010.json").write_text(json.dumps(results, indent=2) + "\n")
                    (output / "checkpoint-0010.log").write_text("\n".join(control.processes.recent_logs()) + "\n")
    print(f"G8.1 PostgreSQL 0010 smoke PASS. Evidence {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playwright-dir", type=Path)
    parser.add_argument(
        "--checkpoint-0010", action="store_true", help="Run only the disposable PostgreSQL 0010 regression"
    )
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--restart-only", action="store_true", help="Run the focused Chromium checkpoint Restart smoke")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(mode=0o700)
    if args.checkpoint_0010:
        checkpoint_0010_smoke(output)
        return
    if not args.playwright_dir or not (args.playwright_dir / "node_modules/playwright/index.mjs").is_file():
        parser.error("Missing isolated Playwright toolkit")
    (ROOT / ".local").mkdir(exist_ok=True)
    env = {
        key: os.environ[key] for key in ("PATH", "HOME", "WSL_DISTRO_NAME", "WSL_INTEROP", "LANG") if key in os.environ
    }
    marker = "fixture-only-" + secrets.token_urlsafe(32)
    env |= {"CP_LAUNCHER_MARKER": marker, "CP_LAUNCHER_PG_PORT": str(ephemeral_port())}
    users = [
        {
            "role": role,
            "email": f"{role}@launcher.example.invalid",
            "name": f"G8.1 {role}",
            "password": f"{role}-{secrets.token_urlsafe(20)}:/%?",
        }
        for role in ("resident", "operator")
    ]
    env["CP_LAUNCHER_USERS"] = json.dumps(users)
    port = ephemeral_port()
    url = f"http://127.0.0.1:{port}"
    fixture_dotenv = (
        f"LLM_PROVIDER=mock\nOPENAI_API_KEY={marker}\nGOOGLE_API_KEY={marker}\nJWT_SECRET={marker}\nASR_PROVIDER=mock\n"
    )
    owners = Processes()
    owners.redact.protect([marker, *(user["password"] for user in users)])
    results = {}
    with tempfile.TemporaryDirectory(prefix="g81-smoke-", dir=ROOT / ".local") as folder:
        root = Path(folder)
        stage_snapshot(root)
        dotfile = root / ".env"
        dotfile.touch(mode=0o600)
        dotfile.write_text(fixture_dotenv)
        state = root / ".local/launcher"
        installation = None
        try:
            for mode in ("restart-only",) if args.restart_only else ("fresh", "reuse"):
                child = owners.spawn(
                    "Launcher fixture",
                    [sys.executable, "scripts/demo_launcher.py", "--no-browser", "--port", str(port)],
                    cwd=root,
                    env=env,
                )
                try:
                    await_launcher(child, url)
                    browser = [
                        "node",
                        str(ROOT / "scripts/smoke_launcher.mjs"),
                        str(args.playwright_dir.resolve()),
                        url,
                        str(output),
                        mode,
                    ]
                    if args.chromium:
                        browser.append(str(args.chromium.resolve()))
                    subprocess.run(browser, cwd=root, env=env, check=True, timeout=480)
                    if mode == "reuse":
                        # The Launcher browser has closed. Its owned Showcase must still be active before Ctrl+C.
                        with build_opener(ProxyHandler({})).open("http://127.0.0.1:8000/ready", timeout=4) as response:
                            assert json.load(response)["checks"]["run"] == "ok"
                finally:
                    owners.stop_child(child)
                    (output / "launcher.log").write_text("\n".join(owners.recent_logs()) + "\n")
                    wait_ports()
                selected = json.loads((state / "dedicated.json").read_text())["project"]
                installation = json.loads((state / f"{selected}.json").read_text())
                fixture_env = env | {"POSTGRES_PORT": str(installation["port"])}
                _, container = fixture_container(root, fixture_env, selected)
                results[mode] = {"browser": "PASS", "ports_released": True}
                if mode == "fresh":
                    first_container = container
                    value = f"postgresql+psycopg://{installation['app']}:{installation['app_password']}@127.0.0.1:{installation['port']}/{installation['database']}"
                    dotfile.write_text(
                        fixture_dotenv
                        + f"DATABASE_URL={value}\nCOMPOSE_PROJECT_NAME={selected}\nPOSTGRES_DB=postgres\n"
                    )
                elif mode == "reuse" and container != first_container:
                    raise RuntimeError("Existing PostgreSQL container was replaced")
            if not args.restart_only:
                results["postgres_reused"] = True
                results["browser_close_preserved_run_and_launcher_exit_released_ports"] = True
        finally:
            if installation is None and (state / "dedicated.json").exists():
                selected = json.loads((state / "dedicated.json").read_text())["project"]
                installation = json.loads((state / f"{selected}.json").read_text())
            if installation:
                stop_fixture(root, env | {"POSTGRES_PORT": str(installation["port"])}, installation)
                results["owned_compose_teardown"] = "PASS"
            (output / "smoke.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"G8.1 Chromium + PostgreSQL smoke PASS. Evidence {output}")


if __name__ == "__main__":
    main()
