# PROVENANCE: ported verbatim from src/optimizer/dispatch/feasibility.py @ f6c109d (sha256 45069d072acbf3de77fcbdcdd01ac0514807a8f90b1a5bae88fc3f69898aad06); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Feasibility-aware dispatch for AC and DC (Operational Optimizer v2, OV2-CONTRACT 1.0 §5).

Why: FIFO / EDF / LLF rank each waiting vehicle on its own and LLF's laxity is optimistic (no taper, no power sharing),
so a port can be given to a vehicle that cannot finish while a vehicle that could finish waits (OPTIMIZER_QA Q12).
These policies estimate each vehicle's charging time by integrating its acceptance curve minute by minute under the
power it would actually share, put vehicles that can still finish first, and match power-hungry vehicles to strong
ports. They only reorder WAITING vehicles onto EMPTY ports of their zone (FR5: no preemption) and only read the online
dispatch observation (FR9: no unseen arrivals).

Pure: imports only src.models (ADR-019 optimizer boundary).
"""

from dataclasses import dataclass, field
from math import isfinite

from src.models.charging_physics import DCChargingModel, VehicleBatteryState
from src.models.scheduling.dispatch import DispatchObservation
from src.models.scheduling.observations import VehicleObservation

AC_TRANSITION_SOC = 0.8  # same linear pilot-taper premise as zones/ac_lp.py
VERSION = "0.1"


def linear_taper_kw(max_kw: float, soc: float) -> float:
    """Fallback acceptance: full power up to SOC 0.8, then linear down to 0 at SOC 1."""
    if soc <= AC_TRANSITION_SOC:
        return max_kw
    return max(0.0, max_kw * (1.0 - soc) / (1.0 - AC_TRANSITION_SOC))


def minutes_to_target(
    item: VehicleObservation,
    share_kw: float,
    efficiency: float,
    limit_minutes: int,
    model: DCChargingModel | None = None,
) -> tuple[float | None, float]:
    """Integrate charging 1 minute at a time. Returns (minutes or None if not reached within limit, kWh short at limit)."""
    v = item.vehicle
    stored = item.soc * v.battery_kwh
    target = v.target * v.battery_kwh
    if stored >= target - 1e-9:
        return 0.0, 0.0
    for minute in range(1, max(0, limit_minutes) + 1):
        soc = stored / v.battery_kwh
        if model is not None:
            accept = model.acceptance_kw(VehicleBatteryState(v.id, v.max_kw, v.battery_kwh, stored, target))
        else:
            accept = linear_taper_kw(v.max_kw, soc)
        kw = min(share_kw, v.max_kw, accept)
        if not isfinite(kw) or kw <= 0:
            break
        stored = min(target, stored + kw * efficiency / 60)
        if stored >= target - 1e-9:
            return float(minute), 0.0
    return None, max(0.0, target - stored)


@dataclass
class FeasibleDispatch:
    """`order` = "edf" (deadline) or "llf" (effective laxity). `zone_budget_kw`: default policy budget of the zone (share)."""

    order: str = "edf"
    zone_budget_kw: float | None = None
    match_power: bool = False
    dc_model: DCChargingModel | None = field(default=None, repr=False)
    version: str = VERSION

    def bind_charging_model(self, model: DCChargingModel | None) -> None:
        self.dc_model = model

    def __call__(self, observation: DispatchObservation) -> dict[str, str]:
        if not observation.empty_ports or not observation.waiting:
            return {}
        try:
            return self._dispatch(observation)
        except (ArithmeticError, ValueError, TypeError):
            # OV2-CONTRACT §6: classic ordering if the estimate fails.
            ordered = sorted(
                observation.waiting,
                key=lambda vid: (
                    observation.vehicles[vid].vehicle.departure,
                    observation.vehicles[vid].vehicle.arrival,
                    vid,
                ),
            )
            return dict(zip(observation.empty_ports, ordered))

    def _dispatch(self, observation: DispatchObservation) -> dict[str, str]:
        ports = list(observation.empty_ports)
        if self.match_power:
            ports.sort(key=lambda port: -observation.port_output_kw.get(port, 0.0))
        best_port_kw = max(observation.port_output_kw.get(port, 0.0) for port in ports)
        model = self.dc_model if observation.zone == "DC" else None
        charging = sum(
            1
            for row in observation.vehicles.values()
            if row.state == "CHARGING" and row.vehicle.zone == observation.zone
        )
        concurrent = charging + min(len(ports), len(observation.waiting))
        share = best_port_kw
        if self.zone_budget_kw is not None and concurrent:
            share = min(share, self.zone_budget_kw / concurrent)

        def key(vid: str) -> tuple:
            item = observation.vehicles[vid]
            v = item.vehicle
            left = v.departure - observation.minute
            minutes, short = minutes_to_target(item, share, observation.efficiency, left + 1, model)
            feasible = minutes is not None and minutes <= left
            if not feasible:
                return (1, short, v.arrival, vid)
            primary = v.departure if self.order == "edf" else left - minutes
            return (0, primary, v.arrival, vid)

        chosen = sorted(observation.waiting, key=key)[: len(ports)]
        if self.match_power and len(chosen) > 1:

            def demand(vid: str) -> float:
                item = observation.vehicles[vid]
                v = item.vehicle
                if model is not None:
                    state = VehicleBatteryState(
                        v.id, v.max_kw, v.battery_kwh, item.soc * v.battery_kwh, v.target * v.battery_kwh
                    )
                    return min(v.max_kw, model.acceptance_kw(state))
                return linear_taper_kw(v.max_kw, item.soc)

            chosen = sorted(chosen, key=lambda vid: (-demand(vid), vid))
        return dict(zip(ports, chosen))


def describe(dispatch: FeasibleDispatch) -> dict:
    return {
        "parameters": {
            "order": dispatch.order,
            "zone_budget_kw": dispatch.zone_budget_kw,
            "match_power": dispatch.match_power,
        },
        "version": dispatch.version,
        "time_estimate": "minute_integration_of_acceptance_under_shared_power",
        "fallback_acceptance": "linear_taper_above_soc_0.8",
    }


@dataclass
class LookaheadDispatch:
    """AC look-ahead port assignment over the vehicles already present (OV2-CONTRACT 1.1 §5.4).

    For each empty port, try each of the `candidates` most urgent waiting vehicles as the next plug, then complete a
    greedy port timeline for the other waiting vehicles (ports free when their occupant departs; AC keeps the port until
    the declared departure — PRD F14). Score = (vehicles finishing on time, energy delivered by deadline), compared
    lexicographically in `objective` order. Uses only vehicles visible in the online observation: no unseen arrivals.
    """

    candidates: int = 6
    objective: tuple[str, ...] = ("on_time", "energy")
    dc_model: DCChargingModel | None = field(default=None, repr=False)
    version: str = VERSION

    def bind_charging_model(self, model: DCChargingModel | None) -> None:
        self.dc_model = model

    def __call__(self, observation: DispatchObservation) -> dict[str, str]:
        if not observation.empty_ports or not observation.waiting:
            return {}
        try:
            return self._dispatch(observation)
        except (ArithmeticError, ValueError, TypeError):
            return FeasibleDispatch(order="edf")(observation)

    def _profile(self, observation, vid, port_kw):
        item = observation.vehicles[vid]
        v = item.vehicle
        left = v.departure - observation.minute
        minutes, _ = minutes_to_target(item, port_kw, observation.efficiency, left + 1, None)
        need = item.remaining_kwh
        rate = min(port_kw, v.max_kw) * observation.efficiency / 60  # optimistic kWh / minute for partial service
        return v.departure, (minutes if minutes is not None else float("inf")), need, rate

    def _timeline(self, now, free_at, profiles, order):
        """Greedy fill of the port timeline. Returns (on_time count, energy) of the vehicles in `order` candidates."""
        free = sorted(free_at)
        pool = dict(profiles)
        on_time, energy = 0, 0.0
        while pool and free:
            start = max(now, free.pop(0))
            alive = {vid: p for vid, p in pool.items() if p[0] > start}
            if not alive:
                break
            feasible = [vid for vid, p in alive.items() if start + p[1] <= p[0]]
            if order == "fedf" and feasible:
                vid = min(feasible, key=lambda x: (alive[x][0], x))
            else:
                vid = min(alive, key=lambda x: (alive[x][0], x))
            dep, minutes, need, rate = pool.pop(vid)
            if start + minutes <= dep:
                on_time += 1
                energy += need
            else:
                energy += min(need, rate * (dep - start))
            free.append(dep)
            free.sort()
        return on_time, energy

    def _score(self, value):
        on_time, energy = value
        parts = {"on_time": on_time, "energy": round(energy, 6)}
        return tuple(parts[k] for k in self.objective)

    def _dispatch(self, observation: DispatchObservation) -> dict[str, str]:
        now = observation.minute
        zone_ports = set(observation.port_output_kw)
        empty = list(observation.empty_ports)
        occupied_release = []
        for row in observation.vehicles.values():
            if row.state == "CHARGING" and row.connector in zone_ports:
                occupied_release.append(row.vehicle.departure)
        port_kw = max(observation.port_output_kw.get(p, 0.0) for p in empty)
        waiting = list(observation.waiting)
        profiles = {vid: self._profile(observation, vid, port_kw) for vid in waiting}
        plan: dict[str, str] = {}
        for port in empty:
            if not profiles:
                break
            ranked = sorted(profiles, key=lambda vid: (profiles[vid][0], vid))[: self.candidates]
            best, best_score = None, None
            for vid in ranked:
                rest = {k: p for k, p in profiles.items() if k != vid}
                dep, minutes, need, rate = profiles[vid]
                head = (1, need) if now + minutes <= dep else (0, min(need, rate * (dep - now)))
                frees = [*occupied_release, dep, *[now] * (len(empty) - len(plan) - 1)]
                for order in ("fedf", "edf"):
                    tail = self._timeline(now, frees, rest, order)
                    score = self._score((head[0] + tail[0], head[1] + tail[1]))
                    if best_score is None or score > best_score:
                        best, best_score = vid, score
            plan[port] = best
            occupied_release.append(profiles[best][0])
            profiles.pop(best)
        return plan
