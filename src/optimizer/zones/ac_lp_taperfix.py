# PROVENANCE: ported verbatim from src/optimizer/zones/ac_lp_taperfix.py @ f6c109d (sha256 eb18eee1d9a1edfc88c59c3fb273280a938bd50c7b9c7800ec68bcdf050e24b4); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""AC LP v2 + taper-fix headroom step of LAB2-BBF (controlled integration, ADR-023).

Ported without logic change from the frozen research candidate `ALGORITHM_CANDIDATES/components.py` (research commit
d57829e, SHA-256 c37eb7c7…): `TaperFixLP` in mode "taper" (= registry key `lab_ac_lp_taperfix2`, version lab-0.1) and
`_effective_caps`. Modes "taper_v0" / "fill" (research ablations) are not ported. The diagnostics key `lab_headroom` is
renamed `taper_headroom` (diagnostics only). See docs/optimizer/bbf-integration/INTEGRATION_DIFF_MANIFEST.md.

Step: run the RT3 AC LP v2 unchanged, then raise the first-block setpoint of vehicles the LP holds at its own (linear)
taper cap to the physical allowed kW, within the leftover zone budget and cabinet caps (EDF order). It never exceeds
allowed kW / cabinet / zone budget; the kernel's Physical Guard re-checks every output.
"""

from dataclasses import dataclass
from typing import ClassVar

from src.models.physical_constraints import TOL
from src.models.scheduling.optimization import PowerProposal
from src.optimizer.dispatch.interval_tail import linear_taper_kw
from src.optimizer.zones.ac_lp_v2 import ACConfigV2, ACRollingLPV2

VERSION = "lab-0.1"


def effective_caps(observation, zone, budget_kw, cands):
    """(zone cap, {cabinet: remaining cap}) using EFFECTIVE limits (incidents / derating), never above nameplate."""
    try:
        limits = observation.limits()
        zone_cap = min(budget_kw, limits.zone_capacity_kw(zone))
        eff = limits.cabinet_output_kw
    except Exception:  # no effective limits on this observation: nameplate only
        zone_cap, eff = budget_kw, {}
    zone_cap = min(zone_cap, observation.scenario.zone_kw.get(zone, zone_cap))
    cab_left = {}
    for c in cands.values():
        cab_left.setdefault(c.cabinet.id, min(c.cabinet.output_kw, eff.get(c.cabinet.id, c.cabinet.output_kw)))
    return zone_cap, cab_left


@dataclass(frozen=True)
class TaperFixLP:
    """Frozen RT3 AC LP v2 + first-block headroom step. Same interface as ACRollingLPV2."""

    config: ACConfigV2 = ACConfigV2()
    uses_online_interval: ClassVar[bool] = True
    uses_published_limits: ClassVar[bool] = True
    version: ClassVar[str] = VERSION

    def __call__(self, observation, zone, budget_kw):
        inner = ACRollingLPV2(self.config)(observation, zone, budget_kw)
        out = dict(inner.output_kw)
        cands = observation.candidates
        if not cands:
            return inner
        zone_cap, cab_left = effective_caps(observation, zone, budget_kw, cands)
        for vid, kw in out.items():
            cab_left[cands[vid].cabinet.id] -= kw
        left = zone_cap - sum(out.values())
        raised = {}
        order = sorted(cands, key=lambda vid: (observation.vehicles[vid].vehicle.departure, vid))
        for vid in order:
            if left <= TOL:
                break
            c = cands[vid]
            row = observation.vehicles[vid]
            if row.remaining_kwh <= 1e-9:
                continue
            sp = out.get(vid, 0.0)
            v = row.vehicle
            # The LP v2 taper row bounds block power by the SOC at the END of the block:
            #   p <= k (1 - soc - s p / B),  k = max_kw / 0.2, s = stored kWh per kW over the block
            # ⇒ p <= k (1 - soc) / (1 + k s / B). Below SOC 0.8 the cap is max_kw.
            s = min(observation.interval_minutes, self.config.block_minutes) / 60 * observation.scenario.efficiency
            k = v.max_kw / 0.2
            end_cap = (
                v.max_kw
                if row.soc + s * v.max_kw / v.battery_kwh <= 0.8
                else k * (1 - row.soc) / (1 + k * s / v.battery_kwh)
            )
            lp_cap = min(c.allowed_kw, max(0.0, end_cap), linear_taper_kw(v.max_kw, row.soc))
            if sp < lp_cap * 0.98 - 1e-6:  # LP deliberately below its own taper cap (e.g. TOU): keep
                continue
            room = min(c.allowed_kw - sp, left, cab_left[c.cabinet.id])
            if room > 1e-6:
                out[vid] = sp + room
                raised[vid] = room
                left -= room
                cab_left[c.cabinet.id] -= room
        diag = dict(inner.diagnostics)
        diag["taper_headroom"] = {"mode": "taper", "raised_kw": round(sum(raised.values()), 6), "vehicles": len(raised)}
        return PowerProposal(out, diag, inner.solver_ms)
