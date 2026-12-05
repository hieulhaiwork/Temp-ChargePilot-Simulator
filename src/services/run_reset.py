"""PR-C1b (QA-C1-03, PO final acceptance): business closure of a run that an operator reset ends.

Before the run is closed (ADR-024), every booking still active in it is ended — status CANCELLED (never COMPLETED: the
vehicle did not finish because of the reset) with a BOOKING_CANCELLED event whose detail carries the reason — open AI-1
negotiation proposals are superseded and pending HITL approvals expire without execution. Everything stays in the
closed run's history (run-scoped storage); nothing is deleted, nothing is resumed (restart-resume is NOT supported).
"""

import logging

from src.models.charging import BookingStatus
from src.models.control import ApprovalStatus
from src.models.events import EventType, StationEvent
from src.services import repository

logger = logging.getLogger(__name__)

RESET_REASON = "simulation_reset"
_ACTIVE = (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)


async def close_run_for_reset(rt, *, run_status: str = "active", status_now=None) -> dict:
    """End the business state of the CURRENT run (caller is bound to it). Returns a summary for the log / evidence.

    A run already COMPLETED (scenario horizon reached) is read-only by design (final snapshot): its business state stays
    exactly as recorded at completion and the summary says so."""
    summary = {"bookings_cancelled": [], "proposals_superseded": 0, "approvals_expired": 0, "reason": RESET_REASON}
    if run_status == "completed":
        summary["skipped"] = "run already completed: business state frozen at completion (read-only run)"
        return summary
    if rt is None:
        return summary
    async with rt.booking_lock:
        async with rt.lock:
            if status_now is not None and status_now() == "completed":  # QA-C1b-02: completed while waiting for locks
                summary["skipped"] = "run completed while the reset waited: business state frozen at completion"
                return summary
            rt.sync_clock()
            now = rt.simulator.now
            for booking in repository.list_bookings(statuses=_ACTIVE):
                repository.save_booking(booking.model_copy(update={"status": BookingStatus.CANCELLED}))
                rt.store.record_event(
                    StationEvent(
                        type=EventType.BOOKING_CANCELLED,
                        occurred_at=now,
                        booking_id=booking.booking_id,
                        detail=f"{RESET_REASON}: run closed by an operator simulation reset (was {booking.status.value})",
                    )
                )
                summary["bookings_cancelled"].append(booking.booking_id)
                summary["proposals_superseded"] += len(
                    repository.invalidate_open_negotiation_proposals(booking.booking_id, now=now, reason=RESET_REASON)
                )
            for approval in repository.list_approvals(ApprovalStatus.PENDING):
                repository.save_approval(
                    approval.model_copy(
                        update={
                            "status": ApprovalStatus.EXPIRED,
                            "decided_at": now,
                            "decided_by": RESET_REASON,
                            "executed": False,
                        }
                    )
                )
                summary["approvals_expired"] += 1
    logger.info(
        "Simulation reset closed run business: %d booking(s) cancelled, %d proposal(s) superseded, %d approval(s) expired",
        len(summary["bookings_cancelled"]),
        summary["proposals_superseded"],
        summary["approvals_expired"],
    )
    return summary
