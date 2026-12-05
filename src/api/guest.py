"""Private visit receipts for the local Presentation Kiosk."""

import hashlib
import hmac
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from src.api.demo import DemoClockStatusResponse, _clock_status_response
from src.api.local_operator import trusted_direct_local_browser
from src.api.run_fence import EXPECTED_RUN_HEADER
from src.config import get_settings, local_demo_personas_enabled
from src.models.api import ErrorCode
from src.models.charging import Booking, BookingSource, BookingStatus
from src.models.control import Role
from src.models.identity import SCENARIO_DOMAIN, UserRecord
from src.services import guest_service, repository
from src.services.errors import DomainError
from src.services.runtime import StationRuntime, get_runtime

PREFIX = "/demo/guest"
router = APIRouter(prefix=PREFIX, tags=["demo"])
Attempt = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[a-f0-9]{64}$")]
Ticket = Annotated[str, Header(alias="X-Guest-Ticket", pattern=r"^[a-f0-9]{64}$")]
HOLD_TTL_SECONDS = 25


class GuestArrival(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    vehicle_model: str = Field(min_length=1, max_length=80)
    zone: Literal["AC", "DC"]
    soc_now: float = Field(ge=0, lt=100)
    soc_target: float = Field(gt=0, le=100)
    stay_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    accept_best_effort: Literal[True]

    @field_validator("accept_best_effort", mode="before")
    @classmethod
    def require_explicit_consent(cls, value):
        if value is not True:
            raise ValueError("Explicit best-effort consent is required")
        return value

    @model_validator(mode="after")
    def validate_target(self):
        if self.soc_target <= self.soc_now:
            raise ValueError("Invalid SOC target")
        return self


VisitStatus = Literal["accepted", "queued", "connected", "charging", "finished", "departed"]


class GuestVisit(BaseModel):
    display_code: str
    vehicle_model: str
    zone: Literal["AC", "DC"]
    status: VisitStatus
    arrived_at: AwareDatetime
    declared_departure_at: AwareDatetime | None
    station_now: AwareDatetime
    run_status: Literal["active"] = "active"
    connector_id: str | None = None
    queue_position: int | None = None
    soc: float | None = None
    power_kw: float | None = None


class GuestArrivalResult(BaseModel):
    status: VisitStatus | Literal["rejected"]
    visit: GuestVisit | None = None
    guest_ticket: str | None = None
    reason: str | None = None


@dataclass
class KioskRun:
    run_id: str
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    hold_id: str = field(default_factory=lambda: secrets.token_hex(16))
    attempts: deque[float] = field(default_factory=deque)
    arrival_requests: deque[float] = field(default_factory=deque)
    status_reads: deque[float] = field(default_factory=deque)
    hold_attempts: deque[float] = field(default_factory=deque)
    rejections: dict[str, tuple[str, str]] = field(default_factory=dict)
    arrival_busy: bool = False

    def derive(self, purpose: str, value: str) -> str:
        return hmac.digest(self.secret, f"{self.run_id}/{purpose}/{value}".encode(), "sha256").hex()


def kiosk_available(request: Request) -> bool:
    settings = get_settings()
    authority = getattr(request.app.state, "run_authority", None)
    return bool(
        settings.g7_isolated_checkpoint
        and settings.interactive_scenario
        and local_demo_personas_enabled(settings)
        and authority is not None
        and authority.status == "active"
        and trusted_direct_local_browser(request)
    )


def _context(request: Request) -> tuple[StationRuntime, KioskRun]:
    if not kiosk_available(request):
        raise HTTPException(403, "Kiosk chỉ mở trong Presentation cục bộ đang chạy và từ Origin được tin cậy.")
    authority = request.app.state.run_authority
    if request.headers.get(EXPECTED_RUN_HEADER) != authority.run_id:
        raise DomainError(ErrorCode.STALE_RUN, "Run đã đổi. Hãy mở lại Kiosk.")
    rt = get_runtime()
    if rt.authority is not authority or rt.horizon_reached():
        raise DomainError(ErrorCode.RUN_NOT_READY, "Run không còn nhận thao tác Kiosk.")
    state = getattr(request.app.state, "guest_kiosk", None)
    if state is None or state.run_id != authority.run_id:
        state = request.app.state.guest_kiosk = KioskRun(authority.run_id)
    return rt, state


def _rate_limit(attempts: deque[float], limit: int) -> None:
    now = time.monotonic()
    while attempts and attempts[0] <= now - 60:
        attempts.popleft()
    if len(attempts) >= limit:
        wait = max(1, int(attempts[0] + 61 - now))
        raise HTTPException(
            429, "Kiosk nhận quá nhiều yêu cầu. Vui lòng thử lại sau.", headers={"Retry-After": str(wait)}
        )
    attempts.append(now)


def _hold_owner(state: KioskRun, attempt: str) -> dict[str, str]:
    return {"owner_user_id": state.derive("form", attempt), "owner_role": "kiosk"}


def _release_submitted_form(rt: StationRuntime, state: KioskRun, attempt: str) -> None:
    if rt.interaction_mode != "freeze":
        return
    try:
        rt.release_clock_hold(state.hold_id, **_hold_owner(state, attempt))
    except DomainError as exc:
        if exc.code != ErrorCode.FORBIDDEN:
            raise


@router.post("/hold", response_model=DemoClockStatusResponse)
async def acquire(request: Request, attempt: Attempt) -> DemoClockStatusResponse:
    rt, state = _context(request)
    _rate_limit(state.hold_attempts, 12)
    _, clock = rt.acquire_clock_hold(
        hold_id=state.hold_id, reason="kiosk_interaction", ttl_seconds=HOLD_TTL_SECONDS, **_hold_owner(state, attempt)
    )
    return _clock_status_response(clock)


@router.patch("/hold", response_model=DemoClockStatusResponse)
async def renew(request: Request, attempt: Attempt) -> DemoClockStatusResponse:
    rt, state = _context(request)
    _, clock = rt.renew_clock_hold(state.hold_id, ttl_seconds=HOLD_TTL_SECONDS, **_hold_owner(state, attempt))
    return _clock_status_response(clock)


@router.delete("/hold", status_code=204)
async def release(request: Request, attempt: Attempt) -> Response:
    rt, state = _context(request)
    rt.release_clock_hold(state.hold_id, **_hold_owner(state, attempt))
    return Response(status_code=204)


def _view(rt: StationRuntime, booking: Booking, display_code: str) -> GuestVisit:
    rt.sync_clock()
    if rt.horizon_reached():
        raise DomainError(ErrorCode.RUN_NOT_READY, "Run không còn nhận thao tác Kiosk.")
    bid = booking.booking_id
    req = booking.request
    with rt._clock_lock:
        station = rt.simulator.state()
        session = rt.simulator.queue.sessions.get(bid)
        port = next((port for port in station.connectors if port.booking_id == bid), None)
        waiting = [vid for vid in rt.simulator.queue.waiting[req.zone] if vid in station.queue]
        position = waiting.index(bid) + 1 if bid in waiting else None
        departed = booking.status == BookingStatus.COMPLETED or (session is not None and session.state == "DEPARTED")
        status = (
            "departed"
            if departed
            else "finished"
            if session is not None and session.state == "FINISHED"
            else "charging"
            if port and port.power_kw > 0
            else "connected"
            if port
            else "queued"
            if position is not None
            else "accepted"
        )
        soc = (
            rt.simulator.adapter.soc(bid) * 100
            if session and session.state not in ("DEPARTED", "NOT_ARRIVED")
            else None
        )
    return GuestVisit(
        display_code=display_code,
        vehicle_model=req.vehicle_model,
        zone=req.zone,
        status=status,
        arrived_at=booking.created_at,
        declared_departure_at=booking.declared_departure_at,
        station_now=station.timestamp,
        connector_id=port.connector_id if port else None,
        queue_position=position,
        soc=round(soc, 1) if soc is not None else None,
        power_kw=port.power_kw if port else None,
    )


@router.post("/arrivals", response_model=GuestArrivalResult, responses={429: {"description": "Kiosk busy"}})
async def arrive(body: GuestArrival, request: Request, attempt: Attempt) -> GuestArrivalResult:
    rt, state = _context(request)
    _rate_limit(state.arrival_requests, 60)
    ticket = state.derive("ticket", attempt)
    key = state.derive("receipt", attempt)
    resident_id = state.derive("identity", ticket)[:32]
    display_code = state.derive("display", ticket)[:10].upper()
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    old = repository.find_idempotent(key, resident_id, fingerprint)
    if old is not None:
        _release_submitted_form(rt, state, attempt)
        visit = _view(rt, old, display_code)
        return GuestArrivalResult(status=visit.status, visit=visit, guest_ticket=ticket)
    if rejected := state.rejections.get(key):
        if rejected[0] != fingerprint:
            raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác")
        _release_submitted_form(rt, state, attempt)
        return GuestArrivalResult(status="rejected", reason=rejected[1])
    _rate_limit(state.attempts, 12)
    if state.arrival_busy or len(state.rejections) >= 512:
        raise HTTPException(429, "Kiosk đang bận hoặc đã hết lượt trong run này.", headers={"Retry-After": "2"})
    owner = _hold_owner(state, attempt)
    freeze = rt.interaction_mode == "freeze"
    if freeze:
        rt.renew_clock_hold(state.hold_id, ttl_seconds=HOLD_TTL_SECONDS, **owner)
    state.arrival_busy = True
    try:
        booking = await guest_service.admit(
            rt,
            identity=UserRecord(
                user_id=resident_id,
                email=f"kiosk-{resident_id}@{SCENARIO_DOMAIN}",
                role=Role.RESIDENT,
                display_name="Khách Kiosk",
                created_at=rt.simulator.now,
                account_kind="background",
                origin_run_id=state.run_id,
            ),
            source=BookingSource.KIOSK_WALK_IN,
            receipt_key=key,
            request_hash=fingerprint,
            vehicle_model=body.vehicle_model,
            zone=body.zone,
            soc_now=body.soc_now,
            soc_target=body.soc_target,
            stay_minutes=body.stay_minutes,
        )
        visit = _view(rt, booking, display_code)
        return GuestArrivalResult(status=visit.status, visit=visit, guest_ticket=ticket)
    except guest_service.GuestRejectedError as exc:
        state.rejections[key] = (fingerprint, exc.detail)
        return GuestArrivalResult(status="rejected", reason=exc.detail)
    finally:
        state.arrival_busy = False
        _release_submitted_form(rt, state, attempt)


@router.get("/status", response_model=GuestVisit)
async def status(request: Request, ticket: Ticket) -> GuestVisit:
    rt, state = _context(request)
    _rate_limit(state.status_reads, 120)
    if request.query_params:
        raise HTTPException(400, "Tra cứu Kiosk chỉ dùng ticket trong header.")
    resident_id = state.derive("identity", ticket)[:32]
    bookings = repository.list_bookings(resident_id)
    booking = next((booking for booking in bookings if booking.source == BookingSource.KIOSK_WALK_IN), None)
    if booking is None:
        raise HTTPException(404, "Ticket Kiosk không hợp lệ hoặc đã hết hiệu lực.")
    return _view(rt, booking, state.derive("display", ticket)[:10].upper())
