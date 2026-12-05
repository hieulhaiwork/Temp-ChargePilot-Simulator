"""PR-O2 — ported optimizer algorithms: provenance hash, registration and default-off guarantees.

Each ported file starts with `# PROVENANCE: ported verbatim from <path> @ f6c109d (sha256 <hex>)`; the rest of the file
must hash (LF line endings) to exactly that value, so the port stays byte-identical to its reviewed source.
"""

import hashlib
import re
from pathlib import Path

import pytest

from src.optimizer import registry

ROOT = Path(__file__).resolve().parents[2]
PORTED = (
    "src/models/scheduling/deadline.py",
    "src/optimizer/dispatch/interval_tail.py",
    "src/optimizer/dispatch/bbf.py",
    "src/optimizer/dispatch/feasibility.py",
    "src/optimizer/dispatch/lookahead_rt.py",
    "src/optimizer/dispatch/dc_match.py",
    "src/optimizer/zones/ac_lp_v2.py",
    "src/optimizer/zones/ac_lp_taperfix.py",
    "src/optimizer/zones/ac_lp_consent.py",
    "src/optimizer/zones/rolling_lp_rt.py",
    "src/optimizer/coordination/reclaim.py",
    # PR-O4 policy packs
    "src/optimizer/operational_v2.py",
    "src/optimizer/realtime_v3.py",
    "src/optimizer/bbf.py",
)
HEADER = re.compile(r"^# PROVENANCE: ported verbatim from (\S+) @ f6c109d \(sha256 ([0-9a-f]{64})\);")
NEW_DISPATCH = (
    "ac_fedf",
    "ac_fllf",
    "ac_lookahead",
    "dc_elf",
    "ac_lookahead_fast",
    "ac_lookahead_adaptive",
    "ac_lookahead_power",
    "ac_lookahead_power_adaptive",
    "dc_cabinet_match",
)
NEW_OPTIMIZERS = ("ac_rolling_lp_ci", "ac_rolling_lp_v2", "rolling_lp_rt")
NEW_COORDINATORS = ("reclaim_share",)


@pytest.mark.parametrize("path", PORTED)
def test_port_is_byte_identical_to_its_source(path):
    text = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
    first, _, body = text.partition(b"\n")
    match = HEADER.match(first.decode("utf-8"))
    assert match and match.group(1) == path
    assert hashlib.sha256(body).hexdigest() == match.group(2)


def test_new_components_are_registered_but_used_by_no_policy():
    assert set(NEW_DISPATCH) <= set(registry.DISPATCH)
    assert set(NEW_OPTIMIZERS) <= set(registry.OPTIMIZERS)
    assert set(NEW_COORDINATORS) <= set(registry.COORDINATORS)
    used = {name for components in registry.POLICIES.values() for name in components}
    assert not used & {*NEW_DISPATCH, *NEW_OPTIMIZERS, *NEW_COORDINATORS}
    assert registry.POLICY_AC_DISPATCH == {} and registry.DEADLINE_POLICIES == set()


# (dispatch_dc, optimizer_ac, optimizer_dc, coordinator, dispatch_ac) per new component, everything else = M3a.
M3A = ("llf", "ac_rolling_lp", "rolling_lp", "fixed_share", "fifo")
PROBES = (
    *[("dispatch", "AC", n, (*M3A[:4], n)) for n in NEW_DISPATCH if n.startswith("ac_")],
    *[("dispatch", "DC", n, (n, *M3A[1:])) for n in NEW_DISPATCH if n.startswith("dc_")],
    *[("optimizers", "AC", n, (M3A[0], n, *M3A[2:])) for n in NEW_OPTIMIZERS if n.startswith("ac_")],
    ("optimizers", "DC", "rolling_lp_rt", (*M3A[:2], "rolling_lp_rt", *M3A[3:])),
)


@pytest.mark.parametrize(("component", "zone", "name", "parts"), PROBES)
def test_each_new_component_resolves_through_the_backend_planner(component, zone, name, parts):
    """Through the backend planner (the declared simulator consumer, ADR-019), with a temporary probe policy."""
    from src.services import catalog
    from src.services.runtime import build_sim_runtime
    from tests.factories import NOW, load_4port_fixture, load_scenario_fixture

    dispatch_dc, optimizer_ac, optimizer_dc, coordinator, dispatch_ac = parts
    spec = registry.PolicySpec(
        "O2-probe", "test-1", dispatch_dc, optimizer_ac, optimizer_dc, coordinator, "O2 probe", dispatch_ac
    )
    registry.register_policy(spec)
    try:
        rt = build_sim_runtime(
            load_scenario_fixture("hybrid_evening"), "O2-probe", load_4port_fixture(), catalog.load_tariff(), NOW
        )
        assert getattr(rt.scheduler.algorithms(), component)[zone] is not None
        assert rt.scheduler.metadata[component][zone]["name"] == name
    finally:
        registry.unregister_policy("O2-probe")
