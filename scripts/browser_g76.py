"""Start a single real Uvicorn + built Next.js over a disposable PostgreSQL schema."""

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.checkpoint_test_env import checkpoint_environment, seed_catalogs  # noqa: E402
from scripts.pg_test_schema import base_url, isolated_schema  # noqa: E402
from src.db.session import postgresql_url  # noqa: E402


def await_ready(process: subprocess.Popen, url: str, *, expected_run: str | None = None) -> None:
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Owned server exited during startup")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    if expected_run is not None:
                        data = json.load(response)
                        if data.get("run_id") != expected_run or data.get("run_status") != "active":
                            raise RuntimeError("Wrong backend run at browser smoke port")
                    return
        except OSError:
            time.sleep(0.25)
    raise TimeoutError("Owned server did not become ready")


def stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=10)
        raise RuntimeError("Owned server did not stop gracefully")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, required=True)
    parser.add_argument("--frontend-port", type=int, required=True)
    parser.add_argument("--playwright-dir", type=Path, required=True)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() or not out.parent.is_dir():
        parser.error("Output must be new in an existing directory")
    if not (args.playwright_dir / "node_modules/playwright/index.mjs").is_file():
        parser.error("Playwright installation directory missing")
    if args.chromium and not args.chromium.is_file():
        parser.error("Chromium executable does not exist")
    if args.api_port == args.frontend_port or not all(1024 <= p <= 65535 for p in (args.api_port, args.frontend_port)):
        parser.error("Expected two distinct non-privileged loopback ports")
    test_url = base_url()
    if postgresql_url(test_url).host != "127.0.0.1":
        parser.error("Browser smoke requires loopback test database")
    frontend_url = f"http://127.0.0.1:{args.frontend_port}"
    api_url = f"http://127.0.0.1:{args.api_port}"
    inherited = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    with isolated_schema(migrate=True) as url, tempfile.TemporaryDirectory(prefix="cp-g76-browser-") as scratch:
        env = checkpoint_environment(test_url, url, resident=True)
        with patch.dict(os.environ, {key: env[key] for key in ("TEST_DATABASE_URL", "G7_TEST_SCHEMA")}):
            seed_catalogs(url)
        env.update(
            PYTHONPATH=str(ROOT),
            CORS_ORIGINS=frontend_url,
            LOCAL_OPERATOR_BOOTSTRAP="false",
            SIM_TIME_SCALE="1",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            PYTHONUNBUFFERED="1",
        )
        api = frontend = None
        # These logs contain only synthetic local activity; do not include in shareable manifest.
        with (
            (out.parent / "browser-backend.log").open("x") as api_log,
            (out.parent / "browser-frontend.log").open("x") as frontend_log,
        ):
            try:
                api = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "src.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(args.api_port),
                        "--workers",
                        "1",
                        "--no-proxy-headers",
                    ],
                    cwd=scratch,
                    env={**inherited, **env},
                    stdout=api_log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                await_ready(api, api_url + "/api/v1/demo/capability", expected_run=env["INTERACTIVE_RUN_ID"])
                await_ready(api, api_url + "/ready")
                frontend = subprocess.Popen(
                    [
                        "node",
                        "node_modules/next/dist/bin/next",
                        "start",
                        "--hostname",
                        "127.0.0.1",
                        "--port",
                        str(args.frontend_port),
                    ],
                    cwd=ROOT / "frontend",
                    env={**inherited, "NEXT_TELEMETRY_DISABLED": "1"},
                    stdout=frontend_log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                await_ready(frontend, frontend_url)
                cmd = [
                    "node",
                    str(ROOT / "scripts/browser_g76.mjs"),
                    str(args.playwright_dir.resolve()),
                    frontend_url,
                    api_url,
                    str(out),
                ]
                if args.chromium:
                    cmd.append(str(args.chromium.resolve()))
                subprocess.run(
                    cmd,
                    env={**inherited, "CP_BROWSER_USERS": env["SEED_USERS_JSON"]},
                    cwd=scratch,
                    timeout=300,
                    check=True,
                )
            finally:
                try:
                    stop(frontend)
                finally:
                    stop(api)


if __name__ == "__main__":
    main()
