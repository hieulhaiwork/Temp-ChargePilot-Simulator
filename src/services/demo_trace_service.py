"""Dịch vụ xuất & chạy Battle Trace 9 cổng (S9: 3 AC + 6 DC) biệt lập cho trang `/demo`.

Không sửa `config/station.yaml` (ADR-010 4 cổng của ứng dụng chính) và không tác động
vào live runtime (`get_runtime()`). Mọi lượt chạy đi qua đúng pipeline production:
    `simulation_service.run_scenario(..., strict_incidents=True, trace_observer=...)`
"""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
from collections.abc import Mapping
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.models.charging import Booking, BookingStatus, ChargeMode, ChargeRequest, ConsentScope
from src.models.events import EventType, StationEvent
from src.models.simulation import IncidentType, ScheduledIncident, SessionOutcome
from src.models.station import (
    CabinetSpec,
    ChargerZone,
    ConnectorSpec,
    ConnectorStatus,
    StationConfig,
    StationState,
)
from src.services import catalog, simulation_service
from src.services.charging_service import vehicle_power_cap
from src.services.energy import estimate_energy

REPO_ROOT = Path(__file__).resolve().parents[2]

S9_CONNECTOR_TO_SCENE_BAY: dict[str, str] = {
    "AC-01-1": "AC-01",
    "AC-02-1": "AC-02",
    "AC-03-1": "AC-03",
    "DC-01-1": "DC-01-A",
    "DC-01-2": "DC-01-B",
    "DC-02-1": "DC-02-A",
    "DC-02-2": "DC-02-B",
    "DC-03-1": "DC-03-A",
    "DC-03-2": "DC-03-B",
}

PALETTE = [
    0x1D4F7A,  # ocean
    0xA3161C,  # crimson
    0x1F8F9A,  # teal
    0x86BDE0,  # sky
    0xE9A23B,  # sun
    0x8CC63F,  # lime
    0x4A5057,  # graphite
    0xD65A3C,  # coral
    0x2F4D3B,  # forest
    0x6F5844,  # bronze
]

ALLOWED_EVENTS = {
    EventType.VEHICLE_ARRIVED.value,
    EventType.VEHICLE_DEPARTED.value,
    EventType.CHARGE_COMPLETED.value,
    EventType.CONNECTOR_FAULT.value,
    EventType.CONNECTOR_RESTORED.value,
    EventType.POWER_LIMIT_CHANGED.value,
    EventType.HARD_LIMIT_VIOLATED.value,
}


def build_s9_demo_station_config() -> StationConfig:
    """Cấu hình mở rộng S9 (3 AC × 11 kW + 3 tủ DC đôi × 120 kW = 9 cổng, trần lưới 260 kW) dành riêng cho `/demo`."""
    base = catalog.load_station_config()
    cabinets = [
        CabinetSpec(cabinet_id="AC-01", zone=ChargerZone.AC, output_limit_kw=11.0),
        CabinetSpec(cabinet_id="AC-02", zone=ChargerZone.AC, output_limit_kw=11.0),
        CabinetSpec(cabinet_id="AC-03", zone=ChargerZone.AC, output_limit_kw=11.0),
        CabinetSpec(cabinet_id="DC-01", zone=ChargerZone.DC, output_limit_kw=120.0),
        CabinetSpec(cabinet_id="DC-02", zone=ChargerZone.DC, output_limit_kw=120.0),
        CabinetSpec(cabinet_id="DC-03", zone=ChargerZone.DC, output_limit_kw=120.0),
    ]
    connectors = [
        ConnectorSpec(connector_id="AC-01-1", cabinet_id="AC-01", zone=ChargerZone.AC, max_power_kw=11.0),
        ConnectorSpec(connector_id="AC-02-1", cabinet_id="AC-02", zone=ChargerZone.AC, max_power_kw=11.0),
        ConnectorSpec(connector_id="AC-03-1", cabinet_id="AC-03", zone=ChargerZone.AC, max_power_kw=11.0),
        ConnectorSpec(connector_id="DC-01-1", cabinet_id="DC-01", zone=ChargerZone.DC, max_power_kw=60.0),
        ConnectorSpec(connector_id="DC-01-2", cabinet_id="DC-01", zone=ChargerZone.DC, max_power_kw=60.0),
        ConnectorSpec(connector_id="DC-02-1", cabinet_id="DC-02", zone=ChargerZone.DC, max_power_kw=60.0),
        ConnectorSpec(connector_id="DC-02-2", cabinet_id="DC-02", zone=ChargerZone.DC, max_power_kw=60.0),
        ConnectorSpec(connector_id="DC-03-1", cabinet_id="DC-03", zone=ChargerZone.DC, max_power_kw=60.0),
        ConnectorSpec(connector_id="DC-03-2", cabinet_id="DC-03", zone=ChargerZone.DC, max_power_kw=60.0),
    ]
    return base.model_copy(
        update={
            "station_id": "CP-S9-DEMO",
            "name": "Bãi sạc mô phỏng mở rộng S9 (3 AC + 6 DC · 260 kW)",
            "grid_input_limit_kw": 260.0,
            "power_limit_kw": 260.0,
            "zone_budgets_kw": {ChargerZone.AC: 33.0, ChargerZone.DC: 214.0},
            "physical_zone_cap_kw": {ChargerZone.AC: 33.0, ChargerZone.DC: 360.0},
            "cabinets": cabinets,
            "connectors": connectors,
            "layout": None,
        }
    )


def _git_short_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _map_3d_model(vehicle_model: str) -> str:
    upper = vehicle_model.upper()
    if "VF3" in upper:
        return "VF3"
    if "VF9" in upper:
        return "VF9_123"
    return "VF8_NEW_2026"


def _color_for_booking(booking_id: str, is_hero: bool) -> int:
    if is_hero:
        return 0xECEEEE
    digest = hashlib.sha256(booking_id.encode()).digest()
    return PALETTE[digest[0] % len(PALETTE)]


def _pick_hero_booking_id(bookings: Mapping[str, Booking]) -> str | None:
    if "demo-custom-hero" in bookings:
        return "demo-custom-hero"
    ac_bookings = [b for b in bookings.values() if b.request.zone == "AC"]
    ac_bookings.sort(
        key=lambda b: (0 if "VF8" in b.request.vehicle_model.upper() else 1, b.request.arrival_time, b.booking_id)
    )
    if ac_bookings:
        return ac_bookings[0].booking_id
    all_b = sorted(bookings.values(), key=lambda b: (b.request.arrival_time, b.booking_id))
    return all_b[0].booking_id if all_b else None


class DemoTraceCollector:
    def __init__(self, scenario_id: str, policy_id: str, efficiency: float) -> None:
        self.scenario_id = scenario_id
        self.policy_id = policy_id
        self.efficiency = max(efficiency, 0.5)
        self.frames: list[dict[str, Any]] = []
        self.outcomes: tuple[SessionOutcome, ...] = ()
        self.hero_booking_id: str | None = None
        self.workload_hash: str = ""
        self.key_event_minutes: set[int] = {0}

    def on_frame(
        self,
        minute: int,
        state: StationState,
        events: tuple[StationEvent, ...],
        bookings: Mapping[str, Booking],
    ) -> None:
        if not self.workload_hash:
            self.hero_booking_id = _pick_hero_booking_id(bookings)
            canonical = json.dumps(
                [
                    {
                        "id": b.booking_id,
                        "m": b.request.vehicle_model,
                        "s0": b.request.soc_now,
                        "s1": b.request.soc_target,
                        "a": b.request.arrival_time.isoformat(),
                        "d": b.request.deadline.isoformat(),
                        "z": b.request.zone,
                    }
                    for _, b in sorted(bookings.items())
                ],
                sort_keys=True,
            )
            self.workload_hash = hashlib.sha256(canonical.encode()).hexdigest()[:16]

        con_by_id = {c.connector_id: c for c in state.connectors}
        bays: list[dict[str, Any]] = []
        for cid, scene_bay in S9_CONNECTOR_TO_SCENE_BAY.items():
            c = con_by_id.get(cid)
            if c is None:
                continue
            bays.append(
                {
                    "connectorId": cid,
                    "sceneBayId": scene_bay,
                    "zone": "AC" if cid.startswith("AC") else "DC",
                    "status": c.status.value,
                    "occupiedBookingId": c.booking_id,
                    "powerKw": round(c.power_kw, 1),
                    "maxPowerKw": round(c.max_power_kw, 1),
                }
            )

        vehicles: list[dict[str, Any]] = []
        for sess in state.sessions:
            b = bookings.get(sess.booking_id)
            if b is None:
                continue
            is_hero = sess.booking_id == self.hero_booking_id
            req_kwh = max(b.energy.grid_energy_kwh, 1e-6)
            ratio = min(1.0, max(0.0, sess.delivered_grid_kwh / req_kwh))
            soc_now = b.request.soc_now + ratio * (b.request.soc_target - b.request.soc_now)

            if sess.connector_id is None:
                phys_state = "queued"
                power_kw = 0.0
            else:
                c = con_by_id.get(sess.connector_id)
                power_kw = round(c.power_kw, 1) if c else 0.0
                if c and c.status == ConnectorStatus.FINISHED:
                    phys_state = "plugged_finished"
                elif power_kw <= 0.05:
                    phys_state = "plugged_paused"
                elif c and c.status == ConnectorStatus.THROTTLED:
                    phys_state = "plugged_throttled"
                else:
                    phys_state = "plugged_charging"

            remaining_kwh = max(0.0, b.energy.grid_energy_kwh - sess.delivered_grid_kwh)
            mins_left = (b.request.deadline - state.timestamp).total_seconds() / 60.0
            max_possible_kwh = max(0.0, mins_left / 60.0) * b.max_charge_power_kw
            at_risk = remaining_kwh > max_possible_kwh + 0.5 and phys_state != "plugged_finished"

            short_tag = sess.booking_id.split("-")[-1]
            vehicles.append(
                {
                    "bookingId": sess.booking_id,
                    "residentId": b.resident_id,
                    "isHero": is_hero,
                    "displayName": (
                        f"{b.resident_id} · {_map_3d_model(b.request.vehicle_model).split('_')[0]}"
                        if sess.booking_id == "demo-custom-hero"
                        else f"Minh Anh · {_map_3d_model(b.request.vehicle_model).split('_')[0]}"
                    )
                    if is_hero
                    else f"{_map_3d_model(b.request.vehicle_model).split('_')[0]} · #{short_tag}",
                    "vehicleModel": _map_3d_model(b.request.vehicle_model),
                    "paintHex": _color_for_booking(sess.booking_id, is_hero),
                    "zone": b.request.zone,
                    "connectorId": sess.connector_id,
                    "physicalState": phys_state,
                    "socNowPct": round(soc_now, 1),
                    "socTargetPct": b.request.soc_target,
                    "powerKw": power_kw,
                    "deadlineIso": b.request.deadline.isoformat(),
                    "atRisk": at_risk,
                }
            )

        out_events: list[dict[str, Any]] = []
        for ev in events:
            if ev.type.value not in ALLOWED_EVENTS:
                continue
            out_events.append(
                {
                    "eventId": ev.event_id,
                    "type": ev.type.value,
                    "occurredAtIso": ev.occurred_at.isoformat(),
                    "connectorId": ev.connector_id,
                    "bookingId": ev.booking_id,
                    "newPowerLimitKw": ev.new_power_limit_kw,
                    "detail": ev.detail,
                }
            )
            if (
                ev.type
                in {
                    EventType.POWER_LIMIT_CHANGED,
                    EventType.CONNECTOR_FAULT,
                    EventType.CONNECTOR_RESTORED,
                    EventType.HARD_LIMIT_VIOLATED,
                }
                or ev.booking_id == self.hero_booking_id
            ):
                self.key_event_minutes.add(minute)

        grid_input_kw = round(state.total_power_kw / self.efficiency, 1)
        limit_kw = round(state.available_power_kw, 1)
        util_pct = round((grid_input_kw / max(limit_kw, 1.0)) * 100.0, 1)

        self.frames.append(
            {
                "sourceKind": "replay",
                "sourceLabel": f"Replay S9 (9 cổng) · {self.scenario_id} · {self.policy_id}",
                "scenarioId": self.scenario_id,
                "policyId": self.policy_id,
                "minuteIndex": minute,
                "stationNowIso": state.timestamp.isoformat(),
                "gridInputKw": grid_input_kw,
                "gridInputLimitKw": limit_kw,
                "utilizationPct": util_pct,
                "bays": bays,
                "queueBookingIds": list(state.queue),
                "vehicles": vehicles,
                "events": out_events,
            }
        )

    def on_complete(
        self,
        outcomes: tuple[SessionOutcome, ...],
        bookings: Mapping[str, Booking],
    ) -> None:
        self.outcomes = outcomes


def _generate_daytime_stochastic_bookings(
    config: StationConfig,
    start: datetime,
    seed: int,
) -> list[Booking]:
    """Sinh thêm xe nền ban ngày (06:20–15:40) theo quá trình Poisson ngẫu nhiên theo `seed`.

    - Số lượng xe mỗi ngày thay đổi tự nhiên (không cố định), thời điểm đến phân bố ngẫu nhiên.
    - Chỉ áp dụng cho `/demo` để giảm thời gian trống buổi sáng; KHÔNG sửa `generate_bookings()` lõi.
    - Cùng `seed` tạo cùng tập xe cho cả `B0` và `M3b` → giữ 100% công bằng Battle Mode (`workloadHash`).
    """
    rng = random.Random(seed * 7919 + 101)
    vehicles = [
        v for m, v in sorted(catalog.load_vehicle_catalog().items()) if m not in simulation_service.DEMO_ONLY_VEHICLES
    ]
    dc_vehicles = [v for v in vehicles if v.max_dc_kw]
    if not vehicles:
        return []

    # Quá trình Poisson nhẹ ~1,05 xe/giờ trong khung 06:20 → 15:40 (phút 20 → 580 từ 06:00)
    rate_per_min = 1.05 / 60.0
    t_min = 20.0 + rng.expovariate(rate_per_min)
    out: list[Booking] = []
    idx = 0
    while t_min < 580.0 and idx < 14:
        is_dc = bool(dc_vehicles) and rng.random() < 0.65
        vehicle = rng.choice(dc_vehicles if is_dc else vehicles)
        dwell = int(rng.uniform(45, 110) if is_dc else rng.uniform(150, 300))
        arrival = start + timedelta(minutes=int(t_min))
        deadline = arrival + timedelta(minutes=dwell)
        soc_now = round(rng.uniform(20, 50) if is_dc else rng.uniform(25, 55))
        soc_target = 80 if is_dc else rng.choice([80, 90])
        req = ChargeRequest(
            vehicle_model=vehicle.vehicle_model,
            soc_now=soc_now,
            soc_target=soc_target,
            arrival_time=arrival,
            deadline=deadline,
            mode=ChargeMode.WALK_IN,
            zone="DC" if is_dc else "AC",
        )
        out.append(
            Booking(
                booking_id=f"day-{seed}-{idx:02d}",
                resident_id=f"day-res-{idx:02d}",
                request=req,
                status=BookingStatus.CONFIRMED,
                energy=estimate_energy(vehicle, soc_now, soc_target),
                max_charge_power_kw=vehicle_power_cap(config, req, vehicle),
                consent=ConsentScope(max_start_delay_minutes=min(60, dwell // 2)),
                planned_start=arrival,
                schedule_version=0,
                created_at=arrival,
            )
        )
        idx += 1
        t_min += rng.expovariate(rate_per_min)
    return out


def build_battle_comparison_bundle(
    scenario_id: str = "hybrid_evening",
    left_policy: str = "B0",
    right_policy: str = "M3b",
    *,
    n_vehicles: int = 36,
    seed: int | None = None,
    start_time: time = time(6, 0),
    extra_incidents: list[ScheduledIncident] | None = None,
    add_urgent_dc_at_minute: int | None = None,
    custom_hero: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Chạy cặp policy trên cấu hình S9 (9 cổng, 260 kW) và trả về `BattleComparisonBundle`."""
    config = build_s9_demo_station_config()
    base_scenario = catalog.load_scenario(scenario_id)

    # Quy đổi giới hạn nguồn sự cố power_drop sang tỷ lệ phù hợp với trạm 9 cổng (260 kW → 150 kW)
    scaled_incidents: list[ScheduledIncident] = []
    for inc in base_scenario.incidents:
        if inc.type == IncidentType.POWER_LIMIT_CHANGE and inc.new_power_limit_kw is not None:
            scaled_kw = round(inc.new_power_limit_kw * (260.0 / 106.0), 1)
            scaled_incidents.append(inc.model_copy(update={"new_power_limit_kw": scaled_kw}))
        else:
            scaled_incidents.append(inc)
    if extra_incidents:
        scaled_incidents.extend(extra_incidents)

    scenario = base_scenario.model_copy(
        update={
            "n_vehicles": n_vehicles,
            "seed": seed if seed is not None else base_scenario.seed,
            "start_time": start_time,
            "power_limit_kw": 260.0,
            "incidents": scaled_incidents,
        }
    )

    tz = ZoneInfo(config.timezone)
    start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, tzinfo=tz)
    extra_bookings: list[Booking] = _generate_daytime_stochastic_bookings(config, start, scenario.seed)
    if custom_hero is not None:
        vehicles_cat = catalog.load_vehicle_catalog()
        v_spec = vehicles_cat.get(str(custom_hero.get("vehicle_model", ""))) or vehicles_cat.get("VF8_NEW_2026")
        if v_spec is None:
            v_spec = next(iter(vehicles_cat.values()))
        arr_min = max(0, min(int(custom_hero.get("arrival_minute", 720)), scenario.duration_hours * 60 - 60))
        dep_min = max(
            arr_min + 30, min(int(custom_hero.get("deadline_minute", arr_min + 180)), scenario.duration_hours * 60)
        )
        soc_now = max(5, min(95, int(custom_hero.get("soc_now", 30))))
        soc_target = max(soc_now + 5, min(100, int(custom_hero.get("soc_target", 80))))
        zone = "DC" if str(custom_hero.get("zone", "AC")).upper() == "DC" else "AC"
        arrival = start + timedelta(minutes=arr_min)
        deadline = start + timedelta(minutes=dep_min)
        req = ChargeRequest(
            vehicle_model=v_spec.vehicle_model,
            soc_now=soc_now,
            soc_target=soc_target,
            arrival_time=arrival,
            deadline=deadline,
            mode=ChargeMode.RESERVATION if zone == "AC" else ChargeMode.WALK_IN,
            zone=zone,
        )
        extra_bookings.append(
            Booking(
                booking_id="demo-custom-hero",
                resident_id=str(custom_hero.get("display_name") or "res-demo-live"),
                request=req,
                status=BookingStatus.CONFIRMED,
                energy=estimate_energy(v_spec, soc_now, soc_target),
                max_charge_power_kw=vehicle_power_cap(config, req, v_spec),
                consent=ConsentScope(max_start_delay_minutes=max(30, (dep_min - arr_min) // 2)),
                planned_start=arrival,
                schedule_version=0,
                created_at=arrival,
            )
        )
    elif add_urgent_dc_at_minute is not None:
        arrival = start + timedelta(minutes=max(0, min(add_urgent_dc_at_minute, scenario.duration_hours * 60 - 90)))
        deadline = arrival + timedelta(minutes=90)
        vehicles_cat = catalog.load_vehicle_catalog()
        v_spec = vehicles_cat.get("VF8_NEW_2026") or next(iter(vehicles_cat.values()))
        req = ChargeRequest(
            vehicle_model=v_spec.vehicle_model,
            soc_now=20,
            soc_target=80,
            arrival_time=arrival,
            deadline=deadline,
            mode=ChargeMode.WALK_IN,
            zone="DC",
        )
        extra_bookings.append(
            Booking(
                booking_id="demo-custom-hero",
                resident_id="res-demo-urgent",
                request=req,
                status=BookingStatus.CONFIRMED,
                energy=estimate_energy(v_spec, 20, 80),
                max_charge_power_kw=vehicle_power_cap(config, req, v_spec),
                consent=ConsentScope(max_start_delay_minutes=30),
                planned_start=arrival,
                schedule_version=0,
                created_at=arrival,
            )
        )

    git_sha = _git_short_sha()

    def _run_one(policy_id: str) -> tuple[dict[str, Any], Any]:
        collector = DemoTraceCollector(scenario_id, policy_id, config.default_charging_efficiency)
        res = simulation_service.run_scenario(
            scenario,
            policy_id,
            strict_incidents=True,
            trace_observer=collector,
            station_config=config,
            extra_bookings=extra_bookings or None,
        )
        feasible = [o for o in collector.outcomes if o.feasible]
        on_time = [
            o
            for o in feasible
            if o.accepted and o.delivered_kwh_by_deadline + simulation_service.ON_TIME_TOL_KWH >= o.requested_kwh
        ]
        served = [o for o in collector.outcomes if o.accepted and o.plug_in_time is not None]
        scenario_hash = hashlib.sha256(scenario.model_dump_json().encode()).hexdigest()[:16]
        exp = res.experiment
        bundle = {
            "schemaVersion": "1",
            "provenance": {
                "runId": res.run_id,
                "gitCommit": git_sha,
                "policyId": res.policy_id,
                "policyVersion": res.policy_version or (exp.policy_version if exp else "unknown"),
                "scenarioId": scenario.scenario_id,
                "scenarioHash": scenario_hash,
                "workloadHash": collector.workload_hash,
                "experimentFingerprint": exp.fingerprint if exp else "",
                "incidents": {
                    "planned": res.incidents.planned if res.incidents else 0,
                    "applied": res.incidents.applied if res.incidents else 0,
                    "skipped": res.incidents.skipped if res.incidents else 0,
                },
            },
            "scenarioName": f"{scenario.name} (S9 · 9 cổng)",
            "seed": scenario.seed,
            "stepMinutes": 1,
            "keyEventMinutes": sorted(collector.key_event_minutes | {scenario.duration_hours * 60}),
            "frames": collector.frames,
            "finalKpis": {
                "onTimeRate": round(res.kpis.on_time_rate, 4),
                "waitMeanMinutes": round(res.kpis.wait_mean_minutes, 2),
                "waitP90Minutes": round(res.kpis.wait_p90_minutes, 2),
                "energyCostVnd": round(res.kpis.energy_cost_vnd),
                "deliveredEnergyKwh": round(res.kpis.delivered_energy_kwh, 2),
                "powerLimitViolations": res.kpis.power_limit_violations,
                "appliedConstraintViolations": (
                    res.violations.applied_constraint_violation_count if res.violations else 0
                ),
                "replanP95Seconds": (
                    round(res.kpis.replan_p95_seconds, 4) if res.kpis.replan_p95_seconds is not None else None
                ),
                "blockedCommands": res.kpis.blocked_commands,
                "serviceRate": round(res.kpis.service_rate, 4),
                "unmetEnergyKwh": round(res.kpis.unmet_energy_kwh, 2),
                "peakLoadKw": round(res.kpis.peak_load_kw, 2),
                "servedCount": len(served),
                "onTimeCount": len(on_time),
                "totalFeasibleCount": len(feasible),
            },
        }
        return bundle, res

    left_bundle, left_res = _run_one(left_policy)
    right_bundle, right_res = _run_one(right_policy)

    assert left_bundle["provenance"]["workloadHash"] == right_bundle["provenance"]["workloadHash"]
    assert left_bundle["provenance"]["scenarioHash"] == right_bundle["provenance"]["scenarioHash"]
    if left_res.experiment and right_res.experiment:
        assert left_res.experiment.station_config_sha256 == right_res.experiment.station_config_sha256
        assert left_res.experiment.tariff_sha256 == right_res.experiment.tariff_sha256

    merged_keys = sorted(set(left_bundle["keyEventMinutes"]) | set(right_bundle["keyEventMinutes"]))
    left_bundle["keyEventMinutes"] = merged_keys
    right_bundle["keyEventMinutes"] = merged_keys

    return {
        "scenarioId": scenario_id,
        "scenarioName": left_bundle["scenarioName"],
        "seed": left_bundle["seed"],
        "left": left_bundle,
        "right": right_bundle,
    }
