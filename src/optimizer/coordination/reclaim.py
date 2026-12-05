# PROVENANCE: ported verbatim from src/optimizer/coordination/reclaim.py @ f6c109d (sha256 0e5564d99e9e83544dda9c62bd2c6667bd0200f6f0b65156ab82ce92a1c25501); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Fixed Share with unused-budget reclaim (RT3, ALGORITHM_DESIGN.md §6). Shared supply only.

Starts from the Fixed Share budgets (same derating as `fixed_share`). A zone whose connected demand (sum of the
candidates' allowed kW this interval, bounded by its cabinets and zone capacity) is below its share releases the
difference; the other zone may take it up to its own demand bound, and the total never exceeds the site output.
Independent supply: budgets are returned unchanged (no power crosses feeders). Single pass, O(zones + cabinets).
The optimizer is free not to use the extra headroom (it is a cap, not a target).
"""

from collections import defaultdict
from collections.abc import Mapping

from src.models.physical_constraints import TOL
from src.models.scheduling.coordination import ZoneBudgets
from src.models.scheduling.observations import SchedulingObservation

from .fixed_budget import FixedShareCoordinator

VERSION = "0.1"


class ReclaimShareCoordinator(FixedShareCoordinator):
    uses_online_interval = True
    # Autonomous optimization D-12: pure function of (observation, demand) — adds no state to Fixed Share, never writes
    # to self. Declared so admission / quote forks share it (simulator.core.isolation) instead of deep-copying the
    # inherited read-only MappingProxy (`output_kw`), which raised TypeError and broke every quote under RT3-C2 / C1.
    __stateless__ = True

    def __call__(self, observation: SchedulingObservation, demand_kw: Mapping[str, float]) -> ZoneBudgets:
        base = super().__call__(observation, demand_kw)
        limits = observation.limits()
        if not limits.shared_supply:
            return base
        by_cabinet = defaultdict(float)
        for candidate in observation.candidates.values():
            by_cabinet[candidate.cabinet.id] += candidate.allowed_kw
        bound = defaultdict(float)
        for cab in observation.scenario.cabinets:
            bound[cab.zone] += min(by_cabinet[cab.id], limits.cabinet_output_kw[cab.id])
        zones = tuple(base.output_kw)
        bound = {z: min(bound[z], limits.zone_capacity_kw(z)) for z in zones}
        assigned = dict(base.output_kw)
        spare = sum(max(0.0, assigned[z] - bound[z]) for z in zones)
        free_site = max(0.0, limits.site_output_kw - sum(assigned.values()))
        pool = spare + free_site
        wants = {z: max(0.0, bound[z] - assigned[z]) for z in zones}
        total_want = sum(wants.values())
        moved = {}
        if pool > TOL and total_want > TOL:
            factor = min(1.0, pool / total_want)
            for z in zones:
                extra = wants[z] * factor
                if extra > TOL:
                    moved[z] = extra
        if not moved:
            return base
        out = {}
        give = sum(moved.values()) - min(free_site, sum(moved.values()))  # part that must come from unused shares
        for z in zones:
            unused = max(0.0, assigned[z] - bound[z])
            take = min(unused, give)
            give -= take
            out[z] = assigned[z] - take + moved.get(z, 0.0)
        # never above the site output or a zone capacity (numerical guard)
        for z in zones:
            out[z] = min(out[z], limits.zone_capacity_kw(z), limits.zone_output_kw[z])
        excess = sum(out.values()) - limits.site_output_kw
        if excess > 0:
            for z in sorted(zones, key=lambda z: -moved.get(z, 0.0)):
                cut = min(excess, moved.get(z, 0.0))
                out[z] -= cut
                excess -= cut
        metadata = dict(base.diagnostics or {})
        metadata.update(
            reclaim={"demand_bound_kw": bound, "moved_kw": moved, "fixed_share_kw": dict(base.output_kw)},
        )
        return ZoneBudgets(base.minute, base.interval_minutes, out, metadata)
