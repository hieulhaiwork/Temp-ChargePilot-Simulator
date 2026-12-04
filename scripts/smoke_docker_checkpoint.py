"""Exercise the production image CMD in a disposable PostgreSQL test namespace."""

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command  # noqa: E402
from sqlalchemy import text  # noqa: E402

from scripts.checkpoint_test_env import checkpoint_environment, configure_scratch_environment, seed_catalogs  # noqa: E402
from scripts.pg_test_schema import alembic_config, base_url, isolated_schema  # noqa: E402
from src.db.session import make_engine, postgresql_url  # noqa: E402

# Executed by Python inside the image. The application port exists only in the
# disposable postgres-test container's network namespace and binds to loopback.
PROBE = """
import hashlib
import json
import os
import time
from datetime import datetime, timedelta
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

def request(path, headers=None, payload=None, method=None):
    headers = dict(headers or {})
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:8000' + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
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
from src.services.build_provenance import read_manifest
build = read_manifest(root)
status, battle = request('/api/v1/demo/battle', headers, {
    'scenario_id': 'hybrid_evening', 'left_policy_id': 'B0', 'right_policy_id': 'M3a'
})
assert status == 200 and battle['sourceKind'] == 'battle'
left, right = (battle[side]['provenance'] for side in ('left', 'right'))
for data in (left, right):
    assert data['baseCommit'] == build['base_commit']
    assert data['workingTreeFingerprint'] == build['working_tree_fingerprint']
    assert data['packagedSourceFingerprint'] == build['packaged_source_fingerprint']
for key in ('scenarioHash', 'workloadHash', 'stationConfigHash', 'tariffHash', 'catalogContentHash'):
    assert left[key] == right[key] and left[key]
for side in ('left', 'right'):
    assert battle[side]['finalKpis']['appliedConstraintViolations'] == 0
print('Image smoke PASS: non-root, package, readiness, auth, fence, frozen benchmark, actual Battle provenance')

phase = os.getenv('CP_G76_PHASE')
if phase:
    assert build['base_commit'] != 'unknown'
    assert not capability['local_operator_bootstrap']
    assert request('/api/v1/demo/operator/session', payload={})[0] == 404
    resident = json.loads(os.environ['SEED_USERS_JSON'])[1]
    status, login = request('/api/v1/auth/login', payload={k: resident[k] for k in ('email', 'password')})
    assert status == 200 and login['role'] == 'resident'
    res = {'Authorization': 'Bearer ' + login['access_token'], 'X-Expected-Run-ID': capability['run_id']}
    assert request('/api/v1/operator/station', res)[0] == 403
    status, owned = request('/api/v1/resident/vehicles', res)
    assert status == 200 and len(owned) == 1
    assert request('/api/v1/resident/bookings/current', res) == (200, None)
    if phase == 'first':
        status, hold = request('/api/v1/demo/clock/holds', res, {})
        assert status == 200
        now = datetime.fromisoformat(hold['clock']['station_now'])
        body = {'mode':'walk_in', 'zone':'AC', 'vehicle_model':owned[0]['vehicle_model'],
                'owned_vehicle_id':owned[0]['vehicle_id'], 'soc_now':30, 'soc_target':60,
                'deadline':(now + timedelta(hours=4)).isoformat()}
        status, quote = request('/api/v1/resident/quotes', res, body)
        assert status == 200 and quote['feasible']
        status, booking = request('/api/v1/resident/bookings', {**res, 'Idempotency-Key':str(uuid4())}, body)
        assert status in (200, 201) and booking['request']['owned_vehicle_id'] == owned[0]['vehicle_id']
        assert request('/api/v1/resident/bookings/current', res)[1]['booking_id'] == booking['booking_id']
        status, released = request('/api/v1/demo/clock/holds/' + hold['hold_id'], res, method='DELETE')
        assert status == 200 and released['released']
    else:
        previous = os.environ['CP_G76_PREVIOUS_RUN']
        assert previous != capability['run_id']
        assert request('/api/v1/resident/vehicles', {**res, 'X-Expected-Run-ID':previous})[0] == 409
    print('G76_RESULT=' + json.dumps({'run_id':capability['run_id'], 'resident_id':login['user_id'],
          'vehicle_id':owned[0]['vehicle_id'], 'packaged_hash':build['packaged_source_fingerprint'],
          'base_commit':build['base_commit'], 'phase':phase}))
"""


def docker(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "--context", "default", *args], timeout=180, check=True, **kwargs)


def terminal_status(url: str, count: int = 1) -> None:
    engine = make_engine(url, dedicated=True)
    try:
        with engine.connect() as conn:
            if list(conn.scalars(text("SELECT status FROM runs"))) != ["stopped"] * count:
                raise RuntimeError("Image run did not transition to stopped before schema teardown")
    finally:
        engine.dispose()


def normalize_constraint_definition(definition: str) -> str:
    # pg_dump/restore can reparse a varchar-literal array cast to text[] as
    # individual casts to text. Match only that equivalent representation.
    element = r"\('[a-zA-Z0-9_]+'::character varying\)::text"

    def cast_array(match: re.Match[str]) -> str:
        literals = re.sub(r"\(('[a-zA-Z0-9_]+'::character varying)\)::text", r"\1", match[1])
        return f"(ARRAY[{literals}])::text[]"

    if ":CHECK (" in definition:
        return re.sub(rf"(?<= = ANY \()ARRAY\[({element}(?:, {element})*)\]", cast_array, definition)
    return definition


def database_signature(url: str) -> dict:
    engine = make_engine(url, dedicated=True)
    try:
        with engine.connect() as conn:
            names = conn.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() ORDER BY tablename")
            )
            tables = {}
            for name in list(names):
                quoted = engine.dialect.identifier_preparer.quote(name)
                rows = conn.execute(
                    text(f"SELECT to_jsonb(t)::text FROM {quoted} t ORDER BY to_jsonb(t)::text")
                ).scalars()
                hashes = [hashlib.sha256(row.encode()).hexdigest() for row in rows]
                tables[name] = {"rows": len(hashes), "sha256": hashlib.sha256("".join(hashes).encode()).hexdigest()}
            constraints = [
                normalize_constraint_definition(definition)
                for definition in conn.scalars(
                    text(
                        "SELECT conname || ':' || pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE connamespace=current_schema()::regnamespace ORDER BY conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
                    )
                )
            ]
            return {"tables": tables, "constraints": constraints}
    finally:
        engine.dispose()


def backup_restore(pg: str, url: str) -> dict:
    schema = postgresql_url(url).query["options"].removeprefix("-csearch_path=")
    if not re.fullmatch(r"cp_test_[0-9a-f]{32}", schema):
        raise ValueError("Refusing backup/restore outside disposable schema")
    before = database_signature(url)
    common = ["exec", "-e", "PGPASSWORD=chargepilot_test_only", pg]
    args = ["-h", "127.0.0.1", "-U", "chargepilot_test", "-d", "chargepilot_test"]
    dump = docker(
        *common,
        "pg_dump",
        *args,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--schema",
        schema,
        stdout=subprocess.PIPE,
    ).stdout
    if not dump:
        raise RuntimeError("Empty test backup")
    # Restore only the archived schema, after the first app has stopped; atomic rollback on failure.
    docker(
        "exec",
        "-i",
        "-e",
        "PGPASSWORD=chargepilot_test_only",
        pg,
        "pg_restore",
        *args,
        "--clean",
        "--if-exists",
        "--single-transaction",
        "--exit-on-error",
        "--no-owner",
        "--no-privileges",
        input=dump,
    )
    after = database_signature(url)
    if before != after:
        raise RuntimeError("Backup/restore data or constraint mismatch")
    print("PostgreSQL disposable schema backup/restore PASS (all table hashes and constraints)")
    return {
        "bytes": len(dump),
        "sha256": hashlib.sha256(dump).hexdigest(),
        "table_count": len(before["tables"]),
        "constraints": len(before["constraints"]),
        "data_and_constraints_equal": True,
    }


def smoke(project: str, final_output: Path | None = None) -> None:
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
    with isolated_schema(migrate=final_output is None) as url:
        if final_output:
            command.upgrade(alembic_config(url), "0010")
            engine = make_engine(url, dedicated=True)
            try:
                with engine.connect() as conn:
                    assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0010"
            finally:
                engine.dispose()
            command.upgrade(alembic_config(url), "head")
            print("Controlled 0010 -> 0011 schema upgrade PASS")
        image_url = postgresql_url(url).set(host="127.0.0.1", port=5432)
        env = checkpoint_environment(
            pg_test.render_as_string(hide_password=False),
            image_url.render_as_string(hide_password=False),
            resident=final_output is not None,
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

        def run_image(phase: str = "", previous: str = "") -> dict:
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
                probe = docker(
                    "exec",
                    "--env",
                    f"CP_G76_PHASE={phase}",
                    "--env",
                    f"CP_G76_PREVIOUS_RUN={previous}",
                    name,
                    "python",
                    "-c",
                    PROBE,
                    capture_output=True,
                    text=True,
                )
                for line in probe.stdout.splitlines():
                    if not line.startswith("G76_RESULT="):
                        print(line)
                result = [
                    line.removeprefix("G76_RESULT=")
                    for line in probe.stdout.splitlines()
                    if line.startswith("G76_RESULT=")
                ]
                return json.loads(result[0]) if phase else {}
            except subprocess.CalledProcessError as exc:
                # Do not emit env values, bearer tokens or request/response bodies.
                print(
                    f"Image command failed (exit={exc.returncode}); probe assertion or runtime failure", file=sys.stderr
                )
                if exc.stderr:
                    print(str(exc.stderr)[-2000:], file=sys.stderr)
                raise
            finally:
                app = owned_app()
                if app:
                    docker("stop", "-t", "15", app, stdout=subprocess.DEVNULL)
                    docker("rm", app, stdout=subprocess.DEVNULL)

        first = run_image("first" if final_output else "")
        terminal_status(url)
        if final_output:
            restored = backup_restore(pg, url)
            previous = env["INTERACTIVE_RUN_ID"]
            env["INTERACTIVE_RUN_ID"] = uuid4().hex
            second = run_image("second", previous)
            terminal_status(url, 2)
            assert first["run_id"] == previous and second["run_id"] == env["INTERACTIVE_RUN_ID"]
            for key in ("resident_id", "vehicle_id", "packaged_hash", "base_commit"):
                assert first[key] == second[key]
            summary = database_signature(url)
            assert summary["tables"]["runs"]["rows"] == 2
            final_output.write_text(
                json.dumps(
                    {
                        "status": "PASS",
                        "two_sequential_image_runs": True,
                        "persistent_account_and_vehicle": True,
                        "isolated_booking_scope": True,
                        "stale_fence": True,
                        "backup_restore": restored,
                        "packaged_source_fingerprint": first["packaged_hash"],
                        "base_commit": first["base_commit"],
                        "terminal_runs": 2,
                    },
                    indent=2,
                )
                + "\n"
            )
            print("Two image lifespans, persisted identity, old run isolation and restored database PASS")


def handle_termination(signum, _frame):
    raise SystemExit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--final-output", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"cp-g75-[a-z0-9-]+", args.project):
        parser.error("Expected a disposable cp-g75 project")
    final_output = args.final_output.resolve() if args.final_output else None
    if final_output and final_output.exists():
        parser.error("Final output already exists")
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
            smoke(args.project, final_output)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
