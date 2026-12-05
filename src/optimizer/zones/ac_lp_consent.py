# PROVENANCE: ported verbatim from src/optimizer/zones/ac_lp_consent.py @ f6c109d (sha256 795462f761f35dbcb860276474dbff621666c29ae1f746d938b5eb081aa5a3de); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""AC rolling LP with consent lower bounds integrated into the optimisation (OV2-CONTRACT 1.0 §4).

Same continuous LP and the same two lexicographic stages as `ac_lp.ACRollingLP` (minimum total shortfall, then minimum
TOU grid cost / early charging). The only addition: an optional first-block lower bound p[i,0] >= m[i] supplied by the
backend for vehicles whose consented start delay expires in this interval (or whose resident rejected a reduction).
With no lower bounds the model, bounds and objectives are identical to `ACRollingLP` (contract OV2-A10).

Why: the current backend repairs consent AFTER the LP (raise the forced vehicle, shrink the others proportionally), so
the LP never knows the constraint. Here the LP re-optimises the other vehicles and the later blocks knowing it.

A lower bound that does not fit the physical caps (cabinet, zone) is lowered proportionally to a feasible value and the
vehicle is reported in `consent_infeasible`: a resource shortage is not a solver error and never relaxes a resident's
rights beyond what the hardware can deliver.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from numbers import Integral
from time import perf_counter
from typing import ClassVar

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, vstack

from src.models.physical_constraints import TOL
from src.models.physical_limits import effective_limits
from src.models.scheduling.observations import SchedulingObservation
from src.models.scheduling.optimization import PowerProposal

from .ac_lp import AC_TRANSITION_SOC, FORECAST, ACConfig, _boundaries
from .equal_share import zone_equal_share

VERSION = "0.1"


def _solve(objective, matrix, rhs, lower, upper, timeout) -> tuple[np.ndarray | None, str, float]:
    if timeout <= 0:
        return None, "time_limit", 0.0
    started = perf_counter()
    try:
        answer = linprog(
            objective,
            A_ub=matrix,
            b_ub=rhs,
            bounds=np.column_stack((lower, upper)),
            method="highs",
            options={"time_limit": timeout, "primal_feasibility_tolerance": 1e-9},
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
    try:
        x = np.asarray(getattr(answer, "x", None))
    except (ValueError, TypeError):
        return None, "invalid_primal", solver_ms
    if (
        x.shape != upper.shape
        or x.dtype.kind not in "fiu"
        or not np.isfinite(x).all()
        or np.any(x < lower - TOL)
        or np.any(x > upper + TOL)
        or np.any(matrix @ x > rhs + TOL)
        or not np.isfinite(objective @ x)
    ):
        return None, "invalid_primal", solver_ms
    clipped = np.clip(x, lower, upper)
    if np.any(matrix @ clipped > rhs + TOL):
        return None, "invalid_primal", solver_ms
    return clipped, "optimal", solver_ms


def _fit_lower_bounds(
    wanted: Mapping[str, float], cabinets: Mapping[str, str], cabinet_cap: Mapping[str, float], zone_cap: float
) -> tuple[dict[str, float], list[str]]:
    """Scale lower bounds down (cabinet, then zone) so that they fit the physical caps. Returns (bounds, lowered ids)."""
    bounds = {vid: max(0.0, kw) for vid, kw in wanted.items()}
    by_cabinet = defaultdict(list)
    for vid in bounds:
        by_cabinet[cabinets[vid]].append(vid)
    for cab, members in by_cabinet.items():
        total = sum(bounds[v] for v in members)
        if total > cabinet_cap[cab] + TOL:
            factor = cabinet_cap[cab] / total
            for v in members:
                bounds[v] *= factor
    total = sum(bounds.values())
    if total > zone_cap + TOL:
        factor = zone_cap / total
        bounds = {v: kw * factor for v, kw in bounds.items()}
    lowered = sorted(v for v in bounds if bounds[v] + 1e-6 < wanted[v])
    return bounds, lowered


@dataclass(frozen=True)
class ACRollingLPConsent:
    config: ACConfig = ACConfig()
    uses_online_interval: ClassVar[bool] = True
    uses_published_limits: ClassVar[bool] = True
    accepts_minimums: ClassVar[bool] = True
    __stateless__: ClassVar[bool] = True  # frozen dataclass, no attribute assigned after construction

    def __call__(
        self,
        observation: SchedulingObservation,
        zone: str,
        budget_kw: float,
        minimums: Mapping[str, float] | None = None,
    ) -> PowerProposal:
        if zone != "AC":
            raise ValueError("ac_rolling_lp_ci only supports AC")
        if not observation.candidates:
            return PowerProposal({}, {"solver_status": "not_needed", "fallback_reason": None})
        wanted = {vid: float(kw) for vid, kw in (minimums or {}).items() if vid in observation.candidates and kw > TOL}

        def fallback(stage, reason, solver_ms, statuses) -> PowerProposal:
            projected = observation.limits().as_optimizer_scenario(observation.scenario)
            safe = zone_equal_share(replace(observation, scenario=projected), zone, budget_kw)
            return PowerProposal(
                safe,
                {
                    "solver_status": reason,
                    "fallback_reason": reason,
                    "fallback_optimizer": "equal_share",
                    "fallback_stage": stage,
                    "stage_status": statuses,
                    "solver_plan_rejected": reason in {"invalid_primal", "invalid_status"},
                    "projected_shortfall_kwh": None,
                    "consent_minimums_kw": wanted,
                    "consent_infeasible": [],
                },
                solver_ms,
            )

        scenario = observation.scenario
        ids = sorted(observation.candidates)
        boundaries = _boundaries(observation, self.config.block_minutes)
        start = np.array(boundaries[:-1])
        end = np.array(boundaries[1:])
        block_count, vehicle_count = len(start), len(ids)
        power_count = block_count * vehicle_count
        size = power_count + vehicle_count
        hours = (end - start) / 60
        stored_per_kw = hours * scenario.efficiency
        prices = np.array([scenario.tariff.price_at(int(at)) if scenario.tariff else 0.0 for at in start])
        grid_cost_per_kw = hours * prices / scenario.conversion
        upper = np.zeros(size)
        lower = np.zeros(size)
        rows, columns, data, rhs = [], [], [], []

        def constrain(index, coefficients, bound):
            rows.extend([len(rhs)] * len(index))
            columns.extend(index)
            data.extend(np.broadcast_to(coefficients, (len(index),)))
            rhs.append(bound)

        by_cabinet = defaultdict(list)
        first_cap = {}
        for i, vid in enumerate(ids):
            item = observation.vehicles[vid]
            vehicle = item.vehicle
            cab = observation.candidates[vid].cabinet
            by_cabinet[cab.id].append(i)
            power = np.arange(i * block_count, (i + 1) * block_count)
            slack = power_count + i
            usable = end <= vehicle.departure
            upper[power] = np.where(usable, min(vehicle.max_kw, cab.port_kw), 0)
            upper[power[0]] = min(upper[power[0]], observation.candidates[vid].allowed_kw)
            upper[slack] = item.remaining_kwh
            # The first block may never deliver more than what is still missing.
            energy_cap = item.remaining_kwh / stored_per_kw[0] if stored_per_kw[0] > 0 else 0.0
            first_cap[vid] = min(upper[power[0]], energy_cap)
            constrain(power, stored_per_kw, item.remaining_kwh)
            constrain(np.append(power, slack), np.append(-stored_per_kw, -1.0), -item.remaining_kwh)
            taper = vehicle.max_kw / (1 - AC_TRANSITION_SOC)
            if item.vehicle.target > AC_TRANSITION_SOC and taper:
                for k in np.flatnonzero(usable):
                    coefficients = stored_per_kw[: k + 1] * taper / vehicle.battery_kwh
                    coefficients[-1] += 1.0
                    constrain(power[: k + 1], coefficients, taper * (1 - item.soc))
                if usable[0]:
                    tap0 = taper * (1 - item.soc) / (1 + stored_per_kw[0] * taper / vehicle.battery_kwh)
                    first_cap[vid] = min(first_cap[vid], max(0.0, tap0))

        limits0 = observation.limits()
        zone_cap0 = min(budget_kw, limits0.zone_capacity_kw(zone))
        bounds, infeasible = {}, []
        if wanted:
            capped = {vid: min(kw, first_cap[vid]) for vid, kw in wanted.items()}
            cab_of = {vid: observation.candidates[vid].cabinet.id for vid in capped}
            bounds, infeasible = _fit_lower_bounds(capped, cab_of, limits0.cabinet_output_kw, zone_cap0)
            infeasible = sorted(set(infeasible) | {vid for vid in wanted if capped[vid] + 1e-6 < wanted[vid]})
            for i, vid in enumerate(ids):
                if vid in bounds:
                    # tiny safety margin keeps the bound strictly inside the feasible region of the caps
                    lower[i * block_count] = max(0.0, bounds[vid] * (1 - 1e-9) - 1e-9)

        for k, time in enumerate(start):
            limits = limits0 if k == 0 else effective_limits(scenario, int(time))
            constrain(range(k, power_count, block_count), 1, min(budget_kw, limits.zone_capacity_kw(zone)))
            for cid, indices in by_cabinet.items():
                constrain([i * block_count + k for i in indices], 1, limits.cabinet_output_kw[cid])

        matrix = csr_matrix((data, (rows, columns)), shape=(len(rhs), size))
        rhs = np.array(rhs)
        sla = np.zeros(size)
        sla[power_count:] = 1
        primary, status, solver_ms = _solve(sla, matrix, rhs, lower, upper, self.config.time_limit_s)
        statuses = {"sla": status}
        if primary is None:
            return fallback("sla", status, solver_ms, statuses)
        best_shortfall = float(sla @ primary)
        secondary = np.zeros(size)
        if np.all(prices == prices[0]):
            secondary[:power_count] = np.tile(hours * (start - start[0]) / (end[-1] - start[0]), vehicle_count)
        else:
            secondary[:power_count] = np.tile(grid_cost_per_kw, vehicle_count)
        plan, status, next_ms = _solve(
            secondary,
            vstack((matrix, csr_matrix(sla.reshape(1, -1))), format="csr"),
            np.append(rhs, best_shortfall),
            lower,
            upper,
            self.config.time_limit_s - solver_ms / 1000,
        )
        solver_ms += next_ms
        statuses["tou"] = status
        if plan is None:
            return fallback("tou", status, solver_ms, statuses)
        return PowerProposal(
            {vid: float(plan[i * block_count]) for i, vid in enumerate(ids)},
            {
                "solver_status": "optimal",
                "fallback_reason": None,
                "stage_status": statuses,
                "forecast": FORECAST,
                "primary_minimum_shortfall_kwh": best_shortfall,
                "projected_shortfall_kwh": {vid: float(plan[power_count + i]) for i, vid in enumerate(ids)},
                "projection_cutoff_minute": {
                    vid: min(scenario.end, observation.vehicles[vid].vehicle.departure) for vid in ids
                },
                "projected_tou_cost": float(plan[:power_count] @ np.tile(grid_cost_per_kw, vehicle_count))
                if scenario.tariff
                else None,
                "horizon_end_minute": int(end[-1]),
                "blocks": block_count,
                "consent_minimums_kw": {vid: round(kw, 6) for vid, kw in bounds.items()},
                "consent_infeasible": infeasible,
                "version": VERSION,
            },
            solver_ms,
        )
