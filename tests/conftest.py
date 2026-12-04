"""Shared fixtures — mock LLM qua injection, KHÔNG gọi API thật.

Vì sao tồn tại: graph v2 nhận reason_fn/generate_fn injectable nên test
không cần monkeypatch ChatOpenAI — mock đúng tầng (tại seam), phần graph
được test thật 100%.
"""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from src.llm_chat.graph import build_graph
from src.llm_chat.schemas import AgentDecision, FinalAnswer
from src.models.station import Tariff
from src.services import catalog

CATALOG_FIXTURES = Path(__file__).parent / "fixtures" / "catalog"


class ScriptedReasoner:
    """Reason giả định — phát lần lượt các decision cho sẵn, đếm số lần gọi."""

    def __init__(self, decisions: list[AgentDecision]):
        self.decisions = list(decisions)
        self.calls = 0

    async def __call__(self, state) -> AgentDecision:
        self.calls += 1
        if not self.decisions:
            raise AssertionError("ScriptedReasoner hết decision — graph loop nhiều hơn dự kiến")
        return self.decisions.pop(0)


class AlwaysToolReasoner:
    """Luôn đòi gọi tool — dùng test escape hatch max_iterations."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, state) -> AgentDecision:
        self.calls += 1
        return AgentDecision(
            thought=f"vòng {self.calls}: vẫn cần thêm dữ kiện",
            action="tool",
            tool_name="search_knowledge",
            tool_args={"query": state.get("query", "")},
            enough_data=False,
        )


async def fake_generate(state, partial: bool = False) -> FinalAnswer:
    """Generate giả định — gói tool trace + human decisions vào câu trả lời."""
    trace = state.get("tool_trace", [])
    outputs = "; ".join(f"{t['tool']}={t['output']}" for t in trace) or "no-tools"
    humans = "; ".join(f"human:{h['decision']}" for h in state.get("human_decisions", [])) or "human:none"
    return FinalAnswer(
        answer=f"FAKE ANSWER for {state.get('query', '')!r}. tools: {outputs}. {humans}.",
        confidence=0.9,
        used_tools=[t["tool"] for t in trace],
    )


@pytest.fixture(scope="session", autouse=True)
def _dispose_test_database():
    """One real migrated PostgreSQL schema per pytest process/worker."""
    import os

    from scripts.pg_test_schema import isolated_schema
    from src.services import repository

    with isolated_schema(os.environ["G7_TEST_SCHEMA"], migrate=True):
        try:
            yield
        finally:
            repository.dispose()


@pytest.fixture
def fresh_pg_url():
    """A new disposable schema for migration/owner-claim tests."""
    from scripts.pg_test_schema import isolated_schema

    with isolated_schema() as url:
        yield url


@pytest.fixture
def synthetic_vehicle_catalog(monkeypatch):
    """Add DEMO-60 at the catalog read seam for this test's runtime and graph."""
    from src.services import runtime

    read_yaml = catalog._read_yaml
    vehicle_path = catalog.CONFIG_DIR / "vehicles.yaml"
    synthetic = read_yaml(CATALOG_FIXTURES / "demo-60.v1.yaml")

    def read_with_synthetic(path):
        data = read_yaml(path)
        if path == vehicle_path:
            data["vehicles"].append(synthetic)
        return data

    runtime.reset_runtime()
    catalog.load_vehicle_catalog.cache_clear()
    catalog.load_demo_personas.cache_clear()
    try:
        with monkeypatch.context() as scoped:
            scoped.setattr(catalog, "_read_yaml", read_with_synthetic)
            yield
    finally:
        runtime.reset_runtime()
        catalog.load_vehicle_catalog.cache_clear()
        catalog.load_demo_personas.cache_clear()


@pytest.fixture
def synthetic_tariff() -> Tariff:
    path = CATALOG_FIXTURES / "tariff-tou.v1.yaml"
    return Tariff.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@pytest.fixture(autouse=True)
def _fresh_runtime():
    """Runtime live (trạm giả lập trong RAM + handler event bus) dựng lại cho từng test — không rò trạng thái."""
    from src.services import runtime

    runtime.reset_runtime()
    yield
    runtime.reset_runtime()


@pytest.fixture(autouse=True)
def _isolate_login_rate_limits():
    from src.api.auth import reset_login_rate_limits

    reset_login_rate_limits()
    yield
    reset_login_rate_limits()


@pytest.fixture
def clean_db():
    """Xoá sạch dữ liệu nghiệp vụ trước test (schema giữ nguyên) — test repository / luồng cần DB trống."""
    from src.db import session as db_session
    from src.db.base import Base
    from src.services import repository

    repository.init()
    with db_session.session_scope() as s:
        for table in reversed(Base.metadata.sorted_tables):
            s.execute(table.delete())
    yield


@pytest.fixture
def as_role():
    """Giả lập user đã đăng nhập (auth thật là T1.7) — dọn override sau mỗi test."""
    from src.api.deps import get_current_user
    from src.models.api import UserProfile

    def _login(role, user_id: str | None = None) -> UserProfile:
        user = UserProfile(user_id=user_id or f"{role}-1", role=role, display_name="Test")
        app.dependency_overrides[get_current_user] = lambda: user
        return user

    yield _login
    app.dependency_overrides.pop(get_current_user, None)


@pytest_asyncio.fixture
async def client():
    """Async HTTP client for testing API endpoints."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
def mock_llm():
    """Mock LLM to avoid calling OpenAI during tests."""
    mock = AsyncMock()
    mock.ainvoke.return_value = AsyncMock(content="Mocked LLM response")
    return mock


def make_test_graph(reasoner, max_iterations: int = 8, checkpointer=None):
    """Build graph với LLM giả — helper dùng chung các test agent."""
    return build_graph(
        reason_fn=reasoner,
        generate_fn=fake_generate,
        max_iterations=max_iterations,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
    )


# Import cuối file để tránh circular import khi conftest được load sớm.
from src.main import app  # noqa: E402
