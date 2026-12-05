# PROVENANCE: ported verbatim from src/optimizer/zones/ac_lp_v2.py @ f6c109d (sha256 b688a6f2f556d74dbaf1acc336df8e3322136dc216b4857f525c59772116c8cd); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""AC rolling LP v2 (RT3): same continuous LP and the same two lexicographic objectives as `ac_rolling_lp` (frozen),
re-formulated for speed and numerical robustness. LP_ROBUSTNESS_REPORT.md documents each change with evidence.

Changes versus `ac_lp.ACRollingLP` (which stays untouched):
  1. Sparse cumulative formulation of the pilot-taper constraint. v1 writes, for every block k, a row over all blocks
     j <= k (O(B^2) non-zeros per vehicle, built in Python). v2 adds the cumulative stored energy e_k = e_{k-1} +
     s_k p_k (one equality row per block) and writes the taper row as (c / battery) e_k + p_k <= c (1 - soc):
     the same feasible set projected on (p, u), with O(B) non-zeros, built with numpy.
  2. Variables of blocks after the vehicle's departure are not created (v1 creates them with upper bound 0), and a
     cabinet row with a single candidate becomes a bound.
  3. Lexicographic tolerance: stage 2 keeps total shortfall <= best + delta, delta = max(1e-6, 1e-6 |best|) kWh,
     instead of exactly `best` (an LP optimum is only feasible up to the solver tolerance, so an exact re-imposition
     can be reported infeasible). The degradation bound delta is reported.
  4. Inputs are sanitised: negative upper bounds / right-hand sides produced by floating error (|x| <= 1e-9) are set
     to 0 and counted; anything more negative is a modelling error and is reported, not hidden.
  5. HiGHS default primal feasibility tolerance (1e-7, v1 used 1e-9). The plan is then verified independently against
     the physical limits of the FIRST block (bounds, zone and cabinet caps, TOL 1e-7 like the Physical Guard), after
     a safe-side projection (clip to bounds, proportional scale-down to caps).
  6. Stage-2 failure (time limit, numerical) keeps the verified stage-1 plan (minimum shortfall) instead of Equal Share.
  7. Deadline-aware time budget: min(time_limit_s, deadline_share x remaining pipeline budget) for both stages
     together, including the Python build time. No budget left => Equal Share immediately (safe fallback).
"""

from collections import defaultdict
from dataclasses import dataclass, replace
from numbers import Integral
from time import perf_counter
from typing import ClassVar

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, vstack

from src.models.physical_constraints import TOL
from src.models.physical_limits import effective_limits
from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.observations import SchedulingObservation
from src.models.scheduling.optimization import PowerProposal
from src.models.simulation_core import integer, number

from .ac_lp import AC_TRANSITION_SOC, FORECAST, _boundaries
from .equal_share import zone_equal_share

VERSION = "0.1"
SANITIZE_EPS = 1e-9


@dataclass(frozen=True)
class ACConfigV2:
    block_minutes: int = 15
    time_limit_s: float = 0.5  # cap for both stages incl. build; the deadline budget can only lower it
    deadline_share: float = 0.6  # fraction of the remaining pipeline budget the AC LP may use (DC LP runs after it)
    stage1_share: float = 0.7  # fraction of the LP budget reserved for stage 1 (minimum shortfall)
    primal_tolerance: float = 1e-7
    lexicographic_rel_tol: float = 1e-6
    keep_stage1_on_stage2_failure: bool = True

    def __post_init__(self) -> None:
        integer(self.block_minutes, "AC block_minutes")
        for name in ("time_limit_s", "deadline_share", "stage1_share", "primal_tolerance", "lexicographic_rel_tol"):
            if not number(getattr(self, name), f"AC {name}"):
                raise ValueError(f"AC {name} must be positive")
        if self.deadline_share > 1 or self.stage1_share >= 1:
            raise ValueError("deadline_share must be <= 1 and stage1_share < 1")


def _solve(objective, a_ub, b_ub, a_eq, b_eq, upper, timeout, tolerance):
    if timeout <= 0:
        return None, "time_limit", 0.0
    started = perf_counter()
    try:
        answer = linprog(
            objective,
            A_ub=a_ub,
            b_ub=b_ub,
            A_eq=a_eq,
            b_eq=b_eq,
            bounds=np.column_stack((np.zeros(len(upper)), upper)),
            method="highs",
            options={"time_limit": timeout, "primal_feasibility_tolerance": tolerance},
        )
    except (ValueError, RuntimeError, TypeError, ArithmeticError):
        return None, "solver_error", (perf_counter() - started) * 1000
    solver_ms = (perf_counter() - started) * 1000
    status = getattr(answer, "status", None)
    if not isinstance(status, Integral) or isinstance(status, bool):
        return None, "invalid_status", solver_ms
    if status != 0:
        reason = {1: "time_limit", 2: "infeasible", 3: "unbounded", 4: "solver_error"}.get(status, "invalid_status")
        return None, reason, solver_ms
    x = np.asarray(getattr(answer, "x", None), dtype=float)
    if x.shape != upper.shape or not np.isfinite(x).all():
        return None, "invalid_primal", solver_ms
    return x, "optimal", solver_ms


class _Rows:
    """COO accumulator for a constraint block: rows are reserved with their right-hand side, entries added in bulk."""

    def __init__(self):
        self.rhs: list[float] = []
        self.r, self.c, self.d = [], [], []

    def reserve(self, count: int, bound: float) -> int:
        first = len(self.rhs)
        self.rhs.extend([bound] * count)
        return first

    def reserve_many(self, bounds) -> int:
        first = len(self.rhs)
        self.rhs.extend(float(b) for b in bounds)
        return first

    def add(self, rows, cols, data) -> None:
        self.r.append(np.asarray(rows, dtype=np.int64))
        self.c.append(np.asarray(cols, dtype=np.int64))
        self.d.append(np.asarray(data, dtype=float))

    def one(self, cols, data, bound: float) -> None:
        r = self.reserve(1, bound)
        self.add(np.full(len(cols), r), cols, data)

    def build(self, size: int):
        if not self.rhs:
            return None, None
        m = csr_matrix(
            (np.concatenate(self.d), (np.concatenate(self.r), np.concatenate(self.c))), shape=(len(self.rhs), size)
        )
        return m, np.array(self.rhs)


@dataclass(frozen=True)
class ACRollingLPV2:
    config: ACConfigV2 = ACConfigV2()
    uses_online_interval: ClassVar[bool] = True
    uses_published_limits: ClassVar[bool] = True
    version: ClassVar[str] = VERSION

    def __call__(self, observation: SchedulingObservation, zone: str, budget_kw: float) -> PowerProposal:
        if zone != "AC":
            raise ValueError("ac_rolling_lp_v2 only supports AC")
        if not observation.candidates:
            return PowerProposal({}, {"solver_status": "not_needed", "fallback_reason": None})
        started = perf_counter()
        cfg = self.config
        budget_s = min(
            cfg.time_limit_s * decision_deadline.compute_scale(),
            max(0.0, decision_deadline.remaining_s()) * cfg.deadline_share,
        )
        stats = {"budget_ms": budget_s * 1000, "sanitized": 0}

        def fallback(stage, reason, solver_ms, statuses) -> PowerProposal:
            projected = observation.limits().as_optimizer_scenario(observation.scenario)
            safe = zone_equal_share(replace(observation, scenario=projected), zone, budget_kw)
            stats["total_ms"] = (perf_counter() - started) * 1000
            return PowerProposal(
                safe,
                {
                    "solver_status": reason,
                    "fallback_reason": reason,
                    "fallback_optimizer": "equal_share",
                    "fallback_stage": stage,
                    "stage_status": statuses,
                    "solver_plan_rejected": reason in {"invalid_primal", "invalid_status", "verification_failed"},
                    "projected_shortfall_kwh": None,
                    "lp_stats": stats,
                },
                solver_ms,
            )

        if budget_s <= 0:
            return fallback("budget", "deadline_budget_exhausted", 0.0, {})

        scenario = observation.scenario
        ids = sorted(observation.candidates)
        boundaries = _boundaries(observation, cfg.block_minutes)
        start = np.array(boundaries[:-1])
        end = np.array(boundaries[1:])
        blocks = len(start)
        hours = (end - start) / 60
        spk = hours * scenario.efficiency  # stored kWh per kW over the block
        prices = np.array([scenario.tariff.price_at(int(at)) if scenario.tariff else 0.0 for at in start])
        grid_cost_per_kw = hours * prices / scenario.conversion

        # ---- variable layout: per vehicle p[0..n_i-1] (usable prefix), then e[...] if tapered; slack u at the end ----
        p_index, e_index, n_use = [], [], []
        size = 0
        for vid in ids:
            n = int(np.count_nonzero(end <= observation.vehicles[vid].vehicle.departure))
            n_use.append(n)
            p_index.append(np.arange(size, size + n))
            size += n
        taper_of = []
        for i, vid in enumerate(ids):
            v = observation.vehicles[vid].vehicle
            c = v.max_kw / (1 - AC_TRANSITION_SOC)
            tapered = v.target > AC_TRANSITION_SOC and c and n_use[i]
            taper_of.append(c if tapered else 0.0)
            if tapered:
                e_index.append(np.arange(size, size + n_use[i]))
                size += n_use[i]
            else:
                e_index.append(None)
        u_index = np.arange(size, size + len(ids))
        size += len(ids)
        upper = np.zeros(size)
        ub = _Rows()
        eq = _Rows()

        def clean(value):
            if value < 0:
                if value >= -SANITIZE_EPS:
                    stats["sanitized"] += 1
                    return 0.0
                stats["negative_inputs"] = stats.get("negative_inputs", 0) + 1
            return value

        by_cabinet = defaultdict(list)
        for i, vid in enumerate(ids):
            item = observation.vehicles[vid]
            v = item.vehicle
            cand = observation.candidates[vid]
            by_cabinet[cand.cabinet.id].append(i)
            p = p_index[i]
            n = len(p)
            remaining = item.remaining_kwh
            upper[u_index[i]] = remaining
            if n:
                upper[p] = clean(min(v.max_kw, cand.cabinet.port_kw))
                upper[p[0]] = min(upper[p[0]], clean(cand.allowed_kw))
                s = spk[:n]
                ub.one(p, s, remaining)
                ub.one(np.append(p, u_index[i]), np.append(-s, -1.0), -remaining)
            else:
                ub.one(np.array([u_index[i]]), np.array([-1.0]), -remaining)
            if e_index[i] is not None:
                e = e_index[i]
                c = taper_of[i]
                upper[e] = remaining + 1.0  # loose: the energy row already caps stored energy
                k = np.arange(n)
                # e_k - e_{k-1} - s_k p_k = 0   (one equality row per block)
                r = eq.reserve(n, 0.0)
                eq.add(r + k, e, np.ones(n))
                eq.add(r + k, p, -spk[:n])
                if n > 1:
                    eq.add(r + k[1:], e[:-1], -np.ones(n - 1))
                # (c / battery) e_k + p_k <= c (1 - soc)
                r = ub.reserve(n, clean(c * (1 - item.soc)))
                ub.add(r + k, e, np.full(n, c / v.battery_kwh))
                ub.add(r + k, p, np.ones(n))

        flat_p = np.concatenate(p_index) if p_index else np.array([], dtype=int)
        block_of = np.concatenate([np.arange(n) for n in n_use]) if n_use else np.array([], dtype=int)
        vehicle_of = np.concatenate([np.full(n, i) for i, n in enumerate(n_use)]) if n_use else np.array([], dtype=int)
        limits_k = []
        for k, time in enumerate(start):
            limits_k.append(observation.limits() if k == 0 else effective_limits(scenario, int(time)))
        active_blocks = np.unique(block_of)
        # zone cap per block
        zone_rhs = np.array([clean(min(budget_kw, limits_k[k].zone_capacity_kw(zone))) for k in range(blocks)])
        r = ub.reserve_many(zone_rhs[active_blocks])
        row_of_block = np.full(blocks, -1)
        row_of_block[active_blocks] = r + np.arange(len(active_blocks))
        ub.add(row_of_block[block_of], flat_p, np.ones(len(flat_p)))
        # cabinet cap per block: a bound when the cabinet has one candidate, a row otherwise
        for cid, members in by_cabinet.items():
            caps = np.array([clean(limits_k[k].cabinet_output_kw[cid]) for k in range(blocks)])
            mask = np.isin(vehicle_of, members)
            if len(members) == 1:
                upper[flat_p[mask]] = np.minimum(upper[flat_p[mask]], caps[block_of[mask]])
                continue
            used = np.unique(block_of[mask])
            r = ub.reserve_many(caps[used])
            rows = np.full(blocks, -1)
            rows[used] = r + np.arange(len(used))
            ub.add(rows[block_of[mask]], flat_p[mask], np.ones(int(mask.sum())))

        a_ub, b_ub = ub.build(size)
        a_eq, b_eq = eq.build(size)
        build_ms = (perf_counter() - started) * 1000
        stats.update(build_ms=build_ms, variables=size, rows=len(b_ub) + (0 if b_eq is None else len(b_eq)))
        stats["nonzeros"] = int(a_ub.nnz + (a_eq.nnz if a_eq is not None else 0))

        left = budget_s - build_ms / 1000
        sla = np.zeros(size)
        sla[u_index] = 1
        primary, status, solver_ms = _solve(
            sla, a_ub, b_ub, a_eq, b_eq, upper, left * cfg.stage1_share, cfg.primal_tolerance
        )
        statuses = {"sla": status}
        if primary is None:
            stats["stage1_ms"] = solver_ms
            return fallback("sla", status, solver_ms, statuses)
        stats["stage1_ms"] = solver_ms
        best = float(sla @ primary)
        delta = max(1e-6, cfg.lexicographic_rel_tol * abs(best))

        secondary = np.zeros(size)
        if np.all(prices == prices[0]):
            secondary[flat_p] = (hours * (start - start[0]) / (end[-1] - start[0]))[block_of]
        else:
            secondary[flat_p] = grid_cost_per_kw[block_of]
        a2 = vstack((a_ub, csr_matrix(sla.reshape(1, -1))), format="csr")
        remaining_s = budget_s - (perf_counter() - started)
        plan, status2, next_ms = _solve(
            secondary, a2, np.append(b_ub, best + delta), a_eq, b_eq, upper, remaining_s, cfg.primal_tolerance
        )
        solver_ms += next_ms
        statuses["tou"] = status2
        stats["stage2_ms"] = next_ms
        stats["lexicographic_delta_kwh"] = delta
        stage_used = "tou"
        if plan is None:
            if not cfg.keep_stage1_on_stage2_failure:
                return fallback("tou", status2, solver_ms, statuses)
            plan, stage_used = primary, "sla_only"
            stats["stage1_retained"] = True

        setpoints, verify = self._verify_first_block(observation, ids, p_index, n_use, upper, plan, budget_kw, zone)
        stats.update(verify)
        if setpoints is None:
            return fallback(stage_used, "verification_failed", solver_ms, statuses)
        stats["total_ms"] = (perf_counter() - started) * 1000
        shortfall = {vid: float(plan[u_index[i]]) for i, vid in enumerate(ids)}
        return PowerProposal(
            setpoints,
            {
                "solver_status": "optimal" if stage_used == "tou" else "stage1_only",
                "fallback_reason": None,
                "stage_status": statuses,
                "stage_used": stage_used,
                "forecast": FORECAST,
                "primary_minimum_shortfall_kwh": best,
                "projected_shortfall_kwh": shortfall,
                "projection_cutoff_minute": {
                    vid: min(scenario.end, observation.vehicles[vid].vehicle.departure) for vid in ids
                },
                "projected_tou_cost": float(plan[flat_p] @ grid_cost_per_kw[block_of]) if scenario.tariff else None,
                "horizon_end_minute": int(end[-1]),
                "blocks": blocks,
                "lp_stats": stats,
            },
            solver_ms,
        )

    @staticmethod
    def _verify_first_block(observation, ids, p_index, n_use, upper, plan, budget_kw, zone):
        """Safe-side projection + independent check of the physical limits of the applied (first) block."""
        limits = observation.limits()
        raw = {vid: (float(plan[p_index[i][0]]) if n_use[i] else 0.0) for i, vid in enumerate(ids)}
        out, max_violation = {}, 0.0
        for i, vid in enumerate(ids):
            cap = float(upper[p_index[i][0]]) if n_use[i] else 0.0
            value = raw[vid]
            max_violation = max(max_violation, value - cap, -value)
            out[vid] = min(max(value, 0.0), cap)
        zone_cap = min(budget_kw, limits.zone_capacity_kw(zone))
        total = sum(out.values())
        max_violation = max(max_violation, total - zone_cap)
        scaled = False
        if total > zone_cap:
            factor = zone_cap / total if total else 0.0
            out = {vid: kw * factor for vid, kw in out.items()}
            scaled = True
        by_cab = defaultdict(list)
        for vid in ids:
            by_cab[observation.candidates[vid].cabinet.id].append(vid)
        for cid, members in by_cab.items():
            cap = limits.cabinet_output_kw[cid]
            used = sum(out[v] for v in members)
            if used > cap:
                max_violation = max(max_violation, used - cap)
                factor = cap / used if used else 0.0
                for v in members:
                    out[v] *= factor
                scaled = True
        ok = all(np.isfinite(kw) and -TOL <= kw for kw in out.values())
        ok = ok and sum(out.values()) <= zone_cap + TOL
        ok = ok and all(sum(out[v] for v in m) <= limits.cabinet_output_kw[c] + TOL for c, m in by_cab.items())
        ok = ok and all(out[vid] <= observation.candidates[vid].allowed_kw + TOL for vid in ids)
        return (out if ok else None), {"first_block_max_violation_kw": max_violation, "projected": scaled}
