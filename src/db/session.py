"""Engine và session PostgreSQL của ChargePilot.

Truy cập ĐỒNG BỘ (ADR-005). Mỗi hàm của services/repository.py mở một session ngắn bằng
session_scope(); không giữ session qua nhiều request.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from os import getenv

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker, with_loader_criteria
from sqlalchemy.pool import NullPool

from src.models.run import RunOwnershipLostError, RunScope, StaleRunScopeError

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None
_scope: RunScope | None = None
_url: URL | None = None
_require_bound = False
_bound_scope: ContextVar[RunScope | None] = ContextVar("run_scope", default=None)
_bound_validator: ContextVar[Callable[[], None] | None] = ContextVar("run_validator", default=None)
_bound_on_ownership_lost: ContextVar[Callable[[], None] | None] = ContextVar("on_ownership_lost", default=None)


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


def configure(url: str, scope: RunScope | None = None) -> None:
    """Đặt engine dùng chung. Gọi lại với URL khác thì đóng engine cũ trước."""
    global _engine, _factory, _scope, _url
    parsed = postgresql_url(url)
    if _engine is not None and _url == parsed and (scope is None or scope == _scope):
        return
    dispose()
    _engine = make_engine(url)
    _url = parsed
    _scope = scope
    _factory = sessionmaker(bind=_engine, expire_on_commit=False)


def is_configured() -> bool:
    return _engine is not None


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("DB chưa được cấu hình — gọi services.repository.init() trước")
    return _engine


def dispose() -> None:
    global _engine, _factory, _scope, _url, _require_bound
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None
    _scope = None
    _url = None
    _require_bound = False


def require_explicit_run_scope() -> None:
    global _require_bound
    if _scope is None:
        raise RuntimeError("No claimed runtime")
    _require_bound = True


@contextmanager
def session_scope() -> Iterator[Session]:
    """Một giao dịch: commit khi xong, rollback khi lỗi, luôn đóng session."""
    if _factory is None:
        raise RuntimeError("DB chưa được cấu hình — gọi services.repository.init() trước")
    # Account data is global, but a mutation admitted by a live run must
    # not commit after that run loses authority.
    bound = _bound_scope.get()
    if bound is not None:
        current_scope()
    session = _factory()
    try:
        if bound:
            _assert_owner(session, bound)
        yield session
        if bound:
            session.flush()
            _assert_owner(session, bound)
        session.commit()
    except BaseException as exc:
        _rollback(session, exc)
        raise
    finally:
        session.close()


@contextmanager
def bind_run(
    scope: RunScope,
    validator: Callable[[], None] | None = None,
    *,
    on_ownership_lost: Callable[[], None] | None = None,
) -> Iterator[None]:
    """Capture an immutable authority at an entry point, including across awaits/threads."""
    previous = _bound_scope.get()
    if previous is not None and previous != scope:
        raise StaleRunScopeError("Cannot switch a bound run")
    if scope != _scope:
        raise StaleRunScopeError("Stale run scope")
    token = _bound_scope.set(scope)
    validation = _bound_validator.set(validator or _bound_validator.get())
    ownership_lost = _bound_on_ownership_lost.set(on_ownership_lost or _bound_on_ownership_lost.get())
    try:
        yield
    finally:
        _bound_on_ownership_lost.reset(ownership_lost)
        _bound_validator.reset(validation)
        _bound_scope.reset(token)


def current_scope() -> RunScope:
    bound = _bound_scope.get()
    validator = _bound_validator.get()
    if validator is not None:
        validator()
    if bound is not None and bound != _scope:
        raise StaleRunScopeError("Stale run scope")
    if _scope is None or (_require_bound and bound is None):
        raise RuntimeError("Operational repository requires an explicit run scope")
    return _scope


class ScopedSession(Session):
    """One short transaction bound to one immutable server-owned scope."""

    def __init__(self, *, scope: RunScope, **kwargs):
        super().__init__(**kwargs)
        self.scope = scope

    def _assign(self, row):
        from src.db.tables import RunOwned

        if isinstance(row, RunOwned):
            if row.run_id is not None and row.run_id != self.scope.run_id:
                raise ValueError("Operational row belongs to another run")
            row.run_id = self.scope.run_id

    def merge(self, instance, **kwargs):
        self._assign(instance)
        return super().merge(instance, **kwargs)

    def get(self, entity, ident, **kwargs):
        from src.db.tables import RunOwned

        if isinstance(entity, type) and issubclass(entity, RunOwned):
            # Composite keys must be provided by the repository explicitly.
            row = super().get(entity, ident, **kwargs)
            return row if row is not None and row.run_id == self.scope.run_id else None
        return super().get(entity, ident, **kwargs)


@event.listens_for(ScopedSession, "do_orm_execute")
def _filter_operational_rows(state):
    from src.db.tables import RunOwned

    if state.is_orm_statement and (state.is_select or state.is_update or state.is_delete):
        run_id = state.session.scope.run_id
        state.statement = state.statement.options(
            with_loader_criteria(RunOwned, lambda row: row.run_id == run_id, include_aliases=True)
        )


@event.listens_for(ScopedSession, "before_flush")
def _assign_and_validate_scope(session, _context, _instances):
    from src.db.tables import RunOwned

    for row in session.new:
        session._assign(row)
    for row in session.dirty | session.deleted:
        if isinstance(row, RunOwned):
            if row.run_id != session.scope.run_id or inspect(row).attrs.run_id.history.has_changes():
                raise ValueError("Operational row scope is immutable")


def _assert_owner(session: Session, scope: RunScope | None = None) -> None:
    # The row-level lock orders every transaction against terminalization.
    # Check the exact dedicated advisory-lock holder, not pool liveness.
    scope = scope if scope is not None else session.scope
    if scope != current_scope():
        raise StaleRunScopeError("Stale run scope")
    row = (
        session.connection()
        .execute(
            text("""
        SELECT r.run_id FROM runs r
        WHERE r.run_id=:run_id AND r.owner_fence=:fence AND r.status IN ('created','active')
        AND EXISTS (
            SELECT 1 FROM pg_locks l
            WHERE l.pid=:pid AND l.locktype='advisory' AND l.granted AND l.objsubid=1
            AND l.classid::bigint = ((hashtextextended(current_schema()::text, 701019) >> 32) & 4294967295)
            AND l.objid::bigint = (hashtextextended(current_schema()::text, 701019) & 4294967295)
        ) FOR SHARE OF r
        """),
            {"run_id": scope.run_id, "fence": scope.owner_fence, "pid": scope.lock_pid},
        )
        .first()
    )
    if row is None:
        raise RunOwnershipLostError("Run ownership lost; operational transaction refused")


def assert_completed_owner(scope: RunScope) -> None:
    if scope != _scope:
        raise StaleRunScopeError("Stale run scope")
    with get_engine().connect() as conn:
        found = conn.scalar(
            text("""
            SELECT 1 FROM runs r WHERE run_id=:run_id AND owner_fence=:fence AND status='completed'
            AND EXISTS (SELECT 1 FROM pg_locks l WHERE l.pid=:pid AND l.locktype='advisory'
              AND l.granted AND l.objsubid=1
              AND l.classid::bigint = ((hashtextextended(current_schema()::text,701019) >> 32) & 4294967295)
              AND l.objid::bigint = (hashtextextended(current_schema()::text,701019) & 4294967295))
        """),
            {"run_id": scope.run_id, "fence": scope.owner_fence, "pid": scope.lock_pid},
        )
        if not found:
            raise RunOwnershipLostError("Final run ownership lost")


def _rollback(session: Session, error: BaseException) -> None:
    try:
        session.rollback()
    finally:
        on_ownership_lost = _bound_on_ownership_lost.get()
        if on_ownership_lost is not None and isinstance(error, RunOwnershipLostError):
            on_ownership_lost()


def assert_owner(scope: RunScope) -> None:
    with bind_run(scope), run_session_scope():
        pass


@contextmanager
def run_session_scope() -> Iterator[ScopedSession]:
    """The sole operational repository entry point; no implicit global run fallback."""
    scope = current_scope()
    session = ScopedSession(bind=get_engine(), scope=scope, expire_on_commit=False)
    try:
        _assert_owner(session)
        yield session
        session.flush()
        _assert_owner(session)
        session.commit()
    except BaseException as exc:
        _rollback(session, exc)
        raise
    finally:
        session.close()
