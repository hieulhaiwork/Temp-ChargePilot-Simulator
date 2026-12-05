"""Hợp đồng tín hiệu áp lực ARDM F07-IF (C-08, G1 B-24)."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models.ardm_contracts import Interval, UtcInstant


class PressureState(StrEnum):
    """Giá trị của trạng thái tín hiệu theo C-08."""

    NORMAL = "NORMAL"
    PEAK = "PEAK"
    OVERLOADED = "OVERLOADED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class PressureSignal(BaseModel):
    """Tín hiệu bất định mà bên tiêu thụ dùng để giữ nguyên claim và grace.

    Mô hình chỉ nhận giá trị đã được bên gọi chuẩn bị theo mốc as_of. Bên gọi
    phải dựa trên thông tin có known_at <= as_of, kể cả khi mô tả khoảng dự kiến.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = Field(min_length=1)
    signal_id: str = Field(min_length=1)
    as_of: UtcInstant
    zone: Literal["AC", "DC"]
    window: Interval
    forward_window: Interval | None = None
    connector_ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    energy_ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    queue_len: int | None = Field(default=None, ge=0, strict=True)
    state: PressureState
    reason: str = Field(min_length=1)
    thresholds_ref: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_interface(self) -> "PressureSignal":
        if self.state != PressureState.INSUFFICIENT_DATA:
            raise ValueError("F07-IF chỉ được phát trạng thái INSUFFICIENT_DATA")
        if self.window.end != self.as_of:
            raise ValueError("window phải kết thúc tại as_of")
        if self.forward_window is not None and self.forward_window.start < self.as_of:
            raise ValueError("forward_window phải bắt đầu từ as_of trở đi")
        return self
