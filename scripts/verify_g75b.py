"""Self-contained G7 acceptance runner. All Git and Docker test resources are disposable."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
OMIT = {
    "docs/DEVELOPMENT_HISTORY.md",
    "docs/handoff/CURRENT_REPORT.md",
    "docs/handoff/README.md",
    "eval/evidence/FILE_INDEX.md",
    "eval/evidence/g6-b-showcase/comparison.md",
}
LOCAL_COMPONENTS = {
    ".git",
    ".ai-log",
    ".aws",
    ".evidence-local",
    ".local",
    ".simulator",
    ".venv",
    "venv",
    "env",
    "node_modules",
    ".next",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True)


def safe_relative(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or path.as_posix() != name:
        raise ValueError(f"Unsafe path: {name!r}")
    return path


def snapshot_inventory(root: Path) -> dict[str, str]:
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    result = {}
    for name in sorted(set(paths) - {""}):
        rel = safe_relative(name)
        if LOCAL_COMPONENTS.intersection(rel.parts) or (
            rel.name == ".env" or (rel.name.startswith(".env.") and not rel.name.endswith(".example"))
        ):
            continue
        path = root / name
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Unsafe source path: {name}")
        if not path.exists():
            continue
        if not path.is_file():
            raise ValueError(f"Not a regular file: {name}")
        result[name] = digest(path.read_bytes())
    return result


def make_snapshot(source: Path, target: Path, inventory: dict[str, str], *, omit: set[str] | None = None) -> None:
    """Independent Git index and objects; no pointer or alternate to the source repo."""
    head = git(source, "rev-parse", "HEAD").strip()
    subprocess.run(
        ["git", "clone", "--no-hardlinks", "--no-checkout", "--quiet", str(source), str(target)],
        check=True,
    )
    subprocess.run(["git", "-C", str(target), "update-ref", "--no-deref", "HEAD", head], check=True)
    subprocess.run(["git", "-C", str(target), "read-tree", head], check=True)
    if not (target / ".git").is_dir() or (target / ".git/objects/info/alternates").exists():
        raise ValueError("Review must have independent Git metadata")
    for name, expected in inventory.items():
        if omit and name in omit:
            continue
        path = source / safe_relative(name)
        if path.is_symlink() or path.resolve() != path or digest(path.read_bytes()) != expected:
            raise ValueError(f"Candidate changed during copy: {name}")
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst)
        if digest(dst.read_bytes()) != expected:
            raise ValueError(f"Copy mismatch: {name}")


def archive_bytes(root: Path, archive: Path | None) -> dict[str, bytes]:
    """Verify the exact manifest, every entry, and a separate restore trial."""
    manifest_path = root / "docs/history-manifest.json"
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    entries = manifest["entries"]
    expected = {entry["path"]: entry for entry in entries}
    if len(expected) != len(entries) or not entries:
        raise ValueError("Invalid archive manifest")
    for name, entry in expected.items():
        safe_relative(name)
        if len(entry["sha256"]) != 64 or entry["size"] < 0:
            raise ValueError("Invalid archive digest or size")
    if archive is None:
        return {}
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        if len(names) != len(set(names)) or set(names) != {"MANIFEST.json", *("original/" + p for p in expected)}:
            raise ValueError("Archive entry inventory mismatch")
        if bundle.read("MANIFEST.json") != raw:
            raise ValueError("Archive manifest bytes mismatch")
        restored = {}
        with tempfile.TemporaryDirectory(prefix="cp-history-restore-") as temp:
            for name, entry in expected.items():
                data = bundle.read("original/" + name)
                if len(data) != entry["size"] or digest(data) != entry["sha256"]:
                    raise ValueError(f"Archive integrity mismatch: {name}")
                path = Path(temp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                if digest(path.read_bytes()) != entry["sha256"]:
                    raise ValueError(f"Restore mismatch: {name}")
                restored[name] = data
    print(f"Archive restore PASS: {len(restored)} exact files")
    return restored


def verify_integrity(root: Path, archive: Path | None) -> None:
    restored = archive_bytes(root, archive)
    manifest = json.loads((root / "docs/history-manifest.json").read_bytes())
    mapped = {entry["path"]: entry["sha256"] for entry in manifest["entries"]}
    checked = 0
    pending = 0
    protected = (root / "scripts/g75-protected.sha256").read_text().splitlines()
    if len(protected) != 231:
        raise ValueError("Protected baseline inventory must have 231 entries")
    seen = set()
    for line in protected:
        expected, name = line.split("  ", 1)
        safe_relative(name)
        if name in seen:
            raise ValueError("Duplicate protected path")
        seen.add(name)
        if name in mapped:
            if mapped[name] != expected:
                raise ValueError(f"Archive mapping changed protected digest: {name}")
            if not restored:
                pending += 1
                continue
            actual = digest(restored[name])
        else:
            actual = digest((root / name).read_bytes())
        if actual != expected:
            raise ValueError(f"Protected file changed: {name}")
        checked += 1
    if (
        digest((root / "tests/fixtures/stations/g0-station-snapshots.json").read_bytes())
        != mapped["docs/handoff/g0-station-snapshots.json"]
    ):
        raise ValueError("Relocated G0 fixture mismatch")
    extra = (root / "scripts/g75-station-fixtures.sha256").read_text().splitlines()
    for line in extra:
        expected, name = line.split("  ", 1)
        if digest((root / safe_relative(name)).read_bytes()) != expected:
            raise ValueError(f"Historical station fixture changed: {name}")
    print(f"Protected SHA-256: {checked}/231 verified, {pending} archive bytes NOT_RUN; station fixture hashes PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, default=Path(sys.executable))
    parser.add_argument("--simulator", type=Path)
    parser.add_argument("--archive", type=Path, help="Verified handoff archive ZIP; required for full acceptance")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--g76", action="store_true", help="Final integration, browser, restart/restore and timing")
    parser.add_argument("--playwright-dir", type=Path, help="External isolated Playwright installation")
    parser.add_argument("--chromium", type=Path, help="Optional Chromium executable")
    parser.add_argument("--pre-g7-baseline", type=Path, help="Pinned source archive of mirror 86d10ab")

    args = parser.parse_args()
    if not args.archive and not args.preflight_only:
        parser.error("--archive is required for full acceptance")
    if args.g76 and not args.preflight_only:
        if not args.playwright_dir or not args.pre_g7_baseline:
            parser.error("G7.6 requires --playwright-dir and --pre-g7-baseline")
        if not (args.playwright_dir / "node_modules/playwright/index.mjs").is_file():
            parser.error("Playwright is not installed in --playwright-dir")
        from compare_pre_g7 import verify_archive

        try:
            verify_archive(args.pre_g7_baseline)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    root = Path.cwd().resolve()
    if root != ROOT:
        parser.error("Run from repository root")
    out = Path(tempfile.mkdtemp(prefix="chargepilot-g76-verify." if args.g76 else "chargepilot-g75b-v2-verify."))
    print(f"Verification output: {out}", flush=True)
    started = datetime.now(UTC)
    status = 1
    try:
        original_head = git(root, "rev-parse", "HEAD").strip()
        inventory = snapshot_inventory(root)
        (out / "candidate-files.json").write_text(json.dumps(inventory, indent=2, sort_keys=True))
        fingerprint = hashlib.sha256()
        for name, sha in inventory.items():
            fingerprint.update(name.encode() + b"\0" + bytes.fromhex(sha))
        print(f"Source snapshot: {len(inventory)} files, fingerprint={fingerprint.hexdigest()}", flush=True)
        source, behavior = out / "source", out / "behavior"
        make_snapshot(root, source, inventory)
        verify_integrity(source, args.archive.resolve() if args.archive else None)
        make_snapshot(source, behavior, inventory, omit=OMIT)
        (out / "review-omitted.json").write_text(json.dumps(sorted(OMIT & inventory.keys()), indent=2))
        if snapshot_inventory(root) != inventory or git(root, "rev-parse", "HEAD").strip() != original_head:
            raise ValueError("Source changed during snapshot creation")
        env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
        env.update(
            G75B_OUT=str(out),
            G75B_SOURCE=str(source),
            G75B_BEHAVIOR=str(behavior),
            PYTHON_BIN=str(args.backend.absolute()),
            GIT_OPTIONAL_LOCKS="0",
            NPM_CONFIG_USERCONFIG="/dev/null",
            NEXT_TELEMETRY_DISABLED="1",
            PYTHONUNBUFFERED="1",
        )
        if args.simulator:
            env["MINIMAL_PYTHON"] = str(args.simulator.absolute())
        if args.g76 and not args.preflight_only:
            # Reserve two distinct ports together, then release immediately. Browser checks
            # its unique run ID and owned child processes; collision fails closed.
            with socket.socket() as api_port, socket.socket() as frontend_port:
                api_port.bind(("127.0.0.1", 0))
                frontend_port.bind(("127.0.0.1", 0))
                env.update(
                    CP_G76_API_PORT=str(api_port.getsockname()[1]),
                    CP_G76_FRONTEND_PORT=str(frontend_port.getsockname()[1]),
                )
            env.update(
                CP_G76_PLAYWRIGHT=str(args.playwright_dir.resolve()),
                CP_G76_BASELINE=str(args.pre_g7_baseline.resolve()),
            )
            if args.chromium:
                env["CP_G76_CHROMIUM"] = str(args.chromium.resolve())
        mode = "--preflight-only" if args.preflight_only else "full-g76" if args.g76 else "full"
        result = subprocess.run(
            ["bash", str(source / "scripts/verify_g75b.sh"), mode],
            env=env,
            check=False,
        )
        status = result.returncode
        if snapshot_inventory(root) != inventory or git(root, "rev-parse", "HEAD").strip() != original_head:
            print("Source changed during verification; do not accept result", file=sys.stderr)
            status = 1
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
    finally:
        (out / "run-status.json").write_text(
            json.dumps(
                {
                    "started_at": started.isoformat(),
                    "finished_at": datetime.now(UTC).isoformat(),
                    "mode": "preflight" if args.preflight_only else "full-g76" if args.g76 else "full",
                    "exit_status": status,
                },
                indent=2,
            )
            + "\n"
        )
    if status == 0 and args.g76 and not args.preflight_only:
        from g76_evidence import seal

        try:
            path = seal(out, fingerprint.hexdigest(), original_head)
            print(f"G7.6 shareable evidence: {path}", flush=True)
        except Exception as exc:  # Evidence is mandatory; any sealing failure invalidates acceptance.
            print(f"Evidence sealing failed: {exc}", file=sys.stderr)
            record = out / "run-status.json"
            data = json.loads(record.read_text())
            data["exit_status"] = 1
            record.write_text(json.dumps(data, indent=2) + "\n")
            (out / "g76-evidence.zip").unlink(missing_ok=True)
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
