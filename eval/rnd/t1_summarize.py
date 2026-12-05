# Provenance: SHOWCASE_RND_INTEGRATION Foundation harness (contract SRC-1.0, eval/rnd/CONTRACT_SRC-1.0.md).
"""Summarise T1 jsonl: per scenario x policy means and paired 95% t-CI of deltas vs a reference policy (contract SRC-1.0)."""

import json
import math
import statistics
import sys
from collections import defaultdict

T95 = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    19: 2.093,
    29: 2.045,
}
METRICS = [
    "on_time_count",
    "on_time_rate",
    "on_time_count_tol1kwh",
    "energy_delivered_kwh",
    "energy_shortfall_kwh",
    "zero_energy_rate",
    "wait_mean_min",
    "wait_max_min",
    "ttfp_mean_min",
    "ttfp_p90_min",
    "overtaking_pairs",
    "fairness_jain",
    "fulfilment_p10",
    "grid_utilization",
    "energy_cost_vnd",
    "vnd_per_kwh",
    "decision_ms_p50",
    "decision_ms_p95",
    "decision_ms_p99",
    "decision_ms_max",
    "hard_violations",
    "fallback_frequency",
]


def ci(diffs):
    n = len(diffs)
    if n < 2:
        return None
    m = statistics.fmean(diffs)
    s = statistics.stdev(diffs)
    t = T95.get(n - 1, 2.0)
    return [m - t * s / math.sqrt(n), m + t * s / math.sqrt(n)]


def main(path, out_md, out_json, refs=("B0", "M3a")):
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    by = defaultdict(dict)
    for r in rows:
        by[(r["scenario"], r["policy"])][r["seed"]] = r
    scenarios = sorted({r["scenario"] for r in rows})
    policies = sorted(
        {r["policy"] for r in rows},
        key=lambda p: ["B0", "M2b", "M3a", "M3b"].index(p) if p in ["B0", "M2b", "M3a", "M3b"] else 9,
    )
    summary = {}
    lines = ["# T1 summary", "", f"Source: `{path.split('/')[-1]}` · {len(rows)} runs", ""]
    for sc in scenarios:
        lines += [f"## {sc}", "", "| Metric | " + " | ".join(policies) + " |", "|---|" + "---|" * len(policies)]
        for m in METRICS:
            cells = []
            for p in policies:
                vals = [v[m] for v in by[(sc, p)].values() if v.get(m) is not None]
                mean = statistics.fmean(vals) if vals else None
                summary.setdefault(sc, {}).setdefault(p, {})[m] = {
                    "mean": mean,
                    "n": len(vals),
                    "min": min(vals) if vals else None,
                    "max": max(vals) if vals else None,
                }
                cells.append("—" if mean is None else (f"{mean:.3f}" if abs(mean) < 10 else f"{mean:.1f}"))
            lines.append(f"| {m} | " + " | ".join(cells) + " |")
        for ref in refs:
            if (sc, ref) not in by:
                continue
            lines += [
                "",
                f"Paired Δ vs {ref} (mean [95% CI], n seeds) — on_time_count / wait_max_min / zero_energy_rate / fairness_jain",
                "",
            ]
            for p in policies:
                if p == ref:
                    continue
                cellz = []
                for m in ("on_time_count", "wait_max_min", "zero_energy_rate", "fairness_jain"):
                    seeds = sorted(set(by[(sc, p)]) & set(by[(sc, ref)]))
                    d = [
                        by[(sc, p)][s][m] - by[(sc, ref)][s][m]
                        for s in seeds
                        if by[(sc, p)][s].get(m) is not None and by[(sc, ref)][s].get(m) is not None
                    ]
                    c = ci(d)
                    summary[sc][p].setdefault("delta_vs_" + ref, {})[m] = {
                        "mean": statistics.fmean(d) if d else None,
                        "ci95": c,
                        "n": len(d),
                    }
                    cellz.append(
                        "—"
                        if not d
                        else f"{statistics.fmean(d):+.3f} [{c[0]:+.3f}; {c[1]:+.3f}] n={len(d)}"
                        if c
                        else f"{statistics.fmean(d):+.3f} n={len(d)}"
                    )
                lines.append(f"- **{p}**: " + " · ".join(cellz))
        lines.append("")
    hashes = defaultdict(set)
    for r in rows:
        hashes[(r["scenario"], r["seed"])].add(r["workload_sha256"])
    same = all(len(v) == 1 for v in hashes.values())
    cfg = {r["station_config_sha256"] for r in rows}
    trf = {r["tariff_sha256"] for r in rows}
    lines += [
        "## Provenance",
        "",
        f"- Workload hash identical across policies for every (scenario, seed): **{same}**",
        f"- station_config_sha256: {sorted(cfg)}",
        f"- tariff_sha256: {sorted(trf)}",
        f"- Total hard violations: {sum(r['hard_violations'] for r in rows)}",
    ]
    open(out_md, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    json.dump(
        {"runs": len(rows), "workload_identical_across_policies": same, "summary": summary},
        open(out_json, "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=1,
    )


if __name__ == "__main__":
    main(*sys.argv[1:4])
