# PROVENANCE: ported verbatim from src/optimizer/dispatch/interval_tail.py @ f6c109d (sha256 2bc908f60615752b992a22bc6cf6cc98b1b9b5ca516ad8b1699edb9126506d86); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Pure AC port-selection core of LAB2-BBF (controlled integration, ADR-023). Stdlib only, no simulator import.

Ported without logic change from the frozen research candidate
`independent-algorithm-research/ALGORITHM_CANDIDATES/ac_core.py` (research commit d57829e, SHA-256 12a3781f…):
`linear_taper_kw`, `minutes_linear`, `TimeModel`, `opt_idle`. `opt_idle_plan` (used only by the non-work-conserving JIT
research mode) is not ported. See docs/optimizer/bbf-integration/INTEGRATION_DIFF_MANIFEST.md.

Charging-time model: the SAME linear pilot-taper premise as RT3 / OV2 (minute Euler integration), so the candidate has no
better physics than RT3. `kpi_tol_kwh` > 0 stops within that many kWh of target; LAB2-BBF uses 0 (RT3 rule, 1e-9 kWh).
"""

from bisect import bisect_right, insort
from math import isfinite

AC_TRANSITION_SOC = 0.8
_TAPER_DEN = 1.0 - AC_TRANSITION_SOC


def linear_taper_kw(max_kw: float, soc: float) -> float:
    if soc <= AC_TRANSITION_SOC:
        return max_kw
    return max(0.0, max_kw * (1.0 - soc) / _TAPER_DEN)


def minutes_linear(soc, battery, target, max_kw, share_kw, eff, limit, tol_kwh=1e-9):
    """Minutes to stored >= target*battery - tol_kwh under the linear taper model (None if not within limit)."""
    stored = soc * battery
    goal = target * battery - max(tol_kwh, 1e-9)
    if stored >= goal:
        return 0
    for minute in range(1, max(0, int(limit)) + 1):
        s = stored / battery
        kw = min(share_kw, max_kw, linear_taper_kw(max_kw, s))
        if not isfinite(kw) or kw <= 0:
            return None
        stored = min(target * battery, stored + kw * eff / 60)
        if stored >= goal:
            return minute
    return None


class TimeModel:
    """Memoised charging-time estimate. key = (soc, battery, target, max_kw, share, eff, tol).

    The cache is a pure function memo (same key ⇒ same value), so a forked copy (deep copy, isolation.py) answers
    exactly like the live instance."""

    def __init__(self, kpi_tol_kwh: float = 0.05, cache_limit: int = 50000):
        self.kpi_tol_kwh = kpi_tol_kwh
        self._cache = {}
        self._limit = cache_limit

    def minutes(self, soc, battery, target, max_kw, share_kw, eff, horizon):
        tol = self.kpi_tol_kwh * eff if self.kpi_tol_kwh else 1e-9
        key = (soc, battery, target, max_kw, share_kw, eff, tol)
        hit = self._cache.get(key)
        if hit is not None:
            done, value = hit
            if value is not None:
                return value if value <= horizon else None
            if done >= horizon:
                return None
        value = minutes_linear(soc, battery, target, max_kw, share_kw, eff, max(horizon, 1), tol)
        if len(self._cache) > self._limit:
            self._cache.clear()
        self._cache[key] = (horizon, value)
        return value


def opt_idle(jobs, frees):
    """Exact max #on-time for jobs (a, L, d) given machine release times `frees` (idling allowed). Greedy, O(n log n)."""
    slots = sorted(frees)
    count = 0
    for a, L, d in sorted(jobs, key=lambda j: (j[2], -j[1])):  # noqa: N806
        if L < a:
            continue
        i = bisect_right(slots, L) - 1
        if i < 0:
            continue
        slots.pop(i)
        insort(slots, d)
        count += 1
    return count
