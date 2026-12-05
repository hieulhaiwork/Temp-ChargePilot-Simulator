# PROVENANCE: ported verbatim from src/optimizer/operational_v2.py @ f6c109d (sha256 849c2bc5e9a1688755f93564f52c14dfc2678d310fa4c77f69cb46f6b24c51e8); PR-O4, see tests/test_optimizer/test_o2_port_provenance.py
"""Experimental Operational Optimizer v2 policies (OV2-CONTRACT 1.0 §2.3).

Registered on demand only — never at import — so the default registry (B0 / M2b / M3a / M3b, mirrored by
`hybrid_planner.POLICIES`) and the system default policy stay unchanged.
"""

from src.optimizer import registry
from src.optimizer.registry import PolicySpec

VERSION = "0.1"

OV2_POLICIES: tuple[PolicySpec, ...] = (
    PolicySpec("OV2-ACEDF", VERSION, "llf", "ac_rolling_lp", "rolling_lp", "fixed_share", "M3a + EDF cho AC", "edf"),
    PolicySpec(
        "OV2-ACD", VERSION, "llf", "ac_rolling_lp", "rolling_lp", "fixed_share", "M3a + feasible EDF cho AC", "ac_fedf"
    ),
    PolicySpec(
        "OV2-ACL", VERSION, "llf", "ac_rolling_lp", "rolling_lp", "fixed_share", "M3a + feasible LLF cho AC", "ac_fllf"
    ),
    PolicySpec(
        "OV2-ACLA", VERSION, "llf", "ac_rolling_lp", "rolling_lp", "fixed_share", "M3a + look-ahead AC", "ac_lookahead"
    ),
    PolicySpec(
        "OV2-C1",
        VERSION,
        "dc_elf",
        "ac_rolling_lp",
        "rolling_lp",
        "fixed_share",
        "M3a + look-ahead AC + effective-laxity DC",
        "ac_lookahead",
    ),
    PolicySpec("OV2-DCD", VERSION, "dc_elf", "ac_rolling_lp", "rolling_lp", "fixed_share", "M3a + effective-laxity DC"),
    PolicySpec(
        "OV2-CI", VERSION, "llf", "ac_rolling_lp_ci", "rolling_lp", "fixed_share", "M3a + consent tích hợp AC LP"
    ),
)


def register_operational_v2_policies(extra: tuple[PolicySpec, ...] = ()) -> list[str]:
    """Idempotent: registers missing OV2 policies, never overwrites an existing id. Returns the OV2 ids available."""
    ids = []
    for spec in (*OV2_POLICIES, *extra):
        if spec.id not in registry.POLICIES:
            registry.register_policy(spec)
        ids.append(spec.id)
    return ids


def unregister_operational_v2_policies(extra: tuple[str, ...] = ()) -> None:
    for policy_id in (*(spec.id for spec in OV2_POLICIES), *extra):
        registry.unregister_policy(policy_id)
