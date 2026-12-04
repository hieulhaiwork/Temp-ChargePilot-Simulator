"""Interactive Showcase personas, simulation clock and isolated Battle."""

from datetime import datetime
from subprocess import SubprocessError
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from src.api.deps import CurrentUser, OperatorUser
from src.config import DEMO_LOOPBACK_HOSTS, demo_backend_enabled, get_settings, local_demo_personas_enabled
from src.models.api import DemoPersona, DemoSessionRequest, ErrorResponse, TokenResponse
from src.models.control import Role
from src.models.simulation import ScheduledIncident
from src.services import auth, catalog
from src.services.battle_service import BattleRequest, BattleValidationError, run_battle
from src.services.demo_trace_service import trace_revision
from src.services.runtime import get_runtime, primary_station_profile_id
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


@router.get("/capability", response_model=DemoCapability)
def capability(response: Response) -> DemoCapability:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    return DemoCapability(live_profile=primary_station_profile_id())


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
) -> DemoClockHoldResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    hold, status = get_runtime().acquire_clock_hold(
        owner_user_id=user.user_id,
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
    body: DemoClockRenewRequest | None = None,
) -> DemoClockHoldResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    hold, status = get_runtime().renew_clock_hold(
        hold_id,
        owner_user_id=user.user_id,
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
) -> DemoClockReleaseResponse:
    require_demo_backend()
    response.headers["Cache-Control"] = "no-store"
    released, status = get_runtime().release_clock_hold(
        hold_id,
        owner_user_id=user.user_id,
        owner_role=user.role.value,
    )
    return DemoClockReleaseResponse(
        hold_id=hold_id,
        released=released,
        clock=_clock_status_response(status),
    )


def require_local_personas(request: Request) -> None:
    settings = get_settings()
    if not local_demo_personas_enabled(settings):
        raise HTTPException(404, "Phiên demo chỉ khả dụng trên Showcase cục bộ")
    if (
        request.client is None
        or request.client.host not in DEMO_LOOPBACK_HOSTS
        or request.url.hostname not in DEMO_LOOPBACK_HOSTS
        or any(
            header.startswith("x-forwarded-") or header in {"forwarded", "via", "x-real-ip"}
            for header in request.headers
        )
    ):
        raise HTTPException(403, "Phiên demo yêu cầu kết nối loopback trực tiếp")
    origin = request.headers.get("origin")
    if origin is not None:
        if origin not in {item.strip() for item in settings.cors_origins.split(",")}:
            raise HTTPException(403, "Origin không được cấp quyền chọn nhân vật demo")
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in DEMO_LOOPBACK_HOSTS:
            raise HTTPException(403, "Origin demo phải dùng loopback")


@router.get("/personas", response_model=list[DemoPersona])
def personas(role: Role, request: Request, response: Response) -> list[DemoPersona]:
    require_local_personas(request)
    response.headers["Cache-Control"] = "no-store"
    return [persona for persona in catalog.load_demo_personas() if persona.role == role]


@router.post("/session", response_model=TokenResponse)
def demo_session(body: DemoSessionRequest, request: Request, response: Response) -> TokenResponse:
    require_local_personas(request)
    response.headers["Cache-Control"] = "no-store"
    persona = next((item for item in catalog.load_demo_personas() if item.persona_id == body.persona_id), None)
    if persona is None:
        raise HTTPException(404, "Không tìm thấy nhân vật demo")
    if body.role != persona.role:
        raise HTTPException(403, "Nhân vật demo không thuộc vai trò đã chọn")
    return auth.start_demo_session(persona)


@router.post("/battle", response_model=BattleRunResponse, responses={429: {"model": ErrorResponse}})
def battle(body: BattleRequest, user: OperatorUser, response: Response) -> dict:
    """Thực thi hai lượt mô phỏng Battle độc lập trên cùng kịch bản và workload cho Operator (G4)."""
    require_demo_backend()
    if not _run_slot.acquire(blocking=False):
        raise HTTPException(429, "Một lượt mô phỏng Battle khác đang chạy", headers={"Retry-After": "2"})
    try:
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
