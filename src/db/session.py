"""Engine và session SQLite của ChargePilot.

Truy cập ĐỒNG BỘ (ADR-005). Mỗi hàm của services/repository.py mở một session ngắn bằng
session_scope(); không giữ session qua nhiều request.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def sqlite_url(url: str) -> URL:
    """Validate the active DB URL before loading any database driver."""
    if not url.startswith(("sqlite:", "sqlite+pysqlite:")):
        raise ValueError("DATABASE_URL phải dùng SQLite (sqlite:///...).")
    return make_url(url)


def make_engine(url: str) -> Engine:
    parsed = sqlite_url(url)
    in_memory = parsed.database in (None, "", ":memory:")
    if not in_memory:
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        parsed,
        connect_args={"check_same_thread": False},
        **({"poolclass": StaticPool} if in_memory else {}),
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            if not in_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()

    return engine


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
