#!/usr/bin/env python3
"""Doc-code sync checker for ChargePilot (guidebook + stricter product docs F06).

Usage:
  python3 scripts/check_docs.py            # default: guidebook checks (current CI gate)
  python3 scripts/check_docs.py --product  # stricter F06 product documentation checks
  python3 scripts/check_docs.py --all      # both guidebook and product checks

Exit 0 = PASS, exit 1 = validation failure.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
GUIDE_DOCS_REL = Path("docs/guide")

DEPRECATED_MODELS = [
    "gpt-3.5-turbo",  # retired — thay bằng gpt-4o-mini/gpt-4.1
    "text-davinci-003",
]

# Paths in the template referenced by docs/guide/ (must exist on disk).
TEMPLATE_PATHS = [
    "src/llm_chat/guardrails.py",
    "src/llm_chat/nodes/human_review_node.py",
    "eval/run_eval.py",
    "pytest.ini",
    "Makefile",
    "requirements.txt",
    "Dockerfile",
    "docker-compose.yml",
    ".env.example",
    "ruff.toml",
    "src/main.py",
    "src/config.py",
    "src/llm_chat/graph.py",
    "src/llm_chat/state.py",
]

# Mandatory product documentation allowlist (G6-C.1 Manifest F06 / G6-C.3 canonical docs).
PRODUCT_REQUIRED_DOCS = [
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "PROJECT_CONTEXT.md",
    "README.md",
    "ARCHITECTURE.md",
    "docs/README.md",
    "docs/DEVELOPMENT_HISTORY.md",
    "docs/DELIVERABLES.md",
    "docs/architecture_diagram.md",
    "docs/PRD.md",
    "docs/FEATURE_REGISTRY.md",
    "docs/business-overview.md",
    "config/README.md",
    "frontend/README.md",
    "frontend/AGENTS.md",
    "eval/README.md",
    "eval/evidence/README.md",
    "eval/evidence/FILE_INDEX.md",
    "docs/handoff/HANDOFF.md",
    "docs/handoff/README.md",
    "docs/handoff/CURRENT_REPORT.md",
    "docs/handoff/G7_RELEASE_PLAN.md",
    "docs/adr/README.md",
    "docs/adr/ADR-021-interactive-showcase-runtime.md",
    "docs/adr/ADR-022-sqlite-local-persona.md",
    "docs/adr/ADR-023-postgresql-data-foundation.md",
    "docs/guide/deliverables/checklist.md",
    "docs/guide/templates/README_boilerplate.md",
    "src/simulator/README.md",
    "src/simulator/AGENTS.md",
]

# Documented generated outputs that are intentionally Git-ignored and absent in clean checkouts
# (e.g., referenced by the untouched organizer checklist and eval/README.md).
DOCUMENTED_GENERATED_PATHS = {
    "eval/results/report.md",
}

# ADR-022 records the persona YAML used by the accepted G6-A implementation.
# Its source is retained in Git at 2dff9d322cb8e3ab90a0b60d9828a398c5f4a9f2.
HISTORICAL_REPO_PATHS = {
    ("docs/adr/ADR-022-sqlite-local-persona.md", "config/demo_personas.yaml"),
}

PRODUCT_REPO_PATH_DOCS = PRODUCT_REQUIRED_DOCS.copy()

# Mandatory repository paths referenced by Showcase setup, catalog, contract, and runtime evidence.
PRODUCT_REQUIRED_PATHS = [
    "scripts/dependencies.py",
    "scripts/setup.sh",
    "scripts/ci_postgres.sh",
    "scripts/measure_showcase.py",
    "scripts/verify_g75b.py",
    "scripts/verify_g75b.sh",
    "docs/history-manifest.json",
    "tests/fixtures/stations/g0-station-snapshots.json",
    "scripts/smoke_docker_checkpoint.py",
    "scripts/seed_catalog.py",
    "scripts/seed_demo_accounts.py",
    "Makefile",
    "requirements.txt",
    ".env.example",
    "frontend/.env.example",
    "config/stations/hybrid_9port.yaml",
    "config/scenarios/hybrid_9port/interactive/typical_day.yaml",
    "config/scenarios/hybrid_9port/battle/hybrid_evening.yaml",
    "config/scenarios/hybrid_9port/battle/hybrid_power_drop.yaml",
    "config/seeds/vehicle_models.v1.yaml",
    "config/seeds/tariffs.v1.yaml",
    "config/vehicles.yaml",
    "config/tariff.yaml",
    "alembic.ini",
    "migrations",
    "frontend/openapi.json",
    "frontend/src/lib/api/schema.d.ts",
    "eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json",
    "eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json",
    "src/simulator/viewer/chargepilot-replay.html",
]

# Recognized repo-relative prefixes and exact root filenames when validating inline backticked paths.
_REPO_PATH_PREFIXES = (
    "src/",
    "config/",
    "frontend/",
    "eval/",
    "scripts/",
    "migrations/",
    "prompts/",
    "tests/",
    "docs/",
    ".github/",
    "presentation/",
)
_EXACT_ROOT_FILENAMES = {
    "requirements.txt",
    "requirements-runtime.txt",
    "alembic.ini",
    "Dockerfile",
    "docker-compose.yml",
    "Makefile",
    "render.yaml",
    "render.test.yaml",
    "pytest.ini",
    "ruff.toml",
    ".env.example",
    ".dockerignore",
}
_PATH_SKIP_CHARS = (" ", "*", "<", ">", "{", "}", "$", ":", "|", "…", "...", "?", "=", "(", ")", "[", "]")

# External/non-filesystem URI schemes skipped in offline checks.
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "hook://", "tel:", "data:")

# Guidebook link regex (preserved for compatibility with guidebook checks).
_GUIDE_LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
_FENCE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)

# Product link and inline code regexes.
_MD_LINK_RE = re.compile(r"\]\(([^)\n]+)\)")
_INLINE_CODE_RE = re.compile(r"(`+)([^`]*?)\1")
_ATX_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_HTML_ANCHOR_RE = re.compile(r"""<a\s+[^>]*?(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_MD_INLINE_LINK_TEXT_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_INDEX_ROW_RE = re.compile(r"^\|\s*\[[^\]]+\]\(([^)]+)\)\s*\|")
_MIRROR_OPTIONAL_ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|")
MIRROR_OPTIONAL_EVIDENCE_HEADING = "## Phụ lục — Evidence AI-4 có thể vắng mặt trong mirror"
_AI4_EVIDENCE_PATH_RE = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}-ai4-[a-z0-9-]+/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+")
FILE_INDEXES = ("docs/handoff/README.md", "eval/evidence/FILE_INDEX.md")


@dataclass
class CheckResult:
    files_checked: int = 0
    links_checked: int = 0
    anchors_checked: int = 0
    repo_paths_checked: int = 0
    errors: list[str] = field(default_factory=list)


def prose_only(text: str) -> str:
    """Strip fenced code blocks for guidebook link checks."""
    return _FENCE_BLOCK_RE.sub("", text)


def _iter_prose_lines(text: str) -> list[tuple[int, str]]:
    """Return (1-based line_number, line_text) outside ``` or ~~~ fenced code blocks."""
    out: list[tuple[int, str]] = []
    fence_char: str | None = None
    fence_len = 0
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if fence_char is None:
            m = re.match(r"^(`{3,}|~{3,})", stripped)
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                continue
            out.append((idx, line))
        else:
            if re.match(rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$", stripped):
                fence_char = None
                fence_len = 0
    return out


def _strip_inline_code(line: str) -> str:
    """Mask inline code spans so code examples like ``foo[bar](baz)`` are not parsed as links."""
    return _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)


def _gfm_slug(heading_text: str) -> str:
    """Compute a GitHub Flavored Markdown heading anchor slug (Unicode-preserving)."""
    text = _MD_INLINE_LINK_TEXT_RE.sub(r"\1", heading_text)
    text = text.replace("`", "")
    text = re.sub(r"<[^>]+>", "", text)
    text = text.strip().lower()
    # Keep Unicode word chars, spaces, and hyphens; drop punctuation (GFM algorithm).
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r" ", "-", text)
    return text


def extract_markdown_anchors(md_path: Path) -> set[str]:
    """Extract all valid heading slugs and explicit HTML anchors from a Markdown file."""
    text = md_path.read_text(encoding="utf-8")
    anchors: set[str] = set()
    counts: Counter[str] = Counter()
    for _, line in _iter_prose_lines(text):
        for m in _HTML_ANCHOR_RE.finditer(line):
            anchors.add(m.group(1))
            anchors.add(m.group(1).lower())
        hm = _ATX_HEADING_RE.match(line)
        if hm:
            base = _gfm_slug(hm.group(1))
            if not base:
                continue
            if counts[base] == 0:
                anchors.add(base)
            else:
                anchors.add(f"{base}-{counts[base]}")
            counts[base] += 1
    return anchors


def _parse_link_destination(raw_dest: str) -> str:
    """Extract destination URL/path from markdown link target, stripping optional title and <>."""
    dest = raw_dest.strip()
    if dest.startswith("<"):
        end = dest.find(">")
        if end != -1:
            return dest[1:end].strip()
    parts = re.split(r"\s+(?=[\"'(])", dest, maxsplit=1)
    return parts[0].strip()


def _extract_declared_repo_path(code_token: str) -> str | None:
    """Return a concrete repo-relative path candidate from an inline code span, or None."""
    raw = code_token.strip()
    if not raw or raw.startswith(_EXTERNAL_SCHEMES):
        return None
    # Allow pytest nodeids (`tests/foo.py::test_bar`) and line/anchor suffixes (`docs/PRD.md#section`).
    tok = raw.split("::", 1)[0].split("#", 1)[0].strip()
    if not tok or any(ch in tok for ch in _PATH_SKIP_CHARS):
        return None
    if tok in _EXACT_ROOT_FILENAMES:
        return tok
    if tok.startswith(_REPO_PATH_PREFIXES) and len(tok.rstrip("/").split("/")) >= 2:
        return tok.rstrip("/")
    return None


def check_guidebook(root: Path = ROOT) -> CheckResult:
    """Preserve existing WP0.4 guidebook checks (links, deprecated models, template paths)."""
    res = CheckResult()
    docs_dir = root / GUIDE_DOCS_REL
    md_files = sorted(docs_dir.rglob("*.md")) if docs_dir.is_dir() else []
    res.files_checked = len(md_files)

    # 1. LINK check
    for md in md_files:
        for m in _GUIDE_LINK_RE.finditer(prose_only(md.read_text(encoding="utf-8"))):
            href = m.group(1)
            if href.startswith(_EXTERNAL_SCHEMES):
                continue
            target = (md.parent / unquote(href)).resolve()
            res.links_checked += 1
            if not target.exists():
                res.errors.append(f"LINK broken [{md.relative_to(root).as_posix()}] -> {href}")

    # 2. MODEL check
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        for model in DEPRECATED_MODELS:
            for m in re.finditer(re.escape(model), text):
                start = max(0, m.start() - 80)
                ctx_l = text[start : m.end() + 80].lower()
                if "retire" in ctx_l or "deprecated" in ctx_l or "không dùng" in ctx_l:
                    continue
                res.errors.append(f"MODEL deprecated [{md.relative_to(root).as_posix()}]: {model}")

    # 3. PATH check
    if root.is_dir():
        for rel in TEMPLATE_PATHS:
            if not (root / rel).exists():
                res.errors.append(f"PATH template thiếu: {rel} (guidebook có nhắc tới)")

    return res


def check_product_docs(
    root: Path = ROOT,
    *,
    required_docs: list[str] | None = None,
    required_paths: list[str] | None = None,
    repo_path_docs: list[str] | None = None,
) -> CheckResult:
    """Run stricter F06 product documentation validation.

    Validates:
    1. All mandatory product documentation files exist.
    2. All declared setup, catalog, persona, migration, contract, and frozen baseline paths exist.
    3. Every relative link and local heading fragment (#anchor) in the product doc allowlist
       resolves within the repository (decoding percent-encoding, skipping fenced/inline code
       and external URLs).
    4. Every concrete inline-backticked repo path in active product docs resolves on disk.
    """
    res = CheckResult()
    root_resolved = root.resolve()
    docs_list = list(PRODUCT_REQUIRED_DOCS if required_docs is None else required_docs)
    paths_list = list(PRODUCT_REQUIRED_PATHS if required_paths is None else required_paths)
    repo_path_set = set(PRODUCT_REPO_PATH_DOCS if repo_path_docs is None else repo_path_docs)

    # 1. Mandatory product docs
    existing_docs: list[Path] = []
    for rel in docs_list:
        p = root_resolved / rel
        if not p.is_file():
            res.errors.append(f"DOC missing: {rel}")
        else:
            existing_docs.append(p)

    # 2. Mandatory repo paths
    for rel in paths_list:
        p = root_resolved / rel
        if not p.exists():
            res.errors.append(f"PATH missing: {rel}")

    # 3. Relative links, local heading fragments, and declared inline repo paths
    anchor_cache: dict[Path, set[str]] = {}
    res.files_checked = len(existing_docs)

    for md in existing_docs:
        rel_src = md.relative_to(root_resolved).as_posix()
        check_inline_paths = rel_src in repo_path_set
        text = md.read_text(encoding="utf-8")
        for lineno, raw_line in _iter_prose_lines(text):
            if check_inline_paths:
                for cm in _INLINE_CODE_RE.finditer(raw_line):
                    cand = _extract_declared_repo_path(cm.group(2))
                    if cand is None:
                        continue
                    res.repo_paths_checked += 1
                    if cand in DOCUMENTED_GENERATED_PATHS or (rel_src, cand) in HISTORICAL_REPO_PATHS:
                        continue
                    exists = (root_resolved / cand).exists() or (
                        md.parent != root_resolved and (md.parent / cand).exists()
                    )
                    if not exists:
                        res.errors.append(f"REPOPATH missing [{rel_src}:{lineno}] -> `{cm.group(2).strip()}`")

            line = _strip_inline_code(raw_line)
            for m in _MD_LINK_RE.finditer(line):
                dest = _parse_link_destination(m.group(1))
                if not dest or dest.startswith(_EXTERNAL_SCHEMES):
                    continue
                if "#" in dest:
                    path_part, frag_raw = dest.split("#", 1)
                else:
                    path_part, frag_raw = dest, None

                path_decoded = unquote(path_part)
                frag_decoded = unquote(frag_raw) if frag_raw is not None else None

                if path_decoded == "":
                    target = md
                else:
                    target = (md.parent / path_decoded).resolve()
                    res.links_checked += 1
                    try:
                        target.relative_to(root_resolved)
                    except ValueError:
                        res.errors.append(f"LINK outside-repo [{rel_src}:{lineno}] -> {dest}")
                        continue
                    if not target.exists():
                        res.errors.append(f"LINK broken [{rel_src}:{lineno}] -> {dest}")
                        continue

                if frag_decoded is not None:
                    res.anchors_checked += 1
                    if target.is_file() and target.suffix.lower() == ".md":
                        anchors = anchor_cache.get(target)
                        if anchors is None:
                            anchors = extract_markdown_anchors(target)
                            anchor_cache[target] = anchors
                        if frag_decoded not in anchors and frag_decoded.lower() not in anchors:
                            res.errors.append(f"ANCHOR broken [{rel_src}:{lineno}] -> {dest} (missing #{frag_decoded})")

    return res


def check_index_coverage(index: Path, expected: set[str]) -> tuple[int, list[str]]:
    """Require one row per source file, including explicit mirror-optional evidence when present."""
    if not index.is_file():
        return 0, [f"INDEX missing: {index.name}"]
    linked: Counter[str] = Counter()
    optional: Counter[str] = Counter()
    errors: list[str] = []
    in_optional = False
    for _, line in _iter_prose_lines(index.read_text(encoding="utf-8")):
        if line.startswith("## "):
            in_optional = index.name == "FILE_INDEX.md" and line == MIRROR_OPTIONAL_EVIDENCE_HEADING
        if match := _INDEX_ROW_RE.match(line):
            linked[unquote(match[1])] += 1
        elif in_optional and (match := _MIRROR_OPTIONAL_ROW_RE.match(line)):
            path = match[1]
            if not _AI4_EVIDENCE_PATH_RE.fullmatch(path) or any(part in {".", ".."} for part in path.split("/")):
                errors.append(f"INDEX invalid mirror-optional row [{index.name}] -> {path}")
                continue
            optional[path] += 1

    # Gitignore does not affect already tracked paths. The original repository
    # may track historical AI-4 sources that were omitted from a mirror snapshot.
    # Count their explicitly indexed optional rows when the files are expected.
    present = linked.keys() | (optional.keys() & expected)
    errors += [f"INDEX missing row [{index.name}] -> {path}" for path in sorted(expected - present)]
    errors += [f"INDEX unexpected row [{index.name}] -> {path}" for path in sorted(linked.keys() - expected)]
    errors += [
        f"INDEX duplicate row [{index.name}] -> {path}"
        for path, count in sorted((linked + optional).items())
        if count > 1
    ]
    return len(expected & present), errors


def indexed_source_files(root: Path, index_rel: str) -> set[str]:
    """Include tracked files (even if ignored) and new non-ignored files."""
    index = Path(index_rel)
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            index.parent.as_posix(),
        ],
        check=True,
        capture_output=True,
    )
    return {
        Path(path).relative_to(index.parent).as_posix()
        for path in result.stdout.decode("utf-8").split("\0")
        if path and path != index_rel and (root / path).is_file()
    }


def check_history_manifest(root: Path) -> list[str]:
    """An archive locator never pretends an external file is present in the clone."""
    try:
        manifest = json.loads((root / "docs/history-manifest.json").read_text(encoding="utf-8"))
        if manifest["schema"] != 1 or not re.fullmatch(r"[0-9a-f]{40}", manifest["source_commit"]):
            raise ValueError("invalid schema or source commit")
        entries = manifest["entries"]
        if not entries:
            raise ValueError("empty archive inventory")
        anchors = extract_markdown_anchors(root / "docs/handoff/README.md")
        seen = set()
        for entry in entries:
            name = entry["path"]
            path = Path(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or path.as_posix() != name
                or name in seen
                or entry["origin"] != manifest["source_commit"]
                or entry["disposition"] not in {"relocated", "replaced"}
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
                or type(entry["size"]) is not int
                or entry["size"] < 0
            ):
                raise ValueError(f"invalid archive entry: {name}")
            seen.add(name)
            if f"archive-{path.stem.lower()}" not in anchors:
                raise ValueError(f"missing archive index row: {name}")
            if entry["disposition"] == "relocated" and (root / name).exists():
                raise ValueError(f"relocated history still present: {name}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return [f"ARCHIVE manifest invalid: {exc}"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChargePilot doc-code sync checker (guidebook + F06 product scope).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--product",
        action="store_true",
        help="Run stricter F06 product documentation checks only.",
    )
    mode.add_argument(
        "--all",
        action="store_true",
        help="Run both guidebook checks and stricter F06 product documentation checks.",
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root directory.")
    args = parser.parse_args(argv)

    run_guide = not args.product
    run_product = args.product or args.all

    all_errors: list[str] = []

    if run_guide:
        g_res = check_guidebook(args.root)
        print(f"[guidebook] Checked {g_res.files_checked} md files, {g_res.links_checked} internal links.")
        all_errors.extend(g_res.errors)

    if run_product:
        p_res = check_product_docs(args.root)
        print(
            f"[product] Checked {p_res.files_checked} md files, "
            f"{p_res.links_checked} internal links, {p_res.anchors_checked} anchors, "
            f"{p_res.repo_paths_checked} declared repo paths."
        )
        all_errors.extend(p_res.errors)
        all_errors.extend(check_history_manifest(args.root))

        if (args.root / ".git").exists():
            for index_rel in FILE_INDEXES:
                try:
                    expected = indexed_source_files(args.root, index_rel)
                except (OSError, subprocess.CalledProcessError):
                    all_errors.append(f"INDEX inventory failed: {index_rel}")
                    continue
                covered, errors = check_index_coverage(args.root / index_rel, expected)
                print(f"[index] {index_rel}: {covered}/{len(expected)} files.")
                all_errors.extend(errors)
        else:
            print("[index] NOT_RUN: Git metadata is unavailable; link validation still ran.")

    if all_errors:
        print(f"\n❌ {len(all_errors)} lỗi:")
        for e in all_errors:
            print(f"  - {e}")
        return 1

    print("✅ doc-check PASS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
