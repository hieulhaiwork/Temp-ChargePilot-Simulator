"""Regression test cho SimulationTraceObserver (G2):
- Có vs không có observer cho KPI nghiệp vụ giống hệt nhau (không thay đổi quyết định hay Guard).
- Ghi đủ `duration_hours * 60 + 1` frame (gồm cả frame kết thúc sau sim.step(1) cuối cùng).
- Observer chỉ nhận bản sao đọc-chỉ, không thể làm sai lệch trạng thái simulator.
"""

from collections.abc import Mapping

import pytest

from src.models.charging import Booking
from src.models.control import Role
from src.models.events import StationEvent
from src.models.simulation import SessionOutcome
from src.models.station import StationState
from src.services import catalog, simulation_service


class _RecordingObserver:
    def __init__(self) -> None:
        self.frames: list[tuple[int, StationState, tuple[StationEvent, ...]]] = []
        self.outcomes: tuple[SessionOutcome, ...] = ()

    def on_frame(
        self,
        minute: int,
        state: StationState,
        events: tuple[StationEvent, ...],
        bookings: Mapping[str, Booking],
    ) -> None:
        # Thử sửa bản sao local để đảm bảo không ảnh hưởng tới simulator
        state.available_power_kw = 0.0
        self.frames.append((minute, state, events))

    def on_complete(
        self,
        outcomes: tuple[SessionOutcome, ...],
        bookings: Mapping[str, Booking],
    ) -> None:
        self.outcomes = outcomes


def test_trace_observer_preserves_kpis_and_captures_final_frame() -> None:
    scenario = catalog.load_scenario("hybrid_evening").model_copy(update={"duration_hours": 4, "n_vehicles": 8})

    baseline = simulation_service.run_scenario(scenario, "M3b", strict_incidents=True)
    observer = _RecordingObserver()
    observed = simulation_service.run_scenario(scenario, "M3b", strict_incidents=True, trace_observer=observer)

    assert len(observer.frames) == scenario.duration_hours * 60 + 1
    assert observer.frames[0][0] == 0
    assert observer.frames[-1][0] == scenario.duration_hours * 60
    assert len(observer.outcomes) > 0

    # KPI nghiệp vụ phải trùng khớp tuyệt đối (bỏ qua replan_p95_seconds là số đo thời gian CPU)
    assert observed.kpis.on_time_rate == baseline.kpis.on_time_rate
    assert observed.kpis.wait_mean_minutes == baseline.kpis.wait_mean_minutes
    assert observed.kpis.wait_p90_minutes == baseline.kpis.wait_p90_minutes
    assert observed.kpis.energy_cost_vnd == baseline.kpis.energy_cost_vnd
    assert observed.kpis.delivered_energy_kwh == baseline.kpis.delivered_energy_kwh
    assert observed.kpis.unmet_energy_kwh == baseline.kpis.unmet_energy_kwh
    assert observed.kpis.peak_load_kw == baseline.kpis.peak_load_kw
    assert observed.kpis.power_limit_violations == baseline.kpis.power_limit_violations
    assert observed.kpis.blocked_commands == baseline.kpis.blocked_commands
    assert observed.violations == baseline.violations


@pytest.mark.asyncio
async def test_battle_trace_endpoint_enforces_operator_auth(client, as_role) -> None:
    payload = {"scenario_id": "hybrid_evening", "left_policy": "B0", "right_policy": "M3b", "n_vehicles": 8}

    unauth = await client.post("/api/v1/simulation/battle-trace", json=payload)
    assert unauth.status_code == 401

    as_role(Role.RESIDENT)
    forbidden = await client.post("/api/v1/simulation/battle-trace", json=payload)
    assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_battle_trace_endpoint_returns_s9_bundle_for_operator(client, as_role) -> None:
    as_role(Role.OPERATOR)
    resp = await client.post(
        "/api/v1/simulation/battle-trace",
        json={
            "scenario_id": "hybrid_evening",
            "left_policy": "B0",
            "right_policy": "M3b",
            "n_vehicles": 8,
            "extra_incidents": [
                {"at_minute": 60, "type": "power_limit_change", "new_power_limit_kw": 150.0},
            ],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    left = data["left"]
    right = data["right"]

    assert left["provenance"]["workloadHash"] == right["provenance"]["workloadHash"]
    assert left["provenance"]["scenarioHash"] == right["provenance"]["scenarioHash"]
    assert left["provenance"]["incidents"] == {"planned": 1, "applied": 1, "skipped": 0}
    assert right["provenance"]["incidents"] == {"planned": 1, "applied": 1, "skipped": 0}
    assert len(left["frames"]) == 1441
    assert len(right["frames"]) == 1441
    assert len(left["frames"][0]["bays"]) == 9
    assert len(right["frames"][0]["bays"]) == 9
    assert "servedCount" in right["finalKpis"]
    assert "onTimeCount" in right["finalKpis"]
    assert "totalFeasibleCount" in right["finalKpis"]
