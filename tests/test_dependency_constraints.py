"""The current release profile must reproduce the frozen Unified Core evidence."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from scripts import dependencies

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


def test_install_refuses_dirty_venv_before_running_pip(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["dependencies.py", "install", "backend"])
    monkeypatch.setattr(dependencies, "check_venv", lambda: None)
    monkeypatch.setattr(
        dependencies,
        "distributions",
        lambda: [SimpleNamespace(metadata={"Name": name}) for name in ("NumPy", "pandapower", "Pandas")],
    )
    run = Mock()
    monkeypatch.setattr(dependencies.subprocess, "run", run)

    assert dependencies.main() == 1
    run.assert_not_called()
    message = capsys.readouterr().err
    assert "outside manifest: pandapower" in message
    assert "forbidden in backend: pandas" in message
    assert "new isolated Python 3.12 venv" in message
    assert "numpy" not in message.lower()


def test_install_preflight_allows_version_changes_for_pinned_names(monkeypatch):
    groups, pins = dependencies.read_manifest()
    monkeypatch.setattr(
        dependencies, "distributions", lambda: [SimpleNamespace(metadata={"Name": "NumPy"}, version="1.26.0")]
    )

    dependencies.check_install_environment("backend", groups, pins)
