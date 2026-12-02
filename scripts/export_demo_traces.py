"""Export both S9 demo scenarios through the target runner, with no live station or DB."""

import argparse
import gzip
import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.demo_scenario import SCENARIOS, DemoReplaySpec, run_demo_battle, trace_revision  # noqa: E402


def export(out: Path) -> None:
    revision = trace_revision()
    out.mkdir(parents=True, exist_ok=True)
    for scenario_id in SCENARIOS:
        bundle = run_demo_battle(DemoReplaySpec(scenario_id=scenario_id), revision, source_kind="replay")
        data = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        compressed = gzip.compress(data, compresslevel=9, mtime=0)
        filename = out / f"{scenario_id}.battle.json.gz"
        with NamedTemporaryFile(dir=out, delete=False) as temporary:
            temporary.write(compressed)
        Path(temporary.name).replace(filename)
        print(f"{filename.name} {len(compressed):,} bytes sha256={sha256(compressed).hexdigest()}")
        for side in ("left", "right"):
            trace = bundle[side]
            print(f"  {trace['provenance']['policyId']}: {json.dumps(trace['finalKpis'], ensure_ascii=False)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "frontend" / "public" / "demo" / "traces")
    export(parser.parse_args().out)
