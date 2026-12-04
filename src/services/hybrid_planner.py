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
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from src.models.charging import PowerSlot, SchedulePlan, SessionPlan, StrategyName
from src.models.control import COMMAND_QUANTUM_KW, quantize_kw
from src.models.decisions import ApprovedDecision, ReasonCode
from src.models.physical_constraints import TOL, ConstraintViolationError, valid_kw
from src.models.physical_limits import effective_limits
from src.models.planning import PlanningContext
from src.models.scheduling.observations import Candidate
from src.models.simulation_core import Scenario as SimScenario
from src.models.simulation_core import Tariff as SimTariff
from src.models.station import StationConfig, TariffSnapshot, WeeklyTariff
from src.optimizer import registry
from src.optimizer.coordination.fixed_budget import FixedBudgetCoordinator
from src.optimizer.registry import POLICIES as REGISTRY_POLICIES
from src.simulator.core.algorithms import DC_MODELS, Algorithms, resolve_algorithms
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
    result = {
        "dispatch": {"DC": chosen["dispatch_dc"]},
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
        return self._algorithms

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
        fitted = _fit_with_minimums(
            proposal.setpoints_kw, forced, proposal.candidates, proposal.budgets.output_kw, proposal.effective_limits
        )
        approved = kernel.approve(proposal, fitted, adjustments=forced)
        self.last_diagnostics = {
            "policy": {"id": proposal.policy_id, "version": proposal.policy_version},
            "state_version": proposal.state_version,
            "interval_minutes": proposal.interval_minutes,
            "planning_interval_minutes": proposal.planning_interval_minutes,
            "budgets_kw": dict(proposal.budgets.output_kw),
            "consent_forced_start_kw": forced,
            "reason_codes": list(approved.reason_codes),
            **{zone: proposal.diagnostics[zone] for zone in proposal.diagnostics},
        }
        return approved

    def plan(self, ctx: PlanningContext) -> SchedulePlan:
        started = time.perf_counter()
        station = self._station()
        fallback = ctx.config.optimizer.planning_step_minutes
        # Giữ khoá trạm suốt lúc đọc: plan() chạy trên thread solver, request khác có thể step() trạm cùng lúc.
        with station.lock:
            self.last_approved = None
            self.last_terminal_setpoints = {}
            try:
                approved = self.decide(station, ctx)
                self.last_approved = approved  # DecisionTrace backend (services/decision_trace.py)
                assignments = dict(approved.proposal.assignments)
                setpoints = dict(approved.setpoints_kw)
                interval = approved.proposal.interval_minutes
                if station.dc_model_name == "vinfast_profiles_v0_1":
                    self.last_terminal_setpoints = _terminal_setpoints(approved)
                    if self.last_terminal_setpoints:
                        self.last_diagnostics["terminal_setpoints_kw"] = dict(self.last_terminal_setpoints)
            except ConstraintViolationError:
                # REJECTED_BEFORE_APPLY: không cấp điện mới, giữ gán cổng hiện tại (lịch an toàn 0 kW).
                logger.exception("%s: Physical Guard từ chối đề xuất — lịch an toàn (0 kW)", self.policy_id)
                self.last_diagnostics = {"reason_codes": [ReasonCode.REJECTED_BEFORE_APPLY]}
                assignments, setpoints, interval = {}, {}, fallback
                station.kernel.next_decision_minute = station.kernel.now + fallback
            queue = [b for b in ctx.state.queue if b not in assignments.values()]
            return _to_plan(self, ctx, station, assignments, setpoints, queue, interval, started)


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
            encoded_kw = scheduler.last_terminal_setpoints.get(bid, quantize_kw(planned_kw))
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
