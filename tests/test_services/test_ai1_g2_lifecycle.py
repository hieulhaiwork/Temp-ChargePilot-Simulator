"""Comprehensive Gate G2 (Proposal Lifecycle & Safe Apply) + R02/R03/R04 verification suite."""

import asyncio
from datetime import datetime, timedelta

import pytest

from src.models.api import ErrorCode, NotificationKind
from src.models.charging import Booking, ConsentScope, StrategyName
from src.models.control import ApprovalStatus, Role
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.models.negotiation import (
    CandidateSearchOutcome,
    NegotiationApprovalRequest,
    NegotiationDecisionOutcome,
    NegotiationRejectRequest,
    ProposalStatus,
    ScanOutcome,
    SlaStatus,
)
from src.models.simulation import Incident, IncidentType
from src.models.what_if import ReviseVehicle
from src.services import catalog, control_loop, repository, runtime
from src.services.admission import evaluate as evaluate_admission
from src.services.catalog import get_vehicle, load_negotiation_config
from src.services.copilot import negotiation as negotiation_module
from src.services.copilot import negotiation_lifecycle
from src.services.copilot.negotiation import (
    evaluate_candidate_patch,
    run_negotiation_baseline,
)
from src.services.copilot.negotiation_lifecycle import (
    NegotiationCoordinator,
    approve_proposal,
    expire_overdue_proposals,
    get_operator_proposal,
    get_resident_proposal,
    list_operator_proposals,
    list_resident_proposals,
    reconcile_pending_negotiations,
    reject_proposal,
)
from src.services.copilot.snapshot import canonical_sha256, capture_atomic_snapshot
from src.services.energy import estimate_energy
from src.services.errors import DomainError
from src.services.runtime import DispatchSinks, RuntimeStore, StationRuntime, make_scheduler, make_station, visit_of
from tests.factories import NOW, VN
from tests.factories import booking as make_booking


def _seed_user(user_id: str, role: Role = Role.RESIDENT) -> UserRecord:
    user = UserRecord(
        user_id=user_id,
        email=f"{user_id}@chargepilot.invalid",
        password_hash=None,
        role=role,
        display_name=user_id,
        created_at=NOW,
    )
    repository.upsert_user(user)
    return user


def _db_runtime(
    strategy: StrategyName = StrategyName.SIM_B0,
    *,
    start=None,
) -> StationRuntime:
    """Real HybridStation backed by the SQLite repository (same wiring as live, deterministic clock)."""
    config = catalog.load_station_config()
    tariff = catalog.load_tariff()
    sim_start = start or NOW.astimezone(VN)
    station = make_station(config, sim_start)
    scheduler = make_scheduler(strategy, lambda: station)
    rt_ref: list[StationRuntime] = []

    async def notify(message, resident_id):
        return None

    store = RuntimeStore(
        active_bookings=lambda: repository.list_bookings(statuses=runtime.ACTIVE),
        get_booking=repository.get_booking,
        save_booking=lambda b: repository.save_booking(b),
        save_plan=repository.save_plan,
        record_event=repository.append_event,
        record_load=repository.append_load_point,
        pending_approvals=lambda: repository.list_approvals(status=ApprovalStatus.PENDING),
        add_notification=repository.add_notification,
        save_trace=lambda trace, closed: rt_ref[0].recorder.decision_traces.append(trace) if closed else None,
    )
    rt = StationRuntime(
        config=config,
        tariff=tariff,
        simulator=station,
        scheduler=scheduler,
        forecaster=None,
        clock=lambda: station.now,
        sinks=DispatchSinks(
            log_decision=lambda entry: repository.append_decision(entry),
            save_approval=repository.save_approval,
            notify=notify,
        ),
        store=store,
        live=False,
    )
    rt_ref.append(rt)
    return rt


def _add_db_booking(
    rt: StationRuntime,
    booking_id: str,
    *,
    resident_id: str | None = None,
    zone: str = "AC",
    hours: float = 200 / 60,
    target_soc: float = 80.0,
    soc_now: float = 20.0,
    cap: float | None = None,
    arrival=None,
    consent: ConsentScope | None = None,
) -> Booking:
    owner = resident_id or f"res-{booking_id}"
    _seed_user(owner)
    now = rt.clock()
    b = make_booking(
        booking_id,
        zone=zone,
        hours=hours,
        cap=cap,
        now=now,
        arrival=arrival,
    )
    req = b.request.model_copy(update={"soc_now": soc_now, "soc_target": target_soc})
    vehicle = get_vehicle(req.vehicle_model)
    energy = estimate_energy(vehicle, soc_now, target_soc)
    b = b.model_copy(
        update={
            "resident_id": owner,
            "request": req,
            "energy": energy,
            "created_at": now - timedelta(minutes=1),
            **({"consent": consent} if consent is not None else {}),
        }
    )
    repository.save_booking(b)
    rt.booking_version += 1
    rt.simulator.upsert_vehicle(visit_of(b, now))
    return b


async def _replan(rt: StationRuntime) -> None:
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=rt.clock()), rt)


# ---- 1. End-to-End G2 Lifecycle + Safe Apply + DB Restart Hydration (Gate B / R04) -------


@pytest.mark.parametrize("strategy", [StrategyName.SIM_B0, StrategyName.SIM_M3A, StrategyName.SIM_M3B])
async def test_g2_e2e_conflict_propose_approve_reverify_apply_guard_replan_and_restart(clean_db, strategy):
    rt = _db_runtime(strategy, start=datetime(2026, 11, 23, 12, 0, tzinfo=VN))
    custom_consent = ConsentScope(
        max_start_delay_minutes=24 * 60, allow_power_reduction=True, emergency_curtailment=False
    )
    subject = _add_db_booking(rt, "sub-e2e", hours=200 / 60, target_soc=80.0, consent=custom_consent)
    peer = _add_db_booking(rt, "peer-e2e", zone="DC", hours=2.0, target_soc=21.0)
    await _replan(rt)

    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()

    assert scan.outcome == ScanOutcome.CONFIRMED
    assert scan.proposal is not None and scan.proposal.options
    proposal = scan.proposal
    assert proposal.status == ProposalStatus.PROPOSED
    assert not proposal.applied

    # Notification emitted strictly after durable persistence.
    notes = repository.list_notifications(subject.resident_id)
    assert len(notes) == 1 and notes[0].proposal_id == proposal.proposal_id
    assert notes[0].kind == NotificationKind.APPROVAL_REQUEST

    chosen = proposal.options[0]
    approve_req = NegotiationApprovalRequest(
        proposal_version=proposal.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
        note="Đồng ý gia hạn",
    )
    result = await approve_proposal(
        proposal.proposal_id,
        approve_req,
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-e2e-approve-001",
    )

    assert result.outcome == NegotiationDecisionOutcome.APPLIED
    assert result.applied is True and result.replayed is False
    assert result.proposal.status == ProposalStatus.APPLIED
    assert result.proposal.chosen_option_id == chosen.option_id
    assert result.original_commitment.target_soc_pct == 80.0
    assert result.original_commitment.deadline == subject.request.deadline
    assert result.effective_commitment.target_soc_pct == chosen.revised.target_soc_pct
    assert result.effective_commitment.deadline == chosen.revised.deadline

    # Verify DB persistence: Booking, Proposal, Consent, Revision, untouched consent scope.
    persisted_booking = repository.get_booking(subject.booking_id)
    assert persisted_booking is not None
    assert persisted_booking.initial_request() == subject.request
    assert persisted_booking.initial_energy() == subject.energy
    assert persisted_booking.request.deadline == chosen.revised.deadline
    assert persisted_booking.request.soc_target == chosen.revised.target_soc_pct
    assert persisted_booking.consent == custom_consent  # explicit acceptance never widens consent

    persisted_prop = repository.get_negotiation_proposal(proposal.proposal_id)
    assert persisted_prop is not None and persisted_prop.status == ProposalStatus.APPLIED
    assert persisted_prop.applied is True and persisted_prop.recovery_required is False
    assert persisted_prop.reverification_provenance is not None

    consents = repository.list_negotiation_consents(proposal_id=proposal.proposal_id)
    assert len(consents) == 1 and consents[0].decision == "approve"
    assert consents[0].option_id == chosen.option_id and consents[0].patch_sha256 == chosen.patch_sha256

    revisions = repository.list_vehicle_revisions(booking_id=subject.booking_id)
    assert len(revisions) == 1 and revisions[0].status == "applied"
    assert revisions[0].original.deadline == subject.request.deadline
    assert revisions[0].revised.deadline == chosen.revised.deadline

    # Next capture_atomic_snapshot succeeds without INCONSISTENT_COHORT.
    next_snap = await capture_atomic_snapshot(rt, horizon_minutes=260)
    snap_sub = next(b for b in next_snap.known_bookings if b.booking_id == subject.booking_id)
    assert snap_sub.request.deadline == chosen.revised.deadline
    assert snap_sub.initial_request().deadline == subject.request.deadline

    # Simulated restart: fresh HybridStation hydrated strictly from DB repository.
    restarted = _db_runtime(strategy, start=rt.simulator.now)
    for b in repository.list_bookings(statuses=runtime.ACTIVE):
        restarted.simulator.upsert_vehicle(visit_of(b, restarted.simulator.now))
    await _replan(restarted)

    post_restart_snap = await capture_atomic_snapshot(restarted, horizon_minutes=260)
    baseline_after = await run_negotiation_baseline(post_restart_snap)
    dual = next(row for row in baseline_after.outcomes if row.booking_id == subject.booking_id)
    # Optimizer follows revised Effective SLA (MET) while historical Original SLA stays MISSED!
    assert dual.effective.status == SlaStatus.MET
    assert dual.original.status == SlaStatus.MISSED
    assert dual.original.deadline == subject.request.deadline
    assert dual.effective.deadline == chosen.revised.deadline
    peer_dual = next(row for row in baseline_after.outcomes if row.booking_id == peer.booking_id)
    assert peer_dual.effective.status == SlaStatus.MET


# ---- 2. R02 — Live Revision Parity: Already-Attained DC & Faulted-Queued-to-Finished -----


async def test_r02_live_apply_already_attained_dc_matches_sandbox_and_releases_connector(clean_db):
    """R02 probe: DC target 80% -> charge 10 min (~36.3% SOC) -> revise target below actual SOC.

    G2 apply MUST use `revise_vehicle_commitment` (finish_if_attained=True) so live transitions
    CHARGING -> FINISHED with completed_at=12:10, matching sandbox and triggering DC unplug delay.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    dc = _add_db_booking(rt, "dc-attained", zone="DC", hours=0.5, target_soc=80.0, soc_now=20.0)
    await _replan(rt)
    rt.advance_clock(minutes=10)
    await _replan(rt)

    phys_before = rt.simulator.snapshot_physics_state()
    actual_soc_pct = phys_before["sessions"][dc.booking_id]["current_soc"] * 100
    assert phys_before["sessions"][dc.booking_id]["state"] == "CHARGING"
    assert actual_soc_pct > 30.0
    reduced_target = round(actual_soc_pct - 0.1, 4)

    # Create a real verified proposal at T1 whose option reduces target below current actual SOC.
    snap = await capture_atomic_snapshot(rt, horizon_minutes=40)
    baseline = await run_negotiation_baseline(snap)
    ev = await evaluate_candidate_patch(
        snap,
        baseline,
        ReviseVehicle(op="revise_vehicle", booking_id=dc.booking_id, target_soc=reduced_target),
    )
    assert ev.option is not None
    assert ev.option.revised.status == SlaStatus.MET

    # Persist proposal through coordinator/repository path and approve via G2 safe apply.
    base_scan = await negotiation_module.negotiate_on_snapshot(snap, dc.booking_id)
    assert base_scan.outcome == ScanOutcome.CONFIRMED and base_scan.proposal is not None
    prop = base_scan.proposal.model_copy(
        update={"options": (ev.option,), "search_outcome": CandidateSearchOutcome.FEASIBLE_FOUND}
    )
    outcome, saved = repository.persist_negotiation_proposal(
        prop, now=rt.simulator.now, cooldown_minutes=5, deterioration_kwh=2.0
    )
    assert outcome == "created"

    applied = await approve_proposal(
        saved.proposal_id,
        NegotiationApprovalRequest(
            proposal_version=saved.version,
            option_id=ev.option.option_id,
            patch_sha256=ev.option.patch_sha256,
            confirm=True,
        ),
        dc.resident_id,
        rt=rt,
        idempotency_key="idem-r02-attained",
    )
    assert applied.applied is True

    phys_after = rt.simulator.snapshot_physics_state()
    sess = phys_after["sessions"][dc.booking_id]
    assert sess["state"] == "FINISHED"
    assert sess["completed_at"] == rt.simulator.now.isoformat()
    assert sess["current_capacity_kwh"] == phys_before["sessions"][dc.booking_id]["current_capacity_kwh"]

    # Subsequent replan must NOT overwrite FINISHED state or original_request.
    await _replan(rt)
    assert rt.simulator.snapshot_physics_state()["sessions"][dc.booking_id]["state"] == "FINISHED"
    assert repository.get_booking(dc.booking_id).initial_request().soc_target == 80.0

    # Snapshot after apply succeeds without INCONSISTENT_COHORT.
    snap_post = await capture_atomic_snapshot(rt, horizon_minutes=40)
    assert snap_post.known_bookings[0].request.soc_target == reduced_target

    # Advancing by DC unplug delay releases the connector cleanly.
    delay = rt.simulator.scenario.delay
    rt.advance_clock(minutes=delay)
    await _replan(rt)
    assert rt.simulator.snapshot_physics_state()["sessions"][dc.booking_id]["state"] == "DEPARTED"


async def test_r02_faulted_dc_queued_to_finished_invariants_restored_dispatch_and_departure(clean_db):
    """R02 fault probe: DC charges 10 min -> both DC ports fault -> vehicle returns QUEUED ->
    target reduced below actual SOC -> FINISHED while remaining in raw queue.waiting until departure.
    Public queue, dispatch, scheduling_observation, waiting_after_plan, and admission MUST NOT count FINISHED;
    restored connector dispatches the waiting peer; departure removes cleanly with zero crash.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    faulted_dc = _add_db_booking(rt, "dc-faulted", zone="DC", hours=1.0, target_soc=80.0, soc_now=20.0)
    await _replan(rt)
    rt.advance_clock(minutes=10)
    await _replan(rt)

    # Fault both DC ports -> dc-faulted is unplugged and returned to QUEUED.
    for cid in ("DC-01-1", "DC-01-2"):
        evts = rt.simulator.inject_incident(Incident(at_minute=0, type=IncidentType.CONNECTOR_FAULT, connector_id=cid))
        rt.queue_events(evts)
    waiter_dc = _add_db_booking(rt, "dc-waiter", zone="DC", hours=1.0, target_soc=40.0, soc_now=20.0)
    await _replan(rt)

    phys = rt.simulator.snapshot_physics_state()
    assert phys["sessions"][faulted_dc.booking_id]["state"] == "QUEUED"
    assert faulted_dc.booking_id in phys["queues_by_zone"]["DC"]
    actual_soc_pct = phys["sessions"][faulted_dc.booking_id]["current_soc"] * 100
    reduced_target = round(actual_soc_pct - 0.1, 4)

    # Verify via G2 safe apply path (target reduction below actual SOC while fault-queued).
    snap = await capture_atomic_snapshot(rt, horizon_minutes=90)
    baseline = await run_negotiation_baseline(snap)
    ev = await evaluate_candidate_patch(
        snap,
        baseline,
        ReviseVehicle(op="revise_vehicle", booking_id=faulted_dc.booking_id, target_soc=reduced_target),
    )
    assert ev.option is not None
    base_scan = await negotiation_module.negotiate_on_snapshot(snap, faulted_dc.booking_id)
    assert base_scan.proposal is not None
    prop = base_scan.proposal.model_copy(
        update={"options": (ev.option,), "search_outcome": CandidateSearchOutcome.FEASIBLE_FOUND}
    )
    _, saved = repository.persist_negotiation_proposal(
        prop, now=rt.simulator.now, cooldown_minutes=5, deterioration_kwh=2.0
    )

    res = await approve_proposal(
        saved.proposal_id,
        NegotiationApprovalRequest(
            proposal_version=saved.version,
            option_id=ev.option.option_id,
            patch_sha256=ev.option.patch_sha256,
            confirm=True,
        ),
        faulted_dc.resident_id,
        rt=rt,
        idempotency_key="idem-r02-fault-queued",
    )
    assert res.applied is True

    # Invariants immediately after apply:
    phys_post = rt.simulator.snapshot_physics_state()
    assert phys_post["sessions"][faulted_dc.booking_id]["state"] == "FINISHED"
    assert phys_post["sessions"][faulted_dc.booking_id]["completed_at"] is None
    # Raw queue retains unplugged present vehicle for QueueController.advance() departure removal.
    assert faulted_dc.booking_id in phys_post["queues_by_zone"]["DC"]
    # ALL public/planning/dispatch queue outputs exclude FINISHED!
    assert faulted_dc.booking_id not in rt.simulator.state().queue
    assert faulted_dc.booking_id not in rt.simulator.dispatch_observation("DC").waiting
    assert faulted_dc.booking_id not in rt.simulator.scheduling_observation(1).queues["DC"]
    assert waiter_dc.booking_id in rt.simulator.state().queue

    # DecisionTrace waiting_after_plan excludes FINISHED.
    last_approved = rt.scheduler.last_approved
    assert last_approved is not None
    facts = rt.simulator.planned_decision_facts(last_approved, labels=rt.simulator.decision_labels())
    assert faulted_dc.booking_id not in facts["dispatch"]["DC"]["waiting_after_plan"]

    # Admission for a third DC vehicle must NOT count FINISHED in queue_position.
    probe_dc = make_booking("dc-probe", zone="DC", hours=1.0, now=rt.clock())
    adm = await evaluate_admission(rt, probe_dc)
    assert adm.queue_position == 2  # only dc-waiter ahead (not dc-faulted)

    # Restore DC-01-1 -> dc-waiter is dispatched, dc-faulted stays FINISHED (never re-plugged).
    restored_evts = rt.simulator.inject_incident(
        Incident(at_minute=0, type=IncidentType.CONNECTOR_RESTORED, connector_id="DC-01-1")
    )
    rt.queue_events(restored_evts)
    await _replan(rt)
    state_restored = rt.simulator.state()
    dc1 = next(c for c in state_restored.connectors if c.connector_id == "DC-01-1")
    assert dc1.booking_id == waiter_dc.booking_id
    assert rt.simulator.snapshot_physics_state()["sessions"][faulted_dc.booking_id]["state"] == "FINISHED"
    assert rt.simulator.snapshot_physics_state()["sessions"][faulted_dc.booking_id]["connector_id"] is None

    # Snapshot before departure succeeds cleanly.
    await capture_atomic_snapshot(rt, horizon_minutes=90)

    # Advance to faulted_dc's declared departure -> cleanly departs without ValueError!
    mins_left = int((faulted_dc.request.deadline - rt.simulator.now).total_seconds() // 60)
    rt.advance_clock(minutes=mins_left)
    await _replan(rt)
    final_phys = rt.simulator.snapshot_physics_state()
    assert final_phys["sessions"][faulted_dc.booking_id]["state"] == "DEPARTED"
    assert faulted_dc.booking_id not in final_phys["queues_by_zone"]["DC"]


# ---- 3. R03 — Bounded Concurrency, Coalescing, Backpressure, Cooldown & Supersede --------


async def test_r03_nine_concurrent_same_booking_coalesce_no_error_one_proposal(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-r03", hours=200 / 60, target_soc=80.0)
    _add_db_booking(rt, "peer-r03", zone="DC", hours=2.0, target_soc=21.0)
    await _replan(rt)
    digest_before = canonical_sha256(rt.simulator.snapshot_physics_state())

    coordinator = NegotiationCoordinator()
    try:
        results = await asyncio.gather(*(coordinator.run_scan(rt, subject.booking_id) for _ in range(9)))
    finally:
        await coordinator.close()

    # Zero unhandled exceptions; all 9 coalesced callers got CONFIRMED with the exact same single proposal.
    assert len(results) == 9
    assert all(r.outcome == ScanOutcome.CONFIRMED for r in results)
    ids = {r.proposal.proposal_id for r in results if r.proposal is not None}
    assert len(ids) == 1
    assert all(r.baseline_rollouts == 1 and r.candidate_rollouts <= 3 for r in results)

    # Exactly 1 active proposal in DB and 1 notification; live physics unchanged.
    all_props = repository.list_negotiation_proposals(booking_id=subject.booking_id)
    assert len(all_props) == 1 and all_props[0].status == ProposalStatus.PROPOSED
    assert len(repository.list_notifications(subject.resident_id)) == 1
    assert canonical_sha256(rt.simulator.snapshot_physics_state()) == digest_before


async def test_r03_ten_competing_bookings_apply_bounded_backpressure_without_raw_error(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    bookings = [_add_db_booking(rt, f"b-cap-{i}", hours=2.0, target_soc=80.0) for i in range(10)]
    await _replan(rt)

    coordinator = NegotiationCoordinator(max_queued=3, max_retained=32)
    try:
        results = await asyncio.gather(*(coordinator.run_scan(rt, b.booking_id) for b in bookings))
    finally:
        await coordinator.close()

    assert len(results) == 10
    busy = [r for r in results if r.outcome == ScanOutcome.DEFERRED_BUSY]
    assert len(busy) >= 6  # excess over max_queued=3 cleanly rejected as DEFERRED_BUSY
    assert all(r.skip_reason == "negotiation_queue_full" for r in busy)
    # Every booking has at most 1 active proposal.
    for b in bookings:
        active = [
            p
            for p in repository.list_negotiation_proposals(booking_id=b.booking_id)
            if p.status in (ProposalStatus.PROPOSED, ProposalStatus.APPROVED)
        ]
        assert len(active) <= 1


async def test_r03_sandbox_capacity_exhaustion_maps_to_typed_deferred_busy(clean_db, monkeypatch):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-busy", hours=2.0, target_soc=80.0)
    await _replan(rt)

    async def _exhausted(*args, **kwargs):
        raise RuntimeError("Counterfactual sandbox branch capacity exhausted")

    monkeypatch.setattr(negotiation_lifecycle, "scan_and_propose_negotiations", _exhausted)
    coordinator = NegotiationCoordinator()
    try:
        res = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()

    assert res.outcome == ScanOutcome.DEFERRED_BUSY
    assert res.skip_reason == "sandbox_capacity_busy"
    assert repository.list_negotiation_proposals(booking_id=subject.booking_id) == []


async def test_r03_cooldown_5m_and_deterioration_2kwh_supersede_and_stale_discard(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-cool", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coordinator = NegotiationCoordinator()
    try:
        first = await coordinator.run_scan(rt, subject.booking_id)
        assert first.outcome == ScanOutcome.CONFIRMED and first.proposal is not None
        v1 = first.proposal

        # Immediate re-scan (no deterioration) -> DEFERRED_COOLDOWN, keeps v1 without duplicate notification.
        second = await coordinator.run_scan(rt, subject.booking_id)
        assert second.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert second.proposal is not None and second.proposal.proposal_id == v1.proposal_id
        assert len(repository.list_notifications(subject.resident_id)) == 1

        # Drop power dramatically so shortfall deteriorates by >= 2.0 kWh -> atomic supersede v1 -> v2!
        drop_evts = rt.simulator.inject_incident(
            Incident(at_minute=0, type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=5.0)
        )
        rt.queue_events(drop_evts)
        await _replan(rt)

        third = await coordinator.run_scan(rt, subject.booking_id)
        assert third.outcome == ScanOutcome.CONFIRMED and third.proposal is not None
        v2 = third.proposal
        assert v2.proposal_id != v1.proposal_id
        assert v2.version == v1.version + 1
        assert v2.supersedes_proposal_id == v1.proposal_id
        v1_reloaded = repository.get_negotiation_proposal(v1.proposal_id)
        assert v1_reloaded is not None and v1_reloaded.status == ProposalStatus.SUPERSEDED
        assert v1_reloaded.superseded_by_proposal_id == v2.proposal_id

        # Reject v2 and re-scan within 5-min cooldown without further deterioration -> DEFERRED_COOLDOWN!
        await reject_proposal(
            v2.proposal_id, NegotiationRejectRequest(proposal_version=v2.version), subject.resident_id, rt=rt
        )
        fourth = await coordinator.run_scan(rt, subject.booking_id)
        assert fourth.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert fourth.skip_reason == "cooldown_active"
    finally:
        await coordinator.close()


async def test_r03_stale_scan_discarded_when_live_version_changes_before_persist(clean_db, monkeypatch):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-stale", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    orig_scan = negotiation_lifecycle.scan_and_propose_negotiations

    async def _scan_and_bump_version(*args, **kwargs):
        res = await orig_scan(*args, **kwargs)
        rt.booking_version += 1  # live state mutated while scan was running
        return res

    monkeypatch.setattr(negotiation_lifecycle, "scan_and_propose_negotiations", _scan_and_bump_version)
    coordinator = NegotiationCoordinator()
    try:
        res = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()

    assert res.outcome == ScanOutcome.DEFERRED_STALE
    assert repository.list_negotiation_proposals(booking_id=subject.booking_id) == []


async def test_r03_post_replan_hook_triggers_on_tier1_and_defers_on_safety(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-hook", hours=200 / 60, target_soc=80.0)
    coordinator = NegotiationCoordinator()
    rt.negotiation_hook = coordinator.on_replan_completed
    try:
        await _replan(rt)
        if coordinator._worker is not None:
            await coordinator._worker
        props = repository.list_negotiation_proposals(booking_id=subject.booking_id)
        assert len(props) == 1 and props[0].status == ProposalStatus.PROPOSED

        # Safety event prevents hook trigger and defers direct scans.
        rt.retain_safety_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.clock())])
        res = await coordinator.run_scan(rt, subject.booking_id)
        assert res.outcome == ScanOutcome.DEFERRED_SAFETY
    finally:
        rt.negotiation_hook = None
        await coordinator.close()


# ---- 4. R04 — Trust Boundary, Concurrency Races, Idempotency, T2 Reverify & Recovery -----


async def test_g2_concurrent_double_click_idempotency_and_race_safety(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-race", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]
    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )

    # Concurrent double-click with SAME Idempotency-Key + SAME payload: one applies, one replays!
    r1, r2 = await asyncio.gather(
        approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-double-click"),
        approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-double-click"),
    )
    outcomes = {r1.outcome, r2.outcome}
    assert outcomes == {NegotiationDecisionOutcome.APPLIED, NegotiationDecisionOutcome.IDEMPOTENT_REPLAY}
    assert r1.applied is True and r2.applied is True
    assert len(repository.list_negotiation_consents(proposal_id=prop.proposal_id)) == 1
    assert len(repository.list_vehicle_revisions(booking_id=subject.booking_id)) == 1

    # Reusing same Idempotency-Key with DIFFERENT payload (different option or version) -> IDEMPOTENCY_MISMATCH!
    diff_req = req.model_copy(update={"proposal_version": prop.version + 1})
    with pytest.raises(DomainError) as exc_mismatch:
        await approve_proposal(
            prop.proposal_id, diff_req, subject.resident_id, rt=rt, idempotency_key="idem-double-click"
        )
    assert exc_mismatch.value.code == ErrorCode.IDEMPOTENCY_MISMATCH

    # Concurrent approve WITHOUT shared Idempotency-Key on a second booking -> exactly 1 wins, 1 gets 409!
    subject2 = _add_db_booking(rt, "sub-race2", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coordinator2 = NegotiationCoordinator()
    try:
        scan2 = await coordinator2.run_scan(rt, subject2.booking_id)
    finally:
        await coordinator2.close()
    prop2 = scan2.proposal
    assert prop2 is not None and prop2.options
    req2 = NegotiationApprovalRequest(
        proposal_version=prop2.version,
        option_id=prop2.options[0].option_id,
        patch_sha256=prop2.options[0].patch_sha256,
        confirm=True,
    )
    outcomes2 = await asyncio.gather(
        approve_proposal(prop2.proposal_id, req2, subject2.resident_id, rt=rt),
        approve_proposal(prop2.proposal_id, req2, subject2.resident_id, rt=rt),
        return_exceptions=True,
    )
    succeeded = [x for x in outcomes2 if not isinstance(x, Exception)]
    failed = [x for x in outcomes2 if isinstance(x, DomainError)]
    assert len(succeeded) == 1 and len(failed) == 1
    assert failed[0].code == ErrorCode.APPROVAL_ALREADY_DECIDED


async def test_g2_authorization_version_hash_option_and_ttl_trust_boundary(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-auth", hours=200 / 60, target_soc=80.0)
    other = _seed_user("res-other")
    await _replan(rt)

    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]
    valid_req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )

    # Wrong resident -> unenumerable NOT_FOUND.
    with pytest.raises(DomainError) as exc_owner:
        await approve_proposal(prop.proposal_id, valid_req, other.user_id, rt=rt)
    assert exc_owner.value.code == ErrorCode.NOT_FOUND

    # Wrong station -> unenumerable NOT_FOUND.
    wrong_station_rt = _db_runtime(StrategyName.SIM_B0)
    wrong_station_rt.config = wrong_station_rt.config.model_copy(update={"station_id": "other-station"})
    with pytest.raises(DomainError) as exc_station:
        await approve_proposal(prop.proposal_id, valid_req, subject.resident_id, rt=wrong_station_rt)
    assert exc_station.value.code == ErrorCode.NOT_FOUND

    # Wrong version -> PROPOSAL_EXPIRED.
    with pytest.raises(DomainError) as exc_ver:
        await approve_proposal(
            prop.proposal_id,
            valid_req.model_copy(update={"proposal_version": prop.version + 1}),
            subject.resident_id,
            rt=rt,
        )
    assert exc_ver.value.code == ErrorCode.PROPOSAL_EXPIRED

    # Wrong option_id -> COPILOT_INVALID_PATCH.
    with pytest.raises(DomainError) as exc_opt:
        await approve_proposal(
            prop.proposal_id, valid_req.model_copy(update={"option_id": "opt-fake"}), subject.resident_id, rt=rt
        )
    assert exc_opt.value.code == ErrorCode.COPILOT_INVALID_PATCH

    # Wrong patch_sha256 -> COPILOT_INVALID_PATCH.
    with pytest.raises(DomainError) as exc_hash:
        await approve_proposal(
            prop.proposal_id, valid_req.model_copy(update={"patch_sha256": "0" * 64}), subject.resident_id, rt=rt
        )
    assert exc_hash.value.code == ErrorCode.COPILOT_INVALID_PATCH

    # Expired TTL (station clock >= expires_at) -> auto-expires to EXPIRED and rejects without mutating booking.
    rt.advance_clock(minutes=load_negotiation_config().proposal_ttl_minutes + 1)
    with pytest.raises(DomainError) as exc_exp:
        await approve_proposal(prop.proposal_id, valid_req, subject.resident_id, rt=rt)
    assert exc_exp.value.code == ErrorCode.PROPOSAL_EXPIRED
    expired_prop = repository.get_negotiation_proposal(prop.proposal_id)
    assert expired_prop is not None and expired_prop.status == ProposalStatus.EXPIRED and not expired_prop.applied
    assert repository.get_booking(subject.booking_id).request == subject.request


async def test_g2_fresh_reverify_rejects_peer_regression_safety_event_and_state_shift(clean_db, monkeypatch):
    # 1. Peer regression appears between T1 propose and T2 approve -> fresh paired reverify rejects!
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "a", hours=3 + 10 / 60, target_soc=80.0)
    _add_db_booking(rt, "b", hours=280 / 60, target_soc=80.0, cap=1)
    await _replan(rt)

    # At T1 (no peer c yet), +30 min deadline extension for subject is verified feasible.
    snap_t1 = await capture_atomic_snapshot(rt, horizon_minutes=280)
    base_t1 = await run_negotiation_baseline(snap_t1)
    patch_30 = ReviseVehicle(
        op="revise_vehicle", booking_id=subject.booking_id, deadline=subject.request.deadline + timedelta(minutes=30)
    )
    opt_t1 = await evaluate_candidate_patch(snap_t1, base_t1, patch_30)
    assert opt_t1.option is not None
    scan_t1 = await negotiation_module.negotiate_on_snapshot(snap_t1, subject.booking_id)
    assert scan_t1.proposal is not None
    prop = scan_t1.proposal.model_copy(
        update={"options": (opt_t1.option,), "search_outcome": CandidateSearchOutcome.FEASIBLE_FOUND}
    )
    _, saved = repository.persist_negotiation_proposal(
        prop, now=rt.simulator.now, cooldown_minutes=5, deterioration_kwh=2.0
    )

    # Before approval, peer c arrives whose queue wait regresses MET -> MISSED if subject extends +30m!
    _add_db_booking(
        rt,
        "c",
        zone="AC",
        hours=74 / 60,
        target_soc=29.0,
        arrival=rt.clock() + timedelta(minutes=165),
    )
    await _replan(rt)

    with pytest.raises(DomainError) as exc_peer:
        await approve_proposal(
            saved.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=saved.version,
                option_id=opt_t1.option.option_id,
                patch_sha256=opt_t1.option.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    assert exc_peer.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert "peer_regression" in exc_peer.value.detail
    assert repository.get_booking(subject.booking_id).request == subject.request
    assert repository.get_negotiation_proposal(saved.proposal_id).applied is False


async def test_g2_safety_event_and_state_shift_between_verify_and_apply_abort_cleanly(clean_db, monkeypatch):
    # 1. Safety event arriving between T2 verify and lock acquisition aborts cleanly.
    rt2 = _db_runtime(StrategyName.SIM_B0)
    sub2 = _add_db_booking(rt2, "sub-safe", hours=200 / 60, target_soc=80.0)
    await _replan(rt2)
    coord = NegotiationCoordinator()
    try:
        scan2 = await coord.run_scan(rt2, sub2.booking_id)
    finally:
        await coord.close()
    prop2 = scan2.proposal
    assert prop2 is not None and prop2.options

    orig_eval = negotiation_lifecycle.evaluate_candidate_patch

    async def _eval_then_safety(*args, **kwargs):
        res = await orig_eval(*args, **kwargs)
        rt2.retain_safety_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt2.clock())])
        return res

    monkeypatch.setattr(negotiation_lifecycle, "evaluate_candidate_patch", _eval_then_safety)
    with pytest.raises(DomainError) as exc_safe:
        await approve_proposal(
            prop2.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop2.version,
                option_id=prop2.options[0].option_id,
                patch_sha256=prop2.options[0].patch_sha256,
                confirm=True,
            ),
            sub2.resident_id,
            rt=rt2,
        )
    assert exc_safe.value.code == ErrorCode.COPILOT_NOT_READY
    assert repository.get_booking(sub2.booking_id).request == sub2.request

    # 2. Repeated state shifts during verify exhaust bounded retries and fail closed.
    rt2._pending_safety.clear()

    async def _eval_then_bump(*args, **kwargs):
        res = await orig_eval(*args, **kwargs)
        rt2.booking_version += 1
        return res

    monkeypatch.setattr(negotiation_lifecycle, "evaluate_candidate_patch", _eval_then_bump)
    with pytest.raises(DomainError) as exc_shift:
        await approve_proposal(
            prop2.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop2.version,
                option_id=prop2.options[0].option_id,
                patch_sha256=prop2.options[0].patch_sha256,
                confirm=True,
            ),
            sub2.resident_id,
            rt=rt2,
        )
    assert exc_shift.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert repository.get_booking(sub2.booking_id).request == sub2.request


async def test_g2_failure_injection_db_and_sim_rollback_and_crash_reconciliation(clean_db, monkeypatch):
    # Case A: DB commit fails AFTER live simulator mutated -> live simulator MUST roll back byte-for-byte!
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-rb-db", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    pre_phys = rt.simulator.snapshot_physics_state()
    pre_ver = rt.booking_version

    def _boom_db(*args, **kwargs):
        raise RuntimeError("Simulated DB commit failure")

    monkeypatch.setattr(repository, "complete_negotiation_apply", _boom_db)
    with pytest.raises(DomainError) as exc_db:
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-fail-db",
        )
    assert exc_db.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert rt.simulator.snapshot_physics_state() == pre_phys  # byte-identical rollback!
    assert rt.booking_version == pre_ver
    assert repository.get_booking(subject.booking_id).request == subject.request
    failed_prop = repository.get_negotiation_proposal(prop.proposal_id)
    assert failed_prop is not None and failed_prop.status == ProposalStatus.APPLY_FAILED and not failed_prop.applied
    assert failed_prop.recovery_required is False
    assert repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0].status == "rolled_back"
    # Next snapshot succeeds cleanly after rollback!
    await capture_atomic_snapshot(rt, horizon_minutes=260)

    # Replaying the failed Idempotency-Key must NOT pretend it applied!
    with pytest.raises(DomainError) as exc_replay_fail:
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-fail-db",
        )
    assert exc_replay_fail.value.code == ErrorCode.PROPOSAL_EXPIRED

    # Case B: Simulator mutation fails -> DB booking untouched, proposal APPLY_FAILED, revision rolled_back.
    monkeypatch.undo()
    sub_sim = _add_db_booking(rt, "sub-rb-sim", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord2 = NegotiationCoordinator()
    try:
        scan2 = await coord2.run_scan(rt, sub_sim.booking_id)
    finally:
        await coord2.close()
    prop2 = scan2.proposal
    assert prop2 is not None and prop2.options

    def _boom_sim(*args, **kwargs):
        raise RuntimeError("Simulated simulator failure")

    monkeypatch.setattr(rt.simulator, "revise_vehicle_commitment", _boom_sim)
    with pytest.raises(DomainError) as exc_sim:
        await approve_proposal(
            prop2.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop2.version,
                option_id=prop2.options[0].option_id,
                patch_sha256=prop2.options[0].patch_sha256,
                confirm=True,
            ),
            sub_sim.resident_id,
            rt=rt,
        )
    assert exc_sim.value.code == ErrorCode.COPILOT_NOT_READY
    assert repository.get_booking(sub_sim.booking_id).request == sub_sim.request
    assert repository.get_negotiation_proposal(prop2.proposal_id).status == ProposalStatus.APPLY_FAILED


async def test_g2_crash_between_tx1_and_tx2_reconciles_cleanly_on_restart(clean_db, monkeypatch):
    rt = _db_runtime(StrategyName.SIM_B0)
    sub_crash = _add_db_booking(rt, "sub-crash", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord3 = NegotiationCoordinator()
    try:
        scan3 = await coord3.run_scan(rt, sub_crash.booking_id)
    finally:
        await coord3.close()
    prop3 = scan3.proposal
    assert prop3 is not None and prop3.options
    opt3 = prop3.options[0]

    def _boom_db(*args, **kwargs):
        raise RuntimeError("Simulated DB crash")

    # Simulate DB Tx2 crash AND compensation DB unavailable (leaves APPROVED + recovery_required=True).
    monkeypatch.setattr(repository, "complete_negotiation_apply", _boom_db)
    monkeypatch.setattr(repository, "fail_negotiation_apply", _boom_db)
    with pytest.raises(DomainError):
        await approve_proposal(
            prop3.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop3.version,
                option_id=opt3.option_id,
                patch_sha256=opt3.patch_sha256,
                confirm=True,
            ),
            sub_crash.resident_id,
            rt=rt,
        )
    stuck = repository.get_negotiation_proposal(prop3.proposal_id)
    assert stuck is not None and stuck.status == ProposalStatus.APPROVED
    assert stuck.recovery_required is True and stuck.applied is False

    # DB recovers on restart -> reconciliation transitions stuck proposal to APPLY_FAILED, freeing active slot.
    monkeypatch.undo()
    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1
    assert reconciled[0].proposal_id == prop3.proposal_id
    assert reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert reconciled[0].recovery_required is False and reconciled[0].applied is False
    assert repository.get_booking(sub_crash.booking_id).request == sub_crash.request
    assert repository.list_vehicle_revisions(proposal_id=prop3.proposal_id)[0].status == "rolled_back"

    # A fresh scan can now persist a new active proposal cleanly after recovery!
    rt.advance_clock(minutes=load_negotiation_config().cooldown_minutes + 1)
    await _replan(rt)
    coord4 = NegotiationCoordinator()
    try:
        recovered_scan = await coord4.run_scan(rt, sub_crash.booking_id)
    finally:
        await coord4.close()
    assert recovered_scan.outcome == ScanOutcome.CONFIRMED and recovered_scan.proposal is not None
    assert recovered_scan.proposal.status == ProposalStatus.PROPOSED


async def test_g2_reject_proposal_and_expiry_do_not_modify_booking(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-rej", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None

    pre_phys = rt.simulator.snapshot_physics_state()
    rej = await reject_proposal(
        prop.proposal_id,
        NegotiationRejectRequest(proposal_version=prop.version, note="Giữ lịch cũ"),
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-rej-01",
    )
    assert rej.outcome == NegotiationDecisionOutcome.REJECTED
    assert rej.applied is False and rej.replayed is False
    assert rt.simulator.snapshot_physics_state() == pre_phys
    assert repository.get_booking(subject.booking_id).request == subject.request

    # Idempotent replay on reject works; different action with same key fails IDEMPOTENCY_MISMATCH.
    replay = await reject_proposal(
        prop.proposal_id,
        NegotiationRejectRequest(proposal_version=prop.version),
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-rej-01",
    )
    assert replay.outcome == NegotiationDecisionOutcome.IDEMPOTENT_REPLAY and replay.replayed is True
    with pytest.raises(DomainError) as exc_mm:
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=prop.options[0].option_id,
                patch_sha256=prop.options[0].patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-rej-01",
        )
    assert exc_mm.value.code == ErrorCode.IDEMPOTENCY_MISMATCH

    # Expire helper works cleanly on station clock.
    sub_exp = _add_db_booking(rt, "sub-exp", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord2 = NegotiationCoordinator()
    try:
        scan2 = await coord2.run_scan(rt, sub_exp.booking_id)
    finally:
        await coord2.close()
    assert scan2.proposal is not None
    rt.advance_clock(minutes=load_negotiation_config().proposal_ttl_minutes + 1)
    expired = expire_overdue_proposals(rt)
    assert [p.proposal_id for p in expired] == [scan2.proposal.proposal_id]
    assert repository.get_booking(sub_exp.booking_id).request == sub_exp.request


# ---- 5. REST API Integration E2E (Resident + Operator + Auth + Privacy + Idempotency) ----


async def test_g2_rest_api_resident_and_operator_routes_e2e(clean_db, as_role, client, monkeypatch):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-api", hours=200 / 60, target_soc=80.0)
    peer = _add_db_booking(rt, "peer-api-secret", zone="DC", hours=2.0, target_soc=21.0)
    _seed_user("op-1", role=Role.OPERATOR)
    await _replan(rt)
    monkeypatch.setattr(negotiation_lifecycle, "get_runtime", lambda: rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    # Resident owner lists & views allowlist proposal (exposes option patch_sha256; no peer/private provenance).
    as_role(Role.RESIDENT, subject.resident_id)
    res_list = await client.get("/api/v1/resident/negotiations")
    assert res_list.status_code == 200
    items = res_list.json()
    assert len(items) == 1 and items[0]["proposal_id"] == prop.proposal_id
    assert items[0]["options"][0]["patch_sha256"] == chosen.patch_sha256
    raw_text = res_list.text
    for forbidden in (
        peer.booking_id,
        peer.resident_id,
        "manifest_sha256",
        "snapshot_digest",
        "experiment_fingerprint",
        "diagnostics",
        "provenance",
        "station_delta",
    ):
        assert forbidden not in raw_text

    res_get = await client.get(f"/api/v1/resident/negotiations/{prop.proposal_id}")
    assert res_get.status_code == 200

    # Another resident cannot enumerate or view someone else's proposal (404).
    as_role(Role.RESIDENT, peer.resident_id)
    assert (await client.get(f"/api/v1/resident/negotiations/{prop.proposal_id}")).status_code == 404
    assert (await client.get("/api/v1/resident/negotiations")).json() == []
    assert (await client.get("/api/v1/operator/negotiations")).status_code == 403

    # Operator views station aggregate projection (no peer identity leakage).
    as_role(Role.OPERATOR, "op-1")
    op_list = await client.get("/api/v1/operator/negotiations")
    assert op_list.status_code == 200 and len(op_list.json()) == 1
    assert peer.booking_id not in op_list.text
    op_get = await client.get(f"/api/v1/operator/negotiations/{prop.proposal_id}")
    assert op_get.status_code == 200 and op_get.json()["booking_id"] == subject.booking_id
    assert list_operator_proposals("op-1", rt=rt)[0].proposal_id == prop.proposal_id
    assert get_operator_proposal(prop.proposal_id, "op-1", rt=rt).proposal_id == prop.proposal_id

    # Resident owner approves via REST endpoint with Idempotency-Key and required patch_sha256.
    as_role(Role.RESIDENT, subject.resident_id)
    body = {
        "proposal_version": prop.version,
        "option_id": chosen.option_id,
        "patch_sha256": chosen.patch_sha256,
        "confirm": True,
        "note": "API approve",
    }
    approve_resp = await client.post(
        f"/api/v1/resident/negotiations/{prop.proposal_id}/approve",
        json=body,
        headers={"Idempotency-Key": "api-idem-key-12345"},
    )
    assert approve_resp.status_code == 200
    payload = approve_resp.json()
    assert payload["applied"] is True and payload["outcome"] == "applied" and payload["replayed"] is False

    # Same Idempotency-Key replays cleanly (HTTP 200, replayed=True).
    replay_resp = await client.post(
        f"/api/v1/resident/negotiations/{prop.proposal_id}/approve",
        json=body,
        headers={"Idempotency-Key": "api-idem-key-12345"},
    )
    assert replay_resp.status_code == 200 and replay_resp.json()["replayed"] is True

    # Same Idempotency-Key with modified body -> HTTP 409 idempotency_mismatch.
    mismatch_resp = await client.post(
        f"/api/v1/resident/negotiations/{prop.proposal_id}/approve",
        json={**body, "proposal_version": prop.version + 1},
        headers={"Idempotency-Key": "api-idem-key-12345"},
    )
    assert mismatch_resp.status_code == 409 and mismatch_resp.json()["code"] == "idempotency_mismatch"

    # Resident read helpers still consistent.
    assert get_resident_proposal(prop.proposal_id, subject.resident_id, rt=rt).applied is True
    assert list_resident_proposals(subject.resident_id, rt=rt, status=ProposalStatus.APPLIED)[0].applied is True

    # Reject route E2E on a second booking.
    sub_rej = _add_db_booking(rt, "sub-api-rej", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord2 = NegotiationCoordinator()
    try:
        scan2 = await coord2.run_scan(rt, sub_rej.booking_id)
    finally:
        await coord2.close()
    assert scan2.proposal is not None
    as_role(Role.RESIDENT, sub_rej.resident_id)
    rej_resp = await client.post(
        f"/api/v1/resident/negotiations/{scan2.proposal.proposal_id}/reject",
        json={"proposal_version": scan2.proposal.version, "note": "Không đổi"},
        headers={"Idempotency-Key": "api-idem-rej-12345"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["applied"] is False and rej_resp.json()["outcome"] == "rejected"


async def test_g2_zero_option_proposal_notifies_truthfully_and_model_invariants_fail_closed(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-noopt", hours=0.5, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()

    assert scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None
    assert scan.proposal.options == ()
    assert scan.proposal.search_outcome == CandidateSearchOutcome.REJECTED_BY_OPTIMISTIC_ENERGY_BOUND
    # Emits INFO notification (not APPROVAL_REQUEST) because there are 0 verified options.
    notes = repository.list_notifications(subject.resident_id)
    assert (
        len(notes) == 1 and notes[0].kind == NotificationKind.INFO and notes[0].proposal_id == scan.proposal.proposal_id
    )

    # Cannot approve a zero-option proposal.
    with pytest.raises(DomainError) as exc_noopt:
        await approve_proposal(
            scan.proposal.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=scan.proposal.version,
                option_id="opt-missing",
                patch_sha256="0" * 64,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    assert exc_noopt.value.code == ErrorCode.COPILOT_INVALID_PATCH

    # R04 Pydantic invariant checks fail closed.
    from pydantic import ValidationError

    from src.models.negotiation import ProposalRecord

    with pytest.raises(ValidationError):
        ProposalRecord.model_validate({**scan.proposal.model_dump(), "status": ProposalStatus.APPROVED})
    with pytest.raises(ValidationError):
        ProposalRecord.model_validate({**scan.proposal.model_dump(), "status": ProposalStatus.APPLIED})
    with pytest.raises(ValidationError):
        ProposalRecord.model_validate({**scan.proposal.model_dump(), "chosen_option_id": "opt-foreign"})


# ---- 6. Gate B Remediation Regressions (B01–B04) -----------------------------------------


async def test_b01_ambiguous_tx2_commit_ack_loss_reconciles_to_applied_without_inconsistent_cohort(
    clean_db, monkeypatch
):
    """B01 P0: DB Tx2 commits then connection/ACK is lost -> must confirm durable commit,
    keep revised runtime, bump booking_version, run Guard replan once, keep revision applied,
    pass next capture_atomic_snapshot, and replay idempotently on retry.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-ack", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]
    pre_ver = rt.booking_version

    real_complete = repository.complete_negotiation_apply

    def _commit_then_drop_ack(*args, **kwargs):
        real_complete(*args, **kwargs)
        raise ConnectionError("connection lost after DB transaction committed")

    monkeypatch.setattr(repository, "complete_negotiation_apply", _commit_then_drop_ack)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    res = await approve_proposal(
        prop.proposal_id,
        req,
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-b01-ack-loss",
    )

    assert res.outcome == NegotiationDecisionOutcome.APPLIED
    assert res.applied is True and res.replayed is False
    assert res.effective_commitment.deadline == chosen.revised.deadline
    assert res.original_commitment.deadline == subject.request.deadline

    # Durable DB state is cleanly APPLIED with revision status == "applied" (never overwritten to rolled_back!).
    db_prop = repository.get_negotiation_proposal(prop.proposal_id)
    assert db_prop is not None and db_prop.status == ProposalStatus.APPLIED
    assert db_prop.applied is True and db_prop.recovery_required is False
    db_booking = repository.get_booking(subject.booking_id)
    assert db_booking is not None and db_booking.request.deadline == chosen.revised.deadline
    assert db_booking.initial_request().deadline == subject.request.deadline
    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "applied"

    # Live runtime & booking_version match DB; next snapshot succeeds without INCONSISTENT_COHORT!
    assert rt.booking_version == pre_ver + 1
    sim_sess = rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]
    assert datetime.fromisoformat(sim_sess["departure_at"]) == chosen.revised.deadline
    snap_after = await capture_atomic_snapshot(rt, horizon_minutes=260)
    assert next(b for b in snap_after.known_bookings if b.booking_id == subject.booking_id).request.deadline == (
        chosen.revised.deadline
    )

    # Retry with same Idempotency-Key returns clean IDEMPOTENT_REPLAY with no double revision.
    monkeypatch.undo()
    replay = await approve_proposal(
        prop.proposal_id,
        req,
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-b01-ack-loss",
    )
    assert replay.outcome == NegotiationDecisionOutcome.IDEMPOTENT_REPLAY
    assert replay.applied is True and replay.replayed is True
    assert len(repository.list_vehicle_revisions(proposal_id=prop.proposal_id)) == 1
    assert len(repository.list_negotiation_consents(proposal_id=prop.proposal_id)) == 1


async def test_b01_ambiguous_tx2_db_unavailable_during_reconciliation_fails_closed_then_recovers(clean_db, monkeypatch):
    """B01 P0: DB commits Tx2 then becomes unreachable during post-error inspection -> must fail closed
    (never claim rolled back or applied), block negotiation scans, keep safety core operational,
    and reconcile cleanly on reconnect / retry with same Idempotency-Key.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-outage", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]
    pre_ver = rt.booking_version

    real_complete = repository.complete_negotiation_apply
    real_get_prop = repository.get_negotiation_proposal
    real_get_booking = repository.get_booking
    real_list_revs = repository.list_vehicle_revisions
    db_down = False

    def _commit_then_outage(*args, **kwargs):
        nonlocal db_down
        real_complete(*args, **kwargs)
        db_down = True
        raise ConnectionError("connection dropped after commit")

    def _guarded(fn):
        def _inner(*args, **kwargs):
            if db_down:
                raise ConnectionError("database still unreachable")
            return fn(*args, **kwargs)

        return _inner

    monkeypatch.setattr(repository, "complete_negotiation_apply", _commit_then_outage)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded(real_get_prop))
    monkeypatch.setattr(repository, "get_booking", _guarded(real_get_booking))
    monkeypatch.setattr(repository, "list_vehicle_revisions", _guarded(real_list_revs))

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError) as exc_outage:
        await approve_proposal(
            prop.proposal_id,
            req,
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-b01-outage",
        )
    assert exc_outage.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert "hoàn tác" not in exc_outage.value.detail.lower()

    # While DB is unresolved: negotiation is blocked fail-closed; safety core stays operational!
    coord_blocked = NegotiationCoordinator()
    try:
        blocked_scan = await coord_blocked.run_scan(rt, subject.booking_id)
    finally:
        await coord_blocked.close()
    assert blocked_scan.outcome == ScanOutcome.DEFERRED_BUSY
    assert blocked_scan.skip_reason == "negotiation_recovery_pending"

    # Safety core event still executes cleanly while negotiation is blocked!
    limit_ev = StationEvent(
        type=EventType.POWER_LIMIT_CHANGED, occurred_at=rt.clock(), new_power_limit_kw=120.0, detail="safety test"
    )
    plan_during_outage = await control_loop.on_event(limit_ev, rt)
    assert plan_during_outage is not None

    # DB reconnects -> retrying with SAME Idempotency-Key reconciles runtime & returns IDEMPOTENT_REPLAY!
    db_down = False
    monkeypatch.undo()
    replay = await approve_proposal(
        prop.proposal_id,
        req,
        subject.resident_id,
        rt=rt,
        idempotency_key="idem-b01-outage",
    )
    assert replay.outcome == NegotiationDecisionOutcome.IDEMPOTENT_REPLAY
    assert replay.applied is True and replay.replayed is True
    assert rt.booking_version == pre_ver + 1

    # DB revision remained "applied"; next snapshot succeeds without INCONSISTENT_COHORT!
    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "applied"
    snap_ok = await capture_atomic_snapshot(rt, horizon_minutes=260)
    assert next(b for b in snap_ok.known_bookings if b.booking_id == subject.booking_id).request.deadline == (
        chosen.revised.deadline
    )
    assert not rt.negotiation_recovery_blocked


async def test_b01_fail_negotiation_apply_cas_miss_never_overwrites_terminal_applied_record(clean_db):
    """B01 P0: fail_negotiation_apply must verify CAS rowcount==1 on APPROVED proposal and
    pending revision attempt; CAS miss on already-APPLIED proposal must NEVER overwrite revision!
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-cas", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    await approve_proposal(
        prop.proposal_id,
        NegotiationApprovalRequest(
            proposal_version=prop.version,
            option_id=chosen.option_id,
            patch_sha256=chosen.patch_sha256,
            confirm=True,
        ),
        subject.resident_id,
        rt=rt,
    )
    applied_prop = repository.get_negotiation_proposal(prop.proposal_id)
    applied_rev = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0]
    assert applied_prop is not None and applied_prop.status == ProposalStatus.APPLIED
    assert applied_rev.status == "applied"

    stale_failed = applied_prop.model_copy(
        update={
            "status": ProposalStatus.APPLY_FAILED,
            "applied_at": None,
            "recovery_required": False,
            "apply_failure_reason": "stale_compensation",
        }
    )
    stale_rolled_back = applied_rev.model_copy(update={"status": "rolled_back"})
    transitioned, current = repository.fail_negotiation_apply(stale_failed, stale_rolled_back)
    assert transitioned is False
    assert current is not None and current.status == ProposalStatus.APPLIED
    # Terminal proposal & revision MUST remain untouched!
    assert repository.get_negotiation_proposal(prop.proposal_id).status == ProposalStatus.APPLIED
    assert repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0].status == "applied"


async def test_b01_startup_recovery_failure_blocks_negotiation_until_reconciled(clean_db, monkeypatch):
    """B01 P0: startup reconciliation failure keeps negotiation blocked & hook unattached until confirmed."""
    from src import main as app_main

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-boot", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    async def _fail_reconcile(*args, **kwargs):
        raise ConnectionError("DB unavailable on startup")

    monkeypatch.setattr(app_main, "reconcile_pending_negotiations", _fail_reconcile)
    monkeypatch.setattr(
        app_main.catalog_service,
        "load_negotiation_config",
        lambda: load_negotiation_config().model_copy(update={"auto_trigger_enabled": True}),
    )

    coordinator = NegotiationCoordinator()
    try:
        ok = await app_main._initialize_negotiation_startup(rt, coordinator)
        assert ok is False
        assert rt.negotiation_recovery_blocked is True
        assert rt.negotiation_hook is None
        blocked = await coordinator.run_scan(rt, subject.booking_id)
        assert blocked.outcome == ScanOutcome.DEFERRED_BUSY
        assert blocked.skip_reason == "negotiation_recovery_pending"

        # Once DB recovers and reconciliation succeeds, block clears cleanly.
        monkeypatch.undo()
        await reconcile_pending_negotiations(rt)
        assert rt.negotiation_recovery_blocked is False
    finally:
        await coordinator.close()


async def test_b02_unrelated_booking_mutations_do_not_bypass_cooldown_or_duplicate_notifications(clean_db):
    """B02 P1: creating/editing/cancelling unrelated bookings bumps station-global booking_version
    but must NOT supersede subject's active proposal or bypass 5-min cooldown / 2 kWh threshold.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b02", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        first = await coord.run_scan(rt, subject.booking_id)
        assert first.outcome == ScanOutcome.CONFIRMED and first.proposal is not None
        v1 = first.proposal
        assert len(repository.list_notifications(subject.resident_id)) == 1

        # 1. Create unrelated DC booking (bumps global booking_version, shortfall unchanged = 0 delta).
        peer = _add_db_booking(rt, "dc-unrelated", zone="DC", hours=2.0, target_soc=21.0)
        await _replan(rt)
        rescan_create = await coord.run_scan(rt, subject.booking_id)
        assert rescan_create.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert rescan_create.proposal is not None and rescan_create.proposal.proposal_id == v1.proposal_id
        assert rescan_create.proposal.version == v1.version
        assert len(repository.list_notifications(subject.resident_id)) == 1
        assert len(repository.list_negotiation_proposals(booking_id=subject.booking_id)) == 1

        # 2. Edit unrelated DC booking -> still keeps v1, same version, 1 notification.
        edited_peer = peer.model_copy(
            update={
                "request": peer.request.model_copy(update={"soc_target": 25.0}),
                "energy": estimate_energy(get_vehicle(peer.request.vehicle_model), peer.request.soc_now, 25.0),
            }
        )
        repository.save_booking(edited_peer)
        rt.booking_version += 1
        rt.simulator.upsert_vehicle(visit_of(edited_peer, rt.clock()))
        await _replan(rt)
        rescan_edit = await coord.run_scan(rt, subject.booking_id)
        assert rescan_edit.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert rescan_edit.proposal is not None and rescan_edit.proposal.proposal_id == v1.proposal_id
        assert len(repository.list_notifications(subject.resident_id)) == 1

        # 3. Cancel unrelated DC booking -> still keeps v1, 1 notification.
        from src.models.charging import BookingStatus

        cancelled_peer = edited_peer.model_copy(update={"status": BookingStatus.CANCELLED})
        repository.save_booking(cancelled_peer)
        rt.simulator.remove_vehicle(peer.booking_id)
        rt.booking_version += 1
        await _replan(rt)
        rescan_cancel = await coord.run_scan(rt, subject.booking_id)
        assert rescan_cancel.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert rescan_cancel.proposal is not None and rescan_cancel.proposal.proposal_id == v1.proposal_id
        assert len(repository.list_notifications(subject.resident_id)) == 1

        # 4. Real subject change (consent changed) DOES supersede v1 -> v2 and emits 1 new notification!
        new_consent = ConsentScope(max_start_delay_minutes=30, allow_power_reduction=True, emergency_curtailment=False)
        edited_subject = repository.get_booking(subject.booking_id).model_copy(update={"consent": new_consent})
        repository.save_booking(edited_subject)
        rt.booking_version += 1
        await _replan(rt)
        rescan_subject_change = await coord.run_scan(rt, subject.booking_id)
        assert rescan_subject_change.outcome == ScanOutcome.CONFIRMED and rescan_subject_change.proposal is not None
        v2 = rescan_subject_change.proposal
        assert v2.proposal_id != v1.proposal_id and v2.version == v1.version + 1
        assert len(repository.list_notifications(subject.resident_id)) == 2

        # 5. Reject v2, then create unrelated booking within 5-min cooldown -> still blocked by cooldown!
        await reject_proposal(
            v2.proposal_id, NegotiationRejectRequest(proposal_version=v2.version), subject.resident_id, rt=rt
        )
        _add_db_booking(rt, "dc-unrelated-2", zone="DC", hours=2.0, target_soc=21.0)
        await _replan(rt)
        rescan_after_reject = await coord.run_scan(rt, subject.booking_id)
        assert rescan_after_reject.outcome == ScanOutcome.DEFERRED_COOLDOWN
        assert rescan_after_reject.skip_reason == "cooldown_active"
        assert len(repository.list_notifications(subject.resident_id)) == 2

        # 6. Cooldown expires (+6 min) -> new proposal allowed cleanly!
        rt.advance_clock(minutes=load_negotiation_config().cooldown_minutes + 1)
        await _replan(rt)
        rescan_post_cool = await coord.run_scan(rt, subject.booking_id)
        assert rescan_post_cool.outcome == ScanOutcome.CONFIRMED and rescan_post_cool.proposal is not None
        v3 = rescan_post_cool.proposal
        assert len(repository.list_notifications(subject.resident_id)) == 3

        # 7. Active APPROVED proposal ALWAYS blocks supersede even under >= 2 kWh deterioration!
        from src.db import mappers
        from src.db import session as db_session
        from src.db.tables import NegotiationProposalRow

        approved_v3 = v3.model_copy(
            update={
                "status": ProposalStatus.APPROVED,
                "chosen_option_id": v3.options[0].option_id,
                "chosen_patch_sha256": v3.options[0].patch_sha256,
                "recovery_required": False,
                "status_reason": "in_progress_test",
            }
        )
        with db_session.session_scope() as s:
            row = s.get(NegotiationProposalRow, v3.proposal_id)
            assert row is not None
            for k, v in mappers.negotiation_proposal_columns(approved_v3).items():
                if k != "proposal_id":
                    setattr(row, k, v)

        # Even if power drops severely (>=2 kWh deterioration), APPROVED blocks new proposals.
        drop_evts = rt.simulator.inject_incident(
            Incident(at_minute=0, type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=5.0)
        )
        rt.queue_events(drop_evts)
        await _replan(rt)
        blocked_approved = await coord.run_scan(rt, subject.booking_id)
        assert blocked_approved.outcome == ScanOutcome.DEFERRED_BUSY
        assert blocked_approved.skip_reason == "approval_in_progress"
        prop_notes = [n for n in repository.list_notifications(subject.resident_id) if n.proposal_id is not None]
        assert len(prop_notes) == 3
    finally:
        await coord.close()


async def test_b03_interleaved_clock_advance_before_persist_discards_stale_proposal(clean_db, monkeypatch):
    """B03 P1: advancing station clock / state_version during persistence check (after scan returns,
    inside repository.get_booking) must discard stale proposal under canonical lock — zero persist/notify.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b03", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    orig_scan = negotiation_lifecycle.scan_and_propose_negotiations
    orig_get_booking = repository.get_booking
    scan_done = False
    injected = False

    async def _wrapped_scan(*args, **kwargs):
        nonlocal scan_done
        res = await orig_scan(*args, **kwargs)
        scan_done = True
        return res

    def _wrapped_get_booking(bid: str):
        nonlocal injected
        if scan_done and not injected and bid == subject.booking_id:
            injected = True
            rt.advance_clock(minutes=1)  # live clock & state_version shift right before persist!
        return orig_get_booking(bid)

    monkeypatch.setattr(negotiation_lifecycle, "scan_and_propose_negotiations", _wrapped_scan)
    monkeypatch.setattr(repository, "get_booking", _wrapped_get_booking)

    coord = NegotiationCoordinator()
    try:
        res = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()

    assert injected is True
    assert res.outcome == ScanOutcome.DEFERRED_STALE
    assert repository.list_negotiation_proposals(booking_id=subject.booking_id) == []
    assert repository.list_notifications(subject.resident_id) == []


async def test_b04_rest_patch_sha256_contract_lock_recheck_and_historical_replay(
    clean_db, as_role, client, monkeypatch
):
    """B04 P1: ResidentOption projects patch_sha256 (without peer/private provenance);
    REST approve REQUIRES exact patch_sha256 (missing/null->422, wrong->invalid_patch, correct->200);
    rechecks hash under lock; and distinguishes historical idempotent replay from later booking revision.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b04", hours=200 / 60, target_soc=80.0)
    peer = _add_db_booking(rt, "peer-b04-secret", zone="DC", hours=2.0, target_soc=21.0)
    await _replan(rt)
    monkeypatch.setattr(negotiation_lifecycle, "get_runtime", lambda: rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    # 1. Resident projection includes patch_sha256 for structured card, without peer/private provenance.
    as_role(Role.RESIDENT, subject.resident_id)
    resp_get = await client.get(f"/api/v1/resident/negotiations/{prop.proposal_id}")
    assert resp_get.status_code == 200
    card_json = resp_get.json()
    assert card_json["options"][0]["patch_sha256"] == chosen.patch_sha256
    for forbidden in (
        peer.booking_id,
        peer.resident_id,
        "manifest_sha256",
        "snapshot_digest",
        "experiment_fingerprint",
        "provenance",
        "diagnostics",
        "station_delta",
    ):
        assert forbidden not in resp_get.text

    # 2. Missing patch_sha256 -> HTTP 422; null patch_sha256 -> HTTP 422; wrong hash -> copilot_invalid_patch.
    url = f"/api/v1/resident/negotiations/{prop.proposal_id}/approve"
    missing_resp = await client.post(
        url,
        json={"proposal_version": prop.version, "option_id": chosen.option_id, "confirm": True},
        headers={"Idempotency-Key": "idem-b04-missing"},
    )
    assert missing_resp.status_code == 422

    null_resp = await client.post(
        url,
        json={
            "proposal_version": prop.version,
            "option_id": chosen.option_id,
            "patch_sha256": None,
            "confirm": True,
        },
        headers={"Idempotency-Key": "idem-b04-null"},
    )
    assert null_resp.status_code == 422

    wrong_resp = await client.post(
        url,
        json={
            "proposal_version": prop.version,
            "option_id": chosen.option_id,
            "patch_sha256": "0" * 64,
            "confirm": True,
        },
        headers={"Idempotency-Key": "idem-b04-wrong"},
    )
    assert wrong_resp.status_code in (400, 422)
    assert wrong_resp.json()["code"] == "copilot_invalid_patch"
    assert repository.get_booking(subject.booking_id).request == subject.request

    # 3. Exact matching patch_sha256 -> HTTP 200 APPLIED.
    valid_body = {
        "proposal_version": prop.version,
        "option_id": chosen.option_id,
        "patch_sha256": chosen.patch_sha256,
        "confirm": True,
    }
    ok_resp = await client.post(url, json=valid_body, headers={"Idempotency-Key": "idem-b04-valid"})
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["applied"] is True and ok_data["outcome"] == "applied"
    assert ok_data["superseded_by_later_revision"] is False

    # 4. Later revision modifies booking further (e.g. target 70%, deadline +30m more).
    current_b = repository.get_booking(subject.booking_id)
    assert current_b is not None
    later_req = current_b.request.model_copy(
        update={"soc_target": 70.0, "deadline": chosen.revised.deadline + timedelta(minutes=30)}
    )
    later_energy = estimate_energy(get_vehicle(later_req.vehicle_model), later_req.soc_now, 70.0)
    later_booking = current_b.with_revised_commitment(later_req, later_energy)
    repository.save_booking(later_booking)
    rt.booking_version += 1
    rt.simulator.revise_vehicle_commitment(
        subject.booking_id,
        target=0.70,
        deadline=later_req.deadline,
        required_output_kwh=later_energy.grid_energy_kwh,
    )

    # 5. Replaying old Idempotency-Key distinguishes historical P1 outcome from current live booking!
    replay_resp = await client.post(url, json=valid_body, headers={"Idempotency-Key": "idem-b04-valid"})
    assert replay_resp.status_code == 200
    rdata = replay_resp.json()
    assert rdata["outcome"] == "idempotent_replay" and rdata["replayed"] is True and rdata["applied"] is True
    assert rdata["superseded_by_later_revision"] is True
    # Historical decision commitment (P1: 80%, chosen.revised.deadline):
    assert rdata["effective_commitment"]["target_soc_pct"] == chosen.revised.target_soc_pct
    assert datetime.fromisoformat(rdata["effective_commitment"]["deadline"]) == chosen.revised.deadline
    # Current live booking commitment (later revision: 70%, later_req.deadline):
    assert rdata["current_booking_commitment"]["target_soc_pct"] == 70.0
    assert datetime.fromisoformat(rdata["current_booking_commitment"]["deadline"]) == later_req.deadline

    # 6. Reusing same Idempotency-Key with a DIFFERENT patch_sha256 -> HTTP 409 idempotency_mismatch!
    mismatch_hash_resp = await client.post(
        url,
        json={**valid_body, "patch_sha256": "a" * 64},
        headers={"Idempotency-Key": "idem-b04-valid"},
    )
    assert mismatch_hash_resp.status_code == 409
    assert mismatch_hash_resp.json()["code"] == "idempotency_mismatch"


async def test_b01_precommit_tx2_outage_then_reconnect_reconciles_to_apply_failed_and_reverts_runtime(
    clean_db, monkeypatch
):
    """B01 P0: DB fails BEFORE Tx2 commits AND DB is unreachable during inspection -> fail closed,
    then on reconnect reconciliation reverts runtime to durable pre-booking, marks APPLY_FAILED + rolled_back,
    and retrying same Idempotency-Key is rejected (never falsely claims applied).
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-pre-outage", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    pre_phys = rt.simulator.snapshot_physics_state()
    pre_ver = rt.booking_version

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_precommit_then_outage(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("connection failed before commit")

    def _guarded_prop(*args, **kwargs):
        if db_down:
            raise ConnectionError("db still down")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_precommit_then_outage)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded_prop)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError) as exc_down:
        await approve_proposal(
            prop.proposal_id,
            req,
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-b01-pre-outage",
        )
    assert exc_down.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert "hoàn tác" not in exc_down.value.detail.lower()
    assert rt.negotiation_recovery_blocked is True

    # DB reconnects -> retrying same Idempotency-Key reconciles to APPLY_FAILED, reverts runtime byte-for-byte,
    # and rejects replaying the failed key!
    db_down = False
    monkeypatch.undo()
    with pytest.raises(DomainError) as exc_retry:
        await approve_proposal(
            prop.proposal_id,
            req,
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-b01-pre-outage",
        )
    assert exc_retry.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert rt.negotiation_recovery_blocked is False
    assert rt.booking_version == pre_ver
    assert rt.simulator.snapshot_physics_state() == pre_phys
    assert repository.get_booking(subject.booking_id).request == subject.request
    assert repository.get_negotiation_proposal(prop.proposal_id).status == ProposalStatus.APPLY_FAILED
    assert repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0].status == "rolled_back"
    await capture_atomic_snapshot(rt, horizon_minutes=260)


async def test_b03_concurrent_scan_replan_and_snapshot_no_deadlock_or_starvation(clean_db):
    """B03 P1: canonical booking_lock -> decision_lock() at persistence boundary causes zero deadlock
    or starvation when concurrent scans, Tier-1 replans, and atomic snapshot captures overlap.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b03-conc", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        async with asyncio.timeout(15.0):
            scan_task = asyncio.create_task(coord.run_scan(rt, subject.booking_id))
            replan_task = asyncio.create_task(
                control_loop.on_event(StationEvent(type=EventType.REPLAN_REQUESTED, occurred_at=rt.clock()), rt)
            )
            snap_task = asyncio.create_task(capture_atomic_snapshot(rt, horizon_minutes=260))
            scan_res, plan_res, snap_res = await asyncio.gather(scan_task, replan_task, snap_task)
    finally:
        await coord.close()

    assert scan_res.outcome in {ScanOutcome.CONFIRMED, ScanOutcome.DEFERRED_STALE, ScanOutcome.DEFERRED_COOLDOWN}
    assert plan_res is not None
    assert snap_res.envelope.station_id == rt.config.station_id


# ---- 7. Gate B Re-Acceptance Remediation Regressions (B01a — Delayed Recovery) ----------


@pytest.mark.parametrize("advance_minutes", [10, 200, 201])
async def test_b01a_precommit_outage_delayed_recovery_before_at_and_past_deadline(
    clean_db, monkeypatch, advance_minutes
):
    """B01a P0: pre-commit Tx2 failure + DB outage, then station clock advances before (10m),
    at (200m), or past (201m) the durable original deadline (200m) while simulator holds 215m.
    Recovery must never call revise_vehicle_commitment with a past deadline, never rewind clock/kWh
    or other bookings, settle expired sessions cleanly, pass next capture_atomic_snapshot,
    clear recovery barrier, and keep same-key retry idempotent/safe.
    """
    from src.models.charging import BookingStatus

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, f"sub-b01a-{advance_minutes}", hours=200 / 60, target_soc=80.0)
    # Keep a long-lived peer on the second AC port so monotonic time/energy & cohort parity are verified.
    peer = _add_db_booking(rt, f"peer-b01a-{advance_minutes}", zone="AC", hours=5.0, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = next(opt for opt in prop.options if opt.deadline_extension_minutes > 0)

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_precommit(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("connection failed before Tx2 commit")

    def _guarded_prop(*args, **kwargs):
        if db_down:
            raise ConnectionError("database unreachable")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_precommit)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded_prop)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    idem_key = f"idem-b01a-pre-{advance_minutes}"
    with pytest.raises(DomainError) as exc_down:
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key=idem_key)
    assert exc_down.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert "hoàn tác" not in exc_down.value.detail.lower()
    assert rt.negotiation_recovery_blocked is True

    # Core clock keeps advancing while DB is down (never blocked by negotiation barrier!).
    for _ in range(advance_minutes):
        rt.advance_clock(minutes=1)
    now_after_advance = rt.simulator.now
    peer_soc_before_reconcile = rt.simulator.snapshot_physics_state()["sessions"][peer.booking_id]["current_soc"]
    subject_kwh_before_reconcile = rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id][
        "delivered_battery_kwh"
    ]

    # DB recovers -> reconcile must succeed cleanly on first call and be idempotent on second call!
    db_down = False
    monkeypatch.undo()
    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1
    assert reconciled[0].proposal_id == prop.proposal_id
    assert reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert reconciled[0].applied is False and reconciled[0].recovery_required is False
    assert rt.negotiation_recovery_blocked is False
    assert not rt.unresolved_negotiation_applies

    # Second reconcile is a clean no-op (no infinite ValueError retry!).
    assert await reconcile_pending_negotiations(rt) == []

    # Time, peer SOC, and delivered kWh are strictly monotonic (zero fake rewind!).
    assert rt.simulator.now == now_after_advance
    phys_after = rt.simulator.snapshot_physics_state()
    assert phys_after["sessions"][peer.booking_id]["current_soc"] >= peer_soc_before_reconcile
    assert phys_after["sessions"][subject.booking_id]["delivered_battery_kwh"] == subject_kwh_before_reconcile

    # Revision is rolled_back (not committed), original SLA immutable, never faked APPLIED.
    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "rolled_back"
    db_sub = repository.get_booking(subject.booking_id)
    assert db_sub is not None
    assert db_sub.initial_request().deadline == subject.request.deadline
    assert db_sub.request.deadline == subject.request.deadline

    if advance_minutes < 200:
        assert db_sub.status in (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)
        assert datetime.fromisoformat(phys_after["sessions"][subject.booking_id]["departure_at"]) == (
            subject.request.deadline
        )
    else:
        assert db_sub.status == BookingStatus.COMPLETED
        assert phys_after["sessions"][subject.booking_id]["state"] == "DEPARTED"
        assert subject.booking_id not in phys_after["occupied_connectors"].values()
        assert "past_deadline" in (reconciled[0].status_reason or "")

    # Next capture_atomic_snapshot MUST succeed with cohort consistency intact!
    snap_ok = await capture_atomic_snapshot(rt, horizon_minutes=120)
    assert peer.booking_id in snap_ok.event_manifest.known_booking_ids
    if advance_minutes >= 200:
        assert subject.booking_id not in snap_ok.event_manifest.known_booking_ids
    else:
        assert subject.booking_id in snap_ok.event_manifest.known_booking_ids

    # Retrying with the SAME Idempotency-Key rejects failed attempt cleanly (no double revision/event).
    with pytest.raises(DomainError) as exc_retry:
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key=idem_key)
    assert exc_retry.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert len(repository.list_vehicle_revisions(proposal_id=prop.proposal_id)) == 1
    assert len(repository.list_negotiation_consents(proposal_id=prop.proposal_id)) == 1


async def test_b01a_precommit_outage_already_departed_ac_never_resurrects(clean_db, monkeypatch):
    """B01a P0 (b1): pre-commit Tx2 outage where AC physical session already DEPARTED at revised deadline (220m > 215m).
    Must never resurrect DEPARTED, settles booking COMPLETED, marks APPLY_FAILED + rolled_back, snapshot OK.
    """
    from src.models.charging import BookingStatus

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01a-dep-ac", hours=200 / 60, target_soc=80.0)
    peer = _add_db_booking(rt, "peer-b01a-dep-ac", zone="AC", hours=5.0, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = next(opt for opt in prop.options if opt.deadline_extension_minutes > 0)

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_pre(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("precommit error")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db down")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError):
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01a-dep-ac")
    assert rt.negotiation_recovery_blocked is True

    for _ in range(220):
        rt.advance_clock(minutes=1)
    assert rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]["state"] == "DEPARTED"

    db_down = False
    monkeypatch.undo()
    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1 and reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert rt.negotiation_recovery_blocked is False
    assert rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]["state"] == "DEPARTED"
    assert repository.get_booking(subject.booking_id).status == BookingStatus.COMPLETED
    assert repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0].status == "rolled_back"
    snap = await capture_atomic_snapshot(rt, horizon_minutes=120)
    assert subject.booking_id not in snap.event_manifest.known_booking_ids
    assert peer.booking_id in snap.event_manifest.known_booking_ids


async def test_b01a_precommit_outage_dc_early_unplug_never_resurrects(clean_db, monkeypatch):
    """B01a P0 (b2): DC attained-target revision during precommit outage -> unplug delay departs DC vehicle early
    while DB is down -> reconciliation never resurrects DEPARTED, settles COMPLETED, marks APPLY_FAILED + rolled_back.
    """
    from src.models.charging import BookingStatus

    rt_dc = _db_runtime(StrategyName.SIM_B0)
    dc = _add_db_booking(rt_dc, "dc-b01a-unplug", zone="DC", hours=0.5, target_soc=80.0, soc_now=20.0)
    await _replan(rt_dc)
    rt_dc.advance_clock(minutes=10)
    await _replan(rt_dc)
    actual_soc_pct = rt_dc.simulator.snapshot_physics_state()["sessions"][dc.booking_id]["current_soc"] * 100
    reduced_target = round(actual_soc_pct - 0.1, 4)

    snap_dc = await capture_atomic_snapshot(rt_dc, horizon_minutes=40)
    base_dc = await run_negotiation_baseline(snap_dc)
    ev_dc = await evaluate_candidate_patch(
        snap_dc, base_dc, ReviseVehicle(op="revise_vehicle", booking_id=dc.booking_id, target_soc=reduced_target)
    )
    assert ev_dc.option is not None
    scan_dc = await negotiation_module.negotiate_on_snapshot(snap_dc, dc.booking_id)
    assert scan_dc.proposal is not None
    prop_dc = scan_dc.proposal.model_copy(
        update={"options": (ev_dc.option,), "search_outcome": CandidateSearchOutcome.FEASIBLE_FOUND}
    )
    _, saved_dc = repository.persist_negotiation_proposal(
        prop_dc, now=rt_dc.simulator.now, cooldown_minutes=5, deterioration_kwh=2.0
    )

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_pre(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("precommit error")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db down")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)
    with pytest.raises(DomainError):
        await approve_proposal(
            saved_dc.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=saved_dc.version,
                option_id=ev_dc.option.option_id,
                patch_sha256=ev_dc.option.patch_sha256,
                confirm=True,
            ),
            dc.resident_id,
            rt=rt_dc,
            idempotency_key="idem-b01a-dc-unplug",
        )
    # Advance by DC unplug delay -> DC session departs early while DB still down!
    for _ in range(rt_dc.simulator.scenario.delay):
        rt_dc.advance_clock(minutes=1)
    assert rt_dc.simulator.snapshot_physics_state()["sessions"][dc.booking_id]["state"] == "DEPARTED"

    db_down = False
    monkeypatch.undo()
    rec_dc = await reconcile_pending_negotiations(rt_dc)
    assert len(rec_dc) == 1 and rec_dc[0].status == ProposalStatus.APPLY_FAILED
    assert rt_dc.negotiation_recovery_blocked is False
    assert rt_dc.simulator.snapshot_physics_state()["sessions"][dc.booking_id]["state"] == "DEPARTED"
    assert repository.get_booking(dc.booking_id).status == BookingStatus.COMPLETED
    assert repository.list_vehicle_revisions(proposal_id=saved_dc.proposal_id)[0].status == "rolled_back"
    await capture_atomic_snapshot(rt_dc, horizon_minutes=40)


async def test_b01a_committed_ack_loss_and_outage_past_revised_deadline_keeps_applied_and_settles(
    clean_db, monkeypatch
):
    """B01a P0 (c): Tx2 ACTUALLY COMMITS, ACK drops + DB outage lasts past revised deadline (220m > 215m).
    Reconnect MUST keep proposal APPLIED and revision applied, settle terminal booking COMPLETED
    with original/effective preserved, pass next snapshot, and replay idempotently on same key.
    """
    from src.models.charging import BookingStatus

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01a-comm", hours=200 / 60, target_soc=80.0)
    peer = _add_db_booking(rt, "peer-b01a-comm", zone="AC", hours=5.0, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = next(opt for opt in prop.options if opt.deadline_extension_minutes > 0)

    real_complete = repository.complete_negotiation_apply
    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _commit_then_outage(*args, **kwargs):
        nonlocal db_down
        real_complete(*args, **kwargs)
        db_down = True
        raise ConnectionError("connection dropped after commit")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db still down")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _commit_then_outage)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError) as exc_out:
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01a-comm")
    assert exc_out.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert rt.negotiation_recovery_blocked is True

    # Advance past revised deadline (220m > 215m).
    for _ in range(220):
        rt.advance_clock(minutes=1)

    db_down = False
    monkeypatch.undo()
    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1
    assert reconciled[0].status == ProposalStatus.APPLIED and reconciled[0].applied is True
    assert rt.negotiation_recovery_blocked is False

    # Revision stayed "applied", booking settled COMPLETED with original=200m and effective=215m intact!
    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "applied"
    db_sub = repository.get_booking(subject.booking_id)
    assert db_sub is not None and db_sub.status == BookingStatus.COMPLETED
    assert db_sub.initial_request().deadline == subject.request.deadline
    assert db_sub.request.deadline == chosen.revised.deadline
    assert rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]["state"] == "DEPARTED"

    # Next snapshot succeeds cleanly!
    snap_ok = await capture_atomic_snapshot(rt, horizon_minutes=120)
    assert subject.booking_id not in snap_ok.event_manifest.known_booking_ids
    assert peer.booking_id in snap_ok.event_manifest.known_booking_ids

    # Retry with same Idempotency-Key returns IDEMPOTENT_REPLAY with applied=True and no double revision!
    replay = await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01a-comm")
    assert replay.outcome == NegotiationDecisionOutcome.IDEMPOTENT_REPLAY
    assert replay.applied is True and replay.replayed is True
    assert replay.effective_commitment.deadline == chosen.revised.deadline
    assert replay.original_commitment.deadline == subject.request.deadline
    assert len(repository.list_vehicle_revisions(proposal_id=prop.proposal_id)) == 1


async def test_b01a_recovery_preserves_newer_fr8_change_or_cancel_on_affected_booking(clean_db, monkeypatch):
    """B01a P0: if affected booking was cancelled or revised via FR8 before recovery completes,
    reconciliation must NOT overwrite the newer durable decision and must restore cohort parity.
    """
    from src.models.charging import BookingStatus

    # Case 1: Booking cancelled in DB before precommit outage reconciliation runs.
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01a-cancel", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_pre(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("precommit error")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db down")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)
    with pytest.raises(DomainError):
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-b01a-cancel",
        )

    # DB returns with booking CANCELLED by newer decision while clock advanced 5 min.
    rt.advance_clock(minutes=5)
    db_down = False
    monkeypatch.undo()
    cancelled = repository.get_booking(subject.booking_id).model_copy(update={"status": BookingStatus.CANCELLED})
    repository.save_booking(cancelled)

    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1 and reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert rt.negotiation_recovery_blocked is False
    assert repository.get_booking(subject.booking_id).status == BookingStatus.CANCELLED  # newer cancel preserved!
    assert rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]["state"] == "DEPARTED"
    await capture_atomic_snapshot(rt, horizon_minutes=120)

    # Case 2: Booking changed via FR8 in DB (to deadline +240m, target 70%) before recovery runs.
    rt2 = _db_runtime(StrategyName.SIM_B0)
    sub2 = _add_db_booking(rt2, "sub-b01a-fr8", hours=200 / 60, target_soc=80.0)
    await _replan(rt2)
    coord2 = NegotiationCoordinator()
    try:
        scan2 = await coord2.run_scan(rt2, sub2.booking_id)
    finally:
        await coord2.close()
    prop2 = scan2.proposal
    assert prop2 is not None and prop2.options
    chosen2 = prop2.options[0]

    db_down = False
    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)
    with pytest.raises(DomainError):
        await approve_proposal(
            prop2.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop2.version,
                option_id=chosen2.option_id,
                patch_sha256=chosen2.patch_sha256,
                confirm=True,
            ),
            sub2.resident_id,
            rt=rt2,
            idempotency_key="idem-b01a-fr8",
        )

    rt2.advance_clock(minutes=5)
    db_down = False
    monkeypatch.undo()
    fr8_req = sub2.request.model_copy(
        update={"soc_target": 70.0, "deadline": sub2.request.deadline + timedelta(minutes=40)}
    )
    fr8_energy = estimate_energy(get_vehicle(fr8_req.vehicle_model), fr8_req.soc_now, 70.0)
    fr8_booking = sub2.with_revised_commitment(fr8_req, fr8_energy)
    repository.save_booking(fr8_booking)

    reconciled2 = await reconcile_pending_negotiations(rt2)
    assert len(reconciled2) == 1 and reconciled2[0].status == ProposalStatus.APPLY_FAILED
    assert rt2.negotiation_recovery_blocked is False
    # Newer FR8 commitment preserved in DB AND synced to simulator!
    db_sub2 = repository.get_booking(sub2.booking_id)
    assert db_sub2 is not None and db_sub2.request == fr8_req
    sim_sub2 = rt2.simulator.snapshot_physics_state()["sessions"][sub2.booking_id]
    assert abs(sim_sub2["target_soc"] * 100 - 70.0) <= 1e-6
    assert datetime.fromisoformat(sim_sub2["departure_at"]) == fr8_req.deadline
    await capture_atomic_snapshot(rt2, horizon_minutes=260)


# ---- 8. Gate B V2 Follow-up Regressions (B01b — FR8 Exact-Same Commitment) --------------


async def test_b01b_fr8_same_commitment_during_outage_inprocess_reconnect_preserves_fr8_and_fails_ai1(
    clean_db, monkeypatch
):
    """B01b P1: Tx2 fails BEFORE commit + DB outage; resident independently uses REAL FR8
    `charging_service.change` with the EXACT SAME commitment (80%, +15m = 215m).
    In-process reconnect MUST classify Tx2 as NOT committed (APPROVED + recovery_pending),
    preserve the manual FR8 booking/runtime commitment, CAS AI-1 proposal -> APPLY_FAILED
    + revision -> rolled_back, clear barrier, pass snapshot, and reject AI-1 same-key replay.
    """
    from src.models.api import BookingChangeRequest
    from src.services import charging_service

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01b-inproc", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = next(opt for opt in prop.options if opt.deadline_extension_minutes > 0)

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_pre(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("precommit failure before Tx2")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db unreachable")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError) as exc_out:
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01b-inproc")
    assert exc_out.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert rt.negotiation_recovery_blocked is True

    # Clock advances 5 min; DB recovers; resident executes REAL FR8 change to the exact same commitment!
    for _ in range(5):
        rt.advance_clock(minutes=1)
    db_down = False
    monkeypatch.undo()
    monkeypatch.setattr(charging_service, "get_runtime", lambda: rt)

    fr8_updated = await charging_service.change(
        subject.booking_id,
        BookingChangeRequest(soc_target=chosen.revised.target_soc_pct, deadline=chosen.revised.deadline),
        subject.resident_id,
    )
    assert fr8_updated.request.soc_target == chosen.revised.target_soc_pct
    assert fr8_updated.request.deadline == chosen.revised.deadline

    # Reconcile twice: 1st transitions AI-1 -> APPLY_FAILED + rolled_back without touching FR8 booking; 2nd is no-op!
    reconciled = await reconcile_pending_negotiations(rt)
    assert len(reconciled) == 1
    assert reconciled[0].proposal_id == prop.proposal_id
    assert reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert reconciled[0].applied is False and reconciled[0].recovery_required is False
    assert rt.negotiation_recovery_blocked is False
    assert not rt.unresolved_negotiation_applies
    assert await reconcile_pending_negotiations(rt) == []

    # Audit provenance: AI-1 revision rolled_back (not committed); booking & runtime retain manual FR8 commitment!
    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "rolled_back"
    db_booking = repository.get_booking(subject.booking_id)
    assert db_booking is not None
    assert db_booking.request.deadline == chosen.revised.deadline
    assert db_booking.request.soc_target == chosen.revised.target_soc_pct
    assert db_booking.initial_request().deadline == subject.request.deadline
    assert db_booking.initial_request().soc_target == subject.request.soc_target
    sim_sess = rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]
    assert datetime.fromisoformat(sim_sess["departure_at"]) == chosen.revised.deadline

    # Next snapshot succeeds cleanly and retrying same AI-1 Idempotency-Key NEVER returns false APPLIED!
    snap_ok = await capture_atomic_snapshot(rt, horizon_minutes=260)
    assert subject.booking_id in snap_ok.event_manifest.known_booking_ids
    with pytest.raises(DomainError) as exc_retry:
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01b-inproc")
    assert exc_retry.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert len(repository.list_vehicle_revisions(proposal_id=prop.proposal_id)) == 1


async def test_b01b_fr8_same_commitment_then_restart_from_db_never_marks_ai1_applied(clean_db, monkeypatch):
    """B01b P1: same REAL FR8 change matching unresolved proposal's target/deadline, followed by
    process restart hydrated strictly from DB -> startup recovery MUST mark AI-1 proposal APPLY_FAILED
    + revision rolled_back (NEVER APPLIED / reconciled_applied), preserving FR8 commitment and original SLA.
    """
    from src.models.api import BookingChangeRequest
    from src.services import charging_service

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01b-restart", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = next(opt for opt in prop.options if opt.deadline_extension_minutes > 0)

    real_get_prop = repository.get_negotiation_proposal
    db_down = False

    def _fail_pre(*args, **kwargs):
        nonlocal db_down
        db_down = True
        raise ConnectionError("precommit failure before Tx2")

    def _guarded(*args, **kwargs):
        if db_down:
            raise ConnectionError("db unreachable")
        return real_get_prop(*args, **kwargs)

    monkeypatch.setattr(repository, "complete_negotiation_apply", _fail_pre)
    monkeypatch.setattr(repository, "get_negotiation_proposal", _guarded)

    req = NegotiationApprovalRequest(
        proposal_version=prop.version,
        option_id=chosen.option_id,
        patch_sha256=chosen.patch_sha256,
        confirm=True,
    )
    with pytest.raises(DomainError):
        await approve_proposal(prop.proposal_id, req, subject.resident_id, rt=rt, idempotency_key="idem-b01b-restart")

    for _ in range(5):
        rt.advance_clock(minutes=1)
    db_down = False
    monkeypatch.undo()
    monkeypatch.setattr(charging_service, "get_runtime", lambda: rt)

    await charging_service.change(
        subject.booking_id,
        BookingChangeRequest(soc_target=chosen.revised.target_soc_pct, deadline=chosen.revised.deadline),
        subject.resident_id,
    )

    # Fresh restarted runtime hydrated strictly from durable DB (no in-process unresolved dict!).
    restarted = _db_runtime(StrategyName.SIM_B0, start=rt.simulator.now)
    for b in repository.list_bookings(statuses=runtime.ACTIVE):
        restarted.simulator.upsert_vehicle(visit_of(b, restarted.simulator.now))
    await _replan(restarted)

    reconciled = await reconcile_pending_negotiations(restarted, include_all_approved=True)
    assert len(reconciled) == 1
    assert reconciled[0].proposal_id == prop.proposal_id
    assert reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert reconciled[0].applied is False and reconciled[0].recovery_required is False
    assert restarted.negotiation_recovery_blocked is False

    revs = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)
    assert len(revs) == 1 and revs[0].status == "rolled_back"
    db_booking = repository.get_booking(subject.booking_id)
    assert db_booking is not None
    assert db_booking.request.deadline == chosen.revised.deadline
    assert db_booking.initial_request().deadline == subject.request.deadline

    snap_ok = await capture_atomic_snapshot(restarted, horizon_minutes=260)
    assert subject.booking_id in snap_ok.event_manifest.known_booking_ids
    with pytest.raises(DomainError) as exc_retry:
        await approve_proposal(
            prop.proposal_id, req, subject.resident_id, rt=restarted, idempotency_key="idem-b01b-restart"
        )
    assert exc_retry.value.code == ErrorCode.PROPOSAL_EXPIRED


async def test_b01b_contradictory_approved_proposal_with_applied_revision_fails_closed(clean_db, monkeypatch):
    """B01b negative: true DB contradiction (APPROVED + already-applied revision) stays fail-closed."""
    from src.db import mappers
    from src.db import session as db_session
    from src.db.tables import VehicleRevisionRow

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01b-contra", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    def _boom(*args, **kwargs):
        raise SystemExit("crash after tx1")

    monkeypatch.setattr(repository, "complete_negotiation_apply", _boom)
    with pytest.raises(SystemExit):
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    monkeypatch.undo()

    # Corrupt DB revision status to "applied" while proposal remains APPROVED + recovery_required=True.
    rev = repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0]
    corrupted = rev.model_copy(update={"status": "applied"})
    with db_session.session_scope() as s:
        row = s.get(VehicleRevisionRow, rev.revision_id)
        assert row is not None
        for k, v in mappers.vehicle_revision_columns(corrupted).items():
            if k != "revision_id":
                setattr(row, k, v)

    with pytest.raises(DomainError) as exc_contra:
        await reconcile_pending_negotiations(rt, include_all_approved=True)
    assert exc_contra.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert rt.negotiation_recovery_blocked is True
    assert repository.get_negotiation_proposal(prop.proposal_id).status == ProposalStatus.APPROVED


async def test_b01_crash_before_tx2_after_live_revision_and_restart_from_db_old(clean_db, monkeypatch):
    """B01 P0: live simulator mutated after Tx1, process crashes before Tx2, fresh runtime hydrates
    from DB old booking -> reconciliation marks APPLY_FAILED + rolled_back, invariants & snapshot hold.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b01-crash-old", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    # Simulate process crash right after live simulator mutated, BEFORE Tx2 ran (no rollback executed!).
    def _hard_crash(*args, **kwargs):
        raise SystemExit("simulated hard process crash before Tx2")

    monkeypatch.setattr(repository, "complete_negotiation_apply", _hard_crash)
    with pytest.raises(SystemExit):
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
            idempotency_key="idem-b01-hard-crash",
        )
    monkeypatch.undo()

    # Old process had revised simulator; DB still holds APPROVED + recovery_pending + OLD booking.
    assert (
        datetime.fromisoformat(rt.simulator.snapshot_physics_state()["sessions"][subject.booking_id]["departure_at"])
        == chosen.revised.deadline
    )
    assert repository.get_booking(subject.booking_id).request == subject.request

    # Fresh restarted runtime hydrates from DB (old booking) and runs startup reconciliation!
    restarted = _db_runtime(StrategyName.SIM_B0, start=rt.simulator.now)
    for b in repository.list_bookings(statuses=runtime.ACTIVE):
        restarted.simulator.upsert_vehicle(visit_of(b, restarted.simulator.now))
    await _replan(restarted)

    reconciled = await reconcile_pending_negotiations(restarted)
    assert len(reconciled) == 1
    assert reconciled[0].status == ProposalStatus.APPLY_FAILED
    assert reconciled[0].recovery_required is False and reconciled[0].applied is False
    assert repository.list_vehicle_revisions(proposal_id=prop.proposal_id)[0].status == "rolled_back"
    assert repository.get_booking(subject.booking_id).request == subject.request
    snap_ok = await capture_atomic_snapshot(restarted, horizon_minutes=260)
    assert next(b for b in snap_ok.known_bookings if b.booking_id == subject.booking_id).request == subject.request


async def test_b03_repository_cas_never_overwrites_terminal_on_expire_or_supersede(clean_db, monkeypatch):
    """B03 P1: repository expire/supersede must use CAS on (proposal_id, version, PROPOSED);
    concurrent transition to terminal status never gets overwritten and returns typed stale outcome.
    """
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b03-cas", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options

    # Reject prop -> terminal REJECTED; overdue expiry call must NOT overwrite REJECTED to EXPIRED.
    await reject_proposal(
        prop.proposal_id, NegotiationRejectRequest(proposal_version=prop.version), subject.resident_id, rt=rt
    )
    expired = repository.expire_overdue_negotiation_proposals(
        prop.expires_at + timedelta(minutes=10), booking_id=subject.booking_id
    )
    assert expired == []
    assert repository.get_negotiation_proposal(prop.proposal_id).status == ProposalStatus.REJECTED

    # Simulate CAS miss during supersede in repository -> must return "stale_conflict", not overwrite!
    rt.advance_clock(minutes=load_negotiation_config().cooldown_minutes + 1)
    await _replan(rt)
    coord2 = NegotiationCoordinator()
    try:
        scan2 = await coord2.run_scan(rt, subject.booking_id)
    finally:
        await coord2.close()
    v2 = scan2.proposal
    assert v2 is not None

    # Force deterioration candidate while mocking repository persist to simulate concurrent CAS miss.
    orig_persist = repository.persist_negotiation_proposal

    def _cas_miss(*args, **kwargs):
        return "stale_conflict", v2

    monkeypatch.setattr(repository, "persist_negotiation_proposal", _cas_miss)
    drop_evts = rt.simulator.inject_incident(
        Incident(at_minute=0, type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=5.0)
    )
    rt.queue_events(drop_evts)
    await _replan(rt)
    notes_before = len(repository.list_notifications(subject.resident_id))
    coord3 = NegotiationCoordinator()
    try:
        stale_res = await coord3.run_scan(rt, subject.booking_id)
    finally:
        await coord3.close()
    assert stale_res.outcome == ScanOutcome.DEFERRED_STALE
    assert len(repository.list_notifications(subject.resident_id)) == notes_before
    assert callable(orig_persist)


async def test_b04_hash_recheck_under_lock_rejects_tampered_option(clean_db, monkeypatch):
    """B04 P1: if stored proposal option hash/invalidation changes before lock acquisition,
    approve_proposal MUST recheck patch_sha256 under lock and reject without mutating booking.
    """
    from src.db import mappers
    from src.db import session as db_session
    from src.db.tables import NegotiationProposalRow

    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-b04-lock", hours=200 / 60, target_soc=80.0)
    await _replan(rt)

    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    chosen = prop.options[0]

    orig_eval = negotiation_lifecycle.evaluate_candidate_patch

    async def _eval_then_invalidate_option(*args, **kwargs):
        res = await orig_eval(*args, **kwargs)
        # Tamper stored option in DB after pre-lock checks pass and before lock is acquired!
        tampered_opt = chosen.model_copy(update={"patch_sha256": "f" * 64})
        tampered_prop = prop.model_copy(update={"options": (tampered_opt, *prop.options[1:])})
        with db_session.session_scope() as s:
            row = s.get(NegotiationProposalRow, prop.proposal_id)
            assert row is not None
            for k, v in mappers.negotiation_proposal_columns(tampered_prop).items():
                if k != "proposal_id":
                    setattr(row, k, v)
        return res

    monkeypatch.setattr(negotiation_lifecycle, "evaluate_candidate_patch", _eval_then_invalidate_option)
    with pytest.raises(DomainError) as exc_tamper:
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    assert exc_tamper.value.code == ErrorCode.COPILOT_INVALID_PATCH
    assert repository.get_booking(subject.booking_id).request == subject.request


async def test_ai1_02_lifecycle_ops_sync_clock_and_reject_expired_proposal(clean_db, monkeypatch):
    """ai1-negotiation-02 Tier 1+2: approve/reject/get sync clock when rt.clock() > simulator.now."""
    rt = _db_runtime(StrategyName.SIM_B0)
    subject = _add_db_booking(rt, "sub-ttl", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.options
    opt = prop.options[0]

    # Simulate CONTROL_LOOP_ENABLED=false: runtime clock moves past TTL while simulator.now is still behind
    orig_now = rt.simulator.now
    ahead = orig_now + timedelta(minutes=load_negotiation_config().proposal_ttl_minutes + 1)
    monkeypatch.setattr(rt, "clock", lambda: ahead)
    assert rt.clock() > orig_now

    with pytest.raises(DomainError) as exc:
        await approve_proposal(
            prop.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=prop.version,
                option_id=opt.option_id,
                patch_sha256=opt.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    assert exc.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert repository.get_negotiation_proposal(prop.proposal_id).status == ProposalStatus.EXPIRED


async def test_ai1_06_fr8_cancel_invalidates_open_negotiation_proposal(clean_db, monkeypatch):
    """ai1-negotiation-06 Tier 3: FR8 cancel/change expires/invalidates open PROPOSED negotiation proposal."""
    from src.services import charging_service

    rt = _db_runtime(StrategyName.SIM_B0)
    monkeypatch.setattr(charging_service, "get_runtime", lambda: rt)
    subject = _add_db_booking(rt, "sub-fr8", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, subject.booking_id)
    finally:
        await coord.close()
    prop = scan.proposal
    assert prop is not None and prop.status == ProposalStatus.PROPOSED

    await charging_service.cancel(subject.booking_id, subject.resident_id)
    updated = repository.get_negotiation_proposal(prop.proposal_id)
    assert updated is not None and updated.status != ProposalStatus.PROPOSED


@pytest.mark.parametrize("when", ["during_t2", "waiting_lock", "paused", "pending_safety"])
async def test_approval_rechecks_authoritative_minute_at_commit(clean_db, monkeypatch, when):
    rt = _db_runtime()
    subject = _add_db_booking(rt, "ttl-commit", hours=200 / 60, target_soc=80)
    await _replan(rt)
    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, subject.booking_id)
    finally:
        await coordinator.close()
    proposal = scan.proposal
    assert proposal is not None and proposal.options
    option = proposal.options[0]
    fake_now = rt.simulator.now
    monkeypatch.setattr(rt, "clock", lambda: fake_now)
    real_evaluate = negotiation_lifecycle.evaluate_candidate_patch

    def expire():
        nonlocal fake_now
        fake_now = proposal.expires_at + timedelta(minutes=1)

    async def finish_verification(*args, **kwargs):
        result = await real_evaluate(*args, **kwargs)
        assert result.option is not None
        if when == "waiting_lock":
            await rt.booking_lock.acquire()

            def release_after_expiry():
                expire()
                rt.booking_lock.release()

            asyncio.get_running_loop().call_soon(release_after_expiry)
        elif when == "paused":
            rt._read_clock_paused = True
        elif when == "pending_safety":
            rt.queue_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.simulator.now)])
        else:
            expire()
        return result

    monkeypatch.setattr(negotiation_lifecycle, "evaluate_candidate_patch", finish_verification)
    with pytest.raises(DomainError) as exc:
        await approve_proposal(
            proposal.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=proposal.version,
                option_id=option.option_id,
                patch_sha256=option.patch_sha256,
                confirm=True,
            ),
            subject.resident_id,
            rt=rt,
        )
    expired = when in ("during_t2", "waiting_lock")
    assert exc.value.code == (ErrorCode.PROPOSAL_EXPIRED if expired else ErrorCode.COPILOT_NOT_READY)
    saved = repository.get_negotiation_proposal(proposal.proposal_id)
    assert saved.status == (ProposalStatus.EXPIRED if expired else ProposalStatus.PROPOSED)
    assert repository.get_booking(subject.booking_id).request == subject.request
    assert rt.has_pending_safety() == (when == "pending_safety")


async def test_rejection_rechecks_expiry_after_booking_lock_wait(clean_db, monkeypatch):
    rt = _db_runtime()
    booking = _add_db_booking(rt, "ttl-reject-lock", hours=200 / 60, target_soc=80)
    await _replan(rt)
    coordinator = NegotiationCoordinator()
    try:
        scan = await coordinator.run_scan(rt, booking.booking_id)
    finally:
        await coordinator.close()
    proposal = scan.proposal
    assert proposal is not None
    fake_now = rt.simulator.now
    monkeypatch.setattr(rt, "clock", lambda: fake_now)
    real_acquire = rt.booking_lock.acquire
    waiting = asyncio.Event()

    async def observe_acquire():
        waiting.set()
        return await real_acquire()

    async with rt.booking_lock:
        monkeypatch.setattr(rt.booking_lock, "acquire", observe_acquire)
        attempt = asyncio.create_task(
            reject_proposal(
                proposal.proposal_id,
                NegotiationRejectRequest(proposal_version=proposal.version),
                booking.resident_id,
                rt=rt,
            )
        )
        await asyncio.wait_for(waiting.wait(), timeout=2)
        fake_now = proposal.expires_at + timedelta(minutes=1)

    with pytest.raises(DomainError) as exc:
        await attempt
    assert exc.value.code == ErrorCode.PROPOSAL_EXPIRED
    assert repository.get_negotiation_proposal(proposal.proposal_id).status == ProposalStatus.EXPIRED
    assert repository.get_booking(booking.booking_id).request == booking.request
