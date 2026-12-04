"""Exercise the production image CMD in a disposable PostgreSQL test namespace."""

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from scripts.checkpoint_test_env import checkpoint_environment, configure_scratch_environment, seed_catalogs  # noqa: E402
from scripts.pg_test_schema import base_url, isolated_schema  # noqa: E402
from src.db.session import make_engine, postgresql_url  # noqa: E402

# Executed by Python inside the image. The application port exists only in the
# disposable postgres-test container's network namespace and binds to loopback.
PROBE = """
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

assert os.getuid() != 0
root = Path('/app')
for excluded in ('.git', '.local', '.simulator', '.env', 'tests', 'src/simulator/tests', 'eval/results/benchmark.json'):
    assert not (root / excluded).exists(), excluded
baseline = 'eval/evidence/2026-11-24-unified-core-frozen-baseline'
manifest = json.loads((root / baseline / 'manifest.json').read_text())
assert hashlib.sha256((root / baseline / 'benchmark.json').read_bytes()).hexdigest() == manifest['copy_sha256']

def request(path, headers=None, payload=None):
    headers = dict(headers or {})
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:8000' + path, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=3) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)

deadline = time.monotonic() + 60
while time.monotonic() < deadline:
    try:
        if request('/health')[0] == 200:
            status, data = request('/ready')
            if status == 200 and data['status'] == 'ok':
                break
    except (OSError, urllib.error.URLError):
        pass
    time.sleep(1)
else:
    raise RuntimeError('Image did not become ready')

status, capability = request('/api/v1/demo/capability')
assert status == 200 and capability['run_status'] == 'active' and capability['run_id']
headers = {'X-Expected-Run-ID': capability['run_id']}
benchmark = '/api/v1/simulation/benchmark'
assert request(benchmark, headers)[0] == 401
user = json.loads(os.environ['SEED_USERS_JSON'])[0]
status, login = request('/api/v1/auth/login', payload={k: user[k] for k in ('email', 'password')})
assert status == 200 and login['role'] == 'operator'
headers['Authorization'] = 'Bearer ' + login['access_token']
status, report = request(benchmark, headers)
assert status == 200
source = report['source']
assert source['kind'] == 'versioned_baseline' and source['baseline_id'] == 'backend-unified-core-frozen'
assert source['version'] == manifest['version'] and source['path'] == baseline + '/benchmark.json'
assert len(report['runs']) == 100
status, error = request(benchmark, {**headers, 'X-Expected-Run-ID': str(uuid4())})
assert status == 409 and error['code'] == 'stale_run'
print('Image smoke PASS: non-root, package and hash, health/readiness, login, stale fence and 100 frozen runs')
"""


def docker(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "--context", "default", *args], timeout=100, check=True, **kwargs)


def terminal_status(url: str) -> None:
    engine = make_engine(url, dedicated=True)
    try:
        with engine.connect() as conn:
            if list(conn.scalars(text("SELECT status FROM runs"))) != ["stopped"]:
                raise RuntimeError("Image run did not transition to stopped before schema teardown")
    finally:
        engine.dispose()


def smoke(project: str) -> None:
    name = f"{project}-app"
    pg = docker(
        "ps",
        "-q",
        "--filter",
        f"label=com.chargepilot.test-owner={project}",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--filter",
        "label=com.docker.compose.service=postgres-test",
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not pg or "\n" in pg:
        raise RuntimeError("Expected one owned PostgreSQL test container")
    image = f"p019-backend:{project}"
    owner = docker(
        "image",
        "inspect",
        "-f",
        '{{index .Config.Labels "com.chargepilot.test-owner"}}',
        image,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if owner != project:
        raise RuntimeError("Refusing an image not owned by the disposable test project")
    test_url = base_url()
    test_dsn = postgresql_url(test_url)
    port = docker("port", pg, "5432/tcp", capture_output=True, text=True).stdout.strip()
    if test_dsn.host != "127.0.0.1" or port != f"127.0.0.1:{test_dsn.port}":
        raise RuntimeError("TEST_DATABASE_URL does not refer to the owned PostgreSQL container")
    pg_test = test_dsn.set(port=5432)
    with isolated_schema(migrate=True) as url:
        image_url = postgresql_url(url).set(host="127.0.0.1", port=5432)
        env = checkpoint_environment(
            pg_test.render_as_string(hide_password=False), image_url.render_as_string(hide_password=False)
        )
        os.environ["G7_TEST_SCHEMA"] = env["G7_TEST_SCHEMA"]
        seed_catalogs(url)
        env["PORT"] = "8000"
        env_args = [part for key in env for part in ("--env", key)]

        def owned_app() -> str:
            app = docker("ps", "-aq", "--filter", f"name=^/{name}$", capture_output=True, text=True).stdout.strip()
            if not app:
                return ""
            if (
                "\n" in app
                or docker(
                    "inspect",
                    "-f",
                    '{{index .Config.Labels "com.chargepilot.test-owner"}}',
                    app,
                    capture_output=True,
                    text=True,
                ).stdout.strip()
                != project
            ):
                raise RuntimeError("Refusing to operate on an unowned smoke container")
            return app

        # A stale container would invalidate smoke and could hold an earlier schema.
        if owned_app():
            raise RuntimeError("Smoke container already exists")
        try:
            docker(
                "run",
                "-d",
                "--name",
                name,
                "--label",
                f"com.chargepilot.test-owner={project}",
                "--network",
                f"container:{pg}",
                *env_args,
                image,
                env={**os.environ, **env},
                stdout=subprocess.DEVNULL,
            )
            docker("exec", name, "python", "-c", PROBE)
        except subprocess.SubprocessError:
            app = owned_app()
            if app:
                logs = docker("logs", "--tail", "80", app, capture_output=True, text=True)
                redacted = logs.stdout + logs.stderr
                for value in (env["JWT_SECRET"], env["DATABASE_URL"], env["TEST_DATABASE_URL"], env["SEED_USERS_JSON"]):
                    redacted = redacted.replace(value, "[test value]")
                print(redacted, file=sys.stderr)
            raise
        finally:
            app = owned_app()
            if app:
                docker("stop", "-t", "15", app, stdout=subprocess.DEVNULL)
        terminal_status(url)


def handle_termination(signum, _frame):
    raise SystemExit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"cp-g75-[a-z0-9-]+", args.project):
        parser.error("Expected a disposable cp-g75 project")
    test_url = base_url()
    # Preserve the Docker CLI context for subprocesses, without sharing its
    # inherited provider keys or reading a workspace .env for app settings.
    docker_env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    configure_scratch_environment(test_url)
    os.environ.update(docker_env)
    signal.signal(signal.SIGTERM, handle_termination)
    with tempfile.TemporaryDirectory(prefix="chargepilot-image-") as scratch:
        previous = Path.cwd()
        try:
            os.chdir(scratch)
            smoke(args.project)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
