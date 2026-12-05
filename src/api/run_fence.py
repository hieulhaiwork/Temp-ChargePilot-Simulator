"""Expected-run fence shared by live REST and SSE requests."""

import asyncio
from datetime import UTC, datetime

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from src.models.api import ErrorCode
from src.models.control import Role
from src.models.events import WsMessage, WsMessageType
from src.models.run import RunOwnershipLostError, StaleRunScopeError
from src.services import realtime
from src.services.errors import DomainError

EXPECTED_RUN_HEADER = "X-Expected-Run-ID"
RUN_HEADER = "X-Run-ID"
_GLOBAL_PATHS = frozenset(
    {
        "/api/v1/demo/capability",
        "/api/v1/auth/login",
        "/api/v1/auth/me",
        "/api/v1/demo/operator/session",
    }
)


class _ResponseFencedError(Exception):
    def __init__(self, error: DomainError):
        super().__init__(error.detail)
        self.error = error


class RunFenceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        authority = getattr(scope["app"].state, "run_authority", None)
        path = scope.get("path", "")
        supervisor = getattr(scope["app"].state, "run_supervisor", None)
        if (
            supervisor is not None
            and (supervisor.resetting or supervisor.failed is not None)
            and scope["type"] == "http"
            and path.startswith("/api/v1/")
            and path not in _GLOBAL_PATHS
            and scope.get("method") != "OPTIONS"
        ):
            # PR-C1: between two runs (operator reset) no request may reach a runtime / store of either run.
            await JSONResponse(
                status_code=503,
                content={"code": ErrorCode.RUN_NOT_READY.value, "detail": "Đang reset mô phỏng — thử lại sau ít giây."},
                headers={"Retry-After": "2", "Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        if (
            authority is None
            or scope["type"] != "http"
            or not path.startswith("/api/v1/")
            or path in _GLOBAL_PATHS
            or scope.get("method") == "OPTIONS"
        ):
            await self.app(scope, receive, send)
            return

        async def refuse(code: ErrorCode, detail: str):
            await JSONResponse(
                status_code=409 if code == ErrorCode.STALE_RUN else 503,
                content={"code": code.value, "detail": detail},
                headers={RUN_HEADER: authority.run_id, "Cache-Control": "no-store"},
            )(scope, receive, send)

        if Headers(scope=scope).get(EXPECTED_RUN_HEADER) != authority.run_id:
            await refuse(ErrorCode.STALE_RUN, "Run đã thay đổi. Hãy tải lại trạng thái hiện hành.")
            return
        final = scope["method"] == "GET" and (
            path in ("/api/v1/demo/final-station", "/api/v1/demo/final-site-map")
            or (path == "/api/v1/demo/observation" and authority.status == "completed")
        )
        # PR-C1 (QA-C1-02): a finished run can be reset — the reset request is fenced like the final-state reads. The
        # reset itself runs as a BackgroundTask after this 202 is delivered (QA-C1-01), so delivery is still verified
        # against the run that received the request.
        final = final or (
            path == "/api/v1/operator/simulation/resets"
            and scope["method"] == "POST"
            and authority.status == "completed"
        )
        # Battle is isolated from live storage. A completed owned run may still be compared;
        # no other Live action or endpoint is enabled.
        final = final or (
            authority.status == "completed"
            and (scope["method"], path)
            in {
                ("GET", "/api/v1/simulation/scenarios"),
                ("GET", "/api/v1/simulation/policies"),
                ("POST", "/api/v1/demo/battle"),
            }
        )
        if not final and authority.status != "active":
            await refuse(ErrorCode.RUN_NOT_READY, "Run không còn nhận thao tác.")
            return

        verify = authority.verify_completed if final else authority.verify
        started = False
        ended = False
        pending_start = None

        async def verify_delivery():
            try:
                await verify()
            except DomainError as exc:
                # Starlette considers the response started before calling send.
                # Carry the rejection past its DomainError handler to this fence.
                raise _ResponseFencedError(exc) from exc

        async def start_response(message):
            nonlocal started
            user = scope.get("state", {}).get("authenticated_user")
            if (
                200 <= message["status"] < 300
                and scope["method"] not in ("GET", "HEAD")
                and user is not None
                and user.role == Role.RESIDENT
                and (path.startswith("/api/v1/resident/") or path.startswith("/api/v1/chat/sessions/"))
            ):
                await realtime.broadcast(
                    WsMessage(type=WsMessageType.ACCOUNT_CHANGED, payload={}, sent_at=datetime.now(UTC)),
                    role=Role.RESIDENT,
                    user_id=user.user_id,
                    run_id=authority.run_id,
                )
                await verify_delivery()
            MutableHeaders(scope=message)[RUN_HEADER] = authority.run_id
            started = True
            await send(message)

        async def guarded_send(message):
            nonlocal ended, pending_start
            if message["type"] == "http.response.start":
                if "content-length" in Headers(scope=message):
                    # Fence a fixed response together with its body so loss
                    # can never leave a short Content-Length on the wire.
                    pending_start = message
                else:
                    await verify_delivery()
                    await start_response(message)
                return
            # Fence each stream chunk before it reaches the transport.
            await verify_delivery()
            if pending_start is not None:
                await start_response(pending_start)
                pending_start = None
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                ended = True

        async def reject_or_end(code: ErrorCode, detail: str):
            if started:
                if not ended:
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
            else:
                await refuse(code, detail)

        try:
            await verify()
            if final:
                await self.app(scope, receive, guarded_send)
                return
            with authority.bind():
                request_task = asyncio.create_task(self.app(scope, receive, guarded_send))
                invalidation_task = asyncio.create_task(authority.invalidated.wait())
                try:
                    done, _ = await asyncio.wait((request_task, invalidation_task), return_when=asyncio.FIRST_COMPLETED)
                    if request_task not in done:
                        request_task.cancel()
                        await asyncio.wait((request_task,))
                    # Retrieve an already-completed request even when invalidation
                    # also completed. Unexpected application errors still propagate.
                    if not request_task.cancelled() or invalidation_task not in done:
                        await request_task
                    if invalidation_task in done and not ended:
                        await reject_or_end(ErrorCode.STALE_RUN, "Run không còn hiệu lực.")
                finally:
                    if not request_task.done():
                        request_task.cancel()
                        await asyncio.gather(request_task, return_exceptions=True)
                    invalidation_task.cancel()
                    await asyncio.gather(invalidation_task, return_exceptions=True)
        except (RunOwnershipLostError, StaleRunScopeError):
            await reject_or_end(ErrorCode.STALE_RUN, "Run không còn hiệu lực.")
        except _ResponseFencedError as exc:
            await reject_or_end(exc.error.code, exc.error.detail)
        except DomainError as exc:
            await reject_or_end(exc.code, exc.detail)
