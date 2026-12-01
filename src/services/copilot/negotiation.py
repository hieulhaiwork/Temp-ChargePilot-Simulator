"""Bounded, read-only conflict detection and concession verification."""

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import product
from math import ceil
from time import perf_counter
from uuid import uuid4

from src.models.charging import Booking, ChargeRequest, EnergyEstimate
from src.models.control import Role
from src.models.copilot import ActorContext, SandboxBranchResult, SnapshotNotReadyReason
from src.models.events import EventType, StationEvent
from src.models.negotiation import (
    CandidateDiagnostic,
    CandidateEvaluation,
    CandidateRejection,
    CandidateSearchOutcome,
    Commitment,
    ConcessionKind,
    ConcessionOption,
    ConflictEvidence,
    ConflictScanResult,
    CounterOfferIntent,
    DetectedConflict,
    NegotiationConfig,
    OperatorProposal,
    OptionSource,
    PairedProvenance,
    ProposalRecord,
    ResidentCounterOffer,
    ResidentOption,
    ResidentProposal,
    ScanOutcome,
    SlaStatus,
    StationDelta,
    VehicleDualSla,
)
from src.models.station import SupplyMode
from src.models.what_if import ReviseVehicle
from src.services.catalog import load_negotiation_config
from src.services.copilot.counterfactual import LiveBusyProbe, SandboxCancelledError, run_sandbox_branch
from src.services.copilot.sla_tracker import SLA_TOL_KWH, DualSlaObserver, summarize_dual_sla
from src.services.copilot.snapshot import (
    CapturedSnapshot,
    SnapshotNotReadyError,
    canonical_sha256,
    capture_atomic_snapshot,
    verify_snapshot_integrity,
)
from src.services.copilot.what_if import PreparedWhatIf, _announced_grid_limits, _prepare_patch, _WhatIfIntervention
from src.services.runtime import StationRuntime

_MINUTE = timedelta(minutes=1)
_OBSERVED = frozenset({SlaStatus.MET, SlaStatus.MISSED})
_SAFETY_NOT_READY = frozenset(
    {
        SnapshotNotReadyReason.UNRESOLVED_HARD_SAFETY_EVENT,
        SnapshotNotReadyReason.UNSAFE_PHYSICAL_STATE,
    }
)


@dataclass(frozen=True)
class NegotiationRollout:
    branch: SandboxBranchResult
    outcomes: tuple[VehicleDualSla, ...]
    patch_sha256: str | None = None
    revision_applied: bool = False


def _provenance(snapshot: CapturedSnapshot) -> PairedProvenance:
    env = snapshot.envelope
    manifest = snapshot.event_manifest
    return PairedProvenance(
        snapshot_id=env.snapshot_id,
        snapshot_digest=env.snapshot_digest,
        state_version=env.state_version,
        booking_version=env.booking_version,
        experiment_fingerprint=env.experiment_fingerprint,
        policy_id=env.policy_id,
        policy_version=env.policy_version,
        manifest_sha256=manifest.manifest_sha256,
        as_of=env.as_of,
        horizon_end=manifest.horizon_end,
        horizon_minutes=env.horizon_minutes,
        cohort_size=env.known_booking_count,
    )


def subject_commitment_fingerprint(booking: Booking) -> str:
    """Deterministic digest of a single subject booking's effective commitment and constraints (B02)."""
    return canonical_sha256(
        {
            "booking_id": booking.booking_id,
            "resident_id": booking.resident_id,
            "request": booking.request.model_dump(mode="json"),
            "consent": booking.consent.model_dump(mode="json"),
            "max_charge_power_kw": booking.max_charge_power_kw,
        }
    )


def _commitment(request: ChargeRequest) -> Commitment:
    return Commitment(target_soc_pct=request.soc_target, deadline=request.deadline)


def _snapshot_booking(snapshot: CapturedSnapshot, booking_id: str) -> Booking | None:
    return next((b for b in snapshot.known_bookings if b.booking_id == booking_id), None)


def _relevant_bookings(snapshot: CapturedSnapshot) -> tuple[Booking, ...]:
    sessions = snapshot.physics_state["sessions"]
    return tuple(
        booking
        for booking in snapshot.known_bookings
        if booking.request.deadline >= snapshot.envelope.as_of
        and (booking.booking_id not in sessions or sessions[booking.booking_id]["state"] != "DEPARTED")
    )


def _required_minutes(as_of: datetime, deadlines: tuple[datetime, ...]) -> int:
    return max((1, *(ceil((deadline - as_of) / _MINUTE) for deadline in deadlines)))


def _required_horizon(snapshot: CapturedSnapshot, deadline: datetime | None = None) -> int:
    deadlines = tuple(b.request.deadline for b in _relevant_bookings(snapshot))
    if deadline is not None:
        deadlines += (deadline,)
    return _required_minutes(snapshot.envelope.as_of, deadlines)


async def _rollout(
    snapshot: CapturedSnapshot,
    prepared: PreparedWhatIf | None,
    *,
    cancel_event: asyncio.Event | None,
    live_busy_probe: LiveBusyProbe | None,
) -> NegotiationRollout:
    announced = _announced_grid_limits(snapshot)
    observer = DualSlaObserver(
        snapshot.envelope.as_of, snapshot.known_bookings, prepared.revised_booking if prepared else None
    )
    intervention = (
        _WhatIfIntervention(prepared, announced, capture_minute=snapshot.envelope.sim_minute)
        if prepared or announced
        else None
    )
    branch = await run_sandbox_branch(
        snapshot,
        branch_label="patched" if prepared else "baseline",
        cancel_event=cancel_event,
        live_busy_probe=live_busy_probe,
        intervention=intervention,
        physics_observer=observer.observe,
    )
    verify_snapshot_integrity(snapshot)
    return NegotiationRollout(
        branch=branch,
        outcomes=observer.results(branch.observed_until),
        patch_sha256=canonical_sha256(prepared.patch.model_dump(mode="json")) if prepared else None,
        revision_applied=bool(intervention and intervention.revision_applied),
    )


async def run_negotiation_baseline(
    snapshot: CapturedSnapshot,
    *,
    cancel_event: asyncio.Event | None = None,
    live_busy_probe: LiveBusyProbe | None = None,
) -> NegotiationRollout:
    """Run the unmodified commitment cohort using the same known events as any candidate."""
    return await _rollout(snapshot, None, cancel_event=cancel_event, live_busy_probe=live_busy_probe)


def _branch_rejection(
    snapshot: CapturedSnapshot,
    rollout: NegotiationRollout,
    *,
    patch_sha256: str | None = None,
    revised: Booking | None = None,
) -> CandidateRejection | None:
    env, manifest = snapshot.envelope, snapshot.event_manifest
    branch = rollout.branch
    ledger = branch.outcome_ledger
    if (
        rollout.patch_sha256 != patch_sha256
        or rollout.revision_applied != (patch_sha256 is not None)
        or branch.branch_label != ("patched" if patch_sha256 else "baseline")
        or branch.applied is not False
        or branch.snapshot_id != env.snapshot_id
        or branch.initial_snapshot_digest != env.snapshot_digest
        or branch.experiment_fingerprint != env.experiment_fingerprint
        or branch.policy_id != env.policy_id
        or branch.policy_version != env.policy_version
        or branch.event_manifest_sha256 != manifest.manifest_sha256
        or branch.as_of != env.as_of
        or branch.horizon_end != manifest.horizon_end
        or branch.horizon_minutes != env.horizon_minutes
        or ledger.station_id != env.station_id
        or ledger.as_of != env.as_of
        or ledger.horizon_end != manifest.horizon_end
        or ledger.horizon_minutes != env.horizon_minutes
    ):
        return CandidateRejection.PROVENANCE_MISMATCH
    if (
        branch.status != "completed"
        or branch.unresolved_safety_count
        or ledger.horizon_applied_constraint_violation_count
        or ledger.horizon_hard_safety_event_count
        or ledger.horizon_sampled_grid_over_limit_minutes
    ):
        return CandidateRejection.HARD_SAFETY
    expected = sorted(manifest.known_booking_ids)
    if (
        sorted(booking.booking_id for booking in snapshot.known_bookings) != expected
        or sorted(row.booking_id for row in ledger.vehicles) != expected
        or sorted(row.booking_id for row in rollout.outcomes) != expected
        or ledger.cohort_size != len(expected)
        or branch.observed_until != manifest.horizon_end
        or ledger.observed_until != manifest.horizon_end
    ):
        return CandidateRejection.INSUFFICIENT_EVIDENCE
    by_id = {row.booking_id: row for row in rollout.outcomes}
    for booking in snapshot.known_bookings:
        row = by_id[booking.booking_id]
        effective = revised.request if revised and revised.booking_id == booking.booking_id else booking.request
        if (row.original.deadline, row.original.target_soc_pct) != (
            booking.initial_request().deadline,
            booking.initial_request().soc_target,
        ) or (row.effective.deadline, row.effective.target_soc_pct) != (effective.deadline, effective.soc_target):
            return CandidateRejection.PROVENANCE_MISMATCH
    return None


def _prepare_revision(snapshot: CapturedSnapshot, booking: Booking, patch: ReviseVehicle) -> PreparedWhatIf:
    actor = ActorContext(actor_id=booking.resident_id, station_id=snapshot.envelope.station_id, role=Role.RESIDENT)
    prepared = _prepare_patch(snapshot, actor, patch)
    current = booking.request
    target = prepared.patch.target_soc
    deadline = prepared.patch.deadline
    if target is not None and target >= current.soc_target or deadline is not None and deadline <= current.deadline:
        raise ValueError("Each supplied field must make a concession")
    request = ChargeRequest.model_validate(
        {
            **current.model_dump(),
            **({"soc_target": target} if target is not None else {}),
            **({"deadline": deadline} if deadline is not None else {}),
        }
    )
    energy = booking.energy
    if target is not None:
        capacity = snapshot.physics_state["sessions"][booking.booking_id]["battery_capacity_kwh"]
        needed = capacity * (target - current.soc_now) / 100
        energy = EnergyEstimate(
            vehicle_model=energy.vehicle_model,
            soc_now=current.soc_now,
            soc_target=target,
            battery_energy_kwh=needed,
            grid_energy_kwh=needed / energy.efficiency,
            efficiency=energy.efficiency,
        )
    return replace(prepared, revised_booking=booking.with_revised_commitment(request, energy))


def check_optimistic_energy_bound(snapshot: CapturedSnapshot, revised: Booking) -> bool:
    """Test a physical upper bound, ignoring waiting, contention, taper and faults."""
    cfg = snapshot.station_config
    manifest = snapshot.event_manifest
    request = revised.request
    sessions = snapshot.physics_state["sessions"]
    session = sessions[revised.booking_id]
    arrival = datetime.fromisoformat(session["arrival_at"])
    hours = max(0.0, (request.deadline - max(arrival, manifest.as_of)).total_seconds() / 3600)
    limit_events = [event for event in manifest.known_limit_events if event.effective_at < request.deadline]
    cabinet_caps = {cab.cabinet_id: cab.output_limit_kw for cab in cfg.cabinets if cab.zone == request.zone}
    ports = [port for port in cfg.connectors if port.zone == request.zone]
    # A fault may force a later re-assignment, so all compatible ports remain eligible.
    port_cap = max(
        (
            min(port.max_power_kw, cabinet_caps[port.cabinet_id])
            if port.cabinet_id in cabinet_caps
            else port.max_power_kw
            for port in ports
        ),
        default=0.0,
    )
    # An announced increase can exceed a cabinet's configured starting cap.
    port_cap = max(
        (
            port_cap,
            *(
                min(port.max_power_kw, event.cabinet_output_kw[port.cabinet_id])
                for port in ports
                for event in limit_events
                if port.cabinet_id in event.cabinet_output_kw
            ),
        )
    )
    zone_cap = (cfg.physical_zone_cap_kw or cfg.zone_budgets_kw or {}).get(request.zone, port_cap)
    if cfg.supply_mode == SupplyMode.SHARED:
        grid = max(
            (
                manifest.effective_grid_limit_kw_at_capture,
                *(event.grid_input_kw for event in limit_events if event.grid_input_kw is not None),
            )
        )
    else:
        grid = (cfg.independent_grid_input_limit_kw or {}).get(request.zone, 0.0)
    output_kw = min(revised.max_charge_power_kw, port_cap, zone_cap, grid * cfg.power_conversion_efficiency)
    charging_efficiency = snapshot.physics_state["efficiencies"]["charging"]
    required = session["battery_capacity_kwh"] * request.soc_target / 100 - session["current_capacity_kwh"]
    return required <= output_kw * charging_efficiency * hours + SLA_TOL_KWH


def _peer_rejection(
    snapshot: CapturedSnapshot,
    booking_id: str,
    baseline: NegotiationRollout,
    candidate: NegotiationRollout | None = None,
) -> tuple[CandidateRejection | None, int, float]:
    before = {row.booking_id: row.effective for row in baseline.outcomes}
    after = before if candidate is None else {row.booking_id: row.effective for row in candidate.outcomes}
    checked = 0
    max_increase = 0.0
    for peer in _relevant_bookings(snapshot):
        peer_id = peer.booking_id
        if peer_id == booking_id:
            continue
        old, new = before[peer_id], after[peer_id]
        if old.status == new.status == SlaStatus.NO_SHOW:
            continue
        if old.status == SlaStatus.UNOBSERVED or new.status == SlaStatus.UNOBSERVED:
            return CandidateRejection.INSUFFICIENT_EVIDENCE, checked, max_increase
        if old.status != new.status and new.status == SlaStatus.NO_SHOW:
            return CandidateRejection.PEER_REGRESSION, checked, max_increase
        if old.shortfall_kwh is None or new.shortfall_kwh is None:
            return CandidateRejection.INSUFFICIENT_EVIDENCE, checked, max_increase
        increase = new.shortfall_kwh - old.shortfall_kwh
        max_increase = max(max_increase, increase)
        if (old.status == SlaStatus.MET and new.status != SlaStatus.MET) or increase > SLA_TOL_KWH:
            return CandidateRejection.PEER_REGRESSION, checked, max_increase
        checked += 1
    return None, checked, max_increase


def _station_delta(baseline: NegotiationRollout, patched: NegotiationRollout) -> StationDelta:
    before, after = baseline.branch.outcome_ledger, patched.branch.outcome_ledger
    base_sla, revised_sla = summarize_dual_sla(baseline.outcomes), summarize_dual_sla(patched.outcomes)

    def shortfall_delta(commitment: str) -> float | None:
        # A missing sample makes the aggregate comparison unavailable. Matched
        # no-shows are excluded explicitly rather than treated as zero shortfall.
        for old, new in zip(baseline.outcomes, patched.outcomes, strict=True):
            lhs, rhs = getattr(old, commitment), getattr(new, commitment)
            if lhs.status == rhs.status == SlaStatus.NO_SHOW:
                continue
            if lhs.shortfall_kwh is None or rhs.shortfall_kwh is None:
                return None
        return (
            getattr(revised_sla, commitment).observed_shortfall_kwh
            - getattr(base_sla, commitment).observed_shortfall_kwh
        )

    return StationDelta(
        horizon_battery_kwh=after.horizon_battery_stored_kwh - before.horizon_battery_stored_kwh,
        horizon_output_kwh=after.horizon_output_kwh - before.horizon_output_kwh,
        horizon_grid_input_kwh=after.horizon_grid_input_kwh - before.horizon_grid_input_kwh,
        original_deadline_shortfall_kwh=shortfall_delta("original"),
        effective_deadline_shortfall_kwh=shortfall_delta("effective"),
        cost_vnd=after.horizon_energy_cost_vnd - before.horizon_energy_cost_vnd,
    )


def _kind(patch: ReviseVehicle) -> ConcessionKind:
    if patch.deadline is None:
        return ConcessionKind.SOC
    return ConcessionKind.DEADLINE if patch.target_soc is None else ConcessionKind.COMBINED


async def evaluate_candidate_patch(
    snapshot: CapturedSnapshot,
    baseline: NegotiationRollout,
    patch: ReviseVehicle,
    *,
    source: OptionSource = OptionSource.INITIAL,
    cancel_event: asyncio.Event | None = None,
    live_busy_probe: LiveBusyProbe | None = None,
) -> CandidateEvaluation:
    """Verify one candidate against a complete, unpatched branch from exactly this snapshot."""
    verify_snapshot_integrity(snapshot)
    rejection = _branch_rejection(snapshot, baseline)
    if rejection:
        return CandidateEvaluation(rejection=rejection)
    subject = _snapshot_booking(snapshot, patch.booking_id)
    if subject is None:
        return CandidateEvaluation(rejection=CandidateRejection.INVALID_PATCH)
    try:
        prepared = _prepare_revision(snapshot, subject, patch)
    except ValueError:
        return CandidateEvaluation(rejection=CandidateRejection.INVALID_PATCH)
    revised = prepared.revised_booking
    if _required_horizon(snapshot, revised.request.deadline) > snapshot.envelope.horizon_minutes:
        return CandidateEvaluation(rejection=CandidateRejection.INSUFFICIENT_EVIDENCE)
    before = next(row.effective for row in baseline.outcomes if row.booking_id == subject.booking_id)
    if before.status == SlaStatus.MET:
        return CandidateEvaluation(rejection=CandidateRejection.SUBJECT_ALREADY_MET)
    peer_rejection, _, _ = _peer_rejection(snapshot, subject.booking_id, baseline)
    if before.status not in _OBSERVED or peer_rejection:
        return CandidateEvaluation(rejection=CandidateRejection.INSUFFICIENT_EVIDENCE)
    if not check_optimistic_energy_bound(snapshot, revised):
        return CandidateEvaluation(rejection=CandidateRejection.OPTIMISTIC_ENERGY_BOUND)
    patch_sha = canonical_sha256(prepared.patch.model_dump(mode="json"))
    patched = await _rollout(snapshot, prepared, cancel_event=cancel_event, live_busy_probe=live_busy_probe)
    rejection = _branch_rejection(snapshot, patched, patch_sha256=patch_sha, revised=revised)
    if rejection:
        return CandidateEvaluation(rejection=rejection, simulated=True)
    ledger = patched.branch.outcome_ledger
    if (
        patched.branch.blocked_command_count
        or patched.branch.pending_approval_count_end
        or ledger.horizon_pending_approval_command_count
        or patched.branch.safety_hold_booking_ids_end
    ):
        return CandidateEvaluation(rejection=CandidateRejection.CONDITIONAL_DISPATCH, simulated=True)
    after = next(row.effective for row in patched.outcomes if row.booking_id == subject.booking_id)
    if after.status == SlaStatus.UNOBSERVED:
        return CandidateEvaluation(rejection=CandidateRejection.INSUFFICIENT_EVIDENCE, simulated=True)
    if after.status != SlaStatus.MET:
        return CandidateEvaluation(rejection=CandidateRejection.SUBJECT_MISS, simulated=True)
    rejection, peer_count, max_increase = _peer_rejection(snapshot, subject.booking_id, baseline, patched)
    if rejection:
        return CandidateEvaluation(rejection=rejection, simulated=True)
    return CandidateEvaluation(
        simulated=True,
        option=ConcessionOption(
            option_id="opt-"
            + canonical_sha256({"snapshot": snapshot.envelope.snapshot_digest, "patch": patch_sha})[:32],
            source=source,
            kind=_kind(prepared.patch),
            patch=prepared.patch,
            patch_sha256=patch_sha,
            original=_commitment(subject.initial_request()),
            current=_commitment(subject.request),
            revised=after,
            deadline_extension_minutes=(after.deadline - subject.request.deadline) / _MINUTE,
            target_reduction_pp=subject.request.soc_target - after.target_soc_pct,
            projected_battery_kwh=next(
                row.horizon_battery_stored_kwh for row in ledger.vehicles if row.booking_id == subject.booking_id
            ),
            peer_count_verified=peer_count,
            max_peer_shortfall_increase_kwh=max_increase,
            station_delta=_station_delta(baseline, patched),
            provenance=_provenance(snapshot),
        ),
    )


def _limit_during_window(
    installed: float,
    initial: float,
    changes: list[tuple[datetime, float]],
    start: datetime,
    end: datetime,
) -> bool:
    if start >= end:
        return False
    current = initial
    for at, value in sorted(changes):
        if at > start and current < installed:
            return True
        if at >= end:
            break
        current = value
    return current < installed


def classify_conflict(
    snapshot: CapturedSnapshot, subject: Booking, *, trigger: StationEvent | None = None
) -> tuple[tuple[ConflictEvidence, ...], int, int]:
    cfg, manifest = snapshot.station_config, snapshot.event_manifest
    zone = subject.request.zone
    session = snapshot.physics_state["sessions"][subject.booking_id]
    ports = [port for port in cfg.connectors if port.zone == zone]
    cabinets = [cab for cab in cfg.cabinets if cab.zone == zone]
    compatible_ids = {port.connector_id for port in ports}
    plugged = session["connector_id"]
    affected_cabinets = {port.cabinet_id for port in ports if plugged is None or plugged == port.connector_id}
    earliest = max(manifest.as_of, datetime.fromisoformat(session["arrival_at"]))
    deadline = subject.request.deadline
    events = manifest.known_limit_events
    evidence = []
    installed = cfg.grid_input_limit_kw or cfg.power_limit_kw
    if cfg.supply_mode == SupplyMode.SHARED and _limit_during_window(
        installed,
        manifest.effective_grid_limit_kw_at_capture,
        [
            (event.effective_at, event.grid_input_kw)
            for event in events
            if event.effective_at > manifest.as_of and event.grid_input_kw is not None
        ],
        earliest,
        deadline,
    ):
        evidence.append(ConflictEvidence.GRID_LIMIT)
    if any(
        _limit_during_window(
            cab.output_limit_kw,
            cab.output_limit_kw,
            [
                (event.effective_at, event.cabinet_output_kw[cab.cabinet_id])
                for event in events
                if cab.cabinet_id in event.cabinet_output_kw
            ],
            earliest,
            deadline,
        )
        for cab in cabinets
        if cab.cabinet_id in affected_cabinets
    ):
        evidence.append(ConflictEvidence.CABINET_LIMIT)
    if compatible_ids.intersection(manifest.active_faulted_connectors) or (
        trigger is not None
        and trigger.type == EventType.CONNECTOR_FAULT
        and trigger.occurred_at <= manifest.as_of < deadline
        and trigger.connector_id in compatible_ids
        and trigger.occurred_at >= datetime.fromisoformat(session["arrival_at"])
    ):
        evidence.append(ConflictEvidence.COMPATIBLE_CONNECTOR_FAULT)
    if session["state"] == "QUEUED":
        evidence.append(ConflictEvidence.WAIT_FOR_CONNECTOR)
    return tuple(evidence or [ConflictEvidence.UNKNOWN_CAUSE]), len(ports), len(cabinets)


def _candidate_strata(
    snapshot: CapturedSnapshot, subject: Booking, config: NegotiationConfig
) -> tuple[tuple[ReviseVehicle, ...], ...]:
    now = snapshot.envelope.as_of
    # Align down so a candidate never exceeds the requested/configured extension.
    deadlines = tuple(
        now + ((subject.request.deadline + timedelta(minutes=step) - now) // _MINUTE) * _MINUTE
        for step in config.deadline_steps_minutes
    )
    targets = tuple(
        subject.request.soc_target - step
        for step in config.target_steps_pp
        if subject.request.soc_target - step > subject.request.soc_now
    )

    def patch(deadline=None, target=None) -> ReviseVehicle:
        return ReviseVehicle(op="revise_vehicle", booking_id=subject.booking_id, deadline=deadline, target_soc=target)

    combos = sorted(product(range(len(deadlines)), range(len(targets))), key=lambda p: (sum(p), *p))
    return (
        tuple(patch(deadline=deadline) for deadline in deadlines),
        tuple(patch(target=target) for target in targets),
        tuple(patch(deadlines[d], targets[t]) for d, t in combos),
    )


def _search_outcome(options: list[ConcessionOption], diagnostics: list[CandidateDiagnostic]) -> CandidateSearchOutcome:
    if options:
        return CandidateSearchOutcome.FEASIBLE_FOUND
    reasons = {row.rejection for row in diagnostics}
    if CandidateRejection.INSUFFICIENT_EVIDENCE in reasons:
        return CandidateSearchOutcome.INSUFFICIENT_HORIZON_EVIDENCE
    if reasons == {CandidateRejection.OPTIMISTIC_ENERGY_BOUND}:
        return CandidateSearchOutcome.REJECTED_BY_OPTIMISTIC_ENERGY_BOUND
    return CandidateSearchOutcome.NO_FEASIBLE_CANDIDATE_FOUND_WITHIN_BUDGET


async def negotiate_on_snapshot(
    snapshot: CapturedSnapshot,
    booking_id: str,
    *,
    config: NegotiationConfig | None = None,
    trigger: StationEvent | None = None,
    cancel_event: asyncio.Event | None = None,
    live_busy_probe: LiveBusyProbe | None = None,
) -> ConflictScanResult:
    """One bounded subject job. Run only after Tier-1 replan on the authoritative runtime."""
    cfg = config or load_negotiation_config()
    started = perf_counter()
    verify_snapshot_integrity(snapshot)
    subject = _snapshot_booking(snapshot, booking_id)
    session = snapshot.physics_state["sessions"].get(booking_id)
    required = _required_horizon(snapshot)
    observed = snapshot.envelope.horizon_minutes
    counts = {"baseline_rollouts": 0, "candidate_rollouts": 0}

    def result(outcome: ScanOutcome, **details) -> ConflictScanResult:
        return ConflictScanResult(
            outcome=outcome,
            required_horizon_minutes=required,
            observed_horizon_minutes=observed,
            **counts,
            latency_ms=(perf_counter() - started) * 1000,
            **details,
        )

    if cancel_event is not None and cancel_event.is_set():
        return result(ScanOutcome.CANCELLED)
    if (
        snapshot.pending_safety_events
        or booking_id in snapshot.safety_hold_booking_ids
        or (trigger is not None and trigger.type == EventType.HARD_LIMIT_VIOLATED)
    ):
        return result(ScanOutcome.DEFERRED_SAFETY)
    if subject is None or session is None:
        return result(ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE, skip_reason="subject_outside_cohort")
    if session["state"] == "DEPARTED" or subject.request.deadline <= snapshot.envelope.as_of:
        return result(ScanOutcome.NO_CONFLICT, skip_reason="commitment_no_longer_prospective")
    if session["state"] != "NOT_ARRIVED" and (
        session["current_capacity_kwh"]
        >= session["battery_capacity_kwh"] * subject.request.soc_target / 100 - SLA_TOL_KWH
    ):
        return result(ScanOutcome.NO_CONFLICT, skip_reason="target_already_attained")
    if required > observed or observed > cfg.horizon_limit_minutes:
        return result(ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE, skip_reason="horizon_limit")
    try:
        async with asyncio.timeout(cfg.timeout_s):
            counts["baseline_rollouts"] = 1
            baseline = await run_negotiation_baseline(
                snapshot, cancel_event=cancel_event, live_busy_probe=live_busy_probe
            )
            rejection = _branch_rejection(snapshot, baseline)
            if rejection:
                return result(
                    ScanOutcome.DEFERRED_SAFETY
                    if rejection == CandidateRejection.HARD_SAFETY
                    else ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE,
                    skip_reason=rejection.value,
                )
            sla = next(row for row in baseline.outcomes if row.booking_id == booking_id)
            totals = summarize_dual_sla(baseline.outcomes)
            if sla.effective.status == SlaStatus.UNOBSERVED:
                return result(
                    ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE,
                    baseline_sla=totals,
                    skip_reason=sla.effective.evidence.value,
                )
            if sla.effective.status != SlaStatus.MISSED:
                return result(ScanOutcome.NO_CONFLICT, baseline_sla=totals, skip_reason=sla.effective.status.value)
            evidence, port_count, cabinet_count = classify_conflict(snapshot, subject, trigger=trigger)
            conflict = DetectedConflict(
                station_id=snapshot.envelope.station_id,
                booking_id=booking_id,
                owner_id=subject.resident_id,
                zone=subject.request.zone,
                original=sla.original,
                effective=sla.effective,
                evidence=evidence,
                compatible_connector_count=port_count,
                compatible_cabinet_count=cabinet_count,
                provenance=_provenance(snapshot),
            )
            options: list[ConcessionOption] = []
            diagnostics: list[CandidateDiagnostic] = []
            for stratum in _candidate_strata(snapshot, subject, cfg):
                for patch in stratum:
                    evaluation = await evaluate_candidate_patch(
                        snapshot, baseline, patch, cancel_event=cancel_event, live_busy_probe=live_busy_probe
                    )
                    if evaluation.rejection is not None:
                        diagnostics.append(
                            CandidateDiagnostic(
                                kind=_kind(patch),
                                patch=patch,
                                rejection=evaluation.rejection,
                                simulated=evaluation.simulated,
                            )
                        )
                    if evaluation.option is not None:
                        options.append(evaluation.option)
                    if evaluation.simulated:
                        counts["candidate_rollouts"] += 1
                        break
            if cancel_event is not None and cancel_event.is_set():
                return result(ScanOutcome.CANCELLED)
            proposal = ProposalRecord(
                proposal_id="neg-" + uuid4().hex,
                created_at=snapshot.envelope.as_of,
                expires_at=snapshot.envelope.as_of + timedelta(minutes=cfg.proposal_ttl_minutes),
                conflict=conflict,
                options=tuple(options),
                search_outcome=_search_outcome(options, diagnostics),
                diagnostics=tuple(diagnostics),
                latency_ms=(perf_counter() - started) * 1000,
                subject_fingerprint=subject_commitment_fingerprint(subject),
            )
            return result(ScanOutcome.CONFIRMED, conflict=conflict, proposal=proposal, baseline_sla=totals)
    except SandboxCancelledError:
        return result(ScanOutcome.CANCELLED)
    except TimeoutError:
        return result(ScanOutcome.TIMEOUT)


async def scan_and_propose_negotiations(
    runtime: StationRuntime,
    booking_id: str,
    *,
    config: NegotiationConfig | None = None,
    trigger: StationEvent | None = None,
    cancel_event: asyncio.Event | None = None,
) -> ConflictScanResult:
    """Capture without advancing the live clock. Callers schedule one bounded job per subject."""
    cfg = config or load_negotiation_config()
    started = perf_counter()

    def deferred(outcome, reason=None) -> ConflictScanResult:
        return ConflictScanResult(outcome=outcome, skip_reason=reason, latency_ms=(perf_counter() - started) * 1000)

    if cancel_event is not None and cancel_event.is_set():
        return deferred(ScanOutcome.CANCELLED)
    if runtime.has_pending_safety() or (trigger and trigger.type == EventType.HARD_LIMIT_VIOLATED):
        return deferred(ScanOutcome.DEFERRED_SAFETY)
    as_of = runtime.simulator.now
    bookings = runtime.store.active_bookings()
    deadlines = tuple(b.request.deadline for b in bookings)
    extensions = tuple(
        b.request.deadline + timedelta(minutes=cfg.deadline_steps_minutes[-1])
        for b in bookings
        if b.booking_id == booking_id
    )
    horizon = min(cfg.horizon_limit_minutes, _required_minutes(as_of, deadlines + extensions))
    try:
        async with asyncio.timeout(cfg.timeout_s):
            snapshot = await capture_atomic_snapshot(runtime, horizon_minutes=horizon)
            if snapshot.plan is None:
                return deferred(ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE, "tier_1_plan_unavailable")
            result = await negotiate_on_snapshot(
                snapshot,
                booking_id,
                config=cfg,
                trigger=trigger,
                cancel_event=cancel_event,
                live_busy_probe=lambda: runtime.lock.locked() or runtime.has_pending_safety(),
            )
            if runtime.has_pending_safety():
                return deferred(ScanOutcome.DEFERRED_SAFETY)
            return result.model_copy(update={"latency_ms": (perf_counter() - started) * 1000})
    except SnapshotNotReadyError as exc:
        outcome = (
            ScanOutcome.DEFERRED_SAFETY
            if exc.reason in _SAFETY_NOT_READY
            else ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE
        )
        return deferred(outcome, exc.reason.value)
    except TimeoutError:
        return deferred(ScanOutcome.TIMEOUT)


async def evaluate_counter_offer(
    snapshot: CapturedSnapshot,
    baseline: NegotiationRollout,
    booking_id: str,
    counter: ResidentCounterOffer,
    *,
    config: NegotiationConfig | None = None,
    cancel_event: asyncio.Event | None = None,
    live_busy_probe: LiveBusyProbe | None = None,
) -> CandidateEvaluation:
    """Verify at most one explicit counteroffer. Missing permissions remain unknown."""
    subject = _snapshot_booking(snapshot, booking_id)
    invalid = CandidateEvaluation(rejection=CandidateRejection.INVALID_PATCH)
    if subject is None or counter.intent != CounterOfferIntent.COUNTER_OFFER or counter.requires_clarification:
        return invalid
    request = subject.request
    target = counter.desired_target_soc_pct
    floor = counter.minimum_target_soc_pct
    deadline = counter.latest_deadline
    if floor is not None and (floor > request.soc_target or target is not None and floor > target):
        return invalid
    if target is not None and (
        target > request.soc_target or target < request.soc_target and counter.allow_target_soc_reduction is not True
    ):
        return invalid
    if deadline is not None and (
        deadline < request.deadline or deadline > request.deadline and counter.allow_deadline_extension is not True
    ):
        return invalid
    if target is None and counter.allow_target_soc_reduction is True:
        target = floor
    if target == request.soc_target:
        target = None
    if deadline == request.deadline:
        deadline = None
    if target is None and deadline is None:
        return invalid
    cfg = config or load_negotiation_config()
    if snapshot.envelope.horizon_minutes > cfg.horizon_limit_minutes:
        return CandidateEvaluation(rejection=CandidateRejection.INSUFFICIENT_EVIDENCE)
    patch = ReviseVehicle(op="revise_vehicle", booking_id=booking_id, target_soc=target, deadline=deadline)
    async with asyncio.timeout(cfg.timeout_s):
        return await evaluate_candidate_patch(
            snapshot,
            baseline,
            patch,
            source=OptionSource.COUNTER_OFFER,
            cancel_event=cancel_event,
            live_busy_probe=live_busy_probe,
        )


def project_proposal_for_resident(proposal: ProposalRecord, actor: ActorContext) -> ResidentProposal:
    """Return only the resident allowlist for the same station and owner."""
    conflict = proposal.conflict
    if actor.role != Role.RESIDENT or actor.actor_id != conflict.owner_id or actor.station_id != conflict.station_id:
        raise PermissionError("Negotiation proposal unavailable")
    options = tuple(
        ResidentOption(
            option_id=option.option_id,
            patch_sha256=option.patch_sha256,
            kind=option.kind,
            target_soc_pct=option.revised.target_soc_pct,
            deadline=option.revised.deadline,
            deadline_extension_minutes=option.deadline_extension_minutes,
            target_reduction_pp=option.target_reduction_pp,
            predicted_soc_pct=option.revised.soc_at_deadline_pct,
            predicted_crossing_at=option.revised.crossing_at,
        )
        for option in proposal.options
        if not option.invalidated
        and option.revised.status == SlaStatus.MET
        and option.revised.soc_at_deadline_pct is not None
    )
    explanation = (
        "Mô phỏng theo trạng thái và sự kiện trạm đã biết dự báo xe sẽ thiếu pin vào hạn hiện tại. "
        "Các lựa chọn đã đạt mục tiêu mới và vượt qua kiểm tra ảnh hưởng đến cam kết sạc khác trong kịch bản này. "
        "Kết quả có thể thay đổi khi điều kiện trạm thay đổi."
        if options
        else "Mô phỏng dự báo xe sẽ thiếu pin vào hạn hiện tại. Lượt kiểm tra này chưa xác minh được phương án thay đổi."
    )
    return ResidentProposal(
        proposal_id=proposal.proposal_id,
        version=proposal.version,
        status=proposal.status,
        expires_at=proposal.expires_at,
        original=Commitment(target_soc_pct=conflict.original.target_soc_pct, deadline=conflict.original.deadline),
        current=Commitment(target_soc_pct=conflict.effective.target_soc_pct, deadline=conflict.effective.deadline),
        current_predicted_shortfall_kwh=conflict.effective.shortfall_kwh,
        options=options,
        explanation=explanation,
        booking_id=conflict.booking_id,
        chosen_option_id=proposal.chosen_option_id,
        applied=proposal.applied,
    )


def project_proposal_for_operator(proposal: ProposalRecord, actor: ActorContext) -> OperatorProposal:
    conflict = proposal.conflict
    if actor.role != Role.OPERATOR or actor.station_id != conflict.station_id:
        raise PermissionError("Negotiation proposal unavailable")
    return OperatorProposal(
        proposal_id=proposal.proposal_id,
        version=proposal.version,
        status=proposal.status,
        station_id=conflict.station_id,
        booking_id=conflict.booking_id,
        expires_at=proposal.expires_at,
        original=conflict.original,
        effective=conflict.effective,
        evidence=conflict.evidence,
        search_outcome=proposal.search_outcome,
        available_option_count=sum(not option.invalidated for option in proposal.options),
    )
