"""Capture Battle frames, KPIs and provenance from the simulation runner."""

import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from src.models.simulation import Scenario, SessionOutcome, SimulationRunResult
from src.models.station import ConnectorStatus, StationConfig, TariffSnapshot
from src.services.build_provenance import read_manifest
from src.services.experiment import canonical_sha256
from src.services.simulation_service import ON_TIME_TOL_KWH, ScenarioTraceFrame, list_policies
from src.services.station_service import AT_RISK_KWH, AT_RISK_SLACK_MINUTES

SCHEMA_VERSION = "2"
_PAINTS = (0x526B83, 0xBC694C, 0x739C66, 0xE4D5AF, 0x4D7180, 0xD4D9DE)
_TARIFF_LABELS = {"off_peak": "Thấp điểm", "normal": "Bình thường", "peak": "Cao điểm"}


@dataclass(frozen=True)
class TraceRevision:
    base_commit: str
    working_tree_fingerprint: str | None = None
    packaged_source_fingerprint: str | None = None


REPO_ROOT = Path(__file__).resolve().parents[2]


def trace_revision() -> TraceRevision:
    """Identify the source and configuration used for a Battle trace."""
    if not (REPO_ROOT / ".git").exists():
        manifest = read_manifest(REPO_ROOT)
        return TraceRevision(
            manifest["base_commit"],
            manifest["working_tree_fingerprint"],
            manifest["packaged_source_fingerprint"],
        )
    scope = ("src", "config")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, stderr=subprocess.DEVNULL)

    base = git("rev-parse", "HEAD").decode().strip()
    if not git("status", "--porcelain=v1", "--untracked-files=all", "--", *scope):
        return TraceRevision(base)
    files = sorted(set(git("ls-files", "-z", "-co", "--exclude-standard", "--", *scope).split(b"\0")) - {b""})
    fingerprint = sha256()
    for filename in files:
        path = REPO_ROOT / filename.decode()
        fingerprint.update(filename + b"\0")
        if path.is_file():
            fingerprint.update(sha256(path.read_bytes()).digest())
    return TraceRevision(base, fingerprint.hexdigest())


class DemoTraceCollector:
    """Read-only observer. Layout binds scene slots to a configuration selected by the caller."""

    def __init__(
        self,
        scenario: Scenario,
        policy_id: str,
        config: StationConfig,
        tariff: TariffSnapshot,
        scene_bays: Mapping[str, str],
        *,
        profile_id: str,
        revision: TraceRevision,
        source_kind: Literal["replay", "recomputed_replay", "battle"],
        hero_booking_id: str | None = None,
        hero_name: str | None = None,
        hero_source_id: str | None = None,
        scenario_description: str | None = None,
    ) -> None:
        self._connectors = {connector.connector_id: connector for connector in config.connectors}
        if scene_bays.keys() != self._connectors.keys() or len(set(scene_bays.values())) != len(scene_bays):
            raise ValueError("Mỗi cổng trong cấu hình phải có đúng một ô trên cảnh 3D")
        self._scene_bays = dict(scene_bays)
        self._scenario = scenario.model_copy(deep=True)
        policy = next((row for row in list_policies() if row.policy_id == policy_id), None)
        if policy is None:
            raise ValueError(f"Policy chưa đăng ký: {policy_id}")
        self._policy = policy
        self._config = config.model_copy(deep=True)
        self._tariff = tariff.model_copy(deep=True)
        self._timezone = ZoneInfo(config.timezone)
        self._profile_id = profile_id
        self._revision = revision
        self._source_kind = source_kind
        self._hero_booking_id = hero_booking_id
        self._hero_name = hero_name
        self._hero_source_id = hero_source_id
        self._scenario_description = scenario_description or self._scenario.description
        self._frames: list[dict] = []
        self._workload_hash: str | None = None
        self._vehicle_ordinals: dict[str, int] = {}
        self._running_cost_vnd: float = 0.0
        self._horizon_minutes: int = scenario.duration_hours * 60
        self.bundle: dict | None = None

    def on_frame(self, frame: ScenarioTraceFrame) -> None:
        if frame.minute != len(self._frames):
            raise ValueError(f"Frame không liên tiếp: {frame.minute}")
        if frame.minute == 0:
            self._vehicle_ordinals = {booking_id: i for i, booking_id in enumerate(sorted(frame.bookings))}
            self._workload_hash = canonical_sha256(
                [frame.bookings[booking_id].model_dump(mode="json") for booking_id in self._vehicle_ordinals]
            )

        station = frame.station
        now = station.timestamp.astimezone(self._timezone)
        bays = []
        for row in station.connectors:
            spec = self._connectors[row.connector_id]
            status = "paused" if row.status == ConnectorStatus.THROTTLED and row.power_kw == 0 else row.status.value
            bays.append(
                {
                    "connectorId": row.connector_id,
                    "cabinetId": spec.cabinet_id,
                    "sceneBayId": self._scene_bays[row.connector_id],
                    "zone": spec.zone.value,
                    "status": status,
                    "occupiedBookingId": row.booking_id,
                    "powerKw": row.power_kw,
                    "maxPowerKw": row.max_power_kw,
                }
            )
        bays_by_id = {bay["connectorId"]: bay for bay in bays}
        vehicles = []
        for progress in station.sessions:
            booking_id = progress.booking_id
            booking = frame.bookings[booking_id]
            bay = bays_by_id.get(progress.connector_id)
            physical_state = "queued" if bay is None else f"plugged_{bay['status']}"
            # Khi cổng báo lỗi nhưng xe vẫn cắm, dữ kiện quan sát được là xe giữ cổng ở 0 kW.
            if physical_state == "plugged_fault":
                physical_state = "plugged_paused"
            remaining_kwh = booking.energy.grid_energy_kwh - progress.delivered_grid_kwh
            if remaining_kwh <= AT_RISK_KWH:
                at_risk = False
            else:
                hours_needed = remaining_kwh / max(booking.max_charge_power_kw, 1e-9)
                slack = booking.request.deadline - now - timedelta(hours=hours_needed)
                at_risk = slack < timedelta(minutes=AT_RISK_SLACK_MINUTES)
            ordinal = self._vehicle_ordinals[booking_id]
            is_hero = booking_id == self._hero_booking_id
            pin = booking.vehicle_pin
            visual = {"VF3": "VF3", "VF8": "VF8_NEW_2026", "VF9": "VF9_123"}
            vehicles.append(
                {
                    "bookingId": booking_id,
                    "isHero": is_hero,
                    "displayName": self._hero_name if is_hero else f"Xe {ordinal + 1}",
                    "sourceBookingId": self._hero_source_id if is_hero else None,
                    "vehicleModel": visual.get(pin.visual_asset_key, "GENERIC")
                    if pin
                    else booking.request.vehicle_model,
                    **(
                        {
                            "vehicleModelCode": pin.vehicle_model,
                            "vehicleModelLabel": pin.display_name,
                            "visualAssetKey": pin.visual_asset_key,
                            "modelRevisionId": pin.model_revision_id,
                        }
                        if pin
                        else {}
                    ),
                    "paintHex": _PAINTS[ordinal % len(_PAINTS)],
                    "zone": booking.request.zone,
                    "connectorId": progress.connector_id,
                    "physicalState": physical_state,
                    "socNowPct": frame.soc_pct_by_booking[booking_id],
                    "socTargetPct": booking.request.soc_target,
                    "powerKw": bay["powerKw"] if bay else 0,
                    "deadlineIso": booking.request.deadline.astimezone(self._timezone).isoformat(),
                    "atRisk": at_risk,
                }
            )

        tariff_period = self._tariff.period_at(now)
        source_labels = {
            "replay": "Replay đóng gói",
            "recomputed_replay": "Replay tính lại",
            "battle": "Battle mô phỏng",
        }
        self._frames.append(
            {
                "sourceKind": self._source_kind,
                "sourceLabel": source_labels[self._source_kind],
                "profileId": self._profile_id,
                "scenarioId": self._scenario.scenario_id,
                "policyId": self._policy.policy_id,
                "timezone": self._config.timezone,
                "minuteIndex": frame.minute,
                "stationNowIso": now.isoformat(),
                "gridInputKw": station.total_power_kw / self._config.power_conversion_efficiency,
                "gridOutputKw": station.total_power_kw,
                "gridInputLimitKw": station.available_power_kw,
                "tariffBand": tariff_period.name,
                "tariffPriceVndPerKwh": float(tariff_period.price_per_kwh),
                "cumulativeCostVnd": round(self._running_cost_vnd),
                "bays": bays,
                "queueBookingIds": list(station.queue),
                "vehicles": vehicles,
                "events": [
                    {
                        "eventId": event.event_id,
                        "type": event.type.value,
                        "occurredAtIso": event.occurred_at.astimezone(self._timezone).isoformat(),
                        "connectorId": event.connector_id,
                        "bookingId": event.booking_id,
                        "newPowerLimitKw": event.new_power_limit_kw,
                        "detail": event.detail,
                        "violationKinds": [kind.value for kind in event.violation_kinds],
                        "violationBookingIds": event.violation_booking_ids,
                    }
                    for event in frame.events
                ],
            }
        )
        if frame.minute < self._horizon_minutes:
            self._running_cost_vnd += (
                station.total_power_kw
                / self._config.power_conversion_efficiency
                / 60
                * float(tariff_period.price_per_kwh)
            )

    def _build_key_events(self) -> list[dict[str, object]]:
        items: list[tuple[int, str, str]] = []
        hero_seen = False
        hero_plugged = False
        hero_label = self._hero_name or "Xe Hero"

        for idx, frame in enumerate(self._frames):
            if idx > 0 and frame["tariffBand"] != self._frames[idx - 1]["tariffBand"]:
                band = _TARIFF_LABELS.get(frame["tariffBand"], frame["tariffBand"])
                items.append((idx, "tariff", f"Đổi khung giá: {band} ({frame['tariffPriceVndPerKwh']:,} đ/kWh)"))

            for event in frame["events"]:
                etype = event["type"]
                if etype == "power_limit_changed":
                    limit = event.get("newPowerLimitKw")
                    limit_text = f"{limit:g} kW" if limit is not None else "?"
                    items.append((idx, "incident", f"Đổi trần nguồn: {limit_text}"))
                elif etype == "connector_fault":
                    items.append((idx, "incident", f"Lỗi trụ {event.get('connectorId') or ''}"))
                elif etype == "connector_restored":
                    items.append((idx, "incident", f"Khôi phục trụ {event.get('connectorId') or ''}"))
                elif etype == "hard_limit_violated":
                    items.append((idx, "incident", "Physical Guard: chạm trần cứng"))

                bid = event.get("bookingId")
                if self._hero_booking_id and bid == self._hero_booking_id:
                    if etype == "charge_completed":
                        items.append((idx, "hero", f"{hero_label} đạt pin mục tiêu"))
                    elif etype == "vehicle_departed":
                        items.append((idx, "hero", f"{hero_label} rời bãi"))

                if (
                    isinstance(bid, str)
                    and bid.startswith("demo-urgent-")
                    and etype in ("vehicle_arrived", "booking_created")
                ):
                    items.append((idx, "urgent", f"Xe sạc gấp đến bãi ({bid})"))

            if self._hero_booking_id:
                hero = next((v for v in frame["vehicles"] if v["bookingId"] == self._hero_booking_id), None)
                if hero is not None:
                    if not hero_seen:
                        hero_seen = True
                        items.append((idx, "hero", f"{hero_label} đến bãi"))
                    if not hero_plugged and hero["connectorId"] is not None:
                        hero_plugged = True
                        items.append((idx, "hero", f"{hero_label} cắm cổng {hero['connectorId']}"))

        unique = sorted(set(items))
        return [{"minuteIndex": minute, "kind": kind, "label": label} for minute, kind, label in unique]

    def on_complete(self, result: SimulationRunResult, outcomes: tuple[SessionOutcome, ...]) -> None:
        experiment = result.experiment
        incidents = result.incidents
        violations = result.violations
        horizon_minutes = self._scenario.duration_hours * 60
        kpi = result.kpis
        if (
            experiment is None
            or incidents is None
            or violations is None
            or not incidents.strict
            or incidents.skipped
            or not self._workload_hash
            or len(self._frames) != horizon_minutes + 1
            or result.scenario_id != self._scenario.scenario_id
            or result.policy_id != self._policy.policy_id
            or result.policy_version != self._policy.version
            or experiment.station_config_sha256 != canonical_sha256(self._config.model_dump(mode="json"))
            or experiment.tariff_sha256 != canonical_sha256(self._tariff.model_dump(mode="json"))
            or round(self._running_cost_vnd) != kpi.energy_cost_vnd
        ):
            raise ValueError("Kết quả replay thiếu dữ liệu hoặc lệch cấu hình chạy")

        feasible = [outcome for outcome in outcomes if outcome.feasible]
        key_events = self._build_key_events()
        self.bundle = {
            "schemaVersion": SCHEMA_VERSION,
            "scenarioName": self._scenario.name,
            "scenarioDescription": self._scenario_description,
            "heroBookingId": self._hero_booking_id,
            "tariff": {
                "verified": self._tariff.verified,
                "source": self._tariff.source,
                **(
                    {"version": experiment.tariff_version, "vatIncluded": False, "purpose": "grid_procurement"}
                    if experiment.tariff_version is not None
                    else {}
                ),
            },
            "provenance": {
                "runId": result.run_id,
                "baseCommit": self._revision.base_commit,
                "workingTreeDirty": self._revision.working_tree_fingerprint is not None,
                "workingTreeFingerprint": self._revision.working_tree_fingerprint,
                **(
                    {"packagedSourceFingerprint": self._revision.packaged_source_fingerprint}
                    if self._revision.packaged_source_fingerprint is not None
                    else {}
                ),
                "policyId": self._policy.policy_id,
                "policyVersion": self._policy.version,
                "policyDescription": self._policy.description,
                "profileId": self._profile_id,
                "scenarioId": self._scenario.scenario_id,
                "seed": self._scenario.seed,
                "scenarioHash": canonical_sha256(self._scenario.model_dump(mode="json")),
                "workloadHash": self._workload_hash,
                "stationConfigHash": experiment.station_config_sha256,
                "tariffHash": experiment.tariff_sha256,
                "experimentFingerprint": experiment.fingerprint,
                "physicalWorkloadHash": result.inputs.physical_workload_sha256 if result.inputs else None,
                "catalogContentHash": experiment.vehicle_catalog.content_sha256 if experiment.vehicle_catalog else None,
                "catalogManifestHash": experiment.vehicle_catalog.manifest_sha256
                if experiment.vehicle_catalog
                else None,
                "dcProvider": experiment.dc_charging_model.name,
                "incidents": {"planned": incidents.planned, "applied": incidents.applied, "skipped": incidents.skipped},
                "horizonMinutes": horizon_minutes,
                "stepMinutes": 1,
            },
            "keyEvents": key_events,
            "keyEventMinutes": sorted({item["minuteIndex"] for item in key_events}),
            "frames": self._frames,
            "finalKpis": {
                "onTimeRate": kpi.on_time_rate,
                "waitMeanMinutes": kpi.wait_mean_minutes,
                "waitP90Minutes": kpi.wait_p90_minutes,
                "energyCostVnd": kpi.energy_cost_vnd,
                "deliveredEnergyKwh": kpi.delivered_energy_kwh,
                "powerLimitViolations": kpi.power_limit_violations,
                "appliedConstraintViolations": violations.applied_constraint_violation_count,
                "replanP95Seconds": kpi.replan_p95_seconds,
                "blockedCommands": kpi.blocked_commands,
                "serviceRate": kpi.service_rate,
                "unmetEnergyKwh": kpi.unmet_energy_kwh,
                "peakLoadKw": kpi.peak_load_kw,
                "servedCount": sum(outcome.plug_in_time is not None for outcome in outcomes),
                "onTimeCount": sum(o.delivered_kwh_by_deadline >= o.requested_kwh - ON_TIME_TOL_KWH for o in feasible),
                "totalFeasibleCount": len(feasible),
            },
        }
