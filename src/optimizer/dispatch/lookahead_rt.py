# PROVENANCE: ported verbatim from src/optimizer/dispatch/lookahead_rt.py @ f6c109d (sha256 c8d3a06a44f846dad1ca4b9da2d23c4e1004a4f7c033983b314c5c7dacdd426a); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Real-time look-ahead dispatch (RT3, ALGORITHM_DESIGN.md §2–§4, COMPLEXITY_ANALYSIS.md).

`RealtimeLookahead(mode="exact")` reproduces `feasibility.LookaheadDispatch` (OV2 `ac_lookahead`) decision for
decision on the same observation (same scoring, same tie-breaking), with a cheaper implementation:
  * the per-vehicle charging-time integral is memoised (a waiting vehicle's SOC does not change while it waits);
  * the greedy port timeline uses the departure-sorted candidate list with two monotone pointers instead of
    rebuilding the alive / feasible sets at every step: start times are non-decreasing, so "departed" and
    "cannot finish any more" are permanent states. One timeline is O(W) instead of O(W^2).
`mode="adaptive"` adds (changes decisions only where documented):
  * fast path: no competition (waiting <= empty ports, identical port power) => assign everyone in EDF order;
  * adaptive candidate set (earliest departures + least latest-start + largest energy), up to `max_candidates`;
  * valid pruning: a candidate whose optimistic bound (its head + every remaining vehicle that could still finish
    alone) cannot beat the incumbent is skipped; search stops when the incumbent reaches the global bound;
  * anytime: candidates are evaluated in priority order and the search stops at the time budget (deadline-aware);
    the incumbent is always a complete, valid plan.
`power_aware=True` (approach A, effective power): charging time is integrated under the power a vehicle can expect
when the zone budget is shared by the vehicles that will charge concurrently, instead of the full port power.

Only reorders WAITING vehicles onto EMPTY ports of the zone (no preemption) using the online observation only.
Pure: imports src.models and src.optimizer.deadline only (optimizer boundary).
"""

from dataclasses import dataclass, field
from math import isfinite
from time import perf_counter

from src.models.charging_physics import DCChargingModel
from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.dispatch import DispatchObservation

from .feasibility import AC_TRANSITION_SOC, FeasibleDispatch, minutes_to_target

VERSION = "0.1"
INF = float("inf")
CACHE_LIMIT = 20000
BATCH_MIN = 32  # below this many cache misses the scalar integral is cheaper (numpy ~15 us per simulated minute)
PREDICTION_LOG: list | None = None  # research hook: (minute, vid, predicted finish minute or None)
_TAPER_DEN = 1.0 - AC_TRANSITION_SOC  # exactly the denominator linear_taper_kw uses (0.19999999999999996)


def _scalar_safe(item) -> bool:
    v = item.vehicle
    values = (item.soc, v.target, v.battery_kwh, v.max_kw)
    return all(isinstance(x, float | int) and not isinstance(x, bool) and isfinite(x) for x in values) and (
        v.battery_kwh > 0
    )


def batch_minutes_to_target(items, share_kw: float, efficiency: float, limits) -> list[float | None]:
    """`minutes_to_target(item, share_kw, efficiency, limit, None)[0]` for many AC vehicles at once, bit-identical.

    Why identical: every per-minute step is the same IEEE-754 double operation in the same order as the scalar loop
    (`soc = stored / B`; taper `max(0, M * (1 - soc) / (1 - 0.8))` for soc > 0.8 else M; `kw = min(share, M, accept)`;
    stop if kw not finite or <= 0; `stored = min(target, stored + kw * eff / 60)`; reached iff stored >= target - 1e-9),
    applied element-wise (numpy ufuncs: no fused multiply-add, no reassociation). Vehicles with identical inputs share
    one trajectory (the scalar function depends only on these values for AC, model None). Anything unusual (non-finite,
    non-positive battery, bool, non-float types, non-finite share / efficiency) goes through the scalar function itself.
    Cost: O(U * L) element operations in C instead of O(W * L) Python steps (U unique inputs, L minutes simulated).
    """
    n = len(items)
    out: list[float | None] = [None] * n
    if isinstance(share_kw, bool) or isinstance(efficiency, bool) or not (isfinite(share_kw) and isfinite(efficiency)):
        for i, item in enumerate(items):
            out[i] = minutes_to_target(item, share_kw, efficiency, limits[i], None)[0]
        return out
    groups: dict = {}
    for i, item in enumerate(items):
        if not _scalar_safe(item):
            out[i] = minutes_to_target(item, share_kw, efficiency, limits[i], None)[0]
            continue
        v = item.vehicle
        lim = max(0, int(limits[i]))
        groups.setdefault((float(item.soc), float(v.target), float(v.battery_kwh), float(v.max_kw), lim), []).append(i)
    if not groups:
        return out
    import numpy as np

    keys = list(groups)
    soc0 = np.array([k[0] for k in keys])
    tgt = np.array([k[1] for k in keys])
    bat = np.array([k[2] for k in keys])
    mkw = np.array([k[3] for k in keys])
    lim = np.array([k[4] for k in keys], dtype=np.int64)
    stored = soc0 * bat
    target = tgt * bat
    result = np.full(len(keys), np.nan)  # nan = not reached (None)
    done = stored >= target - 1e-9
    result[done] = 0.0
    active = np.flatnonzero(~done & (lim >= 1))
    s, t, b, m, lm = stored[active], target[active], bat[active], mkw[active], lim[active]
    cap = np.minimum(float(share_kw), m)  # min(share, M, accept) == min(min(share, M), accept) for non-NaN values
    eff = float(efficiency)
    minute = 0
    while active.size:
        minute += 1
        soc = s / b
        accept = np.where(soc <= AC_TRANSITION_SOC, m, np.maximum(0.0, m * (1.0 - soc) / _TAPER_DEN))
        kw = np.minimum(cap, accept)
        stop = ~np.isfinite(kw) | (kw <= 0)  # scalar loop `break` => None
        s = np.minimum(t, s + kw * eff / 60)
        reached = ~stop & (s >= t - 1e-9)
        result[active[reached]] = float(minute)
        keep = ~stop & ~reached & (lm > minute)
        if not keep.all():
            active, s, t, b, m, lm, cap = (x[keep] for x in (active, s, t, b, m, lm, cap))
    for gi, key in enumerate(keys):
        value = None if np.isnan(result[gi]) else float(result[gi])
        for i in groups[key]:
            out[i] = value
    return out


@dataclass
class RealtimeLookahead:
    candidates: int = 6
    mode: str = "exact"  # "exact" (OV2 semantics) | "adaptive"
    power_aware: bool = False
    max_candidates: int = 12
    time_cap_s: float = 0.15
    deadline_share: float = 0.25
    zone_budget_kw: float | None = None  # power-aware: default policy budget of the zone (output kW)
    objective: tuple[str, ...] = ("on_time", "energy")
    dc_model: DCChargingModel | None = field(default=None, repr=False)
    version: str = VERSION

    def __post_init__(self) -> None:
        if self.mode not in ("exact", "adaptive"):
            raise ValueError("mode must be exact or adaptive")
        self._cache: dict = {}
        self.last_stats: dict = {}

    def bind_charging_model(self, model: DCChargingModel | None) -> None:
        self.dc_model = model

    def __call__(self, observation: DispatchObservation) -> dict[str, str]:
        self.last_stats = {}
        if not observation.empty_ports or not observation.waiting:
            return {}
        try:
            return self._dispatch(observation)
        except (ArithmeticError, ValueError, TypeError):
            self.last_stats["error_fallback"] = 1
            return FeasibleDispatch(order="edf")(observation)

    # ---- charging-time profiles (memoised) --------------------------------------------------------------------------
    def _minutes(self, item, share_kw, efficiency, limit):
        v = item.vehicle
        key = (v.id, item.soc, v.target, v.battery_kwh, v.max_kw, share_kw, efficiency)
        hit = self._cache.get(key)
        if hit is not None:
            reached, computed_limit = hit
            if reached is not None:
                self.last_stats["cache_hits"] = self.last_stats.get("cache_hits", 0) + 1
                return reached if reached <= limit else None
            if limit <= computed_limit:
                self.last_stats["cache_hits"] = self.last_stats.get("cache_hits", 0) + 1
                return None
        self.last_stats["cache_misses"] = self.last_stats.get("cache_misses", 0) + 1
        minutes, _ = minutes_to_target(item, share_kw, efficiency, limit, None)
        if len(self._cache) > CACHE_LIMIT:
            self._cache.clear()
        self._cache[key] = (minutes, limit)
        return minutes

    def _prefill(self, observation, share_kw) -> None:
        """Autonomous-optimization D1: fill the memo for every cache miss of this observation in ONE batch.

        Same values as calling `minutes_to_target` per vehicle (exact, `batch_minutes_to_target`), so `_minutes` then
        hits the cache and the decision is unchanged; only the cold cost drops (vectorised + value-deduplicated).
        """
        efficiency = observation.efficiency
        now = observation.minute
        todo: dict = {}
        for vid in observation.waiting:
            item = observation.vehicles[vid]
            v = item.vehicle
            limit = v.departure - now + 1
            key = (v.id, item.soc, v.target, v.battery_kwh, v.max_kw, share_kw, efficiency)
            hit = self._cache.get(key)
            if hit is not None and (hit[0] is not None or limit <= hit[1]):
                continue
            todo[key] = (item, limit)
        if len(todo) < BATCH_MIN:
            return
        keys = list(todo)
        results = batch_minutes_to_target([todo[k][0] for k in keys], share_kw, efficiency, [todo[k][1] for k in keys])
        if len(self._cache) + len(keys) > CACHE_LIMIT:
            self._cache.clear()
        for key, minutes in zip(keys, results):
            self._cache[key] = (minutes, todo[key][1])

    def _profiles(self, observation, share_kw):
        now = observation.minute
        out = {}
        self._prefill(observation, share_kw)
        for vid in observation.waiting:
            item = observation.vehicles[vid]
            v = item.vehicle
            left = v.departure - now
            minutes = self._minutes(item, share_kw, observation.efficiency, left + 1)
            rate = min(share_kw, v.max_kw) * observation.efficiency / 60
            out[vid] = (v.departure, minutes if minutes is not None else INF, item.remaining_kwh, rate)
        return out

    def _share(self, observation, port_kw, charging):
        if not self.power_aware or not self.zone_budget_kw:
            return port_kw
        zone_kw = min(self.zone_budget_kw, sum(observation.port_output_kw.values()))
        concurrent = min(len(observation.port_output_kw), charging + len(observation.waiting))
        return min(port_kw, zone_kw / concurrent) if concurrent else port_kw

    # ---- greedy port timeline: O(W) with monotone pointers --------------------------------------------------------
    @staticmethod
    def _timeline(now, free_at, order_list, exclude, data, fedf):
        """order_list: vids sorted by (departure, vid). Returns (on_time, energy) like LookaheadDispatch._timeline."""
        import heapq

        free = list(free_at)
        heapq.heapify(free)
        n = len(order_list)
        taken = bytearray(n)
        if exclude is not None:
            taken[exclude] = 1
        remaining = n - (1 if exclude is not None else 0)
        a = f = 0  # alive pointer (EDF), feasible pointer (FEDF)
        on_time, energy = 0, 0.0
        while remaining and free:
            start = max(now, heapq.heappop(free))
            while a < n and (taken[a] or data[a][0] <= start):
                a += 1
            if a >= n:
                break
            pick = a
            if fedf:
                while f < n and (taken[f] or data[f][0] <= start or start + data[f][1] > data[f][0]):
                    f += 1
                if f < n:
                    pick = f
            dep, minutes, need, rate = data[pick]
            taken[pick] = 1
            remaining -= 1
            if start + minutes <= dep:
                on_time += 1
                energy += need
            else:
                energy += min(need, rate * (dep - start))
            heapq.heappush(free, dep)
        return on_time, energy

    def _score(self, on_time, energy):
        parts = {"on_time": on_time, "energy": round(energy, 6)}
        return tuple(parts[k] for k in self.objective)

    # ---- dispatch ----------------------------------------------------------------------------------------------------
    def _dispatch(self, observation: DispatchObservation) -> dict[str, str]:
        started = perf_counter()
        stats = self.last_stats
        now = observation.minute
        zone_ports = set(observation.port_output_kw)
        empty = list(observation.empty_ports)
        occupied_release = [
            row.vehicle.departure
            for row in observation.vehicles.values()
            if row.state == "CHARGING" and row.connector in zone_ports
        ]
        port_kw = max(observation.port_output_kw.get(p, 0.0) for p in empty)
        share = self._share(observation, port_kw, len(occupied_release))
        profiles = self._profiles(observation, share)
        stats["waiting"] = len(profiles)
        adaptive = self.mode == "adaptive"
        if adaptive:
            same_power = len({observation.port_output_kw.get(p, 0.0) for p in empty}) == 1
            if len(profiles) <= len(empty) and same_power:
                stats["fast_path"] = 1
                ordered = sorted(profiles, key=lambda vid: (profiles[vid][0], vid))
                return self._log(dict(zip(empty, ordered)), profiles, now)
            budget = min(
                self.time_cap_s * decision_deadline.compute_scale(),
                max(0.0, decision_deadline.remaining_s()) * self.deadline_share,
            )
        plan: dict[str, str] = {}
        evaluated = pruned = rollouts = 0
        stopped_early = False
        for port in empty:
            if not profiles:
                break
            order_list = sorted(profiles, key=lambda vid: (profiles[vid][0], vid))
            data = [profiles[vid] for vid in order_list]
            position = {vid: i for i, vid in enumerate(order_list)}
            ranked = self._ranked(order_list, data, now) if adaptive else order_list[: self.candidates]
            frees_base = [*occupied_release]
            spare = len(empty) - len(plan) - 1
            best, best_score = None, None
            if adaptive:
                feasible_alone = [now + d[1] <= d[0] for d in data]
                total_feasible = sum(feasible_alone)
                total_need = sum(d[2] for d in data)
                bound = self._score(total_feasible, total_need)
            for vid in ranked:
                dep, minutes, need, rate = profiles[vid]
                head = (1, need) if now + minutes <= dep else (0, min(need, rate * (dep - now)))
                if adaptive:
                    if best is not None and perf_counter() - started > budget:
                        stopped_early = True
                        break
                    i = position[vid]
                    optimistic = self._score(
                        head[0] + total_feasible - (1 if feasible_alone[i] else 0), head[1] + total_need - need
                    )
                    if best_score is not None and optimistic <= best_score:
                        pruned += 1
                        continue
                evaluated += 1
                frees = [*frees_base, dep, *[now] * spare]
                for fedf in (True, False):
                    rollouts += 1
                    tail = self._timeline(now, frees, order_list, position[vid], data, fedf)
                    score = self._score(head[0] + tail[0], head[1] + tail[1])
                    if best_score is None or score > best_score:
                        best, best_score = vid, score
                if adaptive and best_score >= bound:
                    stats["bound_reached"] = stats.get("bound_reached", 0) + 1
                    break
            if best is None:  # adaptive budget gone before the first candidate of this port: EDF (valid plan)
                best = order_list[0]
                stats["budget_edf_ports"] = stats.get("budget_edf_ports", 0) + 1
            plan[port] = best
            occupied_release.append(profiles[best][0])
            profiles.pop(best)
            if stopped_early:
                # the remaining ports are filled by EDF (anytime: valid, cheaper)
                for rest_port in empty[len(plan) :]:
                    if not profiles:
                        break
                    nxt = min(profiles, key=lambda x: (profiles[x][0], x))
                    plan[rest_port] = nxt
                    profiles.pop(nxt)
                break
        stats.update(
            candidates_evaluated=evaluated,
            candidates_pruned=pruned,
            rollouts=rollouts,
            stopped_early=int(stopped_early),
            dispatch_ms=(perf_counter() - started) * 1000,
        )
        return self._log(plan, None, now)

    def _ranked(self, order_list, data, now):
        """Adaptive candidate set: earliest departure, least latest-start (feasible only), largest energy; deduplicated."""
        k = min(len(order_list), self.max_candidates)
        if len(order_list) <= k:
            return list(order_list)
        third = max(1, k // 3)
        picks = list(order_list[: k - 2 * third])
        latest_start = sorted(
            (i for i, d in enumerate(data) if now + d[1] <= d[0]),
            key=lambda i: (data[i][0] - data[i][1], order_list[i]),
        )
        largest = sorted(range(len(data)), key=lambda i: (-data[i][2], order_list[i]))
        for source in (latest_start, largest):
            added = 0
            for i in source:
                if added >= third:
                    break
                if order_list[i] not in picks:
                    picks.append(order_list[i])
                    added += 1
        return picks

    def _log(self, plan, profiles, now):
        if PREDICTION_LOG is not None:
            PREDICTION_LOG.append((now, dict(plan)))
        return plan


def describe(dispatch: RealtimeLookahead) -> dict:
    return {
        "parameters": {
            "candidates": dispatch.candidates,
            "mode": dispatch.mode,
            "power_aware": dispatch.power_aware,
            "max_candidates": dispatch.max_candidates,
            "time_cap_s": dispatch.time_cap_s,
            "deadline_share": dispatch.deadline_share,
            "zone_budget_kw": dispatch.zone_budget_kw,
            "objective": list(dispatch.objective),
        },
        "version": dispatch.version,
        "lookahead": "greedy_port_timeline_over_present_vehicles_only",
        "timeline": "departure_sorted_monotone_pointers",
    }
