import os
import subprocess
import sys
from pathlib import Path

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
        [sys.executable, "eval/run_agent_eval.py", "--offline", "--out", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": ""},
    )
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "summary.json").is_file()
    assert "extract" in proc.stdout


def test_agent_eval_offline_rejects_bad_labels(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text(
        '{"id": "x", "category": "extract", "now": "2026-11-16T19:00:00+07:00", "utterance": "u", '
        '"expected_action": "propose_plan", "expected": null}',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "eval/run_agent_eval.py", "--offline", "--dataset", str(bad)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 1
    assert "expected" in proc.stderr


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
        [sys.executable, "eval/run_agent_eval.py", "--out", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "LLM_PROVIDER": "mock", "AGENT_DEMO_SERVICES": "true"},
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    assert (tmp_path / "summary.json").is_file()
    assert (tmp_path / "report.md").is_file()


def test_run_eval_offline_executes_pipeline_without_modifying_tracked_report(tmp_path):
    """F02 / I10: `eval/run_eval.py --out <tmp>` runs the real offline pipeline and leaves eval/results/report.md untouched."""
    tracked_report = ROOT / "eval" / "results" / "report.md"
    before_bytes = tracked_report.read_bytes() if tracked_report.exists() else None
    out_file = tmp_path / "eval-report.md"

    proc = subprocess.run(
        [sys.executable, "eval/run_eval.py", "--out", str(out_file)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": "", "LANGCHAIN_TRACING_V2": "false"},
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    assert out_file.is_file()
    report_text = out_file.read_text(encoding="utf-8")
    assert "# Evaluation Report" in report_text
    assert "OFFLINE STUB" in report_text
    assert "## 3. Metrics" in report_text
    assert "Pass rate" in report_text
    assert "## 5. Feedback từng case" in report_text
    if before_bytes is not None:
        assert tracked_report.read_bytes() == before_bytes
