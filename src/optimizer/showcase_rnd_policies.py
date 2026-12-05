"""PR-L1: Showcase R&D policy compositions that the source packs do not register (roadmap PR-O4 item "M3a+reclaim",
QA-O4-02). Composition of components ALREADY registered and evaluated — no new algorithm.

M3a-RCL = M3a (LLF + AC rolling LP + DC rolling LP) with the reclaim-share coordinator (A5) instead of Fixed Share.
Measured in AB-1 as probe AB-M3a-RCL (pr/AB-1/AB1_REPORT.md: on_time CI > 0 in S1–S4, guardrails OK, max decision 313 ms;
eligible pending holdout H). Not a decision-deadline policy (same as measured): never added to DEADLINE_POLICIES.

Opt-in only: registered by `services.runtime.enable_policy_packs` together with the `operational_v2` pack (every pack
enables it); `Settings` refuses POLICY_PACKS / LIVE_POLICY_ID in production. Rollback = unset POLICY_PACKS.
"""

from src.optimizer import registry

VERSION = "rnd-1"
M3A_RCL = registry.PolicySpec(
    "M3a-RCL",
    VERSION,
    "llf",
    "ac_rolling_lp",
    "rolling_lp",
    "reclaim_share",
    "M3a + reclaim share (A5) — R&D, AB-1 eligible pending holdout",
    "fifo",
)


def register_showcase_rnd_policies() -> list[str]:
    """Idempotent: registers missing policies, never overwrites an existing id."""
    if M3A_RCL.id not in registry.POLICIES:
        registry.register_policy(M3A_RCL)
    return [M3A_RCL.id]


def unregister_showcase_rnd_policies() -> None:
    registry.unregister_policy(M3A_RCL.id)
