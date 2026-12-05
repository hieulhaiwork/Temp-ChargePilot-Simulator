"""AI-1 Gate G2: Durable proposal lifecycle, bounded coordinator, and safe apply.

Invariants (v3 G0-C01..C10, R02–R04, Gate B remediation B01–B04):
- Advisory scans never mutate live runtime or hold live/DB locks during sandbox rollouts.
- Bounded single-worker queue coalesces in-flight scans by (station_id, booking_id, versions)
  and translates capacity pressure into typed DEFERRED_BUSY results (no raw RuntimeError).
- Persistence boundary validates freshness, safety, and subject commitment/consent under
  canonical `rt.booking_lock -> rt.decision_lock()` (pausing read-driven clock); repository
  uses CAS updates and subject-only commitment fingerprints (B02/B03).
- Safe apply is the single authoritative mutation path: reconciles pending/unresolved recovery
  first, authenticates owner/station, enforces required client `patch_sha256` against server
  storage (pre-lock and under-lock), runs fresh paired baseline+patched verification on a new
  atomic snapshot at T2 outside locks, re-checks versions/safety/TTL/hash under
  `rt.booking_lock -> rt.decision_lock()`, applies via `revise_vehicle_commitment()` (R02),
  handles ambiguous Tx2 commits by inspecting durable state before rolling back (B01), fails
  closed on DB outage/contradiction without impairing safety core, and dispatches replan
  through the official control_loop + Global Guard.
"""

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from time import perf_counter
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.models.api import ErrorCode, Notification, NotificationKind
from src.models.charging import Booking, BookingStatus, ServiceClass
from src.models.control import Role
from src.models.copilot import ActorContext
from src.models.events import EventType, StationEvent, WsMessage, WsMessageType
from src.models.negotiation import (
    Commitment,
    ConflictScanResult,
    NegotiationApprovalRequest,
    NegotiationConfig,
    NegotiationConsentRecord,
    NegotiationDecisionOutcome,
    NegotiationRejectRequest,
    OperatorProposal,
    ProposalRecord,
    ProposalStatus,
    ResidentProposal,
    ResidentProposalActionResult,
    ScanOutcome,
    SlaStatus,
    VehicleRevisionRecord,
)
from src.services import control_loop, repository
from src.services.catalog import load_negotiation_config
from src.services.copilot.negotiation import (
    _prepare_revision,
    _required_minutes,
    evaluate_candidate_patch,
    project_proposal_for_operator,
    project_proposal_for_resident,
    run_negotiation_baseline,
    scan_and_propose_negotiations,
    subject_commitment_fingerprint,
)
from src.services.copilot.snapshot import (
    CapturedSnapshot,
    SnapshotNotReadyError,
    canonical_sha256,
    capture_atomic_snapshot,
)
from src.services.errors import DomainError
from src.services.runtime import StationRuntime, get_runtime, visit_of

logger = logging.getLogger(__name__)

ACTIVE_BOOKING_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)
TRIGGER_EVENTS = frozenset(
    {
        EventType.POWER_LIMIT_CHANGED,
        EventType.CONNECTOR_FAULT,
        EventType.BOOKING_CREATED,
        EventType.BOOKING_CHANGED,
        EventType.BOOKING_CANCELLED,
        EventType.TICK,
        EventType.REPLAN_REQUESTED,
    }
)


@dataclass
class _UnresolvedApply:
    """In-memory record of a Tx2 apply whose durable commit outcome could not be confirmed (B01)."""

    proposal_id: str
    booking_id: str
    revision_id: str
    consent_id: str
    option_id: str
    patch_sha256: str
    pre_booking: Booking
    pre_booking_version: int
    post_booking_version: int
    pre_physics_seed: object
    post_revise_state_version: int
    final_booking: Booking
    change_event: StationEvent
    replan_dispatched: bool = False


_Tx2DurableStatus = Literal["committed", "not_committed", "already_failed", "inconsistent"]


@dataclass(frozen=True)
class _RuntimeSyncOutcome:
    events: tuple[StationEvent, ...]
    durable_booking: Booking
    mode: Literal[
        "exact_seed_restored",
        "already_aligned",
        "revised_active",
        "settled_terminal_booking",
        "settled_already_departed",
        "settled_past_deadline",
    ]
    booking_mutated: bool = False


def _commitment(booking: Booking) -> Commitment:
    return Commitment(target_soc_pct=booking.request.soc_target, deadline=booking.request.deadline)


def _original_commitment(booking: Booking) -> Commitment:
    orig = booking.initial_request()
    return Commitment(target_soc_pct=orig.soc_target, deadline=orig.deadline)


def _proposal_not_found() -> DomainError:
    return DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy đề xuất thương lượng này")


def _request_fingerprint(
    *,
    station_id: str,
    resident_id: str,
    action: str,
    proposal_id: str,
    proposal_version: int,
    option_id: str | None = None,
    patch_sha256: str | None = None,
    confirm: bool | None = None,
) -> str:
    return canonical_sha256(
        {
            "station_id": station_id,
            "resident_id": resident_id,
            "action": action,
            "proposal_id": proposal_id,
            "proposal_version": proposal_version,
            "option_id": option_id,
            "patch_sha256": patch_sha256,
            "confirm": confirm,
        }
    )


def _commitments_match(booking: Booking, target: Commitment) -> bool:
    return (
        abs(booking.request.soc_target - target.target_soc_pct) <= 1e-6 and booking.request.deadline == target.deadline
    )


def _inspect_durable_apply_state(
    *,
    proposal_id: str,
    booking_id: str,
    revision_id: str,
    consent_id: str,
    option_id: str,
    patch_sha256: str,
    pre_booking: Booking,
    final_booking: Booking,
) -> tuple[_Tx2DurableStatus, ProposalRecord | None, Booking | None, VehicleRevisionRecord | None]:
    """Read durable DB state in fresh sessions to disambiguate a failed/dropped Tx2 response (B01/B01b).

    Tx2 (`complete_negotiation_apply`) commits Proposal.APPLIED + Revision.applied + Booking in one
    atomic SQL transaction. Commit provenance is determined strictly by durable proposal/revision
    attempt status & identity — NEVER inferred from current booking target/deadline equality (which
    may reflect a separate FR8 change or cancel).
    """
    _ = pre_booking, final_booking
    durable_prop = repository.get_negotiation_proposal(proposal_id)
    durable_booking = repository.get_booking(booking_id)
    durable_rev = repository.get_vehicle_revision(revision_id)

    if (
        durable_prop is not None
        and durable_prop.status == ProposalStatus.APPLIED
        and not durable_prop.recovery_required
        and durable_prop.chosen_option_id == option_id
        and durable_prop.chosen_patch_sha256 == patch_sha256
        and durable_rev is not None
        and durable_rev.status == "applied"
        and durable_rev.consent_id == consent_id
        and durable_booking is not None
    ):
        return "committed", durable_prop, durable_booking, durable_rev

    if (
        durable_prop is not None
        and durable_prop.status == ProposalStatus.APPROVED
        and durable_prop.recovery_required
        and durable_prop.chosen_option_id == option_id
        and durable_prop.chosen_patch_sha256 == patch_sha256
        and durable_rev is not None
        and durable_rev.status == "recovery_pending"
        and durable_rev.consent_id == consent_id
        and durable_booking is not None
    ):
        return "not_committed", durable_prop, durable_booking, durable_rev

    if (
        durable_prop is not None
        and durable_prop.status == ProposalStatus.APPLY_FAILED
        and not durable_prop.applied
        and (durable_rev is None or durable_rev.status == "rolled_back")
        and durable_booking is not None
    ):
        return "already_failed", durable_prop, durable_booking, durable_rev

    return "inconsistent", durable_prop, durable_booking, durable_rev


def _verify_booking_runtime_consistent(rt: StationRuntime, booking_id: str) -> bool:
    """Confirm durable booking and live physical session agree before clearing recovery barrier (B01a)."""
    live_booking = repository.get_booking(booking_id)
    session = rt.simulator.queue.sessions.get(booking_id)
    occupied_ids = set(rt.simulator.queue.occupied.values())
    if live_booking is None or live_booking.status not in ACTIVE_BOOKING_STATUSES:
        return (session is None or session.state in {"NOT_ARRIVED", "DEPARTED"}) and booking_id not in occupied_ids
    if session is None or session.state == "DEPARTED":
        return False
    return (
        session.vehicle.departure == rt.simulator.minute_of(live_booking.request.deadline)
        and abs(session.vehicle.target - live_booking.request.soc_target / 100.0) <= 1e-6
        and session.vehicle.zone == live_booking.request.zone
        and abs(session.vehicle.max_kw - live_booking.max_charge_power_kw) <= 1e-6
    )


def _sync_runtime_to_durable_booking(
    rt: StationRuntime,
    durable_booking: Booking,
    *,
    now: datetime,
    pre_booking: Booking | None = None,
    pre_physics_seed: object | None = None,
    post_revise_state_version: int | None = None,
    reason_detail: str = "negotiation_recovery",
) -> _RuntimeSyncOutcome:
    """Align live runtime simulator & durable terminal state without rewinding time/history (B01/B01a).

    - Exact seed rollback is used ONLY when simulator `state_version` has not advanced and no newer
      booking mutation occurred.
    - Terminal bookings (`CANCELLED`/`COMPLETED`), already-`DEPARTED` sessions, and active bookings
      whose durable deadline is at or before `now` (or arrival) are settled cleanly through
      `HybridStation.remove_vehicle()` + durable `COMPLETED` without calling `revise_vehicle_commitment()`
      with an illegal past deadline and without loosening simulator guards.
    - Active bookings whose durable deadline remains strictly in the future use the shared R02
      `revise_vehicle_commitment()` primitive.
    """
    booking_id = durable_booking.booking_id
    session = rt.simulator.queue.sessions.get(booking_id)

    # 1. Exact zero-drift rollback when nothing advanced since revise_vehicle_commitment.
    if (
        pre_physics_seed is not None
        and post_revise_state_version is not None
        and int(rt.simulator.kernel.state_version) == post_revise_state_version
        and durable_booking.status in ACTIVE_BOOKING_STATUSES
        and (pre_booking is None or durable_booking.request == pre_booking.request)
    ):
        rt.simulator.restore_from_physics_seed(pre_physics_seed)
        if rt.store.get_booking(booking_id) != durable_booking:
            rt.store.save_booking(durable_booking)
        return _RuntimeSyncOutcome(events=(), durable_booking=durable_booking, mode="exact_seed_restored")

    # 2. Durable booking already terminal (e.g. CANCELLED or COMPLETED via newer decision) -> preserve it.
    if durable_booking.status not in ACTIVE_BOOKING_STATUSES:
        evts: tuple[StationEvent, ...] = ()
        if session is not None and session.state != "DEPARTED":
            raw_evts = rt.simulator.remove_vehicle(booking_id)
            evts = (
                tuple(e.model_copy(update={"detail": f"{reason_detail}:terminal_booking"}) for e in raw_evts)
                if raw_evts
                else (
                    StationEvent(
                        type=EventType.REPLAN_REQUESTED,
                        occurred_at=now,
                        booking_id=booking_id,
                        detail=f"{reason_detail}:terminal_booking",
                    ),
                )
            )
        if rt.store.get_booking(booking_id) != durable_booking:
            rt.store.save_booking(durable_booking)
        return _RuntimeSyncOutcome(events=evts, durable_booking=durable_booking, mode="settled_terminal_booking")

    # 3. Physical session already DEPARTED -> never resurrect; settle active durable booking to COMPLETED.
    if session is not None and session.state == "DEPARTED":
        settled = durable_booking.model_copy(update={"status": BookingStatus.COMPLETED, "connector_id": None})
        repository.save_booking(settled)
        if rt.store.get_booking(booking_id) != settled:
            rt.store.save_booking(settled)
        rt.booking_version += 1
        ev = StationEvent(
            type=EventType.REPLAN_REQUESTED,
            occurred_at=now,
            booking_id=booking_id,
            detail=f"{reason_detail}:already_departed",
        )
        return _RuntimeSyncOutcome(
            events=(ev,), durable_booking=settled, mode="settled_already_departed", booking_mutated=True
        )

    # 4. Durable deadline has passed (or <= arrival) -> settle cleanly via official withdraw, never past revise.
    now_min = int(rt.simulator.minute)
    durable_dep_min = int(rt.simulator.minute_of(durable_booking.request.deadline))
    min_valid_dep = max(now_min, int(session.vehicle.arrival)) if session is not None else now_min
    if durable_dep_min <= min_valid_dep:
        raw_evts = rt.simulator.remove_vehicle(booking_id) if session is not None else []
        settled = durable_booking.model_copy(update={"status": BookingStatus.COMPLETED, "connector_id": None})
        repository.save_booking(settled)
        if rt.store.get_booking(booking_id) != settled:
            rt.store.save_booking(settled)
        rt.booking_version += 1
        evts = (
            tuple(e.model_copy(update={"detail": f"{reason_detail}:past_deadline"}) for e in raw_evts)
            if raw_evts
            else (
                StationEvent(
                    type=EventType.REPLAN_REQUESTED,
                    occurred_at=now,
                    booking_id=booking_id,
                    detail=f"{reason_detail}:past_deadline",
                ),
            )
        )
        return _RuntimeSyncOutcome(
            events=evts, durable_booking=settled, mode="settled_past_deadline", booking_mutated=True
        )

    # 5. Durable booking is active with a strictly future deadline -> align simulator via shared R02 primitive.
    if session is None:
        raw_evts = rt.simulator.upsert_vehicle(visit_of(durable_booking, now))
        if rt.store.get_booking(booking_id) != durable_booking:
            rt.store.save_booking(durable_booking)
        return _RuntimeSyncOutcome(events=tuple(raw_evts), durable_booking=durable_booking, mode="revised_active")

    same_dep = session.vehicle.departure == durable_dep_min
    same_target = abs(session.vehicle.target - durable_booking.request.soc_target / 100.0) <= 1e-6
    same_zone = session.vehicle.zone == durable_booking.request.zone
    same_kw = abs(session.vehicle.max_kw - durable_booking.max_charge_power_kw) <= 1e-6
    if same_dep and same_target and same_zone and same_kw:
        if rt.store.get_booking(booking_id) != durable_booking:
            rt.store.save_booking(durable_booking)
        return _RuntimeSyncOutcome(events=(), durable_booking=durable_booking, mode="already_aligned")

    if same_zone and same_kw:
        change_ev = rt.simulator.revise_vehicle_commitment(
            booking_id,
            target=durable_booking.request.soc_target / 100.0,
            deadline=durable_booking.request.deadline,
            required_output_kwh=durable_booking.energy.grid_energy_kwh,
        )
        if rt.store.get_booking(booking_id) != durable_booking:
            rt.store.save_booking(durable_booking)
        return _RuntimeSyncOutcome(events=(change_ev,), durable_booking=durable_booking, mode="revised_active")

    raw_evts = rt.simulator.upsert_vehicle(visit_of(durable_booking, now))
    if rt.store.get_booking(booking_id) != durable_booking:
        rt.store.save_booking(durable_booking)
    return _RuntimeSyncOutcome(events=tuple(raw_evts), durable_booking=durable_booking, mode="revised_active")


def _uncommitted_recovery_reason(mode: str) -> str:
    if mode == "settled_past_deadline":
        return "reconciled_uncommitted_tx2_past_deadline"
    if mode == "settled_already_departed":
        return "reconciled_uncommitted_tx2_already_departed"
    if mode == "settled_terminal_booking":
        return "reconciled_uncommitted_tx2_terminal_booking"
    return "reconciled_uncommitted_tx2"


async def _emit_proposal_notification(rt: StationRuntime, proposal: ProposalRecord, *, now: datetime) -> None:
    """Emit resident notification strictly AFTER durable proposal persistence."""
    conflict = proposal.conflict
    has_options = bool(proposal.options)
    shortfall = conflict.effective.shortfall_kwh
    shortfall_text = f"{shortfall:.2f} kWh" if shortfall is not None else "chưa đủ năng lượng"
    note = Notification(
        notification_id=f"neg-{uuid4().hex[:28]}",
        kind=NotificationKind.APPROVAL_REQUEST if has_options else NotificationKind.INFO,
        title=(
            "Đề xuất điều chỉnh lịch sạc do xung đột công suất"
            if has_options
            else "Cảnh báo nguy cơ thiếu pin trước hạn lấy xe"
        ),
        body=(
            f"Dự báo lịch sạc {conflict.booking_id} có thể thiếu khoảng {shortfall_text} vào hạn hiện tại. "
            f"Có {len(proposal.options)} phương án đã kiểm chứng để bạn lựa chọn."
            if has_options
            else f"Dự báo lịch sạc {conflict.booking_id} có thể thiếu khoảng {shortfall_text} vào hạn hiện tại. "
            "Chưa tìm được phương án tự động trong phạm vi hiện tại."
        ),
        created_at=now,
        approval_id=None,
        proposal_id=proposal.proposal_id,
    )
    rt.store.add_notification(conflict.owner_id, note)
    await rt.sinks.notify(
        WsMessage(type=WsMessageType.NOTIFICATION, payload=note.model_dump(mode="json"), sent_at=now),
        conflict.owner_id,
    )


async def _emit_applied_notification(
    rt: StationRuntime, booking: Booking, proposal: ProposalRecord, now: datetime
) -> None:
    note = Notification(
        notification_id=f"rev-{uuid4().hex[:28]}",
        kind=NotificationKind.SCHEDULE_CHANGED,
        title="Đã áp dụng điều chỉnh lịch sạc",
        body=(
            f"Lịch sạc {booking.booking_id} đã cập nhật mục tiêu {booking.request.soc_target:g}% "
            f"trước {booking.request.deadline.astimezone(ZoneInfo(rt.config.timezone)).strftime('%H:%M')}."
        ),
        created_at=now,
        approval_id=None,
        proposal_id=proposal.proposal_id,
    )
    rt.store.add_notification(booking.resident_id, note)
    await rt.sinks.notify(
        WsMessage(type=WsMessageType.NOTIFICATION, payload=note.model_dump(mode="json"), sent_at=now),
        booking.resident_id,
    )


# ---- Bounded Coordinator & Anti-Spam Persistence (R03 / C10 / B02 / B03) -----------------


@dataclass
class _NegotiationJob:
    job_id: str
    station_id: str
    booking_id: str
    booking_version: int
    state_version: int
    runtime: StationRuntime
    config: NegotiationConfig
    trigger: StationEvent | None
    future: asyncio.Future[ConflictScanResult]
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    started: bool = False
    done: bool = False


class NegotiationCoordinator:
    """Bounded single-worker negotiation job coordinator with per-booking coalescing (R03)."""

    def __init__(
        self,
        *,
        config: NegotiationConfig | None = None,
        max_queued: int | None = None,
        max_retained: int | None = None,
    ) -> None:
        self._config = config
        cfg = self._effective_config()
        self._max_queued = cfg.max_queued_jobs if max_queued is None else max_queued
        self._max_retained = cfg.max_retained_jobs if max_retained is None else max_retained
        if not 1 <= self._max_queued < self._max_retained:
            raise ValueError("Invalid negotiation coordinator queue bounds")
        self._loop: asyncio.AbstractEventLoop | None = None
        self._jobs: dict[str, _NegotiationJob] = {}
        self._queue: deque[str] = deque()
        self._inflight_by_key: dict[tuple[str, str], str] = {}
        self._worker: asyncio.Task[None] | None = None
        self._active_job_id: str | None = None
        self._closed = False

    def _effective_config(self) -> NegotiationConfig:
        return self._config or load_negotiation_config()

    def _bind_loop(self) -> asyncio.AbstractEventLoop:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        if self._loop is not loop:
            raise RuntimeError("NegotiationCoordinator is owned by one event loop")
        return loop

    def _purge_completed(self) -> None:
        if len(self._jobs) < self._max_retained:
            return
        completed = [jid for jid, job in self._jobs.items() if job.done]
        for jid in completed:
            self._jobs.pop(jid, None)
            if len(self._jobs) < self._max_retained:
                break

    @staticmethod
    def _deferred(outcome: ScanOutcome, reason: str, started: float) -> ConflictScanResult:
        return ConflictScanResult(
            outcome=outcome,
            skip_reason=reason,
            latency_ms=(perf_counter() - started) * 1000,
        )

    def _resolve_job(self, job: _NegotiationJob, result: ConflictScanResult) -> None:
        job.done = True
        key = (job.station_id, job.booking_id)
        if self._inflight_by_key.get(key) == job.job_id:
            self._inflight_by_key.pop(key, None)
        if not job.future.done():
            job.future.set_result(result)

    def submit_scan(
        self,
        rt: StationRuntime,
        booking_id: str,
        *,
        config: NegotiationConfig | None = None,
        trigger: StationEvent | None = None,
    ) -> tuple[asyncio.Future[ConflictScanResult], bool]:
        """Submit or coalesce a bounded scan job; never raises raw capacity errors."""
        started = perf_counter()
        loop = self._bind_loop()
        cfg = config or self._effective_config()
        if self._closed:
            fut = loop.create_future()
            fut.set_result(self._deferred(ScanOutcome.CANCELLED, "coordinator_closed", started))
            return fut, False
        if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
            fut = loop.create_future()
            fut.set_result(self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_recovery_pending", started))
            return fut, False
        if (
            rt.has_pending_safety()
            or booking_id in rt.safety_hold_booking_ids
            or (trigger is not None and trigger.type == EventType.HARD_LIMIT_VIOLATED)
        ):
            fut = loop.create_future()
            fut.set_result(self._deferred(ScanOutcome.DEFERRED_SAFETY, "safety_pending", started))
            return fut, False
        if rt.plan is None:
            fut = loop.create_future()
            fut.set_result(
                self._deferred(ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE, "tier_1_plan_unavailable", started)
            )
            return fut, False

        key = (rt.config.station_id, booking_id)
        booking_version = int(rt.booking_version)
        state_version = int(rt.simulator.kernel.state_version)
        existing_id = self._inflight_by_key.get(key)
        if existing_id is not None:
            existing = self._jobs.get(existing_id)
            if existing is not None and not existing.done and not existing.cancel_event.is_set():
                if (existing.booking_version, existing.state_version) == (booking_version, state_version):
                    return existing.future, True
                # Newer station state supersedes an older queued or running scan.
                existing.cancel_event.set()
                if not existing.started and existing_id in self._queue:
                    self._queue.remove(existing_id)
                    self._resolve_job(
                        existing, self._deferred(ScanOutcome.CANCELLED, "superseded_by_newer_state", started)
                    )

        self._purge_completed()
        if len(self._queue) >= self._max_queued or len(self._jobs) >= self._max_retained:
            fut = loop.create_future()
            fut.set_result(self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_queue_full", started))
            return fut, False

        job_id = f"negjob-{uuid4().hex[:16]}"
        job = _NegotiationJob(
            job_id=job_id,
            station_id=rt.config.station_id,
            booking_id=booking_id,
            booking_version=booking_version,
            state_version=state_version,
            runtime=rt,
            config=cfg,
            trigger=trigger,
            future=loop.create_future(),
        )
        self._jobs[job_id] = job
        self._inflight_by_key[key] = job_id
        self._queue.append(job_id)
        if self._worker is None or self._worker.done():
            self._worker = loop.create_task(self._consume())
        return job.future, False

    async def run_scan(
        self,
        rt: StationRuntime,
        booking_id: str,
        *,
        config: NegotiationConfig | None = None,
        trigger: StationEvent | None = None,
    ) -> ConflictScanResult:
        """Await a coalesced, bounded scan + durable persistence."""
        future, _ = self.submit_scan(rt, booking_id, config=config, trigger=trigger)
        return await asyncio.shield(future)

    def on_replan_completed(self, rt: StationRuntime, event: StationEvent) -> int:
        """Post Tier-1 replan trigger hook: enqueue bounded background scans for active bookings."""
        if (
            self._closed
            or rt.negotiation_recovery_blocked
            or rt.unresolved_negotiation_applies
            or event.type not in TRIGGER_EVENTS
            or rt.has_pending_safety()
            or rt.plan is None
        ):
            return 0
        try:
            self._bind_loop()
        except RuntimeError:
            return 0
        scheduled = 0
        for booking in rt.store.active_bookings():
            if booking.service_class == ServiceClass.BEST_EFFORT or booking.booking_id in rt.safety_hold_booking_ids:
                continue
            _, coalesced = self.submit_scan(rt, booking.booking_id, trigger=event)
            if not coalesced:
                scheduled += 1
        return scheduled

    async def _execute_job(self, job: _NegotiationJob) -> ConflictScanResult:
        started = perf_counter()
        rt = job.runtime
        cfg = job.config
        booking_id = job.booking_id

        if job.cancel_event.is_set():
            return self._deferred(ScanOutcome.CANCELLED, "cancelled_before_start", started)
        if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_recovery_pending", started)
        if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
            return self._deferred(ScanOutcome.DEFERRED_SAFETY, "safety_pending", started)

        # Ensure interrupted crash recovery is resolved before creating new proposals.
        try:
            if repository.list_recovery_required_proposals(station_id=rt.config.station_id):
                await reconcile_pending_negotiations(rt)
        except Exception:
            logger.exception("negotiation_scan_recovery_failed booking_id=%s", booking_id)
            rt.negotiation_recovery_blocked = True
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_recovery_pending", started)

        if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_recovery_pending", started)

        now_before = rt.simulator.now
        repository.expire_overdue_negotiation_proposals(now_before, booking_id=booking_id)
        active = repository.get_active_negotiation_proposal(booking_id)
        if active is not None and active.status == ProposalStatus.APPROVED:
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "approval_in_progress", started)

        # Sandbox rollout runs completely OUTSIDE live/DB locks.
        try:
            scan = await scan_and_propose_negotiations(
                rt,
                booking_id,
                config=cfg,
                trigger=job.trigger,
                cancel_event=job.cancel_event,
            )
        except RuntimeError as exc:
            if "capacity exhausted" in str(exc).lower():
                return self._deferred(ScanOutcome.DEFERRED_BUSY, "sandbox_capacity_busy", started)
            logger.exception("negotiation_scan_runtime_error booking_id=%s", booking_id)
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "scan_runtime_error", started)
        except Exception:
            logger.exception("negotiation_scan_failed booking_id=%s", booking_id)
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "scan_execution_failed", started)

        if scan.outcome != ScanOutcome.CONFIRMED or scan.proposal is None:
            return scan

        # B03: Atomic persistence boundary under canonical booking_lock -> decision_lock()
        # (pauses read-driven clock; never holds locks during rollout or notification).
        persist_outcome: repository.PersistProposalOutcome
        persisted: ProposalRecord
        now: datetime
        async with rt.booking_lock:
            async with rt.decision_lock():
                if job.cancel_event.is_set():
                    return self._deferred(ScanOutcome.CANCELLED, "cancelled_before_persist", started)
                if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
                    return self._deferred(ScanOutcome.DEFERRED_BUSY, "negotiation_recovery_pending", started)
                if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
                    return self._deferred(ScanOutcome.DEFERRED_SAFETY, "safety_pending_before_persist", started)

                provenance = scan.proposal.conflict.provenance
                live_booking = repository.get_booking(booking_id)

                # Re-verify live clock, state/booking versions, and safety immediately before persist.
                now = rt.simulator.now
                if (
                    rt.booking_version != provenance.booking_version
                    or rt.simulator.kernel.state_version != provenance.state_version
                    or now != provenance.as_of
                ):
                    return self._deferred(ScanOutcome.DEFERRED_STALE, "live_state_changed_during_scan", started)
                if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
                    return self._deferred(ScanOutcome.DEFERRED_SAFETY, "safety_pending_before_persist", started)
                if (
                    live_booking is None
                    or live_booking.resident_id != scan.proposal.conflict.owner_id
                    or live_booking.status not in ACTIVE_BOOKING_STATUSES
                    or live_booking.request.soc_target != scan.proposal.conflict.effective.target_soc_pct
                    or live_booking.request.deadline != scan.proposal.conflict.effective.deadline
                ):
                    return self._deferred(ScanOutcome.DEFERRED_STALE, "booking_changed_during_scan", started)

                live_fingerprint = subject_commitment_fingerprint(live_booking)
                if (
                    scan.proposal.subject_fingerprint is not None
                    and live_fingerprint != scan.proposal.subject_fingerprint
                ):
                    return self._deferred(
                        ScanOutcome.DEFERRED_STALE, "booking_constraints_changed_during_scan", started
                    )
                if now >= scan.proposal.expires_at:
                    return self._deferred(ScanOutcome.DEFERRED_STALE, "proposal_expired_before_persist", started)

                proposal_to_persist = (
                    scan.proposal
                    if scan.proposal.subject_fingerprint is not None
                    else scan.proposal.model_copy(update={"subject_fingerprint": live_fingerprint})
                )
                persist_outcome, persisted = repository.persist_negotiation_proposal(
                    proposal_to_persist,
                    now=now,
                    cooldown_minutes=cfg.cooldown_minutes,
                    deterioration_kwh=cfg.deterioration_kwh,
                )

        if persist_outcome == "blocked_approved":
            return self._deferred(ScanOutcome.DEFERRED_BUSY, "approval_in_progress", started)
        if persist_outcome == "stale_conflict":
            return self._deferred(ScanOutcome.DEFERRED_STALE, "proposal_state_changed_before_persist", started)
        if persist_outcome == "cooldown":
            return self._deferred(ScanOutcome.DEFERRED_COOLDOWN, "cooldown_active", started)
        if persist_outcome == "kept_existing":
            return scan.model_copy(
                update={
                    "outcome": ScanOutcome.DEFERRED_COOLDOWN,
                    "proposal": persisted,
                    "skip_reason": "active_proposal_exists",
                    "latency_ms": (perf_counter() - started) * 1000,
                }
            )

        # Persist succeeded ("created" or "superseded") -> emit notification outside locks.
        try:
            await _emit_proposal_notification(rt, persisted, now=now)
        except Exception:
            logger.exception("negotiation_notification_failed proposal_id=%s", persisted.proposal_id)

        return scan.model_copy(update={"proposal": persisted, "latency_ms": (perf_counter() - started) * 1000})

    async def _consume(self) -> None:
        while self._queue:
            job_id = self._queue.popleft()
            job = self._jobs.get(job_id)
            if job is None or job.done:
                continue
            job.started = True
            self._active_job_id = job_id
            started = perf_counter()
            try:
                result = await self._execute_job(job)
            except asyncio.CancelledError:
                self._resolve_job(job, self._deferred(ScanOutcome.CANCELLED, "worker_cancelled", started))
                raise
            except Exception:
                logger.exception("negotiation_worker_error job_id=%s", job_id)
                self._resolve_job(job, self._deferred(ScanOutcome.DEFERRED_BUSY, "worker_error", started))
            else:
                self._resolve_job(job, result)
            finally:
                self._active_job_id = None

    async def close(self) -> None:
        self._closed = True
        started = perf_counter()
        while self._queue:
            job_id = self._queue.popleft()
            job = self._jobs.get(job_id)
            if job is not None and not job.done:
                job.cancel_event.set()
                self._resolve_job(job, self._deferred(ScanOutcome.CANCELLED, "coordinator_closed", started))
        if self._active_job_id is not None:
            active = self._jobs.get(self._active_job_id)
            if active is not None:
                active.cancel_event.set()
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
            self._worker = None


# ---- Read / List / Expire / Reconcile Lifecycle Services --------------------------------


def expire_overdue_proposals(rt: StationRuntime | None = None) -> list[ProposalRecord]:
    """Expire overdue PROPOSED proposals using authoritative station clock."""
    rt = rt or get_runtime()
    return repository.expire_overdue_negotiation_proposals(rt.simulator.now)


def _decision_now(rt: StationRuntime) -> datetime:
    """Use the same minute boundary as advance_clock, even when read-driven stepping is paused."""
    with rt._clock_lock:
        station_now = rt.simulator.now
        elapsed_minutes = (rt.clock() - station_now).total_seconds() // 60
        return station_now + timedelta(minutes=max(0, elapsed_minutes))


def _sync_runtime_clock(rt: StationRuntime, *, for_decision: bool = False) -> datetime:
    """Advance outside the decision lock. Mutation callers need a current, unpaused station."""
    with rt._clock_lock:
        if for_decision and rt._read_clock_paused:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Đồng hồ trạm đang tạm dừng để xử lý sự kiện")
        try:
            rt.sync_clock()
            return _decision_now(rt)
        except Exception as exc:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Không thể đồng bộ đồng hồ trạm") from exc


def _check_expiry(proposal: ProposalRecord, now: datetime) -> None:
    if proposal.status == ProposalStatus.PROPOSED and now >= proposal.expires_at:
        repository.expire_overdue_negotiation_proposals(now, booking_id=proposal.conflict.booking_id)
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Đề xuất thương lượng đã hết hạn")


def _snapshot_is_current(rt: StationRuntime, snapshot: CapturedSnapshot, now: datetime) -> bool:
    """Check inside decision_lock, which prevents read-side changes while committing."""
    envelope = snapshot.envelope
    booking_ids = {b.booking_id for b in snapshot.known_bookings}
    outbox = tuple(
        event.event_id
        for event in rt.inspect_ordinary_outbox()
        if event.booking_id is None
        or event.booking_id in booking_ids
        or event.type in (EventType.CONNECTOR_FAULT, EventType.CONNECTOR_RESTORED)
    )
    return (
        now == rt.simulator.now == envelope.as_of
        and rt.booking_version == envelope.booking_version
        and rt.simulator.kernel.state_version == envelope.state_version
        and (rt.plan.version if rt.plan is not None else None) == envelope.plan_version
        and outbox == tuple(event.event_id for event in snapshot.ordinary_outbox_events)
        and tuple(sorted(rt.store.pending_approvals(), key=lambda item: item.approval_id)) == snapshot.pending_approvals
    )


def list_resident_proposals(
    resident_id: str,
    *,
    rt: StationRuntime | None = None,
    status: ProposalStatus | None = None,
) -> list[ResidentProposal]:
    rt = rt or get_runtime()
    now = _sync_runtime_clock(rt)
    repository.expire_overdue_negotiation_proposals(now)
    actor = ActorContext(actor_id=resident_id, station_id=rt.config.station_id, role=Role.RESIDENT)
    rows = repository.list_negotiation_proposals(owner_id=resident_id, station_id=rt.config.station_id, status=status)
    return [project_proposal_for_resident(row, actor) for row in rows]


def get_resident_proposal(
    proposal_id: str,
    resident_id: str,
    *,
    rt: StationRuntime | None = None,
) -> ResidentProposal:
    rt = rt or get_runtime()
    now = _sync_runtime_clock(rt)
    repository.expire_overdue_negotiation_proposals(now)
    proposal = repository.get_negotiation_proposal(proposal_id)
    if (
        proposal is None
        or proposal.conflict.owner_id != resident_id
        or proposal.conflict.station_id != rt.config.station_id
    ):
        raise _proposal_not_found()
    actor = ActorContext(actor_id=resident_id, station_id=rt.config.station_id, role=Role.RESIDENT)
    return project_proposal_for_resident(proposal, actor)


def list_operator_proposals(
    operator_id: str,
    *,
    rt: StationRuntime | None = None,
    status: ProposalStatus | None = None,
) -> list[OperatorProposal]:
    rt = rt or get_runtime()
    repository.expire_overdue_negotiation_proposals(rt.simulator.now)
    actor = ActorContext(actor_id=operator_id, station_id=rt.config.station_id, role=Role.OPERATOR)
    rows = repository.list_negotiation_proposals(station_id=rt.config.station_id, status=status)
    return [project_proposal_for_operator(row, actor) for row in rows]


def get_operator_proposal(
    proposal_id: str,
    operator_id: str,
    *,
    rt: StationRuntime | None = None,
) -> OperatorProposal:
    rt = rt or get_runtime()
    repository.expire_overdue_negotiation_proposals(rt.simulator.now)
    proposal = repository.get_negotiation_proposal(proposal_id)
    if proposal is None or proposal.conflict.station_id != rt.config.station_id:
        raise _proposal_not_found()
    actor = ActorContext(actor_id=operator_id, station_id=rt.config.station_id, role=Role.OPERATOR)
    return project_proposal_for_operator(proposal, actor)


async def reconcile_pending_negotiations(
    rt: StationRuntime | None = None,
    *,
    include_all_approved: bool = False,
) -> list[ProposalRecord]:
    """Resolve proposals stuck in APPROVED / recovery_required or ambiguous in-process Tx2 applies (B01).

    Fail-closed on DB errors or contradictory durable records (leaves `rt.negotiation_recovery_blocked = True`
    without affecting safety core); clears the recovery barrier only once all pending states are confirmed.
    """
    rt = rt or get_runtime()
    station_id = rt.config.station_id
    pending_db = repository.list_recovery_required_proposals(
        station_id=station_id, include_all_approved=include_all_approved
    )
    if not pending_db and not rt.unresolved_negotiation_applies:
        rt.negotiation_recovery_blocked = False
        return []

    reconciled: list[ProposalRecord] = []
    events_to_replan: list[StationEvent] = []
    unresolved_conflict = False

    async with rt.booking_lock:
        async with rt.decision_lock():
            now = rt.simulator.now

            # 1. Reconcile in-process ambiguous Tx2 applies first.
            for pid, raw_entry in list(rt.unresolved_negotiation_applies.items()):
                if not isinstance(raw_entry, _UnresolvedApply):
                    rt.unresolved_negotiation_applies.pop(pid, None)
                    continue
                entry = raw_entry
                state, durable_prop, durable_booking, durable_rev = _inspect_durable_apply_state(
                    proposal_id=entry.proposal_id,
                    booking_id=entry.booking_id,
                    revision_id=entry.revision_id,
                    consent_id=entry.consent_id,
                    option_id=entry.option_id,
                    patch_sha256=entry.patch_sha256,
                    pre_booking=entry.pre_booking,
                    final_booking=entry.final_booking,
                )
                if state == "committed" and durable_prop is not None and durable_booking is not None:
                    sync_out = _sync_runtime_to_durable_booking(
                        rt,
                        durable_booking,
                        now=now,
                        reason_detail="reconciled_committed_tx2",
                    )
                    rt.booking_version = max(rt.booking_version, entry.post_booking_version)
                    if sync_out.events:
                        rt.queue_events(list(sync_out.events))
                        events_to_replan.extend(sync_out.events)
                        entry.replan_dispatched = True
                    elif not entry.replan_dispatched:
                        rt.queue_events([entry.change_event])
                        events_to_replan.append(entry.change_event)
                        entry.replan_dispatched = True
                    if _verify_booking_runtime_consistent(rt, entry.booking_id):
                        rt.unresolved_negotiation_applies.pop(pid, None)
                        reconciled.append(durable_prop)
                    else:
                        unresolved_conflict = True
                elif state == "not_committed" and durable_prop is not None and durable_booking is not None:
                    sync_out = _sync_runtime_to_durable_booking(
                        rt,
                        durable_booking,
                        now=now,
                        pre_booking=entry.pre_booking,
                        pre_physics_seed=entry.pre_physics_seed,
                        post_revise_state_version=entry.post_revise_state_version,
                        reason_detail="reconciled_uncommitted_tx2",
                    )
                    if sync_out.events:
                        rt.queue_events(list(sync_out.events))
                        events_to_replan.extend(sync_out.events)
                    fail_reason = _uncommitted_recovery_reason(sync_out.mode)
                    failed = durable_prop.model_copy(
                        update={
                            "status": ProposalStatus.APPLY_FAILED,
                            "updated_at": now,
                            "recovery_required": False,
                            "apply_failure_reason": fail_reason,
                            "status_reason": fail_reason,
                        }
                    )
                    rev_rb = durable_rev.model_copy(update={"status": "rolled_back"}) if durable_rev else None
                    transitioned, current = repository.fail_negotiation_apply(failed, rev_rb)
                    if (
                        (transitioned and current is not None)
                        or (current is not None and current.status == ProposalStatus.APPLY_FAILED)
                    ) and _verify_booking_runtime_consistent(rt, entry.booking_id):
                        rt.unresolved_negotiation_applies.pop(pid, None)
                        reconciled.append(current)
                    else:
                        unresolved_conflict = True
                elif state == "already_failed" and durable_booking is not None:
                    sync_out = _sync_runtime_to_durable_booking(
                        rt,
                        durable_booking,
                        now=now,
                        pre_booking=entry.pre_booking,
                        pre_physics_seed=entry.pre_physics_seed,
                        post_revise_state_version=entry.post_revise_state_version,
                        reason_detail="reconciled_already_failed",
                    )
                    if sync_out.events:
                        rt.queue_events(list(sync_out.events))
                        events_to_replan.extend(sync_out.events)
                    if _verify_booking_runtime_consistent(rt, entry.booking_id):
                        rt.unresolved_negotiation_applies.pop(pid, None)
                        if durable_prop is not None:
                            reconciled.append(durable_prop)
                    else:
                        unresolved_conflict = True
                else:
                    unresolved_conflict = True

            # 2. Reconcile any durable APPROVED / recovery_required proposals (e.g. after restart, B01b).
            # Tx2 is a single atomic SQL transaction: an APPROVED + recovery_pending pair proves Tx2 did NOT
            # commit, so startup recovery NEVER promotes it to APPLIED based on current booking target/deadline
            # (which may have been changed independently via FR8).
            for proposal in repository.list_recovery_required_proposals(
                station_id=station_id, include_all_approved=include_all_approved
            ):
                if proposal.proposal_id in rt.unresolved_negotiation_applies:
                    continue
                if proposal.status != ProposalStatus.APPROVED:
                    # Contradictory: non-APPROVED row marked recovery_required cannot be silently cleared.
                    unresolved_conflict = True
                    continue
                revisions = repository.list_vehicle_revisions(proposal_id=proposal.proposal_id)
                if any(r.status == "applied" for r in revisions):
                    # Contradictory: proposal still APPROVED while a revision record claims applied -> fail closed.
                    unresolved_conflict = True
                    continue
                pending_rev = next((r for r in revisions if r.status == "recovery_pending"), None)
                booking = repository.get_booking(proposal.conflict.booking_id)

                sync_mode = "already_aligned"
                if booking is not None:
                    sync_out = _sync_runtime_to_durable_booking(
                        rt, booking, now=now, reason_detail="reconciled_interrupted_apply"
                    )
                    sync_mode = sync_out.mode
                    if sync_out.events:
                        rt.queue_events(list(sync_out.events))
                        events_to_replan.extend(sync_out.events)
                fail_reason = (
                    f"reconciled_interrupted_apply:{sync_mode}"
                    if sync_mode in {"settled_past_deadline", "settled_already_departed", "settled_terminal_booking"}
                    else "reconciled_interrupted_apply"
                )
                failed = proposal.model_copy(
                    update={
                        "status": ProposalStatus.APPLY_FAILED,
                        "updated_at": now,
                        "recovery_required": False,
                        "apply_failure_reason": fail_reason,
                        "status_reason": fail_reason,
                    }
                )
                rev_rb = pending_rev.model_copy(update={"status": "rolled_back"}) if pending_rev is not None else None
                transitioned, current = repository.fail_negotiation_apply(failed, rev_rb)
                if transitioned and current is not None:
                    if _verify_booking_runtime_consistent(rt, proposal.conflict.booking_id):
                        reconciled.append(current)
                    else:
                        unresolved_conflict = True
                elif current is not None and current.status == ProposalStatus.APPLIED and booking is not None:
                    sync_out = _sync_runtime_to_durable_booking(
                        rt, booking, now=now, reason_detail="reconciled_applied"
                    )
                    if sync_out.events:
                        rt.queue_events(list(sync_out.events))
                        events_to_replan.extend(sync_out.events)
                    if _verify_booking_runtime_consistent(rt, booking.booking_id):
                        reconciled.append(current)
                    else:
                        unresolved_conflict = True
                else:
                    unresolved_conflict = True

    if events_to_replan:
        unique_events = list({ev.event_id: ev for ev in events_to_replan}.values())
        await control_loop.on_event(unique_events[-1], rt, batch=tuple(unique_events[:-1]))

    if unresolved_conflict or rt.unresolved_negotiation_applies:
        rt.negotiation_recovery_blocked = True
        raise DomainError(
            ErrorCode.DATABASE_UNAVAILABLE,
            "Phát hiện trạng thái đối chiếu CSDL chưa nhất quán — tạm khoá thương lượng cho đến khi xử lý",
        )

    rt.negotiation_recovery_blocked = False
    return reconciled


# ---- Reject & Safe Apply (R02 / R04 / Gate B / B01 / B04) -------------------------------


async def _ensure_reconciled(rt: StationRuntime, *, station_id: str) -> None:
    """Reconcile any pending/unresolved recovery state before handling resident decisions (B01)."""
    try:
        needs = (
            rt.negotiation_recovery_blocked
            or bool(rt.unresolved_negotiation_applies)
            or bool(repository.list_recovery_required_proposals(station_id=station_id))
        )
        if needs:
            await reconcile_pending_negotiations(rt)
    except DomainError:
        raise
    except Exception as exc:
        rt.negotiation_recovery_blocked = True
        raise DomainError(
            ErrorCode.DATABASE_UNAVAILABLE,
            "Không thể kết nối CSDL để đối chiếu trạng thái thương lượng — tạm khoá xử lý",
        ) from exc


def _replay_decision(
    consent: NegotiationConsentRecord,
    rt: StationRuntime,
    resident_id: str,
) -> ResidentProposalActionResult:
    proposal = repository.get_negotiation_proposal(consent.proposal_id)
    if (
        proposal is None
        or proposal.conflict.owner_id != resident_id
        or proposal.conflict.station_id != rt.config.station_id
    ):
        raise _proposal_not_found()
    if proposal.status == ProposalStatus.APPLY_FAILED:
        raise DomainError(
            ErrorCode.PROPOSAL_EXPIRED,
            "Lần áp dụng trước với Idempotency-Key này đã thất bại — vui lòng sử dụng đề xuất mới",
        )
    if proposal.status == ProposalStatus.APPROVED:
        raise DomainError(ErrorCode.COPILOT_NOT_READY, "Yêu cầu đang được xử lý hoặc chờ khôi phục")
    booking = repository.get_booking(proposal.conflict.booking_id)
    if booking is None:
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy lịch sạc tương ứng")

    current_live = _commitment(booking)
    if consent.decision == "approve" and proposal.status == ProposalStatus.APPLIED:
        revisions = repository.list_vehicle_revisions(proposal_id=proposal.proposal_id)
        matched_rev = next(
            (r for r in revisions if r.consent_id == consent.consent_id and r.status == "applied"),
            next((r for r in revisions if r.status == "applied"), None),
        )
        if matched_rev is not None:
            historical_effective = matched_rev.revised
            historical_original = matched_rev.original
        else:
            chosen = next((o for o in proposal.options if o.option_id == proposal.chosen_option_id), None)
            historical_effective = (
                Commitment(target_soc_pct=chosen.revised.target_soc_pct, deadline=chosen.revised.deadline)
                if chosen is not None
                else current_live
            )
            historical_original = _original_commitment(booking)
    else:
        historical_effective = Commitment(
            target_soc_pct=proposal.conflict.effective.target_soc_pct,
            deadline=proposal.conflict.effective.deadline,
        )
        historical_original = Commitment(
            target_soc_pct=proposal.conflict.original.target_soc_pct,
            deadline=proposal.conflict.original.deadline,
        )

    superseded_by_later = (
        abs(current_live.target_soc_pct - historical_effective.target_soc_pct) > 1e-6
        or current_live.deadline != historical_effective.deadline
    )
    detail = (
        "Yêu cầu trùng Idempotency-Key — trả lại kết quả lịch sử; lịch sạc hiện tại đã có điều chỉnh mới hơn."
        if superseded_by_later
        else "Yêu cầu trùng Idempotency-Key — trả lại kết quả đã ghi nhận trước đó."
    )
    actor = ActorContext(actor_id=resident_id, station_id=rt.config.station_id, role=Role.RESIDENT)
    return ResidentProposalActionResult(
        outcome=NegotiationDecisionOutcome.IDEMPOTENT_REPLAY,
        proposal=project_proposal_for_resident(proposal, actor),
        applied=proposal.applied,
        booking_id=booking.booking_id,
        effective_commitment=historical_effective,
        original_commitment=historical_original,
        current_booking_commitment=current_live,
        superseded_by_later_revision=superseded_by_later,
        replayed=True,
        detail=detail,
    )


async def reject_proposal(
    proposal_id: str,
    request: NegotiationRejectRequest,
    resident_id: str,
    *,
    rt: StationRuntime | None = None,
    idempotency_key: str | None = None,
) -> ResidentProposalActionResult:
    """Explicitly reject a PROPOSED negotiation without modifying the booking."""
    rt = rt or get_runtime()
    station_id = rt.config.station_id
    await _ensure_reconciled(rt, station_id=station_id)
    _sync_runtime_clock(rt, for_decision=True)

    fingerprint = _request_fingerprint(
        station_id=station_id,
        resident_id=resident_id,
        action="reject",
        proposal_id=proposal_id,
        proposal_version=request.proposal_version,
    )
    if idempotency_key:
        prior = repository.find_negotiation_consent_by_idempotency(resident_id, idempotency_key)
        if prior is not None:
            if prior.request_fingerprint != fingerprint:
                raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác")
            return _replay_decision(prior, rt, resident_id)

    async with rt.booking_lock, rt.decision_lock():
        if idempotency_key:
            prior = repository.find_negotiation_consent_by_idempotency(resident_id, idempotency_key)
            if prior is not None:
                if prior.request_fingerprint != fingerprint:
                    raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác")
                return _replay_decision(prior, rt, resident_id)

        proposal = repository.get_negotiation_proposal(proposal_id)
        if proposal is None or proposal.conflict.owner_id != resident_id or proposal.conflict.station_id != station_id:
            raise _proposal_not_found()

        now = _decision_now(rt)
        _check_expiry(proposal, now)
        if (
            now != rt.simulator.now
            or rt.has_pending_safety()
            or proposal.conflict.booking_id in rt.safety_hold_booking_ids
        ):
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Trạm chưa sẵn sàng để ghi nhận quyết định")
        if proposal.status in (ProposalStatus.EXPIRED, ProposalStatus.SUPERSEDED):
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
        if proposal.status != ProposalStatus.PROPOSED:
            raise DomainError(ErrorCode.APPROVAL_ALREADY_DECIDED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
        if proposal.version != request.proposal_version:
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Phiên bản đề xuất không khớp — vui lòng tải lại")

        rejected = proposal.model_copy(
            update={
                "status": ProposalStatus.REJECTED,
                "decided_at": now,
                "decided_by": resident_id,
                "updated_at": now,
                "approval_idempotency_key": idempotency_key,
                "status_reason": "resident_rejected",
            }
        )
        consent = NegotiationConsentRecord(
            consent_id=f"cns-{uuid4().hex[:28]}",
            proposal_id=proposal.proposal_id,
            proposal_version=proposal.version,
            option_id=None,
            patch_sha256=None,
            station_id=station_id,
            booking_id=proposal.conflict.booking_id,
            resident_id=resident_id,
            decision="reject",
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            recorded_at=now,
            note=request.note,
        )
        commit_now = _decision_now(rt)
        _check_expiry(proposal, commit_now)
        if commit_now != now:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Đồng hồ trạm đã tiến trong lúc ghi nhận quyết định")
        saved = repository.reject_negotiation_proposal(
            rejected, expected_version=request.proposal_version, consent=consent
        )
        if saved is None:
            raise DomainError(ErrorCode.APPROVAL_ALREADY_DECIDED, "Đề xuất đã thay đổi trạng thái")

    booking = repository.get_booking(proposal.conflict.booking_id)
    if booking is None:
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy lịch sạc tương ứng")
    actor = ActorContext(actor_id=resident_id, station_id=station_id, role=Role.RESIDENT)
    current = _commitment(booking)
    return ResidentProposalActionResult(
        outcome=NegotiationDecisionOutcome.REJECTED,
        proposal=project_proposal_for_resident(saved, actor),
        applied=False,
        booking_id=booking.booking_id,
        effective_commitment=current,
        original_commitment=_original_commitment(booking),
        current_booking_commitment=current,
        superseded_by_later_revision=False,
        replayed=False,
        detail="Bạn đã từ chối đề xuất điều chỉnh; cam kết lịch sạc giữ nguyên.",
    )


def _compensate_failed_apply(
    rt: StationRuntime,
    approved_proposal: ProposalRecord,
    pending_revision: VehicleRevisionRecord,
    *,
    now: datetime,
    reason: str,
) -> tuple[bool, ProposalRecord | None]:
    """Run attempt-safe CAS compensation; sets recovery block on DB failure or CAS miss."""
    failed_proposal = approved_proposal.model_copy(
        update={
            "status": ProposalStatus.APPLY_FAILED,
            "updated_at": now,
            "recovery_required": False,
            "apply_failure_reason": reason,
            "status_reason": reason,
        }
    )
    rolled_back_revision = pending_revision.model_copy(update={"status": "rolled_back"})
    try:
        transitioned, current = repository.fail_negotiation_apply(failed_proposal, rolled_back_revision)
        if not transitioned:
            rt.negotiation_recovery_blocked = True
        return transitioned, current
    except Exception:
        rt.negotiation_recovery_blocked = True
        logger.exception(
            "negotiation_apply_compensation_failed proposal_id=%s reason=%s",
            approved_proposal.proposal_id,
            reason,
        )
        return False, None


async def approve_proposal(
    proposal_id: str,
    request: NegotiationApprovalRequest,
    resident_id: str,
    *,
    rt: StationRuntime | None = None,
    idempotency_key: str | None = None,
    config: NegotiationConfig | None = None,
) -> ResidentProposalActionResult:
    """Single safe-apply path for resident approval of a stored concession option (R02/R04/C04/C05)."""
    rt = rt or get_runtime()
    cfg = config or load_negotiation_config()
    station_id = rt.config.station_id

    # 1. Reconcile any interrupted / unresolved recovery state FIRST (B01 fail-closed).
    await _ensure_reconciled(rt, station_id=station_id)

    fingerprint = _request_fingerprint(
        station_id=station_id,
        resident_id=resident_id,
        action="approve",
        proposal_id=proposal_id,
        proposal_version=request.proposal_version,
        option_id=request.option_id,
        patch_sha256=request.patch_sha256,
        confirm=request.confirm,
    )

    # 2. Pre-check idempotency (same key + same payload replays; different payload rejects).
    if idempotency_key:
        prior = repository.find_negotiation_consent_by_idempotency(resident_id, idempotency_key)
        if prior is not None:
            if prior.request_fingerprint != fingerprint:
                raise DomainError(ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác")
            return _replay_decision(prior, rt, resident_id)

    # 3. Load and authorize durable proposal (unenumerable 404 on wrong owner/station/missing).
    proposal = repository.get_negotiation_proposal(proposal_id)
    if proposal is None or proposal.conflict.owner_id != resident_id or proposal.conflict.station_id != station_id:
        raise _proposal_not_found()

    booking_id = proposal.conflict.booking_id
    _check_expiry(proposal, _sync_runtime_clock(rt, for_decision=True))
    if proposal.status in (ProposalStatus.EXPIRED, ProposalStatus.SUPERSEDED):
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
    if proposal.status != ProposalStatus.PROPOSED:
        raise DomainError(ErrorCode.APPROVAL_ALREADY_DECIDED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
    if proposal.version != request.proposal_version:
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Phiên bản đề xuất không khớp — vui lòng tải lại")

    # 4. Select exact option & patch from server storage; require exact client patch_sha256 (B04).
    chosen = next((opt for opt in proposal.options if opt.option_id == request.option_id), None)
    if chosen is None:
        raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Phương án không thuộc đề xuất này")
    if chosen.invalidated or chosen.revised.status != SlaStatus.MET or chosen.patch.booking_id != booking_id:
        raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Phương án không còn hợp lệ để áp dụng")
    recomputed_sha = canonical_sha256(chosen.patch.model_dump(mode="json"))
    if recomputed_sha != chosen.patch_sha256:
        raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Dữ liệu phương án không khớp mã xác thực nội bộ")
    if request.patch_sha256 != chosen.patch_sha256:
        raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Mã xác thực phương án không khớp")

    if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
        raise DomainError(ErrorCode.COPILOT_NOT_READY, "Trạm đang xử lý sự kiện an toàn — chưa thể áp dụng thay đổi")

    # 5. Bounded fresh paired verification (OUTSIDE locks) -> lock re-check -> atomic 2-stage commit.
    committed_proposal: ProposalRecord | None = None
    committed_booking: Booking | None = None
    change_event: StationEvent | None = None

    for _attempt in range(cfg.apply_lock_retry_attempts):
        if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
            raise DomainError(
                ErrorCode.DATABASE_UNAVAILABLE, "Thương lượng đang tạm khoá chờ đối chiếu trạng thái CSDL"
            )
        if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
            raise DomainError(
                ErrorCode.COPILOT_NOT_READY, "Trạm đang xử lý sự kiện an toàn — chưa thể áp dụng thay đổi"
            )
        now = _sync_runtime_clock(rt, for_decision=True)
        _check_expiry(proposal, now)
        if now != rt.simulator.now or rt.has_pending_safety():
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Chưa đồng bộ được trạng thái trạm để xác minh")

        bookings_now = rt.store.active_bookings()
        deadlines = tuple(b.request.deadline for b in bookings_now)
        if chosen.patch.deadline is not None:
            deadlines += (chosen.patch.deadline,)
        required_h = _required_minutes(rt.simulator.now, deadlines)
        if required_h > cfg.horizon_limit_minutes:
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Cửa sổ mô phỏng không đủ bằng chứng để xác minh lại")

        try:
            fresh_snap = await capture_atomic_snapshot(rt, horizon_minutes=required_h)
        except SnapshotNotReadyError as exc:
            raise DomainError(
                ErrorCode.COPILOT_NOT_READY, f"Trạm chưa sẵn sàng để xác minh lại ({exc.reason.value})"
            ) from exc

        snap_subject = next((b for b in fresh_snap.known_bookings if b.booking_id == booking_id), None)
        if snap_subject is None or snap_subject.resident_id != resident_id:
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Lịch sạc không còn hiệu lực để áp dụng đề xuất")
        if (
            snap_subject.request.soc_target != chosen.current.target_soc_pct
            or snap_subject.request.deadline != chosen.current.deadline
        ):
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Cam kết hiện tại của lịch sạc đã thay đổi")
        now = _decision_now(rt)
        _check_expiry(proposal, now)
        if now != fresh_snap.envelope.as_of:
            continue

        # Fresh paired baseline + chosen patch on identical T2 snapshot (never cached T1 evidence).
        def _live_busy() -> bool:
            return rt.lock.locked() or rt.has_pending_safety()

        try:
            async with asyncio.timeout(cfg.timeout_s):
                fresh_baseline = await run_negotiation_baseline(fresh_snap, live_busy_probe=_live_busy)
                fresh_eval = await evaluate_candidate_patch(
                    fresh_snap,
                    fresh_baseline,
                    chosen.patch,
                    source=chosen.source,
                    live_busy_probe=_live_busy,
                )
        except TimeoutError as exc:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Quá thời gian xác minh lại phương án") from exc
        except RuntimeError as exc:
            raise DomainError(ErrorCode.COPILOT_CAPACITY, "Hệ thống mô phỏng đang bận — vui lòng thử lại") from exc

        _check_expiry(proposal, _sync_runtime_clock(rt, for_decision=True))
        if fresh_eval.option is None:
            reason = fresh_eval.rejection.value if fresh_eval.rejection else "rejected"
            raise DomainError(
                ErrorCode.PROPOSAL_EXPIRED,
                f"Xác minh lại trên trạng thái hiện tại không đạt ({reason})",
            )
        verified_option = fresh_eval.option
        if (
            verified_option.patch_sha256 != chosen.patch_sha256
            or verified_option.provenance.snapshot_digest != fresh_snap.envelope.snapshot_digest
        ):
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Bằng chứng xác minh lại không khớp phiên bản phương án")

        prepared_revision = _prepare_revision(fresh_snap, snap_subject, chosen.patch).revised_booking

        # Acquire locks in canonical v3 hierarchy: booking_lock -> decision_lock().
        async with rt.booking_lock:
            async with rt.decision_lock():
                if rt.negotiation_recovery_blocked or rt.unresolved_negotiation_applies:
                    raise DomainError(
                        ErrorCode.DATABASE_UNAVAILABLE, "Thương lượng đang tạm khoá chờ đối chiếu trạng thái CSDL"
                    )
                if idempotency_key:
                    prior = repository.find_negotiation_consent_by_idempotency(resident_id, idempotency_key)
                    if prior is not None:
                        if prior.request_fingerprint != fingerprint:
                            raise DomainError(
                                ErrorCode.IDEMPOTENCY_MISMATCH, "Idempotency-Key đã dùng cho một yêu cầu khác"
                            )
                        return _replay_decision(prior, rt, resident_id)

                if rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
                    raise DomainError(
                        ErrorCode.COPILOT_NOT_READY, "Phát hiện sự kiện an toàn trước khi áp dụng thay đổi"
                    )

                latest_prop = repository.get_negotiation_proposal(proposal_id)
                if (
                    latest_prop is None
                    or latest_prop.conflict.owner_id != resident_id
                    or latest_prop.conflict.station_id != station_id
                ):
                    raise _proposal_not_found()
                now = _decision_now(rt)
                _check_expiry(latest_prop, now)
                if latest_prop.status in (ProposalStatus.EXPIRED, ProposalStatus.SUPERSEDED):
                    raise DomainError(ErrorCode.PROPOSAL_EXPIRED, f"Đề xuất đã ở trạng thái {latest_prop.status.value}")
                if latest_prop.status != ProposalStatus.PROPOSED:
                    raise DomainError(
                        ErrorCode.APPROVAL_ALREADY_DECIDED, f"Đề xuất đã ở trạng thái {latest_prop.status.value}"
                    )
                if latest_prop.version != request.proposal_version:
                    raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Phiên bản đề xuất đã thay đổi trước khi áp dụng")

                # B04: Re-verify option membership, validity, and exact patch_sha256 UNDER LOCK.
                latest_chosen = next((opt for opt in latest_prop.options if opt.option_id == request.option_id), None)
                if (
                    latest_chosen is None
                    or latest_chosen.invalidated
                    or latest_chosen.revised.status != SlaStatus.MET
                    or latest_chosen.patch.booking_id != booking_id
                ):
                    raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Phương án không còn hợp lệ để áp dụng")
                latest_recomputed_sha = canonical_sha256(latest_chosen.patch.model_dump(mode="json"))
                if (
                    latest_recomputed_sha != latest_chosen.patch_sha256
                    or request.patch_sha256 != latest_chosen.patch_sha256
                    or verified_option.patch_sha256 != latest_chosen.patch_sha256
                ):
                    raise DomainError(ErrorCode.COPILOT_INVALID_PATCH, "Mã xác thực phương án không khớp")

                live_booking = repository.get_booking(booking_id)
                if (
                    live_booking is None
                    or live_booking.resident_id != resident_id
                    or live_booking.status not in ACTIVE_BOOKING_STATUSES
                ):
                    raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Lịch sạc không còn hiệu lực")

                # Re-check runtime/booking/consent versions against verified T2 snapshot.
                if (
                    live_booking.request != snap_subject.request
                    or live_booking.consent != snap_subject.consent
                    or not _snapshot_is_current(rt, fresh_snap, now)
                ):
                    continue  # Bounded retry on a fresh snapshot; never apply stale verification.

                # Capture exact pre-state for compensation/rollback.
                pre_booking = live_booking.model_copy(deep=True)
                pre_booking_version = int(rt.booking_version)
                pre_physics_seed = rt.simulator.export_physics_seed()
                # Preserve immutable original commitment and never widen resident consent.
                final_booking = pre_booking.with_revised_commitment(prepared_revision.request, prepared_revision.energy)

                consent_record = NegotiationConsentRecord(
                    consent_id=f"cns-{uuid4().hex[:28]}",
                    proposal_id=latest_prop.proposal_id,
                    proposal_version=latest_prop.version,
                    option_id=latest_chosen.option_id,
                    patch_sha256=latest_chosen.patch_sha256,
                    station_id=station_id,
                    booking_id=booking_id,
                    resident_id=resident_id,
                    decision="approve",
                    idempotency_key=idempotency_key,
                    request_fingerprint=fingerprint,
                    recorded_at=now,
                    note=request.note,
                )
                pending_revision = VehicleRevisionRecord(
                    revision_id=f"rev-{uuid4().hex[:28]}",
                    proposal_id=latest_prop.proposal_id,
                    proposal_version=latest_prop.version,
                    option_id=latest_chosen.option_id,
                    patch_sha256=latest_chosen.patch_sha256,
                    consent_id=consent_record.consent_id,
                    station_id=station_id,
                    booking_id=booking_id,
                    resident_id=resident_id,
                    original=_original_commitment(pre_booking),
                    previous=_commitment(pre_booking),
                    revised=_commitment(final_booking),
                    pre_booking_version=pre_booking_version,
                    post_booking_version=pre_booking_version + 1,
                    reverification_provenance=verified_option.provenance,
                    applied_at=now,
                    status="recovery_pending",
                )
                approved_proposal = latest_prop.model_copy(
                    update={
                        "status": ProposalStatus.APPROVED,
                        "chosen_option_id": latest_chosen.option_id,
                        "chosen_patch_sha256": latest_chosen.patch_sha256,
                        "decided_at": now,
                        "decided_by": resident_id,
                        "updated_at": now,
                        "approval_idempotency_key": idempotency_key,
                        "reverification_provenance": verified_option.provenance,
                        "recovery_required": True,
                        "status_reason": "apply_in_progress",
                    }
                )

                # Stage 1 (DB Tx1): PROPOSED -> APPROVED (recovery_required=True) + consent + pending revision.
                commit_now = _decision_now(rt)
                _check_expiry(latest_prop, commit_now)
                if commit_now != now:
                    continue
                staged = repository.begin_negotiation_apply(
                    approved_proposal,
                    expected_version=request.proposal_version,
                    consent=consent_record,
                    revision=pending_revision,
                )
                if staged is None:
                    raise DomainError(ErrorCode.APPROVAL_ALREADY_DECIDED, "Đề xuất đã được xử lý đồng thời")

                # Live simulator update via R02 shared commitment revision primitive (finish_if_attained=True).
                try:
                    change_event = rt.simulator.revise_vehicle_commitment(
                        booking_id,
                        target=final_booking.request.soc_target / 100.0,
                        deadline=final_booking.request.deadline,
                        required_output_kwh=final_booking.energy.grid_energy_kwh,
                    )
                except Exception as exc:
                    rt.simulator.restore_from_physics_seed(pre_physics_seed)
                    _compensate_failed_apply(
                        rt,
                        approved_proposal,
                        pending_revision,
                        now=now,
                        reason=f"simulator_revision_failed:{type(exc).__name__}",
                    )
                    raise DomainError(
                        ErrorCode.COPILOT_NOT_READY,
                        "Không thể áp dụng thay đổi vào trạng thái trạm — đã khôi phục trạng thái trước đó",
                    ) from exc

                post_revise_state_version = int(rt.simulator.kernel.state_version)

                # Stage 2 (DB Tx2): commit revised Booking + Proposal -> APPLIED + Revision -> applied atomically.
                applied_proposal = approved_proposal.model_copy(
                    update={
                        "status": ProposalStatus.APPLIED,
                        "applied_at": now,
                        "updated_at": now,
                        "recovery_required": False,
                        "status_reason": "applied",
                    }
                )
                applied_revision = pending_revision.model_copy(
                    update={"status": "applied", "post_booking_version": pre_booking_version + 1}
                )
                try:
                    committed_proposal = repository.complete_negotiation_apply(
                        final_booking, applied_proposal, applied_revision
                    )
                    committed_booking = final_booking
                except Exception as exc:
                    # B01: Disambiguate Tx2 failure via fresh DB inspection BEFORE rolling back runtime!
                    unresolved_entry = _UnresolvedApply(
                        proposal_id=latest_prop.proposal_id,
                        booking_id=booking_id,
                        revision_id=pending_revision.revision_id,
                        consent_id=consent_record.consent_id,
                        option_id=latest_chosen.option_id,
                        patch_sha256=latest_chosen.patch_sha256,
                        pre_booking=pre_booking,
                        pre_booking_version=pre_booking_version,
                        post_booking_version=pre_booking_version + 1,
                        pre_physics_seed=pre_physics_seed,
                        post_revise_state_version=post_revise_state_version,
                        final_booking=final_booking,
                        change_event=change_event,
                    )
                    try:
                        durable_state, durable_prop, durable_booking, _ = _inspect_durable_apply_state(
                            proposal_id=latest_prop.proposal_id,
                            booking_id=booking_id,
                            revision_id=pending_revision.revision_id,
                            consent_id=consent_record.consent_id,
                            option_id=latest_chosen.option_id,
                            patch_sha256=latest_chosen.patch_sha256,
                            pre_booking=pre_booking,
                            final_booking=final_booking,
                        )
                    except Exception as inspect_exc:
                        # DB unreachable during post-error check -> fail closed, do NOT claim rolled back/applied!
                        rt.unresolved_negotiation_applies[latest_prop.proposal_id] = unresolved_entry
                        rt.negotiation_recovery_blocked = True
                        logger.exception(
                            "negotiation_tx2_ambiguous_db_unreachable proposal_id=%s", latest_prop.proposal_id
                        )
                        raise DomainError(
                            ErrorCode.DATABASE_UNAVAILABLE,
                            "Mất kết nối CSDL khi xác nhận giao dịch — trạng thái chưa xác định, tạm khoá thương lượng chờ đối chiếu",
                        ) from inspect_exc

                    if durable_state == "committed" and durable_prop is not None and durable_booking is not None:
                        # Ambiguous ACK loss: DB committed cleanly -> keep revised runtime & proceed idempotently!
                        logger.warning("negotiation_tx2_ack_lost_but_committed proposal_id=%s", latest_prop.proposal_id)
                        sync_out = _sync_runtime_to_durable_booking(
                            rt, durable_booking, now=now, reason_detail="tx2_ack_lost_committed"
                        )
                        if sync_out.events:
                            change_event = sync_out.events[-1]
                        committed_proposal = durable_prop
                        committed_booking = sync_out.durable_booking
                    elif durable_state == "not_committed":
                        # Confirmed pre-commit DB error -> byte-exact rollback + attempt-safe CAS compensation.
                        rt.simulator.restore_from_physics_seed(pre_physics_seed)
                        transitioned, _ = _compensate_failed_apply(
                            rt,
                            approved_proposal,
                            pending_revision,
                            now=now,
                            reason=f"db_commit_failed:{type(exc).__name__}",
                        )
                        if not transitioned:
                            rt.unresolved_negotiation_applies[latest_prop.proposal_id] = unresolved_entry
                            rt.negotiation_recovery_blocked = True
                            raise DomainError(
                                ErrorCode.DATABASE_UNAVAILABLE,
                                "Không thể xác nhận trạng thái giao dịch CSDL — tạm khoá thương lượng chờ đối chiếu",
                            ) from exc
                        raise DomainError(
                            ErrorCode.DATABASE_UNAVAILABLE,
                            "Lưu thay đổi thất bại — đã hoàn tác trạng thái trạm",
                        ) from exc
                    else:
                        # Contradictory durable state -> fail closed, block negotiation until reconciled.
                        rt.unresolved_negotiation_applies[latest_prop.proposal_id] = unresolved_entry
                        rt.negotiation_recovery_blocked = True
                        logger.error(
                            "negotiation_tx2_inconsistent_state proposal_id=%s state=%s",
                            latest_prop.proposal_id,
                            durable_state,
                        )
                        raise DomainError(
                            ErrorCode.DATABASE_UNAVAILABLE,
                            "Phát hiện trạng thái giao dịch CSDL chưa nhất quán — tạm khoá thương lượng chờ đối chiếu",
                        ) from exc

                # Keep non-repository in-memory store synced if a test runtime wraps a memory dict.
                if rt.store.get_booking(booking_id) != committed_booking:
                    rt.store.save_booking(committed_booking)
                rt.booking_version = max(rt.booking_version, pre_booking_version + 1)
                rt.queue_events([change_event])
                break

    if committed_proposal is None or committed_booking is None or change_event is None:
        raise DomainError(
            ErrorCode.PROPOSAL_EXPIRED,
            "Trạng thái trạm thay đổi liên tục trong lúc xác minh lại — vui lòng xem lại đề xuất mới",
        )

    # 6. Dispatch replan through official control_loop + Global Guard (never direct kW actuation).
    await control_loop.on_event(change_event, rt)
    persisted_booking = repository.get_booking(booking_id) or committed_booking
    try:
        await _emit_applied_notification(rt, persisted_booking, committed_proposal, rt.simulator.now)
    except Exception:
        logger.exception("negotiation_applied_notification_failed proposal_id=%s", committed_proposal.proposal_id)

    actor = ActorContext(actor_id=resident_id, station_id=station_id, role=Role.RESIDENT)
    effective = _commitment(persisted_booking)
    return ResidentProposalActionResult(
        outcome=NegotiationDecisionOutcome.APPLIED,
        proposal=project_proposal_for_resident(committed_proposal, actor),
        applied=True,
        booking_id=persisted_booking.booking_id,
        effective_commitment=effective,
        original_commitment=_original_commitment(persisted_booking),
        current_booking_commitment=effective,
        superseded_by_later_revision=False,
        replayed=False,
        detail="Đã xác minh lại và áp dụng thành công thay đổi cam kết sạc.",
    )
