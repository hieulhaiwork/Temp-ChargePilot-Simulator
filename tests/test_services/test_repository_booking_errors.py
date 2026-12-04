"""Regression: repository.save_booking chỉ được báo BOOKING_CONFLICT ("đã có lịch hiệu lực") khi vi phạm
index duy nhất Q6 (một booking hiệu lực / cư dân). Lỗi khoá ngoại hay lỗi dữ liệu khác KHÔNG được báo nhầm
thành "lịch hiệu lực khác"."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text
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
    with pytest.raises(IntegrityError) as exc:
        repository.save_booking(orphan)
    assert not repository.is_unique_violation(exc.value)


def test_second_active_booking_for_same_resident_is_booking_conflict(clean_db):
    _make_resident("res-dup")
    first = make_booking("bk-dup-1").model_copy(update={"resident_id": "res-dup"})
    second = make_booking("bk-dup-2").model_copy(update={"resident_id": "res-dup"})
    repository.save_booking(first)
    with pytest.raises(DomainError) as exc:
        repository.save_booking(second)
    assert exc.value.code == ErrorCode.BOOKING_CONFLICT


def test_is_unique_violation_uses_real_postgresql_constraint_names(fresh_pg_url):
    from src.db.session import make_engine

    engine = make_engine(fresh_pg_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE parents (id INTEGER PRIMARY KEY)"))
            conn.execute(
                text(
                    "CREATE TABLE items (id INTEGER PRIMARY KEY, code TEXT CONSTRAINT uq_code UNIQUE, "
                    "parent_id INTEGER REFERENCES parents(id))"
                )
            )
            conn.execute(text("INSERT INTO parents VALUES (1)"))
            conn.execute(text("INSERT INTO items VALUES (1, 'alpha', 1)"))
        for statement, expected, name in (
            ("INSERT INTO items VALUES (2, 'alpha', 1)", True, "uq_code"),
            ("INSERT INTO items VALUES (1, 'beta', 1)", True, "items_pkey"),
            ("INSERT INTO items VALUES (3, 'gamma', 999)", False, "items_parent_id_fkey"),
        ):
            with pytest.raises(IntegrityError) as exc, engine.begin() as conn:
                conn.execute(text(statement))
            assert repository.is_unique_violation(exc.value) is expected
            assert repository.is_unique_violation(exc.value, name) is expected
            assert not repository.is_unique_violation(exc.value, "other_constraint")
    finally:
        engine.dispose()


def test_receipts_are_resident_scoped_without_cross_resident_data_leak(clean_db):
    _make_resident("res-a")
    _make_resident("res-b")
    a = make_booking("bk-a").model_copy(update={"resident_id": "res-a"})
    b = make_booking("bk-b").model_copy(update={"resident_id": "res-b"})
    repository.save_booking(a, idempotency_key="shared-key", request_hash="same")
    assert repository.find_idempotent("shared-key", "res-b", "same") is None
    repository.save_booking(b, idempotency_key="shared-key", request_hash="same")
    assert repository.find_idempotent("shared-key", "res-b", "same") == b
    assert repository.find_idempotent("shared-key", "res-a", "same") == a
    with pytest.raises(DomainError) as exc:
        repository.find_idempotent("shared-key", "res-a", "different")
    assert exc.value.code == ErrorCode.IDEMPOTENCY_MISMATCH
    with pytest.raises(DomainError) as exc:
        repository.save_booking(a, idempotency_key="shared-key", request_hash="different")
    assert exc.value.code == ErrorCode.IDEMPOTENCY_MISMATCH
    assert repository.find_idempotent("shared-key", "res-a", "same") == a
