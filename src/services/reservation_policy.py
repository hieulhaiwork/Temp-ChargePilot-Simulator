"""Nạp và áp chính sách đặt chỗ (ARDM F01, C-01).

- Loader: `config/reservation_policy.yaml`; file thiếu ⇒ trả None (F03 ⇒ INDETERMINATE(POLICY_MISSING));
  file có mà sai ⇒ raise ngay (fail loudly, không clamp, không mặc định).
- Pre-check thuần (không I/O): cửa sổ đến (P-HZ / P-LEAD / P-PAST) và ràng buộc dwell (T-2 / T-4).
"""

from datetime import datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import yaml

from src.models.reservation_policy import PolicySnapshot, PressureState, ReservationPolicy

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "reservation_policy.yaml"
_ROOT_KEY = "reservation_policy"


class PolicyViolation(StrEnum):
    POLICY_HORIZON_EXCEEDED = "POLICY_HORIZON_EXCEEDED"
    POLICY_LEAD_TOO_SHORT = "POLICY_LEAD_TOO_SHORT"
    POLICY_ARRIVAL_IN_PAST = "POLICY_ARRIVAL_IN_PAST"
    POLICY_ORDER_VIOLATED = "POLICY_ORDER_VIOLATED"  # a < T, T <= D
    POLICY_DWELL_EXCEEDED = "POLICY_DWELL_EXCEEDED"


def load_reservation_policy_from(path: Path) -> ReservationPolicy | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or set(data) != {_ROOT_KEY}:
        raise ValueError(f"{path}: chỉ được có đúng một khoá gốc '{_ROOT_KEY}'")
    block = data[_ROOT_KEY]
    if not isinstance(block, dict):
        raise ValueError(f"{path}: '{_ROOT_KEY}' phải là mapping")
    return ReservationPolicy.model_validate(block)


@lru_cache(maxsize=1)
def load_reservation_policy() -> ReservationPolicy | None:
    return load_reservation_policy_from(CONFIG_PATH)


def freeze_snapshot(
    policy: ReservationPolicy,
    *,
    frozen_at: datetime,
    pressure: PressureState = PressureState.INSUFFICIENT_DATA,
    nominal_start_frozen: datetime | None = None,
) -> PolicySnapshot:
    """Đóng băng policy tại confirm: grace được phân giải thành một Duration, không đổi sau đó (X-7)."""
    # Bản sao độc lập (đã revalidate, các map lồng nhau là FrozenMap): snapshot không dùng chung đối tượng với
    # policy được cache của loader nên không bị ảnh hưởng nếu policy gốc bị thay.
    own = ReservationPolicy.model_validate(policy.model_dump(mode="python"))
    return PolicySnapshot(
        policy_id=own.policy_id,
        version=own.version,
        frozen_at=frozen_at,
        content_hash=own.content_hash(),
        values=own,
        arrival_grace_minutes_frozen=policy.arrival_grace.resolve_minutes(pressure),
        nominal_start_frozen=nominal_start_frozen,
    )


def check_arrival_window(
    policy: ReservationPolicy, *, now: datetime, requested_arrival: datetime
) -> PolicyViolation | None:
    """Biên đóng: min_lead <= a - now <= booking_horizon. Chỉ áp cho RESERVATION (walk-in miễn)."""
    delta = requested_arrival - now
    if delta < timedelta(0):
        return PolicyViolation.POLICY_ARRIVAL_IN_PAST
    if delta < timedelta(minutes=policy.min_lead_minutes):
        return PolicyViolation.POLICY_LEAD_TOO_SHORT
    if delta > timedelta(minutes=policy.booking_horizon_minutes):
        return PolicyViolation.POLICY_HORIZON_EXCEEDED
    return None


def check_dwell_terms(
    policy: ReservationPolicy,
    *,
    zone: str,
    arrival: datetime,
    soc_deadline: datetime,
    planned_departure: datetime,
    nominal_start_frozen: datetime | None = None,
) -> PolicyViolation | None:
    """T-2 (a < T <= D) và T-4 (D - nominal_start_frozen <= max_dwell; biên bằng vẫn qua).

    T = `soc_deadline` (target), D = `planned_departure` (giờ rời DỰ KIẾN khai báo lúc đặt; giờ rút thật là bằng
    chứng quan sát, không biết tại confirm). D là BẮT BUỘC, không có mặc định. Booking cũ chỉ có `deadline` (T=D)
    cần adapter legacy tường minh, có hạn dùng (B-10) — adapter đó thuộc F02-CORE, không suy diễn ở đây.
    """
    if soc_deadline <= arrival:
        return PolicyViolation.POLICY_ORDER_VIOLATED
    if soc_deadline > planned_departure:
        return PolicyViolation.POLICY_ORDER_VIOLATED
    start = nominal_start_frozen if nominal_start_frozen is not None else arrival
    if planned_departure - start > timedelta(minutes=policy.max_dwell_minutes[zone]):
        return PolicyViolation.POLICY_DWELL_EXCEEDED
    return None


def reserved_interval(
    policy: ReservationPolicy, *, zone: str, arrival: datetime, planned_departure: datetime
) -> tuple[datetime, datetime]:
    """T-3 / B-13: `[arrival, β)` với β = D + departure_grace[zone]. Chỉ để tính khoảng đặt trước, không bao giờ
    giải phóng occupancy vật lý."""
    if planned_departure <= arrival:
        raise ValueError("planned_departure phải sau arrival")
    return arrival, planned_departure + timedelta(minutes=policy.departure_grace_minutes[zone])
