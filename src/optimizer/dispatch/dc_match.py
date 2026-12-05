# PROVENANCE: ported verbatim from src/optimizer/dispatch/dc_match.py @ f6c109d (sha256 01f3c10b05f05ef6f42f5a1845a2d09f320b2ceb487dcc69a4e2a4e7f1820250); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""DC effective-laxity dispatch with cabinet-aware vehicle-port matching (RT3, ALGORITHM_DESIGN.md §5).

Ordering is `dc_elf` (OV2-CONTRACT §5.2: vehicles that can still finish first, by effective laxity with taper and
shared power). What changes is the matching of the chosen vehicles to empty nozzles: two nozzles of one DC cabinet
share the cabinet output, so a nozzle whose partner already draws power cannot give a new vehicle its full port power.
Each chosen vehicle (largest power demand first) takes the empty nozzle with the most power still available on its
cabinet: min(port kW, cabinet output - expected draw of vehicles already on that cabinet). Ties keep kernel port order.

The cabinet of a port is read from the kernel's port naming `"<cabinet id>/P<n>"` (src/simulator/core/queue.py);
an unknown port is treated as its own cabinet (no sharing), which reproduces `dc_elf` matching.
Pure: imports src.models only.
"""

from dataclasses import dataclass, field

from src.models.charging_physics import DCChargingModel, VehicleBatteryState
from src.models.scheduling.dispatch import DispatchObservation

from .feasibility import FeasibleDispatch, linear_taper_kw

VERSION = "0.1"


@dataclass
class CabinetAwareDispatch:
    zone_budget_kw: float | None = None
    cabinet_kw: dict = field(default_factory=dict)  # cabinet id -> output limit kW (scenario, static)
    dc_model: DCChargingModel | None = field(default=None, repr=False)
    version: str = VERSION

    def __post_init__(self) -> None:
        self._order = FeasibleDispatch(order="llf", zone_budget_kw=self.zone_budget_kw, match_power=True)
        self.last_stats: dict = {}

    def bind_charging_model(self, model: DCChargingModel | None) -> None:
        self.dc_model = model
        self._order.bind_charging_model(model)

    def _demand(self, observation, vid) -> float:
        item = observation.vehicles[vid]
        v = item.vehicle
        if self.dc_model is not None and observation.zone == "DC":
            state = VehicleBatteryState(
                v.id, v.max_kw, v.battery_kwh, item.soc * v.battery_kwh, v.target * v.battery_kwh
            )
            return min(v.max_kw, self.dc_model.acceptance_kw(state))
        return linear_taper_kw(v.max_kw, item.soc)

    @staticmethod
    def _cabinet(port: str) -> str:
        return port.split("/P")[0] if "/P" in port else port

    def __call__(self, observation: DispatchObservation) -> dict[str, str]:
        self.last_stats = {}
        base = self._order(observation)  # port -> vehicle (dc_elf), sorted strong ports / high demand first
        if len(base) <= 1 or not self.cabinet_kw:
            return base
        try:
            draw: dict[str, float] = {}
            for row in observation.vehicles.values():
                if row.state == "CHARGING" and row.connector in observation.port_output_kw:
                    cab = self._cabinet(row.connector)
                    draw[cab] = draw.get(cab, 0.0) + self._demand(observation, row.vehicle.id)
            chosen = sorted(base.values(), key=lambda vid: (-self._demand(observation, vid), vid))
            free = [p for p in observation.empty_ports if p in base]
            plan = {}
            for vid in chosen:

                def available(port):
                    cab = self._cabinet(port)
                    cap = self.cabinet_kw.get(cab, float("inf"))
                    return min(observation.port_output_kw.get(port, 0.0), cap - draw.get(cab, 0.0))

                port = max(free, key=lambda p: (available(p), -free.index(p)))
                plan[port] = vid
                free.remove(port)
                cab = self._cabinet(port)
                draw[cab] = draw.get(cab, 0.0) + self._demand(observation, vid)
            self.last_stats["rematched"] = int(plan != base)
            return plan
        except (ArithmeticError, ValueError, TypeError):
            return base


def describe(dispatch: CabinetAwareDispatch) -> dict:
    return {
        "parameters": {"zone_budget_kw": dispatch.zone_budget_kw, "cabinet_kw": dict(dispatch.cabinet_kw)},
        "version": dispatch.version,
        "ordering": "dc_elf",
        "matching": "largest_demand_to_most_available_cabinet_power",
    }
