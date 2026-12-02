"""The current release profile must reproduce the frozen Unified Core evidence."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_release_numerical_versions_match_frozen_baseline():
    manifest = json.loads(
        (ROOT / "eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json").read_text(encoding="utf-8")
    )

    pins = {}

    for raw in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()

        if line:
            name, version = line.split("==", 1)

            assert name not in pins, f"Duplicate constraint for {name}"

            pins[name] = version

    for package in ("ev2gym", "numpy", "scipy"):
        assert pins[package] == manifest["libraries"][package], (
            f"{package} drifted from frozen evidence. An explicit reviewed baseline migration is required."
        )
