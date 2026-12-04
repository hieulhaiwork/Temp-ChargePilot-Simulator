"""WebSocket realtime (FR16: trễ ≤ 1 s) — phong bì bản tin: src/models/events.py:WsMessage.

    /api/v1/ws/operator  → S5 lưới cột + tải, S6 Gantt, S7 hàng chờ duyệt / lệnh bị chặn
    /api/v1/ws/resident  → S2 thẻ xe, S4 yêu cầu phê duyệt, thông báo giảm công suất

Giao thức (ADR-006; docs/plan/10-backend.md §8):
  1. Server accept. Trong 5 giây client gửi {"type": "auth", "token": "<JWT>"}.
     KHÔNG nhận token qua `?token=`: uvicorn ghi query string vào access log.
  2. Server kiểm token (services.auth.decode_token) và vai trò khớp đường dẫn, rồi gửi NGAY một
     bản tin trạng thái đầy đủ (operator: station_snapshot; resident: schedule_changed của mình).
  3. Sau đó chỉ gửi thay đổi, qua services.realtime.register / broadcast. Không phát lại bản tin
     đã lỡ: client nối lại sẽ nhận snapshot mới.
  4. Client gửi {"type": "ping"} mỗi 25 giây, server trả {"type": "pong"}.

Mã đóng: 4401 chưa xác thực / quá 5 giây · 4403 sai vai trò.
Owner: TV3 (server) + TV4 (client). Task: T3.6.
"""

import asyncio
import json
from contextlib import nullcontext
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from src.api.local_operator import trusted_local_operator
from src.models.api import ErrorCode
from src.models.control import Role
from src.models.events import WsMessage, WsMessageType
from src.models.run import RunOwnershipLostError, StaleRunScopeError
from src.services import auth as auth_service
from src.services import charging_service, realtime, station_service
from src.services.errors import DomainError

router = APIRouter(tags=["realtime"])

AUTH_TIMEOUT_SECONDS = 5
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_STALE_RUN = 4409
AUTH_RECHECK_SECONDS = 2
_STALE_SCOPE_ERRORS = (RunOwnershipLostError, StaleRunScopeError)
_RUN_ERROR_CODES = (ErrorCode.STALE_RUN, ErrorCode.RUN_NOT_READY)


async def _decode_token(websocket: WebSocket, token: str, authority):
    with authority.bind() if authority is not None else nullcontext():
        user = await asyncio.to_thread(
            auth_service.decode_token, token, local_operator_allowed=trusted_local_operator(websocket)
        )
        if authority is not None:
            authority.require_local()
        return user


async def _authenticate(websocket: WebSocket, role: Role, authority):
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
        message = json.loads(first)
        if message.get("type") != "auth" or not isinstance(message.get("token"), str):
            raise ValueError("bản tin đầu phải là auth")
        if authority is not None:
            if authority.status != "active" or message.get("expected_run_id") != authority.run_id:
                await websocket.close(code=CLOSE_STALE_RUN, reason="Run đã thay đổi")
                return None
            await authority.verify()
        user = await _decode_token(websocket, message["token"], authority)
    except _STALE_SCOPE_ERRORS:
        await websocket.close(code=CLOSE_STALE_RUN, reason="Run không còn hiệu lực")
        return None
    except DomainError as exc:
        if exc.code in _RUN_ERROR_CODES:
            await websocket.close(code=CLOSE_STALE_RUN, reason="Run không còn hiệu lực")
        else:
            await websocket.close(code=CLOSE_UNAUTHENTICATED, reason="Chưa xác thực")
        return None
    except (TimeoutError, ValueError, AttributeError, WebSocketDisconnect):
        await websocket.close(code=CLOSE_UNAUTHENTICATED, reason="Chưa xác thực")
        return None
    if user.role != role:
        await websocket.close(code=CLOSE_FORBIDDEN, reason=f"Cần vai trò {role.value}")
        return None
    return user, message["token"]


async def _serve(websocket: WebSocket, role: Role, snapshot) -> None:
    authority = getattr(websocket.app.state, "run_authority", None)
    credentials = await _authenticate(websocket, role, authority)
    if credentials is None:
        return
    user, token = credentials
    send_lock = asyncio.Lock()
    closed = False

    async def close_stale() -> None:
        nonlocal closed
        if not closed:
            closed = True
            await websocket.close(code=CLOSE_STALE_RUN, reason="Run không còn hiệu lực")

    async def validate() -> bool:
        nonlocal closed
        if closed:
            return False
        try:
            if authority is not None:
                await authority.verify()
            current = await _decode_token(websocket, token, authority)
            if current.user_id != user.user_id or current.role != role:
                raise ValueError("Changed account")
        except _STALE_SCOPE_ERRORS:
            await close_stale()
            return False
        except DomainError as exc:
            if exc.code in _RUN_ERROR_CODES:
                await close_stale()
                return False
            if exc.code != ErrorCode.UNAUTHENTICATED:
                raise
        except ValueError:
            pass
        else:
            return True
        closed = True
        await websocket.close(code=CLOSE_UNAUTHENTICATED, reason="Phiên đăng nhập hết hiệu lực")
        return False

    async def send_unlocked(msg: WsMessage) -> None:
        if not await validate():
            return
        if authority is not None:
            msg = msg.model_copy(update={"run_id": authority.run_id})
        await websocket.send_text(msg.model_dump_json())

    async def send(msg: WsMessage) -> None:
        async with send_lock:
            await send_unlocked(msg)

    connection_id = None
    try:
        with authority.bind() if authority is not None else nullcontext():
            # Register before snapshot while holding the send lock. Updates
            # cannot slip between taking a snapshot and joining the registry.
            async with send_lock:
                connection_id = realtime.register(
                    send, role, user.user_id, run_id=authority.run_id if authority else None
                )
                if await validate():
                    await send_unlocked(await asyncio.to_thread(snapshot, user))
            while not closed:
                try:
                    text = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_RECHECK_SECONDS)
                except TimeoutError:
                    async with send_lock:
                        await validate()
                    continue
                try:
                    kind = json.loads(text).get("type")
                except (ValueError, AttributeError):
                    continue
                if kind == "ping":
                    await send(WsMessage(type=WsMessageType.PONG, payload={}, sent_at=datetime.now(UTC)))
    except WebSocketDisconnect:
        pass
    except _STALE_SCOPE_ERRORS:
        await close_stale()
    except DomainError as exc:
        if exc.code not in _RUN_ERROR_CODES:
            raise
        await close_stale()
    finally:
        if connection_id is not None:
            realtime.unregister(connection_id)


def _operator_snapshot(user) -> WsMessage:
    overview = station_service.overview()
    return WsMessage(
        type=WsMessageType.STATION_SNAPSHOT, payload=overview.model_dump(mode="json"), sent_at=datetime.now(UTC)
    )


def _resident_snapshot(user) -> WsMessage:
    view = charging_service.session_view(user.user_id)
    return WsMessage(
        type=WsMessageType.SCHEDULE_CHANGED, payload=view.model_dump(mode="json"), sent_at=datetime.now(UTC)
    )


@router.websocket("/ws/operator")
async def operator_stream(websocket: WebSocket) -> None:
    await _serve(websocket, Role.OPERATOR, _operator_snapshot)


@router.websocket("/ws/resident")
async def resident_stream(websocket: WebSocket) -> None:
    await _serve(websocket, Role.RESIDENT, _resident_snapshot)
