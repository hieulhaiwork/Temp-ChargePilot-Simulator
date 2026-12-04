"""Focused regression tests for scripts/check_docs.py (guidebook + F06 product checker)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_docs.py"
_SPEC = importlib.util.spec_from_file_location("check_docs_module", _SCRIPT)
assert _SPEC and _SPEC.loader
check_docs = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = check_docs
_SPEC.loader.exec_module(check_docs)


def _write(base: Path, rel: str, content: str) -> Path:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_clean_product_fixture(tmp_path: Path) -> tuple[list[str], list[str]]:
    _write(tmp_path, "src/app.py", "# runtime\n")
    _write(tmp_path, "config/station.yaml", "id: s9\n")
    _write(
        tmp_path,
        "docs/Hướng dẫn.md",
        "# Tổng quan\n\n## Chi tiết\n\n## Chi tiết\n\n<a id='custom-anchor'></a>\n",
    )
    _write(
        tmp_path,
        "README.md",
        "\n".join(
            [
                "# Project",
                "",
                "See [guide](docs/H%C6%B0%E1%BB%9Bng%20d%E1%BA%ABn.md#chi-ti%E1%BA%BFt), "
                "[dup](docs/H%C6%B0%E1%BB%9Bng%20d%E1%BA%ABn.md#chi-ti%E1%BA%BFt-1), "
                "[html](docs/H%C6%B0%E1%BB%9Bng%20d%E1%BA%ABn.md#custom-anchor), "
                "[local](#project), and [external](https://example.invalid/missing).",
                "",
                "Valid repo paths: `src/app.py` and `config/station.yaml` and glob `config/*.yaml`.",
                "",
                "Inline code link `[not a link](missing.md)` must be ignored.",
                "",
                "```markdown",
                "[fenced example](does/not/exist.md#nope)",
                "`src/does/not/exist.py`",
                "```",
                "",
                "~~~text",
                "[tilde fenced](also/missing.md)",
                "~~~",
            ]
        )
        + "\n",
    )
    return ["README.md", "docs/Hướng dẫn.md"], ["src/app.py", "config/station.yaml"]


def test_product_docs_clean_fixture_passes(tmp_path: Path) -> None:
    docs, paths = _make_clean_product_fixture(tmp_path)
    res = check_docs.check_product_docs(tmp_path, required_docs=docs, required_paths=paths, repo_path_docs=docs)
    assert res.errors == []
    assert res.files_checked == 2
    assert res.links_checked == 3
    assert res.anchors_checked == 4
    assert res.repo_paths_checked == 2


def test_product_docs_detects_missing_doc_and_required_path(tmp_path: Path) -> None:
    docs, paths = _make_clean_product_fixture(tmp_path)
    res = check_docs.check_product_docs(
        tmp_path,
        required_docs=[*docs, "docs/MISSING.md"],
        required_paths=[*paths, "config/missing.yaml"],
        repo_path_docs=docs,
    )
    assert any("DOC missing: docs/MISSING.md" in e for e in res.errors)
    assert any("PATH missing: config/missing.yaml" in e for e in res.errors)


def test_product_docs_detects_broken_link_anchor_and_repo_path(tmp_path: Path) -> None:
    docs, paths = _make_clean_product_fixture(tmp_path)
    _write(
        tmp_path,
        "README.md",
        "\n".join(
            [
                "# Project",
                "[broken file](docs/missing.md)",
                "[broken anchor](docs/H%C6%B0%E1%BB%9Bng%20d%E1%BA%ABn.md#kh%C3%B4ng-t%E1%BB%93n-t%E1%BA%A1i)",
                "[broken local](#missing-local)",
                "Stale path `src/forecast/train.py` and `requirements-runtime.txt`.",
            ]
        )
        + "\n",
    )
    res = check_docs.check_product_docs(tmp_path, required_docs=docs, required_paths=paths, repo_path_docs=docs)
    assert any("LINK broken [README.md:2] -> docs/missing.md" in e for e in res.errors)
    assert any("ANCHOR broken [README.md:3]" in e for e in res.errors)
    assert any("ANCHOR broken [README.md:4]" in e for e in res.errors)
    assert any("REPOPATH missing [README.md:5] -> `src/forecast/train.py`" in e for e in res.errors)
    assert any("REPOPATH missing [README.md:5] -> `requirements-runtime.txt`" in e for e in res.errors)


def test_guidebook_checks_preserved_for_links_models_and_template_paths(tmp_path: Path) -> None:
    for rel in check_docs.TEMPLATE_PATHS:
        _write(tmp_path, rel, "ok\n")
    _write(
        tmp_path,
        "docs/guide/ok.md",
        "# OK\nLegacy gpt-3.5-turbo is retired.\n[self](ok.md)\n",
    )
    assert check_docs.check_guidebook(tmp_path).errors == []

    _write(
        tmp_path,
        "docs/guide/bad.md",
        "# Bad\nUse gpt-3.5-turbo here.\n[broken](missing.md)\n",
    )
    (tmp_path / "Makefile").unlink()
    bad = check_docs.check_guidebook(tmp_path)
    assert any("LINK broken [docs/guide/bad.md] -> missing.md" in e for e in bad.errors)
    assert any("MODEL deprecated [docs/guide/bad.md]: gpt-3.5-turbo" in e for e in bad.errors)
    assert any("PATH template thiếu: Makefile" in e for e in bad.errors)


def test_product_docs_allows_documented_generated_output_without_hiding_stale_paths(tmp_path: Path) -> None:
    docs, paths = _make_clean_product_fixture(tmp_path)
    _write(
        tmp_path,
        "README.md",
        "# Project\n\nGenerated output `eval/results/report.md` may be absent in clean checkouts.\n",
    )
    ok = check_docs.check_product_docs(tmp_path, required_docs=docs, required_paths=paths, repo_path_docs=docs)
    assert ok.errors == []

    _write(
        tmp_path,
        "README.md",
        "# Project\n\nGenerated `eval/results/report.md` ok, but retired `src/forecast/train.py` must still fail.\n",
    )
    bad = check_docs.check_product_docs(tmp_path, required_docs=docs, required_paths=paths, repo_path_docs=docs)
    assert any("REPOPATH missing [README.md:3] -> `src/forecast/train.py`" in e for e in bad.errors)


def test_retired_persona_path_allowed_only_in_historical_adr(tmp_path: Path) -> None:
    archive = "docs/adr/ADR-022-sqlite-local-persona.md"
    reference = "Historical source: `config/demo_personas.yaml`."
    for doc in (archive, "README.md"):
        _write(tmp_path, doc, reference)
    result = check_docs.check_product_docs(
        tmp_path,
        required_docs=[archive, "README.md"],
        required_paths=[],
        repo_path_docs=[archive, "README.md"],
    )
    assert result.errors == ["REPOPATH missing [README.md:1] -> `config/demo_personas.yaml`"]


def test_evidence_index_distinguishes_local_only_and_checks_missing_duplicate_rows(tmp_path: Path) -> None:
    index = tmp_path / "FILE_INDEX.md"
    index.write_text(
        "| [one.md](one.md) | Report |\n"
        "| [one.md](one.md) | Duplicate |\n"
        "| [absent.json](absent.json) | Not tracked |\n"
        "| `local-only.txt` | Historical local-only |\n",
        encoding="utf-8",
    )
    covered, errors = check_docs.check_index_coverage(index, {"one.md", "two.json"})
    assert covered == 1
    assert errors == [
        "INDEX missing row [FILE_INDEX.md] -> two.json",
        "INDEX unexpected row [FILE_INDEX.md] -> absent.json",
        "INDEX duplicate row [FILE_INDEX.md] -> one.md",
    ]


def test_index_inventory_ignores_local_bundle_and_includes_new_evidence(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _write(tmp_path, ".gitignore", "/eval/evidence/*-ai4-*/\n")
    _write(tmp_path, "eval/evidence/FILE_INDEX.md", "# Index")
    _write(tmp_path, "eval/evidence/new/report.md", "# Report")
    _write(tmp_path, "eval/evidence/2026-11-24-ai4-p0/README.md", "# Local")
    expected = check_docs.indexed_source_files(tmp_path, "eval/evidence/FILE_INDEX.md")
    assert expected == {"new/report.md"}


@pytest.mark.parametrize("present", [False, True])
def test_mirror_optional_rows_cover_both_mirror_and_original_git_inventory(tmp_path: Path, present: bool) -> None:
    index = tmp_path / "FILE_INDEX.md"
    path = "2026-11-24-ai4-p0/README.md"
    index.write_text(
        f"| [report.md](report.md) | Report |\n{check_docs.MIRROR_OPTIONAL_EVIDENCE_HEADING}\n"
        f"| `{path}` | Historical report |\n",
        encoding="utf-8",
    )
    expected = {"report.md", path} if present else {"report.md"}
    assert check_docs.check_index_coverage(index, expected) == (len(expected), [])


def test_mirror_optional_does_not_hide_duplicates_missing_or_invalid_paths(tmp_path: Path) -> None:
    index = tmp_path / "FILE_INDEX.md"
    path = "2026-11-24-ai4-p0/README.md"
    index.write_text(
        f"| [{path}]({path}) | Report |\n{check_docs.MIRROR_OPTIONAL_EVIDENCE_HEADING}\n"
        f"| `{path}` | Duplicate |\n"
        "| `2026-11-24-ai4-p0/../other.md` | Invalid |\n"
        "| `new-file.md` | Outside appendix scope |\n",
        encoding="utf-8",
    )
    covered, errors = check_docs.check_index_coverage(index, {path, "new-file.md", "2026-11-24-ai4-p0/other.py"})
    assert covered == 1
    assert errors == [
        "INDEX invalid mirror-optional row [FILE_INDEX.md] -> 2026-11-24-ai4-p0/../other.md",
        "INDEX invalid mirror-optional row [FILE_INDEX.md] -> new-file.md",
        "INDEX missing row [FILE_INDEX.md] -> 2026-11-24-ai4-p0/other.py",
        "INDEX missing row [FILE_INDEX.md] -> new-file.md",
        f"INDEX duplicate row [FILE_INDEX.md] -> {path}",
    ]


def test_tracked_ignored_evidence_still_requires_index_row(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _write(tmp_path, ".gitignore", "/eval/evidence/*-ai4-*/\n")
    _write(tmp_path, "eval/evidence/FILE_INDEX.md", "# Index")
    path = "2026-11-24-ai4-p0/README.md"
    _write(tmp_path, f"eval/evidence/{path}", "# Synthetic historical fixture")
    # This is a disposable fixture repository, not the product index.
    subprocess.run(["git", "-C", str(tmp_path), "add", "-f", f"eval/evidence/{path}"], check=True)
    expected = check_docs.indexed_source_files(tmp_path, "eval/evidence/FILE_INDEX.md")
    assert expected == {path}
    index = tmp_path / "eval/evidence/FILE_INDEX.md"
    assert check_docs.check_index_coverage(index, expected)[1] == [f"INDEX missing row [FILE_INDEX.md] -> {path}"]
    index.write_text(
        f"{check_docs.MIRROR_OPTIONAL_EVIDENCE_HEADING}\n| `{path}` | Historical report |\n", encoding="utf-8"
    )
    assert check_docs.check_index_coverage(index, expected) == (1, [])
