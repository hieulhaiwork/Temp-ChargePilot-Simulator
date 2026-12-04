"""Content provenance for the runtime-only image; no Git metadata is copied."""

import argparse
import hashlib
import json
import re
from pathlib import Path

MANIFEST = "build-provenance.json"


def packaged_fingerprint(root: Path) -> str:
    digest = hashlib.sha256()
    for scope in ("config", "src"):
        folder = root / scope
        if not folder.is_dir():
            raise ValueError(f"Missing packaged scope: {scope}")
        for path in sorted(folder.rglob("*")):
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_symlink():
                raise ValueError("Symlink in packaged source")
            if path.is_file():
                digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def validate_revision(commit: str, dirty: str | None) -> None:
    if commit != "unknown" and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid build source commit")
    if dirty is not None and not re.fullmatch(r"[0-9a-f]{64}", dirty):
        raise ValueError("Invalid source working-tree fingerprint")


def write_manifest(root: Path, commit: str, dirty: str | None) -> None:
    validate_revision(commit, dirty)
    data = {
        "schema": 1,
        "base_commit": commit,
        "working_tree_fingerprint": dirty,
        "packaged_source_fingerprint": packaged_fingerprint(root),
    }
    (root / MANIFEST).write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")


def read_manifest(root: Path) -> dict:
    raw = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if raw["schema"] != 1:
        raise ValueError("Unsupported packaged provenance schema")
    validate_revision(raw["base_commit"], raw["working_tree_fingerprint"])
    if raw["packaged_source_fingerprint"] != packaged_fingerprint(root):
        raise ValueError("Packaged source fingerprint mismatch")
    return raw


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--dirty", default="")
    args = parser.parse_args()
    write_manifest(args.root, args.commit, args.dirty or None)


if __name__ == "__main__":
    main()
