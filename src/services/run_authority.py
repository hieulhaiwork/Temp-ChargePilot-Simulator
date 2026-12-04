"""Process-local authority over one explicitly claimed PostgreSQL run.

A health probe never obtains or recreates the ownership lock. The durable
transaction fence remains the authority for all operational writes.
"""

import asyncio
import logging
from contextlib import contextmanager
from threading import Lock

from src.models.api import ErrorCode
from src.models.run import RunOwnershipLostError, RunOwnershipUnavailableError, StaleRunScopeError
from src.services import repository
from src.services.errors import DomainError

logger = logging.getLogger(__name__)
HEARTBEAT_INTERVAL = 2.0
HEARTBEAT_TIMEOUT = 5.0


class RunAuthority:
    def __init__(self, claim):
        self.claim = claim
        self.scope = claim.scope
        self._status = "created"
        self.final_snapshot = None
        self.final_site_map = None
        self.chat_threads: set[str] = set()
        self._lock = Lock()
        self._loop = asyncio.get_running_loop()
        self.invalidated = asyncio.Event()

    @property
    def run_id(self) -> str:
        return self.scope.run_id

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    def set_status(self, status: str) -> None:
        with self._lock:
            # A late successful probe may never re-enable invalid authority.
            if self._status not in ("failed", "stopped", "completed"):
                self._status = status
                if status not in ("created", "active"):
                    self._signal_invalidation()

    def _signal_invalidation(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self.invalidated.set)
        except RuntimeError:
            if not self._loop.is_closed():
                raise

    def invalidate(self, *, completed: bool = False) -> None:
        with self._lock:
            expected = ("completed",) if completed else ("created", "active")
            if self._status in expected:
                self._status = "failed"
                self._signal_invalidation()

    def require_local(self) -> None:
        if self.status not in ("created", "active"):
            raise DomainError(ErrorCode.STALE_RUN, "Run không còn hiệu lực.")

    @contextmanager
    def bind(self):
        self.require_local()
        with repository.bind_run(self.scope, self.require_local, on_ownership_lost=self.invalidate):
            yield

    def check(self) -> None:
        self.require_local()
        try:
            repository.assert_run_owner(self.scope)
        except RunOwnershipLostError as exc:
            self.invalidate()
            raise DomainError(ErrorCode.STALE_RUN, "Run đã mất quyền sở hữu.") from exc
        except StaleRunScopeError as exc:
            raise DomainError(ErrorCode.STALE_RUN, "Run không còn hiệu lực.") from exc
        except RunOwnershipUnavailableError as exc:
            self.invalidate()
            logger.warning("Cannot verify live run ownership", exc_info=True)
            raise DomainError(ErrorCode.RUN_NOT_READY, "Không xác minh được quyền sở hữu run.") from exc
        self.require_local()

    async def verify(self) -> None:
        try:
            await asyncio.wait_for(asyncio.to_thread(self.check), timeout=HEARTBEAT_TIMEOUT)
        except TimeoutError as exc:
            self.invalidate()
            raise DomainError(ErrorCode.RUN_NOT_READY, "Không xác minh được quyền sở hữu run.") from exc
        self.require_local()

    def check_completed(self) -> None:
        if self.status != "completed":
            raise DomainError(ErrorCode.RUN_NOT_READY, "Run chưa hoàn tất.")
        try:
            repository.assert_completed_owner(self.scope)
        except RunOwnershipLostError as exc:
            self.invalidate(completed=True)
            raise DomainError(ErrorCode.STALE_RUN, "Run không còn hiệu lực.") from exc
        except StaleRunScopeError as exc:
            raise DomainError(ErrorCode.STALE_RUN, "Run không còn hiệu lực.") from exc
        except RunOwnershipUnavailableError as exc:
            logger.warning("Cannot verify completed run ownership", exc_info=True)
            raise DomainError(ErrorCode.RUN_NOT_READY, "Không có snapshot cuối của run hiện hành.") from exc

    async def verify_completed(self) -> None:
        try:
            await asyncio.wait_for(asyncio.to_thread(self.check_completed), timeout=HEARTBEAT_TIMEOUT)
        except TimeoutError as exc:
            raise DomainError(ErrorCode.RUN_NOT_READY, "Không có snapshot cuối của run hiện hành.") from exc
        if self.status != "completed":
            raise DomainError(ErrorCode.RUN_NOT_READY, "Không có snapshot cuối của run hiện hành.")

    async def monitor(self, stop: asyncio.Event) -> None:
        while not stop.is_set() and self.status == "active":
            try:
                await asyncio.wait_for(asyncio.to_thread(self.claim.heartbeat), timeout=HEARTBEAT_TIMEOUT)
            except (RunOwnershipLostError, RunOwnershipUnavailableError, TimeoutError):
                self.invalidate()
                logger.exception("Run heartbeat failed")
                break
            except StaleRunScopeError:
                stop.set()
                return
            except DomainError:
                if self.status == "active":
                    raise
                break
            try:
                await asyncio.wait_for(self.invalidated.wait(), timeout=HEARTBEAT_INTERVAL)
            except TimeoutError:
                pass
        if self.status == "failed":
            stop.set()
