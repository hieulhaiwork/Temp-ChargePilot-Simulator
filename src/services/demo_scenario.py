"""Scenario specifications for the opt-in S9 replay, separate from the live runtime."""

import subprocess
from datetime import datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models.charging import Booking, BookingStatus, ChargeMode, ChargeRequest, ConsentScope
from src.models.simulation import IncidentType, Scenario, ScheduledIncident
from src.models.station import StationConfig
from src.services import catalog, simulation_service
from src.services.charging_service import vehicle_power_cap
from src.services.demo_trace_service import DemoTraceCollector, TraceRevision
from src.services.energy import estimate_energy

PROFILE_ID = "S9"
SCENARIOS = ("hybrid_evening", "hybrid_power_drop")
POLICIES = ("B0", "M3a")
HORIZON_MINUTES = 1_440
HERO_ID = "demo-hero"
REPO_ROOT = Path(__file__).resolve().parents[2]


class DemoVehicleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: str = Field(min_length=1, max_length=80)
    vehicle_model: Literal["VF3", "VF8_NEW_2026", "VF9_123"]
    zone: Literal["AC", "DC"]
    mode: ChargeMode | None = None
    soc_now: float = Field(ge=0, lt=100)
    soc_target: float = Field(gt=0, le=100)
    arrival_minute: int = Field(ge=0, lt=HORIZON_MINUTES)
    deadline_minute: int = Field(gt=0, le=HORIZON_MINUTES)
    source_booking_id: str | None = Field(default=None, min_length=1, max_length=64)
    consent_max_delay_minutes: int | None = Field(default=None, ge=0, le=HORIZON_MINUTES)
    allow_power_reduction: bool = True
    emergency_curtailment: bool = True

    @model_validator(mode="after")
    def validate_commitment(self):
        if self.deadline_minute <= self.arrival_minute or self.soc_target <= self.soc_now:
            raise ValueError("Giờ đến và SOC hiện tại phải thấp hơn mốc mục tiêu tương ứng")
        if self.zone == "DC" and catalog.get_vehicle(self.vehicle_model).max_dc_kw is None:
            raise ValueError("Mẫu xe này không hỗ trợ sạc nhanh DC")
        return self


class DemoReplaySpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scenario_id: Literal["hybrid_evening", "hybrid_power_drop"]
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    revision: int = Field(default=0, ge=0, le=2_147_483_647)
    incidents: tuple[ScheduledIncident, ...] | None = Field(default=None, max_length=12)
    urgent_minutes: tuple[int, ...] = Field(default=(), max_length=3)
    hero_override: DemoVehicleSpec | None = None

    @model_validator(mode="after")
    def validate_overrides(self):
        if len(set(self.urgent_minutes)) != len(self.urgent_minutes) or any(
            minute < 0 or minute > HORIZON_MINUTES - 120 for minute in self.urgent_minutes
        ):
            raise ValueError("Xe gấp cần giờ đến riêng và đủ 120 phút trong ngày mô phỏng")
        return self


@lru_cache(maxsize=1)
def _profile():
    data = yaml.safe_load((Path(__file__).parent / "demo_profiles" / "s9.yaml").read_text(encoding="utf-8"))
    base = catalog.load_station_config().model_dump(mode="python")
    config = StationConfig.model_validate({**base, **data["station"]})
    incidents = tuple(ScheduledIncident.model_validate(row) for row in data["power_drop"])
    return config, incidents, DemoVehicleSpec.model_validate(data["hero"])


def demo_station_config() -> StationConfig:
    return _profile()[0].model_copy(deep=True)


def _scenario(spec: DemoReplaySpec, config: StationConfig) -> Scenario:
    base = catalog.load_scenario(spec.scenario_id)
    incidents = spec.incidents
    if incidents is None:
        incidents = _profile()[1] if spec.scenario_id == "hybrid_power_drop" else ()
    connector_ids = {c.connector_id for c in config.connectors}
    keys = set()
    for incident in incidents:
        is_power_limit = incident.type == IncidentType.POWER_LIMIT_CHANGE
        key = (incident.at_minute, None if is_power_limit else incident.connector_id)
        if (
            key in keys
            or incident.at_minute >= HORIZON_MINUTES
            or (
                is_power_limit
                and (incident.connector_id is not None or incident.new_power_limit_kw > config.grid_input_limit_kw)
            )
            or (
                not is_power_limit
                and (incident.connector_id not in connector_ids or incident.new_power_limit_kw is not None)
            )
        ):
            raise ValueError("Sự cố trùng, vượt giới hạn nguồn hoặc nằm ngoài profile demo")
        keys.add(key)
    description = (
        "16 xe nền + 1 xe Hero trên bãi S9 (3 cổng AC 11 kW + 6 cổng DC 60 kW, trần lưới 260 kW), "
        "mô phỏng 24 giờ từ 12:00."
        if spec.scenario_id == "hybrid_evening"
        else "Bãi S9 (9 cổng · 260 kW) kèm sự cố sụt nguồn còn 150 kW (19:00–21:00) và lỗi cổng DC-01-2 (20:00–22:00)."
    )
    payload = {
        **base.model_dump(mode="python"),
        "name": "Cao điểm tối · S9" if spec.scenario_id == "hybrid_evening" else "Sụt nguồn và lỗi đầu nối · S9",
        "description": description,
        "power_limit_kw": config.grid_input_limit_kw,
        "seed": spec.seed,
        "incidents": sorted(incidents, key=lambda event: (event.at_minute, event.type.value, event.connector_id or "")),
    }
    return Scenario.model_validate(payload)


def _booking(spec: DemoVehicleSpec, booking_id: str, start: datetime, config: StationConfig) -> Booking:
    arrival = start + timedelta(minutes=spec.arrival_minute)
    request = ChargeRequest(
        vehicle_model=spec.vehicle_model,
        soc_now=spec.soc_now,
        soc_target=spec.soc_target,
        arrival_time=arrival,
        deadline=start + timedelta(minutes=spec.deadline_minute),
        mode=spec.mode or (ChargeMode.RESERVATION if spec.zone == "AC" else ChargeMode.WALK_IN),
        zone=spec.zone,
    )
    vehicle = catalog.get_vehicle(spec.vehicle_model)
    max_delay = (
        spec.consent_max_delay_minutes
        if spec.consent_max_delay_minutes is not None
        else (spec.deadline_minute - spec.arrival_minute)
    )
    return Booking(
        booking_id=booking_id,
        resident_id=booking_id,
        request=request,
        status=BookingStatus.CONFIRMED,
        energy=estimate_energy(vehicle, request.soc_now, request.soc_target),
        max_charge_power_kw=vehicle_power_cap(config, request, vehicle),
        consent=ConsentScope(
            max_start_delay_minutes=max_delay,
            allow_power_reduction=spec.allow_power_reduction,
            emergency_curtailment=spec.emergency_curtailment,
        ),
        planned_start=arrival,
        schedule_version=0,
        created_at=arrival,
    )


def trace_revision() -> TraceRevision:
    """Hash existing inputs that can affect a replay, including demo files added after BASE."""
    scope = ("src", "config", "scripts/export_demo_traces.py")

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


def run_demo_battle(
    spec: DemoReplaySpec,
    revision: TraceRevision,
    *,
    source_kind: Literal["replay", "recomputed_replay"],
) -> dict:
    config = demo_station_config()
    tariff = catalog.load_tariff()
    scenario = _scenario(spec, config)
    start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, tzinfo=ZoneInfo(config.timezone))
    hero = spec.hero_override or _profile()[2]
    extras = [_booking(hero, HERO_ID, start, config)]
    for minute in sorted(spec.urgent_minutes):
        urgent = DemoVehicleSpec(
            display_name="Xe cần sạc gấp",
            vehicle_model="VF8_NEW_2026",
            zone="DC",
            soc_now=30,
            soc_target=80,
            arrival_minute=minute,
            deadline_minute=minute + 120,
        )
        extras.append(_booking(urgent, f"demo-urgent-{minute}", start, config))
    workload = (*simulation_service.generate_bookings(scenario, config, start), *extras)
    scene_bays = {connector.connector_id: connector.bay_id for connector in config.connectors}
    runs = []
    for policy_id in POLICIES:
        observer = DemoTraceCollector(
            scenario,
            policy_id,
            config,
            tariff,
            scene_bays,
            profile_id=PROFILE_ID,
            revision=revision,
            source_kind=source_kind,
            hero_booking_id=HERO_ID,
            hero_name=hero.display_name,
            hero_source_id=hero.source_booking_id,
        )
        simulation_service.run_scenario(
            scenario,
            policy_id,
            strict_incidents=True,
            trace_observer=observer,
            station_config=config,
            workload=workload,
        )
        if observer.bundle is None:
            raise RuntimeError("Runner chưa hoàn tất dữ liệu replay")
        runs.append(observer.bundle)
    return {
        "scenarioId": scenario.scenario_id,
        "scenarioName": scenario.name,
        "scenarioStartIso": start.isoformat(),
        "revision": spec.revision,
        "seed": spec.seed,
        "urgentMinutes": sorted(spec.urgent_minutes),
        "hero": hero.model_dump(mode="json"),
        "incidents": [incident.model_dump(mode="json") for incident in scenario.incidents],
        "left": runs[0],
        "right": runs[1],
    }
