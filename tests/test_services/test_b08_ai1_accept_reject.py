"""B08 (AI-1 consent negotiation) — deterministic behavioural test for the Final Acceptance (amendment 8).

In T3 no negotiation arises naturally in the scripted window (B08 stays NOT_RUN there), so B08 is exercised here on a
deterministic simulated runtime (frozen B0, station clock): two residents get an AI-1 proposal for a real conflict;
one ACCEPTS — the booking is revised exactly to the chosen option and the proposal is APPLIED (re-verification and the
replan/Guard path are covered by tests/test_services/test_ai1_g2_lifecycle.py) — the other REJECTS — booking and physics untouched, proposal REJECTED.
No new AI-1 capability: only the existing lifecycle (services/copilot/negotiation_lifecycle.py).
"""

import pytest

from src.models.charging import StrategyName
from src.models.negotiation import (
    NegotiationApprovalRequest,
    NegotiationDecisionOutcome,
    NegotiationRejectRequest,
    ProposalStatus,
    ScanOutcome,
)
from src.services import repository
from src.services.copilot.negotiation_lifecycle import NegotiationCoordinator, approve_proposal, reject_proposal
from tests.test_services.test_ai1_g2_lifecycle import _add_db_booking, _db_runtime, _replan

pytestmark = pytest.mark.asyncio


async def _proposal(rt, booking_id):
    coord = NegotiationCoordinator()
    try:
        scan = await coord.run_scan(rt, booking_id)
    finally:
        await coord.close()
    assert scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None and scan.proposal.options
    assert scan.proposal.status == ProposalStatus.PROPOSED
    return scan.proposal


async def test_b08_accept_revises_the_booking_and_reject_leaves_it_untouched(clean_db):
    rt = _db_runtime(StrategyName.SIM_B0)
    accepting = _add_db_booking(rt, "b08-accept", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    offer = await _proposal(rt, accepting.booking_id)

    chosen = offer.options[0]
    accepted = await approve_proposal(
        offer.proposal_id,
        NegotiationApprovalRequest(
            proposal_version=offer.version, option_id=chosen.option_id, patch_sha256=chosen.patch_sha256, confirm=True
        ),
        accepting.resident_id,
        rt=rt,
        idempotency_key="b08-accept-1",
    )
    assert accepted.outcome == NegotiationDecisionOutcome.APPLIED and accepted.applied is True
    assert accepted.proposal.status == ProposalStatus.APPLIED
    assert accepted.proposal.chosen_option_id == chosen.option_id
    revised = repository.get_booking(accepting.booking_id)
    assert revised.request.deadline == chosen.revised.deadline  # exactly the option the resident accepted
    assert revised.request.soc_target == pytest.approx(chosen.revised.target_soc_pct)
    assert revised.initial_request() == accepting.request  # original commitment kept for audit

    rejecting = _add_db_booking(rt, "b08-reject", hours=200 / 60, target_soc=80.0)
    await _replan(rt)
    offer2 = await _proposal(rt, rejecting.booking_id)
    physics_before = rt.simulator.snapshot_physics_state()
    rejected = await reject_proposal(
        offer2.proposal_id,
        NegotiationRejectRequest(proposal_version=offer2.version, note="Giữ lịch cũ"),
        rejecting.resident_id,
        rt=rt,
        idempotency_key="b08-reject-1",
    )
    assert rejected.outcome == NegotiationDecisionOutcome.REJECTED and rejected.applied is False
    assert repository.get_negotiation_proposal(offer2.proposal_id).status == ProposalStatus.REJECTED  # persisted
    assert repository.get_booking(rejecting.booking_id).request == rejecting.request  # commitment untouched
    assert rt.simulator.snapshot_physics_state() == physics_before  # no physical effect
