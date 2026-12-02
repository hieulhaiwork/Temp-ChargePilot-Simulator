"""Regression: repository.save_booking chỉ được báo BOOKING_CONFLICT ("đã có lịch hiệu lực") khi vi phạm
index duy nhất Q6 (một booking hiệu lực / cư dân). Lỗi khoá ngoại hay lỗi dữ liệu khác KHÔNG được báo nhầm
thành "lịch hiệu lực khác"."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from src.models.api import ErrorCode
from src.models.control import Role
from src.models.identity import UserRecord
from src.services import repository
from src.services.errors import DomainError
from tests.factories import booking as make_booking


def _make_resident(user_id: str) -> None:
    repository.upsert_user(
        UserRecord(
            user_id=user_id,
            email=f"{user_id}@example.test",
            role=Role.RESIDENT,
            display_name="Test",
            created_at=datetime.now(UTC),
        )
    )


def test_missing_resident_is_not_reported_as_active_booking_conflict(clean_db):
    # Cư dân chưa tồn tại → vi phạm khoá ngoại, KHÔNG phải vi phạm "một booking hiệu lực".
    orphan = make_booking("bk-orphan")
    with pytest.raises(IntegrityError):
        repository.save_booking(orphan)


def test_second_active_booking_for_same_resident_is_booking_conflict(clean_db):
    _make_resident("res-dup")
    first = make_booking("bk-dup-1").model_copy(update={"resident_id": "res-dup"})
    second = make_booking("bk-dup-2").model_copy(update={"resident_id": "res-dup"})
    repository.save_booking(first)
    with pytest.raises(DomainError) as exc:
        repository.save_booking(second)
    assert exc.value.code == ErrorCode.BOOKING_CONFLICT


def _fake_integrity(orig):
    return IntegrityError("INSERT ...", {}, orig)


class _PgError(Exception):
    def __init__(self, sqlstate: str, message: str = "") -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


def test_unique_violation_detected_by_sqlstate_not_message_text():
    assert repository.is_unique_violation(_fake_integrity(_PgError("23505", "anything at all")))


def test_foreign_key_violation_is_not_unique_even_if_message_mentions_unique():
    assert not repository.is_unique_violation(_fake_integrity(_PgError("23503", "violates unique-looking constraint")))


def test_sqlite_unique_violation_is_detected_when_no_sqlstate():
    import sqlite3

    assert repository.is_unique_violation(
        _fake_integrity(sqlite3.IntegrityError("UNIQUE constraint failed: bookings.x"))
    )
    assert not repository.is_unique_violation(_fake_integrity(sqlite3.IntegrityError("FOREIGN KEY constraint failed")))
