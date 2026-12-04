"""Shared fixtures — mock LLM qua injection, KHÔNG gọi API thật.

Vì sao tồn tại: graph v2 nhận reason_fn/generate_fn injectable nên test
không cần monkeypatch ChatOpenAI — mock đúng tầng (tại seam), phần graph
được test thật 100%.
"""

from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from eval.vehicle_catalog_fixtures import historical_catalog, historical_tariff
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


@pytest.fixture(scope="session")
def legacy_run_scope(_dispose_test_database):
    """An explicitly scoped, synthetic-only regression run; no product catalog or credentials."""
    import os

    from sqlalchemy import text

    from src.db.session import make_engine
    from src.models.run import RunScope

    url = os.environ["DATABASE_URL"]
    engine = make_engine(url, dedicated=True)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(current_schema()::text, 701019))"))
        scope = RunScope("legacy-test", "fixture-owner", connection.scalar(text("SELECT pg_backend_pid()")))
        connection.commit()
        yield url, scope
    engine.dispose()


@pytest.fixture(autouse=True)
def _bind_legacy_run_scope(legacy_run_scope, monkeypatch):
    """Legacy suites can lazily reinitialize their fixture repository, never a product DB."""
    from sqlalchemy import text

    from src.config import get_settings
    from src.db.session import make_engine, postgresql_url
    from src.services import repository

    url, fixture_scope = legacy_run_scope
    original = repository.init

    def setup(database_url=None, *, scope=None):
        target = database_url if database_url is not None else get_settings().database_url
        if scope is None and postgresql_url(target) == postgresql_url(url):
            engine = make_engine(url, dedicated=True)
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO runs (run_id,single_use_slot,owner_fence,status,created_at) "
                            "VALUES (:id,1,:fence,'active',now()) ON CONFLICT (run_id) DO NOTHING"
                        ),
                        {"id": fixture_scope.run_id, "fence": fixture_scope.owner_fence},
                    )
            finally:
                engine.dispose()
            scope = fixture_scope
        original(target, scope=scope)

    monkeypatch.setattr(repository, "init", setup)


@pytest.fixture
def fresh_pg_url():
    """A new disposable schema for migration/owner-claim tests."""
    from scripts.pg_test_schema import isolated_schema

    with isolated_schema() as url:
        yield url


@pytest.fixture
def product_vehicle_catalog(fresh_pg_url, monkeypatch, request):
    from alembic import command

    from scripts.pg_test_schema import alembic_config
    from scripts.seed_catalog import load_manifest, load_tariff_manifest
    from src.config import get_settings
    from src.services import repository
    from tests.factories import NOW

    options = parse_qs(urlparse(fresh_pg_url).query)["options"][0]
    monkeypatch.setenv("G7_TEST_SCHEMA", options.removeprefix("-csearch_path="))
    monkeypatch.setenv("DATABASE_URL", fresh_pg_url)
    get_settings.cache_clear()
    command.upgrade(alembic_config(fresh_pg_url), "head")
    repository.seed_vehicle_catalog(fresh_pg_url, load_manifest(), test_schema=True)
    repository.publish_tariff_version(fresh_pg_url, load_tariff_manifest(), test_schema=True)
    claim = repository.claim_interactive_run(
        fresh_pg_url, "catalog-test", reference_at=getattr(request, "param", NOW), test_schema=True
    )
    claim.activate()
    catalog.attach_run_catalog(claim.snapshot)
    catalog.attach_run_tariff(claim.tariff)
    try:
        repository.init(fresh_pg_url, scope=claim.scope)
        yield claim, fresh_pg_url
    finally:
        repository.dispose()
        catalog.detach_run_tariff(claim.tariff)
        catalog.detach_run_catalog(claim.snapshot)
        claim.close(failed=False)
        get_settings.cache_clear()


@pytest.fixture
def synthetic_vehicle_catalog():
    """Use the historical catalog plus DEMO-60 for this FR3 or chat regression."""
    with catalog.vehicle_catalog_fixture(historical_catalog(synthetic=True)):
        yield


@pytest.fixture(autouse=True)
def _legacy_test_catalog(request):
    """Existing regression inputs keep legacy identifiers. Product tests bind an actual PostgreSQL run."""
    if "product_vehicle_catalog" in request.fixturenames:
        yield
        return
    with catalog.vehicle_catalog_fixture(historical_catalog()), catalog.tariff_fixture(historical_tariff()):
        yield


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
    repository.init()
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
