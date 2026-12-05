"""PR-O1 — registry plumbing for a per-policy AC dispatch and the decision-deadline policy set.

Ported from optimizer-operational-v2 (3668231, OV2-CONTRACT 1.0 §2.1) and realtime-v3 (8cf95f7, PUBLIC_CONTRACT §5),
registry + `selection` only. Default off: B0–M3b keep their selection byte-for-byte; no policy enforces a deadline.
"""

import json

import pytest

from src.optimizer import registry
from src.services import hybrid_planner

FROZEN = ("B0", "M2b", "M3a", "M3b")
FROZEN_SELECTION = {
    "B0": {
        "dispatch": {"DC": "fcfs"},
        "optimizers": {"AC": "equal_share", "DC": "equal_share"},
        "coordinator": "fixed_share",
    },
    "M2b": {
        "dispatch": {"DC": "llf"},
        "optimizers": {"AC": "equal_share", "DC": "rolling_lp"},
        "coordinator": "fixed_share",
    },
    "M3a": {
        "dispatch": {"DC": "llf"},
        "optimizers": {"AC": "ac_rolling_lp", "DC": "rolling_lp"},
        "coordinator": "fixed_share",
    },
    "M3b": {
        "dispatch": {"DC": "llf"},
        "optimizers": {"AC": "ac_rolling_lp", "DC": "rolling_lp"},
        "coordinator": "dynamic_slack",
    },
}


@pytest.fixture
def edf_ac_policy():
    spec = registry.register_policy(
        registry.PolicySpec("O1-acedf", "test-1", "llf", "equal_share", "equal_share", "fixed_share", "O1", "edf")
    )
    yield spec
    registry.unregister_policy("O1-acedf")


def test_frozen_policies_select_exactly_as_before():
    for pid in FROZEN:
        assert json.dumps(hybrid_planner.selection(pid), sort_keys=True) == json.dumps(
            FROZEN_SELECTION[pid], sort_keys=True
        )
        assert registry.policy_spec(pid).dispatch_ac == "fifo"
    assert registry.POLICY_AC_DISPATCH == {}
    assert registry.DEADLINE_POLICIES == set()


def test_registered_ac_dispatch_reaches_selection_and_is_removed_with_the_policy(edf_ac_policy):
    assert edf_ac_policy.dispatch_ac == "edf"
    assert hybrid_planner.selection("O1-acedf")["dispatch"] == {"DC": "llf", "AC": "edf"}
    registry.DEADLINE_POLICIES.add("O1-acedf")
    registry.unregister_policy("O1-acedf")
    assert "O1-acedf" not in registry.POLICY_AC_DISPATCH and "O1-acedf" not in registry.DEADLINE_POLICIES
    registry.register_policy(edf_ac_policy)  # fixture teardown unregisters again


def test_unknown_ac_dispatch_is_rejected():
    with pytest.raises(ValueError, match="dispatch_ac"):
        registry.register_policy(
            registry.PolicySpec("O1-bad", "1", "llf", "equal_share", "equal_share", "fixed_share", "", "khong_co")
        )
    assert "O1-bad" not in registry.POLICIES


def test_selection_resolves_in_the_simulator(edf_ac_policy):
    """Through the backend planner (the declared simulator consumer, ADR-019), not the simulator internals."""
    from src.services import catalog
    from src.services.runtime import build_sim_runtime
    from tests.factories import NOW, load_4port_fixture, load_scenario_fixture

    rt = build_sim_runtime(
        load_scenario_fixture("hybrid_evening"), "O1-acedf", load_4port_fixture(), catalog.load_tariff(), NOW
    )
    assert rt.scheduler.algorithms().dispatch["AC"] is registry.DISPATCH["edf"].implementation
    assert rt.scheduler.metadata["dispatch"]["AC"]["name"] == "edf"
