"""Exact-deadline SLA evaluation and historical coverage."""

from datetime import datetime, timedelta

import pytest

from src.db.mappers import booking_to_row, row_to_booking
from src.models.charging import Booking
from src.models.negotiation import SlaEvidence, SlaStatus
from src.models.what_if import ReviseVehicle
from src.services.copilot.negotiation import _prepare_revision, run_negotiation_baseline
from src.services.copilot.sla_tracker import DualSlaObserver, evaluate_deadline, summarize_dual_sla
from src.services.copilot.snapshot import build_sandbox_runtime, capture_atomic_snapshot
from src.simulator.hybrid_station import HybridStation
from tests.factories import NOW, booking
from tests.test_services.test_what_if import _add, _replan, _rt


def test_late_crossing_does_not_erase_original_deadline_shortfall():
    original = NOW + timedelta(minutes=30)
    effective = original + timedelta(minutes=30)
    crossing = original + timedelta(minutes=15)
    first = evaluate_deadline(80, original, capacity_kwh=80, battery_at_deadline_kwh=56, crossing_at=crossing)
    revised = evaluate_deadline(80, effective, capacity_kwh=80, battery_at_deadline_kwh=64, crossing_at=crossing)
    assert first.status == SlaStatus.MISSED
    assert first.shortfall_kwh == pytest.approx(8)
    assert revised.status == SlaStatus.MET
    assert revised.shortfall_kwh == 0
    unknown = evaluate_deadline(80, original, capacity_kwh=80, battery_at_deadline_kwh=None, crossing_at=crossing)
    assert unknown.status == SlaStatus.UNOBSERVED and unknown.shortfall_kwh is None


def test_legacy_booking_payload_and_revisions_round_trip():
    original = booking("legacy")
    legacy = Booking.model_validate(original.model_dump(exclude={"original_request", "original_energy"}))
    assert legacy.initial_request() == original.request and legacy.initial_energy() == original.energy
    request = original.request.model_copy(update={"deadline": NOW + timedelta(hours=11)})
    first = original.with_revised_commitment(request, original.energy)
    request.soc_target = 90
    assert first.request.soc_target == 80
    subsequent = first.request.model_copy(update={"deadline": NOW + timedelta(hours=12)})
    second = first.with_revised_commitment(subsequent, first.energy)
    saved = row_to_booking(booking_to_row(second))
    assert saved.request == subsequent
    assert saved.initial_request() == original.request and saved.initial_energy() == original.energy
    original.request.soc_target = 95
    assert saved.initial_request().soc_target == first.initial_request().soc_target == 80


@pytest.mark.parametrize("zone", ["AC", "DC"])
@pytest.mark.parametrize("prospective", [False, True])
async def test_commitment_revision_preserves_physics_in_station_and_sandbox(zone, prospective):
    rt = _rt()
    arrival = rt.clock() + timedelta(minutes=30) if prospective else None
    original = _add(rt, zone=zone, hours=3, arrival=arrival)
    await _replan(rt)
    if not prospective:
        rt.advance_clock(minutes=3)
    snap = await capture_atomic_snapshot(rt, horizon_minutes=240)
    fork = build_sandbox_runtime(snap)
    live = rt.simulator
    shadow = fork.simulator
    baseline_physics = live.snapshot_physics_state()
    original_session = baseline_physics["sessions"][original.booking_id]

    revision_patch = ReviseVehicle(
        op="revise_vehicle",
        booking_id=original.booking_id,
        target_soc=75,
        deadline=original.request.deadline + timedelta(minutes=20),
    )
    revised = _prepare_revision(snap, original, revision_patch).revised_booking
    assert revised.request.soc_now == original.request.soc_now
    assert revised.energy.battery_energy_kwh == pytest.approx(
        original_session["battery_capacity_kwh"] * (75 - original.request.soc_now) / 100
    )
    assert revised.initial_request() == original.request

    kwargs = dict(target=0.75, deadline=revised.request.deadline, required_output_kwh=revised.energy.grid_energy_kwh)
    evt_live = live.revise_vehicle_commitment(original.booking_id, **kwargs)
    evt_cf = shadow.revise_sandbox_vehicle(original.booking_id, **kwargs)
    assert evt_live.booking_id == evt_cf.booking_id == original.booking_id
    assert evt_live.occurred_at == evt_cf.occurred_at
    rt.store.save_booking(revised)
    state = live.snapshot_physics_state()
    sandbox_state = shadow.snapshot_physics_state()
    current = state["sessions"][original.booking_id]
    assert current == sandbox_state["sessions"][original.booking_id]
    for key in (
        "current_soc",
        "current_capacity_kwh",
        "delivered_battery_kwh",
        "delivered_grid_kwh",
        "connector_id",
        "last_connector_id",
        "state",
        "arrival_at",
        "charge_started_at",
    ):
        assert current[key] == original_session[key]
    for key in ("queues_by_zone", "occupied_connectors", "held_setpoints_kw"):
        assert state[key] == sandbox_state[key] == baseline_physics[key]
    assert current["target_soc"] == 0.75 and datetime.fromisoformat(current["departure_at"]) == revised.request.deadline
    assert (await capture_atomic_snapshot(rt, horizon_minutes=240)).known_bookings == (revised,)
    restored = HybridStation.from_physics_seed(rt.config, live.export_physics_seed())
    assert restored.snapshot_physics_state() == state


async def test_completed_target_and_waiting_vehicle_keep_their_physical_history():
    rt = _rt()
    first, second = (_add(rt, name, hours=3) for name in ("a", "b"))
    waiting = _add(rt, "c", hours=4)
    await _replan(rt)
    rt.advance_clock(minutes=10)
    station = rt.simulator
    before = station.snapshot_physics_state()
    assert before["sessions"][first.booking_id]["state"] == "CHARGING"
    assert before["sessions"][waiting.booking_id]["state"] == "QUEUED"
    snap = await capture_atomic_snapshot(rt, horizon_minutes=240)
    revised = _prepare_revision(
        snap, first, ReviseVehicle(op="revise_vehicle", booking_id=first.booking_id, target_soc=21)
    ).revised_booking
    station.revise_vehicle_commitment(
        first.booking_id,
        target=0.21,
        deadline=revised.request.deadline,
        required_output_kwh=revised.energy.grid_energy_kwh,
    )
    rt.store.save_booking(revised)
    middle = station.snapshot_physics_state()
    a = middle["sessions"][first.booking_id]
    assert a["state"] == "FINISHED" and a["completed_at"] == station.now.isoformat()
    assert a["current_capacity_kwh"] == before["sessions"][first.booking_id]["current_capacity_kwh"]
    assert middle["queues_by_zone"] == before["queues_by_zone"]
    assert middle["sessions"][second.booking_id] == before["sessions"][second.booking_id]
    station.revise_vehicle_commitment(
        waiting.booking_id,
        target=0.5,
        deadline=waiting.request.deadline + timedelta(minutes=1),
        required_output_kwh=20,
    )
    end = station.snapshot_physics_state()
    assert end["queues_by_zone"] == before["queues_by_zone"]
    assert end["sessions"][waiting.booking_id]["state"] == "QUEUED"


async def test_original_deadline_evidence_and_effective_deadline_are_separate_on_real_station():
    rt = _rt()
    subject = _add(rt, hours=3 + 10 / 60)
    await _replan(rt)
    original_deadline = subject.request.deadline
    deadline = original_deadline + timedelta(minutes=40)
    updated_request = subject.request.model_copy(update={"deadline": deadline})
    revised = subject.with_revised_commitment(updated_request, subject.energy)
    rt.simulator.revise_vehicle_commitment(
        subject.booking_id,
        target=0.8,
        deadline=deadline,
        required_output_kwh=subject.energy.grid_energy_kwh,
    )
    rt.store.save_booking(revised)
    early = await run_negotiation_baseline(await capture_atomic_snapshot(rt, horizon_minutes=240))
    (dual,) = early.outcomes
    assert dual.original.status == SlaStatus.MISSED and dual.original.shortfall_kwh > 0
    assert dual.effective.status == SlaStatus.MET and dual.effective.shortfall_kwh == 0
    assert original_deadline < dual.original.crossing_at <= deadline
    assert dual.effective.crossing_at == dual.original.crossing_at
    assert early.branch.outcome_ledger.vehicles[0].original_deadline == deadline
    assert early.branch.outcome_ledger.vehicles[0].met_original_sla is True

    rt.advance_clock(minutes=191)
    late = await run_negotiation_baseline(await capture_atomic_snapshot(rt, horizon_minutes=50))
    (dual,) = late.outcomes
    assert dual.original.status == SlaStatus.UNOBSERVED
    assert dual.original.evidence == SlaEvidence.HISTORICAL_UNAVAILABLE
    assert dual.original.shortfall_kwh is None
    totals = summarize_dual_sla(late.outcomes)
    assert totals.original.unknown == 1 and totals.original.denominator == 0
    assert totals.effective.met == totals.effective.denominator == 1


def test_observer_records_exact_boundary_and_keeps_fractional_minute_unknown_if_energy_changed():
    first = booking("exact", hours=1 / 60)
    original = first.request.deadline
    revised = first.with_revised_commitment(
        first.request.model_copy(update={"deadline": original + timedelta(seconds=30)}), first.energy
    )
    observer = DualSlaObserver(NOW, (revised,))
    for step, energy in enumerate((16, 48, 64)):
        observer.observe(
            NOW + timedelta(minutes=step),
            {
                "exact": {
                    "state": "CHARGING",
                    "battery_capacity_kwh": 80,
                    "current_capacity_kwh": energy,
                    "departed_at": None,
                }
            },
        )
    (row,) = observer.results(NOW + timedelta(minutes=2))
    assert row.original.evidence == SlaEvidence.DEADLINE_SAMPLE
    assert row.original.soc_at_deadline_pct == 60 and row.original.shortfall_kwh == 16
    assert row.effective.evidence == SlaEvidence.SAMPLE_UNAVAILABLE
    assert row.effective.shortfall_kwh is None
