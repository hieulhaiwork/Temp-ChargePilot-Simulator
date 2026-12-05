# Provenance: PR-R2 port of ab4b16d (as in f6c109d) src/services/solver.py, sha256 79ec3ceed999f1171bdc66b0c47a3cdafc53afc918a87e3484c96af9c85a7646.
# Showcase adapter: background() also wraps AI-4 sandbox branches (copilot/counterfactual.run_sandbox_branch).
"""Một thread DUY NHẤT cho mọi lần giải LP (scheduler.plan, quote what-if).

Vì sao tồn tại (lỗi đã tái hiện 2026-11-22, Windows + scipy 1.18 HiGHS): gọi linprog(method="highs") lần lượt từ
NHIỀU thread khác nhau (asyncio.to_thread / threadpool của FastAPI) làm process crash native (segfault) sau vài chục
lần giải; cùng khối lượng chạy trên một thread cố định thì không lỗi. Gom mọi lần giải về một worker thread vừa tránh
lỗi đó vừa giữ event loop không bị chặn (MT5, WebSocket).
"""

import asyncio
import contextvars
import heapq
import itertools
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from typing import TypeVar

T = TypeVar("T")

LIVE, BACKGROUND = 0, 1  # autonomous optimization Track G: live decisions run before what-if (admission) work
_priority: contextvars.ContextVar[int] = contextvars.ContextVar("chargepilot_solver_priority", default=LIVE)
_thread_ident: int | None = None


class _PriorityWorker:
    """ONE worker thread (HiGHS constraint above) with a priority queue: LIVE jobs before BACKGROUND, FIFO within a level.

    No preemption: a running job finishes first, so a live decision waits for at most ONE in-flight what-if solve instead
    of every queued one (G-admission probe: 3 concurrent quotes pushed live e2e to 814 ms). Order only — every job runs
    the same function on the same inputs, so no decision changes.
    """

    def __init__(self) -> None:
        self._heap: list = []
        self._seq = itertools.count()
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None

    def submit(self, fn: Callable, *args, priority: int = LIVE) -> Future:
        future: Future = Future()
        with self._cv:
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, name="lp-solver", daemon=True)
                self._thread.start()
            heapq.heappush(self._heap, (priority, next(self._seq), future, fn, args))
            self._cv.notify()
        return future

    def _loop(self) -> None:
        global _thread_ident
        _thread_ident = threading.get_ident()
        while True:
            with self._cv:
                while not self._heap:
                    self._cv.wait()
                _, _, future, fn, args = heapq.heappop(self._heap)
            if not future.set_running_or_notify_cancel():
                continue
            try:
                result = fn(*args)
            except BaseException as exc:  # noqa: BLE001 — delivered to the awaiting caller
                future.set_exception(exc)
            else:
                future.set_result(result)


_executor = _PriorityWorker()


@contextmanager
def background() -> Iterator[None]:
    """Solves started in this context (and tasks it spawns) queue behind live decisions (admission / quote what-if)."""
    token = _priority.set(BACKGROUND)
    try:
        yield
    finally:
        _priority.reset(token)


def run(fn: Callable[..., T], *args) -> T:  # noqa: UP047
    """Chạy đồng bộ trên thread solver (gọi từ code sync, vd router threadpool)."""
    if threading.get_ident() == _thread_ident:
        return fn(*args)  # đã ở thread solver — tránh tự chờ chính mình
    return _executor.submit(fn, *args, priority=_priority.get()).result()


async def run_async(fn: Callable[..., T], *args) -> T:  # noqa: UP047
    """Chạy trên thread solver mà không chặn event loop.

    Mang theo contextvars của người gọi (như `asyncio.to_thread`): mốc t0 của sự kiện (RT3 remediation D-02,
    `deadline.received_at`) đi theo đúng sự kiện đó vào thread solver, không qua trường dùng chung.
    """
    context = contextvars.copy_context()
    return await asyncio.wrap_future(_executor.submit(context.run, fn, *args, priority=_priority.get()))
