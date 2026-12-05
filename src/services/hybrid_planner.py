"""Bộ lập lịch backend: Planning Core của `StationKernel` + bước nghiệp vụ consent (ADR-019 Phase 3).

Không còn bản chép của `HybridSimulator.step`: `decide()` gọi `kernel.propose` (dispatch → coordinator → optimizer →
Physical Guard, cùng code với simulator standalone) trên trạm đang chạy, rồi áp consent cư dân và `kernel.approve`
(plan bị consent chỉnh phải qua lại CÙNG Physical Guard). Kết quả thành `SchedulePlan`; lệnh vẫn đi `diff_commands` →
`guard/dispatcher.py` (7 luật Business Guard + HITL, ADR-002) trước khi tới trạm. Admission (quote / booking) gọi
CÙNG `decide()` trên bản fork của trạm (`services/admission.py`).

Chọn thuật toán: bảng `POLICIES` của `src/optimizer/registry.py`, dựng bằng `resolve_algorithms`, gắn vào kernel của
trạm qua `HybridStation.configure` (một policy cho mỗi runtime).

[GIẢ ĐỊNH] / khác biệt đã biết so với HybridSimulator.run() (docs/refactor/PHASE3_DESIGN.md §2–§3):
  - Interval quyết định = tới mốc boundary kế tiếp (xe đến / rời, rút DC, đổi giá TOU), trần
    `optimizer.planning_step_minutes`; vật lý 1'. Simulator standalone (tương thích) dùng trần `timestep`, vật lý = interval.
  - Biểu giá TOU snapshot của backend đổi sang `Tariff` của simulator cho 48 giờ tới.
  - Lệnh vượt consent vẫn bị `guard/approval.py` giữ lại chờ duyệt như mọi chiến lược.
"""

import logging
import math
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from zoneinfo import ZoneInfo

from src.guard.physical import guard as physical_guard
from src.guard.physical import validate_budgets
from src.models.charging import PowerSlot, SchedulePlan, SessionPlan, StrategyName
from src.models.control import COMMAND_QUANTUM_KW, encode_setpoint_kw
from src.models.decisions import ApprovedDecision, ReasonCode
from src.models.physical_constraints import TOL, ConstraintViolationError, valid_kw
from src.models.physical_limits import effective_limits
from src.models.planning import PlanningContext
from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.observations import Candidate
from src.models.simulation_core import Scenario as SimScenario
from src.models.simulation_core import Tariff as SimTariff
from src.models.station import StationConfig, TariffSnapshot, WeeklyTariff
from src.optimizer import registry
from src.optimizer.coordination.fixed_budget import FixedBudgetCoordinator
from src.optimizer.registry import POLICIES as REGISTRY_POLICIES
from src.simulator.core.algorithms import DC_MODELS, Algorithms, algorithm_labels, resolve_algorithms
from src.simulator.hybrid_station import build_station_scenario

logger = logging.getLogger(__name__)

# Một nguồn policy: src/optimizer/registry.py POLICIES (ADR-019) — (dispatch DC, optimizer AC, optimizer DC, coordinator).
# Backend chỉ ánh xạ mã chiến lược sang khoá registry; không chép bảng.
POLICIES: Mapping[StrategyName, tuple[str, str, str, str]] = {
    strategy: REGISTRY_POLICIES[strategy.value]
    for strategy in (StrategyName.SIM_B0, StrategyName.SIM_M2B, StrategyName.SIM_M3A, StrategyName.SIM_M3B)
}
SIMULATOR_STRATEGIES = frozenset(POLICIES)
POWER_TOL_KW = 0.01  # Shared planning/dispatch deadband; unchanged for ordinary commands.
POLICY_VERSION = "1"  # B0 / M2b / M3a / M3b đóng băng (registry.POLICIES)
TARIFF_HORIZON_HOURS = 48
# Thành phần policy (khoá `planning.parameters` của station.yaml) → trường selection của resolve_algorithms.
_COMPONENT_FIELDS = ("dispatch_dc", "optimizer_ac", "optimizer_dc", "coordinator")

# Id policy: StrategyName cho B0 / M2b / M3a / M3b (tương thích client / payload cũ), chuỗi cho policy đăng ký mới.
PolicyRef = StrategyName | str


def policy_key(name: PolicyRef) -> str:
    """Id registry của một policy (StrategyName là StrEnum: giá trị = id)."""
    return name.value if isinstance(name, StrategyName) else str(name)


def as_policy_ref(policy_id: PolicyRef) -> PolicyRef:
    """Id registry → StrategyName nếu có trong enum cũ, không thì giữ nguyên chuỗi (policy mới)."""
    if isinstance(policy_id, StrategyName):
        return policy_id
    try:
        return StrategyName(policy_id)
    except ValueError:
        return policy_id


def is_registered(name: PolicyRef) -> bool:
    """Policy có trong registry không — tra thẳng `registry.POLICIES`, không có danh sách cứng (Final Review 4.1)."""
    return policy_key(name) in registry.POLICIES


def selection(
    strategy: PolicyRef, parameters: Mapping[str, Mapping] | None = None, dc_charging_model: str | None = None
) -> dict:
    """Selection cho `resolve_algorithms` từ policy đã đăng ký. Thiếu `parameters` / DC model = như cũ."""
    chosen = dict(zip(_COMPONENT_FIELDS, registry.POLICIES[policy_key(strategy)], strict=True))
    for component, params in (parameters or {}).items():
        if component not in _COMPONENT_FIELDS:
            raise ValueError(f"Thành phần policy không hợp lệ: {component!r}")
        chosen[component] = {"name": chosen[component], "parameters": dict(params)}
    dispatch = {"DC": chosen["dispatch_dc"]}
    ac_dispatch = registry.POLICY_AC_DISPATCH.get(policy_key(strategy), "fifo")
    if ac_dispatch != "fifo":  # OV2-CONTRACT §2.1: B0–M3b không có khoá ⇒ selection giữ nguyên từng byte
        dispatch["AC"] = ac_dispatch
    result = {
        "dispatch": dispatch,
        "optimizers": {"AC": chosen["optimizer_ac"], "DC": chosen["optimizer_dc"]},
        "coordinator": chosen["coordinator"],
    }
    if dc_charging_model is not None:
        result["dc_charging_model"] = dc_charging_model
    return result


def _validate_fixed_output_kw(
    output_kw: Mapping[str, float],
    scenario: SimScenario,
    *,
    ctx: str,
    component: str,
    algo_name: str,
) -> None:
    """Kiểm tra coordinator.output_kw theo đúng giới hạn vật lý của FixedBudget/FixedShareCoordinator."""
    limits = effective_limits(scenario, scenario.start)
    expected_zones = limits.zone_output_kw
    missing = sorted(set(expected_zones) - set(output_kw))
    extra = sorted(set(output_kw) - set(expected_zones))
    if missing or extra:
        details = []
        if missing:
            details.append(f"thiếu zone {', '.join(missing)}")
        if extra:
            details.append(f"dư zone {', '.join(extra)}")
        raise ValueError(f"{ctx}: Tham số không hợp lệ cho {component} ({algo_name}): output_kw ({'; '.join(details)})")
    for zone, kw in output_kw.items():
        upper = expected_zones[zone]
        if not valid_kw(kw, upper):
            raise ValueError(
                f"{ctx}: Tham số không hợp lệ cho {component} ({algo_name}): "
                f"output_kw[{zone!r}]={kw!r} phải là số thực hữu hạn trong [0, {upper}]"
            )


def validate_planning_config(
    policy_id: PolicyRef,
    parameters: Mapping[str, Mapping] | None = None,
    dc_charging_model: str | None = None,
    *,
    profile_id: str | None = None,
    version: str | None = None,
    station_config: StationConfig | None = None,
) -> None:
    """Kiểm tra policy, version, DC charging model và tham số lập lịch thuần dữ liệu/registry."""
    key = policy_key(policy_id)
    ctx = f"Station profile {profile_id!r}, policy {key!r}" if profile_id else f"Policy {key!r}"
    try:
        spec = registry.policy_spec(key)
    except registry.UnknownPolicyError as exc:
        raise ValueError(f"{ctx}: Policy {key!r} không có trong registry") from exc
    if version is not None and version != spec.version:
        raise ValueError(f"{ctx}: planning.version={version!r} không khớp version đăng ký của {key}: {spec.version!r}")
    if dc_charging_model is not None and dc_charging_model not in DC_MODELS:
        raise ValueError(f"{ctx}: Unknown dc_charging_model: {dc_charging_model!r}. Available: {', '.join(DC_MODELS)}")
    component_tables = {
        "dispatch_dc": (registry.DISPATCH, spec.dispatch_dc),
        "optimizer_ac": (registry.OPTIMIZERS, spec.optimizer_ac),
        "optimizer_dc": (registry.OPTIMIZERS, spec.optimizer_dc),
        "coordinator": (registry.COORDINATORS, spec.coordinator),
    }
    supplied = parameters or {}
    for component in supplied:
        if component not in component_tables:
            raise ValueError(f"{ctx}: Thành phần policy không hợp lệ: {component!r}")
    scenario = build_station_scenario(station_config) if station_config is not None else None
    for component, (table, algo_name) in component_tables.items():
        if algo_name not in table:
            raise ValueError(f"{ctx}: Thuật toán {algo_name!r} của {component} chưa đăng ký")
        raw_params = supplied.get(component)
        if raw_params is not None and not isinstance(raw_params, Mapping):
            raise ValueError(f"{ctx}: Tham số của {component} ({algo_name}) phải là mapping")
        params = dict(raw_params or {})
        entry = table[algo_name]
        unknown = sorted(set(params) - set(entry.parameters))
        if unknown:
            raise ValueError(f"{ctx}: Tham số không hợp lệ cho {component} ({algo_name}): {', '.join(unknown)}")
        if entry.configure is not None and (params or scenario is not None):
            if scenario is None:
                raise ValueError(f"{ctx}: Thiếu station_config để kiểm tra tham số cho {component} ({algo_name})")
            try:
                built, _ = entry.configure(params, scenario)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{ctx}: Tham số không hợp lệ cho {component} ({algo_name}): {exc}") from exc
            if component == "coordinator" and isinstance(built, FixedBudgetCoordinator) and built.output_kw is not None:
                _validate_fixed_output_kw(built.output_kw, scenario, ctx=ctx, component=component, algo_name=algo_name)


DECISION_DEADLINE_S = 1.0  # RT3 hard decision deadline (task requirement), monotonic clock
DECISION_RESERVE_S = 0.15  # kept back for consent repair, Physical / Business Guard and the safe fallback
DECISION_APPLY_MARGIN_S = 0.05  # a plan approved later than deadline - margin is not applied


FALLBACK_SAFE = "safe"
FALLBACK_B0_INCUMBENT = "b0_incumbent"
# RT3-CONTRACT 1.1 §5.3 decision classes (scheduler view; the e2e view adds event-level classes in control_loop).
DECISION_OPTIMIZED_ON_TIME = "optimized_on_time"  # tier 1 approved before the hard deadline
DECISION_OPTIMIZED_LATE = "optimized_late"  # tier 1 approved, but the plan returned after the hard deadline
DECISION_FALLBACK_ON_TIME = "fallback_on_time"  # tier 2 (Fallback E) approved before the hard deadline
DECISION_FALLBACK_LATE = "fallback_late"  # tier 2 / 3 used after the deadline was already missed — NOT on time
DECISION_EMERGENCY_ZERO = "emergency_zero"  # tier 3: zero-power safe schedule (no safe power plan could be set up)


def _fallback_class(kind: str, late: bool) -> str:
    if kind == "safe_zero":
        return DECISION_EMERGENCY_ZERO
    return DECISION_FALLBACK_LATE if late else DECISION_FALLBACK_ON_TIME


# Recovery semantics of Fallback E (remediation cycle 3, ADR-022 draft — NEEDS_APPROVAL):
#   "recovery" (default): tier 2 is ALWAYS attempted on the current snapshot (built under the station lock, so never stale),
#     whatever the time left and whether B0 cost samples exist; a plan finished after the deadline is applied and labelled
#     fallback_late (never on time). Tier 3 only when no safe power plan exists (B0 failure / Physical Guard rejection);
#     tier 3 retries after EMERGENCY_RETRY_MINUTES. Within the interval the last tier-1 plan committed to, and while the
#     source / faults are unchanged, that plan is held (re-validated by Physical Guard on the current snapshot) instead of
#     switching to B0 (hysteresis, D-17).
#   "deadline_bounded": RT3-CONTRACT 1.1 behaviour of `8cf95f7` (rollback switch; D-14 reproduces).
# Deadline mode (cycle 3, D-15): "live" = wall-clock RT3 deadline; "simulation" = admission fork — no wall-clock
# deadline (queue wait of the shared solver thread must not change a what-if answer); decisions whose result depended on
# a wall-clock solver cap are counted in `simulation_degraded` (admission marks the result INDETERMINATE).
DEADLINE_MODE_LIVE = "live"
DEADLINE_MODE_SIMULATION = "simulation"
TIME_DEPENDENT_REASONS = frozenset({"time_limit", "deadline_budget_exhausted"})
RECOVERY_MODE_RECOVERY = "recovery"
RECOVERY_MODE_DEADLINE_BOUNDED = "deadline_bounded"
EMERGENCY_RETRY_MINUTES = 1
HOLD_EXTENSION_MAX_MINUTES = 15

FALLBACK_COST_WINDOW = 16
FALLBACK_COST_DEFAULT_S = 0.005  # before any sample; a late result is reported (deadline.fallback_late), never hidden
FALLBACK_FLOOR_S = 0.005


class DeadlineExceededError(ConstraintViolationError):
    """RT3: the decision could not be validated within the deadline; the safe schedule is used instead.

    `stage`: where the deadline was found exhausted — "before_plan" (queue / lock wait used it up) or "before_approve".
    """

    def __init__(self, message: str, *, stage: str = "before_approve") -> None:
        super().__init__(message)
        self.stage = stage


class SimulatorScheduler:
    """Scheduler (`src/models/planning.py`) cho mọi policy của registry. `station` trả HybridStation đang chạy.

    `name`: StrategyName (B0 / M2b / M3a / M3b) hoặc id chuỗi của policy đăng ký mới (`registry.register_policy`).
    `parameters`: tham số theo thành phần (khối `planning.parameters` của station.yaml); None = như registry.
    """

    def __init__(
        self,
        name: PolicyRef,
        station: Callable[[], object],
        algorithms: Algorithms | None = None,
        *,
        parameters: Mapping[str, Mapping] | None = None,
    ) -> None:
        if not is_registered(name):
            raise ValueError(f"Không phải policy đã đăng ký trong registry: {name!r}")
        self.name = as_policy_ref(name)
        self.policy_id = policy_key(self.name)
        self.policy_version = registry.policy_spec(self.policy_id).version
        self.parameters = dict(parameters or {})
        self._station = station
        self._algorithms: Algorithms | None = algorithms
        self.metadata: dict = {}
        self.last_diagnostics: dict = {}
        self.last_approved: ApprovedDecision | None = None
        self.last_terminal_setpoints: dict[str, float] = {}
        # RT3 (realtime-v3 DEADLINE_BUDGET_DESIGN): every policy gets a DecisionDeadline; only policies in
        # registry.DEADLINE_POLICIES enforce it (B0–M3b / OV2 components ignore it ⇒ unchanged behaviour).
        # t0 comes from the event's own context (`deadline.received_at()`, stamped by control_loop.on_event before the
        # decision lock — remediation D-02). `decision_received_at` is an optional one-shot EARLIER anchor (callers /
        # harnesses that know the request arrived before on_event); plan() uses the earliest anchor, so it can only
        # tighten the deadline, never hide waiting time. control_loop no longer writes it.
        self.decision_received_at: float | None = None
        self.deadline_s = DECISION_DEADLINE_S
        self.deadline_reserve_s = DECISION_RESERVE_S
        # Deadline fallback mode (RT3-CONTRACT 1.1 §5.3, ADR-021): "b0_incumbent" = Fallback E, DEFAULT for RT3 policies
        # (tier 2; tier 3 = zero-power safe schedule) · "safe" = contract 1.0 behaviour (rollback switch). Only policies in
        # registry.DEADLINE_POLICIES ever reach the deadline path, so B0–M3b / OV2 are unaffected by this attribute.
        self.deadline_fallback = FALLBACK_B0_INCUMBENT
        self.fallback_retry_minutes = 5
        self.fallback_recovery = RECOVERY_MODE_RECOVERY
        self.emergency_retry_minutes = EMERGENCY_RETRY_MINUTES
        self._held: dict | None = None  # last tier-1 plan, for the hold path of Fallback E (recovery mode)
        self.deadline_mode = DEADLINE_MODE_LIVE
        self.simulation_degraded: dict[str, int] = {}
        self._approve_ms: float | None = None
        # Fallback E time budget: (re)build / approve the B0 plan only if the hard time left >= 2 x the slowest of the
        # last FALLBACK_COST_WINDOW measured B0 builds + FALLBACK_FLOOR_S (FALLBACK_COST_DEFAULT_S before any sample).
        self._b0_costs: deque[float] = deque(maxlen=FALLBACK_COST_WINDOW)
        self.fallback_stats: dict[str, int] = {}
        self._b0_algorithms: Algorithms | None = None
        self._incumbent = None
        self.coalesce_mode = "auto"
        self.configure(station())

    def algorithms(self, station=None) -> Algorithms:
        if self._algorithms is None:
            station = station or self._station()
            dc_name = getattr(station, "dc_model_name", None)
            self._algorithms, self.metadata = resolve_algorithms(
                selection(self.name, self.parameters, dc_name), station.scenario, f"backend:{self.policy_id}"
            )
            if dc_name is not None:
                # DC model của trạm (provider xe đến động) là bản chạy vật lý; algorithms trỏ CÙNG đối tượng đó.
                self._algorithms = replace(self._algorithms, dc_charging_model=station.adapter.dc_model)
            bind_dispatch_models(self._algorithms)
        return self._algorithms

    def coalesces_replans(self) -> bool:
        """Track C: merge replans of events waiting for the decision lock. "auto" = RT3 deadline policies only, so
        B0–M3b / OV2 runtime behaviour is unchanged; "on" / "off" for experiments."""
        if self.coalesce_mode == "auto":
            return self.policy_id in registry.DEADLINE_POLICIES
        return self.coalesce_mode == "on"

    def configure(self, station) -> None:
        """Gắn policy vào kernel của trạm (giữ qua reset). Fork của admission mang theo cấu hình này."""
        station.configure(self.algorithms(station), self.policy_id, self.policy_version)

    def decide(self, station, ctx: PlanningContext) -> ApprovedDecision:
        """propose (Planning Core) → consent (nghiệp vụ) → approve (Physical Guard lại nếu bị chỉnh). Gọi dưới khoá trạm."""
        kernel = station.kernel
        if kernel.algorithms is not self.algorithms(station):
            self.configure(station)
        horizon = max(
            (int((b.request.deadline - ctx.now).total_seconds() // 60) + 1 for b in ctx.bookings),
            default=0,
        )
        scenario = replace(
            kernel.scenario, tariff=_sim_tariff(ctx.tariff, ctx.now, kernel.now, horizon_minutes=horizon)
        )
        proposal = kernel.propose(scenario=scenario)
        forced = _start_minimums(ctx, proposal.observation, proposal.interval_minutes)
        # PR-O3 (OV2 step 1, 3668231): an AC optimizer that `accepts_minimums` solves the consent lower bounds inside
        # its LP; every other optimizer (B0–M3b) keeps the repair path unchanged.
        setpoints, consent_mode, zone_diagnostics = proposal.setpoints_kw, "repair", dict(proposal.diagnostics)
        ac_optimizer = kernel.algorithms.optimizers.get("AC")
        if getattr(ac_optimizer, "accepts_minimums", False):
            setpoints, forced, consent_mode, ac_diagnostics = _integrated_consent(ctx, proposal, ac_optimizer, forced)
            if ac_diagnostics is not None:
                zone_diagnostics["AC"] = ac_diagnostics
        fitted = _fit_with_minimums(
            setpoints, forced, proposal.candidates, proposal.budgets.output_kw, proposal.effective_limits
        )
        active = decision_deadline.current()
        if (
            active is not None
            and self.policy_id in registry.DEADLINE_POLICIES
            and active.hard_remaining_s() < DECISION_APPLY_MARGIN_S
        ):
            # Too late to validate and send safely: do not apply a late plan (kernel not mutated: propose is pure).
            raise DeadlineExceededError(
                f"decision at {active.elapsed_s() * 1000:.0f} ms (deadline {active.deadline_s * 1000:.0f} ms)"
            )
        approve_started = decision_deadline.clock()
        approved = kernel.approve(proposal, fitted, adjustments=forced)
        self._approve_ms = round((decision_deadline.clock() - approve_started) * 1000, 3)
        self.last_diagnostics = {
            "policy": {"id": proposal.policy_id, "version": proposal.policy_version},
            "state_version": proposal.state_version,
            "interval_minutes": proposal.interval_minutes,
            "planning_interval_minutes": proposal.planning_interval_minutes,
            "budgets_kw": dict(proposal.budgets.output_kw),
            "consent_forced_start_kw": forced,
            "consent_mode": consent_mode,
            "reason_codes": list(approved.reason_codes),
            **zone_diagnostics,
        }
        return approved

    def plan(self, ctx: PlanningContext) -> SchedulePlan:
        started = time.perf_counter()
        station = self._station()
        fallback = ctx.config.optimizer.planning_step_minutes
        simulated = self.deadline_mode == DEADLINE_MODE_SIMULATION
        anchors = [a for a in (decision_deadline.received_at(), self.decision_received_at) if a is not None]
        if simulated:
            anchors = []  # a fork has no wall-clock event time: its queue wait is not part of the simulated decision
        self.decision_received_at = None
        entered = decision_deadline.clock()  # one monotonic clock for t0, stages and the deadline itself
        anchor = min(anchors) if anchors else entered
        deadline = decision_deadline.DecisionDeadline(anchor, self.deadline_s, self.deadline_reserve_s)
        enforced = not simulated and self.policy_id in registry.DEADLINE_POLICIES
        timing = {
            "anchor": "event" if anchors else "plan_start",
            "received_to_plan_ms": round((entered - anchor) * 1000, 3),
        }
        # Giữ khoá trạm suốt lúc đọc: plan() chạy trên thread solver, request khác có thể step() trạm cùng lúc.
        with station.lock, decision_deadline.activate(None if simulated else deadline):
            timing["station_lock_ms"] = round((decision_deadline.clock() - entered) * 1000, 3)
            self.last_approved = None
            self.last_terminal_setpoints = {}
            try:
                if enforced and deadline.hard_remaining_s() < DECISION_APPLY_MARGIN_S:
                    # Already too late before any optimisation (queue / lock / CPU stall): do not spend more time on a
                    # plan that could not be applied — go to the safe schedule now (remediation D-03, early exit).
                    raise DeadlineExceededError(
                        f"deadline exhausted before planning: {deadline.elapsed_s() * 1000:.0f} ms "
                        f"(deadline {deadline.deadline_s * 1000:.0f} ms)",
                        stage="before_plan",
                    )
                self._incumbent = None
                if enforced and self.deadline_fallback == FALLBACK_B0_INCUMBENT:
                    timing["incumbent_ms"] = self._build_incumbent(station, ctx)
                approved = self.decide(station, ctx)
                self.last_diagnostics["deadline"] = {
                    "elapsed_ms": round(deadline.elapsed_s() * 1000, 3),
                    "deadline_ms": self.deadline_s * 1000,
                    "enforced": enforced,
                    "approve_ms": self._approve_ms,
                    **({"mode": DEADLINE_MODE_SIMULATION} if simulated else {}),
                    **timing,
                }
                if enforced:
                    self.last_diagnostics["deadline"]["decision_class"] = (
                        DECISION_OPTIMIZED_LATE if deadline.expired() else DECISION_OPTIMIZED_ON_TIME
                    )
                self.last_approved = approved  # DecisionTrace backend (services/decision_trace.py)
                if enforced:
                    self._remember_optimized(station, approved, ctx)
                if simulated and self.policy_id in registry.DEADLINE_POLICIES:
                    # RT3 only: frozen B0–M3b / OV2 admission keeps its previous behaviour (their fixed solver time limits
                    # are a pre-existing, unscaled wall-clock dependency — not changed here; see DEFECT_REGISTER N3-4).
                    self._count_time_dependent(station)
                assignments = dict(approved.proposal.assignments)
                setpoints = dict(approved.setpoints_kw)
                interval = approved.proposal.interval_minutes
                self._set_terminal_setpoints(station, approved)
            except DeadlineExceededError as exc:
                assignments, setpoints, interval = self._deadline_fallback(
                    station, ctx, fallback, deadline, exc, timing
                )
            except ConstraintViolationError:
                # REJECTED_BEFORE_APPLY: không cấp điện mới, giữ gán cổng hiện tại (lịch an toàn 0 kW).
                logger.exception("%s: Physical Guard từ chối đề xuất — lịch an toàn (0 kW)", self.policy_id)
                self.last_diagnostics = {"reason_codes": [ReasonCode.REJECTED_BEFORE_APPLY]}
                assignments, setpoints, interval = self.safe_schedule(station, ctx, fallback)
            except Exception as raw:
                if not enforced or self.fallback_recovery != RECOVERY_MODE_RECOVERY:
                    raise
                # D-16: any other tier-1 failure of an RT3 policy takes the same tiered fallback, labelled "exception".
                logger.exception("%s: tier-1 failure — Fallback E", self.policy_id)
                exc = DeadlineExceededError(f"tier-1 failure: {type(raw).__name__}: {raw}", stage="exception")
                assignments, setpoints, interval = self._deadline_fallback(
                    station, ctx, fallback, deadline, exc, timing
                )
            queue = [b for b in ctx.state.queue if b not in assignments.values()]
            return _to_plan(self, ctx, station, assignments, setpoints, queue, interval, started)

    def _set_terminal_setpoints(self, station, approved: ApprovedDecision) -> None:
        """SAFE-1 terminal setpoints (VinFast DC) + PR-SAFE-1b exact completing setpoints of an approved decision.

        Used by tier 1 and by Fallback E (QA-R1-03), so a fallback interval does not bring back the stranded tail.
        """
        self.last_terminal_setpoints = {}
        if station.dc_model_name == "vinfast_profiles_v0_1":
            self.last_terminal_setpoints = _terminal_setpoints(approved)
        # PR-SAFE-1b: an approved setpoint that completes its vehicle within this interval is sent exactly as
        # approved — rounding it down to the command quantum would strand the remainder past the interval (A0
        # only finished it through a stale setpoint above the plan). Never above the Guard-approved value.
        if EXACT_COMPLETING:
            for vid, kw in _completing_setpoints(approved).items():
                self.last_terminal_setpoints.setdefault(vid, kw)
        if self.last_terminal_setpoints:
            self.last_diagnostics["terminal_setpoints_kw"] = dict(self.last_terminal_setpoints)

    def _count_time_dependent(self, station) -> None:
        """Simulation mode: did this decision depend on a wall-clock solver cap (LP time limit, look-ahead stop)?"""
        reasons = []
        for zone in ("AC", "DC"):
            diag = self.last_diagnostics.get(zone)
            if isinstance(diag, Mapping) and diag.get("fallback_reason") in TIME_DEPENDENT_REASONS:
                reasons.append(f"{zone}:{diag['fallback_reason']}")
        for zone, dispatch in station.kernel.algorithms.dispatch.items():
            stats = getattr(dispatch, "last_stats", None) or {}
            if stats.get("stopped_early"):
                reasons.append(f"{zone}:dispatch_stopped_early")
        for reason in reasons:
            self.simulation_degraded[reason] = self.simulation_degraded.get(reason, 0) + 1
        if reasons:
            self.simulation_degraded["decisions"] = self.simulation_degraded.get("decisions", 0) + 1

    def _deadline_fallback(self, station, ctx, fallback: int, deadline, exc: DeadlineExceededError, timing: dict):
        """RT3: same safe schedule as REJECTED_BEFORE_APPLY; counted separately (deadline fallback)."""
        logger.warning("%s: deadline fallback — %s", self.policy_id, exc)
        self.last_terminal_setpoints = {}  # tier-1 values (if any) belong to a plan that is not applied
        fallback_started = decision_deadline.clock()
        expired_on_entry = deadline.expired()
        kind, reason_codes, approved_fb = "safe_zero", [ReasonCode.REJECTED_BEFORE_APPLY], None
        if self.deadline_fallback == FALLBACK_B0_INCUMBENT:
            kind, approved_fb, (assignments, setpoints, interval) = self._fallback_e(station, ctx, fallback)
            if approved_fb is not None:
                self.last_approved = approved_fb
                reason_codes = list(approved_fb.reason_codes)
        else:
            assignments, setpoints, interval = self.safe_schedule(station, ctx, fallback)
        self.fallback_stats[kind] = self.fallback_stats.get(kind, 0) + 1
        late = deadline.expired()
        if late:
            self.fallback_stats["late"] = self.fallback_stats.get("late", 0) + 1
        done = decision_deadline.clock()
        self.last_diagnostics = {
            "reason_codes": reason_codes,
            "deadline": {
                "elapsed_ms": round(deadline.elapsed_s() * 1000, 3),
                "deadline_ms": self.deadline_s * 1000,
                "enforced": self.policy_id in registry.DEADLINE_POLICIES,
                "fallback": True,
                "fallback_stage": exc.stage,
                "fallback_kind": kind,
                "fallback_ms": round((done - fallback_started) * 1000, 3),
                "fallback_late": late,
                "decision_class": _fallback_class(kind, late),
                # Recovery metrics, separate from the deadline metric (cycle 3): a deadline already expired on entry
                # is never on time; `service` says whether power continues (recovery) or not (emergency).
                "expired_before_fallback": expired_on_entry,
                "service": "emergency" if kind == "safe_zero" else "recovery",
                "recovery_mode": self.fallback_recovery,
                **timing,
            },
        }
        if approved_fb is not None:
            self._set_terminal_setpoints(station, approved_fb)
        return assignments, setpoints, interval

    def safe_schedule(self, station, ctx: PlanningContext, interval: int) -> tuple[dict, dict, int]:
        """Lịch an toàn (REJECTED_BEFORE_APPLY / deadline): không gán cổng mới, 0 kW mọi xe, quyết định lại sau `interval`.

        Hành vi đã có từ trước (không đổi trong remediation); tách thành method để so sánh phương án fallback
        (FALLBACK_DESIGN_COMPARISON.md) mà không sửa `plan()`. Thay đổi hành vi này cần ADR + phê duyệt.
        """
        station.kernel.next_decision_minute = station.kernel.now + interval
        return {}, {}, interval

    # ---- Fallback E (RT3-CONTRACT 1.1 §5.3, ADR-021; approved by the supervisor 2026-11-28, DR-01) -------------------
    # Tier 2 of three: a frozen-B0 proposal (FIFO over vehicles WAITING in the zone queue onto EMPTY ports + Equal Share
    # + fixed budgets) + the same consent repair as a normal decision, built on the SAME snapshot at the start of the
    # decision. On a deadline miss only Physical Guard + approve remain; the resulting plan then goes through the same
    # command filters (pending approval / safety hold / rejected consent) and Business Guard as any decision. Stale
    # (state_version moved) => rebuilt if the measured budget allows; otherwise / on any failure => tier 3 (zero power).
    def _fallback_algorithms_b0(self, station) -> Algorithms:
        if self._b0_algorithms is None:
            dc_name = getattr(station, "dc_model_name", None)
            self._b0_algorithms, _ = resolve_algorithms(selection("B0", None, dc_name), station.scenario, "fallback:B0")
            if dc_name is not None:
                self._b0_algorithms = replace(self._b0_algorithms, dc_charging_model=station.adapter.dc_model)
        return self._b0_algorithms

    def fallback_labels(self) -> dict | None:
        """PR-A1 (QA-A1-01): component labels of the B0 algorithms behind a Fallback E plan (None before any use)."""
        return algorithm_labels(self._b0_algorithms) if self._b0_algorithms is not None else None

    def _b0_proposal(self, station, ctx: PlanningContext):
        """Pure: B0 propose + consent repair on the live kernel (algorithms swapped then restored; no approve)."""
        kernel = station.kernel
        saved = kernel.algorithms
        kernel.algorithms = self._fallback_algorithms_b0(station)
        try:
            proposal = kernel.propose(
                scenario=replace(kernel.scenario, tariff=_sim_tariff(ctx.tariff, ctx.now, kernel.now))
            )
        finally:
            kernel.algorithms = saved
        forced = _start_minimums(ctx, proposal.observation, proposal.interval_minutes)
        fitted = _fit_with_minimums(
            proposal.setpoints_kw, forced, proposal.candidates, proposal.budgets.output_kw, proposal.effective_limits
        )
        return proposal, fitted, forced

    def _build_incumbent(self, station, ctx: PlanningContext) -> float:
        """Build the B0 incumbent unless the remaining budget is below `incumbent_min_remaining_s`. Returns its ms."""
        started = decision_deadline.clock()
        if not self._fallback_time_left():
            self.fallback_stats["incumbent_skipped"] = self.fallback_stats.get("incumbent_skipped", 0) + 1
            return 0.0
        try:
            self._incumbent = self._timed_b0(station, ctx)
        except Exception:  # an incumbent is optional; the main decision and the safe schedule remain
            logger.exception("%s: B0 incumbent failed — fallback E degrades to the safe schedule", self.policy_id)
            self._incumbent = None
        return round((decision_deadline.clock() - started) * 1000, 3)

    def _timed_b0(self, station, ctx: PlanningContext):
        started = decision_deadline.clock()
        prepared = self._b0_proposal(station, ctx)
        self._b0_costs.append(decision_deadline.clock() - started)
        return prepared

    def _fallback_need_s(self) -> float:
        """2 x median of recent B0 build times + floor. Median, not max: one CPU-stall outlier must not disable the
        fallback for the rest of the day (NR-07: with max + no new samples while skipping, E stuck at 0 kW)."""
        if not self._b0_costs:
            return 2 * FALLBACK_COST_DEFAULT_S + FALLBACK_FLOOR_S
        costs = sorted(self._b0_costs)
        return 2 * costs[len(costs) // 2] + FALLBACK_FLOOR_S

    def _fallback_time_left(self) -> bool:
        active = decision_deadline.current()
        if active is None or active.hard_remaining_s() >= self._fallback_need_s():
            return True
        if self._b0_costs:  # skipped: age the oldest sample out, so the estimate can recover without new samples
            self._b0_costs.popleft()
        return False

    def _fallback_e(self, station, ctx: PlanningContext, interval: int):
        """Tier 2 (hold last tier-1 plan, else B0 incumbent / rebuilt) ⇒ Physical Guard + approve; else tier 3."""
        if self.fallback_recovery != RECOVERY_MODE_RECOVERY:
            return self._fallback_e_deadline_bounded(station, ctx, interval)
        kernel = station.kernel
        prepared = self._incumbent
        self._incumbent = None
        kind = "b0_incumbent"
        if prepared is None or prepared[0].state_version != kernel.state_version:
            # Recovery: build B0 on the current snapshot whatever the time left (D-14: no cold-start / budget gate).
            # Built under the station lock ⇒ same state_version as the approve below; a late build is labelled late.
            try:
                prepared, kind = self._timed_b0(station, ctx), "b0_rebuilt"
            except Exception:
                logger.exception("%s: B0 fallback failed — emergency zero", self.policy_id)
                return "safe_zero", None, self._emergency_zero(station, ctx)
        proposal, fitted, forced = prepared
        approved = None
        held = self._held_plan(kernel, proposal, forced, ctx)
        if held is not None:
            try:
                approved = kernel.approve(held[0], held[1], adjustments=forced)  # pre-checked: same Physical Guard
                kind = "held_optimized"
            except ConstraintViolationError:
                logger.exception("%s: held tier-1 plan rejected at approve — B0", self.policy_id)
        if approved is None:
            try:
                approved = kernel.approve(proposal, fitted, adjustments=forced)  # same Physical Guard as every decision
            except ConstraintViolationError:
                logger.exception("%s: Physical Guard rejected the B0 fallback — emergency zero", self.policy_id)
                return "safe_zero", None, self._emergency_zero(station, ctx)
        retry = min(self.fallback_retry_minutes, approved.proposal.interval_minutes)
        kernel.next_decision_minute = kernel.now + retry
        return kind, approved, (dict(approved.proposal.assignments), dict(approved.setpoints_kw), retry)

    def _emergency_zero(self, station, ctx: PlanningContext) -> tuple[dict, dict, int]:
        """Tier 3: zero power (no safe power plan exists now); retried after `emergency_retry_minutes`, not 15'."""
        return self.safe_schedule(station, ctx, self.emergency_retry_minutes)

    def _remember_optimized(self, station, approved: ApprovedDecision, ctx: PlanningContext) -> None:
        proposal = approved.proposal
        self._held = {
            # valid for the interval tier 1 committed to plus at most HOLD_EXTENSION_MAX_MINUTES (bounded hold, D-17)
            "until": proposal.interval_end + min(proposal.interval_minutes, HOLD_EXTENSION_MAX_MINUTES),
            "budgets": proposal.budgets,
            "limits": _limits_key(proposal.effective_limits),
            "faults": frozenset(station.kernel.faults),
            "policy": (proposal.policy_id, proposal.policy_version),
            "setpoints": dict(approved.setpoints_kw),
            # C3-1 (contract 1.2 §5.3): per-vehicle commitments and port ownership at the time of the tier-1 decision
            "commitments": _commitments(ctx),
            "ports": _ports(station.kernel, approved.setpoints_kw, proposal.assignments),
        }

    def _held_plan(self, kernel, proposal, forced: Mapping[str, float], ctx: PlanningContext):
        """Last tier-1 plan re-validated on the CURRENT snapshot: (proposal with tier-1 budgets, setpoints) or None.

        Valid only inside the bounded hold window, with identical physical limits (source / zone / cabinet caps), faults
        and policy. Per vehicle, the held setpoint is reused only if its booking commitment (status, consent, deadline,
        target, hard-consent flag) and its connector are unchanged; otherwise it gets the B0 value (C3-1).
        Vehicles no longer plugged are dropped; vehicles the tier-1 plan did not know get the B0 value; the
        result is re-fitted to the current candidates and consent minimums; budgets pass `validate_budgets` here and
        Physical Guard in approve. Anything else ⇒ None (B0)."""
        held = self._held
        if (
            held is None
            or kernel.now >= held["until"]
            or held["limits"] != _limits_key(proposal.effective_limits)
            or held["faults"] != frozenset(kernel.faults)
            or held["policy"] != (proposal.policy_id, proposal.policy_version)
        ):
            return None
        budgets = replace(held["budgets"], minute=proposal.minute, interval_minutes=proposal.interval_minutes)
        try:
            validate_budgets(proposal.planning, budgets)
        except ConstraintViolationError:
            return None
        setpoints = dict(proposal.setpoints_kw)
        commitments, ports = _commitments(ctx), _ports(kernel, proposal.candidates, proposal.assignments)
        for vid in proposal.candidates:
            if (
                vid in held["setpoints"]
                and vid in commitments
                and commitments[vid] == held["commitments"].get(vid)
                and ports.get(vid) is not None
                and ports[vid] == held["ports"].get(vid)
            ):
                setpoints[vid] = held["setpoints"][vid]
            elif vid in held["setpoints"]:
                self.fallback_stats["held_vehicle_dropped"] = self.fallback_stats.get("held_vehicle_dropped", 0) + 1
        fitted = _fit_with_minimums(
            setpoints, forced, proposal.candidates, budgets.output_kw, proposal.effective_limits
        )
        try:  # pure pre-check (the check approve repeats): a rejected hold is not a rejected allocation of the kernel
            physical_guard(
                proposal.observation.scenario,
                proposal.candidates,
                fitted,
                budgets.output_kw,
                limits=proposal.effective_limits,
            )
        except ConstraintViolationError:
            self.fallback_stats["held_rejected"] = self.fallback_stats.get("held_rejected", 0) + 1
            return None
        return replace(proposal, budgets=budgets), fitted

    def _fallback_e_deadline_bounded(self, station, ctx: PlanningContext, interval: int):
        """RT3-CONTRACT 1.1 (`8cf95f7`) behaviour, kept as rollback switch (fallback_recovery = "deadline_bounded")."""
        kernel = station.kernel
        prepared = self._incumbent
        self._incumbent = None
        kind = "b0_incumbent"
        if prepared is None or prepared[0].state_version != kernel.state_version:
            if not self._fallback_time_left():
                return "safe_zero", None, self.safe_schedule(station, ctx, interval)
            try:
                prepared, kind = self._timed_b0(station, ctx), "b0_rebuilt"
            except Exception:
                logger.exception("%s: B0 fallback failed — safe schedule", self.policy_id)
                return "safe_zero", None, self.safe_schedule(station, ctx, interval)
            active = decision_deadline.current()
            if active is not None and active.expired():  # built too late: never approve a plan after the deadline
                self.fallback_stats["late_discarded"] = self.fallback_stats.get("late_discarded", 0) + 1
                return "safe_zero", None, self.safe_schedule(station, ctx, interval)
        proposal, fitted, forced = prepared
        try:
            approved = kernel.approve(proposal, fitted, adjustments=forced)  # same Physical Guard as every decision
        except ConstraintViolationError:
            logger.exception("%s: Physical Guard rejected the B0 fallback — safe schedule", self.policy_id)
            return "safe_zero", None, self.safe_schedule(station, ctx, interval)
        retry = min(self.fallback_retry_minutes, approved.proposal.interval_minutes)
        kernel.next_decision_minute = kernel.now + retry
        return kind, approved, (dict(approved.proposal.assignments), dict(approved.setpoints_kw), retry)


def _commitments(ctx: PlanningContext) -> dict[str, tuple]:
    """Booking commitments that a held setpoint depends on (C3-1): any change ⇒ the held value is not reused. Status is
    not part of it (confirmed → charging is the plug-in itself; a cancelled / completed booking is no longer a candidate)."""
    hard = ctx.hard_consent_booking_ids
    return {
        b.booking_id: (
            b.consent.model_dump_json() if b.consent is not None else None,
            b.request.deadline.isoformat(),
            b.request.soc_target,
            b.booking_id in hard,
        )
        for b in ctx.bookings
    }


def _ports(kernel, vehicles, assignments: Mapping[str, str]) -> dict[str, str | None]:
    """Connector of each vehicle: its session's, or the port this decision assigns it to (not plugged yet)."""
    sessions = kernel.queue.sessions
    assigned = {vid: port for port, vid in assignments.items()}
    return {vid: getattr(sessions.get(vid), "connector", None) or assigned.get(vid) for vid in vehicles}


def _limits_key(limits) -> tuple:
    """Physical limits without the minute stamp (source / zone / cabinet caps): equal ⇒ same physical envelope."""
    independent = limits.independent_grid_input_kw
    return (
        limits.conversion,
        limits.grid_input_kw,
        tuple(sorted(limits.zone_output_kw.items())),
        tuple(sorted(limits.cabinet_output_kw.items())),
        None if independent is None else tuple(sorted(independent.items())),
    )


def bind_dispatch_models(algorithms: Algorithms) -> None:
    """OV2-CONTRACT §3 (PR-O3): dispatch that needs the DC charging model (`bind_charging_model`) gets the station's
    physical model. No frozen dispatch (fcfs / llf) has the hook ⇒ no-op for B0–M3b."""
    for policy in algorithms.dispatch.values():
        bind = getattr(policy, "bind_charging_model", None)
        if bind is not None:
            bind(algorithms.dc_charging_model)


def _hard_consent_minimums(ctx: PlanningContext, observation) -> dict[str, float]:
    """[EXPERIMENTAL] Cư dân đã từ chối điều chỉnh và không cho giảm công suất ⇒ không đề xuất lại lệnh giảm (§4)."""
    bookings = {b.booking_id: b for b in ctx.bookings}
    minimums: dict[str, float] = {}
    for vid in ctx.hard_consent_booking_ids:
        booking, candidate = bookings.get(vid), observation.candidates.get(vid)
        if booking is None or candidate is None or booking.consent.allow_power_reduction:
            continue
        if observation.vehicles[vid].remaining_kwh > TOL:
            minimums[vid] = float(candidate.allowed_kw)
    return minimums


def _integrated_consent(ctx: PlanningContext, proposal, optimizer, forced: dict[str, float]):
    """OV2-CONTRACT §4.1: cận dưới consent của xe vùng AC được giải TRONG AC LP; vùng DC vẫn repair như cũ."""
    planning = proposal.planning
    ac = {vid: c for vid, c in planning.candidates.items() if c.cabinet.zone == "AC"}
    wanted = {vid: kw for vid, kw in forced.items() if vid in ac}
    for vid, kw in _hard_consent_minimums(ctx, planning).items():
        if vid in ac:
            wanted[vid] = max(wanted.get(vid, 0.0), kw)
    if not wanted:
        return proposal.setpoints_kw, forced, "integrated", None
    zone_observation = replace(planning, candidates=MappingProxyType(ac))
    result = optimizer(zone_observation, "AC", proposal.budgets.output_kw["AC"], minimums=wanted)
    diagnostics = getattr(result, "diagnostics", {}) or {}
    if diagnostics.get("fallback_reason"):
        return proposal.setpoints_kw, forced, "repair", diagnostics  # §6: LP lỗi ⇒ repair như cũ
    setpoints = dict(proposal.setpoints_kw)
    setpoints.update(result.output_kw)
    # `forced` vẫn đi tiếp tới _fit_with_minimums: xe AC đã ≥ cận dưới nên không bị nâng nữa (chỉ khi cận bị hạ vì
    # thiếu tài nguyên — `consent_infeasible`); xe DC được repair như cũ; DecisionTrace giữ adjustments như trước.
    return setpoints, forced, "integrated", diagnostics


def _start_minimums(ctx: PlanningContext, observation, interval: int) -> dict[str, float]:
    """Xe nào phải bắt đầu sạc trong khoảng này theo consent.max_start_delay_minutes, và công suất tối thiểu.

    Cùng quy tắc với LP backend cũ (đã xoá, ADR-019; `_start_requirement`): mốc là lúc xe cắm (`plugged_in_at`; xe vừa
    được gán = now); hạn = mốc + max_start_delay; khoảng nào kết thúc sau hạn mà xe chưa nhận điện thì phải sạc, mức
    = min(cho phép, đủ để giao phần còn thiếu trong khoảng). Đã bắt đầu rồi thì không ép (tạm dừng sau đó thuộc
    consent allow_power_reduction — chờ nhóm chốt, HANDOFF).
    """
    bookings = {b.booking_id: b for b in ctx.bookings}
    progress = {p.booking_id: p for p in ctx.state.sessions}
    interval_end = ctx.now + timedelta(minutes=interval)
    hours = interval / 60
    efficiency = observation.scenario.efficiency
    minimums: dict[str, float] = {}
    for vid, candidate in observation.candidates.items():
        booking, item = bookings.get(vid), observation.vehicles[vid]
        state = progress.get(vid)
        if booking is None or item.remaining_kwh <= TOL:
            continue
        if state is not None and state.delivered_grid_kwh > TOL:
            continue
        anchor = state.plugged_in_at if state is not None and state.plugged_in_at else ctx.now
        if interval_end <= anchor + timedelta(minutes=booking.consent.max_start_delay_minutes):
            continue
        need_kw = item.remaining_kwh / efficiency / hours
        minimums[vid] = round(min(candidate.allowed_kw, need_kw), 6)
    return minimums


def _fit_with_minimums(
    setpoints: Mapping[str, float],
    minimums: Mapping[str, float],
    candidates: Mapping[str, Candidate],
    budgets: Mapping[str, float],
    limits,
) -> dict[str, float]:
    """Nâng xe bắt buộc lên mức tối thiểu, rồi co xe khác (trước) và xe bắt buộc (sau) cho vừa tủ → vùng → lưới.

    Chỉ hạ công suất nên tầng đã vừa không bị vỡ lại. Guard simulator kiểm lại kết quả ngay sau đó.
    """
    result = {vid: float(kw) for vid, kw in setpoints.items()}
    for vid, kw in minimums.items():
        result[vid] = max(result.get(vid, 0.0), kw)
    if not minimums:
        return result

    def shrink(members: list[str], cap: float) -> None:
        total = sum(result.get(v, 0.0) for v in members)
        excess = total - cap
        for group in ([v for v in members if v not in minimums], [v for v in members if v in minimums]):
            if excess <= TOL:
                return
            group_total = sum(result.get(v, 0.0) for v in group)
            if group_total <= TOL:
                continue
            factor = max(0.0, (group_total - excess) / group_total)
            for v in group:
                result[v] = result.get(v, 0.0) * factor
            excess -= group_total * (1 - factor)

    vids = list(result)
    for cabinet, cap in limits.cabinet_output_kw.items():
        shrink([v for v in vids if candidates[v].cabinet.id == cabinet], cap)
    for zone, cap in limits.zone_output_kw.items():
        shrink([v for v in vids if candidates[v].cabinet.zone == zone], min(cap, budgets.get(zone, cap)))
    if limits.shared_supply:
        shrink(vids, limits.grid_input_kw * limits.conversion)
    else:
        for zone, cap in limits.independent_grid_input_kw.items():
            shrink([v for v in vids if candidates[v].cabinet.zone == zone], cap * limits.conversion)
    return result


# PR-SAFE-1b. Rollback switch (revert or set False): completing setpoints are rounded down like any other (SAFE-1).
EXACT_COMPLETING = True


def _completing_setpoints(approved: ApprovedDecision) -> dict[str, float]:
    """Approved setpoints (> 0, any zone) that deliver ALL of their vehicle's remaining energy within the interval."""
    proposal = approved.proposal
    observation = proposal.observation
    hours = proposal.interval_minutes / 60
    result = {}
    for vid, kw in approved.setpoints_kw.items():
        row = observation.vehicles.get(vid)
        if kw > 0 and row is not None and 0 < row.remaining_kwh <= kw * observation.scenario.efficiency * hours + TOL:
            result[vid] = kw
    return result


def _terminal_setpoints(approved: ApprovedDecision) -> dict[str, float]:
    """Retain exact approved DC power only for a near-target interval.

    The normal quantum/deadband can strand the last fraction of a Wh. Use the
    planner's observation (not battery ground truth); never increase a setpoint
    or manufacture one if power was denied. The dispatcher and kernel still
    enforce all business and physical constraints.
    """
    proposal = approved.proposal
    observation = proposal.observation
    hours = proposal.interval_minutes / 60
    result = {}
    for bid, kw in approved.setpoints_kw.items():
        candidate = proposal.candidates.get(bid)
        if candidate is None or candidate.cabinet.zone != "DC" or not 0 < kw <= POWER_TOL_KW + COMMAND_QUANTUM_KW:
            continue
        remaining = observation.vehicles[bid].remaining_kwh
        if 0 < remaining <= kw * observation.scenario.efficiency * hours + TOL:
            result[bid] = kw
    return result


def _to_plan(scheduler, ctx, station, assignments, setpoints, queue, interval, started) -> SchedulePlan:
    """Bước đầu của lịch = setpoint của khoảng quyết định này (receding horizon, như MPC của backend)."""
    connector_of = {vid: station.connector_of(port) for port, vid in assignments.items()}
    etas = _queue_etas(station, ctx, assignments, setpoints)
    sessions = []
    for progress in ctx.state.sessions:
        bid = progress.booking_id
        connector = connector_of.get(bid, progress.connector_id)
        if connector:
            planned_kw = setpoints.get(bid, 0.0)
            encoded_kw = scheduler.last_terminal_setpoints.get(bid, encode_setpoint_kw(planned_kw))
            slots = [PowerSlot(start=ctx.now, power_kw=encoded_kw)]
        elif bid in etas:
            slots = [PowerSlot(start=etas[bid], power_kw=0.0)]  # ước tính lúc có cổng — cho ETA hàng chờ (AC2)
        else:
            slots = []
        sessions.append(SessionPlan(booking_id=bid, connector_id=connector, slots=slots))
    return SchedulePlan(
        version=ctx.state.schedule_version + 1,
        strategy=scheduler.name if isinstance(scheduler.name, StrategyName) else None,
        policy_id=scheduler.policy_id,
        policy_version=scheduler.policy_version,
        created_at=datetime.now(UTC),
        horizon_start=ctx.now,
        step_minutes=interval,
        sessions=sessions,
        queue=queue,
        solve_time_s=round(time.perf_counter() - started, 4),
    )


def _queue_etas(station, ctx: PlanningContext, assignments: dict, setpoints: dict) -> dict[str, datetime]:
    """Ước tính lúc xe đang chờ có cổng (AC2): xe thứ k của vùng nhận cổng rảnh sớm thứ k.

    Cổng AC rảnh khi xe rời theo giờ khai báo (F14); cổng DC rảnh khi xe sạc xong theo setpoint hiện tại + thời gian
    rút, không muộn hơn giờ rời. Cổng trống rảnh ngay. [GIẢ ĐỊNH] — không tính đường sạc DC trong ước tính.
    """
    observation = station.scheduling_observation(1)
    now_minute = observation.minute
    delay = station.scenario.delay
    occupied = dict(observation.ports) | dict(assignments)
    free_at: dict[str, list[float]] = {}
    for port, (cabinet, _) in station.queue.connectors.items():
        vid = occupied.get(port)
        if vid is None:
            release = float(now_minute)
        else:
            vehicle = observation.vehicles[vid]
            release = float(vehicle.vehicle.departure)
            if cabinet.zone == "DC":
                power = setpoints.get(vid, 0.0)
                if vehicle.completed_at is not None:
                    release = min(release, vehicle.completed_at + delay)
                elif power > TOL:
                    hours = vehicle.remaining_kwh / (power * station.scenario.efficiency)
                    release = min(release, now_minute + hours * 60 + delay)
        free_at.setdefault(cabinet.zone, []).append(max(release, now_minute))
    etas: dict[str, datetime] = {}
    for zone, queue in observation.queues.items():
        waiting = [vid for vid in queue if vid not in assignments.values()]
        for vid, release in zip(waiting, sorted(free_at.get(zone, [])), strict=False):
            etas[vid] = ctx.now + timedelta(minutes=release - now_minute)
    return etas


def _sim_tariff(
    tariff: TariffSnapshot | None, now: datetime, now_minute: int, horizon_minutes: int | None = None
) -> SimTariff | None:
    """Biểu giá backend (khung giờ trong ngày) → `Tariff` simulator (phút của trạm) cho 48 giờ tới."""
    if tariff is None:
        return None
    if isinstance(tariff, WeeklyTariff):
        if now.utcoffset() is None:
            raise ValueError("Weekly projection requires an aware instant")
        local = now.astimezone(ZoneInfo(tariff.timezone))
        horizon = max(TARIFF_HORIZON_HOURS * 60, horizon_minutes or 0)
        end = now.astimezone(UTC) + timedelta(minutes=horizon)
        starts, prices = [now_minute], [tariff.price_at(now)]
        day = local.date()
        last_day = end.astimezone(local.tzinfo).date()
        while day <= last_day:
            midnight = datetime.combine(day, datetime.min.time(), tzinfo=local.tzinfo)
            for period in tariff.periods:
                if period.weekday != day.isoweekday():
                    continue
                at = (midnight + timedelta(minutes=period.start_minute)).astimezone(UTC)
                offset = math.ceil((at - now.astimezone(UTC)).total_seconds() / 60)
                if 0 < offset <= horizon and now_minute + offset > starts[-1]:
                    starts.append(now_minute + offset)
                    prices.append(float(period.price_per_kwh))
            day += timedelta(days=1)
        return SimTariff(tariff.currency, tuple(starts), tuple(prices))
    # Historical projection retains exact G7.2 semantics.
    local = now.astimezone(now.tzinfo)
    day0 = local.replace(hour=0, minute=0, second=0, microsecond=0)
    boundaries = []
    for day in range(-1, TARIFF_HORIZON_HOURS // 24 + 1):
        for period in tariff.periods:
            at = day0 + timedelta(days=day, hours=period.start.hour, minutes=period.start.minute)
            boundaries.append((at, period.price_per_kwh))
    boundaries.sort(key=lambda item: item[0])
    current = max((b for b in boundaries if b[0] <= local), key=lambda item: item[0])
    starts, prices = [now_minute], [current[1]]
    for at, price in boundaries:
        minute = now_minute + int((at - local).total_seconds() // 60)
        if minute > now_minute and at <= local + timedelta(hours=TARIFF_HORIZON_HOURS):
            starts.append(minute)
            prices.append(price)
    return SimTariff(tariff.currency, tuple(starts), tuple(prices))


__all__ = [
    "POLICIES",
    "SIMULATOR_STRATEGIES",
    "TOL",
    "PolicyRef",
    "SimulatorScheduler",
    "as_policy_ref",
    "is_registered",
    "policy_key",
    "selection",
    "validate_planning_config",
]
