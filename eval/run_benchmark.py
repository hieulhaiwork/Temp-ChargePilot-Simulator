"""Benchmark B0 / M2b / M3a / M3b (AC7) — mọi policy chạy trên CÙNG kịch bản, cùng seed, cùng biểu giá.

Policy = registry của Planning Core (`src/optimizer/registry.py`, version 1), chạy trên `HybridStation` qua đúng đường
production (control_loop → Guard → kernel). A–D (LP backend) đã bỏ: ADR-019 Phase 3 xoá code, Phase 4 xoá khỏi
`StrategyName`. Bảng A–D cũ là archive deprecated ở `eval/results/archive/2026-11-22-pre-refactor/`.

Chạy từ repo root:
    python eval/run_benchmark.py
    python eval/run_benchmark.py --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 --strict-incidents

Xuất: `RESULTS_DIR/benchmark.md` + `RESULTS_DIR/benchmark.json` (mặc định `eval/results/`), kèm `source` (kind
`generated`: kịch bản, policy, seed, TimeConfig, thư viện, commit). `GET /simulation/benchmark` KHÔNG đọc file này mà
đọc baseline có version (`simulation_service.BENCHMARK_BASELINE_DIR`); muốn dùng số mới làm baseline thì chép thành thư
mục `eval/evidence/<ngày>-...-baseline/` có `manifest.json` (xem `2026-11-23-refactor-phase3-baseline/`).
Kèm `RESULTS_DIR/manifest.json` (Final Acceptance §3.3): manifest nháp cùng khoá với baseline + `experiments`
(cấu hình đã resolve + fingerprint của từng policy); mỗi run trong JSON có `experiment`.
Exit 2 khi pipeline chưa implement (in rõ task còn thiếu) hoặc policy không có trong registry.
`--strict-incidents` (benchmark nghiên cứu, Final Review 4.7): sự cố không áp được vào topology ⇒ exit 3 ngay. Mặc
định giữ hành vi cũ (bỏ qua + note). Mọi chế độ ghi `incidents` (dự kiến / thực thi / bỏ qua) vào từng run của JSON.
Owner: TV1. Task: T3.4 (bảng đầu tiên), T4.1 (tập chưa thấy).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

# Bootstrap import từ repo root khi chạy `python eval/run_benchmark.py`
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models.simulation import BenchmarkReport, ScenarioPurpose  # noqa: E402
from src.models.station import PlanningPolicyConfig  # noqa: E402
from src.services import catalog, simulation_service  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def render_markdown(report: BenchmarkReport) -> str:
    lines = [
        "# Benchmark policy — ChargePilot",
        "",
        f"> Sinh bởi `eval/run_benchmark.py` lúc {report.generated_at:%Y-%m-%d %H:%M %Z}. Chạy lại: `make benchmark`.",
        "",
        "| Kịch bản | Chiến lược | Đúng hạn | Chờ TB / p90 (phút) | Điện thiếu (kWh) | Phục vụ | Chi phí (VND)"
        " | Tải đỉnh (kW) | Phút vượt giới hạn (lấy mẫu) | Vi phạm cứng (kernel) | Tính lại p95 (s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in report.runs:
        k = run.kpis
        p95 = "—" if k.replan_p95_seconds is None else f"{k.replan_p95_seconds:.2f}"
        hard = "—" if run.violations is None else str(run.violations.applied_constraint_violation_count)
        lines.append(
            f"| {run.scenario_id} | {run.policy_id} | {k.on_time_rate:.1%} | "
            f"{k.wait_mean_minutes:.1f} / {k.wait_p90_minutes:.1f} | {k.unmet_energy_kwh:.1f} | "
            f"{k.service_rate:.1%} | {k.energy_cost_vnd:,.0f} | {k.peak_load_kw:.1f} | "
            f"{k.power_limit_violations} | {hard} | {p95} |"
        )
    lines += ["", *[f"- {note}" for note in report.notes]]
    if report.source is not None:
        src = report.source
        lines += [
            "",
            f"Nguồn: `{src.kind.value}` · trạm `{src.station_profile_id or src.station_id}` · "
            f"commit `{src.code_commit or '?'}` · seed {src.seeds} · "
            f"TimeConfig {src.time_config} · thư viện {src.libraries}. {src.note}",
        ]
    return "\n".join(lines) + "\n"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark các policy đã đăng ký trên cùng kịch bản (AC7)")
    parser.add_argument(
        "--g75-station-fixture", action="store_true", help="Use the frozen 260 kW station inputs, not product catalog"
    )
    parser.add_argument("--station-profile", help="Profile trong config/stations (mặc định: STATION_PROFILE)")
    parser.add_argument("--scenario-purpose", choices=list(ScenarioPurpose), default=ScenarioPurpose.BATTLE)
    parser.add_argument("--out", type=Path, help="Thư mục xuất kết quả tạm (bắt buộc với canonical-seed)")
    parser.add_argument(
        "--catalog",
        choices=("historical", "canonical-seed"),
        default="historical",
        help="Historical YAML fixture hoặc canonical seed đã validate (không claim PostgreSQL)",
    )
    parser.add_argument("--tariff", choices=("historical", "weekly-seed"), default="historical")
    parser.add_argument("--reference-date", help="ISO date, required for weekly-seed")
    parser.add_argument("--scenarios", default="", help="scenario_id, phân cách bằng dấu phẩy (mặc định: tất cả)")
    parser.add_argument("--strategies", default="", help="Policy ID, phân cách bằng dấu phẩy (mặc định: cả registry)")
    parser.add_argument("--seeds", default="", help="Danh sách seed, vd 1,2,3,4,5 (mặc định: seed của từng kịch bản)")
    parser.add_argument(
        "--strict-incidents",
        action="store_true",
        help="Benchmark nghiên cứu: sự cố trỏ đầu nối không tồn tại ⇒ dừng ngay (exit 3) thay vì bỏ qua + ghi note",
    )
    parser.add_argument(
        "--dc-provider",
        choices=("synthetic_taper_v1", "vinfast_profiles_v0_1"),
        default="synthetic_taper_v1",
        help="Provider DC tường minh; mặc định synthetic_taper_v1 giữ benchmark lịch sử G7.1",
    )
    return parser.parse_args(argv)


def _benchmark_config(config, provider: str):
    """Override only DC provider; retain historical null planning when equivalent."""
    planning = config.planning
    if provider == "synthetic_taper_v1" and (
        planning is None or (planning.policy_id is None and planning.version is None and not planning.parameters)
    ):
        return config.model_copy(deep=True, update={"planning": None})
    planning = planning.model_copy(deep=True) if planning is not None else PlanningPolicyConfig()
    return config.model_copy(
        deep=True, update={"planning": planning.model_copy(update={"dc_charging_model": provider})}
    )


def _output_path(args) -> Path:
    if args.tariff == "weekly-seed" and (args.out is None or args.reference_date is None):
        raise ValueError("weekly-seed requires --reference-date and explicit --out")
    if args.tariff == "historical" and args.reference_date is not None:
        raise ValueError("--reference-date is only valid with weekly-seed")
    if args.g75_station_fixture and (
        args.out is None or (args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())))
    ):
        raise ValueError("Historical station fixture requires a new or empty output directory")
    if args.catalog == "canonical-seed":
        if args.dc_provider != "vinfast_profiles_v0_1" or args.out is None:
            raise ValueError("canonical-seed requires --dc-provider vinfast_profiles_v0_1 and explicit --out")
        if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
            raise ValueError("canonical-seed requires a new or empty output directory")
    output = (args.out or RESULTS_DIR).resolve()
    for protected in (RESULTS_DIR.parent / "evidence", RESULTS_DIR / "archive"):
        if output.is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(output):
            # Historical default remains allowed (writes only 3 known files in eval/results).
            if output == RESULTS_DIR.resolve() and args.catalog == "historical" and args.tariff == "historical":
                continue
            raise ValueError("Cannot write benchmark into frozen evidence/archive or their ancestors")
    return output


def main(argv: list[str] | None = None) -> int:
    from datetime import date

    from eval.vehicle_catalog_fixtures import historical_catalog, historical_tariff
    from scripts.seed_catalog import load_tariff_manifest
    from src.optimizer import registry
    from src.services.hybrid_planner import as_policy_ref

    args = _parse_args(argv)
    ids = [s for s in args.scenarios.split(",") if s]
    policies = [s for s in args.strategies.split(",") if s] if args.strategies else list(registry.POLICIES)
    unknown = [s for s in policies if s not in registry.POLICIES]
    if unknown:
        print(
            f"Policy không có trong registry: {', '.join(unknown)} (có: {', '.join(registry.POLICIES)})",
            file=sys.stderr,
        )
        return 2
    strategies = [as_policy_ref(s) for s in policies]
    try:
        output = _output_path(args)
        if not strategies:
            raise ValueError("Cần ít nhất một policy")
        seeds = [int(s) for s in args.seeds.split(",") if s] or None
        purpose = ScenarioPurpose(args.scenario_purpose)
        if args.g75_station_fixture:
            if args.station_profile not in (None, "hybrid_9port") or args.out is None:
                raise ValueError("Historical station fixture requires explicit output and no other profile")
            import yaml

            from src.models.simulation import Scenario
            from src.models.station import StationConfig

            fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
            config = StationConfig.model_validate(
                yaml.safe_load((fixtures / "stations/g75_260kw.yaml").read_text(encoding="utf-8")), extra="forbid"
            )
            folder = fixtures / "scenarios/g75_260kw" / purpose.value
            available = {p.stem: p for p in folder.glob("*.yaml")}
            scenarios = []
            for scenario_id in ids or sorted(available):
                raw = yaml.safe_load(available[scenario_id].read_text(encoding="utf-8"))
                if raw.pop("station_profile") != "hybrid_9port" or raw.pop("purpose") != purpose:
                    raise ValueError("Historical scenario provenance mismatch")
                scenario = Scenario.model_validate(raw, extra="forbid")
                if scenario.scenario_id != scenario_id:
                    raise ValueError("Historical scenario ID mismatch")
                catalog.validate_scenario(scenario, config)
                scenarios.append(scenario)
            profile = "g75_260kw_fixture"
        else:
            profile = catalog.station_profile_id(args.station_profile)
            config = catalog.load_station_config(profile)
            scenarios = (
                [catalog.load_scenario(i, profile, purpose) for i in ids]
                if ids
                else catalog.list_scenarios(profile, purpose)
            )
        if not scenarios:
            raise ValueError(f"Không có kịch bản {purpose} cho {profile}")
        provider_config = _benchmark_config(config, args.dc_provider)
        source_profile_id = profile if not args.g75_station_fixture and provider_config == config else None
        if args.catalog == "canonical-seed":
            from scripts.seed_catalog import load_manifest
            from src.services.vehicle_catalog import CatalogSnapshot

            snapshot = CatalogSnapshot(load_manifest())
        else:
            snapshot = historical_catalog()
        if catalog.active_vehicle_catalog() is not None and catalog.active_vehicle_catalog().run_id is not None:
            raise ValueError("Offline benchmark cannot run inside an active PostgreSQL checkpoint")
        tariff = (
            load_tariff_manifest().pin(date.fromisoformat(args.reference_date))
            if args.tariff == "weekly-seed"
            else historical_tariff()
        )
        with catalog.vehicle_catalog_fixture(snapshot), catalog.tariff_fixture(tariff):
            report = simulation_service.run_benchmark(
                scenarios,
                strategies,
                seeds,
                strict_incidents=args.strict_incidents,
                station_config=provider_config,
                station_profile_id=source_profile_id,
                scenario_purpose=purpose,
            )
    except NotImplementedError as exc:
        print(f"Chưa chạy được benchmark — phần còn thiếu: {exc}", file=sys.stderr)
        return 2
    except simulation_service.InvalidIncidentError as exc:
        print(f"Benchmark nghiên cứu dừng (--strict-incidents): {exc.detail}", file=sys.stderr)
        return 3
    except (KeyError, ValueError) as exc:
        print(f"Không chạy được benchmark: {exc}", file=sys.stderr)
        return 2
    if report.source is not None:
        report.source.code_commit = _git_commit()
        report.source.note += (
            f" | catalog={args.catalog}; source_profile={profile}; requested_provider={args.dc_provider}"
        )
    output.mkdir(parents=True, exist_ok=True)
    data = report.model_dump_json(indent=2)
    (output / "benchmark.json").write_text(data, encoding="utf-8")
    (output / "benchmark.md").write_text(render_markdown(report), encoding="utf-8")
    manifest = build_manifest(report, data, argv if argv is not None else sys.argv[1:])
    manifest["catalog_mode"] = args.catalog
    manifest["tariff_mode"] = args.tariff
    if args.reference_date:
        manifest["reference_date"] = args.reference_date
    manifest["source_profile_id"] = profile
    manifest["requested_dc_provider"] = args.dc_provider
    manifest["code_dirty"] = _git_dirty()
    from src.services.demo_trace_service import trace_revision

    try:
        manifest["working_tree_physics_fingerprint"] = trace_revision().working_tree_fingerprint
    except (OSError, subprocess.SubprocessError):
        manifest["working_tree_physics_fingerprint"] = None
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"==> Đã ghi {output / 'benchmark.md'} (+ benchmark.json, manifest.json)")
    return 0


def build_manifest(report: BenchmarkReport, benchmark_json: str, argv: list[str]) -> dict:
    """Manifest NHÁP của bảng vừa sinh (Final Acceptance §3.3) — cùng khoá với manifest baseline có version, thêm
    `experiments` (policy → cấu hình đã resolve + fingerprint). Thành baseline thì điều phối điền `baseline_id` /
    `version` / `status` và chép cả thư mục vào `eval/evidence/<ngày>-...-baseline/`."""
    src = report.source
    experiments = {pid: exp.model_dump(mode="json") for pid, exp in (src.experiments if src else {}).items()}
    return {
        "kind": "generated",
        "baseline_id": None,
        "version": None,
        "status": "generated",
        "code_commit": src.code_commit if src else None,
        "generated_at": report.generated_at.isoformat(),
        "command": " ".join(["eval/run_benchmark.py", *argv]),
        "benchmark_sha256": hashlib.sha256(benchmark_json.encode("utf-8")).hexdigest(),
        "station_id": src.station_id if src else None,
        "station_profile_id": src.station_profile_id if src else None,
        "station_config_sha256": src.station_config_sha256 if src else None,
        "scenario_purpose": src.scenario_purpose if src else None,
        "scenarios": src.scenarios if src else [],
        "policies": src.policies if src else [],
        "seeds": src.seeds if src else [],
        "runs": len(report.runs),
        "time_config": src.time_config if src else {},
        "libraries": src.libraries if src else {},
        "experiments": experiments,
        "experiment_fingerprints": {pid: exp["fingerprint"] for pid, exp in experiments.items()},
    }


def _git_dirty() -> bool | None:
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return bool(result.stdout.strip())


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):  # console Windows (cp1258) không in được tiếng Việt có dấu
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
