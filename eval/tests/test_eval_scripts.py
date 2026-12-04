import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval import run_eval
from src.config import get_settings

ROOT = Path(__file__).resolve().parents[2]


def test_judge_script_imports_from_repo_root():
    # Chạy đúng như docstring hướng dẫn: `python eval/judge.py` từ repo root.
    proc = subprocess.run([sys.executable, "eval/judge.py"], cwd=ROOT, capture_output=True, text=True)
    assert "ModuleNotFoundError" not in proc.stderr
    assert proc.returncode == 2  # thiếu argument -> in Usage


def test_benchmark_script_runs_from_repo_root():
    # `python eval/run_benchmark.py --help` phải import được src/ khi chạy từ repo root.
    proc = subprocess.run(
        [sys.executable, "eval/run_benchmark.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert "ModuleNotFoundError" not in proc.stderr
    assert proc.returncode == 0
    assert "--strategies" in proc.stdout


def test_agent_eval_offline_validates_dataset_without_llm(tmp_path):
    """PRD §8: bộ câu có nhãn phải hợp lệ; chế độ offline không gọi LLM và không ghi file được track."""
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py", "--legacy-fixture", "--offline", "--out", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": ""},
    )
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["cases"] == 55 and summary["problems"] == []
    assert summary["vehicle_catalog"] == "test-only/demo-60.v1.yaml"
    assert "extract" in proc.stdout


def test_agent_eval_offline_rejects_bad_labels(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text(
        '{"id": "x", "category": "extract", "now": "2026-11-16T19:00:00+07:00", "utterance": "u", '
        '"expected_action": "propose_plan", "expected": null}',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py", "--legacy-fixture", "--offline", "--dataset", str(bad)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 1
    assert "cần nhãn `expected`" in proc.stderr


def test_agent_eval_product_catalog_rejects_historical_fixture_references():
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py", "--offline"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 1
    assert "55 câu hợp lệ" in proc.stdout
    assert "81 lỗi" in proc.stderr
    assert "selected_vehicle 'DEMO-60'" in proc.stderr
    assert "expected.vehicle_model 'DEMO-60'" in proc.stderr


def test_agent_eval_online_reports_missing_task():
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "LLM_PROVIDER": "openai", "OPENAI_API_KEY": ""},
    )
    assert proc.returncode == 2
    assert "T4.2" in proc.stderr


def test_agent_eval_online_passes_thresholds_with_mock_llm(tmp_path):
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py", "--legacy-fixture", "--out", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "LLM_PROVIDER": "openai", "OPENAI_API_KEY": ""},
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["provider"] == "mock"
    assert summary["vehicle_catalog"] == "test-only/demo-60.v1.yaml"
    assert summary["passed"] is True and summary["cases"] == len(summary["records"]) == 55
    assert (tmp_path / "report.md").is_file()


@pytest.mark.parametrize("mode", ["offline", "mock"])
def test_agent_eval_canonical_version_keeps_all_cases_and_labels(tmp_path, mode):
    args = [sys.executable, "eval/run_agent_eval.py", "--canonical-fixture", "--out", str(tmp_path)]
    if mode == "offline":
        args.append("--offline")
    proc = subprocess.run(
        args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "LLM_PROVIDER": "openai", "OPENAI_API_KEY": "", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["cases"] == 55
    assert summary["vehicle_catalog"] == "seed-fixture/vehicle_models.v1.yaml"
    if mode == "mock":
        assert summary["passed"] is True and summary["provider"] == "mock"

    source = ROOT / "eval" / "datasets"
    old = (source / "charging_requests.jsonl").read_text(encoding="utf-8").splitlines()
    new = (source / "charging_requests.vehicle-catalog-v1.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(old) == len(new) == 55
    for before, after in zip(old, new, strict=True):
        expected = json.loads(before)
        expected["selected_vehicle"] = "VINFAST_VF8_P001"
        if expected.get("expected"):
            expected["expected"]["vehicle_model"] = "VINFAST_VF8_P001"
        expected["utterance"] = expected["utterance"].replace("DEMO-60", "VINFAST_VF8_P001")
        assert json.loads(after) == expected


def test_run_eval_offline_smoke_passes_and_preserves_default_report(tmp_path):
    """R1 / R2: `--smoke --out <tmp>` runs the real offline pipeline, validates report, and protects default report."""
    default_report = run_eval.REPORT_PATH
    before = run_eval.snapshot_default_report(default_report)
    out_file = tmp_path / "eval-report.md"

    proc = subprocess.run(
        [sys.executable, "eval/run_eval.py", "--smoke", "--out", str(out_file)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": "", "LANGCHAIN_TRACING_V2": "false"},
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    summary = run_eval.validate_report(out_file, expected_cases=10, require_offline=True)
    assert summary["total"] == 10
    assert summary["errors"] == 0
    run_eval.verify_default_report_unchanged(default_report, before)


async def test_run_eval_smoke_fails_on_injected_execution_exceptions(tmp_path, monkeypatch):
    """R1 negative regression: injected execution errors in every case cannot pass smoke."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    get_settings.cache_clear()

    async def boom(graph, case):
        raise RuntimeError(f"injected failure for {case['id']}")

    monkeypatch.setattr(run_eval, "run_case", boom)
    out_file = tmp_path / "failed-report.md"
    default_absent = tmp_path / "default-report.md"

    try:
        rc = await run_eval.run_smoke(
            run_eval.DATASET_DEFAULT,
            threshold=0.8,
            strict=False,
            out=out_file,
            default_report=default_absent,
        )
    finally:
        get_settings.cache_clear()

    assert rc == 2
    assert out_file.is_file()
    assert not default_absent.exists()
    with pytest.raises(ValueError, match="execution errors"):
        run_eval.validate_report(out_file, expected_cases=10, require_offline=True)


def test_run_eval_smoke_fails_on_empty_dataset_and_malformed_reports(tmp_path):
    """R1: empty dataset, missing report, or malformed/exception reports must fail validation."""
    empty_ds = tmp_path / "empty.jsonl"
    empty_ds.write_text("\n   \n", encoding="utf-8")
    out_file = tmp_path / "out.md"

    proc = subprocess.run(
        [sys.executable, "eval/run_eval.py", "--smoke", "--dataset", str(empty_ds), "--out", str(out_file)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": "", "LANGCHAIN_TRACING_V2": "false"},
    )
    assert proc.returncode == 2
    assert "empty" in proc.stderr.lower()
    assert not out_file.exists()

    with pytest.raises(ValueError, match="missing"):
        run_eval.validate_report(tmp_path / "does-not-exist.md")

    malformed = tmp_path / "malformed.md"
    malformed.write_text("# Evaluation Report\nOFFLINE STUB\n## 3. Metrics\nPass rate\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed"):
        run_eval.validate_report(malformed, require_offline=True)

    # Report claiming 0 errors in table but containing EXCEPTION in case feedback must still fail.
    fake_clean = tmp_path / "fake_clean.md"
    fake_clean.write_text(
        "\n".join(
            [
                "# Evaluation Report",
                "## 1. Benchmark Spec",
                "- OFFLINE STUB",
                "## 2. Dataset",
                "## 3. Metrics",
                "| Executed cases | >0 | 1 | PASS |",
                "| Execution errors | 0 | 0/1 | PASS |",
                "| Pass rate (toàn bộ) | ≥80% | 0/1 (0%) | FAIL |",
                "## 4. So sánh theo nhóm",
                "## 5. Feedback từng case",
                "- **[FAIL] c1** (on-topic): EXCEPTION: hidden boom",
                "## 6. Before / After",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="execution exception"):
        run_eval.validate_report(fake_clean, expected_cases=1, require_offline=True)


async def test_run_eval_preserves_execution_vs_quality_threshold_distinction(tmp_path, monkeypatch):
    """R1: clean execution below quality threshold exits 0 when non-strict and 1 when --strict (distinct from exit 2)."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    get_settings.cache_clear()

    ds = tmp_path / "stub_quality.jsonl"
    ds.write_text(
        json.dumps(
            {
                "id": "q-01",
                "category": "on-topic",
                "query": "Tính 2 + 3",
                "must": ["impossible-semantic-phrase-not-in-stub"],
                "must_not": [],
                "expect_refusal": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    default_absent = tmp_path / "default.md"
    out_nonstrict = tmp_path / "nonstrict.md"
    out_strict = tmp_path / "strict.md"

    try:
        rc_nonstrict = await run_eval.run_smoke(
            ds, threshold=0.8, strict=False, out=out_nonstrict, default_report=default_absent
        )
        rc_strict = await run_eval.run_smoke(
            ds, threshold=0.8, strict=True, out=out_strict, default_report=default_absent
        )
    finally:
        get_settings.cache_clear()

    assert rc_nonstrict == 0
    assert rc_strict == 1
    summary = run_eval.validate_report(out_nonstrict, expected_cases=1, require_offline=True)
    assert summary == {"total": 1, "passed": 0, "errors": 0}


async def test_run_eval_default_report_guard_protects_present_and_absent_cases(tmp_path, monkeypatch):
    """R2: protect default report both when present (byte-unchanged) and when absent (remains absent)."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    get_settings.cache_clear()

    ds = tmp_path / "one.jsonl"
    ds.write_text(
        json.dumps(
            {
                "id": "g-01",
                "category": "on-topic",
                "query": "Tính 2 + 3",
                "must": ["5"],
                "must_not": [],
                "expect_refusal": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Case 1: default report absent before run -> must remain absent after run.
    absent_default = tmp_path / "absent" / "report.md"
    try:
        rc_absent = await run_eval.run_smoke(
            ds, threshold=0.8, strict=False, out=tmp_path / "out1.md", default_report=absent_default
        )
    finally:
        get_settings.cache_clear()
    assert rc_absent == 0
    assert not absent_default.exists()

    # Verify guard rejects unexpected creation of an initially absent default report.
    absent_default.parent.mkdir(parents=True, exist_ok=True)
    absent_default.write_text("unexpected\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpectedly created"):
        run_eval.verify_default_report_unchanged(absent_default, None)

    # Case 2: default report present before run -> must remain byte-for-byte unchanged.
    present_default = tmp_path / "present" / "report.md"
    present_default.parent.mkdir(parents=True, exist_ok=True)
    sentinel = b"# Existing report\nsentinel-bytes\n"
    present_default.write_bytes(sentinel)
    get_settings.cache_clear()
    try:
        rc_present = await run_eval.run_smoke(
            ds, threshold=0.8, strict=False, out=tmp_path / "out2.md", default_report=present_default
        )
        # Case 3: --smoke must refuse writing directly to the default report path.
        rc_same = await run_eval.run_smoke(
            ds, threshold=0.8, strict=False, out=present_default, default_report=present_default
        )
    finally:
        get_settings.cache_clear()
    assert rc_present == 0
    assert rc_same == 2
    assert present_default.read_bytes() == sentinel

    # Verify guard rejects modification or deletion of an initially present default report.
    present_default.write_bytes(b"tampered\n")
    with pytest.raises(ValueError, match="modified"):
        run_eval.verify_default_report_unchanged(present_default, sentinel)
    present_default.unlink()
    with pytest.raises(ValueError, match="deleted"):
        run_eval.verify_default_report_unchanged(present_default, sentinel)


def test_benchmark_catalog_modes_and_output_guards(tmp_path):
    from eval import run_benchmark
    from src.models.station import PlanningPolicyConfig
    from src.services import catalog

    assert run_benchmark._parse_args([]).catalog == "historical"
    assert run_benchmark._parse_args([]).dc_provider == "synthetic_taper_v1"
    assert run_benchmark.main(["--catalog", "canonical-seed"]) == 2
    assert run_benchmark.main(["--catalog", "canonical-seed", "--out", str(tmp_path)]) == 2
    assert run_benchmark.main(["--out", str(ROOT / "eval" / "evidence")]) == 2
    assert run_benchmark.main(["--g75-station-fixture"]) == 2
    assert (
        run_benchmark.main(["--g75-station-fixture", "--station-profile", "additional_station", "--out", str(tmp_path)])
        == 2
    )
    (tmp_path / "sentinel").write_text("preserve")
    assert run_benchmark.main(["--g75-station-fixture", "--out", str(tmp_path)]) == 2
    assert (tmp_path / "sentinel").read_text() == "preserve"
    config = catalog.load_station_config().model_copy(
        update={
            "planning": PlanningPolicyConfig(
                policy_id="M2b", version="1", parameters={"optimizer_dc": {"horizon_minutes": 30}}
            )
        }
    )
    overridden = run_benchmark._benchmark_config(config, "synthetic_taper_v1")
    assert overridden.planning.policy_id == "M2b" and overridden.planning.version == "1"
    assert overridden.planning.parameters == config.planning.parameters
    assert overridden.planning.dc_charging_model == "synthetic_taper_v1"
    assert run_benchmark._benchmark_config(catalog.load_station_config(), "synthetic_taper_v1").planning is None


@pytest.mark.parametrize(
    ("mode", "provider"),
    [
        ("historical", "synthetic_taper_v1"),
        ("historical", "vinfast_profiles_v0_1"),
        ("canonical-seed", "vinfast_profiles_v0_1"),
    ],
)
def test_benchmark_cli_records_actual_catalog_and_provider(tmp_path, monkeypatch, mode, provider):
    from eval import run_benchmark
    from src.services import catalog

    original = catalog.load_scenario

    def short(*args, **kwargs):
        return original(*args, **kwargs).model_copy(update={"duration_hours": 2, "n_vehicles": 3, "incidents": []})

    monkeypatch.setattr(catalog, "load_scenario", short)
    assert (
        run_benchmark.main(
            [
                "--catalog",
                mode,
                "--dc-provider",
                provider,
                "--scenarios",
                "hybrid_evening",
                "--strategies",
                "B0",
                "--seeds",
                "42",
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    report = json.loads((tmp_path / "benchmark.json").read_text())
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    run = report["runs"][0]
    identity = run["experiment"]["vehicle_catalog"]
    assert manifest["catalog_mode"] == mode and identity["source"] == mode
    assert run["experiment"]["dc_charging_model"]["name"] == provider
    assert run["inputs"]["physical_workload_sha256"] and "catalog_run_id" not in run["inputs"]
    assert (all(v["model_revision_id"] for v in identity["revisions"])) == (mode == "canonical-seed")
