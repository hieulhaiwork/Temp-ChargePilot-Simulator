"""Xuất JSON trace thật (S9 · 9 cổng: 3 AC + 6 DC · 260 kW) cho `/demo` Battle Mode.

Chạy từ thư mục gốc repo:
    .\\.venv\\Scripts\\python.exe scripts/export_demo_traces.py
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.services.demo_trace_service import build_battle_comparison_bundle  # noqa: E402

OUT_DIR = REPO_ROOT / "frontend" / "public" / "demo" / "traces"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for scenario_id in ("hybrid_evening", "hybrid_power_drop"):
        battle = build_battle_comparison_bundle(scenario_id, "B0", "M3b", n_vehicles=36)
        raw_bytes = json.dumps(battle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        out_path = OUT_DIR / f"{scenario_id}.battle.json.gz"
        out_path.write_bytes(gzip.compress(raw_bytes, compresslevel=9))
        legacy_path = OUT_DIR / f"{scenario_id}.battle.json"
        if legacy_path.exists():
            legacy_path.unlink()
        size_kb = out_path.stat().st_size / 1024
        lk = battle["left"]["finalKpis"]
        rk = battle["right"]["finalKpis"]
        print(
            f"[OK] {out_path.name} ({size_kb:.1f} KB gzip, {len(battle['left']['frames'])} frames, 9 ports) | "
            f"B0: MT1={lk['onTimeRate'] * 100:.1f}%, cost={lk['energyCostVnd']:,}đ | "
            f"M3b: MT1={rk['onTimeRate'] * 100:.1f}%, cost={rk['energyCostVnd']:,}đ"
        )


if __name__ == "__main__":
    main()
