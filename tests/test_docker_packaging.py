"""Focused regression tests for F04 Docker packaging and runtime asset hygiene."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from src.services import simulation_service

REPO_ROOT = Path(__file__).resolve().parents[1]
FROZEN_DIR_REL = Path("eval/evidence/2026-11-24-unified-core-frozen-baseline")


def test_dockerignore_excludes_dev_artifacts_and_includes_frozen_baseline() -> None:
    lines = [
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for required_exclude in (
        ".git",
        ".local/",
        ".simulator/",
        ".venv",
        "data/",
        "src/simulator/outputs/",
        "src/simulator/tests/",
        "eval/*",
    ):
        assert required_exclude in lines, f"Missing .dockerignore exclusion: {required_exclude}"

    assert "!eval/results/benchmark.json" not in lines
    assert "!eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json" in lines
    assert "!eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json" in lines


def test_dockerfile_uses_explicit_runtime_allowlist_and_frozen_baseline() -> None:
    content = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY . ." not in content
    assert ".git" not in [line.strip() for line in content.splitlines() if line.strip().upper().startswith("COPY ")]
    for expected in (
        "COPY alembic.ini ./",
        "COPY migrations ./migrations",
        "COPY config ./config",
        "COPY prompts ./prompts",
        "COPY src ./src",
        "eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json",
        "eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json",
    ):
        assert expected in content, f"Missing Dockerfile runtime asset rule: {expected}"


def test_frozen_baseline_loads_from_isolated_docker_image_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staged_root = tmp_path / "app"
    staged_frozen = staged_root / FROZEN_DIR_REL
    staged_frozen.mkdir(parents=True)
    for fname in ("manifest.json", "benchmark.json"):
        src_file = REPO_ROOT / FROZEN_DIR_REL / fname
        dst_file = staged_frozen / fname
        shutil.copy2(src_file, dst_file)
        assert hashlib.sha256(src_file.read_bytes()).hexdigest() == hashlib.sha256(dst_file.read_bytes()).hexdigest()

    monkeypatch.setattr(simulation_service, "REPO_ROOT", staged_root)
    monkeypatch.setattr(simulation_service, "BENCHMARK_BASELINE_DIR", staged_frozen)

    report = simulation_service.latest_benchmark()
    assert report.source is not None
    assert report.source.kind.value == "versioned_baseline"
    assert report.source.baseline_id == "backend-unified-core-frozen"
    assert report.source.path == "eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json"
    assert len(report.runs) == 100
