"""Battle catalog and versioned benchmark evidence for Operator."""

from fastapi import APIRouter

from src.api.deps import OperatorUser
from src.config import get_settings
from src.models.simulation import BenchmarkReport, PolicyInfo, Scenario, ScenarioPurpose
from src.services import catalog, simulation_service
from src.services.policy_display import battle_catalog, parse_allowlist
from src.services.runtime import primary_policy_id, primary_station_profile_id

router = APIRouter(prefix="/simulation", tags=["simulation"])


@router.get("/scenarios", response_model=list[Scenario])
async def scenarios(user: OperatorUser) -> list[Scenario]:
    """Kịch bản đối chứng của profile đang dùng."""
    return catalog.list_scenarios(primary_station_profile_id(), ScenarioPurpose.BATTLE)


@router.get("/policies", response_model=list[PolicyInfo])
async def policies(user: OperatorUser) -> list[PolicyInfo]:
    """Policy hợp lệ của Planning Core — đọc từ registry (cùng nguồn với runtime / benchmark), không chép tay.
    Product Polish: lọc theo BATTLE_POLICY_IDS (rỗng = tất cả) và gắn display_name; policy Live luôn có mặt."""
    allowlist = parse_allowlist(get_settings().battle_policy_ids)
    return battle_catalog(simulation_service.list_policies(primary_policy_id()), allowlist)


@router.get("/benchmark", response_model=BenchmarkReport)
async def benchmark(user: OperatorUser) -> BenchmarkReport:
    """US8 — bảng B0 / M2b / M3a / M3b của baseline có version hiện hành; `source` ghi nguồn + version + điều kiện đo."""
    return simulation_service.latest_benchmark()
