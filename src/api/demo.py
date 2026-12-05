"""Interactive Showcase capability, local operator, simulation clock and isolated Battle."""

from datetime import datetime
from hashlib import sha256
from subprocess import SubprocessError
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from src.api.deps import CurrentUser, OperatorUser
from src.api.local_operator import local_operator_available, trusted_local_operator
from src.config import demo_backend_enabled, get_settings
from src.models.api import ErrorResponse, InteractiveScenarioStatus, TokenResponse
from src.models.run import DemoFinalStation
from src.models.simulation import ScheduledIncident
from src.models.station import ConnectorStatus, ResidentSiteMap, StationConfig, StationState
from src.services import auth, catalog, station_service
from src.services.battle_service import BattleRequest, BattleValidationError, run_battle
from src.services.demo_trace_service import trace_revision
from src.services.runtime import get_runtime, primary_interaction_mode, primary_station_profile_id
from src.services.simulation_clock import MAX_HOLD_TTL_SECONDS, MIN_HOLD_TTL_SECONDS, ClockStatus
from src.services.simulation_service import InvalidIncidentError

router = APIRouter(prefix="/demo", tags=["demo"])
_run_slot = Lock()


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DemoTariffInfo(_CamelModel):
    verified: bool
    source: str
    version: dict[str, str] | None = None
    vat_included: bool = False
    purpose: str = "grid_procurement"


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
    packaged_source_fingerprint: str | None = None
    policy_id: str
    policy_version: str
    policy_description: str
    profile_id: str
    scenario_id: str
    seed: int
    scenario_hash: str
    workload_hash: str
    station_config_hash: str
    tariff_hash: str
    experiment_fingerprint: str
    physical_workload_hash: str | None = None
    catalog_content_hash: str | None = None
    catalog_manifest_hash: str | None = None
    dc_provider: str | None = None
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
    vehicle_model: str
    vehicle_model_code: str | None = None
    vehicle_model_label: str | None = None
    visual_asset_key: Literal["VF3", "VF8", "VF9"] | None = None
    model_revision_id: str | None = None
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
    source_kind: Literal["battle"]
    source_label: str
    profile_id: str
    scenario_id: str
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


class BattleRunResponse(_CamelModel):
    source_kind: Literal["battle"] = "battle"
    station_profile_id: str
    scenario_id: str
    scenario_name: str
    scenario_description: str
    scenario_start_iso: str
    seed: int
    horizon_minutes: int
    incidents: list[ScheduledIncident]
    left: DemoTraceResponse
    right: DemoTraceResponse


def require_demo_backend() -> None:
    if not demo_backend_enabled(get_settings()):
        raise HTTPException(404, "Máy chủ chưa bật demo biệt lập")


class DemoCapability(BaseModel):
    protocol: Literal["chargepilot-demo-v1"] = "chargepilot-demo-v1"
    live_profile: str
    interaction_mode: Literal["freeze", "continuous"] = "freeze"
    local_operator_bootstrap: bool = False
    run_id: str | None = None
    run_status: str | None = None
    guest_kiosk: bool | None = None
    simulation_reset_enabled: bool | None = None


class DemoClockStatusResponse(BaseModel):
    station_now: datetime
    time_scale: float
    state: Literal["running", "paused"]
    paused: bool
    pause_reason: Literal["interaction_freeze", "safety_hold"] | None = None
    active_hold_count: int
    safety_hold: bool
    hold_ttl_seconds: float
    heartbeat_interval_seconds: float


class DemoObservationBay(BaseModel):
    connector_id: str
    cabinet_id: str
    scene_bay_id: str
    zone: Literal["AC", "DC"]
    max_power_kw: float
    status: Literal["busy", "idle", "fault"]
    occupied: bool


class DemoObservation(BaseModel):
    station_id: str
    timezone: str
    timestamp: datetime
    scenario: InteractiveScenarioStatus | None
    bays: list[DemoObservationBay]
    queue_counts: dict[str, int]
    grid_input_kw: float
    grid_input_limit_kw: float
    clock: DemoClockStatusResponse | None
    completed: bool = False


class DemoClockHoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hold_id: str | None = Field(default=None, min_length=1, max_length=128)
    reason: Literal["resident_interaction", "operator_copilot", "interaction"] = "interaction"
    ttl_seconds: float | None = Field(default=None, ge=MIN_HOLD_TTL_SECONDS, le=MAX_HOLD_TTL_SECONDS)


class DemoClockRenewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ttl_seconds: float | None = Field(default=None, ge=MIN_HOLD_TTL_SECONDS, le=MAX_HOLD_TTL_SECONDS)


class DemoClockHoldResponse(BaseModel):
    hold_id: str
    ttl_seconds: float
    clock: DemoClockStatusResponse


class DemoClockReleaseResponse(BaseModel):
    hold_id: str
    released: bool
    clock: DemoClockStatusResponse


def _clock_status_response(status: ClockStatus) -> DemoClockStatusResponse:
    return DemoClockStatusResponse(
        station_now=status.station_now,
        time_scale=status.time_scale,
        state=status.state,
        paused=status.paused,
        pause_reason=status.pause_reason,
        active_hold_count=status.active_hold_count,
        safety_hold=status.safety_hold,
        hold_ttl_seconds=status.hold_ttl_seconds,
        heartbeat_interval_seconds=status.heartbeat_interval_seconds,
    )


@router.get("/capability", response_model=DemoCapability, response_model_exclude_none=True)
def capability(response: Response, request: Request) -> DemoCapability:
    from src.api.guest import kiosk_available

    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    authority = getattr(request.app.state, "run_authority", None)
    return DemoCapability(
        live_profile=primary_station_profile_id(),
        interaction_mode=primary_interaction_mode(),
        local_operator_bootstrap=local_operator_available(),
        run_id=authority.run_id if authority else None,
        run_status=authority.status if authority else None,
        guest_kiosk=kiosk_available(request),
        simulation_reset_enabled=True if get_settings().simulation_reset_enabled else None,
    )


def _observation(
    config: StationConfig,
    state: StationState,
    site: ResidentSiteMap,
    scenario: InteractiveScenarioStatus | None,
    clock: DemoClockStatusResponse | None,
    *,
    completed: bool = False,
) -> DemoObservation:
    specs = {spec.connector_id: spec for spec in config.connectors}
    bays = []
    for connector in state.connectors:
        spec = specs[connector.connector_id]
        if spec.bay_id is None or spec.cabinet_id is None:
            raise HTTPException(503, "Trạm chưa có ánh xạ 3D.")
        occupied = connector.booking_id is not None
        status = (
            "fault"
            if connector.status == ConnectorStatus.FAULT
            else ("busy" if occupied or connector.status != ConnectorStatus.IDLE else "idle")
        )
        bays.append(
            DemoObservationBay(
                connector_id=spec.connector_id,
                cabinet_id=spec.cabinet_id,
                scene_bay_id=spec.bay_id,
                zone=spec.zone,
                max_power_kw=spec.max_power_kw,
                status=status,
                occupied=occupied,
            )
        )
    return DemoObservation(
        station_id=config.station_id,
        timezone=config.timezone,
        timestamp=state.timestamp,
        scenario=scenario,
        bays=bays,
        queue_counts={zone.value: queue.length for zone, queue in site.queues.items()},
        grid_input_kw=round(state.total_power_kw / config.power_conversion_efficiency, 3),
        grid_input_limit_kw=state.available_power_kw,
        clock=clock,
        completed=completed,
    )


@router.get("/observation", response_model=DemoObservation)
def observation(request: Request, response: Response) -> DemoObservation:
    """Anonymous, read-only, run-fenced 3D projection; no Operator token or private session data."""
    require_demo_backend()
    authority = getattr(request.app.state, "run_authority", None)
    if authority is None:
        raise HTTPException(409, "Run chưa sẵn sàng.")
    response.headers["Cache-Control"] = "no-store"
    if authority.status == "completed":
        final, site = authority.final_snapshot, authority.final_site_map
        if final is None or site is None:
            raise HTTPException(409, "Chưa có snapshot hoàn tất.")
        return _observation(
            final.config, final.station.state, site, final.station.interactive_scenario, None, completed=True
        )
    rt = get_runtime()
    rt.sync_clock()
    state = rt.simulator.state()
    scenario = rt.interactive.status(state.timestamp, rt.scheduler.policy_id) if rt.interactive else None
    return _observation(
        rt.config,
        state,
        station_service.site_map_for(rt, None, state=state),
        scenario,
        _clock_status_response(rt.clock_status()),
    )


@router.get("/final-station", response_model=DemoFinalStation)
def final_station(user: OperatorUser, request: Request, response: Response) -> DemoFinalStation:
    authority = getattr(request.app.state, "run_authority", None)
    if authority is None or authority.status != "completed" or authority.final_snapshot is None:
        raise HTTPException(409, "Run chưa hoàn tất")
    response.headers["Cache-Control"] = "no-store"
    return authority.final_snapshot


@router.get("/final-site-map", response_model=ResidentSiteMap)
def final_site_map(user: CurrentUser, request: Request, response: Response) -> ResidentSiteMap:
    authority = getattr(request.app.state, "run_authority", None)
    if authority is None or authority.status != "completed" or authority.final_site_map is None:
        raise HTTPException(409, "Run chưa hoàn tất")
    response.headers["Cache-Control"] = "no-store"
    return authority.final_site_map


def _hold_owner(user, request: Request) -> str:
    credential = request.headers.get("Authorization", "").partition(" ")[2]
    return f"{user.user_id}:{sha256(credential.encode()).hexdigest()}" if credential else user.user_id


@router.get("/clock", response_model=DemoClockStatusResponse)
def demo_clock_status(user: CurrentUser, response: Response) -> DemoClockStatusResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    return _clock_status_response(get_runtime().clock_status())


@router.post("/clock/holds", response_model=DemoClockHoldResponse, responses={409: {"model": ErrorResponse}})
def demo_clock_acquire_hold(
    body: DemoClockHoldRequest,
    user: CurrentUser,
    response: Response,
    request: Request,
) -> DemoClockHoldResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    hold, status = get_runtime().acquire_clock_hold(
        owner_user_id=_hold_owner(user, request),
        owner_role=user.role.value,
        reason=body.reason,
        hold_id=body.hold_id,
        ttl_seconds=body.ttl_seconds,
    )
    return DemoClockHoldResponse(
        hold_id=hold.hold_id,
        ttl_seconds=hold.ttl_seconds,
        clock=_clock_status_response(status),
    )


@router.patch("/clock/holds/{hold_id}", response_model=DemoClockHoldResponse, responses={404: {"model": ErrorResponse}})
def demo_clock_renew_hold(
    hold_id: str,
    user: CurrentUser,
    response: Response,
    request: Request,
    body: DemoClockRenewRequest | None = None,
) -> DemoClockHoldResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    hold, status = get_runtime().renew_clock_hold(
        hold_id,
        owner_user_id=_hold_owner(user, request),
        owner_role=user.role.value,
        ttl_seconds=body.ttl_seconds if body is not None else None,
    )
    return DemoClockHoldResponse(
        hold_id=hold.hold_id,
        ttl_seconds=hold.ttl_seconds,
        clock=_clock_status_response(status),
    )


@router.delete("/clock/holds/{hold_id}", response_model=DemoClockReleaseResponse)
def demo_clock_release_hold(
    hold_id: str,
    user: CurrentUser,
    response: Response,
    request: Request,
) -> DemoClockReleaseResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    released, status = get_runtime().release_clock_hold(
        hold_id,
        owner_user_id=_hold_owner(user, request),
        owner_role=user.role.value,
    )
    return DemoClockReleaseResponse(
        hold_id=hold_id,
        released=released,
        clock=_clock_status_response(status),
    )


class LocalOperatorSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/operator/session", response_model=TokenResponse)
def operator_session(body: LocalOperatorSessionRequest, request: Request, response: Response) -> TokenResponse:
    if not local_operator_available():
        raise HTTPException(404, "Phiên vận hành cục bộ chưa được bật")
    if not trusted_local_operator(request):
        raise HTTPException(403, "Yêu cầu browser Origin và kết nối loopback trực tiếp")
    response.headers["Cache-Control"] = "no-store"
    return auth.start_local_operator_session()


@router.post("/battle", response_model=BattleRunResponse, responses={429: {"model": ErrorResponse}})
def battle(body: BattleRequest, user: OperatorUser, response: Response, request: Request) -> dict:
    """Thực thi hai lượt mô phỏng Battle độc lập trên cùng kịch bản và workload cho Operator (G4)."""
    require_demo_backend()
    if not _run_slot.acquire(blocking=False):
        raise HTTPException(429, "Một lượt mô phỏng Battle khác đang chạy", headers={"Retry-After": "2"})
    try:
        supervisor = getattr(request.app.state, "run_supervisor", None)
        if supervisor is not None and supervisor.reset_requested:
            raise HTTPException(503, "Đang reset mô phỏng; thử lại sau", headers={"Retry-After": "2"})
        result = run_battle(body, trace_revision())
    except catalog.UnknownScenarioError as exc:
        raise HTTPException(404, f"Không tìm thấy kịch bản Battle: {body.scenario_id!r}") from exc
    except (BattleValidationError, ValueError, InvalidIncidentError) as exc:
        raise HTTPException(422, f"Yêu cầu Battle không hợp lệ: {exc}") from exc
    except (OSError, SubprocessError) as exc:
        raise HTTPException(503, "Máy chủ demo thiếu thông tin phiên bản mã") from exc
    finally:
        _run_slot.release()
    response.headers["Cache-Control"] = "no-store"
    return result
