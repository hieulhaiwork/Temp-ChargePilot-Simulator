"""On-demand independent Battle execution for Operator comparison (Product Finalization G4).

Runs two fresh, isolated memory runtimes (via `simulation_service.run_scenario`) with identical
station config, Battle scenario, tariff, start timestamp, and workload, differing only in policy.
Never reads or mutates Primary Live Runtime state, Live DB, Live WebSocket, or Live clock holds,
and never invokes AI-1, AI-4, or any LLM.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models.simulation import ScenarioPurpose
from src.services import catalog, hybrid_planner, runtime, simulation_service, solver
from src.services.demo_trace_service import DemoTraceCollector, TraceRevision


class BattleValidationError(ValueError):
    """Raised when a Battle request references invalid or incompatible policies/scenarios."""


class BattleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scenario_id: str = Field(min_length=1, max_length=64)
    left_policy_id: str = Field(min_length=1, max_length=64)
    right_policy_id: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_distinct_policies(self) -> BattleRequest:
        if self.left_policy_id == self.right_policy_id:
            raise ValueError("Hai policy đối chứng phải khác nhau")
        return self


def _validate_policy_for_station(policy_id: str, config, profile_id: str) -> None:
    if not hybrid_planner.is_registered(policy_id):
        raise BattleValidationError(f"Policy chưa được đăng ký trong registry: {policy_id!r}")
    params = runtime.policy_parameters(config, policy_id)
    dc_model = config.planning.dc_charging_model if config.planning is not None else None
    try:
        hybrid_planner.validate_planning_config(
            policy_id,
            params or None,
            dc_model,
            profile_id=profile_id,
            station_config=config,
        )
    except ValueError as exc:
        raise BattleValidationError(f"Policy {policy_id!r} không tương thích với trạm {profile_id!r}: {exc}") from exc


def run_battle(request: BattleRequest, revision: TraceRevision) -> dict:
    """Execute two independent Battle simulations on identical inputs for the active station profile."""
    profile_id = runtime.primary_station_profile_id()
    config = runtime.primary_station_config()
    scenario = catalog.load_scenario(request.scenario_id, profile_id, ScenarioPurpose.BATTLE)
    catalog.validate_scenario(scenario, config)
    _validate_policy_for_station(request.left_policy_id, config, profile_id)
    _validate_policy_for_station(request.right_policy_id, config, profile_id)

    tariff = catalog.load_tariff().model_copy(deep=True)
    start = datetime.combine(
        getattr(tariff, "reference_date", None) or simulation_service.SIM_DATE,
        scenario.start_time,
        tzinfo=ZoneInfo(config.timezone),
    )
    workload = tuple(simulation_service.generate_bookings(scenario, config, start))
    scene_bays = {connector.connector_id: connector.bay_id or connector.connector_id for connector in config.connectors}

    bundles: list[dict] = []
    for policy_id in (request.left_policy_id, request.right_policy_id):
        run_config = config.model_copy(deep=True)
        run_tariff = tariff.model_copy(deep=True)
        run_scenario = scenario.model_copy(deep=True)
        run_workload = tuple(booking.model_copy(deep=True) for booking in workload)
        observer = DemoTraceCollector(
            run_scenario,
            policy_id,
            run_config,
            run_tariff,
            scene_bays,
            profile_id=profile_id,
            revision=revision,
            source_kind="battle",
        )
        with solver.background():
            simulation_service.run_scenario(
                run_scenario,
                policy_id,
                strict_incidents=True,
                trace_observer=observer,
                station_config=run_config,
                workload=run_workload,
                station_profile_id=profile_id,
                scenario_purpose=ScenarioPurpose.BATTLE,
                tariff=run_tariff,
            )
        if observer.bundle is None:
            raise RuntimeError(f"Battle runner chưa hoàn tất trace cho policy {policy_id!r}")
        bundles.append(observer.bundle)

    left, right = bundles
    lp, rp = left["provenance"], right["provenance"]
    shared_fields = (
        "profileId",
        "scenarioId",
        "seed",
        "scenarioHash",
        "workloadHash",
        "physicalWorkloadHash",
        "catalogContentHash",
        "catalogManifestHash",
        "dcProvider",
        "stationConfigHash",
        "tariffHash",
        "horizonMinutes",
    )
    if any(lp[field] != rp[field] for field in shared_fields):
        raise RuntimeError("Hai lượt Battle không khớp provenance đầu vào chung")

    return {
        "sourceKind": "battle",
        "stationProfileId": profile_id,
        "scenarioId": scenario.scenario_id,
        "scenarioName": scenario.name,
        "scenarioDescription": scenario.description,
        "scenarioStartIso": start.isoformat(),
        "seed": scenario.seed,
        "horizonMinutes": scenario.duration_hours * 60,
        "incidents": [incident.model_dump(mode="json") for incident in scenario.incidents],
        "left": left,
        "right": right,
    }
