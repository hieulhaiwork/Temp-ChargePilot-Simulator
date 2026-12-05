"""Oracle cho hợp đồng C-08, F07-AC-01 và quyết định G1 B-24."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from src.models.ardm_contracts import Interval
from src.models.pressure import PressureSignal, PressureState

AS_OF = datetime(2026, 12, 3, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)


def signal_fields() -> dict:
    return {
        "schema_version": "1",
        "signal_id": "pressure-1",
        "as_of": AS_OF,
        "zone": "AC",
        "window": {"start": AS_OF - STEP, "end": AS_OF},
        "state": "INSUFFICIENT_DATA",
        "reason": "Chưa đủ dữ liệu lịch sử",
        "thresholds_ref": "pending",
    }


@pytest.mark.parametrize("zone", ["AC", "DC"])
def test_ardm_f07_if_only_emits_insufficient_data_with_metrics_optional(zone: str) -> None:
    signal = PressureSignal.model_validate(signal_fields() | {"zone": zone})

    assert signal.zone == zone
    assert signal.state is PressureState.INSUFFICIENT_DATA
    assert signal.connector_ratio is None
    assert signal.energy_ratio is None
    assert signal.queue_len is None
    assert signal.forward_window is None


@pytest.mark.parametrize("state", ["NORMAL", "PEAK", "OVERLOADED", "HIGH"])
def test_ardm_f07_if_rejects_other_states(state: str) -> None:
    with pytest.raises(ValidationError):
        PressureSignal.model_validate(signal_fields() | {"state": state})


def test_ardm_f07_ac_01_backward_and_forward_windows_are_separate() -> None:
    local_zone = timezone(timedelta(hours=7))
    backward = {"start": (AS_OF - STEP).astimezone(local_zone), "end": AS_OF.astimezone(local_zone)}
    forward = {"start": AS_OF, "end": AS_OF + STEP}
    signal = PressureSignal.model_validate(
        signal_fields() | {"as_of": AS_OF.astimezone(local_zone), "window": backward, "forward_window": forward}
    )

    assert signal.as_of.tzinfo is UTC
    assert signal.window == Interval(start=AS_OF - STEP, end=AS_OF)
    assert signal.forward_window == Interval(start=AS_OF, end=AS_OF + STEP)
    assert PressureSignal.model_validate_json(signal.model_dump_json()) == signal


@pytest.mark.parametrize(
    ("window_patch", "message"),
    [
        ({"window": {"start": AS_OF - STEP, "end": AS_OF + STEP}}, "window phải kết thúc"),
        ({"window": {"start": AS_OF - 2 * STEP, "end": AS_OF - STEP}}, "window phải kết thúc"),
        ({"window": {"start": AS_OF, "end": AS_OF}}, "start phải trước end"),
        ({"forward_window": {"start": AS_OF - STEP, "end": AS_OF + STEP}}, "forward_window phải bắt đầu"),
    ],
)
def test_ardm_f07_ac_01_rejects_invalid_window_bounds(window_patch: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        PressureSignal.model_validate(signal_fields() | window_patch)


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"as_of": AS_OF.replace(tzinfo=None)},
        {"zone": "OTHER"},
        {"connector_ratio": -0.1},
        {"energy_ratio": float("inf")},
        {"queue_len": -1},
        {"queue_len": True},
    ],
)
def test_ardm_f07_if_rejects_invalid_field_values(invalid_fields: dict) -> None:
    with pytest.raises(ValidationError):
        PressureSignal.model_validate(signal_fields() | invalid_fields)


def test_ardm_f07_if_preserves_available_metrics() -> None:
    signal = PressureSignal.model_validate(
        signal_fields() | {"connector_ratio": 0.0, "energy_ratio": 1.5, "queue_len": 0}
    )
    assert (signal.connector_ratio, signal.energy_ratio, signal.queue_len) == (0.0, 1.5, 0)
    assert signal.state is PressureState.INSUFFICIENT_DATA
