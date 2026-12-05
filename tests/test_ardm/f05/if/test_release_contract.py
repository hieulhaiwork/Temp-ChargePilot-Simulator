"""Oracle phạm vi interface F05 theo G1 B-23 và hợp đồng C-06."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from src.models.ardm_contracts import Interval
from src.models.release import ReleaseBasis, ReleaseDecision, ReleaseKind

AS_OF = datetime(2026, 12, 3, tzinfo=UTC)


def decision_fields() -> dict:
    return {
        "decision_id": "release-1",
        "booking_id": "booking-1",
        "booking_revision": 1,
        "as_of": AS_OF,
        "evidence_refs": [],
    }


def test_ardm_f05_if_t01_only_none_is_emitted() -> None:
    decision = ReleaseDecision(kind=ReleaseKind.NONE, **decision_fields())

    assert decision.kind == ReleaseKind.NONE
    assert decision.basis is None
    assert decision.released_interval is None
    assert decision.pressure_ref is None

    for kind in (ReleaseKind.RELEASE_OCCUPANCY, ReleaseKind.RELEASE_OBLIGATION):
        with pytest.raises(ValidationError, match="chỉ được phát quyết định NONE"):
            ReleaseDecision(kind=kind, **decision_fields())


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"basis": ReleaseBasis.NO_SHOW_AFTER_GRACE}, "không được có basis"),
        (
            {"released_interval": Interval(start=AS_OF, end=AS_OF + timedelta(minutes=1))},
            "không được có released_interval",
        ),
        ({"pressure_ref": "pressure-1"}, "không được có pressure_ref"),
    ],
)
def test_ardm_f05_if_t02_none_has_no_phantom_release_fields(extra: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ReleaseDecision(kind=ReleaseKind.NONE, **(decision_fields() | extra))


def test_ardm_f05_if_t03_keeps_required_audit_evidence_and_normalizes_utc() -> None:
    local_time = AS_OF.astimezone(timezone(timedelta(hours=7)))
    decision = ReleaseDecision(
        kind=ReleaseKind.NONE,
        **(decision_fields() | {"as_of": local_time, "evidence_refs": ["arrival-watermark-1"]}),
    )

    assert decision.as_of == AS_OF
    assert decision.as_of.tzinfo is UTC
    assert decision.evidence_refs == ["arrival-watermark-1"]

    missing_evidence = decision_fields()
    del missing_evidence["evidence_refs"]
    with pytest.raises(ValidationError):
        ReleaseDecision(kind=ReleaseKind.NONE, **missing_evidence)


def test_ardm_f05_if_t04_rejects_malformed_identity_revision_and_extra_fields() -> None:
    for patch in (
        {"decision_id": ""},
        {"booking_id": ""},
        {"booking_revision": 0},
        {"booking_revision": True},
        {"evidence_refs": [""]},
        {"unexpected": "field"},
    ):
        with pytest.raises(ValidationError):
            ReleaseDecision(kind=ReleaseKind.NONE, **(decision_fields() | patch))


def test_ardm_f05_if_t05_wire_enums_remain_complete_for_future_full_feature() -> None:
    assert {kind.value for kind in ReleaseKind} == {
        "NONE",
        "RELEASE_OCCUPANCY",
        "RELEASE_OBLIGATION",
    }
    assert {basis.value for basis in ReleaseBasis} == {
        "NO_SHOW_AFTER_GRACE",
        "PHYSICAL_DEPARTURE",
        "PRESSURE_RULE",
        "CANCEL_WITH_VEHICLE_ABSENT",
    }
