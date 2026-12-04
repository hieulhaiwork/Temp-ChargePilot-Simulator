"""Kiểu cột PostgreSQL."""

from datetime import UTC, datetime

from sqlalchemy import DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class UtcDateTime(TypeDecorator):
    """Thời điểm lưu ở UTC, vào/ra LUÔN có múi giờ.

    PostgreSQL TIMESTAMPTZ retains the instant; normalize both directions to UTC.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("UtcDateTime chỉ nhận datetime có múi giờ")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("TIMESTAMPTZ returned a naive datetime")
        return value.astimezone(UTC)


# Mỗi trường cần lọc có cột riêng. JSON lưu tài liệu và bằng chứng có cấu trúc.
JsonDoc = JSONB(none_as_null=True)
