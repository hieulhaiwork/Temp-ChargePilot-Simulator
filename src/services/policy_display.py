"""Product Polish (Battle Mode): display names and the Battle catalog allowlist — presentation only.

Internal policy ids, algorithms, the registry, benchmarks and decision traces are unchanged: the API keeps sending and
receiving `policy_id`; `display_name` is a label for people. `list_policies()` stays the full registry (AI-4 / trace
lookups need it); only the Operator Battle catalog endpoint is filtered.
"""

from src.models.simulation import PolicyInfo

# Battle labels for the 4 offered policies (pr/AB-final/LIVE_DECISION.md); any other id falls back to the id itself.
DISPLAY_NAMES: dict[str, str] = {
    # "<vehicle dispatch> + <power allocation>" (PO naming, 2026-12-05); exact components come from the registry
    # (PolicyInfo.dispatch_ac / dispatch_dc / optimizer_ac / optimizer_dc / coordinator).
    "B0": "FCFS + Equal Share",
    "M3a": "FIFO/LLF + Rolling LP",
    "RT3-C2": "Lookahead/LLF + LP V2",
    "LAB2-BBF": "BBF/LLF + Taper-aware LP",
    "M3a-RCL": "FIFO/LLF + Rolling LP + Reclaim",  # Live-eligible alternative (not in the Battle allowlist)
}
# The web keeps the same table (frontend/src/lib/policies.ts POLICY_DISPLAY_NAMES) for views without the catalog
# (Live status bar, 3D overlay); tests/test_api/test_battle_catalog_polish.py checks both are identical.


def display_name(policy_id: str) -> str:
    return DISPLAY_NAMES.get(policy_id, policy_id)


def parse_allowlist(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def battle_catalog(policies: list[PolicyInfo], allowlist: list[str]) -> list[PolicyInfo]:
    """Policies offered in Battle: all when the allowlist is empty, else the allowlisted ones in allowlist order.
    The Live (primary) policy is always offered. Each item carries its display name."""
    by_id = {p.policy_id: p for p in policies}
    if allowlist:
        ids = [pid for pid in allowlist if pid in by_id]
        primary = next((p.policy_id for p in policies if p.primary), None)
        if primary and primary not in ids:
            ids.append(primary)
        chosen = [by_id[pid] for pid in ids]
    else:
        chosen = list(policies)
    return [p.model_copy(update={"display_name": display_name(p.policy_id)}) for p in chosen]
