"""Engine và session PostgreSQL của ChargePilot.

Truy cập ĐỒNG BỘ (ADR-005). Mỗi hàm của services/repository.py mở một session ngắn bằng
session_scope(); không giữ session qua nhiều request.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from os import getenv

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def postgresql_url(url: str) -> URL:
    """Require an explicit PostgreSQL URL; never include credentials in validation errors."""
    message = "DATABASE_URL phải là PostgreSQL (postgresql+psycopg://...), có host, database và user."
    try:
        parsed = make_url(url)
        if (
            parsed.drivername not in {"postgresql", "postgres", "postgresql+psycopg"}
            or not parsed.host
            or not parsed.database
            or not parsed.username
        ):
            raise ValueError(message)
    except (ArgumentError, TypeError, ValueError, AttributeError):
        raise ValueError(message) from None
    return parsed.set(drivername="postgresql+psycopg")


# The generic dialect factory supports TLS options; the G7.1 product checkpoint is local only.
SAFE_CONNECTION_OPTIONS = frozenset({"sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout"})


def checkpoint_url(url: str) -> URL:
    parsed = postgresql_url(url)
    if (
        parsed.host not in {"127.0.0.1", "localhost", "::1"}
        or parsed.database == "chargepilot_test"
        or set(parsed.query) - SAFE_CONNECTION_OPTIONS
        or any(getenv(name) for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"))
    ):
        raise ValueError("G7.1 requires a single local loopback PostgreSQL DB with safe connection options.")
    return parsed


def make_engine(url: str, *, dedicated: bool = False) -> Engine:
    """Bound the request pool; session advisory locks require a separate physical connection."""
    pool_options = {"poolclass": NullPool} if dedicated else {"pool_size": 5, "max_overflow": 2, "pool_timeout": 5}
    return create_engine(
        postgresql_url(url),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
        **pool_options,
    )


def configure(url: str) -> None:
    """Đặt engine dùng chung. Gọi lại với URL khác thì đóng engine cũ trước."""
    global _engine, _factory
    dispose()
    _engine = make_engine(url)
    _factory = sessionmaker(bind=_engine, expire_on_commit=False)


def is_configured() -> bool:
    return _engine is not None


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("DB chưa được cấu hình — gọi services.repository.init() trước")
    return _engine


def dispose() -> None:
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """Một giao dịch: commit khi xong, rollback khi lỗi, luôn đóng session."""
    if _factory is None:
        raise RuntimeError("DB chưa được cấu hình — gọi services.repository.init() trước")
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
