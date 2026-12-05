"""PR-O4 — opt-in R&D policy packs (OV2 / RT3 / LAB2-BBF), ported from f6c109d (tests/test_policy_packs.py and the
pack part of tests/test_optimizer/test_bbf.py). Default registry unchanged; packs refused in production; each pack
policy runs in Battle behind the Guard. LIVE_POLICY_ID (Live R&D) belongs to PR-L1 and is not part of this PR."""

import pytest

from src.config import Settings, get_settings
from src.optimizer import registry
from src.services import runtime

FROZEN = {
    "B0": ("fcfs", "equal_share", "equal_share", "fixed_share"),
    "M2b": ("llf", "equal_share", "rolling_lp", "fixed_share"),
    "M3a": ("llf", "ac_rolling_lp", "rolling_lp", "fixed_share"),
    "M3b": ("llf", "ac_rolling_lp", "rolling_lp", "dynamic_slack"),
}


@pytest.fixture
def packs(monkeypatch):
    before = set(registry.POLICIES)

    def enable(value: str):
        monkeypatch.setenv("POLICY_PACKS", value)
        get_settings.cache_clear()
        return runtime.enable_policy_packs()

    yield enable
    from src.optimizer.bbf import unregister_bbf_policies
    from src.optimizer.operational_v2 import unregister_operational_v2_policies
    from src.optimizer.realtime_v3 import unregister_realtime_v3_policies
    from src.optimizer.showcase_rnd_policies import unregister_showcase_rnd_policies

    if "M3a-RCL" not in before:  # PR-L1: registered together with operational_v2
        unregister_showcase_rnd_policies()
    if "LAB2-BBF" not in before:
        unregister_bbf_policies()
    if "RT3-C2" not in before:
        unregister_realtime_v3_policies()
    if "OV2-ACLA" not in before:
        unregister_operational_v2_policies()
    get_settings.cache_clear()
    assert set(registry.POLICIES) == before


def _frozen_untouched():
    assert {pid: registry.POLICIES[pid] for pid in FROZEN} == FROZEN
    assert all(
        registry.policy_spec(pid).version == "1" and registry.policy_spec(pid).dispatch_ac == "fifo" for pid in FROZEN
    )
    assert not set(FROZEN) & registry.DEADLINE_POLICIES


def test_default_settings_keep_the_default_registry(packs):
    assert packs("") == []
    assert "RT3-C2" not in registry.POLICIES and "LAB2-BBF" not in registry.POLICIES
    assert registry.DEADLINE_POLICIES == set() and registry.POLICY_AC_DISPATCH == {}
    _frozen_untouched()


def test_unknown_pack_is_rejected_and_packs_are_refused_in_production():
    with pytest.raises(ValueError):
        Settings(policy_packs="realtime_v9")
    with pytest.raises(ValueError):
        Settings(app_env="production", policy_packs="realtime_v3")
    assert Settings(policy_packs=" bbf , realtime_v3 ").policy_packs == "bbf,realtime_v3"


def test_bbf_pack_registers_all_packs_idempotently_without_touching_frozen_policies(packs):
    ids = packs("bbf")
    assert {"OV2-ACLA", "RT3-C2", "LAB2-BBF"} <= set(ids) <= set(registry.POLICIES)
    assert "RT3-C2" in registry.DEADLINE_POLICIES and "LAB2-BBF" in registry.DEADLINE_POLICIES
    assert "OV2-ACLA" not in registry.DEADLINE_POLICIES
    spec = registry.policy_spec("LAB2-BBF")
    assert spec.version == "lab2-0.2"
    assert spec.components == ("llf", "ac_lp_v2_taperfix2", "rolling_lp_rt", "reclaim_share")
    assert spec.dispatch_ac == "ac_bbf_exact_tail"
    assert registry.DISPATCH["ac_bbf_exact_tail"].parameters == ()
    assert registry.OPTIMIZERS["ac_lp_v2_taperfix2"].version == "lab-0.1"
    assert sorted(packs("bbf")) == sorted(ids)  # idempotent, never overwrites
    _frozen_untouched()


@pytest.mark.parametrize("policy_id", ["OV2-ACLA", "RT3-C2", "LAB2-BBF"])
def test_pack_policy_runs_in_battle_behind_the_guard(packs, policy_id):
    pytest.importorskip("ev2gym")
    from src.services import catalog, simulation_service

    packs("bbf")
    result = simulation_service.run_scenario(catalog.load_scenario("hybrid_evening"), policy_id)
    assert result.kpis.power_limit_violations == 0
    assert result.kpis.delivered_energy_kwh > 0
