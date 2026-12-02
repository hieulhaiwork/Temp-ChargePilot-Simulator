"""Màn S8 — mô phỏng kịch bản & đối chứng (F7, FR18, US8). Owner: TV1. Task: T3.4, T3.5."""

import asyncio
import functools
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from src.api.deps import OperatorUser
from src.models.api import SimulationRunRequest
from src.models.simulation import (
    BenchmarkReport,
    Incident,
    PolicyInfo,
    Scenario,
    ScheduledIncident,
    SimulationRunResult,
)
from src.services import catalog, demo_trace_service, simulation_service

router = APIRouter(prefix="/simulation", tags=["simulation"])


@router.get("/scenarios", response_model=list[Scenario])
async def scenarios(user: OperatorUser) -> list[Scenario]:
    """Dropdown "Kịch bản" ở S8 — nạp từ config/scenarios/*.yaml (chạy thật)."""
    return catalog.list_scenarios()


@router.post("/runs", response_model=SimulationRunResult, status_code=status.HTTP_201_CREATED)
async def run(body: SimulationRunRequest, user: OperatorUser) -> SimulationRunResult:
    """S8 nút "▶ Chạy" — một kịch bản × một chiến lược → bảng KPI."""
    try:
        scenario = catalog.load_scenario(body.scenario_id)
    except catalog.UnknownScenarioError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Không có kịch bản {body.scenario_id!r}") from None
    overrides = body.model_dump(include={"n_vehicles", "power_limit_kw", "seed"}, exclude_none=True)
    # Mô phỏng 24 h mất vài giây (LP mỗi bước) — chạy ở thread riêng để không chặn event loop / WebSocket.
    # policy_id luôn có sau validate (client cũ gửi strategy ⇒ policy_id = strategy.value).
    return await asyncio.to_thread(
        functools.partial(
            simulation_service.run_scenario,
            scenario.model_copy(update=overrides),
            body.strategy or body.policy_id,
            strict_incidents=bool(body.strict_incidents),
        )
    )


@router.get("/policies", response_model=list[PolicyInfo])
async def policies(user: OperatorUser) -> list[PolicyInfo]:
    """Policy hợp lệ của Planning Core — đọc từ registry (cùng nguồn với runtime / benchmark), không chép tay."""
    return simulation_service.list_policies()


@router.post("/incidents", status_code=202)
async def inject_incident(body: Incident, user: OperatorUser) -> dict[str, str]:
    """US6 — bơm sự cố (trụ hỏng / nguồn giảm) vào simulator đang chạy để demo trực tiếp."""
    await simulation_service.inject_incident(body)
    return {"status": "accepted"}


@router.get("/benchmark", response_model=BenchmarkReport)
async def benchmark(user: OperatorUser) -> BenchmarkReport:
    """US8 — bảng B0 / M2b / M3a / M3b của baseline có version hiện hành; `source` ghi nguồn + version + điều kiện đo."""
    return simulation_service.latest_benchmark()


class CustomHeroBookingSpec(BaseModel):
    """Đơn đặt lịch thật của cư dân vừa book qua AI Agent để đưa trực tiếp vào bãi 3D Battle Mode."""

    vehicle_model: str = "VF8_NEW_2026"
    soc_now: int = Field(default=30, ge=5, le=95)
    soc_target: int = Field(default=80, ge=10, le=100)
    zone: str = "AC"
    arrival_minute: int = Field(default=720, ge=0, le=1380)
    deadline_minute: int = Field(default=960, ge=30, le=1440)
    display_name: str = "Xe của bạn"


class DemoBattleTraceRequest(BaseModel):
    """Yêu cầu chạy mô phỏng Battle Mode biệt lập (S9 · 9 cổng) cho nút Trigger sự cố & sang ngày mới trên `/demo`."""

    scenario_id: str = "hybrid_evening"
    left_policy: str = "B0"
    right_policy: str = "M3b"
    n_vehicles: int = Field(default=36, ge=8, le=60)
    seed: int | None = Field(default=None, ge=1, le=999_999)
    extra_incidents: list[ScheduledIncident] = Field(default_factory=list)
    add_urgent_dc_at_minute: int | None = Field(default=None, ge=0, le=1350)
    custom_hero: CustomHeroBookingSpec | None = None


@router.post("/battle-trace")
async def demo_battle_trace(body: DemoBattleTraceRequest, user: OperatorUser) -> dict[str, Any]:
    """Chạy cặp policy trên runtime mô phỏng biệt lập (không tác động live runtime) để trigger sự cố trực tiếp."""
    try:
        return await asyncio.to_thread(
            functools.partial(
                demo_trace_service.build_battle_comparison_bundle,
                body.scenario_id,
                body.left_policy,
                body.right_policy,
                n_vehicles=body.n_vehicles,
                seed=body.seed,
                extra_incidents=body.extra_incidents or None,
                add_urgent_dc_at_minute=body.add_urgent_dc_at_minute,
                custom_hero=body.custom_hero.model_dump() if body.custom_hero else None,
            )
        )
    except catalog.UnknownScenarioError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Không có kịch bản {body.scenario_id!r}") from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from None
