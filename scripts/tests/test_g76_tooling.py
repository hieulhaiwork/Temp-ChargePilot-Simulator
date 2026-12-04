"""Fail-closed timing comparison and evidence tests without PostgreSQL."""

import copy
import tempfile
import unittest
from pathlib import Path

from scripts.compare_pre_g7 import differences, verify_archive
from scripts.g76_evidence import seal


class Gate76ToolingTests(unittest.TestCase):
    def test_timing_eligibility_requires_same_physical_inputs_and_kpis(self):
        source = {
            "inputs": {"scenario_sha256": "scenario", "workload_sha256": "workload"},
            "experiment": {
                key: "same"
                for key in (
                    "station_config_sha256",
                    "tariff_sha256",
                    "policy_id",
                    "policy_version",
                    "dc_charging_model",
                    "components",
                    "parameters",
                    "time_config",
                )
            },
            "kpis": {"replan_p95_seconds": 0.1, "energy_cost_vnd": 100},
        }
        candidate = copy.deepcopy(source)
        candidate["kpis"]["replan_p95_seconds"] = 0.2
        self.assertEqual(differences(source, candidate), [])
        candidate["inputs"]["workload_sha256"] = "changed"
        candidate["experiment"]["tariff_sha256"] = "changed"
        candidate["kpis"]["energy_cost_vnd"] = 101
        self.assertEqual(differences(source, candidate), ["workload_sha256", "tariff_sha256", "non_timing_kpis"])

    def test_invalid_source_archive_and_partial_evidence_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive.tar.gz"
            archive.write_bytes(b"not the pinned archive")
            with self.assertRaisesRegex(ValueError, "differs from pinned"):
                verify_archive(archive)
            with self.assertRaises(FileNotFoundError):
                seal(root, "fingerprint", "head")
            self.assertFalse((root / "g76-evidence.zip").exists())
