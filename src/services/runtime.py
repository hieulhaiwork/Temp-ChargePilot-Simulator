"""StationRuntime — composition root của trạm (ADR-007).

Vì sao tồn tại: benchmark phải chạy CÙNG control_loop.on_event và CÙNG đường Guard với vận
hành thật (ADR-002), nhưng với simulator khác, đồng hồ mô phỏng, và không ghi DB hay đẩy
WebSocket. Gom mọi phụ thuộc vào một dataclass rồi truyền tường minh thì hai chế độ dùng
chung code mà không giẫm lên nhau.

    live       get_runtime()                 đồng hồ thật × SIM_TIME_SCALE, store → repository, sinks → DB + WebSocket
    benchmark  build_sim_runtime(sc, strat)  đồng hồ mô phỏng, store + sinks → bộ nhớ

Đây là NƠI DUY NHẤT (cùng simulation_service) giữ nguyên một simulator. Phần ghi
(apply_commands) chỉ guard/dispatcher.py được gọi — tests/test_architecture.py kiểm điều này.
Container phải chạy đúng MỘT worker: runtime nằm trong RAM của process.

Owner: TV3. Task: T2.6 (live), T1.5 (benchmark).
"""

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

from src.config import get_settings
from src.guard.dispatcher import DispatchSinks
from src.models.api import ErrorCode, Notification, NotificationKind
from src.models.charging import Booking, BookingStatus, SchedulePlan, StrategyName
from src.models.control import Approval, ApprovalStatus, Command, DecisionLogEntry, Role
from src.models.events import EventType, StationEvent, WsMessage, WsMessageType
from src.models.planning import Scheduler
from src.models.simulation import CatalogProvenance, Scenario
from src.models.station import ConnectorStatus, LoadPoint, StationConfig, TariffSnapshot
from src.models.station_protocols import StationSimulator, VehicleVisit
from src.services.errors import DomainError
from src.services.simulation_clock import ClockHold, ClockStatus, SimulationClock

if TYPE_CHECKING:
    from src.services.interactive_scenario import InteractiveScenario
    from src.services.run_authority import RunAuthority

logger = logging.getLogger(__name__)

ACTIVE = (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)
RECENT_COMMANDS = 200  # đủ cho cửa sổ anti_flapping (10 phút × 4 cổng)
SAFETY_ATTEMPT_LIMIT = 3
DECISION_LATENCY_KEEP = 100_000  # PR-R1: số bản ghi latency theo chặng giữ lại (SimRecorder.decision_latency)
OUTBOX_MAX = 10_000  # sự kiện chưa giao tối đa (chặn tràn bộ nhớ nếu không vòng nào nhận)
_APP_LOOP: asyncio.AbstractEventLoop | None = None  # vòng sự kiện của app (lifespan) — giao outbox khi rt.loop chưa có


def register_app_loop(loop: asyncio.AbstractEventLoop | None) -> None:
    """Lifespan ghi vòng sự kiện của app: runtime dựng trong threadpool (router `def`) vẫn giao được sự kiện của
    `sync_clock` cho control_loop ngay, kể cả khi vòng nền tắt (Final Acceptance §1.2, ESCALATION 4 của nhánh B)."""
    global _APP_LOOP
    _APP_LOOP = loop


@dataclass
class RuntimeStore:
    """Dữ liệu bền của một runtime — live trỏ vào repository, benchmark giữ trong bộ nhớ."""

    active_bookings: Callable[[], list[Booking]]
    get_booking: Callable[[str], Booking | None]
    save_booking: Callable[[Booking], None]
    save_plan: Callable[[SchedulePlan], None]
    record_event: Callable[[StationEvent], None]
    record_load: Callable[[LoadPoint], None]
    pending_approvals: Callable[[], list[Approval]]
    add_notification: Callable[[str, Notification], None]
    # DecisionTrace (ADR-019 Phase 4): (trace, closed) — live: tóm tắt vào DB + artifact khi đóng; benchmark: bộ nhớ
    save_trace: Callable[[dict, bool], None] = lambda trace, closed: None


@dataclass
class SimRecorder:
    """Số đo của một lần chạy (benchmark) hoặc của process (live) — MT4, MT5, MT6."""

    replan_durations_s: list[float] = field(default_factory=list)
    blocked_commands: int = 0
    load_trace: list[LoadPoint] = field(default_factory=list)
    decision_traces: list[dict] = field(default_factory=list)  # DecisionTrace đã đóng (benchmark / admission / test)
    # PR-R1 (RT3 remediation DEADLINE_SEMANTICS.md): latency theo chặng của mỗi lần on_event (ms, perf_counter) + outcome.
    # Có giới hạn để process live không phình bộ nhớ. Chỉ quan sát: không đổi quyết định.
    decision_latency: deque = field(default_factory=lambda: deque(maxlen=DECISION_LATENCY_KEEP))


@dataclass
class StationRuntime:
    """Mọi thứ control_loop.on_event cần — truyền vào, không đọc biến toàn cục."""

    config: StationConfig
    tariff: TariffSnapshot
    simulator: StationSimulator  # HybridStation; đọc qua .state()/.step(); KHÔNG gọi phần ghi ở ngoài dispatcher
    scheduler: Scheduler  # SimulatorScheduler (Planning Core của kernel) — make_scheduler(strategy)
    clock: Callable[[], datetime]  # trả thời điểm hiện tại CÓ múi giờ
    sinks: DispatchSinks  # nơi dispatcher ghi nhật ký / phê duyệt / thông báo
    store: RuntimeStore
    plan: SchedulePlan | None = None  # lịch hiện hành
    open_trace: dict | None = None  # DecisionTrace của quyết định đang hiệu lực (đóng ở lần tính lại kế tiếp)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # on_event chạy tuần tự
    # Final Review §4.6 — optimistic concurrency của booking: admission chạy NGOÀI khoá; commit (lưu booking + đưa xe
    # vào trạm) dưới `booking_lock`, kiểm lại `booking_version` (tăng mỗi lần tập booking đổi: đặt / đổi / huỷ).
    # Thứ tự khoá: booking_lock rồi lock (on_event chỉ lấy lock) — không deadlock.
    booking_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    booking_version: int = 0
    recent_commands: deque[Command] = field(default_factory=lambda: deque(maxlen=RECENT_COMMANDS))
    rejected_booking_ids: set[str] = field(default_factory=set)  # AC4 — hard_consent_booking_ids
    recorder: SimRecorder = field(default_factory=SimRecorder)
    live: bool = True
    interaction_mode: Literal["freeze", "continuous"] = "freeze"
    station_profile_id: str | None = None
    catalog_provenance: CatalogProvenance | None = None
    # Final Acceptance §1.2 — sự kiện trạm phát sinh khi tiến đồng hồ (bất kỳ consumer nào gọi sync_clock) nằm ở đây tới
    # khi control_loop nhận (on_event / run_forever / deliver_pending) — không consumer nào được bỏ sự kiện.
    _outbox: deque[StationEvent] = field(default_factory=lambda: deque(maxlen=OUTBOX_MAX))
    _delivered_mutation_events: deque[str] = field(default_factory=lambda: deque(maxlen=OUTBOX_MAX), repr=False)
    # PR-R1 Track C coalescing (control_loop._lead_coalesced): on_event calls waiting for decision_lock, in arrival order;
    # and the event ids a coalesced replan already processed (idempotent re-delivery).
    _replan_waiters: list = field(default_factory=list, repr=False)
    _processed_event_ids: deque[str] = field(default_factory=lambda: deque(maxlen=OUTBOX_MAX), repr=False)
    # D-19 (RT3 coalescing scope): events whose business record is done; a coalesced replan never records them twice.
    _ingested_event_ids: deque[str] = field(default_factory=lambda: deque(maxlen=OUTBOX_MAX), repr=False)
    _clock_lock: RLock = field(default_factory=RLock, repr=False)
    _read_clock_paused: bool = False
    _pending_safety: dict[str, StationEvent] = field(default_factory=dict, repr=False)
    _acknowledged_safety: deque[str] = field(default_factory=lambda: deque(maxlen=OUTBOX_MAX), repr=False)
    _safety_attempts: int = 0
    # Vòng sự kiện sở hữu `lock` (ghi lại ở on_event / get_runtime): đường đọc đồng bộ (threadpool) đẩy giao sự kiện về đây.
    loop: asyncio.AbstractEventLoop | None = None
    # coroutine factory giao outbox cho control_loop (live: control_loop.deliver_pending); None = chờ on_event kế tiếp
    deliver: Callable[["StationRuntime"], Awaitable[object]] | None = None
    deliveries: set = field(default_factory=set)  # future / task đang giao (giữ tham chiếu; test chờ được)
    # Final Acceptance §1.4 — booking bị ngắt công suất vì lỗi charging model / acceptance (giảm tải không sửa được):
    # control_loop không cấp lại công suất / gán cổng cho booking này; vận hành xử lý.
    safety_hold_booking_ids: set[str] = field(default_factory=set)
    # AI-1 Gate G2 — optional post-Tier-1-replan hook (bounded background scan trigger; None on forks/benchmarks).
    negotiation_hook: Callable[["StationRuntime", StationEvent], object] | None = None
    # AI-1 Gate B (B01) — fail-closed negotiation recovery state (never blocks safety core).
    negotiation_recovery_blocked: bool = False
    unresolved_negotiation_applies: dict[str, object] = field(default_factory=dict, repr=False)
    # Product Finalization G2 — pausable monotonic simulation clock owned exclusively by Primary Live Runtime.
    simulation_clock: SimulationClock | None = field(default=None, repr=False)
    interactive: "InteractiveScenario | None" = field(default=None, repr=False)
    _interactive_decision_time: datetime | None = field(default=None, repr=False)
    authority: "RunAuthority | None" = field(default=None, repr=False)

    def bind_run(self):
        return self.authority.bind() if self.authority is not None else nullcontext()

    def check_authority(self):
        if self.authority is not None:
            self.authority.check()

    def horizon_reached(self) -> bool:
        return bool(
            self.authority is not None
            and self.interactive is not None
            and self.simulator.now >= self.interactive.start + timedelta(minutes=self.interactive.duration_minutes)
        )

    def admission_fingerprint(self) -> tuple:
        """Final Acceptance §2.3 — dấu vân tay của những gì admission dựa vào ngoài diễn biến vật lý bình thường: tập
        booking (`booking_version`), giới hạn nguồn hiện hành, đầu nối lỗi, policy, booking bị từ chối duyệt / giữ an
        toàn. `book` / `change` chụp trước admission (ngoài khoá) và so lại khi commit dưới `booking_lock`; khác ⇒ chạy
        lại admission. Không gồm phút trôi / xe cắm-rút theo lịch (diễn biến bình thường của trạm, không làm hỏng
        admission) và phê duyệt đang chờ (đã báo qua `ScheduleProposal.approvals_pending_*`).

        Giới hạn: khoá + dấu vân tay nằm trong RAM của MỘT worker (CLAUDE.md "Một worker"); chạy nhiều worker cần khoá /
        ràng buộc phân tán (chưa làm — ngoài phạm vi).
        """
        with self._clock_lock:
            state = self.simulator.state()
            pending_safety = frozenset(self._pending_safety)
            continuous_stamp = (
                (
                    state.timestamp,
                    state.schedule_version,
                    getattr(getattr(self.simulator, "kernel", None), "state_version", None),
                )
                if self.interaction_mode == "continuous"
                else None
            )
        faults = tuple(sorted(c.connector_id for c in state.connectors if c.status == ConnectorStatus.FAULT))
        policy = getattr(self.scheduler, "policy_id", None) or str(getattr(self.scheduler, "name", ""))
        return (
            self.booking_version,
            round(float(state.available_power_kw), 6),
            faults,
            policy,
            frozenset(self.rejected_booking_ids),
            frozenset(self.safety_hold_booking_ids),
            pending_safety,
            continuous_stamp,
        )

    def is_interaction_frozen(self) -> bool:
        """True iff Primary Live Runtime has at least one active, non-expired interaction freeze hold."""
        return bool(self.live and self.simulation_clock is not None and self.simulation_clock.is_paused())

    def _interactive_boundary(self) -> datetime | None:
        if self.interactive is None:
            return None
        # The existing decision boundary includes a known reservation's arrival.
        decision_at = getattr(self.simulator, "next_decision_at", None)
        input_at = self.interactive.next_at
        candidates = [at for at in (input_at, decision_at) if at is not None]
        if self.authority is not None:
            candidates.append(self.interactive.start + timedelta(minutes=self.interactive.duration_minutes))
        return max(self.simulator.now, min(candidates)) if candidates else None

    def _interactive_now(self) -> datetime:
        assert self.interactive is not None
        with self._clock_lock:
            if self.simulation_clock is None:
                return self.interactive.start
            if self._interactive_decision_time is not None:
                return self._interactive_decision_time
            boundary = self._interactive_boundary()
            now = self.simulation_clock.now()
            return min(now, boundary) if boundary is not None else now

    def start_interactive_clock(self) -> None:
        assert self.interactive is not None and self.simulation_clock is None
        with self._clock_lock:
            self.simulation_clock = _live_clock(self.config, self.interactive.start)

    def clock_status(self) -> ClockStatus:
        """Return public-safe clock status snapshot for this runtime.

        While a hard-safety hold blocks physics (and no interaction freeze is active) the clock target runs ahead of
        the processed physics, so the reported station time is the PHYSICAL time the simulator has really reached.
        """
        with self._clock_lock:
            safety_hold = bool(self._pending_safety)
            if self.simulation_clock is not None:
                status = self.simulation_clock.status(safety_hold=safety_hold)
                if safety_hold and status.pause_reason == "safety_hold":
                    return replace(status, station_now=self.simulator.now)
                boundary = self._interactive_decision_time or self._interactive_boundary()
                if boundary is not None and boundary < status.station_now:
                    return replace(status, station_now=boundary)
                return status
            return ClockStatus(
                station_now=self.clock(),
                time_scale=1.0,
                state="paused" if safety_hold else "running",
                paused=safety_hold,
                pause_reason="safety_hold" if safety_hold else None,
                active_hold_count=0,
                safety_hold=safety_hold,
                hold_ttl_seconds=0.0,
                heartbeat_interval_seconds=0.0,
            )

    def acquire_clock_hold(
        self,
        *,
        owner_user_id: str,
        owner_role: str,
        reason: str = "interaction",
        hold_id: str | None = None,
        ttl_seconds: float | None = None,
    ) -> tuple[ClockHold, ClockStatus]:
        """Establish (or idempotently renew) an interaction freeze at ONE consistent boundary.

        Order inside `_clock_lock` (never held across an await): refuse while an internal decision is in progress
        (`_read_clock_paused`, retryable 503) or hard safety is pending; freeze the clock at a single target time T;
        step the simulator to T (whole minutes — the sub-minute remainder stays in the frozen clock exactly like
        `advance_clock`); if safety interrupts the step or the step fails, roll the freeze back WITHOUT catch-up and
        keep every event queued, so a successful response always means clock and physics are consistent.
        """
        if not self.live or self.simulation_clock is None:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Chỉ Primary Runtime mới hỗ trợ đóng băng tương tác")
        if self.interaction_mode == "continuous":
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Run Continuous không cho phép interaction hold")
        clock = self.simulation_clock
        deliver = False
        try:
            with self._clock_lock:
                if self._read_clock_paused:
                    raise DomainError(
                        ErrorCode.COPILOT_NOT_READY,
                        "Trạm đang lập lịch — chưa thể đóng băng đồng hồ, hãy thử lại sau giây lát",
                    )
                if self._pending_safety:
                    deliver = True
                    raise DomainError(
                        ErrorCode.COPILOT_NOT_READY,
                        "Trạm đang có sự cố an toàn chờ xử lý — chưa thể đóng băng đồng hồ",
                    )
                boundary = self._interactive_boundary()
                if boundary is not None and boundary <= self.simulator.now:
                    deliver = True
                    raise DomainError(
                        ErrorCode.COPILOT_NOT_READY,
                        "Trạm đang xử lý mốc kịch bản — chưa thể đóng băng đồng hồ",
                    )
                newly_frozen = not clock.is_paused()
                hold = clock.acquire_hold(
                    owner_user_id=owner_user_id,
                    owner_role=owner_role,
                    reason=reason,
                    hold_id=hold_id,
                    ttl_seconds=ttl_seconds,
                )
                if newly_frozen:
                    target = clock.status().station_now  # the frozen instant: the ONLY target for this acquire
                    try:
                        self._advance_to(target, boundary=boundary)
                    except BaseException:
                        clock.release_hold(hold.hold_id, owner_user_id=owner_user_id, owner_role=owner_role)
                        deliver = True
                        raise
                    if self._pending_safety:
                        clock.release_hold(hold.hold_id, owner_user_id=owner_user_id, owner_role=owner_role)
                        deliver = True
                        raise DomainError(
                            ErrorCode.COPILOT_NOT_READY,
                            "Phát sinh sự cố an toàn khi đồng bộ — cần xử lý an toàn trước khi tạm dừng",
                        )
                    if boundary is not None and boundary <= target:
                        clock.release_hold(hold.hold_id, owner_user_id=owner_user_id, owner_role=owner_role)
                        deliver = True
                        raise DomainError(
                            ErrorCode.COPILOT_NOT_READY,
                            "Trạm đã đến mốc kịch bản — cần xử lý trước khi tạm dừng",
                        )
                deliver = bool(self.outbox)
                status = self.clock_status()
        finally:
            if deliver:
                self.request_delivery()
        return hold, status

    def renew_clock_hold(
        self,
        hold_id: str,
        *,
        owner_user_id: str,
        owner_role: str,
        ttl_seconds: float | None = None,
    ) -> tuple[ClockHold, ClockStatus]:
        """Renew an active interaction freeze lease owned by the caller."""
        if not self.live or self.simulation_clock is None:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Chỉ Primary Runtime mới hỗ trợ gia hạn đóng băng")
        with self._clock_lock:
            hold = self.simulation_clock.renew_hold(
                hold_id,
                owner_user_id=owner_user_id,
                owner_role=owner_role,
                ttl_seconds=ttl_seconds,
            )
            return hold, self.clock_status()

    def release_clock_hold(
        self,
        hold_id: str,
        *,
        owner_user_id: str,
        owner_role: str,
    ) -> tuple[bool, ClockStatus]:
        """Idempotently release an interaction freeze lease owned by the caller."""
        if not self.live or self.simulation_clock is None:
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Chỉ Primary Runtime mới hỗ trợ giải phóng đóng băng")
        with self._clock_lock:
            released = self.simulation_clock.release_hold(
                hold_id,
                owner_user_id=owner_user_id,
                owner_role=owner_role,
            )
            return released, self.clock_status()

    def advance_clock(self, *, minutes: int | None = None) -> list[StationEvent]:
        """Tiến simulator tới đồng hồ runtime; sự kiện vào `outbox` (và được trả). Chỉ control_loop gọi trực tiếp."""
        with self._clock_lock:
            if self.authority is not None and self.authority.status not in ("created", "active"):
                return []
            if self._pending_safety:
                return []
            if self.is_interaction_frozen():
                return []
            if minutes is None:
                target = self.clock()
            else:
                target = self.simulator.now + timedelta(minutes=minutes)
                if self.interactive is not None:
                    target = min(target, self.clock())
            return self._advance_to(target, boundary=self._interactive_boundary())

    def _advance_to(self, target: datetime, *, boundary: datetime | None) -> list[StationEvent]:
        if boundary is not None:
            target = min(target, boundary)
        minutes = int((target - self.simulator.now).total_seconds() // 60)
        events = self.simulator.step(minutes) if minutes > 0 else []
        self.queue_events(events)
        return events

    @property
    def outbox(self) -> tuple[StationEvent, ...]:
        with self._clock_lock:
            return (*self._outbox, *self._pending_safety.values())

    def retain_safety_events(self, events: Iterable[StationEvent]) -> None:
        with self._clock_lock:
            for event in events:
                if event.type == EventType.HARD_LIMIT_VIOLATED and event.event_id not in self._acknowledged_safety:
                    self._pending_safety.setdefault(event.event_id, event)

    def queue_events(self, events: list[StationEvent]) -> None:
        with self._clock_lock:
            self.retain_safety_events(events)
            self._outbox.extend(event for event in events if event.type != EventType.HARD_LIMIT_VIOLATED)

    def take_events(self) -> list[StationEvent]:
        """Drain ordinary events. Hard events remain owned here until safety is verified."""
        with self._clock_lock:
            events = list(self.outbox)
            self._outbox.clear()
            return events

    def has_pending_safety(self) -> bool:
        with self._clock_lock:
            return bool(self._pending_safety)

    def inspect_ordinary_outbox(self) -> tuple[StationEvent, ...]:
        """Non-destructive snapshot of ordinary outbox events (never pops or clears)."""
        with self._clock_lock:
            return tuple(event.model_copy(deep=True) for event in self._outbox)

    def inspect_pending_safety(self) -> tuple[StationEvent, ...]:
        """Non-destructive snapshot of unresolved hard safety events sorted by event_id."""
        with self._clock_lock:
            return tuple(self._pending_safety[eid].model_copy(deep=True) for eid in sorted(self._pending_safety))

    def begin_safety_attempt(self) -> int | None:
        with self._clock_lock:
            if self._safety_attempts >= SAFETY_ATTEMPT_LIMIT:
                return None
            self._safety_attempts += 1
            return self._safety_attempts

    def acknowledge_safety(self, events: list[StationEvent]) -> None:
        with self._clock_lock:
            for event in events:
                if self._pending_safety.pop(event.event_id, None) is not None:
                    self._acknowledged_safety.append(event.event_id)
            if not self._pending_safety:
                self._safety_attempts = 0

    @asynccontextmanager
    async def decision_lock(self):
        """Serialize replanning and defer read-driven physics until its trace boundary is established."""
        async with self.lock:
            with self._clock_lock:
                if self.interactive is not None:
                    self._interactive_decision_time = self._interactive_now()
                self._read_clock_paused = True
            try:
                yield
            finally:
                with self._clock_lock:
                    self._read_clock_paused = False
                    self._interactive_decision_time = None

    @asynccontextmanager
    async def booking_commit_boundary(self):
        """Short commit only: no rollout/LLM/user wait under either lock.

        Caller owns booking_lock. Serialize DB + simulator changes with the
        control loop and read-driven clock. Never acquire an interaction hold.
        """
        async with self.lock:
            with self._clock_lock:
                if self.interaction_mode == "continuous":
                    self.sync_clock()
                self.check_authority()
                yield

    def sync_clock(self) -> list[StationEvent]:
        """Đường dùng chung cho MỌI consumer (quote, book, change, session_view, queue_status, overview…): tiến simulator
        tới đồng hồ runtime (live: thời gian thật × SIM_TIME_SCALE) rồi đẩy sự kiện phát sinh tới control_loop.

        Sự kiện (kể cả `hard_limit_violated`, `charge_completed`) ở lại `outbox` tới khi control_loop nhận: lên lịch giao
        ngay trên vòng sự kiện của runtime nếu biết (`deliver_pending`), không thì lần on_event / run_forever kế tiếp
        lấy. Giá trị trả về giữ cho tương thích (đã nằm trong outbox — người gọi KHÔNG cần tự phát lại).
        """
        with self._clock_lock:
            if self._read_clock_paused:
                return []
            events = self.advance_clock()
            pending = bool(self.outbox)
        if pending:
            self.request_delivery()
        return events

    def request_delivery(self) -> None:
        """Lên lịch `deliver(rt)` trên vòng sự kiện của runtime — không chặn người gọi (an toàn từ threadpool)."""
        if self.deliver is None or (self.authority is not None and self.authority.status not in ("created", "active")):
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        loop = self.loop or _APP_LOOP
        if running is not None and (loop is None or running is loop):
            future = running.create_task(self.deliver(self))
        elif loop is not None and loop.is_running() and not loop.is_closed():
            future = asyncio.run_coroutine_threadsafe(self.deliver(self), loop)
        else:
            return  # chưa có vòng sự kiện: outbox chờ on_event / run_forever kế tiếp
        self.deliveries.add(future)
        future.add_done_callback(self.deliveries.discard)


def _catalog_provenance(config: StationConfig) -> CatalogProvenance | None:
    from src.services import catalog

    snapshot = catalog.active_vehicle_catalog()
    return snapshot.provenance(config.default_charging_efficiency) if snapshot is not None else None


def make_station(config: StationConfig, start: datetime, engine: str | None = None):
    """Trạm mô phỏng của backend: `HybridStation` trên kernel dùng chung với simulator (ADR-018, ADR-019 Phase 3).

    `LiveStation` đã bị xoá (DELETION_MANIFEST); STATION_ENGINE chỉ còn "hybrid".
    """
    engine = engine or get_settings().station_engine
    if engine != "hybrid":
        raise ValueError(f"STATION_ENGINE={engine!r} không còn được hỗ trợ — chỉ 'hybrid' (ADR-019 Phase 3)")
    from src.simulator.hybrid_station import HybridStation  # cần ev2gym — import trễ

    dc_name = config.planning.dc_charging_model if config.planning is not None else None
    from src.services import catalog

    snapshot = catalog.active_vehicle_catalog()
    if snapshot is not None and snapshot.versioned:
        validate_product_dc_composition(config)
    if dc_name is None:
        return HybridStation(config, start=start)  # mặc định: SyntheticTaperV1 như cũ
    return HybridStation(config, start=start, dc_charging_model=dc_name)


def validate_product_dc_composition(config: StationConfig) -> None:
    """Fail closed before startup/claim for the G7.2 product provider contract."""
    dc_name = config.planning.dc_charging_model if config.planning is not None else None
    if dc_name != "vinfast_profiles_v0_1":
        raise ValueError(
            "G7.2 product runtime requires explicit dc_charging_model=vinfast_profiles_v0_1 "
            "in the station planning configuration"
        )


def make_scheduler(
    strategy: StrategyName | str,
    station: Callable[[], object],
    algorithms=None,
    *,
    parameters: dict | None = None,
) -> Scheduler:
    """Policy đã đăng ký (`src/optimizer/registry.py POLICIES`) chạy trên Planning Core của kernel (`SimulatorScheduler`).

    `strategy`: StrategyName hoặc id chuỗi — tra thẳng registry, nên policy mới đăng ký chạy được không sửa ở đây.
    """
    from src.services.hybrid_planner import SimulatorScheduler, is_registered, policy_key

    if not is_registered(strategy):
        from src.optimizer.registry import POLICIES

        raise DomainError(
            ErrorCode.NOT_FOUND,
            f"Policy {policy_key(strategy)!r} không có trong registry — có: {', '.join(POLICIES)}",
        )
    return SimulatorScheduler(strategy, station, algorithms=algorithms, parameters=parameters)


def live_policy(config: StationConfig, policy_id: str | None = None) -> tuple[str, dict]:
    """Ưu tiên policy tường minh, rồi planning.policy_id, rồi LIVE_STRATEGY."""
    from src.optimizer import registry

    planning = config.planning
    settings = get_settings()
    # PR-L1 (f6c109d): planning.policy_id > LIVE_POLICY_ID (R&D opt-in, never production, needs POLICY_PACKS) > LIVE_STRATEGY
    configured_id = (planning and planning.policy_id) or settings.live_policy_id or settings.live_strategy
    selected = configured_id if policy_id is None else policy_id
    try:
        spec = registry.policy_spec(selected)
    except registry.UnknownPolicyError as exc:
        raise ValueError(
            f"Policy {selected!r} không có trong registry (POLICY_PACKS={settings.policy_packs!r})"
        ) from exc
    if planning is None or selected != configured_id:
        return selected, {}
    if planning.version is not None and planning.version != spec.version:
        raise ValueError(
            f"planning.version={planning.version!r} không khớp version đăng ký của {selected}: {spec.version!r}"
        )
    return selected, deepcopy(planning.parameters)


def live_scheduler(config: StationConfig, station, *, policy_id: str | None = None) -> Scheduler:
    """Scheduler của runtime live (`get_runtime`): policy + tham số theo `live_policy(config)`."""
    policy_id, parameters = live_policy(config, policy_id)
    return make_scheduler(policy_id, lambda: station, parameters=parameters or None)


def policy_parameters(config: StationConfig, strategy: StrategyName | str) -> dict:
    """Tham số optimizer của `strategy` theo CÙNG quy tắc với runtime live (Final Acceptance §3.1).

    `planning.parameters` gắn với policy mà runtime live chạy (`live_policy`): benchmark / admission / WHAT-IF chạy
    ĐÚNG policy đó nhận ĐÚNG tham số đó (cùng policy + config ⇒ cùng thuật toán). Policy khác chạy tham số mặc định của
    registry — tham số theo thành phần (vd. `optimizer_dc.horizon_minutes`) không áp được cho thành phần khác loại.
    Trạng thái đã resolve của mỗi run ghi ở `ResolvedExperiment` (services/experiment.py).
    """
    from src.services.hybrid_planner import policy_key

    if config.planning is None or not config.planning.parameters:
        return {}
    live_id, parameters = live_policy(config)
    return parameters if policy_key(strategy) == live_id else {}


def visit_of(booking: Booking, now: datetime) -> VehicleVisit:
    """Booking → dữ kiện môi trường cho simulator (simulator không biết cư dân / booking)."""
    pin = booking.vehicle_pin
    curve_id = pin.curve_id if pin else None
    curve_version = pin.curve_version if pin else None
    curve_reference_kw = pin.max_dc_kw if pin else None
    if pin is None:
        from src.services import catalog

        snapshot = catalog.active_vehicle_catalog()
        if snapshot is not None and snapshot.versioned:
            spec = catalog.get_vehicle(booking.request.vehicle_model)
            curve_id, curve_version, curve_reference_kw = spec.dc_curve, spec.curve_version, spec.max_dc_kw
    return VehicleVisit(
        booking_id=booking.booking_id,
        arrival_time=booking.request.arrival_time or now,
        departure_time=booking.request.deadline,
        required_kwh=booking.energy.grid_energy_kwh,
        zone=booking.request.zone,
        max_power_kw=booking.max_charge_power_kw,
        battery_kwh=_battery_kwh(booking),
        soc_now=booking.request.soc_now / 100,
        soc_target=booking.request.soc_target / 100,
        vehicle_model=booking.request.vehicle_model,
        curve_id=curve_id,
        curve_version=curve_version,
        curve_reference_kw=curve_reference_kw,
        charging_efficiency=pin.effective_efficiency if pin else None,
    )


def _battery_kwh(booking: Booking) -> float | None:
    """Dung lượng khả dụng: lấy từ danh mục xe; xe lạ thì suy từ năng lượng / Δ%pin."""
    if booking.vehicle_pin is not None:
        return booking.vehicle_pin.usable_capacity_kwh
    from src.services import catalog  # import trễ như get_runtime: tránh vòng import

    snapshot = catalog.active_vehicle_catalog()
    spec = snapshot.specs().get(booking.request.vehicle_model) if snapshot is not None else None
    if spec is not None:
        return spec.usable_capacity_kwh
    delta = (booking.request.soc_target - booking.request.soc_now) / 100
    return booking.energy.battery_energy_kwh / delta if delta > 0 else None


def _remember_executed(rt_ref: list[StationRuntime], entry: DecisionLogEntry) -> None:
    if rt_ref and entry.executed:
        rt_ref[0].recent_commands.append(entry.command)
    if rt_ref and entry.verdict is not None and not entry.verdict.passed:
        rt_ref[0].recorder.blocked_commands += 1


# ---- live --------------------------------------------------------------------------------

_live: StationRuntime | None = None


def require_fresh_primary_runtime() -> None:
    if _live is not None:
        raise RuntimeError("Primary Runtime đã được khởi tạo. Hãy khởi động lượt demo riêng.")


def _live_clock(config: StationConfig, origin: datetime | None = None) -> SimulationClock:
    tz = ZoneInfo(config.timezone)
    scale = get_settings().sim_time_scale
    origin = origin if origin is not None else datetime.now(UTC).astimezone(tz)
    return SimulationClock(origin_station_time=origin, time_scale=scale)


def primary_station_profile_id() -> str:
    from src.services import catalog

    if _live is not None and _live.station_profile_id is not None:
        return _live.station_profile_id
    return catalog.station_profile_id()


def primary_interaction_mode() -> Literal["freeze", "continuous"]:
    """The immutable mode of the process-owned runtime, not a client preference."""
    return _live.interaction_mode if _live is not None else get_settings().interaction_mode


def primary_station_config() -> StationConfig:
    from src.services import catalog

    if _live is not None:
        return _live.config.model_copy(deep=True)
    return catalog.load_station_config()


def primary_station_now() -> datetime | None:
    """Read the current station clock without constructing a new live runtime."""
    return _live.clock() if _live is not None else None


def primary_policy_id() -> str:
    if _live is not None and hasattr(_live.scheduler, "policy_id"):
        return _live.scheduler.policy_id
    return live_policy(primary_station_config())[0]


def enable_policy_packs(packs: str | None = None) -> list[str]:
    """PR-O4 (f6c109d D-21): register the opt-in policy packs of `POLICY_PACKS` (idempotent). Returns the ids they provide.

    Packs register on demand only (never at import), so an empty setting keeps the default registry unchanged."""
    from src.optimizer.operational_v2 import register_operational_v2_policies
    from src.optimizer.realtime_v3 import register_realtime_v3_policies
    from src.optimizer.showcase_rnd_policies import register_showcase_rnd_policies

    names = [n for n in (get_settings().policy_packs if packs is None else packs).split(",") if n]
    ids: list[str] = []
    for name in names:
        ids += register_operational_v2_policies()  # realtime_v3 builds on operational_v2 components
        ids += register_showcase_rnd_policies()  # PR-L1: M3a-RCL (O4 roadmap item), with operational_v2
        if name in ("realtime_v3", "bbf"):
            ids += register_realtime_v3_policies()
        if name == "bbf":
            from src.optimizer.bbf import register_bbf_policies  # ADR-023 controlled integration (opt-in)

            ids += register_bbf_policies()
    return ids


def get_runtime(
    *, interactive: "InteractiveScenario | None" = None, authority: "RunAuthority | None" = None
) -> StationRuntime:
    """Runtime của chế độ chạy thật — dựng LƯỜI ở lần gọi đầu, giữ lại cho các lần sau.

    Dựng lười (không dựng trong lifespan) để app vẫn khởi động khi DB chậm. Khi dựng: nạp
    repository.latest_plan() + booking còn hiệu lực (NFR: simulator mất trạng thái thì giữ lịch gần nhất
    và cảnh báo — xe đang cắm trước khi restart được coi như đang chờ và gán lại).
    """
    global _live
    if interactive is not None:
        require_fresh_primary_runtime()
    if _live is not None:
        if _live.authority is not None:
            from src.services import repository

            if repository.current_run_scope() != _live.authority.scope:
                raise DomainError(ErrorCode.STALE_RUN, "Runtime thuộc run khác")
            _live.authority.require_local()
        return _live
    from src.services import catalog, control_loop, decision_trace, event_bus, realtime, repository

    if interactive is None and get_settings().interactive_scenario:
        raise DomainError(ErrorCode.COPILOT_NOT_READY, "Interactive Scenario chưa hoàn tất khởi động")
    profile = interactive.profile if interactive is not None else catalog.station_profile_id()
    config = catalog.load_station_config(profile)

    def scenario_clock() -> datetime:
        return rt._interactive_now()

    if interactive is not None:
        sim_clock = None
        station = make_station(config, interactive.start)
        station.reset(interactive.scenario)
        # The real-time anchor is installed after startup settlement.
        clock_fn = scenario_clock
    else:
        clock_obj = _live_clock(config)
        sim_clock = clock_obj if isinstance(clock_obj, SimulationClock) else None
        clock_fn = sim_clock.now if sim_clock is not None else clock_obj
        station = make_station(config, clock_fn())
    rt_ref: list[StationRuntime] = []

    def bound(fn):
        def call(*args, **kwargs):
            with authority.bind() if authority is not None else nullcontext():
                return fn(*args, **kwargs)

        return call

    def log_decision(entry: DecisionLogEntry) -> None:
        bound(repository.append_decision)(entry)
        _remember_executed(rt_ref, entry)

    async def notify(message: WsMessage, resident_id: str | None) -> None:
        if authority is not None:
            await authority.verify()
            with authority.bind():
                await _notify(message, resident_id)
        else:
            await _notify(message, resident_id)

    async def _notify(message: WsMessage, resident_id: str | None) -> None:
        run_id = authority.run_id if authority else None
        if message.type == WsMessageType.SITE_OCCUPANCY:
            # G24: trạng thái công khai của bãi — mọi cư dân đang kết nối đều nhận, không kèm dữ liệu riêng tư.
            await realtime.broadcast(message, role=Role.RESIDENT, to_residents=True, run_id=run_id)
            return
        if resident_id is None:
            await realtime.broadcast(message, role=Role.OPERATOR, run_id=run_id)
            if authority is not None and message.type == WsMessageType.STATION_SNAPSHOT:
                from src.services import station_service

                public = station_service.site_map_for(rt_ref[0], None)
                await realtime.broadcast(
                    WsMessage(
                        type=WsMessageType.SITE_OCCUPANCY,
                        payload=public.model_dump(mode="json"),
                        sent_at=message.sent_at,
                    ),
                    role=Role.RESIDENT,
                    to_residents=True,
                    run_id=run_id,
                )
            return
        if message.type == WsMessageType.APPROVAL_REQUEST:
            approval = Approval.model_validate(message.payload)
            note = Notification(
                notification_id=approval.approval_id,
                kind=NotificationKind.APPROVAL_REQUEST,
                title="Cần bạn đồng ý điều chỉnh lịch sạc",
                body=approval.impact_summary,
                created_at=message.sent_at,
                approval_id=approval.approval_id,
            )
            repository.add_notification(resident_id, note)
            await realtime.broadcast(
                WsMessage(
                    type=WsMessageType.NOTIFICATION, payload=note.model_dump(mode="json"), sent_at=message.sent_at
                ),
                user_id=resident_id,
                run_id=run_id,
            )
        await realtime.broadcast(message, user_id=resident_id, run_id=run_id)

    store = RuntimeStore(
        active_bookings=bound(lambda: repository.list_bookings(statuses=ACTIVE)),
        get_booking=bound(repository.get_booking),
        save_booking=bound(repository.save_booking),
        save_plan=bound(repository.save_plan),
        record_event=bound(repository.append_event),
        record_load=bound(repository.append_load_point),
        pending_approvals=bound(lambda: repository.list_approvals(status=ApprovalStatus.PENDING)),
        add_notification=bound(repository.add_notification),
        save_trace=bound(decision_trace.persist),
    )
    rt = StationRuntime(
        config=config,
        tariff=catalog.load_tariff().model_copy(deep=True),
        simulator=station,
        scheduler=live_scheduler(config, station),
        clock=clock_fn,
        sinks=DispatchSinks(log_decision=log_decision, save_approval=bound(repository.save_approval), notify=notify),
        store=store,
        plan=repository.latest_plan(),
        station_profile_id=profile,
        interaction_mode=get_settings().interaction_mode,
        catalog_provenance=_catalog_provenance(config),
        simulation_clock=sim_clock,
        interactive=interactive,
        authority=authority,
    )
    rt_ref.append(rt)
    rt.deliver = control_loop.deliver_pending  # Final Acceptance §1.2: sự kiện của sync_clock → control_loop
    try:
        rt.loop = asyncio.get_running_loop()
    except RuntimeError:
        pass  # dựng từ threadpool: on_event / run_forever ghi lại vòng sự kiện ở lần chạy đầu
    restored = store.active_bookings()
    for booking in restored:
        rt.simulator.upsert_vehicle(visit_of(booking, rt.simulator.now))
    if restored or rt.plan:
        logger.warning(
            "Khởi động lại runtime: nạp %d booking hiệu lực + lịch v%s; trạng thái cắm/công suất trước đó đã mất",
            len(restored),
            rt.plan.version if rt.plan else "-",
        )
    event_bus.subscribe(None, lambda event: control_loop.on_event(event, rt))
    _live = rt
    return rt


def reset_runtime() -> None:
    """Bỏ runtime đang giữ — dùng trong test và khi vận hành đổi chiến lược."""
    global _live
    from src.services import event_bus

    _live = None
    event_bus.clear()


# ---- benchmark ---------------------------------------------------------------------------


def build_sim_runtime(
    scenario: Scenario,
    strategy: StrategyName | str,
    config: StationConfig,
    tariff: TariffSnapshot,
    start: datetime,
    engine: str | None = None,
    *,
    parameters: dict | None = None,
    station_profile_id: str | None = None,
) -> StationRuntime:
    """Runtime cho MỘT lần chạy benchmark: simulator mới, đồng hồ mô phỏng, store + sinks vào bộ nhớ.

    Đồng hồ = đồng hồ của simulator (simulation_service tự gọi simulator.step). Yêu cầu phê duyệt trong
    benchmark không có người trả lời → hết hạn = không thực thi (AC4), đúng như vận hành thật.
    `parameters`: None ⇒ như runtime live (`policy_parameters(config, strategy)`, Final Acceptance §3.1); dict ⇒ tường
    minh (thí nghiệm), `{}` = tham số mặc định của registry.
    """
    config = config.model_copy(deep=True)
    simulator = make_station(config, start, engine)
    simulator.reset(scenario)
    params = policy_parameters(config, strategy) if parameters is None else dict(parameters)
    scheduler = make_scheduler(strategy, lambda: simulator, parameters=params or None)
    return _memory_runtime(
        simulator,
        scheduler,
        config,
        tariff.model_copy(deep=True),
        station_profile_id=station_profile_id,
        catalog_provenance=_catalog_provenance(config),
    )


def fork_runtime(rt: StationRuntime, bookings: list[Booking]) -> StationRuntime:
    """Runtime what-if cho admission: bản fork của trạm + CÙNG policy, control_loop, Guard; store trong bộ nhớ.

    Trạm live không đổi. Phê duyệt đang chờ, lệnh gần đây (anti_flapping), booking đã từ chối và lịch hiện hành được
    chép sang để bản fork đi đúng đường như runtime thật (PHASE3_DESIGN §6).
    """
    fork = rt.simulator.fork()
    # Final Review §4.4: thuật toán của bản fork là bản ĐÃ CÔ LẬP bởi `StationKernel.fork` (thành phần có trạng thái
    # được fork / copy; thành phần khai báo stateless dùng chung — cùng object như trước). Không gắn lại bản live.
    kernel = getattr(fork, "kernel", None)
    live_algorithms = getattr(rt.scheduler, "algorithms", None)
    if kernel is not None:
        algorithms = kernel.algorithms
    else:
        algorithms = live_algorithms() if callable(live_algorithms) else None
    scheduler = make_scheduler(
        rt.scheduler.name,
        lambda: fork,
        algorithms,
        parameters=deepcopy(getattr(rt.scheduler, "parameters", None)) or None,
    )
    # Provenance (Final Acceptance §3.2): bản fork chạy CÙNG thành phần đã resolve của live ⇒ cùng metadata.
    scheduler.metadata = deepcopy(getattr(rt.scheduler, "metadata", None) or {})
    if hasattr(scheduler, "deadline_mode"):
        # Cycle 3 (D-15, nguồn f6c109d): a what-if is a simulation — no wall-clock decision deadline in the fork
        # (deterministic answer independent of the shared solver queue); time-dependent solver caps are reported, not
        # hidden. Only DEADLINE_POLICIES read the deadline ⇒ B0–M3b / OV2 forks unchanged.
        scheduler.deadline_mode = "simulation"
    config = fork.config if getattr(rt.simulator, "config", None) is rt.config else rt.config.model_copy(deep=True)
    frt = _memory_runtime(
        fork,
        scheduler,
        config,
        rt.tariff.model_copy(deep=True),
        bookings=[b.model_copy(deep=True) for b in bookings],
        approvals=[a.model_copy(deep=True) for a in rt.store.pending_approvals()],
        catalog_provenance=deepcopy(rt.catalog_provenance),
    )
    frt.plan = rt.plan.model_copy(deep=True) if rt.plan is not None else None
    frt.station_profile_id = rt.station_profile_id
    frt.recent_commands.extend(c.model_copy(deep=True) for c in rt.recent_commands)
    frt.rejected_booking_ids.update(rt.rejected_booking_ids)
    frt.safety_hold_booking_ids.update(rt.safety_hold_booking_ids)
    with rt._clock_lock:
        frt._pending_safety = {eid: ev.model_copy(deep=True) for eid, ev in rt._pending_safety.items()}
        frt._acknowledged_safety = deque(rt._acknowledged_safety, maxlen=OUTBOX_MAX)
        frt._safety_attempts = rt._safety_attempts
    return frt


def _memory_runtime(
    simulator,
    scheduler: Scheduler,
    config: StationConfig,
    tariff: TariffSnapshot,
    *,
    bookings: list[Booking] = (),
    approvals: list[Approval] = (),
    station_profile_id: str | None = None,
    catalog_provenance: CatalogProvenance | None = None,
) -> StationRuntime:
    store_bookings: dict[str, Booking] = {b.booking_id: b for b in bookings}
    store_approvals: dict[str, Approval] = {a.approval_id: a for a in approvals}
    rt_ref: list[StationRuntime] = []

    async def notify(message: WsMessage, resident_id: str | None) -> None:
        return None

    def record_load(point: LoadPoint) -> None:
        if rt_ref:
            rt_ref[0].recorder.load_trace.append(point)

    store = RuntimeStore(
        active_bookings=lambda: [b for b in store_bookings.values() if b.status in ACTIVE],
        get_booking=store_bookings.get,
        save_booking=lambda b: store_bookings.__setitem__(b.booking_id, b),
        save_plan=lambda plan: None,
        record_event=lambda event: None,
        record_load=record_load,
        pending_approvals=lambda: [a for a in store_approvals.values() if a.status == ApprovalStatus.PENDING],
        add_notification=lambda resident_id, note: None,
        save_trace=lambda trace, closed: rt_ref[0].recorder.decision_traces.append(trace) if closed else None,
    )
    rt = StationRuntime(
        config=config,
        tariff=tariff,
        simulator=simulator,
        scheduler=scheduler,
        clock=lambda: simulator.now,
        sinks=DispatchSinks(
            log_decision=lambda entry: _remember_executed(rt_ref, entry),
            save_approval=lambda a: store_approvals.__setitem__(a.approval_id, a),
            notify=notify,
        ),
        store=store,
        live=False,
        station_profile_id=station_profile_id,
        catalog_provenance=catalog_provenance,
    )
    rt_ref.append(rt)
    return rt
