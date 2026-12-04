"""DB-free regression checks for archive and independent review snapshots."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

from scripts.check_docs import check_history_manifest
from scripts.verify_g75b import archive_bytes, make_snapshot, snapshot_inventory
from src.models.simulation import Scenario
from src.models.station import StationConfig
from src.services import catalog
from src.services.experiment import canonical_sha256

ROOT = Path(__file__).resolve().parents[2]


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True)


class ReviewToolingTests(unittest.TestCase):
    def test_snapshot_has_independent_index_and_no_local_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            root.mkdir()
            git(root, "init", "-q")
            (root / "x").write_text("old")
            (root / "removed").write_text("old")
            git(root, "add", "x", "removed")
            git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
            (root / "x").write_text("candidate")
            (root / "removed").unlink()
            (root / "new").write_text("new")
            (root / ".env.test").write_text("synthetic-secret")
            index_before = (root / ".git/index").read_bytes()
            inventory = snapshot_inventory(root)
            target = Path(tmp) / "review"
            make_snapshot(root, target, inventory)
            self.assertEqual(set(inventory), {"x", "new"})
            self.assertEqual((target / "x").read_text(), "candidate")
            self.assertFalse((target / "removed").exists())
            self.assertFalse((target / ".env.test").exists())
            self.assertNotEqual(
                git(root, "rev-parse", "--absolute-git-dir"), git(target, "rev-parse", "--absolute-git-dir")
            )
            (target / "x").write_text("review-only")
            subprocess.run(
                ["git", "-C", str(target), "add", "x"],
                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                check=True,
            )
            self.assertEqual((root / ".git/index").read_bytes(), index_before)
            self.assertEqual((root / "x").read_text(), "candidate")

    def test_station_inputs_and_historical_fixture(self):
        product = StationConfig.model_validate(
            yaml.safe_load((ROOT / "config/stations/hybrid_9port.yaml").read_text()), extra="forbid"
        )
        historic = StationConfig.model_validate(
            yaml.safe_load((ROOT / "tests/fixtures/stations/g75_260kw.yaml").read_text()), extra="forbid"
        )
        catalog._validate_station_topology(product)
        catalog._validate_station_topology(historic)
        self.assertEqual(product.station_id, "CP-01")
        self.assertAlmostEqual(product.grid_input_limit_kw, 248.21052631578948)
        self.assertEqual(product.zone_budgets_kw, {"AC": 19.8, "DC": 216.0})
        self.assertEqual(product.connectors, historic.connectors)
        self.assertEqual(product.cabinets, historic.cabinets)
        self.assertEqual(product.planning.dc_charging_model, "vinfast_profiles_v0_1")
        snapshot = json.loads((ROOT / "tests/fixtures/stations/g0-station-snapshots.json").read_text())
        projection = historic.model_copy(update={"planning": None}).model_dump(mode="json")
        self.assertEqual(canonical_sha256(projection), snapshot["stations"]["s9"]["after"]["sha256"])
        for config, folder in (
            (product, ROOT / "config/scenarios/hybrid_9port"),
            (historic, ROOT / "tests/fixtures/scenarios/g75_260kw"),
        ):
            paths = sorted(folder.rglob("*.yaml"))
            self.assertEqual(len(paths), 3)
            for path in paths:
                raw = yaml.safe_load(path.read_text())
                self.assertEqual(raw.pop("station_profile"), "hybrid_9port")
                self.assertEqual(raw.pop("purpose"), path.parent.name)
                scenario = Scenario.model_validate(raw, extra="forbid")
                self.assertEqual(scenario.scenario_id, path.stem)
                catalog.validate_scenario(scenario, config)
                self.assertEqual(scenario.power_limit_kw, config.grid_input_limit_kw)

    def test_archive_bytes_and_manifest_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs/handoff").mkdir(parents=True)
            (root / "docs/handoff/README.md").write_text('<a id="archive-old"></a>\n')
            content = b"historical"
            entry = {
                "path": "docs/handoff/OLD.md",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "origin": "a" * 40,
                "disposition": "relocated",
            }
            manifest = {"schema": 1, "source_commit": "a" * 40, "entries": [entry]}
            raw = json.dumps(manifest).encode()
            (root / "docs/history-manifest.json").write_bytes(raw)
            self.assertEqual(check_history_manifest(root), [])
            archive = root / " archive.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("MANIFEST.json", raw)
                z.writestr("original/" + entry["path"], content)
            self.assertEqual(archive_bytes(root, archive), {entry["path"]: content})
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("MANIFEST.json", raw)
                z.writestr("original/" + entry["path"], b"corrupted!")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                archive_bytes(root, archive)
            manifest["entries"].append(entry)
            (root / "docs/history-manifest.json").write_text(json.dumps(manifest))
            self.assertTrue(check_history_manifest(root))
            with self.assertRaisesRegex(ValueError, "Invalid archive manifest"):
                archive_bytes(root, None)


if __name__ == "__main__":
    unittest.main()
