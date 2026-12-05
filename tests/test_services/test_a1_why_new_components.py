"""PR-A1 — AI-4 WHY explains the components of the R&D live policies (M3a-RCL, RT3-C2) from recorded evidence only:
reclaim_share keeps the Fixed Share reason codes (inherited) and explains the share it moves; AC LP v2 (same two
lexicographic objectives as v1) gets the TOU explanation and its own stage-1-only reason. Never an unknown-code guess for
codes the components really emit."""

import copy
from datetime import timedelta

import pytest

pytest.importorskip("ev2gym")

from src.models.copilot import WhyQuery, WhyStatus, WhySubjectScope, WhyTopic  # noqa: E402
from src.models.events import EventType, StationEvent  # noqa: E402
from src.optimizer import registry  # noqa: E402
from src.services import control_loop, decision_trace  # noqa: E402
from src.services.copilot import explain_why  # noqa: E402
from tests.test_services.test_why_engine import T0, _make_booking, _operator, _sim_station  # noqa: E402


@pytest.fixture
def rnd_policies():
    from src.optimizer.operational_v2 import register_operational_v2_policies, unregister_operational_v2_policies
    from src.optimizer.realtime_v3 import register_realtime_v3_policies, unregister_realtime_v3_policies
    from src.optimizer.showcase_rnd_policies import register_showcase_rnd_policies, unregister_showcase_rnd_policies

    before = set(registry.POLICIES)
    register_operational_v2_policies()
    register_realtime_v3_policies()
    register_showcase_rnd_policies()
    yield
    if "M3a-RCL" not in before:
        unregister_showcase_rnd_policies()
    if "RT3-C2" not in before:
        unregister_realtime_v3_policies()
    if "OV2-ACLA" not in before:
        unregister_operational_v2_policies()


async def _closed_trace(policy, bookings):
    rt = await _sim_station(policy, bookings)
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=T0), rt)
    rt.simulator.step(2)
    return rt, decision_trace.close_open(rt)


def _why(rt, trace, booking, topic=WhyTopic.POLICY):
    return explain_why(
        WhyQuery(
            subject_scope=WhySubjectScope.BOOKING,
            booking_id=booking.booking_id,
            topic=topic,
            at=T0 + timedelta(minutes=1),
        ),
        _operator(),
        station_id=rt.config.station_id,
        raw_traces=[trace],
        bookings_override={booking.booking_id: booking},
    )


async def test_reclaim_share_codes_are_explained_not_unknown(rnd_policies):
    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt, trace = await _closed_trace("M3a-RCL", [b_ac])
    assert trace["planned"]["coordinator"]["policy"] == "reclaim_share"
    ans = _why(rt, trace, b_ac)
    codes = {r.code for r in ans.reasons}
    assert ans.status == WhyStatus.OK
    assert "COORDINATOR_FIXED_SHARE" in codes and "UNKNOWN_POLICY_REASON_CODE" not in codes
    inherited = next(r for r in ans.reasons if r.code == "COORDINATOR_FIXED_SHARE")
    assert "reclaim_share" in inherited.summary and "kế thừa" in inherited.summary


async def test_reclaim_moved_share_is_explained_from_its_diagnostics_only(rnd_policies):
    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt, trace = await _closed_trace("M3a-RCL", [b_ac])
    recorded = trace["planned"]["coordinator"]["diagnostics"].get("reclaim", {}).get("moved_kw", {}).get("AC", 0)
    claimed = "COORDINATOR_RECLAIM_MOVED" in {r.code for r in _why(rt, trace, b_ac).reasons}
    assert claimed == (recorded > 0)  # explained exactly when the coordinator recorded a move for this zone
    mutated = copy.deepcopy(trace)
    mutated["planned"]["coordinator"]["diagnostics"]["reclaim"] = {
        "moved_kw": {"AC": 4.5},
        "fixed_share_kw": {"AC": 20.0},
        "demand_bound_kw": {"AC": 24.5},
    }
    ans = _why(rt, mutated, b_ac)
    moved = next(r for r in ans.reasons if r.code == "COORDINATOR_RECLAIM_MOVED")
    assert moved.params["moved_kw"] == 4.5 and moved.params["fixed_share_kw"] == 20.0
    assert "4.50 kW" in moved.summary
    assert moved.fact_refs and moved.evidence_refs  # grounded in recorded facts


async def test_rt3_c2_ac_lp_v2_tou_and_stage1_only(rnd_policies):
    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt, trace = await _closed_trace("RT3-C2", [b_ac])
    assert trace["planned"]["optimizers"]["AC"]["policy"] == "ac_rolling_lp_v2"
    assert trace["planned"]["coordinator"]["policy"] == "reclaim_share"
    codes = {r.code for r in _why(rt, trace, b_ac).reasons}
    assert "AC_LP_TOU_OPTIMIZED" in codes and "UNKNOWN_POLICY_REASON_CODE" not in codes

    mutated = copy.deepcopy(trace)
    opt = mutated["planned"]["optimizers"]["AC"]
    opt.update(solver_status="stage1_only", fallback_reason=None, stage_status={"sla": "optimal", "tou": "time_limit"})
    ans = _why(rt, mutated, b_ac)
    codes = {r.code for r in ans.reasons}
    assert "AC_LP_STAGE1_ONLY" in codes and "AC_LP_TOU_OPTIMIZED" not in codes
    assert "OPTIMIZER_FALLBACK_TO_EQUAL_SHARE" not in codes  # v2 keeps the stage-1 plan, not Equal Share
    stage1 = next(r for r in ans.reasons if r.code == "AC_LP_STAGE1_ONLY")
    assert stage1.params["tou_status"] == "time_limit"


async def test_frozen_m3a_explanations_unchanged():
    from src.models.charging import StrategyName

    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt, trace = await _closed_trace(StrategyName.SIM_M3A, [b_ac])
    ans = _why(rt, trace, b_ac)
    tou = next(r for r in ans.reasons if r.code == "AC_LP_TOU_OPTIMIZED")
    assert (
        tou.summary
        == "Bộ tối ưu AC (ac_rolling_lp) giải tối ưu bậc hai theo biểu giá TOU sau khi tối thiểu hóa thiếu điện."
    )
    fixed = next(r for r in ans.reasons if r.code == "COORDINATOR_FIXED_SHARE")
    assert fixed.summary.startswith("Bộ điều phối fixed_share")


async def test_reclaim_move_on_a_real_mixed_trace(rnd_policies):
    """QA-A1-06: a real M3a-RCL trace where reclaim moves share (mixed AC + DC demand) is explained from the record."""
    bookings = [
        _make_booking("ac-1", zone="AC", kwh=15, hours=3.0),
        _make_booking("ac-2", zone="AC", kwh=20, hours=2.0),
        _make_booking("dc-1", zone="DC", kwh=35, hours=1.5),
        _make_booking("dc-2", zone="DC", kwh=40, hours=1.0),
        _make_booking("dc-3", zone="DC", kwh=40, hours=1.0),
    ]
    rt, trace = await _closed_trace("M3a-RCL", bookings)
    moved = trace["planned"]["coordinator"]["diagnostics"].get("reclaim", {}).get("moved_kw", {})
    zone = next((z for z, kw in moved.items() if kw > 0), None)
    assert zone is not None  # this mixed demand makes reclaim move share (QA reproduction: DC)
    booking = next(b for b in bookings if b.request.zone == zone)
    reason = next(r for r in _why(rt, trace, booking).reasons if r.code == "COORDINATOR_RECLAIM_MOVED")
    assert reason.params["moved_kw"] == pytest.approx(moved[zone])
    fixed = next(r for r in _why(rt, trace, booking).reasons if r.code == "COORDINATOR_FIXED_SHARE")
    assert (
        fixed.params["budget_kw"] == trace["planned"]["coordinator"]["diagnostics"]["reclaim"]["fixed_share_kw"][zone]
    )


async def test_deadline_fallback_decision_is_explained_as_fallback(rnd_policies, monkeypatch):
    """QA-A1-01: a Fallback E plan is labelled with the components that produced it and explained as a fallback."""
    import time

    from src.services import hybrid_planner

    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt = await _sim_station("RT3-C2", [b_ac])
    rt.scheduler.deadline_s = 0.5
    real = hybrid_planner.SimulatorScheduler.decide

    def slow(self, station, ctx):
        time.sleep(0.47)  # tier 1 returns with < DECISION_APPLY_MARGIN_S left ⇒ Fallback E
        return real(self, station, ctx)

    monkeypatch.setattr(hybrid_planner.SimulatorScheduler, "decide", slow)
    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=T0), rt)
    rt.simulator.step(2)
    trace = decision_trace.close_open(rt)
    fallback = trace["deadline_fallback"]
    assert fallback["kind"] in ("b0_incumbent", "b0_rebuilt", "held_optimized")
    coordinator = trace["planned"]["coordinator"]["policy"]
    if fallback["kind"] == "held_optimized":
        assert coordinator.startswith("fallback_e_held_optimized:")
    else:
        assert coordinator == "fixed_share" and trace["planned"]["optimizers"]["AC"]["policy"] == "equal_share"
    for answer in (_why(rt, trace, b_ac),):
        codes = {r.code for r in answer.reasons}
        assert "DEADLINE_FALLBACK_E" in codes
        fb = next(r for r in answer.reasons if r.code == "DEADLINE_FALLBACK_E")
        assert fb.params["stage"] == "before_approve" and "quá sát hạn" in fb.summary  # cause per recorded stage
        if fallback["kind"] == "held_optimized":  # QA-A1-11: assignments of a held plan come from B0 dispatch
            assert not trace["planned"]["dispatch"]["AC"]["policy"].startswith("fallback_e_")
        assert not any("reclaim_share" in (r.summary or "") for r in answer.reasons)  # not a reclaim decision
        assert "AC_LP_TOU_OPTIMIZED" not in codes  # the live LP did not produce this plan


async def test_normal_rt3_trace_has_no_fallback_block(rnd_policies):
    b_ac = _make_booking("ac-1", zone="AC", kwh=15, hours=3.0)
    rt, trace = await _closed_trace("RT3-C2", [b_ac])
    assert "deadline_fallback" not in trace
    assert "DEADLINE_FALLBACK_E" not in {r.code for r in _why(rt, trace, b_ac).reasons}
