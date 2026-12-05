# PROVENANCE: ported verbatim from src/optimizer/zones/rolling_lp_rt.py @ f6c109d (sha256 7c2e227964ffa327a08bd7b2473f8ed927738e06000297dbddfe952b6231d08d); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""Deadline-aware wrapper of the frozen DC rolling LP (RT3). Same model / objective as `rolling_lp`; only the solver
time limit is min(configured limit, deadline_share x remaining pipeline budget). No budget => Equal Share at once.

Remediation cycle 1 (D-01 / CE-002): the time limit is derived only when there is work to plan, and it is always
>= MIN_SOLVER_S (never zero / negative), so every branch is defined for any remaining budget, including an expired one:

| zone has candidates | solver budget left              | result                                                  |
|---------------------|---------------------------------|---------------------------------------------------------|
| no                  | any (also <= 0, also no limit)  | frozen `rolling_lp` "not_needed" (no solver call)       |
| yes                 | < MIN_SOLVER_S (also <= 0)      | Equal Share, `deadline_budget_exhausted`                |
| yes                 | >= MIN_SOLVER_S                 | frozen `rolling_lp` with time_limit = min(config, left) |
"""

import math
from dataclasses import dataclass, replace
from typing import ClassVar

from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.observations import SchedulingObservation
from src.models.scheduling.optimization import PowerProposal

from .equal_share import zone_equal_share
from .rolling_lp import LPConfig, RollingHorizonLP

VERSION = "0.1"
MIN_SOLVER_S = 0.005


@dataclass(frozen=True)
class DeadlineRollingLP:
    config: LPConfig = LPConfig()
    deadline_share: float = 0.8
    uses_online_interval: ClassVar[bool] = True

    def solver_budget_s(self) -> float:
        """Share of the remaining decision budget the solver may use; inf without an active deadline, never NaN."""
        left = decision_deadline.remaining_s() * self.deadline_share
        return 0.0 if math.isnan(left) else left

    def __call__(self, observation: SchedulingObservation, zone: str, budget_kw: float) -> PowerProposal:
        if not observation.candidates:
            # Nothing to plan: same answer as the frozen LP, which returns before any solver call (no time limit used).
            return RollingHorizonLP(self.config)(observation, zone, budget_kw)
        left = self.solver_budget_s()
        if left < MIN_SOLVER_S:
            return PowerProposal(
                zone_equal_share(observation, zone, budget_kw),
                {
                    "solver_status": "deadline_budget_exhausted",
                    "fallback_reason": "deadline_budget_exhausted",
                    "fallback_optimizer": "equal_share",
                    "solver_plan_rejected": False,
                    "projected_shortfall_kwh": None,
                    "planning_interval_minutes": observation.interval_minutes,
                },
            )
        limit = self.config.time_limit_s * decision_deadline.compute_scale()
        cfg = (
            self.config
            if limit == self.config.time_limit_s and left >= limit
            else replace(self.config, time_limit_s=min(limit, left))
        )
        return RollingHorizonLP(cfg)(observation, zone, budget_kw)
