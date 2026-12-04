"""DB-free verification of the exact packaged runtime hash."""

import tempfile
import unittest
from pathlib import Path

from src.services.build_provenance import read_manifest, write_manifest


class BuildProvenanceTests(unittest.TestCase):
    def test_roundtrip_and_tamper_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "config").mkdir()
            file = root / "src/engine.py"
            file.write_text("original")
            (root / "config/station.yaml").write_text("limit: 42")
            write_manifest(root, "a" * 40, "b" * 64)
            data = read_manifest(root)
            self.assertEqual(data["base_commit"], "a" * 40)
            self.assertEqual(data["working_tree_fingerprint"], "b" * 64)
            (root / "src/__pycache__").mkdir()
            (root / "src/__pycache__/engine.pyc").write_bytes(b"cache")
            self.assertEqual(read_manifest(root), data)
            file.write_text("tampered")
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                read_manifest(root)

    def test_no_fabricated_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "config").mkdir()
            write_manifest(root, "unknown", None)
            self.assertEqual(read_manifest(root)["base_commit"], "unknown")
            with self.assertRaisesRegex(ValueError, "Invalid build source commit"):
                write_manifest(root, "made-up", None)


if __name__ == "__main__":
    unittest.main()
