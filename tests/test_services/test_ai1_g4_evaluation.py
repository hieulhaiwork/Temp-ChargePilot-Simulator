"""Gate D (G4) automated evaluation & contract verification tests.

Verifies:
1. Pre-frozen independent blind NL holdout integrity (SHA-256, zero overlap with regression dataset,
   offline accuracy >= 90%, live LLM explicitly reported as NOT_RUN when no API key is configured).
2. Paired ablation invariants across B0 / B1 / B1+ / B2 (zero dropped rows, zero hard safety violations,
   zero peer SLA regressions, zero privacy leaks, Original SLA immutability, B1+ > B1 separation,
   B2 == B1+ physical parity, truthful infeasible pruning, exogenous drift T2 fail-closed, 0 false positives).
3. Integrated Flow 1 (power drop -> AI-4 WHY -> AI-1 scan -> G2 approve -> Guard replan -> dual-SLA KPI).
4. Integrated Flow 2 (infeasible NL counter-offer + external FR8 drift before approve -> fail-closed).
5. Live control-loop overhead smoke, chat turn latency smoke, and `auto_trigger_enabled: false` freeze.
"""

from __future__ import annotations

import json

from eval.ai1.run_g4_eval import (
    BLIND_HOLDOUT_PATH,
    FROZEN_BLIND_HOLDOUT_SHA256,
    REGRESSION_DATASET_PATH,
    SCENARIOS,
    benchmark_chat_turn_latency,
    benchmark_live_loop_overhead,
    evaluate_blind_nl_holdout,
    run_ablation_suite,
    run_integrated_demo_1,
    run_integrated_demo_2,
)
from src.config import get_settings
from src.models.charging import StrategyName
from src.services.catalog import load_negotiation_config


def test_g4_config_keeps_auto_trigger_disabled():
    cfg = load_negotiation_config()
    assert cfg.auto_trigger_enabled is False


def test_g4_scenario_registry_covers_policies_and_controls():
    assert len(SCENARIOS) == 12
    ids = [s.scenario_id for s in SCENARIOS]
    seeds = [s.seed for s in SCENARIOS]
    assert len(set(ids)) == 12
    assert len(set(seeds)) == 12

    conflicts = [s for s in SCENARIOS if s.oracle_has_conflict]
    controls = [s for s in SCENARIOS if not s.oracle_has_conflict]
    assert len(conflicts) == 9
    assert len(controls) == 3

    policies = {s.optimizer_policy for s in SCENARIOS}
    assert {StrategyName.SIM_M3A, StrategyName.SIM_B0, StrategyName.SIM_M3B}.issubset(policies)


def test_g4_frozen_blind_nl_holdout_integrity_and_accuracy(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()
    try:
        assert BLIND_HOLDOUT_PATH.is_file()
        assert REGRESSION_DATASET_PATH.is_file()

        blind_rows = [
            json.loads(line) for line in BLIND_HOLDOUT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        reg_rows = [
            json.loads(line)
            for line in REGRESSION_DATASET_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        blind_utterances = {r["utterance"].strip().lower() for r in blind_rows}
        reg_utterances = {r["utterance"].strip().lower() for r in reg_rows}
        assert len(blind_rows) == 40
        assert len(blind_utterances) == 40
        assert blind_utterances.isdisjoint(reg_utterances), (
            "Blind holdout must be strictly disjoint from regression set"
        )

        result = evaluate_blind_nl_holdout(BLIND_HOLDOUT_PATH)
        assert result["matches_frozen_sha256"] is True
        assert result["dataset_sha256"] == FROZEN_BLIND_HOLDOUT_SHA256
        assert result["sample_size"] == 40

        offline = result["offline_deterministic_parser"]
        assert offline["accuracy"] >= 0.90
        assert offline["meets_plan_v3_90pct_target"] is True
        assert offline["passed"] == 40
        assert offline["failed"] == 0

        live = result["live_configured_llm"]
        assert live["status"] == "NOT_RUN"
    finally:
        get_settings.cache_clear()


async def test_g4_paired_ablation_representative_invariants():
    # Representative 5-scenario slice spanning SIM_M3a & SIM_B0, custom counter-offers, infeasible floor,
    # exogenous drift fail-closed, and normal control (20 full real-simulator DB runs).
    selected_ids = {
        "S02_ac_fixed_dl_deep_soc",
        "S05_dc_fault_counter_soc",
        "S07_infeasible_resident_floor",
        "S09_state_drift_before_approve",
        "S10_normal_ac_feasible",
    }
    subset = tuple(s for s in SCENARIOS if s.scenario_id in selected_ids)
    assert len(subset) == 5

    summary = await run_ablation_suite(subset)
    assert summary["scenario_count"] == 5
    assert summary["total_runs"] == 20
    assert summary["dropped_rows"] == 0

    arms = summary["arms"]
    orig_met_b0 = arms["B0"]["cohort_original_sla"]["met"]
    orig_den_b0 = arms["B0"]["cohort_original_sla"]["denominator"]

    for arm_name in ("B0", "B1", "B1+", "B2"):
        arm = arms[arm_name]
        assert arm["hard_safety_violations"] == 0
        assert arm["peer_sla_regressions"] == 0
        assert arm["privacy_leaks"] == 0
        assert arm["all_original_immutable"] is True
        assert arm["total_timeouts"] == 0
        # Original SLA met/denominator must stay identical across all arms (no SLA inflation).
        assert arm["cohort_original_sla"]["met"] == orig_met_b0
        assert arm["cohort_original_sla"]["denominator"] == orig_den_b0

    # Oracle detection precision/recall = 100% on B1, B1+, B2 (TP=4, FP=0, TN=1, FN=0).
    for arm_name in ("B1", "B1+", "B2"):
        oracle = arms[arm_name]["detection_oracle"]
        assert oracle == {"tp": 4, "fp": 0, "tn": 1, "fn": 0, "precision": 1.0, "recall": 1.0, "coverage": 1.0}

    # Causal separation: B0=0, B1=0 (S02 & S05 outside fixed grid), B1+=2 (S02 & S05), B2==B1+=2.
    assert arms["B0"]["conflicts_resolved"] == 0
    assert arms["B1"]["conflicts_resolved"] == 0
    assert arms["B1+"]["conflicts_resolved"] == 2
    assert arms["B2"]["conflicts_resolved"] == 2
    assert arms["B1+"]["cohort_effective_sla"] == arms["B2"]["cohort_effective_sla"]
    assert arms["B1+"]["total_delivered_kwh"] == arms["B2"]["total_delivered_kwh"]
    assert arms["B1+"]["total_cost_vnd"] == arms["B2"]["total_cost_vnd"]

    # Check exact per-case failure/control behaviors.
    by_key = {(r["scenario_id"], r["arm"]): r for r in summary["per_case_trace"]}
    assert by_key[("S07_infeasible_resident_floor", "B2")]["lifecycle_outcome"] == "infeasible"
    assert by_key[("S09_state_drift_before_approve", "B2")]["lifecycle_outcome"] == "failed_closed:proposal_expired"
    assert by_key[("S09_state_drift_before_approve", "B2")]["applied"] is False
    assert by_key[("S10_normal_ac_feasible", "B2")]["lifecycle_outcome"] == "no_conflict"


async def test_g4_integrated_demo_1_power_drop_e2e():
    res = await run_integrated_demo_1()
    assert res["demo_id"] == "DEMO_1_POWER_DROP_E2E"
    assert res["why_status"] in {"answered", "partial"}
    assert "PROJECTED_SHORTFALL_UNDER_PERSISTENCE" in res["why_reason_codes"]
    assert res["scan_outcome"] == "confirmed"
    assert res["verified_option_count"] >= 1
    assert res["approval_outcome"] == "applied"
    assert res["applied"] is True
    assert res["pre_apply_kpis"]["subject_effective_status"] == "missed"
    assert res["post_apply_kpis"]["subject_original_status"] == "missed"
    assert res["post_apply_kpis"]["subject_effective_status"] == "met"
    assert res["post_apply_kpis"]["subject_effective_shortfall_kwh"] == 0.0
    assert res["post_apply_kpis"]["hard_safety_violations"] == 0
    assert res["privacy_leaks"] == 0


async def test_g4_integrated_demo_2_infeasible_and_stale_fail_closed():
    res = await run_integrated_demo_2()
    assert res["demo_id"] == "DEMO_2_INFEASIBLE_AND_STALE_FAIL_CLOSED"

    part_a = res["part_a_infeasible"]
    assert part_a["status"] == "infeasible"
    assert part_a["rejection_reason"] == "rejected_by_optimistic_energy_bound"
    assert part_a["applied"] is False
    assert part_a["candidate_rollouts"] == 0

    part_b = res["part_b_verified_then_stale"]
    assert part_b["counter_offer_status"] == "option_verified"
    assert part_b["custom_option_soc_pct"] == 65.0
    assert part_b["applied_before_confirm"] is False
    assert part_b["candidate_rollouts"] == 1
    assert part_b["approve_fail_closed_code"] == "proposal_expired"
    assert part_b["final_booking_effective_soc"] == 64.0
    assert part_b["final_booking_original_soc"] == 80.0
    assert part_b["next_snapshot_ok"] is True
    assert res["privacy_leaks"] == 0


async def test_g4_live_loop_overhead_and_chat_latency_smoke():
    ov = await benchmark_live_loop_overhead(iterations=2)
    assert ov["baseline_control_loop_p50_ms"] is not None
    assert ov["under_concurrent_scan_p50_ms"] is not None
    assert ov["under_concurrent_scan_p95_ms"] < 5000.0

    ch = await benchmark_chat_turn_latency(iterations=1)
    assert ch["chat_inspect_p50_ms"] is not None
    assert ch["chat_counter_offer_p50_ms"] is not None
    assert ch["chat_turn_all_p95_ms"] < 5000.0
