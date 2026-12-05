"""RT3-CONTRACT 1.2 §5.5 (C3-3) / D-04: an INDETERMINATE admission is never a feasibility verdict — 503
admission_indeterminate + Retry-After, nothing committed.

Provenance: tests 1–3 ported from f6c109d tests/test_services/test_admission_indeterminate.py (sha256 26fe2b23a6ff6b42d698659d68113c7155ad1feb5c062b67a1da91c87dab1857); Retry-After
now comes from DomainError.retry_after (Showcase mechanism) instead of a special case in main.py. Tests 4–8 = PR-R3 adapter.
"""

import dataclasses

import pytest

from src.models.api import ErrorCode
from src.services import admission, charging_service, repository
from src.services.errors import DomainError
from tests.test_services.test_booking_concurrency import _request
from tests.test_services.test_booking_concurrency import live as live  # noqa: F401 (fixture)


@pytest.fixture
def indeterminate(monkeypatch):
    real = admission.evaluate

    async def evaluate(rt, candidate, *, exclude=None):
        result = await real(rt, candidate, exclude=exclude)
        return dataclasses.replace(
            result, validity=admission.VALIDITY_INDETERMINATE, indeterminate_reasons=("AC:time_limit",)
        )

    monkeypatch.setattr(admission, "evaluate", evaluate)


async def test_book_indeterminate_commits_nothing(live, indeterminate):  # noqa: F811
    with pytest.raises(DomainError) as err:
        await charging_service.book(_request(), "res-a")
    assert err.value.code == ErrorCode.ADMISSION_INDETERMINATE and err.value.http_status == 503
    assert err.value.retry_after == admission.ADMISSION_RETRY_AFTER_S
    assert not [b for b in repository.list_bookings() if b.resident_id == "res-a"]


def test_quote_indeterminate_is_not_infeasible(live, indeterminate):  # noqa: F811
    with pytest.raises(DomainError) as err:
        charging_service.quote(_request(), "res-a")
    assert err.value.code == ErrorCode.ADMISSION_INDETERMINATE


def test_http_mapping_has_retry_after():
    from uuid import uuid4

    from fastapi import APIRouter
    from fastapi.testclient import TestClient

    from src.main import app

    path = f"/__probe_indeterminate_{uuid4().hex}"
    probe = APIRouter()

    @probe.get(path)
    def boom():
        raise DomainError(ErrorCode.ADMISSION_INDETERMINATE, "x", retry_after=admission.ADMISSION_RETRY_AFTER_S)

    routes_before = list(app.router.routes)  # FastAPI ≥0.141 wraps an included router (no `.path` to filter on)
    app.include_router(probe)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            res = client.get(path)
    finally:
        app.router.routes[:] = routes_before
        app.openapi_schema = None  # drop a schema cached while the probe route was mounted
    assert res.status_code == 503 and res.json()["code"] == "admission_indeterminate"
    assert res.headers["Retry-After"] == str(admission.ADMISSION_RETRY_AFTER_S)


# ---- PR-R3 adapter ----------------------------------------------------------------------------------------------------


def test_exhausted_rollout_budget_is_indeterminate_on_the_real_path(live, monkeypatch):  # noqa: F811
    """No monkeypatched result: the real rollout stops at its computation budget and reports INDETERMINATE."""
    monkeypatch.setattr(admission, "ADMISSION_ROLLOUT_BUDGET_S", -1.0)
    with pytest.raises(DomainError) as err:
        charging_service.quote(_request(), "res-a")
    assert err.value.code == ErrorCode.ADMISSION_INDETERMINATE


def test_frozen_policy_quote_is_deterministic_and_states_no_simulation_assumption(live):  # noqa: F811
    proposal = charging_service.quote(_request(), "res-a")
    assert admission.SIMULATION_ASSUMPTION not in proposal.assumptions  # B0–M3b quote text unchanged


def test_only_deadline_policies_state_the_on_time_assumption():
    from src.optimizer.realtime_v3 import register_realtime_v3_policies, unregister_realtime_v3_policies

    assert not admission.assumes_on_time_decisions("M3a")
    register_realtime_v3_policies()
    try:
        assert admission.assumes_on_time_decisions("RT3-C2")
    finally:
        unregister_realtime_v3_policies()


async def test_what_if_runs_with_the_admission_compute_scale(monkeypatch):
    from src.models.scheduling import deadline as decision_deadline
    from src.services import solver

    seen = []

    async def fake(rt, candidate, *, exclude=None):
        seen.append((decision_deadline.compute_scale(), solver._priority.get()))
        return "ok"

    monkeypatch.setattr(admission, "_evaluate", fake)
    assert await admission.evaluate(None, None) == "ok"
    assert seen == [(admission.ADMISSION_COMPUTE_SCALE, solver.BACKGROUND)]
    assert decision_deadline.compute_scale() == 1.0  # live keeps 1.0


async def test_ai4_sandbox_branch_runs_without_a_wall_clock_deadline():
    """QA-R2-01: an AI-4 sandbox scheduler is a simulation (deterministic, independent of live load)."""
    from src.services import hybrid_planner
    from src.services.copilot import capture_atomic_snapshot
    from src.services.copilot.snapshot import build_sandbox_runtime
    from tests.test_services.test_counterfactual_foundation import _sim_runtime

    rt = _sim_runtime()
    fork = build_sandbox_runtime(await capture_atomic_snapshot(rt, horizon_minutes=3))
    assert fork.scheduler.deadline_mode == hybrid_planner.DEADLINE_MODE_SIMULATION
    assert rt.scheduler.deadline_mode == hybrid_planner.DEADLINE_MODE_LIVE
