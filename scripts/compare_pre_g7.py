"""Measure the pre-G7 and current historical benchmark on the same host and pins."""

import argparse
import hashlib
import json
import math
import os
import resource
import subprocess
import sys
import tarfile
from pathlib import Path
from statistics import median
from time import perf_counter

COMMIT = "86d10abad09206983dad6dcd90b9d49ef797a175"
ARCHIVE_SHA256 = "dd5a5118e5a03a65e9c88587fe941c1404dc7146b3c836dc8a7661ab3dcf3285"
COMMON = [
    "--station-profile",
    "hybrid_9port",
    "--scenario-purpose",
    "battle",
    "--scenarios",
    "hybrid_evening,hybrid_power_drop",
    "--strategies",
    "B0,M3a",
    "--seeds",
    "42",
    "--strict-incidents",
]
CURRENT = [
    "--g75-station-fixture",
    "--catalog",
    "historical",
    "--dc-provider",
    "synthetic_taper_v1",
    "--tariff",
    "historical",
]


def verify_archive(path: Path) -> None:
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Pre-G7 source archive differs from pinned mirror commit export")


def pins(root: Path) -> set[str]:
    return {
        line.strip()
        for line in (root / "requirements.txt").read_text().splitlines()
        if line and not line.startswith("#")
    }


def identity(row: dict) -> tuple:
    return row["scenario_id"], row["policy_id"], row["inputs"]["seed"]


def differences(old: dict, current: dict) -> list[str]:
    fields = ("scenario_sha256", "workload_sha256")
    mismatches = [key for key in fields if old["inputs"][key] != current["inputs"][key]]
    fields = (
        "station_config_sha256",
        "tariff_sha256",
        "policy_id",
        "policy_version",
        "dc_charging_model",
        "components",
        "parameters",
        "time_config",
    )
    mismatches.extend(key for key in fields if old["experiment"][key] != current["experiment"][key])
    if {k: v for k, v in old["kpis"].items() if k != "replan_p95_seconds"} != {
        k: v for k, v in current["kpis"].items() if k != "replan_p95_seconds"
    }:
        mismatches.append("non_timing_kpis")
    return mismatches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    verify_archive(args.archive)
    out = args.out.resolve()
    out.mkdir(exist_ok=False)
    baseline = out / "source-86d10ab"
    baseline.mkdir()
    with tarfile.open(args.archive, "r:gz") as archive:
        archive.extractall(baseline, filter="data")
    root = Path(__file__).resolve().parents[1]
    if pins(root) - pins(baseline) != {"psycopg==3.3.9", "psycopg-binary==3.3.9"} or pins(baseline) - pins(root):
        raise ValueError("Shared dependency pins differ")
    # 86d10ab has the older assumed tariff and a test-only DEMO-60 row.
    # Overlay only the accepted current *historical* inputs in the disposable
    # export, leaving every pre-G7 Python source file unchanged.
    overlays = {}
    for name in ("config/vehicles.yaml", "config/tariff.yaml"):
        original = (baseline / name).read_bytes()
        equivalent = (root / name).read_bytes()
        (baseline / name).write_bytes(equivalent)
        overlays[name] = {
            "old_sha256": hashlib.sha256(original).hexdigest(),
            "comparison_sha256": hashlib.sha256(equivalent).hexdigest(),
        }
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    env.update(
        APP_ENV="test",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_TRACING="false",
        LANGSMITH_TRACING_V2="false",
    )
    results = {"old": [], "current": []}
    manifests = {"old": [], "current": []}
    batch_wall = {"old": [], "current": []}
    batch_cpu = {"old": [], "current": []}
    # Same machine, interpreter and environment; alternate order to mitigate warm host bias.
    for i in range(6):
        for mode in ("old", "current") if i % 2 == 0 else ("current", "old"):
            target = baseline if mode == "old" else root
            dest = out / f"{mode}-{i}"
            cmd = [
                sys.executable,
                "eval/run_benchmark.py",
                *COMMON,
                *([] if mode == "old" else CURRENT),
                "--out",
                str(dest),
            ]
            before = perf_counter()
            cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
            subprocess.run(cmd, cwd=target, env=env, check=True, timeout=180)
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            batch_wall[mode].append(perf_counter() - before)
            batch_cpu[mode].append(after.ru_utime + after.ru_stime - cpu.ru_utime - cpu.ru_stime)
            content = (dest / "benchmark.json").read_bytes()
            manifest = json.loads((dest / "manifest.json").read_text())
            assert manifest["benchmark_sha256"] == hashlib.sha256(content).hexdigest()
            rows = json.loads(content)["runs"]
            assert len(rows) == len({identity(row) for row in rows}) == 4
            assert all(v == 0 for row in rows for v in row["violations"].values())
            results[mode].append({identity(row): row for row in rows})
            manifests[mode].append(manifest)
    comparison = []
    for case, exemplar in results["old"][0].items():
        mismatches = set()
        for mode in results.values():
            for sample in mode:
                assert sample.keys() == results["old"][0].keys()
                mismatches.update(differences(exemplar, sample[case]))
        samples = {
            mode: [runs[case]["kpis"]["replan_p95_seconds"] for runs in repeats[1:]]
            for mode, repeats in results.items()
        }
        assert all(math.isfinite(x) and x >= 0 for values in samples.values() for x in values)
        old_median, new_median = median(samples["old"]), median(samples["current"])
        comparison.append(
            {
                "scenario": case[0],
                "policy": case[1],
                "seed": case[2],
                "mismatches": sorted(mismatches),
                "matched_inputs_and_kpis": not mismatches,
                "replan_p95_seconds_per_run": samples,
                "median_old": old_median,
                "median_current": new_median,
                "ratio_current_to_old": new_median / old_median if old_median and not mismatches else None,
                "old_inputs": exemplar["inputs"],
                "current_inputs": results["current"][0][case]["inputs"],
                "old_experiment": exemplar["experiment"],
                "current_experiment": results["current"][0][case]["experiment"],
            }
        )
    status = "MATCHED" if all(row["matched_inputs_and_kpis"] for row in comparison) else "NOT_COMPARABLE"
    summary = {
        "status": status,
        "baseline_commit": COMMIT,
        "baseline_archive_sha256": ARCHIVE_SHA256,
        "repeats_measured_per_case": 5,
        "warmups_per_case": 1,
        "scope": "260 kW historical synthetic offline; not SQLite vs PostgreSQL API latency",
        "libraries": manifests["current"][0]["libraries"],
        "cases": comparison,
        "explicit_input_overlays": overlays,
        "benchmark_batch_wall_seconds": {mode: values[1:] for mode, values in batch_wall.items()},
        "benchmark_batch_cpu_seconds": {mode: values[1:] for mode, values in batch_cpu.items()},
        "timing_scope": "4-case CLI batch, includes imports; per-case replan p95 is reported separately",
        "threshold_review": [
            {"scenario": row["scenario"], "policy": row["policy"], "ratio": row["ratio_current_to_old"]}
            for row in comparison
            if row["ratio_current_to_old"] is not None and row["ratio_current_to_old"] > 1.2
        ],
    }
    (out / "comparison.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Pre-G7 timing comparison:", status, "(ratios only for matched cases; review before release)")


if __name__ == "__main__":
    main()
