"""Kiểu dùng chung của ARDM (G1 contract 1.0-g1, W0-C1 §2).

F01 chỉ tạo `PolicySnapshotRef` và `ClockDomain` (R05). F02-CORE sở hữu module này về sau và
chỉ thêm kiểu mới (additive): Interval, Verdict, VerdictKind, ReasonCode, LatencyScope, ...
Module thuần dữ liệu: chỉ stdlib + pydantic.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SHA256_HEX_PATTERN = r"^[0-9a-f]{64}$"  # sha256 chữ thường, đúng dạng ReservationPolicy.content_hash()


def _as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcInstant = Annotated[AwareDatetime, AfterValidator(_as_utc)]


class ClockDomain(StrEnum):
    """Miền đồng hồ của một quyết định (bỏ REPLAY — W0-R1 C-10/C-11)."""

    LIVE = "LIVE"
    SYNTHETIC = "SYNTHETIC"


class PolicySnapshotRef(BaseModel):
    """Tham chiếu bất biến tới một policy snapshot — dùng ở MỌI nơi (C-01..C-04, C-10).

    Không có `policy_version: str` riêng (F01-AC-06).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str = Field(min_length=1)
    version: int = Field(ge=1, strict=True)
    content_hash: str = Field(pattern=SHA256_HEX_PATTERN)


class Verdict(StrEnum):
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    INDETERMINATE = "INDETERMINATE"


class VerdictKind(StrEnum):
    POLICY = "POLICY"
    PHYSICAL = "PHYSICAL"


class ReasonCode(StrEnum):
    """Các giá trị trên wire của DemandEvent v1, §4."""

    NONE = "NONE"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"
    BOOKING_NOT_FOUND = "BOOKING_NOT_FOUND"
    BOOKING_CONFLICT = "BOOKING_CONFLICT"
    REVISION_MISMATCH = "REVISION_MISMATCH"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    QUOTE_EXPIRED = "QUOTE_EXPIRED"
    QUOTE_CONSUMED = "QUOTE_CONSUMED"
    TERMS_CHANGED = "TERMS_CHANGED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    CONSENT_DENIED = "CONSENT_DENIED"
    ALLOCATION_CONFLICT = "ALLOCATION_CONFLICT"
    ALLOCATION_FRAGMENTED = "ALLOCATION_FRAGMENTED"
    POLICY_ARRIVAL_IN_PAST = "POLICY_ARRIVAL_IN_PAST"
    POLICY_LEAD_TOO_SHORT = "POLICY_LEAD_TOO_SHORT"
    POLICY_HORIZON_EXCEEDED = "POLICY_HORIZON_EXCEEDED"
    POLICY_DWELL_EXCEEDED = "POLICY_DWELL_EXCEEDED"
    POLICY_TERMS_INCONSISTENT = "POLICY_TERMS_INCONSISTENT"
    POLICY_GRACE_EXCEEDS_WINDOW = "POLICY_GRACE_EXCEEDS_WINDOW"
    PHYSICAL_CONNECTOR = "PHYSICAL_CONNECTOR"
    PHYSICAL_ENERGY = "PHYSICAL_ENERGY"
    PHYSICAL_VEHICLE_ALONE = "PHYSICAL_VEHICLE_ALONE"
    TIMEOUT = "TIMEOUT"
    FALLBACK = "FALLBACK"
    SOLVER_UNCERTAIN = "SOLVER_UNCERTAIN"
    HORIZON_CENSORED = "HORIZON_CENSORED"
    SNAPSHOT_STALE = "SNAPSHOT_STALE"
    ROBUST_GAP = "ROBUST_GAP"
    RELAXATION_GAP = "RELAXATION_GAP"
    POLICY_GAP = "POLICY_GAP"
    OCCUPANCY_POLICY_GAP = "OCCUPANCY_POLICY_GAP"
    BASELINE_NOT_CERTIFIED = "BASELINE_NOT_CERTIFIED"
    CONSENT_NONCONVEX = "CONSENT_NONCONVEX"
    EVIDENCE_MISSING = "EVIDENCE_MISSING"
    PRESENCE_UNKNOWN = "PRESENCE_UNKNOWN"
    OVERSTAY_UNCERTAIN = "OVERSTAY_UNCERTAIN"
    DC_OCCUPANCY_MODEL = "DC_OCCUPANCY_MODEL"
    RELEASE_PENDING = "RELEASE_PENDING"
    INFERRED_VEHICLE = "INFERRED_VEHICLE"
    RUNTIME_LAG = "RUNTIME_LAG"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    SAFETY_PENDING = "SAFETY_PENDING"
    CONSENT_PENDING = "CONSENT_PENDING"
    POLICY_MISSING = "POLICY_MISSING"
    LEDGER_UNSAFE = "LEDGER_UNSAFE"
    WRITE_FAILED = "WRITE_FAILED"
    PROCESS_INTERRUPTED = "PROCESS_INTERRUPTED"


class LatencyScope(StrEnum):
    KERNEL = "KERNEL"
    ADMISSION_E2E = "ADMISSION_E2E"
    RT_E2E = "RT_E2E"


class LatencySegment(StrEnum):
    EVENT_ENQUEUED = "event_enqueued"
    DECISION_LOCK_WAIT = "decision_lock_wait"
    KERNEL = "kernel"
    BUSINESS_GUARD = "business_guard"
    ACTUATION = "actuation"
    PERSIST_LEDGER = "persist_ledger"
    PERSIST_EVENT = "persist_event"
    PUBLISH = "publish"
    ADMISSION_REQUEST = "admission_request"
    ADMISSION_PRECHECK = "admission_precheck"
    ADMISSION_ROLLOUT = "admission_rollout"
    QUOTE_PERSIST = "quote_persist"


class LatencySpan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    span_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    scope: LatencyScope
    segment: LatencySegment
    start_ns: int = Field(ge=0, strict=True)
    end_ns: int = Field(ge=0, strict=True)
    clock_domain: ClockDomain
    parent_span_id: str | None = Field(default=None, min_length=1)
    outcome: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def ordered(self) -> "LatencySpan":
        if self.end_ns < self.start_ns:
            raise ValueError("end_ns phải từ start_ns trở đi")
        if self.parent_span_id == self.span_id:
            raise ValueError("Span không thể là cha của chính nó")
        if self.segment == LatencySegment.KERNEL and self.scope != LatencyScope.KERNEL:
            raise ValueError("Segment kernel phải thuộc scope KERNEL")
        if self.segment in {
            LatencySegment.ADMISSION_PRECHECK,
            LatencySegment.ADMISSION_ROLLOUT,
            LatencySegment.QUOTE_PERSIST,
        } and (self.scope != LatencyScope.ADMISSION_E2E or self.parent_span_id is None):
            raise ValueError("Segment admission cần scope ADMISSION_E2E và span cha")
        if self.segment == LatencySegment.ADMISSION_REQUEST and (
            self.scope != LatencyScope.ADMISSION_E2E or self.parent_span_id is not None
        ):
            raise ValueError("Span gốc admission cần scope ADMISSION_E2E")
        return self


class Interval(BaseModel):
    """Khoảng hữu hạn nửa mở, lưu ở UTC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: UtcInstant
    end: UtcInstant

    @model_validator(mode="after")
    def ordered(self) -> "Interval":
        if self.start >= self.end:
            raise ValueError("start phải trước end")
        return self

    def overlaps(self, other: "Interval") -> bool:
        return self.start < other.end and other.start < self.end


class ObligationState(StrEnum):
    CONFIRMED = "CONFIRMED"
    CHECKED_IN = "CHECKED_IN"
    QUEUED = "QUEUED"
    CHARGING = "CHARGING"
    TARGET_REACHED = "TARGET_REACHED"
    CANCELLED = "CANCELLED"
    NO_SHOW_PENDING = "NO_SHOW_PENDING"
    NO_SHOW = "NO_SHOW"
    DISPUTED = "DISPUTED"
    FULFILLED = "FULFILLED"
    RELEASED = "RELEASED"


class OccupancyState(StrEnum):
    NOT_ARRIVED = "NOT_ARRIVED"
    PRESENT = "PRESENT"
    PLUGGED = "PLUGGED"
    UNKNOWN = "UNKNOWN"
    DEPARTED = "DEPARTED"
    QUEUE_LEFT = "QUEUE_LEFT"
