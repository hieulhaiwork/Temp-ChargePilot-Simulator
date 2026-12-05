# PROVENANCE: ported verbatim from src/optimizer/realtime_v3.py @ f6c109d (sha256 53879497ad5bb7dda184650db5a55f1032bc996698f0d9151878848c36e71668); PR-O4, see tests/test_optimizer/test_o2_port_provenance.py
"""Experimental Real-time Optimizer v3 policies (realtime-v3 PUBLIC_CONTRACT §2).

Registered on demand only — never at import — like OV2, so the default registry (B0 / M2b / M3a / M3b) and the
system default policy stay unchanged. Every id is new; OV2 ids are not touched. Each policy changes ONE capability
against its reference (ablation), except RT3-C1 (combined).
"""

from src.optimizer import registry
from src.optimizer.registry import PolicySpec

VERSION = "0.1"

# (id, dispatch_dc, optimizer_ac, optimizer_dc, coordinator, description, dispatch_ac)
RT3_POLICIES: tuple[PolicySpec, ...] = (
    # Implementation-only speed-up of OV2-ACLA (same decisions).
    PolicySpec(
        "RT3-FAST",
        VERSION,
        "llf",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "OV2-ACLA, look-ahead O(W)",
        "ac_lookahead_fast",
    ),
    # Adaptive / anytime search.
    PolicySpec(
        "RT3-ADPT",
        VERSION,
        "llf",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "Look-ahead adaptive",
        "ac_lookahead_adaptive",
    ),
    # Power-aware charging-time estimate (exact search).
    PolicySpec(
        "RT3-PWR",
        VERSION,
        "llf",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "Look-ahead power-aware",
        "ac_lookahead_power",
    ),
    PolicySpec(
        "RT3-PWRA",
        VERSION,
        "llf",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "Look-ahead power-aware adaptive",
        "ac_lookahead_power_adaptive",
    ),
    # Improved LP (AC LP v2 + deadline-aware DC LP) behind the OV2-ACLA dispatch.
    PolicySpec(
        "RT3-LP2",
        VERSION,
        "llf",
        "ac_rolling_lp_v2",
        "rolling_lp_rt",
        "fixed_share",
        "OV2-ACLA + LP v2",
        "ac_lookahead_fast",
    ),
    # Coordinator reclaim behind OV2-ACLA.
    PolicySpec(
        "RT3-RCL",
        VERSION,
        "llf",
        "ac_rolling_lp",
        "rolling_lp",
        "reclaim_share",
        "OV2-ACLA + reclaim",
        "ac_lookahead_fast",
    ),
    # DC cabinet-aware matching behind OV2-ACLA.
    PolicySpec(
        "RT3-DCM",
        VERSION,
        "dc_cabinet_match",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "OV2-ACLA + DC cabinet match",
        "ac_lookahead_fast",
    ),
    # LP v2 alone behind M3a (FIFO AC): isolates the LP effect from the look-ahead.
    PolicySpec("RT3-M3LP2", VERSION, "llf", "ac_rolling_lp_v2", "rolling_lp_rt", "fixed_share", "M3a + LP v2"),
)


def combined_spec(dispatch_ac: str, dispatch_dc: str, coordinator: str) -> PolicySpec:
    return PolicySpec(
        "RT3-C1",
        VERSION,
        dispatch_dc,
        "ac_rolling_lp_v2",
        "rolling_lp_rt",
        coordinator,
        "RT3 combined candidate",
        dispatch_ac,
    )


# Combined candidate C1: declared before the ablation (power-aware adaptive look-ahead + LP v2 + reclaim).
RT3_C1 = combined_spec("ac_lookahead_power_adaptive", "llf", "reclaim_share")
# Combined candidate C2: chosen from the E1 ablation evidence (FINAL_REPORT.md Q13/Q14) — the power-aware adaptive
# dispatch lowered served vehicles / delivered energy next to reclaim, so C2 keeps the OV2 look-ahead decisions.
RT3_C2 = PolicySpec(
    "RT3-C2",
    VERSION,
    "llf",
    "ac_rolling_lp_v2",
    "rolling_lp_rt",
    "reclaim_share",
    "RT3 combined candidate (evidence-selected)",
    "ac_lookahead_fast",
)


def register_realtime_v3_policies(extra: tuple[PolicySpec, ...] = ()) -> list[str]:
    """Idempotent: registers missing RT3 policies, never overwrites an existing id. Returns the RT3 ids available."""
    ids = []
    for spec in (*RT3_POLICIES, RT3_C1, RT3_C2, *extra):
        if spec.id not in registry.POLICIES:
            registry.register_policy(spec)
            registry.DEADLINE_POLICIES.add(spec.id)
        ids.append(spec.id)
    return ids


def unregister_realtime_v3_policies(extra: tuple[str, ...] = ()) -> None:
    for policy_id in (*(spec.id for spec in RT3_POLICIES), RT3_C1.id, RT3_C2.id, *extra):
        registry.unregister_policy(policy_id)
