"""Compare non-latency T1 fields of a candidate jsonl against a reference jsonl (same scenario/seed/policy).

Only wall-clock latency and run-identity fields are excluded. Contract metrics such as ``decisions``,
``fallback_decisions`` and ``fallback_frequency`` are compared. A field present on only one side is reported in
``one_sided_fields`` instead of being skipped silently; a candidate row with no reference row is reported in
``missing_reference``. Exit code 0 only when every compared row is identical and nothing is one-sided or missing.
"""

import json
import sys

# Latency (wall clock) and run identity only. Everything else is a contract metric and must match.
SKIP = frozenset(
    {
        "wall_s",
        "decision_ms_p50",
        "decision_ms_p95",
        "decision_ms_p99",
        "decision_ms_max",
        "kpi_replan_p95_s",
        "label",
        "measured_at",
        "experiment_fingerprint",
        "workload_sha256",
        "catalog_run_id",
    }
)


def _key(row):
    return (row["scenario"], row["seed"], row["policy"])


def compare(ref_rows, cand_rows, extra_skip=()):
    skip = SKIP | frozenset(extra_skip)
    ref = {_key(r): r for r in ref_rows}
    duplicates = sorted(
        {("reference", *_key(r)) for r in ref_rows if sum(_key(x) == _key(r) for x in ref_rows) > 1}
        | {("candidate", *_key(r)) for r in cand_rows if sum(_key(x) == _key(r) for x in cand_rows) > 1}
    )
    diffs, one_sided, missing = [], {}, []
    for r in cand_rows:
        a = ref.get(_key(r))
        if a is None:
            missing.append(_key(r))
            continue
        d = {}
        for k in sorted((set(r) | set(a)) - skip):
            if k not in a or k not in r:
                one_sided.setdefault(k, "candidate_only" if k in r else "reference_only")
            elif a[k] != r[k]:
                d[k] = (a[k], r[k])
        if d:
            diffs.append((_key(r), d))
    compared = len(cand_rows) - len(missing)
    return {
        "compared": compared,
        "identical": compared - len(diffs),
        "skipped_fields": sorted(skip),
        "one_sided_fields": one_sided,
        "missing_reference": missing,
        "duplicate_keys": duplicates,
        "differences": diffs,
    }


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main(argv):
    if len(argv) < 2:
        print("usage: gate_compare.py <reference.jsonl> <candidate.jsonl> [--skip field1,field2]", file=sys.stderr)
        return 2
    extra = argv[argv.index("--skip") + 1].split(",") if "--skip" in argv else ()
    res = compare(_load(argv[0]), _load(argv[1]), extra)
    print(json.dumps(res, default=str, indent=1))
    clean = not (res["differences"] or res["missing_reference"] or res["one_sided_fields"] or res["duplicate_keys"])
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
