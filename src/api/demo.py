"""Operator-only replay endpoint for the opt-in local demo backend."""

from os import getenv
from subprocess import SubprocessError
from threading import Lock
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from src.api.deps import OperatorUser
from src.config import get_settings
from src.models.api import ErrorResponse
from src.models.simulation import ScheduledIncident
from src.services.demo_scenario import DemoReplaySpec, run_demo_battle, trace_revision
from src.services.simulation_service import InvalidIncidentError

router = APIRouter(prefix="/demo", tags=["demo"])
_run_slot = Lock()


class DemoTraceResponse(BaseModel):
    schemaVersion: Literal["2"]
    scenarioName: str
    tariff: dict[str, str | bool]
    provenance: dict[str, Any]
    frames: list[dict[str, Any]]
    finalKpis: dict[str, int | float | None]


class DemoBattleResponse(BaseModel):
    scenarioId: Literal["hybrid_evening", "hybrid_power_drop"]
    scenarioName: str
    revision: int
    seed: int
    incidents: list[ScheduledIncident]
    left: DemoTraceResponse
    right: DemoTraceResponse


def require_demo_backend() -> None:
    if get_settings().app_env == "production" or getenv("CHARGEPILOT_DEMO_ENABLED") != "1":
        raise HTTPException(404, "Máy chủ chưa bật demo biệt lập")


@router.post("/replay", response_model=DemoBattleResponse, responses={429: {"model": ErrorResponse}})
def replay(body: DemoReplaySpec, user: OperatorUser, response: Response) -> dict:
    require_demo_backend()
    if not _run_slot.acquire(blocking=False):
        raise HTTPException(429, "Một lượt tính replay đang chạy", headers={"Retry-After": "2"})
    try:
        result = run_demo_battle(body, trace_revision(), source_kind="recomputed_replay")
    except (ValueError, InvalidIncidentError) as exc:
        raise HTTPException(422, "Thông số kịch bản demo không hợp lệ") from exc
    except (OSError, SubprocessError) as exc:
        raise HTTPException(503, "Máy chủ demo thiếu thông tin phiên bản mã") from exc
    finally:
        _run_slot.release()
    response.headers["Cache-Control"] = "no-store"
    return result
