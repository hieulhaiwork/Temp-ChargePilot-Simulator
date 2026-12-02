"""Operator-only replay endpoint for the opt-in local demo backend."""

from os import getenv
from subprocess import SubprocessError
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from src.api.auth import login as login_with_rate_limit
from src.api.deps import OperatorUser
from src.config import get_settings
from src.models.api import ErrorResponse, LoginRequest, TokenResponse
from src.models.simulation import Incident, ScheduledIncident
from src.services import simulation_service
from src.services.runtime import primary_station_config, primary_station_profile_id
from src.services.demo_scenario import DemoReplaySpec, DemoVehicleSpec, run_demo_battle, trace_revision
from src.services.simulation_service import InvalidIncidentError

router = APIRouter(prefix="/demo", tags=["demo"])
_run_slot = Lock()


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DemoTariffInfo(BaseModel):
    verified: bool
    source: str


class DemoIncidentCounts(BaseModel):
    planned: int
    applied: int
    skipped: int


class DemoKeyEventResponse(_CamelModel):
    minute_index: int
    kind: Literal["tariff", "incident", "hero", "urgent"]
    label: str


class DemoTraceProvenance(_CamelModel):
    run_id: str
    base_commit: str
    working_tree_dirty: bool
    working_tree_fingerprint: str | None = None
    policy_id: str
    policy_version: str
    policy_description: str
    profile_id: str
    scenario_id: Literal["hybrid_evening", "hybrid_power_drop"]
    seed: int
    scenario_hash: str
    workload_hash: str
    station_config_hash: str
    tariff_hash: str
    experiment_fingerprint: str
    incidents: DemoIncidentCounts
    horizon_minutes: int
    step_minutes: int


class DemoBayResponse(_CamelModel):
    connector_id: str
    cabinet_id: str
    scene_bay_id: str
    zone: Literal["AC", "DC"]
    status: Literal["idle", "charging", "throttled", "paused", "finished", "fault"]
    occupied_booking_id: str | None = None
    power_kw: float
    max_power_kw: float


class DemoVehicleResponse(_CamelModel):
    booking_id: str
    is_hero: bool
    display_name: str
    source_booking_id: str | None = None
    vehicle_model: Literal["VF3", "VF8_NEW_2026", "VF9_123"]
    paint_hex: int
    zone: Literal["AC", "DC"]
    connector_id: str | None = None
    physical_state: Literal["queued", "plugged_charging", "plugged_throttled", "plugged_paused", "plugged_finished"]
    soc_now_pct: float
    soc_target_pct: float
    power_kw: float
    deadline_iso: str
    at_risk: bool


class DemoEventResponse(_CamelModel):
    event_id: str
    type: str
    occurred_at_iso: str
    connector_id: str | None = None
    booking_id: str | None = None
    new_power_limit_kw: float | None = None
    detail: str = ""
    violation_kinds: list[str] = []
    violation_booking_ids: list[str] = []


class DemoFrameResponse(_CamelModel):
    source_kind: Literal["replay", "recomputed_replay"]
    source_label: str
    profile_id: str
    scenario_id: Literal["hybrid_evening", "hybrid_power_drop"]
    policy_id: str
    timezone: str
    minute_index: int
    station_now_iso: str
    grid_input_kw: float
    grid_output_kw: float
    grid_input_limit_kw: float
    tariff_band: str
    tariff_price_vnd_per_kwh: float
    cumulative_cost_vnd: int
    bays: list[DemoBayResponse]
    queue_booking_ids: list[str]
    vehicles: list[DemoVehicleResponse]
    events: list[DemoEventResponse]


class DemoFinalKpisResponse(_CamelModel):
    on_time_rate: float
    wait_mean_minutes: float
    wait_p90_minutes: float
    energy_cost_vnd: float
    delivered_energy_kwh: float
    power_limit_violations: int
    applied_constraint_violations: int
    replan_p95_seconds: float | None = None
    blocked_commands: int
    service_rate: float
    unmet_energy_kwh: float
    peak_load_kw: float
    served_count: int
    on_time_count: int
    total_feasible_count: int


class DemoTraceResponse(_CamelModel):
    schema_version: Literal["2"]
    scenario_name: str
    scenario_description: str
    hero_booking_id: str | None = None
    tariff: DemoTariffInfo
    provenance: DemoTraceProvenance
    key_events: list[DemoKeyEventResponse]
    key_event_minutes: list[int]
    frames: list[DemoFrameResponse]
    final_kpis: DemoFinalKpisResponse


class DemoBattleResponse(_CamelModel):
    scenario_id: Literal["hybrid_evening", "hybrid_power_drop"]
    scenario_name: str
    scenario_start_iso: str
    revision: int
    seed: int
    urgent_minutes: list[int]
    hero: DemoVehicleSpec
    incidents: list[ScheduledIncident]
    left: DemoTraceResponse
    right: DemoTraceResponse


def require_demo_backend() -> None:
    if get_settings().app_env == "production" or getenv("CHARGEPILOT_DEMO_ENABLED") != "1":
        raise HTTPException(404, "Máy chủ chưa bật demo biệt lập")


class DemoCapability(BaseModel):
    protocol: Literal["chargepilot-demo-v1"] = "chargepilot-demo-v1"
    live_profile: str


@router.get("/capability", response_model=DemoCapability)
def capability(response: Response) -> DemoCapability:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    return DemoCapability(live_profile=primary_station_profile_id())


@router.post("/login", response_model=TokenResponse)
def demo_login(body: LoginRequest, request: Request, response: Response) -> TokenResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    return login_with_rate_limit(body, request)


@router.post("/incidents", status_code=202)
async def demo_incident(body: Incident, user: OperatorUser) -> dict[str, str]:
    require_demo_backend()
    if (
        body.new_power_limit_kw is not None
        and body.new_power_limit_kw > primary_station_config().grid_input_limit_kw
    ):
        raise HTTPException(422, "Giới hạn nguồn vượt cấu hình trạm LIVE demo")
    await simulation_service.inject_incident(body)
    return {"status": "accepted"}


@router.post("/replay", response_model=DemoBattleResponse, responses={429: {"model": ErrorResponse}})
def replay(body: DemoReplaySpec, user: OperatorUser, response: Response) -> dict:
    require_demo_backend()
    if not _run_slot.acquire(blocking=False):
        raise HTTPException(429, "Một lượt tính replay đang chạy", headers={"Retry-After": "2"})
    try:
        result = run_demo_battle(body, trace_revision(), source_kind="recomputed_replay")
    except (ValueError, InvalidIncidentError) as exc:
        raise HTTPException(422, f"Thông số kịch bản demo không hợp lệ: {exc}") from exc
    except (OSError, SubprocessError) as exc:
        raise HTTPException(503, "Máy chủ demo thiếu thông tin phiên bản mã") from exc
    finally:
        _run_slot.release()
    response.headers["Cache-Control"] = "no-store"
    return result
