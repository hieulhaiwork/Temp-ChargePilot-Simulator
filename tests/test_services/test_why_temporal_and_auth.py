"""WP2.6 — Temporal resolution (G1-F06), restart stale traces, authorization & privacy projection tests (Gate 2).

Covers every required temporal and security case:
- Trace starting before query window and overlapping into it + exact sub-window measured calculation.
- Trace closed early by replan (effective_end < planned_end).
- Multiple decisions at the exact same timestamp.
- Multi-trace window with different policies (per-fact provenance preserved, no misattribution).
- Stale active trace left in DB after process restart (never treated as infinitely active).
- Temporal gap between traces, zero-sample trace, incomplete measured coverage (with and without violation).
- Legacy summary-only DB record (`full_payload=None`).
- Query beyond available data & pagination truncation.
- Resident ownership (active + historical), non-enumerating FORBIDDEN (unauthorized vs nonexistent ID),
  cross-resident privacy projection across all 6 topics, and EvidenceRef dereference auth bypass block.
"""

import copy
import json
from datetime import datetime, timedelta

import pytest

pytest.importorskip("ev2gym")

from src.models.charging import BookingStatus  # noqa: E402
from src.models.control import Role  # noqa: E402
from src.models.copilot import (  # noqa: E402
    ActorContext,
    EvidenceCategory,
    EvidenceRef,
    FactStage,
    TemporalBasis,
    TimeWindow,
    WhyAnswer,
    WhyQuery,
    WhyReason,
    WhyStatus,
    WhySubjectScope,
    WhyTopic,
)
from src.models.decision_trace import TRACE_SCHEMA  # noqa: E402
from src.models.identity import UserRecord  # noqa: E402
from src.services import decision_trace, repository, runtime  # noqa: E402
from src.services.copilot import explain_why  # noqa: E402
from src.services.copilot.evidence import (  # noqa: E402
    AuthorizedSubject,
    EvidenceCollector,
    resolve_evidence_ref,
    verify_privacy_projection,
)
from src.services.copilot.trace_reader import extract_measured_slice, resolve_traces_from_records  # noqa: E402
from tests.factories import VN, booking  # noqa: E402

T0 = datetime(2026, 11, 24, 18, 0, tzinfo=VN)
STATION_ID = "CHARGEPILOT-MVP1"


def _operator(station_id: str = STATION_ID) -> ActorContext:
    return ActorContext(actor_id="op-1", role=Role.OPERATOR, station_id=station_id)


def _resident(actor_id: str, station_id: str = STATION_ID) -> ActorContext:
    return ActorContext(actor_id=actor_id, role=Role.RESIDENT, station_id=station_id)


def _seed_user_and_booking(bid: str, resident_id: str, *, status: BookingStatus = BookingStatus.CONFIRMED):
    repository.upsert_user(
        UserRecord(
            user_id=resident_id,
            email=f"{resident_id}@example.invalid",
            role=Role.RESIDENT,
            display_name=resident_id,
            created_at=T0,
        )
    )
    b = booking(bid, zone="DC", kwh=35.0, hours=2.0, now=T0).model_copy(
        update={"resident_id": resident_id, "status": status}
    )
    repository.save_booking(b)
    return b


def _synthetic_trace(
    cid: str,
    decided_at: datetime,
    *,
    minute: int = 0,
    planned_minutes: int = 15,
    closed: bool = True,
    closed_after_minutes: int | None = None,
    policy_id: str = "M3a",
    policy_version: str = "1",
    schedule_version: int = 1,
    booking_kw_samples: list[tuple[int, dict[str, float]]] | None = None,
    coverage_status: str | None = None,
    post_apply: str | None = None,
    hard_violations: list[str] | None = None,
    held_booking_ids: list[str] | None = None,
    waiting_dc: list[str] | None = None,
) -> dict:
    """Build a valid `chargepilot.backend_decision_trace/2` payload with explicit temporal metadata."""
    start_at = decided_at
    planned_end_at = decided_at + timedelta(minutes=planned_minutes)
    samples_spec = booking_kw_samples if booking_kw_samples is not None else []
    eff_dur = (
        closed_after_minutes if closed_after_minutes is not None else (len(samples_spec) if closed else planned_minutes)
    )
    closed_at = decided_at + timedelta(minutes=eff_dur) if closed else None

    all_vids = set(waiting_dc or ()) | set(held_booking_ids or ())
    for _, kw_map in samples_spec:
        all_vids.update(kw_map.keys())
    if not all_vids:
        all_vids = {"b-a"}

    proposed_map = {vid: 30.0 for vid in sorted(all_vids) if vid not in (waiting_dc or ())}
    actual_samples = []
    held_samples = []
    output_kwh: dict[str, float] = {}
    sample_mins: dict[str, int] = {}
    for offset, kw_map in samples_spec:
        sm = minute + offset
        em = sm + 1
        s_at = (decided_at + timedelta(minutes=offset)).isoformat()
        e_at = (decided_at + timedelta(minutes=offset + 1)).isoformat()
        actual_samples.append(
            {"start_minute": sm, "end_minute": em, "start_at": s_at, "end_at": e_at, "by_booking_kw": dict(kw_map)}
        )
        held_samples.append(
            {"start_minute": sm, "end_minute": em, "start_at": s_at, "end_at": e_at, "by_booking_kw": dict(kw_map)}
        )
        for vid, kw in kw_map.items():
            output_kwh[vid] = output_kwh.get(vid, 0.0) + kw / 60.0
            sample_mins[vid] = sample_mins.get(vid, 0) + 1

    avg_kw = {vid: output_kwh[vid] * 60.0 / sample_mins[vid] for vid in sample_mins}
    grid_kwh = {vid: kwh / 0.95 for vid, kwh in output_kwh.items()}
    retained_mins = len(samples_spec)
    cov = coverage_status or (
        "not_evaluated"
        if not closed
        else (
            "complete"
            if retained_mins == eff_dur and retained_mins > 0
            else ("no_samples" if retained_mins == 0 else "incomplete")
        )
    )
    post = post_apply or (
        "not_evaluated"
        if not closed
        else (
            "violation"
            if hard_violations
            else ("incomplete" if cov == "incomplete" else ("pass" if avg_kw else "no_samples"))
        )
    )

    vehicles_obs = {}
    for vid in sorted(all_vids):
        is_wait = vid in (waiting_dc or ())
        vehicles_obs[vid] = {
            "zone": "DC",
            "state": "QUEUED" if is_wait else "CHARGING",
            "connector_id": None if is_wait else "DC-01-1",
            "queue_position": (waiting_dc.index(vid) + 1) if is_wait and waiting_dc else None,
            "planned_assigned_connector": None,
            "soc": 0.35,
            "target_soc": 0.80,
            "deadline_minute": minute + 90,
            "deadline_at": (decided_at + timedelta(minutes=90)).isoformat(),
            "remaining_kwh": 27.0,
            "vehicle_max_output_kw": 60.0,
            "allowed_output_kw": 60.0,
            "completed_at_minute": None,
            "completed_at": None,
        }

    trace = {
        "trace_schema": TRACE_SCHEMA,
        "correlation_id": cid,
        "station_id": STATION_ID,
        "decided_at": decided_at.isoformat(),
        "minute": minute,
        "trigger": {"type": "tick", "event_id": f"ev-{cid}", "booking_id": None, "batched": []},
        "policy": {"id": policy_id, "version": policy_version},
        "state_version": schedule_version,
        "experiment": {
            "policy_id": policy_id,
            "policy_version": policy_version,
            "dc_charging_model": {"name": "synthetic_taper_v1", "version": "1"},
            "fingerprint": f"fp-{policy_id}",
        },
        "schedule_version": schedule_version,
        "time_config": {"physics_step_minutes": 1, "decision_interval_minutes": 15, "planning_horizon_minutes": None},
        "interval": {
            "start_minute": minute,
            "end_minute": minute + planned_minutes,
            "planning_interval_minutes": planned_minutes,
            "start_at": start_at.isoformat(),
            "end_at": planned_end_at.isoformat(),
        },
        "reason_codes": ["PLANNED"],
        "budgets_kw": {"AC": 22.0, "DC": 78.0},
        "proposed_setpoints_kw": proposed_map,
        "approved_setpoints_kw": proposed_map,
        "consent": {"adjustments_kw": {}, "rechecked_by_physical_guard": False},
        "guard_inputs": None,
        "commands": [
            {
                "command_id": f"cmd-{cid}-{vid}",
                "recorded_at": decided_at.isoformat(),
                "type": "set_power",
                "source": "optimizer",
                "connector_id": "DC-01-1",
                "booking_id": vid,
                "power_kw": kw,
                "guard_passed": True,
                "violations": [],
                "approval_id": None,
                "executed": True,
                "note": "",
            }
            for vid, kw in proposed_map.items()
        ],
        "emergency_commands": [],
        "held_for_pending_approval": [],
        "command_exclusions": [],
        "validation": {
            "pre_apply_physical": "pass",
            "business_guard": {"status": "evaluated", "source": "commands, emergency_commands"},
            "post_apply": post,
            "fail_safe": {"status": "not_triggered", "command_ids": [], "outcomes": []},
        },
        "safety": {
            "hard_limit_violations": [],
            "held_booking_ids": list(held_booking_ids or ()),
            "by_booking": {vid: {"safety_hold": True} for vid in (held_booking_ids or ())},
        },
        "planned": {
            "minute": minute,
            "end_minute": minute + planned_minutes,
            "interval_minutes": planned_minutes,
            "planning_interval_minutes": planned_minutes,
            "interval_start_at": start_at.isoformat(),
            "interval_end_at": planned_end_at.isoformat(),
            "algorithms": {
                "dispatch": {"AC": "fifo", "DC": "llf" if policy_id != "B0" else "fcfs"},
                "optimizers": {
                    "AC": "equal_share" if policy_id == "B0" else "ac_rolling_lp",
                    "DC": "equal_share" if policy_id == "B0" else "rolling_lp",
                },
                "coordinator": "fixed_share",
            },
            "observed": {
                "ports": {
                    "DC-01-1": {
                        "port": "DC-01/P1",
                        "cabinet_id": "DC-01",
                        "zone": "DC",
                        "port_limit_kw": 60.0,
                        "faulted": False,
                        "occupied_booking_id": "b-a",
                    }
                },
                "zone_summary": {
                    "DC": {
                        "total_ports": 2,
                        "occupied_ports": 2 if waiting_dc else 1,
                        "empty_ports": 0 if waiting_dc else 1,
                        "faulted_ports": 0,
                        "waiting_count": len(waiting_dc or ()),
                    }
                },
                "queues_by_zone": {"DC": list(waiting_dc or ())},
                "empty_connectors_by_zone": {"DC": [] if waiting_dc else ["DC-01-2"]},
                "faulted_connectors": [],
                "vehicles": vehicles_obs,
            },
            "dispatch": {
                "DC": {
                    "policy": "fcfs" if policy_id == "B0" else "llf",
                    "waiting_before": list(waiting_dc or ()),
                    "empty_connectors_before": [] if waiting_dc else ["DC-01-2"],
                    "planned_assignments": {},
                    "waiting_after_plan": list(waiting_dc or ()),
                }
            },
            "dc_waiting_laxity": {},
            "demand_output_kw": {"DC": 60.0},
            "physical_limits": {
                "grid_input_kw": 106.0,
                "grid_input_unbounded": False,
                "supply_mode": "shared",
                "independent_grid_input_kw": None,
                "zone_output_kw": {"AC": 22.0, "DC": 120.0},
                "cabinet_output_kw": {"DC-01": 120.0},
                "port_output_kw": {"DC-01-1": 60.0, "DC-01-2": 60.0},
                "conversion_efficiency": 0.95,
                "charging_efficiency": 0.98,
            },
            "coordinator": {
                "policy": "fixed_share",
                "assigned_output_kw": {"AC": 22.0, "DC": 78.0},
                "default_zone_budget_kw": {"AC": 22.0, "DC": 78.0},
                "requested_output_kw": {"DC": 60.0},
                "reason_codes": {"DC": ["fixed_share"]},
                "fallback_reason": None,
                "diagnostics": {},
            },
            "optimizers": {
                "DC": {
                    "policy": "equal_share" if policy_id == "B0" else "rolling_lp",
                    "solver_status": "not_applicable" if policy_id == "B0" else "optimal",
                    "fallback_reason": None,
                    "projected_shortfall_kwh": None if policy_id == "B0" else {vid: 0.0 for vid in proposed_map},
                }
            },
            "binding_constraints": [],
            "tariff": None,
        },
        "power": {
            "proposed": {"unit": "kW", "source": "kernel.proposal", "by_booking_kw": proposed_map},
            "approved": {"unit": "kW", "source": "kernel.approval", "by_booking_kw": proposed_map},
            "dispatched": {
                "unit": "kW",
                "source": "dispatcher",
                "command_ids": [f"cmd-{cid}-{vid}" for vid in proposed_map],
            },
            "effective_setpoint": (
                {"unit": "kW", "source": "kernel.held_setpoints", "samples": held_samples}
                if closed and held_samples
                else None
            ),
            "actual_output": (
                {
                    "unit": "kW",
                    "source": "physics.applied_result.actual_kw",
                    "samples": actual_samples,
                    "sample_minutes_by_booking": sample_mins,
                    "average_by_booking_kw": avg_kw,
                }
                if closed and actual_samples
                else None
            ),
        },
        "decision": None,
        "applied": (
            {
                "from_minute": actual_samples[0]["start_minute"] if actual_samples else None,
                "to_minute": actual_samples[-1]["end_minute"] if actual_samples else None,
                "from_at": actual_samples[0]["start_at"] if actual_samples else None,
                "to_at": actual_samples[-1]["end_at"] if actual_samples else None,
                "closed_at": closed_at.isoformat() if closed_at else None,
                "minutes": retained_mins,
                "output_kwh": output_kwh,
                "battery_stored_kwh": {vid: kwh * 0.98 for vid, kwh in output_kwh.items()},
                "grid_input_kwh": grid_kwh,
                "completed": [],
                "hard_violations": list(hard_violations or ()),
                "hard_violation_details": [],
                "budget_deviation_kw": {},
                "budget_deviation_minutes": 0,
                "command_deadband_kw": {},
                "command_deadband_minutes": 0,
                "stale_setpoint_kw": {},
                "coverage": {
                    "status": cov,
                    "expected_from_minute": minute,
                    "expected_to_minute": minute + eff_dur,
                    "expected_from_at": decided_at.isoformat(),
                    "expected_to_at": closed_at.isoformat() if closed_at else None,
                    "expected_minutes": eff_dur,
                    "retained_minutes": retained_mins,
                    "dropped_minutes": max(0, eff_dur - retained_mins) if cov == "incomplete" else 0,
                    "dropped_hard_violations": 0,
                },
            }
            if closed
            else None
        ),
        "booking_ids": sorted(all_vids),
        "closed": closed,
        "evidence_refs": {},
    }
    return trace


# ---- 1. G1-F06 Temporal Resolution Tests (DB-backed PostgreSQL) -------------------------------


def test_temporal_overlap_pre_window_trace_and_exact_subwindow_average(clean_db):
    _seed_user_and_booking("b-a", "res-a")
    # Trace decided at 18:00 covers [18:00, 18:10): first 5 min = 10 kW, next 5 min = 20 kW (full-trace avg = 15 kW)
    samples = [(m, {"b-a": 10.0 if m < 5 else 20.0}) for m in range(10)]
    t1 = _synthetic_trace(
        "t-pre", T0, minute=0, planned_minutes=15, closed=True, closed_after_minutes=10, booking_kw_samples=samples
    )
    decision_trace.persist(t1, True)

    # Query sub-window [18:05, 18:10) -> must overlap t-pre AND compute 20.0 kW (NOT full-trace avg 15.0 kW!)
    ans = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            window=TimeWindow(start=T0 + timedelta(minutes=5), end=T0 + timedelta(minutes=10)),
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans.status == WhyStatus.OK
    assert [t.correlation_id for t in ans.traces] == ["t-pre"]
    avg_fact = next(f for f in ans.facts if f.name == "power.measured_actual_output_avg_kw")
    assert avg_fact.value == pytest.approx(20.0, abs=1e-4)
    kwh_fact = next(f for f in ans.facts if f.name == "energy.measured_output_kwh")
    assert kwh_fact.value == pytest.approx(20.0 * 5 / 60, abs=1e-4)


def test_early_replan_truncates_effective_interval_and_same_timestamp_returns_both(clean_db):
    _seed_user_and_booking("b-a", "res-a")
    # Two decisions at exact T0: t0a (point decision v1) and t0b (planned 15m, closed early at +4m)
    t0a = _synthetic_trace(
        "t-0a",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=0,
        schedule_version=1,
        booking_kw_samples=[],
    )
    t0b = _synthetic_trace(
        "t-0b",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=4,
        schedule_version=2,
        policy_id="B0",
        booking_kw_samples=[(m, {"b-a": 12.0}) for m in range(4)],
    )
    t1 = _synthetic_trace(
        "t-1",
        T0 + timedelta(minutes=4),
        minute=4,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=6,
        schedule_version=3,
        policy_id="M3a",
        booking_kw_samples=[(m, {"b-a": 30.0}) for m in range(6)],
    )
    for t in (t0a, t0b, t1):
        decision_trace.persist(t, True)

    # As-of exact T0: returns BOTH t-0a and t-0b in chronological/version order
    ans_t0 = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POLICY, at=T0),
        _operator(),
        station_id=STATION_ID,
    )
    assert [t.correlation_id for t in ans_t0.traces] == ["t-0a", "t-0b"]
    # Different policies -> top-level policy_id is None, per-fact provenance carries exact policy!
    assert ans_t0.policy_id is None
    assert ans_t0.decision_time is None
    assert {(f.correlation_id, f.policy_id) for f in ans_t0.facts if f.name == "policy.id"} == {
        ("t-0a", "M3a"),
        ("t-0b", "B0"),
    }

    # As-of T0+6m: t-0b closed early at +4m, so ONLY t-1 matches (NOT t-0b even though planned_end was +15m!)
    ans_t6 = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=6),
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert [t.correlation_id for t in ans_t6.traces] == ["t-1"]
    assert ans_t6.policy_id == "M3a"


def test_stale_active_trace_after_restart_is_never_infinitely_active(clean_db, monkeypatch):
    _seed_user_and_booking("b-a", "res-a")
    # Old active trace saved before crash/restart (planned 15m, never closed)
    stale_active = _synthetic_trace("t-stale", T0, minute=0, planned_minutes=15, closed=False, schedule_version=1)
    decision_trace.persist(stale_active, False)

    # Query 2 hours later after restart (no live open trace) -> MUST NOT match stale_active!
    ans_later = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(hours=2),
        ),
        _operator(),
        station_id=STATION_ID,
        live_open_correlation_id=None,
        live_open_known=True,
    )
    assert ans_later.status == WhyStatus.NO_DATA
    assert "stale_active_trace_unclosed_after_restart" in ans_later.missing_evidence
    assert "query_exceeds_available_evidence" in ans_later.missing_evidence

    # Query within [T0, T0+15m) after restart with live_open_known=True -> flagged stale_after_restart
    ans_during = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=3),
        ),
        _operator(),
        station_id=STATION_ID,
        live_open_correlation_id=None,
        live_open_known=True,
    )
    assert ans_during.status == WhyStatus.PARTIAL
    assert ans_during.traces[0].stale_after_restart is True
    assert "stale_active_trace_unclosed_after_restart" in ans_during.missing_evidence

    # Same check via DEFAULT path when process restarted (runtime._live = None, no injected live_open_known)
    monkeypatch.setattr(runtime, "_live", None)
    ans_default = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=3),
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans_default.status == WhyStatus.PARTIAL
    assert ans_default.traces[0].stale_after_restart is True
    assert "stale_active_trace_unclosed_after_restart" in ans_default.missing_evidence


def test_temporal_gap_zero_sample_incomplete_with_violation_legacy_and_truncation(clean_db):
    _seed_user_and_booking("b-a", "res-a")
    # Trace 1: [18:00, 18:05) normal; Gap [18:05, 18:10); Trace 2: [18:10, 18:15) incomplete + hard violation
    t1 = _synthetic_trace(
        "t-gap-1",
        T0,
        minute=0,
        planned_minutes=5,
        closed=True,
        closed_after_minutes=5,
        schedule_version=1,
        booking_kw_samples=[(m, {"b-a": 25.0}) for m in range(5)],
    )
    t2 = _synthetic_trace(
        "t-gap-2",
        T0 + timedelta(minutes=10),
        minute=10,
        planned_minutes=5,
        closed=True,
        closed_after_minutes=5,
        schedule_version=2,
        booking_kw_samples=[(3, {"b-a": 25.0}), (4, {"b-a": 25.0})],  # 3 minutes evicted!
        coverage_status="incomplete",
        post_apply="violation",
        hard_violations=["grid limit exceeded"],
    )
    decision_trace.persist(t1, True)
    decision_trace.persist(t2, True)

    # Window covering [18:00, 18:15) detects BOTH gap AND incomplete coverage AND preserves violation!
    ans_gap = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            window=TimeWindow(start=T0, end=T0 + timedelta(minutes=15)),
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans_gap.status == WhyStatus.PARTIAL
    assert "temporal_gap_in_window" in ans_gap.missing_evidence
    assert "incomplete_measured_coverage" in ans_gap.missing_evidence
    assert "STATION_POST_APPLY_HARD_VIOLATION" in {r.code for r in ans_gap.reasons}

    # Truncation when limit=1 over 2 overlapping traces
    ans_trunc = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            window=TimeWindow(start=T0, end=T0 + timedelta(minutes=15)),
            limit=1,
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans_trunc.truncated is True
    assert ans_trunc.status == WhyStatus.PARTIAL
    assert "trace_window_truncated" in ans_trunc.missing_evidence

    # Legacy summary-only record at T0 + 1h
    legacy_time = T0 + timedelta(hours=1)
    legacy_t = _synthetic_trace("t-legacy", legacy_time, minute=60, closed=True)
    repository.save_decision_trace(decision_trace.summary(legacy_t), None)
    ans_legacy = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.POWER, at=legacy_time),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans_legacy.status == WhyStatus.NO_DATA
    assert "legacy_summary_only_trace" in ans_legacy.missing_evidence


# ---- 2. Authorization & Privacy Projection Tests ------------------------------------------


def test_resident_authorization_non_enumerating_and_historical_booking_access(clean_db):
    _seed_user_and_booking("b-a", "res-a", status=BookingStatus.COMPLETED)  # historical booking!
    _seed_user_and_booking("b-b", "res-b", status=BookingStatus.CHARGING)
    t = _synthetic_trace(
        "t-auth",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=5,
        booking_kw_samples=[(m, {"b-a": 20.0, "b-b": 40.0}) for m in range(5)],
        held_booking_ids=["b-b"],
        waiting_dc=["b-c"],
    )
    decision_trace.persist(t, True)

    # Resident A asking about Resident B's booking vs nonexistent booking -> IDENTICAL FORBIDDEN (no oracle!)
    ans_other = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING, booking_id="b-b", topic=WhyTopic.POWER, at=T0 + timedelta(minutes=1)
        ),
        _resident("res-a"),
        station_id=STATION_ID,
    )
    ans_missing = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="does-not-exist",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=1),
        ),
        _resident("res-a"),
        station_id=STATION_ID,
    )
    assert ans_other.status == WhyStatus.FORBIDDEN
    assert ans_other.model_dump() == ans_missing.model_dump()

    # Resident cannot query station scope; Operator cannot query own_booking or another site
    assert (
        explain_why(
            WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.OVERVIEW, at=T0),
            _resident("res-a"),
            station_id=STATION_ID,
        ).status
        == WhyStatus.FORBIDDEN
    )
    assert (
        explain_why(
            WhyQuery(subject_scope=WhySubjectScope.OWN_BOOKING, topic=WhyTopic.OVERVIEW, at=T0),
            _operator(),
            station_id=STATION_ID,
        ).status
        == WhyStatus.FORBIDDEN
    )
    assert (
        explain_why(
            WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.OVERVIEW, at=T0),
            _operator(station_id="OTHER-SITE"),
            station_id=STATION_ID,
        ).status
        == WhyStatus.FORBIDDEN
    )

    # Resident A CAN query their own historical completed booking across ALL 6 topics with ZERO leakage of b-b or b-c!
    for topic in WhyTopic:
        ans_own = explain_why(
            WhyQuery(
                subject_scope=WhySubjectScope.OWN_BOOKING,
                booking_id="b-a",
                topic=topic,
                at=T0 + timedelta(minutes=1),
            ),
            _resident("res-a"),
            station_id=STATION_ID,
        )
        assert ans_own.status == WhyStatus.OK, f"Topic {topic} failed: {ans_own.missing_evidence}"
        blob = json.dumps(ans_own.model_dump(mode="json"), ensure_ascii=False)
        assert "b-b" not in blob, f"Leaked b-b in {topic}: {blob}"
        assert "b-c" not in blob, f"Leaked b-c in {topic}: {blob}"
        assert "res-b" not in blob, f"Leaked res-b in {topic}: {blob}"


def test_syntactically_valid_evidence_ref_cannot_bypass_resident_authorization():
    t = _synthetic_trace(
        "t-bypass",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=5,
        booking_kw_samples=[(m, {"b-a": 20.0, "b-b": 40.0}) for m in range(5)],
        held_booking_ids=["b-b"],
        waiting_dc=["b-c"],
    )
    res_a = _resident("res-a")

    forbidden_paths = [
        "/planned/observed/vehicles/b-b/soc",
        "/planned/observed/queues_by_zone/DC",
        "/safety/held_booking_ids",
        "/safety/by_booking/b-b/safety_hold",
        "/power/approved/by_booking_kw/b-b",
        "/commands/1/power_kw",  # b-b's command row
        "/booking_ids",
        "/planned/observed/vehicles",
    ]
    b_a = booking("b-a", zone="DC", kwh=35.0, hours=2.0, now=T0).model_copy(update={"resident_id": "res-a"})
    for path in forbidden_paths:
        implied_subj = "b-b" if "b-b" in path or path == "/commands/1/power_kw" else "station"
        ref = EvidenceRef(
            ref_id=f"t-bypass:{TRACE_SCHEMA}#{path}",
            correlation_id="t-bypass",
            trace_schema=TRACE_SCHEMA,
            source_path=path,
            subject=implied_subj,
            decided_at=T0,
            policy_id="M3a",
            policy_version="1",
        )
        ok, _ = resolve_evidence_ref(ref, t, res_a, booking=b_a)
        assert not ok, f"Resident A must NOT dereference {path}"
        # Operator in same station CAN dereference the exact same valid pointer
        op_ok, _ = resolve_evidence_ref(ref, t, _operator())
        assert op_ok, f"Operator should dereference valid pointer {path}"


# ---- 3. G2-F01..F07 / F05a / F05b Temporal Integration, Grounding, Attribution & Auth ------


def _make_dummy_booking(bid: str, resident_id: str):
    return booking(bid, zone="DC", kwh=35.0, hours=2.0, now=T0).model_copy(update={"resident_id": resident_id})


def _trace_with_t12_violation(*, vehicle_ids: list[str], held_booking_ids: list[str] | None = None) -> dict:
    tr = _synthetic_trace(
        "t-viol-t12",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=15,
        booking_kw_samples=[(m, {"b-a": 20.0, "b-b": 40.0}) for m in range(15)],
        post_apply="violation",
        hard_violations=["charging_model exceeded at minute 12"],
        held_booking_ids=held_booking_ids or [],
    )
    tr["applied"]["hard_violation_details"] = [
        {
            "minute": 12,
            "kind": "charging_model",
            "vehicle_ids": list(vehicle_ids),
            "message": "charging_model exceeded at minute 12",
        }
    ]
    return tr


def test_g2_f01_fractional_window_uses_exact_overlap_not_full_sample_duration():
    trace = _synthetic_trace(
        "t-frac",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 60.0}), (1, {"b-a": 30.0})],
    )
    win = TimeWindow(start=T0 + timedelta(seconds=30), end=T0 + timedelta(seconds=90))
    ans = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POWER, window=win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    kwh = next(f for f in ans.facts if f.name == "energy.measured_output_kwh")
    avg = next(f for f in ans.facts if f.name == "power.measured_actual_output_avg_kw")
    assert kwh.value == pytest.approx(0.75, abs=1e-5)
    assert avg.value == pytest.approx(45.0, abs=1e-5)
    assert any("piecewise-constant" in a for a in ans.assumptions)


def test_g2_f01_as_of_query_exposes_power_never_accumulated_sample_energy():
    trace = _synthetic_trace(
        "t-asof-e",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 60.0}), (1, {"b-a": 30.0})],
    )
    ans = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(seconds=30),
        ),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert not any(f.name.startswith("energy.measured") for f in ans.facts)
    power_fact = next(
        f for f in ans.facts if f.name in ("power.measured_actual_output_kw", "power.measured_actual_output_avg_kw")
    )
    assert power_fact.value == pytest.approx(60.0, abs=1e-5)


def test_g2_f01_overlapping_duplicate_samples_never_double_counted():
    trace = _synthetic_trace(
        "t-dup-sample",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 60.0}), (1, {"b-a": 30.0})],
    )
    dup = copy.deepcopy(trace["power"]["actual_output"]["samples"][0])
    trace["power"]["actual_output"]["samples"].insert(1, dup)
    res = resolve_traces_from_records([trace], window=TimeWindow(start=T0, end=T0 + timedelta(minutes=2)))
    sl = extract_measured_slice(res.traces[0], window=TimeWindow(start=T0, end=T0 + timedelta(minutes=2)))
    assert sl.output_kwh_by_booking["b-a"] == pytest.approx(1.5, abs=1e-5)


def test_g2_f02_subwindow_derived_facts_list_all_contributing_samples_and_efficiency():
    trace = _synthetic_trace(
        "t-ground",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=5,
        booking_kw_samples=[(m, {"b-a": 10.0 * (m + 1)}) for m in range(5)],
    )
    win = TimeWindow(start=T0 + timedelta(minutes=1), end=T0 + timedelta(minutes=4))
    ans = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POWER, window=win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    avg_fact = next(f for f in ans.facts if f.name == "power.measured_actual_output_avg_kw")
    kwh_fact = next(f for f in ans.facts if f.name == "energy.measured_output_kwh")
    grid_fact = next(f for f in ans.facts if f.name == "energy.measured_grid_input_kwh")
    appr_fact = next(f for f in ans.facts if f.name == "power.approved_output_kw")

    assert getattr(appr_fact, "derivation_kind", None) == "direct"
    assert getattr(avg_fact, "derivation_kind", None) == "derived"
    assert getattr(avg_fact, "derivation_op", None) == "average"
    assert getattr(kwh_fact, "derivation_op", None) == "time_integration"
    assert getattr(grid_fact, "derivation_op", None) == "efficiency_conversion"

    for fact in (avg_fact, kwh_fact):
        paths = [r.split("#", 1)[1] for r in getattr(fact, "input_evidence_refs", [])]
        assert "/power/actual_output/samples/1/by_booking_kw/b-a" in paths
        assert "/power/actual_output/samples/2/by_booking_kw/b-a" in paths
        assert "/power/actual_output/samples/3/by_booking_kw/b-a" in paths

    grid_paths = [r.split("#", 1)[1] for r in getattr(grid_fact, "input_evidence_refs", [])]
    assert "/planned/physical_limits/conversion_efficiency" in grid_paths


def test_g2_f02_direct_fact_rejects_value_mismatch_against_canonical_trace_field():
    trace = _synthetic_trace(
        "t-direct", T0, minute=0, closed=True, closed_after_minutes=1, booking_kw_samples=[(0, {"b-a": 20.0})]
    )
    resolved = resolve_traces_from_records([trace], at=T0).traces[0]
    collector = EvidenceCollector(_operator())
    with pytest.raises(ValueError):
        collector.add_fact(
            resolved,
            name="power.approved_output_kw",
            subject="b-a",
            stage=FactStage.APPROVED,
            value=999.0,
            unit="kW",
            source_path="/power/approved/by_booking_kw/b-a",
        )


def test_g2_f03_subwindow_measured_facts_carry_derivation_interval_and_observed_has_no_planned_span():
    trace = _synthetic_trace(
        "t-meta",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=5,
        booking_kw_samples=[(m, {"b-a": 20.0}) for m in range(5)],
    )
    sub_start = T0 + timedelta(minutes=1)
    sub_end = T0 + timedelta(minutes=3)
    win = TimeWindow(start=sub_start, end=sub_end)

    ans_b = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POWER, window=win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    avg_b = next(f for f in ans_b.facts if f.name == "power.measured_actual_output_avg_kw")
    assert avg_b.interval_start == sub_start
    assert avg_b.interval_end == sub_end
    obs_allow = next(f for f in ans_b.facts if f.name == "vehicle.allowed_output_kw")
    assert obs_allow.interval_start is None and obs_allow.interval_end is None

    ans_s = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.POWER, window=win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    st_kwh = next(f for f in ans_s.facts if f.name == "energy.station_measured_output_kwh")
    assert st_kwh.interval_start == sub_start
    assert st_kwh.interval_end == sub_end

    ans_q = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.QUEUE, window=win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    obs_state = next(f for f in ans_q.facts if f.name == "vehicle.observed_state")
    assert obs_state.interval_start is None and obs_state.interval_end is None


def test_g2_f04_booking_query_respects_station_level_superseding_trace(clean_db, monkeypatch):
    _seed_user_and_booking("b-a", "res-a")
    _seed_user_and_booking("b-other", "res-other")
    t1 = _synthetic_trace(
        "t-sup-1", T0, minute=0, planned_minutes=15, closed=False, schedule_version=1, booking_kw_samples=[]
    )
    t2 = _synthetic_trace(
        "t-sup-2",
        T0 + timedelta(minutes=4),
        minute=4,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=10,
        schedule_version=2,
        booking_kw_samples=[(m, {"b-other": 30.0}) for m in range(10)],
    )
    decision_trace.persist(t1, False)
    decision_trace.persist(t2, True)
    monkeypatch.setattr(runtime, "_live", None)

    ans = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=6),
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert ans.status == WhyStatus.NO_DATA
    assert not ans.traces


def test_g2_f04_as_of_beyond_live_physics_clock_flagged_and_candidate_limit_not_starved(clean_db, monkeypatch):
    _seed_user_and_booking("b-a", "res-a")
    for i in range(25):
        ts = T0 - timedelta(minutes=60 - i)
        tr = _synthetic_trace(
            f"t-old-{i:02d}",
            ts,
            minute=i,
            planned_minutes=1,
            closed=True,
            closed_after_minutes=1,
            schedule_version=i + 1,
            booking_kw_samples=[(0, {"b-a": 10.0})],
        )
        decision_trace.persist(tr, True)
    for j in range(3):
        ts = T0 + timedelta(minutes=j * 3)
        tr = _synthetic_trace(
            f"t-win-{j}",
            ts,
            minute=100 + j * 3,
            planned_minutes=3,
            closed=True,
            closed_after_minutes=3,
            schedule_version=100 + j,
            booking_kw_samples=[(m, {"b-a": 20.0}) for m in range(3)],
        )
        decision_trace.persist(tr, True)

    win = TimeWindow(start=T0, end=T0 + timedelta(minutes=9))
    page1 = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POWER, window=win, limit=2),
        _operator(),
        station_id=STATION_ID,
    )
    assert [t.correlation_id for t in page1.traces] == ["t-win-0", "t-win-1"]
    assert page1.truncated is True
    next_cursor = getattr(page1, "next_cursor", None)
    assert next_cursor is not None

    page2 = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            window=win,
            limit=2,
            cursor=next_cursor,
        ),
        _operator(),
        station_id=STATION_ID,
    )
    assert [t.correlation_id for t in page2.traces] == ["t-win-2"]
    assert page2.truncated is False

    live_trace = _synthetic_trace("t-live-clk", T0, minute=0, planned_minutes=15, closed=False, schedule_version=200)

    class _FakeSim:
        now = T0 + timedelta(minutes=2)

    class _FakeLive:
        open_trace = {"trace": live_trace}
        simulator = _FakeSim()

    monkeypatch.setattr(runtime, "_live", _FakeLive())
    ans_future = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            at=T0 + timedelta(minutes=10),
        ),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[live_trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert ans_future.status == WhyStatus.PARTIAL
    assert "query_exceeds_live_physics_clock" in ans_future.missing_evidence


def test_g2_f05_no_future_completion_leakage_and_completion_ref_not_pre_decision_state():
    trace = _synthetic_trace(
        "t-comp",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=15,
        booking_kw_samples=[(m, {"b-a": 30.0}) for m in range(12)],
    )
    trace["applied"]["completed"] = ["b-a"]
    trace["applied"]["completed_by_booking"] = {
        "b-a": {"minute": 12, "completed_at": (T0 + timedelta(minutes=12)).isoformat()}
    }

    ans_t5 = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.DEADLINE_RISK,
            at=T0 + timedelta(minutes=5),
        ),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert "OBSERVED_CHARGE_COMPLETED" not in {r.code for r in ans_t5.reasons}

    ans_t12 = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.DEADLINE_RISK,
            at=T0 + timedelta(minutes=12),
        ),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    comp = next(r for r in ans_t12.reasons if r.code == "OBSERVED_CHARGE_COMPLETED")
    assert all(not ref.endswith("/planned/observed/vehicles/b-a/state") for ref in comp.evidence_refs)
    done_fact = next(f for f in ans_t12.facts if f.name == "deadline.observed_completed_at_minute")
    assert done_fact.time_scope != TemporalBasis.DECISION_SNAPSHOT
    assert done_fact.interval_start == T0 + timedelta(minutes=12)
    assert done_fact.interval_end == T0 + timedelta(minutes=12)


def test_no_incident_abstains_when_evidence_incomplete():
    trace_active = _synthetic_trace("t-act-inc", T0, minute=0, planned_minutes=15, closed=False)
    ans_act = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.INCIDENT, at=T0),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace_active],
        live_open_correlation_id="t-act-inc",
        live_open_known=True,
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert "NO_INCIDENT_OBSERVED" not in {r.code for r in ans_act.reasons}

    trace_incomp = _synthetic_trace(
        "t-incomp-inc",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=5,
        booking_kw_samples=[(0, {"b-a": 20.0})],
        coverage_status="incomplete",
        post_apply="incomplete",
    )
    ans_inc = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.INCIDENT, at=T0 + timedelta(minutes=1)),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace_incomp],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert "NO_INCIDENT_OBSERVED" not in {r.code for r in ans_inc.reasons}


def test_g2_f05_guard_block_pending_approval_and_hardware_bound_complete_evidence():
    trace = _synthetic_trace(
        "t-ev-full",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 30.0}), (1, {"b-a": 30.0})],
    )
    trace["commands"] = [
        {
            "command_id": "cmd-guard",
            "recorded_at": T0.isoformat(),
            "type": "set_power",
            "source": "optimizer",
            "connector_id": "DC-01-1",
            "booking_id": "b-a",
            "power_kw": 30.0,
            "guard_passed": False,
            "violations": [{"rule": "site_limit_exceeded", "message": "too high"}],
            "approval_id": None,
            "executed": False,
            "note": "",
        },
        {
            "command_id": "cmd-pend",
            "recorded_at": T0.isoformat(),
            "type": "set_power",
            "source": "optimizer",
            "connector_id": "DC-01-1",
            "booking_id": "b-a",
            "power_kw": 25.0,
            "guard_passed": True,
            "violations": [],
            "approval_id": "appr-42",
            "executed": False,
            "note": "",
        },
    ]
    ans_p = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.POWER, at=T0),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    blk = next(r for r in ans_p.reasons if r.code == "BUSINESS_GUARD_BLOCKED")
    blk_paths = [ref.split("#", 1)[1] for ref in blk.evidence_refs]
    assert "/commands/0/guard_passed" in blk_paths
    assert "/commands/0/violations/0/rule" in blk_paths

    pend = next(r for r in ans_p.reasons if r.code == "COMMAND_PENDING_APPROVAL")
    pend_paths = [ref.split("#", 1)[1] for ref in pend.evidence_refs]
    assert "/commands/1/approval_id" in pend_paths
    assert pend.params.get("decision_time_only") is True

    trace["planned"]["observed"]["vehicles"]["b-a"]["remaining_kwh"] = 50.0
    trace["planned"]["observed"]["vehicles"]["b-a"]["deadline_minute"] = 10
    ans_dr = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.DEADLINE_RISK, at=T0),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    hw = next(r for r in ans_dr.reasons if r.code == "SINGLE_VEHICLE_HARDWARE_BOUND_EXCEEDED")
    hw_paths = [ref.split("#", 1)[1] for ref in hw.evidence_refs]
    assert "/planned/observed/vehicles/b-a/remaining_kwh" in hw_paths
    assert "/planned/observed/vehicles/b-a/deadline_minute" in hw_paths
    assert "/planned/observed/vehicles/b-a/vehicle_max_output_kw" in hw_paths
    assert "/planned/physical_limits/charging_efficiency" in hw_paths
    assert any("port_output_kw" in p or "port_limit_kw" in p for p in hw_paths)


def test_g2_f06_missing_efficiencies_report_missing_evidence_instead_of_silent_defaults():
    trace = _synthetic_trace(
        "t-no-eff",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 30.0}), (1, {"b-a": 30.0})],
    )
    trace["planned"]["physical_limits"]["conversion_efficiency"] = None
    trace["planned"]["physical_limits"]["charging_efficiency"] = None
    trace["planned"]["observed"]["vehicles"]["b-a"]["remaining_kwh"] = 50.0
    trace["planned"]["observed"]["vehicles"]["b-a"]["deadline_minute"] = 10

    ans_p = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id="b-a",
            topic=WhyTopic.POWER,
            window=TimeWindow(start=T0, end=T0 + timedelta(minutes=1)),
        ),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert ans_p.status == WhyStatus.PARTIAL
    assert "missing_conversion_efficiency_evidence" in ans_p.missing_evidence
    assert not any(f.name == "energy.measured_grid_input_kwh" for f in ans_p.facts)

    ans_d = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=WhyTopic.DEADLINE_RISK, at=T0),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[trace],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert ans_d.status == WhyStatus.PARTIAL
    assert "missing_charging_efficiency_evidence" in ans_d.missing_evidence
    assert "SINGLE_VEHICLE_HARDWARE_BOUND_EXCEEDED" not in {r.code for r in ans_d.reasons}


def test_g2_f07_adversarial_evidence_ref_mismatches_rejected():
    trace = _synthetic_trace(
        "t-adv",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=2,
        booking_kw_samples=[(0, {"b-a": 20.0, "b-b": 40.0})],
    )
    op = _operator()

    bad_ref_id = EvidenceRef(
        ref_id=f"t-adv:{TRACE_SCHEMA}#/policy/version",
        correlation_id="t-adv",
        trace_schema=TRACE_SCHEMA,
        source_path="/policy/id",
        subject="station",
        decided_at=T0,
        policy_id="M3a",
        policy_version="1",
    )
    assert resolve_evidence_ref(bad_ref_id, trace, op)[0] is False

    bad_subject = EvidenceRef(
        ref_id=f"t-adv:{TRACE_SCHEMA}#/power/approved/by_booking_kw/b-b",
        correlation_id="t-adv",
        trace_schema=TRACE_SCHEMA,
        source_path="/power/approved/by_booking_kw/b-b",
        subject="b-a",
        decided_at=T0,
        policy_id="M3a",
        policy_version="1",
    )
    assert resolve_evidence_ref(bad_subject, trace, op)[0] is False

    bad_interval = EvidenceRef(
        ref_id=f"t-adv:{TRACE_SCHEMA}#/power/actual_output/samples/0/by_booking_kw/b-a",
        correlation_id="t-adv",
        trace_schema=TRACE_SCHEMA,
        source_path="/power/actual_output/samples/0/by_booking_kw/b-a",
        subject="b-a",
        decided_at=T0,
        policy_id="M3a",
        policy_version="1",
        interval_start=T0 + timedelta(minutes=10),
        interval_end=T0 + timedelta(minutes=12),
    )
    assert resolve_evidence_ref(bad_interval, trace, op)[0] is False

    bad_policy = EvidenceRef(
        ref_id=f"t-adv:{TRACE_SCHEMA}#/policy/id",
        correlation_id="t-adv",
        trace_schema=TRACE_SCHEMA,
        source_path="/policy/id",
        subject="station",
        decided_at=T0,
        policy_id="B0",
        policy_version="1",
    )
    assert resolve_evidence_ref(bad_policy, trace, op)[0] is False

    b_b = _make_dummy_booking("b-b", "res-b")
    ref_b = EvidenceRef(
        ref_id=f"t-adv:{TRACE_SCHEMA}#/power/approved/by_booking_kw/b-b",
        correlation_id="t-adv",
        trace_schema=TRACE_SCHEMA,
        source_path="/power/approved/by_booking_kw/b-b",
        subject="b-b",
        decided_at=T0,
        policy_id="M3a",
        policy_version="1",
    )
    assert resolve_evidence_ref(ref_b, trace, _resident("res-a"), booking=b_b)[0] is False

    b_a = _make_dummy_booking("b-a", "res-a")
    for container_path in ("/applied/coverage", "/planned/physical_limits", "/planned/observed/zone_summary/DC"):
        cref = EvidenceRef(
            ref_id=f"t-adv:{TRACE_SCHEMA}#{container_path}",
            correlation_id="t-adv",
            trace_schema=TRACE_SCHEMA,
            source_path=container_path,
            subject="station",
            decided_at=T0,
            policy_id="M3a",
            policy_version="1",
        )
        assert resolve_evidence_ref(cref, trace, _resident("res-a"), booking=b_a)[0] is False

    resolved = resolve_traces_from_records([trace], at=T0).traces[0]
    auth_a = AuthorizedSubject(actor=_resident("res-a"), station_id=STATION_ID, own_booking_id="b-a")
    leaked_ans = WhyAnswer(
        status=WhyStatus.OK,
        topic="power",
        subject_scope=WhySubjectScope.OWN_BOOKING,
        subject_id="b-a",
        query_at=T0,
        reasons=[
            WhyReason(
                code="TEST_LEAK",
                category=EvidenceCategory.OBSERVED,
                subject="b-a",
                correlation_id="t-adv",
                policy_id="M3a",
                policy_version="1",
                decided_at=T0,
                template_key="test.leak",
                params={"other": "b-b"},
                summary="Blocked by b-b",
            )
        ],
    )
    with pytest.raises(PermissionError):
        verify_privacy_projection(leaked_ans, _resident("res-a"), [resolved], authorized_subject=auth_a)


@pytest.mark.parametrize("topic", [WhyTopic.POWER, WhyTopic.INCIDENT, WhyTopic.OVERVIEW])
def test_g2_f05a_future_t12_violation_does_not_leak_into_t5_as_of_or_early_window(topic):
    tr = _trace_with_t12_violation(vehicle_ids=["b-a"])
    bookings = {"b-a": _make_dummy_booking("b-a", "res-a"), "b-b": _make_dummy_booking("b-b", "res-b")}

    ans_b_t5 = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=topic, at=T0 + timedelta(minutes=5)),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    assert not any("VIOLATION" in r.code for r in ans_b_t5.reasons)

    ans_s_t5 = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=topic, at=T0 + timedelta(minutes=5)),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    assert not any("VIOLATION" in r.code for r in ans_s_t5.reasons)

    early_win = TimeWindow(start=T0, end=T0 + timedelta(minutes=10))
    ans_s_early = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=topic, window=early_win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    assert not any("VIOLATION" in r.code for r in ans_s_early.reasons)

    ans_b_t12 = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=topic, at=T0 + timedelta(minutes=12)),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    viol_b = next(r for r in ans_b_t12.reasons if r.code == "POST_APPLY_HARD_VIOLATION")
    assert viol_b.subject == "b-a"
    paths_b = [ref.split("#", 1)[1] for ref in viol_b.evidence_refs]
    assert "/applied/hard_violation_details/0/kind" in paths_b
    assert "/applied/hard_violation_details/0/minute" in paths_b
    assert "/applied/hard_violation_details/0/vehicle_ids/0" in paths_b

    late_win = TimeWindow(start=T0 + timedelta(minutes=10), end=T0 + timedelta(minutes=15))
    ans_s_late = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=topic, window=late_win),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    viol_s = next(r for r in ans_s_late.reasons if r.code == "POST_APPLY_HARD_VIOLATION")
    paths_s = [ref.split("#", 1)[1] for ref in viol_s.evidence_refs]
    assert "/applied/hard_violation_details/0/minute" in paths_s


def test_g2_f05a_evicted_violation_preserves_retrospective_evidence_and_flags_missing_temporal_attribution():
    tr = _synthetic_trace(
        "t-evict-viol",
        T0,
        minute=0,
        planned_minutes=15,
        closed=True,
        closed_after_minutes=15,
        booking_kw_samples=[(14, {"b-a": 20.0})],
        coverage_status="incomplete",
        post_apply="violation",
        hard_violations=["grid limit exceeded"],
    )
    tr["applied"]["coverage"]["dropped_hard_violations"] = 1
    tr["applied"]["hard_violation_details"] = []

    ans = explain_why(
        WhyQuery(subject_scope=WhySubjectScope.STATION, topic=WhyTopic.INCIDENT, at=T0 + timedelta(minutes=5)),
        _operator(),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override={"b-a": _make_dummy_booking("b-a", "res-a")},
    )
    assert ans.status == WhyStatus.PARTIAL
    assert "post_apply_violation_temporal_attribution_missing" in ans.missing_evidence
    assert "POST_APPLY_HARD_VIOLATION" in {r.code for r in ans.reasons}
    assert not any(f.name == "incident.hard_violation_minute" for f in ans.facts)


def test_g2_f05b_prior_safety_hold_on_vehicle_a_never_attributes_vehicle_b_violation_to_a():
    tr = _trace_with_t12_violation(vehicle_ids=["b-b"], held_booking_ids=["b-a"])
    bookings = {"b-a": _make_dummy_booking("b-a", "res-a"), "b-b": _make_dummy_booking("b-b", "res-b")}

    for topic in (WhyTopic.POWER, WhyTopic.INCIDENT, WhyTopic.OVERVIEW):
        ans_a = explain_why(
            WhyQuery(
                subject_scope=WhySubjectScope.BOOKING, booking_id="b-a", topic=topic, at=T0 + timedelta(minutes=12)
            ),
            _operator(),
            station_id=STATION_ID,
            raw_traces=[tr],
            bookings_override=bookings,
        )
        assert not any(r.code == "POST_APPLY_HARD_VIOLATION" and r.subject == "b-a" for r in ans_a.reasons)
        assert any(r.code == "STATION_POST_APPLY_HARD_VIOLATION" and r.subject == "station" for r in ans_a.reasons)
        if topic in (WhyTopic.INCIDENT, WhyTopic.OVERVIEW):
            assert any(r.code == "BOOKING_UNDER_SAFETY_HOLD" and r.subject == "b-a" for r in ans_a.reasons)


def test_g2_f05b_resident_multi_vehicle_violation_falls_back_to_station_level_without_leaking():
    tr = _trace_with_t12_violation(vehicle_ids=["b-a", "b-b"])
    bookings = {"b-a": _make_dummy_booking("b-a", "res-a"), "b-b": _make_dummy_booking("b-b", "res-b")}

    ans_res = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.OWN_BOOKING,
            booking_id="b-a",
            topic=WhyTopic.INCIDENT,
            at=T0 + timedelta(minutes=12),
        ),
        _resident("res-a"),
        station_id=STATION_ID,
        raw_traces=[tr],
        bookings_override=bookings,
    )
    assert any(r.code == "STATION_POST_APPLY_HARD_VIOLATION" and r.subject == "station" for r in ans_res.reasons)
    assert "b-b" not in ans_res.model_dump_json()

    tr_own = _trace_with_t12_violation(vehicle_ids=["b-a"])
    ans_own = explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.OWN_BOOKING,
            booking_id="b-a",
            topic=WhyTopic.INCIDENT,
            at=T0 + timedelta(minutes=12),
        ),
        _resident("res-a"),
        station_id=STATION_ID,
        raw_traces=[tr_own],
        bookings_override=bookings,
    )
    viol_own = next(r for r in ans_own.reasons if r.code == "POST_APPLY_HARD_VIOLATION")
    assert viol_own.subject == "b-a"
    paths = [ref.split("#", 1)[1] for ref in viol_own.evidence_refs]
    assert "/applied/hard_violation_details/0/vehicle_ids/0" in paths
    assert "b-b" not in ans_own.model_dump_json()
