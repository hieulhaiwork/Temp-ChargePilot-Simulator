"""Hợp đồng ReservationPolicy / PolicySnapshot (ARDM F01, contract C-01, G1 1.0-g1).

Quy tắc:
- KHÔNG có giá trị mặc định cho tham số chính sách: thiếu giá trị ⇒ lỗi nạp (F03 trả
  INDETERMINATE(POLICY_MISSING) khi không có policy). Không clamp, không đoán.
- `extra="forbid"` (V-8): khoá lạ / đặt nhầm chỗ làm hỏng việc nạp.
- Tham số thời gian tách biệt với MPC `horizon_hours` (X-3) và không dùng `PlanningPolicyConfig`.
- Đơn vị phút / giây / ms nằm trong tên field. Không import module nào khác của src/models
  ngoài ardm_contracts (tránh vòng với station.py).
"""

import hashlib
import json
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from src.models.ardm_contracts import SHA256_HEX_PATTERN, PolicySnapshotRef


class FrozenMap(dict):
    """dict chỉ đọc: mọi thao tác ghi đều raise TypeError (snapshot bất biến sâu — X-7, P3).

    Vẫn là `dict` (so sánh bằng, JSON, pydantic dump đều như cũ); copy / deepcopy / pickle dựng lại bản chỉ đọc.
    """

    def _readonly(self, *args, **kwargs):
        raise TypeError("FrozenMap là chỉ đọc: policy đã đóng băng không được sửa tại chỗ")

    __setitem__ = __delitem__ = __ior__ = _readonly
    clear = pop = popitem = setdefault = update = _readonly

    def __reduce__(self):
        return (FrozenMap, (dict(self),))

    def copy(self) -> "FrozenMap":
        return FrozenMap(self)

    def __hash__(self) -> int:  # type: ignore[override]
        return hash(frozenset(self.items()))


BOOKING_HORIZON_HARD_CAP_MINUTES = 720  # X-4: 12h, loader chặn cứng
RESERVATION_ZONES = ("AC", "DC")  # khớp ChargerZone.value; không import station.py (tránh vòng)

# Khoá của khối chính sách — dùng để phát hiện đặt nhầm chỗ ở station.yaml (V-8).
RESERVATION_POLICY_KEYS = frozenset(
    {
        "booking_horizon_minutes",
        "min_lead_minutes",
        "max_dwell_minutes",
        "arrival_grace",
        "departure_grace_minutes",
        "max_active_per_resident",
        "fee_policy",
        "quote_ttl_seconds",
        "admission_budget_ms",
        "admission_max_retries",
        "admission_total_budget_ms",
        "noshow_watermark_lag_minutes",
    }
)


class PressureState(StrEnum):
    """Trạng thái áp lực (F07). INSUFFICIENT_DATA = grace cố định cơ sở. F07 chỉ được thêm giá trị."""

    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"


class GraceKind(StrEnum):
    FIXED = "FIXED"
    BY_PRESSURE = "BY_PRESSURE"


class GraceRule(BaseModel):
    """Quy tắc arrival grace. Phân giải thành MỘT Duration tại confirm rồi đóng băng (X-7)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: GraceKind
    fixed_minutes: StrictInt | None = Field(default=None, ge=0)
    by_state_minutes: dict[PressureState, StrictInt] | None = None

    @field_validator("by_state_minutes", mode="after")
    @classmethod
    def _freeze_by_state(cls, value: dict | None) -> FrozenMap | None:
        return None if value is None else FrozenMap(value)

    @model_validator(mode="after")
    def _shape(self) -> "GraceRule":
        if self.kind == GraceKind.FIXED:
            if self.fixed_minutes is None:
                raise ValueError("arrival_grace.kind=FIXED cần fixed_minutes")
            if self.by_state_minutes is not None:
                raise ValueError("arrival_grace.kind=FIXED không nhận by_state_minutes")
        else:
            if self.fixed_minutes is not None:
                raise ValueError("arrival_grace.kind=BY_PRESSURE không nhận fixed_minutes")
            if not self.by_state_minutes:
                raise ValueError("arrival_grace.kind=BY_PRESSURE cần by_state_minutes")
            if PressureState.INSUFFICIENT_DATA not in self.by_state_minutes:
                raise ValueError("by_state_minutes bắt buộc có khoá INSUFFICIENT_DATA (grace cố định cơ sở)")
            if any(v < 0 for v in self.by_state_minutes.values()):
                raise ValueError("by_state_minutes phải >= 0")
        return self

    def resolve_minutes(self, pressure: PressureState = PressureState.INSUFFICIENT_DATA) -> int:
        """Một Duration (phút) tại thời điểm confirm. Trạng thái thiếu khoá ⇒ INSUFFICIENT_DATA."""
        if self.kind == GraceKind.FIXED:
            assert self.fixed_minutes is not None
            return self.fixed_minutes
        assert self.by_state_minutes is not None
        return self.by_state_minutes.get(pressure, self.by_state_minutes[PressureState.INSUFFICIENT_DATA])


def _zone_map(name: str, value: dict[str, int], *, positive: bool) -> dict[str, int]:
    if set(value) != set(RESERVATION_ZONES):
        raise ValueError(f"{name} cần đúng các khoá {list(RESERVATION_ZONES)}, nhận {sorted(value)}")
    for zone, minutes in value.items():
        if positive and minutes <= 0:
            raise ValueError(f"{name}[{zone}] phải > 0")
        if not positive and minutes < 0:
            raise ValueError(f"{name}[{zone}] phải >= 0")
    return value


class ReservationPolicy(BaseModel):
    """Giá trị chính sách đặt chỗ. Mọi trường bắt buộc, không mặc định (P1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    version: StrictInt = Field(ge=1)
    effective_from: AwareDatetime

    booking_horizon_minutes: StrictInt = Field(
        gt=0,
        le=BOOKING_HORIZON_HARD_CAP_MINUTES,
        description="0 < x <= 720; KHÔNG liên quan MPC horizon_hours",
    )
    min_lead_minutes: StrictInt = Field(ge=0)
    max_dwell_minutes: dict[str, StrictInt]
    arrival_grace: GraceRule
    departure_grace_minutes: dict[str, StrictInt]
    max_active_per_resident: Literal[1]  # tới DEC-VEHICLE migration (uq_bookings_one_active_per_resident)
    fee_policy: Literal["NO_FEE"]  # pilot: không phí đặt / hủy / no-show / overstay

    # Tham số thử nghiệm (đổi = policy version mới), không phải SLA.
    quote_ttl_seconds: StrictInt = Field(gt=0)
    admission_budget_ms: StrictInt = Field(gt=0)
    admission_max_retries: StrictInt = Field(ge=0)
    admission_total_budget_ms: StrictInt = Field(gt=0)
    noshow_watermark_lag_minutes: StrictInt = Field(ge=0)

    @field_validator("max_dwell_minutes", "departure_grace_minutes", mode="after")
    @classmethod
    def _freeze_zone_maps(cls, value: dict) -> FrozenMap:
        return FrozenMap(value)

    @model_validator(mode="after")
    def _cross_constraints(self) -> "ReservationPolicy":
        _zone_map("max_dwell_minutes", self.max_dwell_minutes, positive=True)
        _zone_map("departure_grace_minutes", self.departure_grace_minutes, positive=False)
        # T-1: 0 <= min_lead < booking_horizon <= 12h (cận trên đã ở Field)
        if self.min_lead_minutes >= self.booking_horizon_minutes:
            raise ValueError(
                f"min_lead_minutes={self.min_lead_minutes} phải < booking_horizon_minutes={self.booking_horizon_minutes}"
            )
        if self.admission_total_budget_ms < self.admission_budget_ms:
            raise ValueError("admission_total_budget_ms phải >= admission_budget_ms")
        return self

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def content_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class PolicySnapshot(BaseModel):
    """Snapshot bất biến, đóng băng tại confirm / modify (X-7, P3). Booking trỏ tới `ref`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str = Field(min_length=1)
    version: StrictInt = Field(ge=1)
    frozen_at: AwareDatetime
    content_hash: str = Field(pattern=SHA256_HEX_PATTERN)
    values: ReservationPolicy
    arrival_grace_minutes_frozen: StrictInt | None = Field(
        default=None, ge=0, description="Grace đã phân giải tại confirm; None khi snapshot chưa gắn với booking"
    )
    nominal_start_frozen: AwareDatetime | None = Field(
        default=None, description="Mốc dwell walk-in = τ_confirm gốc, không reset khi modify (R2-13)"
    )

    @model_validator(mode="after")
    def _consistent(self) -> "PolicySnapshot":
        if (self.policy_id, self.version) != (self.values.policy_id, self.values.version):
            raise ValueError("snapshot policy_id/version phải khớp values")
        if self.content_hash != self.values.content_hash():
            raise ValueError("content_hash không khớp nội dung values")
        frozen = self.arrival_grace_minutes_frozen
        if frozen is not None:
            rule = self.values.arrival_grace
            allowed = (
                {rule.fixed_minutes} if rule.kind == GraceKind.FIXED else set((rule.by_state_minutes or {}).values())
            )
            if frozen not in allowed:
                raise ValueError(
                    f"arrival_grace_minutes_frozen={frozen} không phải giá trị mà arrival_grace của policy có thể cho ra"
                )
        return self

    @property
    def ref(self) -> PolicySnapshotRef:
        return PolicySnapshotRef(policy_id=self.policy_id, version=self.version, content_hash=self.content_hash)
