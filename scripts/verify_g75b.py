"""Run the G7.5B checks with the preserved v2 workloads and immutable assertions."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

V2_SHA256 = "728a16d26da5242d47f2b5de172a439c2a0073476e0f1f646afbb6df2571aa8e"
REVIEW_SUMMARIES = {
    "docs/DEVELOPMENT_HISTORY.md",
    "docs/handoff/README.md",
    "docs/handoff/HANDOFF_HISTORY_2026-12-03.md",
    "docs/handoff/HANDOFF_HISTORY_2026-12-04_G74.md",
    "docs/handoff/CHARGEPILOT_HOTFIX_REACCEPTANCE.md",
    "docs/handoff/REVIEW_PHASE1_RESULT.md",
    "docs/handoff/REREVIEW_PHASE1_RESULT.md",
    "eval/evidence/FILE_INDEX.md",
    "eval/evidence/g6-b-showcase/comparison.md",
}


def make_review_tree(source: Path, target: Path) -> None:
    """Copy the candidate into a separate workspace with known result summaries omitted."""
    target.mkdir()
    retained = []
    omitted = []
    manifest = json.loads((target.parent / "candidate-files.json").read_text(encoding="utf-8"))
    shutil.copy2(source / ".git", target / ".git")
    for rel, expected_sha in sorted(manifest.items()):
        path = source / rel
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Review snapshot contains an unsafe path")
        summary = rel in REVIEW_SUMMARIES or (
            path.parent == source / "docs/handoff" and path.name.endswith("_REPORT.md")
        )
        entry = (hashlib.sha256(path.read_bytes()).hexdigest(), rel)
        if entry[0] != expected_sha:
            raise ValueError(f"Candidate byte mismatch: {rel}")
        # These summaries are verified in the full candidate before this copy.
        if summary:
            omitted.append(entry)
            continue
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst)
        retained.append(entry)
    for label, records in (("review-inputs", retained), ("review-omitted", omitted)):
        (target.parent / f"{label}.sha256").write_text(
            "".join(f"{digest}  {name}\n" for digest, name in records), encoding="utf-8"
        )
    print(f"Behavior workspace: {target} ({len(retained)} retained, {len(omitted)} old result summaries omitted)")


def derive_driver(source: str) -> str:
    """Preserve the pinned v2 matrix, removing only the duplicate focused invocation."""

    def replace(old: str, new: str) -> None:
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("Unexpected v2 verifier layout")
        source = source.replace(old, new, 1)

    replace('OUT=$(mktemp -d "${TMPDIR:-/tmp}/chargepilot-g75-v2-verify.XXXXXXXX")', 'OUT="${G75B_OUT:?}"')
    replace('TREE="$OUT/source"', 'TREE="$OUT/source"\nRUN_TREE="$TREE"')
    replace('(cd "$TREE" && bash scripts/ci_postgres.sh stop', '(cd "$RUN_TREE" && bash scripts/ci_postgres.sh stop')
    replace("=== G7.5 v2 LOCAL VERIFICATION PASS ===", "=== G7.5B LOCAL VERIFICATION PASS ===")
    replace("=== G7.5 v2 VERIFICATION FAILED", "=== G7.5B VERIFICATION FAILED")
    replace("trap cleanup EXIT", "trap cleanup EXIT\ntrap 'exit 130' INT\ntrap 'exit 143' TERM")
    replace(
        '    rm -rf -- "$TREE" # Only this script\'s disposable source copy.', '    echo "Snapshots retained in $OUT."'
    )
    replace(
        "# Clone locally without altering original branch/index/worktree.\n"
        "head=$(git rev-parse HEAD)\n"
        'git clone --shared --no-checkout --quiet "$ROOT" "$TREE"\n'
        'git -C "$TREE" checkout --quiet --detach "$head"',
        'mkdir "$TREE"\nprintf \'gitdir: %s\\n\' "$(git rev-parse --absolute-git-dir)" > "$TREE/.git"',
    )
    replace(
        "import hashlib, pathlib, shutil, subprocess, sys",
        "import hashlib, json, pathlib, shutil, subprocess, sys",
    )
    replace(
        'for name in sorted(set(paths) - {""}):',
        'manifest = {}\nfor name in sorted(set(paths) - {""}):',
    )
    replace(
        '{".git", ".ai-log", ".local", ".simulator", ".venv", "node_modules", ".next"}',
        '{".git", ".ai-log", ".aws", ".evidence-local", ".local", ".simulator", ".venv", "node_modules", ".next"}',
    )
    replace(
        "if src.is_symlink() or not src.is_file() or dst.is_symlink():",
        "if src.is_symlink() or src.resolve() != src or not src.is_file() or dst.is_symlink():",
    )
    replace(
        '    count += 1\nprint(f"Source snapshot:',
        "    manifest[name] = hashlib.sha256(data).hexdigest()\n"
        "    count += 1\n"
        '(target.parent / "candidate-files.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))\n'
        'print(f"Source snapshot:',
    )
    replace(
        "backend() {\n  env -i",
        "backend() {\n  { printf 'backend'; printf ' %q' \"$@\"; printf '\\n'; } >> \"$OUT/commands.log\"\n  env -i",
    )
    replace(
        "scripts/smoke_docker_checkpoint.py scripts/measure_showcase.py)",
        "scripts/smoke_docker_checkpoint.py scripts/measure_showcase.py scripts/verify_g75b.py)",
    )
    replace(
        'if [[ "$MODE" == --preflight-only ]]; then finished=1; exit 0; fi',
        """RUN_TREE="$OUT/behavior"
"$PYTHON_BIN" "$G75B_ENTRY" --derive-review-tree "$TREE" "$RUN_TREE"
if [[ "$MODE" == --preflight-only ]]; then finished=1; exit 0; fi
cd "$RUN_TREE"
docker --context default version --format 'Docker Engine {{.Server.Version}}'
docker --context default compose version""",
    )
    replace(
        "LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false AGENT_DEMO_SERVICES=false",
        "LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false AGENT_DEMO_SERVICES=false GIT_OPTIONAL_LOCKS=0",
    )
    start = source.index('echo "=== Focused ==="')
    end = source.index('echo "=== Backend full ==="', start)
    source = source[:start] + source[end:]
    replace(
        'backend -m pytest tests/ -q --tb=short | tee "$OUT/backend.log"',
        '''backend -m pytest tests/ --collect-only -q -p no:cacheprovider > "$OUT/backend-collect.log"
backend -m pytest tests/ -q --tb=short --durations=40 --durations-min=0.1 -p no:cacheprovider \\
  --junitxml="$OUT/backend.xml" | tee "$OUT/backend.log"''',
    )
    replace(
        'backend -m pytest eval/tests/ -q --tb=short -p no:cacheprovider | tee "$OUT/eval.log"',
        '''backend -m pytest eval/tests/ --collect-only -q -p no:cacheprovider > "$OUT/eval-collect.log"
backend -m pytest eval/tests/ -q --tb=short -p no:cacheprovider --junitxml="$OUT/eval.xml" | tee "$OUT/eval.log"''',
    )
    replace(
        'env -i PATH="$PATH" HOME="$HOME" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$MINIMAL_PYTHON" -m pytest src/simulator/tests/ -q --tb=short -p no:cacheprovider | tee "$OUT/simulator.log"',
        '''"$MINIMAL_PYTHON" -m pytest src/simulator/tests/ --collect-only -q -p no:cacheprovider > "$OUT/simulator-collect.log"
env -i PATH="$PATH" HOME="$HOME" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  "$MINIMAL_PYTHON" -m pytest src/simulator/tests/ -q --tb=short -p no:cacheprovider \
  --junitxml="$OUT/simulator.xml" | tee "$OUT/simulator.log"''',
    )
    replace(
        '  npm test | tee "$OUT/frontend-test.log"',
        '  node_modules/.bin/vitest list --json "$OUT/frontend-collect.json"\n'
        '  npm test -- --reporter=default --reporter=json --outputFile.json="$OUT/frontend.json" | tee "$OUT/frontend-test.log"',
    )
    return source.replace("--reference G7.5-v2", "--reference G7.5B")


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--derive-review-tree":
        source, target = map(Path, sys.argv[2:])
        make_review_tree(source, target)
        return 0

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, required=True, help="Pinned Python 3.12 backend venv executable")
    parser.add_argument("--simulator", type=Path, required=True, help="Pinned minimal simulator venv executable")
    parser.add_argument("--baseline-verifier", type=Path, default=Path("../ChargePilot-G7.5-v2-verify.sh"))
    parser.add_argument(
        "--preflight-only", action="store_true", help="Check full candidate and prepare review workspaces"
    )
    args = parser.parse_args()
    baseline = args.baseline_verifier.read_bytes()
    if hashlib.sha256(baseline).hexdigest() != V2_SHA256:
        parser.error("Baseline verifier differs from the reviewed v2 file")
    driver_text = derive_driver(baseline.decode())
    out = Path(tempfile.mkdtemp(prefix="chargepilot-g75b-verify."))
    driver = out / "run.sh"
    driver.write_text(driver_text, encoding="utf-8")
    protected = driver_text.split("<<'PROTECTED'\n", 1)[1].split("\nPROTECTED\n", 1)[0]
    if len(protected.splitlines()) != 231:
        raise ValueError("Expected the 231 protected baseline paths")
    (out / "protected.sha256").write_text(protected + "\n", encoding="utf-8")
    print(f"Verification output: {out}", flush=True)
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    env.update(
        G75B_OUT=str(out),
        G75B_ENTRY=str(Path(__file__).resolve()),
        PYTHON_BIN=str(args.backend.absolute()),
        MINIMAL_PYTHON=str(args.simulator.absolute()),
        GIT_OPTIONAL_LOCKS="0",
        NPM_CONFIG_CACHE=str(out / "npm-cache"),
        NPM_CONFIG_USERCONFIG="/dev/null",
        NEXT_TELEMETRY_DISABLED="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_CACHE_DIR="1",
    )
    start = datetime.now(UTC)
    result = subprocess.run(
        ["bash", str(driver), "--preflight-only" if args.preflight_only else "full"],
        env=env,
        check=False,
    )
    (out / "run-status.json").write_text(
        json.dumps(
            {
                "started_at": start.isoformat(),
                "finished_at": datetime.now(UTC).isoformat(),
                "mode": "preflight" if args.preflight_only else "full",
                "exit_status": result.returncode,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
