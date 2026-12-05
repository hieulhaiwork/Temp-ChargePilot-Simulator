"""Product Polish — Battle catalog allowlist + display names (presentation only).

Targeted tests (risk-based): the allowlist only filters the Operator catalog; ids, the registry, the full policy list used
by AI-4 / traces, and the Battle endpoint are unchanged; the Live policy is always offered.
"""

from src.config import get_settings
from src.models.control import Role
from src.optimizer import registry
from src.services import simulation_service
from src.services.policy_display import DISPLAY_NAMES, battle_catalog, display_name, parse_allowlist

ALLOW = "B0,M3a,RT3-C2,LAB2-BBF"


def test_setting_defaults_to_empty_and_reads_the_environment(monkeypatch):
    from src.config import Settings

    assert Settings().battle_policy_ids == ""  # default: catalog unchanged
    monkeypatch.setenv("BATTLE_POLICY_IDS", ALLOW)
    assert Settings().battle_policy_ids == ALLOW


def test_parse_allowlist_trims_and_drops_empty_items():
    assert parse_allowlist("") == []
    assert parse_allowlist(" B0 , M3a,,RT3-C2 ") == ["B0", "M3a", "RT3-C2"]


def test_display_name_mapping_keeps_ids_and_falls_back_to_the_id():
    assert display_name("B0") == "FCFS + Equal Share"
    assert display_name("M3a") == "FIFO/LLF + Rolling LP"
    assert display_name("RT3-C2") == "Lookahead/LLF + LP V2"
    assert display_name("LAB2-BBF") == "BBF/LLF + Taper-aware LP"
    assert display_name("RT3-FAST") == "RT3-FAST"  # research variant without a label: the id itself
    assert len(set(DISPLAY_NAMES.values())) == len(DISPLAY_NAMES)  # no two policies share a label


def test_empty_allowlist_offers_every_registered_policy_unchanged():
    full = simulation_service.list_policies("M3a")
    offered = battle_catalog(full, [])
    assert [p.policy_id for p in offered] == [p.policy_id for p in full] == list(registry.POLICIES)
    for before, after in zip(full, offered, strict=True):
        assert after.model_dump(exclude={"display_name"}) == before.model_dump(exclude={"display_name"})
        assert after.display_name == display_name(before.policy_id)


def test_allowlist_filters_in_order_ignores_unknown_ids_and_always_offers_live():
    full = simulation_service.list_policies("M3b")  # Live = M3b, not in the allowlist
    offered = battle_catalog(full, ["M3a", "zz-unknown", "B0"])
    assert [p.policy_id for p in offered] == ["M3a", "B0", "M3b"]
    assert [p.primary for p in offered] == [False, False, True]
    # the full list (AI-4 / trace lookups) is not affected by the catalog filter
    assert [p.policy_id for p in simulation_service.list_policies("M3b")] == list(registry.POLICIES)
    assert all(p.display_name is None for p in simulation_service.list_policies("M3b"))


async def test_policies_endpoint_applies_the_allowlist_with_display_names(client, as_role, monkeypatch):
    monkeypatch.setattr(get_settings(), "battle_policy_ids", "B0,M3b")
    as_role(Role.OPERATOR)
    rows = (await client.get("/api/v1/simulation/policies")).json()
    assert [r["policy_id"] for r in rows] == ["B0", "M3b", "M3a"]  # M3a = Live (test default), always offered
    assert {r["policy_id"]: r["display_name"] for r in rows} == {
        "B0": DISPLAY_NAMES["B0"],
        "M3b": "M3b",
        "M3a": DISPLAY_NAMES["M3a"],
    }
    assert [r["policy_id"] for r in rows if r["primary"]] == ["M3a"]


async def test_battle_endpoint_still_accepts_ids_outside_the_catalog(client, as_role, monkeypatch):
    """The allowlist is presentation only: the Battle contract (policy_id in, provenance out) is unchanged."""
    monkeypatch.setattr(get_settings(), "battle_policy_ids", "B0,M3a")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    as_role(Role.OPERATOR)
    body = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3b"}
    response = await client.post("/api/v1/demo/battle", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["right"]["provenance"]["policyId"] == "M3b"


def test_components_come_from_the_registry_for_every_offered_policy(monkeypatch):
    """The component panel shows registry values only (no inferred algorithm names)."""
    from src.optimizer.bbf import unregister_bbf_policies
    from src.optimizer.operational_v2 import unregister_operational_v2_policies
    from src.optimizer.realtime_v3 import unregister_realtime_v3_policies
    from src.optimizer.showcase_rnd_policies import unregister_showcase_rnd_policies
    from src.services import runtime

    before = set(registry.POLICIES)
    monkeypatch.setenv("POLICY_PACKS", "bbf")
    get_settings.cache_clear()
    try:
        runtime.enable_policy_packs()
        rows = {p.policy_id: p for p in simulation_service.list_policies("M3a")}
        for pid in ("B0", "M3a", "RT3-C2", "LAB2-BBF"):
            spec = registry.policy_spec(pid)
            row = rows[pid]
            got = (row.dispatch_ac, row.dispatch_dc, row.optimizer_ac, row.optimizer_dc, row.coordinator)
            assert got == (spec.dispatch_ac, spec.dispatch_dc, spec.optimizer_ac, spec.optimizer_dc, spec.coordinator)
        assert (rows["RT3-C2"].dispatch_ac, rows["RT3-C2"].coordinator) == ("ac_lookahead_fast", "reclaim_share")
    finally:
        if "M3a-RCL" not in before:
            unregister_showcase_rnd_policies()
        if "LAB2-BBF" not in before:
            unregister_bbf_policies()
        if "RT3-C2" not in before:
            unregister_realtime_v3_policies()
        if "OV2-ACLA" not in before:
            unregister_operational_v2_policies()
        get_settings.cache_clear()
    assert set(registry.POLICIES) == before


def test_web_name_table_is_identical_to_the_backend_table():
    """Views without the catalog (Live bar, 3D overlay, toasts) use frontend POLICY_DISPLAY_NAMES: same table."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "frontend/src/lib/policies.ts").read_text(encoding="utf-8")
    block = source[source.index("POLICY_DISPLAY_NAMES") :]
    block = block[block.index("{") + 1 : block.index("};")]
    web = dict(re.findall(r'"([^"]+)":\s*"([^"]+)"', block))
    assert web == DISPLAY_NAMES
