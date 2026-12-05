# PROVENANCE: ported verbatim from src/models/scheduling/deadline.py @ f6c109d (sha256 5602a6ab105a79e0b505baf0dc06c53551a0243d0fdaaef3a66aece554b93501); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Decision deadline shared by every stage of one replan (RT3 DEADLINE_BUDGET_DESIGN.md).

One monotonic clock (`time.perf_counter`) for the whole pipeline. The scheduler activates a `DecisionDeadline` for
the duration of `plan()` (in the solver thread — contextvars do not cross `run_in_executor`, so it is set inside the
thread). Components that are deadline-aware read `remaining_s()`; components that are not (B0–M3b, OV2) ignore it,
so frozen behaviour is unchanged. `reserve_s` is kept back for consent repair, Physical Guard, Business Guard and the
safe fallback: a component must never plan to use it.

Pure stdlib core contract (src.models.scheduling, ADR-019): importable by optimizer algorithm packages and services.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

clock = time.perf_counter


@dataclass(frozen=True)
class DecisionDeadline:
    started: float  # clock() when the replan request was received (before the decision lock)
    deadline_s: float = 1.0
    reserve_s: float = 0.15

    def elapsed_s(self) -> float:
        return clock() - self.started

    def remaining_s(self) -> float:
        """Time a component may still spend (deadline minus reserve minus elapsed); can be negative."""
        return self.deadline_s - self.reserve_s - self.elapsed_s()

    def hard_remaining_s(self) -> float:
        """Time left until the hard deadline itself (used only by the final validation / fallback step)."""
        return self.deadline_s - self.elapsed_s()

    def expired(self) -> bool:
        return self.hard_remaining_s() <= 0


_current: ContextVar[DecisionDeadline | None] = ContextVar("chargepilot_decision_deadline", default=None)
# Remediation cycle 1 (D-02 / CE-003): t0 of the event being decided, per asyncio task / copied context — never a
# shared field. Set by control_loop.on_event BEFORE it waits for the decision lock; read by the scheduler in the solver
# thread (services/solver.run_async copies the caller's context into that thread).
_received_at: ContextVar[float | None] = ContextVar("chargepilot_decision_received_at", default=None)


# Cycle 3 (D-15): computation budget scale for wall-clock solver caps (LP time limit, look-ahead time cap). 1.0 = live (caps
# unchanged, bit-identical). Admission what-ifs run with a larger scale so a nominal (optimal) solve is not cut short by load;
# a cap still hit is reported by the scheduler (simulation_degraded ⇒ admission INDETERMINATE).
_compute_scale: ContextVar[float] = ContextVar("chargepilot_compute_scale", default=1.0)


def compute_scale() -> float:
    return _compute_scale.get()


@contextmanager
def scaled_compute(scale: float) -> Iterator[None]:
    token = _compute_scale.set(scale)
    try:
        yield
    finally:
        _compute_scale.reset(token)


def current() -> DecisionDeadline | None:
    return _current.get()


def received_at() -> float | None:
    """t0 (clock()) of the event whose decision runs in this context, or None outside an event."""
    return _received_at.get()


@contextmanager
def receiving(at: float | None = None) -> Iterator[float]:
    """Mark t0 of one event for the work this context runs until the block exits (does not leak to later work)."""
    stamp = clock() if at is None else at
    token = _received_at.set(stamp)
    try:
        yield stamp
    finally:
        _received_at.reset(token)


def remaining_s(default: float = float("inf")) -> float:
    deadline = _current.get()
    return default if deadline is None else deadline.remaining_s()


@contextmanager
def activate(deadline: DecisionDeadline | None) -> Iterator[DecisionDeadline | None]:
    token = _current.set(deadline)
    try:
        yield deadline
    finally:
        _current.reset(token)
