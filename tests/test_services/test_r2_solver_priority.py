# Provenance: tests 1-2 ported from ab4b16d research/realtime_v3/tests/test_solver_priority.py (sha256 1aa7811b77f2816ed3e2275b7b9bb12e8cf765241f422b1565a4c826d8297c3a);
# tests 3-5 = PR-R2 Showcase adapter (admission quote + AI-4 sandbox branches run as BACKGROUND).
"""Track G: single solver thread with LIVE-before-BACKGROUND ordering (no preemption, FIFO within a level)."""

import asyncio
import threading
import time

import pytest

from src.services import solver


def test_live_jumps_queued_background_jobs_and_runs_on_one_thread():
    order, threads = [], set()
    gate = threading.Event()

    def job(name, wait=False):
        threads.add(threading.get_ident())
        if wait:
            gate.wait(5)
        order.append(name)
        return name

    async def main():
        with solver.background():
            first = asyncio.ensure_future(solver.run_async(job, "bg-running", True))
            await asyncio.sleep(0.05)  # bg-running occupies the worker
            queued = [asyncio.ensure_future(solver.run_async(job, f"bg-{i}")) for i in range(3)]
        await asyncio.sleep(0.01)
        live = asyncio.ensure_future(solver.run_async(job, "live"))
        await asyncio.sleep(0.01)
        gate.set()
        return await asyncio.gather(first, *queued, live)

    results = asyncio.run(main())
    assert sorted(results) == sorted(["bg-running", "bg-0", "bg-1", "bg-2", "live"])
    assert order == ["bg-running", "live", "bg-0", "bg-1", "bg-2"]  # no preemption; live first; FIFO in a level
    assert len(threads) == 1  # HiGHS constraint: one solver thread


def test_exceptions_and_sync_run_and_reentrancy():
    def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        solver.run(boom)
    assert solver.run(lambda: solver.run(lambda: 7)) == 7  # re-entrant call from the solver thread itself
    with solver.background():
        assert solver.run(time.perf_counter) > 0
    assert solver._priority.get() == solver.LIVE  # context restored


def test_admission_evaluate_runs_as_background(monkeypatch):
    from src.services import admission

    seen = []

    async def fake(rt, candidate, *, exclude=None):
        seen.append(solver._priority.get())
        return "ok"

    monkeypatch.setattr(admission, "_evaluate", fake)
    assert asyncio.run(admission.evaluate(None, None)) == "ok"
    assert seen == [solver.BACKGROUND]
    assert solver._priority.get() == solver.LIVE


def test_ai4_sandbox_branch_runs_as_background(monkeypatch):
    from src.services.copilot import counterfactual

    seen = []

    async def fake(snapshot, **kwargs):
        seen.append(solver._priority.get())
        return "branch"

    monkeypatch.setattr(counterfactual, "_execute_branch", fake)
    assert asyncio.run(counterfactual.run_sandbox_branch(None)) == "branch"
    assert seen == [solver.BACKGROUND]


def test_live_decision_waits_for_at_most_the_inflight_background_solve():
    """A live job submitted behind N queued what-if solves runs right after the one in flight (not after all N)."""
    gate = threading.Event()
    order = []

    def job(name, wait=False):
        if wait:
            gate.wait(5)
        else:
            time.sleep(0.02)
        order.append(name)

    async def main():
        with solver.background():
            running = asyncio.ensure_future(solver.run_async(job, "bg-0", True))
            await asyncio.sleep(0.05)
            queued = [asyncio.ensure_future(solver.run_async(job, f"bg-{i}")) for i in range(1, 6)]
        await asyncio.sleep(0.01)
        live = asyncio.ensure_future(solver.run_async(job, "live"))
        await asyncio.sleep(0.01)
        gate.set()
        await asyncio.gather(running, *queued, live)

    asyncio.run(main())
    assert order.index("live") == 1
