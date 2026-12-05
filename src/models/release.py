"""Hợp đồng C-06 cho quyết định giải phóng ARDM F05-IF.

G1 B-23 giới hạn node interface này ở quyết định ``NONE``. Các giá trị enum còn
lại được giữ trong hợp đồng wire để Wave 4 có thể mở rộng mà không đổi tên.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models.ardm_contracts import Interval, UtcInstant


class ReleaseKind(StrEnum):
    NONE = "NONE"
    RELEASE_OCCUPANCY = "RELEASE_OCCUPANCY"
    RELEASE_OBLIGATION = "RELEASE_OBLIGATION"


class ReleaseBasis(StrEnum):
    NO_SHOW_AFTER_GRACE = "NO_SHOW_AFTER_GRACE"
    PHYSICAL_DEPARTURE = "PHYSICAL_DEPARTURE"
    PRESSURE_RULE = "PRESSURE_RULE"
    CANCEL_WITH_VEHICLE_ABSENT = "CANCEL_WITH_VEHICLE_ABSENT"


EventId = Annotated[str, Field(min_length=1)]


class ReleaseDecision(BaseModel):
    """Kết quả fail-safe của F05-IF; node này chưa được phép giải phóng claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision_id: str = Field(min_length=1)
    booking_id: str = Field(min_length=1)
    booking_revision: int = Field(ge=1, strict=True)
    kind: ReleaseKind
    basis: ReleaseBasis | None = None
    released_interval: Interval | None = None
    as_of: UtcInstant
    evidence_refs: list[EventId]
    pressure_ref: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def enforce_interface_scope(self) -> "ReleaseDecision":
        if self.kind != ReleaseKind.NONE:
            raise ValueError("F05-IF chỉ được phát quyết định NONE")
        if self.basis is not None:
            raise ValueError("Quyết định NONE không được có basis")
        if self.released_interval is not None:
            raise ValueError("Quyết định NONE không được có released_interval")
        if self.pressure_ref is not None:
            raise ValueError("Quyết định NONE không được có pressure_ref")
        return self
