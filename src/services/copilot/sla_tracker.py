"""SLA projections over the existing sandbox physics observer.

The AI-4 ledger continues to describe the effective booking at capture. This
observer records battery energy at each commitment's own deadline.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Any

from src.models.charging import Booking, ChargeRequest
from src.models.negotiation import (
    CohortDualSla,
    DeadlineOutcome,
    SlaEvidence,
    SlaStatus,
    SlaTotals,
    VehicleDualSla,
)

SLA_TOL_KWH = 1e-8


def evaluate_deadline(
    target_soc_pct: float,
    deadline: datetime,
    *,
    capacity_kwh: float,
    battery_at_deadline_kwh: float | None,
    crossing_at: datetime | None = None,
    evidence: SlaEvidence = SlaEvidence.DEADLINE_SAMPLE,
    no_show: bool = False,
) -> DeadlineOutcome:
    if battery_at_deadline_kwh is None:
        return DeadlineOutcome(
            target_soc_pct=target_soc_pct,
            deadline=deadline,
            status=SlaStatus.NO_SHOW if no_show else SlaStatus.UNOBSERVED,
            evidence=evidence if no_show or evidence != SlaEvidence.DEADLINE_SAMPLE else SlaEvidence.SAMPLE_UNAVAILABLE,
            crossing_at=crossing_at,
        )
    if not isfinite(capacity_kwh) or capacity_kwh <= 0:
        raise ValueError("A deadline observation requires the physical battery capacity")
    if not isfinite(battery_at_deadline_kwh) or not (
        -SLA_TOL_KWH <= battery_at_deadline_kwh <= capacity_kwh + SLA_TOL_KWH
    ):
        raise ValueError("Observed battery energy is outside the physical capacity")
    shortfall = max(0.0, capacity_kwh * target_soc_pct / 100 - battery_at_deadline_kwh)
    met = shortfall <= SLA_TOL_KWH
    return DeadlineOutcome(
        target_soc_pct=target_soc_pct,
        deadline=deadline,
        status=SlaStatus.MET if met else SlaStatus.MISSED,
        evidence=evidence,
        soc_at_deadline_pct=max(0.0, min(100.0, 100 * battery_at_deadline_kwh / capacity_kwh)),
        shortfall_kwh=0.0 if met else shortfall,
        crossing_at=crossing_at,
    )


@dataclass
class _Observation:
    request: ChargeRequest
    capacity_kwh: float = 0
    battery_kwh: float | None = None
    crossing_at: datetime | None = None
    evidence: SlaEvidence | None = None
    no_show: bool = False
    previous_at: datetime | None = None
    previous_battery: float | None = None
    already_attained: bool = False

    def observe(self, at: datetime, session: Mapping[str, Any], *, initial: bool) -> None:
        self.capacity_kwh = session["battery_capacity_kwh"]
        arrived = session["state"] != "NOT_ARRIVED"
        current = session["current_capacity_kwh"] if arrived else None
        deadline = self.request.deadline

        if current is not None and current >= self.capacity_kwh * self.request.soc_target / 100 - SLA_TOL_KWH:
            if initial:
                self.already_attained = True
            elif not self.already_attained and self.crossing_at is None:
                self.crossing_at = at

        if self.evidence is None:
            if at == deadline:
                self.evidence = SlaEvidence.DEADLINE_SAMPLE
                self.battery_kwh, self.no_show = current, not arrived
            elif at > deadline:
                departure = session["departed_at"]
                if departure is not None and datetime.fromisoformat(departure) <= deadline:
                    # A departed session cannot accrue more energy.
                    self.evidence = SlaEvidence.TERMINAL_SESSION
                    self.battery_kwh = current
                elif (
                    self.previous_at is not None
                    and self.previous_at < deadline
                    and current is not None
                    and current == self.previous_battery
                ):
                    # Discrete steps do not define fractional charging, but equal
                    # adjacent samples bound the energy exactly in a no-discharge model.
                    self.evidence = SlaEvidence.UNCHANGED_ACROSS_DEADLINE
                    self.battery_kwh = current
        self.previous_at = at
        self.previous_battery = current

    def result(self, as_of: datetime, observed_until: datetime) -> DeadlineOutcome:
        evidence = self.evidence
        if evidence is None:
            if self.request.deadline < as_of:
                evidence = SlaEvidence.HISTORICAL_UNAVAILABLE
            elif self.request.deadline > observed_until:
                evidence = SlaEvidence.OUTSIDE_HORIZON
            else:
                evidence = SlaEvidence.SAMPLE_UNAVAILABLE
        return evaluate_deadline(
            self.request.soc_target,
            self.request.deadline,
            capacity_kwh=self.capacity_kwh,
            battery_at_deadline_kwh=self.battery_kwh,
            crossing_at=self.crossing_at,
            evidence=evidence,
            no_show=self.no_show,
        )


class DualSlaObserver:
    def __init__(self, as_of: datetime, bookings: tuple[Booking, ...], revised: Booking | None = None):
        self._as_of = as_of
        self._observations: dict[str, tuple[_Observation, _Observation]] = {}
        for booking in bookings:
            effective = revised.request if revised and revised.booking_id == booking.booking_id else booking.request
            original = _Observation(booking.initial_request())
            self._observations[booking.booking_id] = (
                original,
                original if original.request == effective else _Observation(effective),
            )

    def observe(self, at: datetime, sessions: Mapping[str, Mapping[str, Any]]) -> None:
        for booking_id, (original, effective) in self._observations.items():
            session = sessions.get(booking_id)
            if session is not None:
                original.observe(at, session, initial=at == self._as_of)
                if effective is not original:
                    effective.observe(at, session, initial=at == self._as_of)

    def results(self, observed_until: datetime) -> tuple[VehicleDualSla, ...]:
        return tuple(
            VehicleDualSla(
                booking_id=booking_id,
                original=original.result(self._as_of, observed_until),
                effective=effective.result(self._as_of, observed_until),
            )
            for booking_id, (original, effective) in self._observations.items()
        )


def _totals(outcomes: tuple[DeadlineOutcome, ...]) -> SlaTotals:
    met = sum(row.status == SlaStatus.MET for row in outcomes)
    missed = sum(row.status == SlaStatus.MISSED for row in outcomes)
    return SlaTotals(
        denominator=met + missed,
        met=met,
        unknown=sum(row.status == SlaStatus.UNOBSERVED for row in outcomes),
        no_show=sum(row.status == SlaStatus.NO_SHOW for row in outcomes),
        observed_shortfall_kwh=sum(row.shortfall_kwh for row in outcomes if row.shortfall_kwh is not None),
    )


def summarize_dual_sla(rows: tuple[VehicleDualSla, ...]) -> CohortDualSla:
    return CohortDualSla(
        original=_totals(tuple(row.original for row in rows)),
        effective=_totals(tuple(row.effective for row in rows)),
    )
