"""Regression probes for AI-1 against the integrated P-019 station and sandbox."""

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest

from src.models.control import Role
from src.models.copilot import ActorContext
from src.models.events import EventType, StationEvent
from src.models.negotiation import (
    CandidateRejection,
    CandidateSearchOutcome,
    ConflictEvidence,
    CounterOfferIntent,
    OptionSource,
    ResidentCounterOffer,
    ScanOutcome,
    SlaStatus,
)
from src.models.simulation_core import LimitEvent
from src.models.what_if import ReviseVehicle
from src.services.catalog import get_vehicle, load_negotiation_config
from src.services.copilot import negotiation as negotiation_module
from src.services.copilot.negotiation import (
    classify_conflict,
    evaluate_candidate_patch,
    evaluate_counter_offer,
    negotiate_on_snapshot,
    project_proposal_for_operator,
    project_proposal_for_resident,
    run_negotiation_baseline,
    scan_and_propose_negotiations,
)
from src.services.copilot.snapshot import capture_atomic_snapshot
from src.services.energy import estimate_energy
from src.services.runtime import visit_of
from tests.test_services.test_what_if import _add, _replan, _rt


def _set_target(rt, booking, target):
    booking.request.soc_target = target
    booking.energy = estimate_energy(get_vehicle(booking.request.vehicle_model), booking.request.soc_now, target)
    rt.store.save_booking(booking)
    rt.simulator.upsert_vehicle(visit_of(booking, rt.clock()))


async def test_conflict_uses_real_cabinet_topology():
    rt = _rt()
    subject = _add(rt, hours=2)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=240)
    result = await negotiate_on_snapshot(snap, subject.booking_id)
    assert result.outcome == ScanOutcome.CONFIRMED
    assert result.conflict.effective.shortfall_kwh > 14
    assert result.conflict.compatible_cabinet_count == 2


async def test_censored_scan_is_not_no_conflict():
    rt = _rt()
    subject = _add(rt, hours=2)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=5)
    result = await negotiate_on_snapshot(snap, subject.booking_id)
    assert result.outcome == ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE
    assert result.conflict is None
    assert result.baseline_rollouts == 0


async def test_baseline_from_different_horizon_rejected_before_candidate_rollout():
    rt = _rt()
    subject = _add(rt, hours=2)
    await _replan(rt)
    baseline = await run_negotiation_baseline(await capture_atomic_snapshot(rt, horizon_minutes=5))
    snap = await capture_atomic_snapshot(rt, horizon_minutes=140)
    result = await evaluate_candidate_patch(
        snap,
        baseline,
        ReviseVehicle(op="revise_vehicle", booking_id=subject.booking_id, target_soc=50),
    )
    assert result.rejection == CandidateRejection.PROVENANCE_MISMATCH
    assert not result.simulated


async def test_deadline_only_patch_preserves_valid_target_below_fifty():
    rt = _rt()
    subject = _add(rt, hours=0.5)
    _set_target(rt, subject, 40)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=100)
    baseline = await run_negotiation_baseline(snap)
    result = await evaluate_candidate_patch(
        snap,
        baseline,
        ReviseVehicle(
            op="revise_vehicle",
            booking_id=subject.booking_id,
            deadline=subject.request.deadline + timedelta(hours=1),
        ),
    )
    # F05 requires the real sandbox to evaluate this legal patch. Its outcome is
    # governed by the station policy and exact deadline evidence.
    assert result.simulated
    assert result.rejection in {None, CandidateRejection.SUBJECT_MISS}
    if result.option is not None:
        assert result.option.revised.target_soc_pct == 40
        assert result.option.target_reduction_pp == 0


async def test_verified_concessions_are_bounded_deterministic_and_read_only():
    rt = _rt()
    subject = _add(rt, hours=200 / 60)
    peer = _add(rt, "peer-is-private", zone="DC", hours=2)
    _set_target(rt, peer, 21)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=260)

    first = await negotiate_on_snapshot(snap, subject.booking_id)
    second = await negotiate_on_snapshot(snap, subject.booking_id)
    assert first.outcome == second.outcome == ScanOutcome.CONFIRMED
    assert first.baseline_rollouts == 1 and first.candidate_rollouts == 3
    assert first.proposal.search_outcome == CandidateSearchOutcome.FEASIBLE_FOUND
    assert first.proposal.options == second.proposal.options
    assert first.proposal.diagnostics == second.proposal.diagnostics
    assert first.proposal.options
    for option in first.proposal.options:
        assert option.revised.status == SlaStatus.MET
        assert option.peer_count_verified == 1
        assert option.peer_regression_count == 0
        assert option.max_peer_shortfall_increase_kwh <= 1e-8
        assert option.station_delta.effective_deadline_shortfall_kwh < 0
        assert option.station_delta.original_deadline_shortfall_kwh > 0
    after = await capture_atomic_snapshot(rt, horizon_minutes=260)
    assert snap.envelope.snapshot_digest == after.envelope.snapshot_digest
    assert snap.recompute_digest() == snap.envelope.snapshot_digest

    actor = ActorContext(actor_id=subject.resident_id, role=Role.RESIDENT, station_id=rt.config.station_id)
    card = project_proposal_for_resident(first.proposal, actor)
    assert {(option.option_id, option.patch_sha256) for option in card.options} == {
        (option.option_id, option.patch_sha256) for option in first.proposal.options
    }
    rendered = card.model_dump_json()
    for private in (
        peer.booking_id,
        peer.resident_id,
        "provenance",
        "diagnostics",
        "manifest_sha256",
        "snapshot_digest",
        "experiment_fingerprint",
        "station_delta",
    ):
        assert private not in rendered
    for update in ({"actor_id": peer.resident_id}, {"station_id": "another"}, {"role": Role.OPERATOR}):
        with pytest.raises(PermissionError, match="unavailable"):
            project_proposal_for_resident(first.proposal, actor.model_copy(update=update))
    operator = actor.model_copy(update={"role": Role.OPERATOR, "actor_id": "operator"})
    summary = project_proposal_for_operator(first.proposal, operator)
    assert summary.available_option_count == len(card.options)
    assert peer.booking_id not in summary.model_dump_json()
    with pytest.raises(PermissionError, match="unavailable"):
        project_proposal_for_operator(first.proposal, operator.model_copy(update={"station_id": "another"}))


async def test_optimistic_bound_explains_no_option_and_no_conflict_has_coverage():
    rt = _rt()
    subject = _add(rt, "ac", hours=0.5)
    peer = _add(rt, "dc", zone="DC", hours=2)
    _set_target(rt, peer, 21)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=135)
    conflict = await negotiate_on_snapshot(snap, subject.booking_id)
    assert conflict.outcome == ScanOutcome.CONFIRMED
    assert conflict.proposal.search_outcome == CandidateSearchOutcome.REJECTED_BY_OPTIMISTIC_ENERGY_BOUND
    assert not conflict.proposal.options and conflict.candidate_rollouts == 0
    assert all(row.rejection == CandidateRejection.OPTIMISTIC_ENERGY_BOUND for row in conflict.proposal.diagnostics)
    normal = await negotiate_on_snapshot(snap, peer.booking_id)
    assert normal.outcome == ScanOutcome.NO_CONFLICT
    assert normal.baseline_sla.effective.denominator == 2
    assert normal.baseline_sla.effective.met == 1


async def test_candidate_cannot_extend_horizon_or_discard_peer_evidence():
    rt = _rt()
    subject = _add(rt, "subject", hours=3.25)
    peer = _add(rt, "peer", zone="DC", hours=3.5)
    await _replan(rt)
    short = await capture_atomic_snapshot(rt, horizon_minutes=195)
    scan = await negotiate_on_snapshot(short, subject.booking_id)
    assert scan.outcome == ScanOutcome.INSUFFICIENT_HORIZON_EVIDENCE
    assert scan.required_horizon_minutes == 210
    assert scan.baseline_rollouts == 0

    snap = await capture_atomic_snapshot(rt, horizon_minutes=210)
    baseline = await run_negotiation_baseline(snap)
    late = ReviseVehicle(
        op="revise_vehicle", booking_id=subject.booking_id, deadline=subject.request.deadline + timedelta(minutes=30)
    )
    outside = await evaluate_candidate_patch(snap, baseline, late)
    assert outside.rejection == CandidateRejection.INSUFFICIENT_EVIDENCE and not outside.simulated
    cut = replace(baseline, outcomes=tuple(row for row in baseline.outcomes if row.booking_id != peer.booking_id))
    patch = ReviseVehicle(op="revise_vehicle", booking_id=subject.booking_id, target_soc=75)
    missing = await evaluate_candidate_patch(snap, cut, patch)
    assert missing.rejection == CandidateRejection.INSUFFICIENT_EVIDENCE and not missing.simulated


async def test_real_candidate_that_extends_a_peers_queue_wait_is_rejected():
    rt = _rt()
    subject = _add(rt, "a", hours=3 + 10 / 60)
    _add(rt, "b", hours=280 / 60, cap=1)
    peer = _add(rt, "c", hours=74 / 60, arrival=rt.clock() + timedelta(minutes=165))
    _set_target(rt, peer, 29)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=280)
    baseline = await run_negotiation_baseline(snap)
    peer_sla = next(row.effective for row in baseline.outcomes if row.booking_id == peer.booking_id)
    assert peer_sla.status == SlaStatus.MET
    candidate = await evaluate_candidate_patch(
        snap,
        baseline,
        ReviseVehicle(
            op="revise_vehicle",
            booking_id=subject.booking_id,
            deadline=subject.request.deadline + timedelta(minutes=30),
        ),
    )
    assert candidate.simulated and candidate.rejection == CandidateRejection.PEER_REGRESSION


async def test_counteroffer_runs_one_candidate_and_keeps_unknown_permissions():
    rt = _rt()
    subject = _add(rt, hours=3.25)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=210)
    baseline = await run_negotiation_baseline(snap)
    request = ResidentCounterOffer(
        intent=CounterOfferIntent.COUNTER_OFFER,
        desired_target_soc_pct=73,
        minimum_target_soc_pct=70,
        latest_deadline=subject.request.deadline,
        allow_deadline_extension=False,
    )
    unknown = await evaluate_counter_offer(snap, baseline, subject.booking_id, request)
    assert unknown.rejection == CandidateRejection.INVALID_PATCH and not unknown.simulated
    yes = request.model_copy(update={"allow_target_soc_reduction": True})
    accepted = await evaluate_counter_offer(snap, baseline, subject.booking_id, yes)
    assert accepted.simulated and accepted.option is not None, accepted.rejection
    assert accepted.option.source == OptionSource.COUNTER_OFFER
    assert accepted.option.revised.target_soc_pct == 73
    assert accepted.option.revised.deadline == subject.request.deadline
    no_op = ReviseVehicle(op="revise_vehicle", booking_id=subject.booking_id, target_soc=subject.request.soc_target)
    below_declared_initial = no_op.model_copy(update={"target_soc": subject.request.soc_now})
    for patch in (no_op, below_declared_initial):
        invalid = await evaluate_candidate_patch(snap, baseline, patch)
        assert invalid.rejection == CandidateRejection.INVALID_PATCH and not invalid.simulated


async def test_event_reason_is_scoped_and_safety_cancellation_and_timeout_defer():
    rt = _rt()
    subject = _add(rt, hours=2)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=180)
    foreign = StationEvent(type=EventType.CONNECTOR_FAULT, occurred_at=rt.clock(), connector_id="DC-01-1")
    compatible = foreign.model_copy(update={"connector_id": "AC-01-1"})
    late = compatible.model_copy(update={"occurred_at": subject.request.deadline + timedelta(minutes=1)})
    assert classify_conflict(snap, subject, trigger=foreign)[0] == (ConflictEvidence.UNKNOWN_CAUSE,)
    assert classify_conflict(snap, subject, trigger=late)[0] == (ConflictEvidence.UNKNOWN_CAUSE,)
    assert classify_conflict(snap, subject, trigger=compatible)[0] == (ConflictEvidence.COMPATIBLE_CONNECTOR_FAULT,)

    cancelled = asyncio.Event()
    cancelled.set()
    scan = await scan_and_propose_negotiations(rt, subject.booking_id, cancel_event=cancelled)
    assert scan.outcome == ScanOutcome.CANCELLED and scan.proposal is None
    tiny_timeout = load_negotiation_config().model_copy(update={"timeout_s": 1e-6})
    scan = await negotiate_on_snapshot(snap, subject.booking_id, config=tiny_timeout)
    assert scan.outcome == ScanOutcome.TIMEOUT and scan.proposal is None
    rt.retain_safety_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.clock())])
    scan = await scan_and_propose_negotiations(rt, subject.booking_id)
    assert scan.outcome == ScanOutcome.DEFERRED_SAFETY and scan.proposal is None


async def test_runtime_scan_requires_tier_one_and_discards_results_on_new_safety_event(monkeypatch):
    rt = _rt()
    subject = _add(rt, hours=200 / 60)
    scan = await scan_and_propose_negotiations(rt, subject.booking_id)
    assert scan.skip_reason == "tier_1_plan_unavailable"
    await _replan(rt)

    async def baseline_then_safety(*args, **kwargs):
        baseline = await run_negotiation_baseline(*args, **kwargs)
        rt.retain_safety_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.clock())])
        return baseline

    monkeypatch.setattr(negotiation_module, "run_negotiation_baseline", baseline_then_safety)
    cfg = load_negotiation_config().model_copy(update={"timeout_s": 120.0})
    scan = await scan_and_propose_negotiations(rt, subject.booking_id, config=cfg)
    assert scan.outcome == ScanOutcome.DEFERRED_SAFETY and scan.proposal is None


async def test_runtime_scan_discards_results_on_safety_event_with_barrier(monkeypatch):
    """Deterministic unit-level barrier test: in-flight scan discards results if safety triggers."""
    rt = _rt()
    subject = _add(rt, hours=2.0)
    await _replan(rt)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def fake_negotiate(*args, **kwargs):
        entered.set()
        await release.wait()
        return negotiation_module.ConflictScanResult(outcome=ScanOutcome.NO_CONFLICT, latency_ms=1.0)

    monkeypatch.setattr(negotiation_module, "negotiate_on_snapshot", fake_negotiate)
    task = asyncio.create_task(scan_and_propose_negotiations(rt, subject.booking_id))
    await entered.wait()
    rt.retain_safety_events([StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.clock())])
    release.set()
    scan = await task
    assert scan.outcome == ScanOutcome.DEFERRED_SAFETY and scan.proposal is None


async def test_announced_limit_evidence_uses_the_affected_cabinet_and_deadline():
    rt = _rt()
    subject = _add(rt, "dc", zone="DC", hours=0.5)
    await _replan(rt)
    station = rt.simulator
    now = station.minute
    station.kernel.scenario = replace(
        station.scenario,
        limit_events=(
            LimitEvent(now + 5, now, None, {"AC-01": 4}),
            LimitEvent(now + 20, now, 80, {}),
            LimitEvent(now + 31, now, None, {"DC-01": 30}),
        ),
    )
    snap = await capture_atomic_snapshot(rt, horizon_minutes=40)
    evidence, ports, cabinets = classify_conflict(snap, subject)
    assert evidence == (ConflictEvidence.GRID_LIMIT,)
    assert (ports, cabinets) == (2, 1)

    station.kernel.scenario = replace(
        station.scenario,
        limit_events=(LimitEvent(now + 15, now, None, {"DC-01": 30}),),
    )
    snap = await capture_atomic_snapshot(rt, horizon_minutes=40)
    assert classify_conflict(snap, subject)[0] == (ConflictEvidence.CABINET_LIMIT,)

    config = snap.station_config.model_copy(update={"cabinets": []})
    without_cabinet_data = replace(snap, station_config=config)
    assert classify_conflict(without_cabinet_data, subject) == ((ConflictEvidence.UNKNOWN_CAUSE,), 2, 0)


async def test_candidate_rejects_corrupt_provenance_and_incomplete_unsafe_branches():
    rt = _rt()
    subject = _add(rt, hours=3.25)
    await _replan(rt)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=200)
    baseline = await run_negotiation_baseline(snap)
    patch = ReviseVehicle(op="revise_vehicle", booking_id=subject.booking_id, target_soc=74)
    for field, value in (
        ("policy_version", "99"),
        ("experiment_fingerprint", "0" * 64),
        ("event_manifest_sha256", "0" * 64),
        ("snapshot_id", "different"),
        ("branch_label", "patched"),
        ("applied", True),
    ):
        wrong = replace(baseline, branch=baseline.branch.model_copy(update={field: value}))
        result = await evaluate_candidate_patch(snap, wrong, patch)
        assert result.rejection == CandidateRejection.PROVENANCE_MISMATCH and not result.simulated

    unsafe = replace(baseline, branch=baseline.branch.model_copy(update={"status": "unsafe"}))
    result = await evaluate_candidate_patch(snap, unsafe, patch)
    assert result.rejection == CandidateRejection.HARD_SAFETY and not result.simulated
    truncated = replace(baseline, branch=baseline.branch.model_copy(update={"observed_until": snap.envelope.as_of}))
    result = await evaluate_candidate_patch(snap, truncated, patch)
    assert result.rejection == CandidateRejection.INSUFFICIENT_EVIDENCE and not result.simulated
