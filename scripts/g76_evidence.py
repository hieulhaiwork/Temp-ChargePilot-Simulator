"""Create a compact checksummed local integration evidence bundle; never include raw logs or secrets."""

import hashlib
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def seal(out: Path, fingerprint: str, head: str) -> Path:
    files = [
        "run-status.json",
        "candidate-files.json",
        "review-omitted.json",
        "measurement-smoke.json",
        "measurement-full.json",
        "browser.json",
        "docker-final.json",
        "pre-g7/comparison.json",
    ]
    for folder in (
        "history",
        "canonical-legacy",
        "weekly-monday",
        "weekly-sunday",
        "product-legacy",
        "product-monday",
        "product-sunday",
    ):
        files.extend(f"{folder}/{name}" for name in ("manifest.json", "benchmark.json"))
    raw = {name: (out / name).read_bytes() for name in files}
    status = json.loads(raw["run-status.json"])
    assert status["exit_status"] == 0 and status["mode"] == "full-g76"
    assert json.loads(raw["browser.json"])["status"] == "PASS"
    assert json.loads(raw["docker-final.json"])["status"] == "PASS"
    full = json.loads(raw["measurement-full.json"])
    metrics = full["metrics_ms"]
    for key in (
        "ready",
        "station",
        "resident_session",
        "resident_notifications",
        "resident_profile",
        "quote",
        "confirm",
        "cancel",
        "ws_authenticated_snapshot",
        "ws_broadcast_snapshot",
        "resident_chat_mock",
        "resident_chat_mock_sse",
    ):
        assert metrics[key]["n"] >= 30 and metrics[key]["p95"] is not None
    for key in ("fresh_alembic", "seed_catalogs", "lifespan_plus_ready", "battle_wall"):
        assert metrics[key]["n"] >= 5 and metrics[key]["p95"] is not None
    assert full["pure_step_sql_count"] == 0 and full["db_pool"]["outstanding_at_end"] == 0
    baseline = json.loads(raw["pre-g7/comparison.json"])
    junit = ElementTree.parse(out / "backend.xml").getroot()
    suites = [junit] if junit.tag == "testsuite" else list(junit.findall("testsuite"))
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites) for key in ("tests", "failures", "errors", "skipped")
    }
    assert counts["tests"] > 0 and counts["failures"] == counts["errors"] == 0
    manifest = {
        "schema": 1,
        "gate": "G7.6",
        "candidate_head": head,
        "candidate_sha256": fingerprint,
        "status": "LOCAL_MATRIX_PASS_REVIEW_REQUIRED",
        "backend_junit": counts,
        "pre_g7_comparison": baseline["status"],
        "performance_interpretation": "REVIEW_REQUIRED",
        "ci_remote": "NOT_RUN",
        "llm_live": "NOT_RUN",
        "public_deploy": "NOT_RUN",
        "independent_review": "NOT_RUN",
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()},
        "local_log_sha256": {
            name: hashlib.sha256((out / name).read_bytes()).hexdigest()
            for name in (
                "backend.xml",
                "backend.log",
                "eval.log",
                "simulator.log",
                "frontend-test.log",
                "frontend-build.log",
                "docker-smoke.log",
            )
        },
    }
    path = out / "g76-evidence.zip"
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("MANIFEST.json", json.dumps(manifest, indent=2) + "\n")
        for name, data in raw.items():
            bundle.writestr(name, data)
    return path
