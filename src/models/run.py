"""Immutable server-owned database scope, independent of client-supplied identifiers."""

from dataclasses import dataclass

from pydantic import BaseModel

from src.models.api import StationOverview
from src.models.charging import Booking
from src.models.events import StationEvent
from src.models.station import StationConfig


class RunOwnershipLostError(RuntimeError):
    """PostgreSQL no longer recognizes the captured run as the owner."""


class StaleRunScopeError(RuntimeError):
    """The captured scope belongs to a different runtime generation."""


class RunOwnershipUnavailableError(RuntimeError):
    """The database could not complete an ownership probe."""


@dataclass(frozen=True, slots=True)
class RunScope:
    run_id: str
    owner_fence: str
    lock_pid: int


class DemoFinalStation(BaseModel):
    """Frozen operator view of this process's completed run, never a history selector."""

    station: StationOverview
    bookings: list[Booking]
    events: list[StationEvent]
    config: StationConfig
    policy_id: str
