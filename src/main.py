"""FastAPI app của ChargePilot — gắn router, quy ước lỗi (ADR-008), /health và /ready.

Stub chưa làm `raise NotImplementedError("[Txx] …")` → 501 kèm task_id (ADR-004).
Service ném DomainError → HTTP theo mã lỗi. Lỗi không lường trước → 500 với thông điệp chung;
chi tiết chỉ nằm trong log kèm request_id.
"""

import asyncio
import logging
import re
from contextlib import asynccontextmanager, nullcontext
from subprocess import SubprocessError
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api import auth, catalog, copilot, demo, guest, operations, resident, simulation, ws
from src.api.paths import API_PREFIX
from src.api.routes import router
from src.api.run_fence import RUN_HEADER, RunFenceMiddleware
from src.config import DEMO_LOOPBACK_HOSTS, get_settings, local_demo_personas_enabled
from src.models.api import ErrorCode, ErrorResponse, ReadinessReport
from src.models.events import EventType, StationEvent
from src.services import auth as auth_service
from src.services import catalog as catalog_service
from src.services import control_loop, repository, runtime
from src.services.copilot.integration import CopilotIntegration
from src.services.copilot.negotiation_lifecycle import NegotiationCoordinator, reconcile_pending_negotiations
from src.services.demo_trace_service import trace_revision
from src.services.errors import DomainError
from src.services.interactive_scenario import resolve_interactive_inputs
from src.services.run_authority import RunAuthority

REQUEST_ID_HEADER = "X-Request-ID"

logger = logging.getLogger("chargepilot.app")

_TASK_ID = re.compile(r"\[(T\d+\.\d+[a-z]?)")  # "[T2.2] …" hoặc "[T1.5/T3.4] …" → lấy task đầu tiên
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_HTTP_CODES = {401: ErrorCode.UNAUTHENTICATED, 403: ErrorCode.FORBIDDEN, 404: ErrorCode.NOT_FOUND}


async def _initialize_negotiation_startup(
    live_rt: runtime.StationRuntime,
    negotiation: NegotiationCoordinator,
) -> bool:
    """Confirm durable negotiation recovery before opening auto-trigger hooks (B01 fail-closed)."""
    live_rt.negotiation_recovery_blocked = True
    live_rt.negotiation_hook = None
    try:
        await reconcile_pending_negotiations(live_rt, include_all_approved=True)
    except Exception:
        logger.exception("Khôi phục đề xuất thương lượng đang dang dở thất bại — tạm khoá thương lượng")
        live_rt.negotiation_recovery_blocked = True
        live_rt.negotiation_hook = None
        return False
    if live_rt.negotiation_recovery_blocked or live_rt.unresolved_negotiation_applies:
        return False
    if get_settings().negotiation_profile == "demo" and catalog_service.load_negotiation_config().auto_trigger_enabled:
        live_rt.negotiation_hook = negotiation.on_replan_completed
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Starting %s in %s mode", settings.app_name, settings.app_env)
    if settings.app_env == "production":
        raise ValueError("G7.1 là checkpoint cô lập, không cho phép production/public startup.")
    _load_config()
    inputs = resolve_interactive_inputs(settings)
    scenario = None
    claim = None
    authority = None
    app.state.run_authority = None
    catalog_attached = False
    tariff_attached = False
    failed = True
    try:
        if inputs is not None:
            if not settings.g7_isolated_checkpoint or not local_demo_personas_enabled(settings):
                raise ValueError("G7.1 requires G7_ISOLATED_CHECKPOINT=true and local loopback demo.")
            runtime.require_fresh_primary_runtime()
            runtime.validate_product_dc_composition(inputs.config)
            try:
                revision = trace_revision()
            except (OSError, SubprocessError):
                revision = None
            claim = repository.claim_interactive_run(
                settings.database_url,
                inputs.run_id,
                station_efficiency=inputs.config.default_charging_efficiency,
                reference_at=inputs.start,
                station_timezone=inputs.config.timezone,
                test_schema=settings.app_env == "test",
                allow_reuse=True,
                run_inputs={
                    "profile": inputs.profile,
                    "scenario": inputs.scenario.model_dump(mode="json"),
                    "config": inputs.config.model_dump(mode="json"),
                    "simulation_start": inputs.start.isoformat(),
                    "clock_scale": settings.sim_time_scale,
                    "interaction_mode": settings.interaction_mode,
                    "policy_id": runtime.live_policy(inputs.config)[0],
                    "source_revision": revision.base_commit if revision else None,
                    "source_fingerprint": revision.working_tree_fingerprint if revision else None,
                    **(
                        {"packaged_source_fingerprint": revision.packaged_source_fingerprint}
                        if revision and revision.packaged_source_fingerprint
                        else {}
                    ),
                },
            )
            catalog_service.attach_run_catalog(claim.snapshot)
            catalog_attached = True
            catalog_service.attach_run_tariff(claim.tariff)
            tariff_attached = True
            scenario = inputs.build()
            authority = RunAuthority(claim)
            app.state.run_authority = authority
        elif settings.app_env == "test":
            repository.validate_test_startup(settings.database_url)
        else:
            raise ValueError("G7.1 requires an isolated Interactive Scenario; no public/non-interactive startup.")
        repository.init(settings.database_url, scope=claim.scope if claim is not None else None)
        if authority is not None:
            repository.require_explicit_run_scope()
        with authority.bind() if authority is not None else nullcontext():
            if settings.app_env == "test":
                auth_service.ensure_seed_users()
            if local_demo_personas_enabled(settings) and settings.local_operator_bootstrap:
                auth_service.ensure_local_operator()
            async with _running_lifespan(app, settings, scenario, authority):
                if claim is not None:
                    app.state.g7_checkpoint_local = settings.app_env != "test"
                yield
        failed = authority is not None and authority.status == "failed"
    finally:
        app.state.g7_checkpoint_local = False
        try:
            if claim is not None:
                try:
                    claim.close(failed=failed)
                except Exception:
                    # If the connection has died, the next successful owner
                    # will terminalize the abandoned row. Never reconnect.
                    logger.exception("Could not terminalize run on lost claim connection")
        finally:
            if tariff_attached:
                catalog_service.detach_run_tariff(claim.tariff)
            if catalog_attached:
                catalog_service.detach_run_catalog(claim.snapshot)
            repository.dispose()
            app.state.run_authority = None


@asynccontextmanager
async def _running_lifespan(app, settings, scenario, authority=None):
    # T2.6: vòng nền (bước simulator, TICK, hết hạn phê duyệt) — chỉ khi CONTROL_LOOP_ENABLED. Tắt thì sự kiện vẫn
    # được xử lý ngay trong request (ADR-007), nhưng xe đến / rời theo giờ chỉ được thấy ở request kế tiếp.
    runtime.register_app_loop(asyncio.get_running_loop())  # sự kiện của đường đọc tới control_loop cả khi vòng nền tắt
    stop = asyncio.Event()
    background: asyncio.Task | None = None
    monitor: asyncio.Task | None = None
    halt: asyncio.Task | None = None
    live_rt: runtime.StationRuntime | None = None
    negotiation = NegotiationCoordinator()
    app.state.negotiation = negotiation

    def integration_runtime():
        if authority is not None:
            authority.require_local()
            if live_rt is None:
                raise DomainError(ErrorCode.RUN_NOT_READY, "Runtime chưa sẵn sàng")
            return live_rt
        return runtime.get_runtime()

    integration = CopilotIntegration(get_runtime=integration_runtime) if authority is not None else CopilotIntegration()

    async def halt_workers():
        await stop.wait()
        try:
            await integration.close()
        finally:
            await negotiation.close()

    app.state.copilot = integration
    try:
        if settings.control_loop_enabled:
            live_rt = (
                runtime.get_runtime(interactive=scenario, authority=authority)
                if scenario is not None
                else runtime.get_runtime()
            )
            await _initialize_negotiation_startup(live_rt, negotiation)
            if scenario is not None:
                await scenario.settle_due(live_rt)
                if scenario.failed or scenario.due(live_rt.simulator.now) or live_rt.has_pending_safety():
                    raise RuntimeError("Interactive Scenario không thể hoàn tất mốc khởi động. Hãy kiểm tra log.")
                if live_rt.plan is None:
                    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=scenario.start), live_rt)
                live_rt.start_interactive_clock()
            if authority is not None:
                authority.claim.activate()
                authority.set_status("active")
                monitor = asyncio.create_task(authority.monitor(stop))
                halt = asyncio.create_task(halt_workers())
            background = asyncio.create_task(control_loop.run_forever(stop, live_rt))
        yield
    finally:
        stop.set()
        if authority is not None:
            authority.set_status("stopped")
        try:
            if monitor is not None:
                await monitor
            if halt is not None:
                await halt
            else:
                try:
                    await integration.close()
                finally:
                    await negotiation.close()
            if background is not None:
                await background
        finally:
            del app.state.copilot
            del app.state.negotiation
            runtime.register_app_loop(None)
            if scenario is not None:
                if live_rt is not None:
                    live_rt.deliver = None
                    for delivery in tuple(live_rt.deliveries):
                        delivery.cancel()
                    await asyncio.gather(
                        *(asyncio.wrap_future(delivery) for delivery in tuple(live_rt.deliveries)),
                        return_exceptions=True,
                    )
                runtime.reset_runtime()
            if authority is not None and authority.chat_threads:
                from src.api import routes

                checkpointer = getattr(routes.agent, "checkpointer", None)
                if checkpointer is not None:
                    for thread_id in tuple(authority.chat_threads):
                        await checkpointer.adelete_thread(thread_id)
                authority.chat_threads.clear()
            repository.dispose()
            logger.info("Shutting down")


_ERROR = {"model": ErrorResponse}
app = FastAPI(
    title="ChargePilot API",
    description=(
        "AI Agent quản lý & tối ưu trạm sạc EV (SC-16, T019). "
        "Endpoint trả 501 là phần skeleton chưa implement — `task_id` ghi mã task (vd T2.2)."
    ),
    version="1.0.0",
    lifespan=lifespan,
    # Hiện envelope lỗi trên OpenAPI để frontend có type (ADR-008).
    responses={401: _ERROR, 403: _ERROR, 404: _ERROR, 409: _ERROR, 501: _ERROR, 503: _ERROR},
)

settings = get_settings()
app.add_middleware(RunFenceMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(","),
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[REQUEST_ID_HEADER, RUN_HEADER, "Location", "Retry-After"],
)


class G7LocalCheckpointMiddleware:
    """No remote HTTP/WS on a running isolated checkpoint, even if CLI bind differs from APP_HOST."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in {"http", "websocket"} and getattr(scope["app"].state, "g7_checkpoint_local", False):
            client = scope.get("client")
            forwarded = any(
                name.startswith(b"x-forwarded-") or name in {b"forwarded", b"via", b"x-real-ip"}
                for name, _ in scope.get("headers", [])
            )
            if not client or client[0] not in DEMO_LOOPBACK_HOSTS or forwarded:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse(status_code=403, content={"detail": "G7.1 requires direct loopback."})(
                        scope, receive, send
                    )
                return
        await self.app(scope, receive, send)


app.add_middleware(G7LocalCheckpointMiddleware)


MAX_REQUEST_BODY_BYTES = 10 * 1024 * 1024


@app.middleware("http")
async def body_size_limit_middleware(request: Request, call_next) -> Response:
    """Reject oversized request bodies (both Content-Length and chunked) before full buffering."""
    kiosk = request.url.path.startswith(f"{API_PREFIX}{guest.PREFIX}/")
    limit = 2048 if kiosk else MAX_REQUEST_BODY_BYTES
    cl = request.headers.get("content-length")
    if cl is not None and cl.isdigit() and int(cl) > limit:
        return Response(status_code=413, content="Request body too large", headers={"Cache-Control": "no-store"})

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            return Response(status_code=413, content="Request body too large", headers={"Cache-Control": "no-store"})
        chunks.append(chunk)

    request._body = b"".join(chunks)
    response = await call_next(request)
    if kiosk:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def request_id_middleware(request: Request, call_next) -> Response:
    """Mỗi request một id: nhận từ client nếu hợp lệ, không thì sinh mới; trả lại trong header."""
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    request.state.request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid4().hex
    response = await call_next(request)
    response.headers[REQUEST_ID_HEADER] = request.state.request_id
    return response


def _error(
    request: Request,
    status_code: int,
    code: ErrorCode,
    detail: str,
    *,
    task_id: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        detail=detail,
        code=code,
        task_id=task_id,
        request_id=getattr(request.state, "request_id", None),
        status="not_implemented" if code == ErrorCode.NOT_IMPLEMENTED else None,
    )
    return JSONResponse(
        status_code=status_code, content=body.model_dump(mode="json", exclude_none=True), headers=headers
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Pydantic model-level validation includes the entire input by default;
    # registration must never echo newly entered passwords in error responses.
    if request.url.path == "/api/v1/auth/register":
        return JSONResponse(
            status_code=422,
            content={"detail": "Thông tin đăng ký không hợp lệ."},
            headers={"Cache-Control": "no-store"},
        )
    if request.url.path.startswith(f"{API_PREFIX}{guest.PREFIX}/"):
        return JSONResponse(status_code=422, content={"detail": "Thông tin Kiosk không hợp lệ."})
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(NotImplementedError)
async def not_implemented_handler(request: Request, exc: NotImplementedError) -> JSONResponse:
    """Contract-first: endpoint đã có hợp đồng (OpenAPI) nhưng logic chưa làm → 501, không phải 500."""
    detail = str(exc) or "Chưa implement"
    match = _TASK_ID.search(detail)
    return _error(request, 501, ErrorCode.NOT_IMPLEMENTED, detail, task_id=match.group(1) if match else None)


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
    return _error(request, exc.http_status, exc.code, exc.detail, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """401/403/404 do router và deps ném — bọc vào cùng envelope, giữ header (vd WWW-Authenticate)."""
    code = _HTTP_CODES.get(exc.status_code, ErrorCode.HTTP_ERROR)
    return _error(request, exc.status_code, code, str(exc.detail), headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Lỗi không lường trước: log đầy đủ kèm request_id, trả thông điệp chung (không lộ nội bộ)."""
    request_id = getattr(request.state, "request_id", None)
    logger.exception("FAILED %s %s request_id=%s", request.method, request.url.path, request_id)
    return _error(
        request, 500, ErrorCode.INTERNAL_ERROR, "Lỗi máy chủ. Vui lòng thử lại; nếu còn lỗi, báo kèm request_id."
    )


app.include_router(router, prefix=API_PREFIX)  # F1 chat: /chat, /chat/sessions/{session_id}, /status
for feature_router in (
    auth.router,
    catalog.router,
    resident.router,
    operations.router,
    simulation.router,
    demo.router,
    guest.router,
    ws.router,
    copilot.router,
):
    app.include_router(feature_router, prefix=API_PREFIX)


@app.get("/health", tags=["system"])
async def health():
    """Liveness — KHÔNG đụng DB. Render healthCheckPath và ping giữ thức của frontend gọi vào đây."""
    return {"status": "ok", "env": settings.app_env}


def _check(probe) -> str:
    try:
        probe()
    except NotImplementedError as exc:
        match = _TASK_ID.search(str(exc))
        return f"not_implemented [{match.group(1)}]" if match else "not_implemented"
    except Exception:
        logger.exception("FAILED readiness probe %s", getattr(probe, "__name__", probe))
        return "error"
    return "ok"


def _load_config(*, require_vehicles: bool = False) -> None:
    runtime.live_policy(runtime.primary_station_config())
    if require_vehicles:
        catalog_service.current_vehicle_catalog()
        catalog_service.load_tariff()


@app.get("/ready", response_model=ReadinessReport, tags=["system"], responses={503: {"model": ReadinessReport}})
async def ready(response: Response) -> ReadinessReport:
    """Readiness — config nạp được và DB trả lời. Phần còn stub báo `not_implemented [Txx]`, không tính là lỗi."""
    authority = getattr(app.state, "run_authority", None)
    checks = {"config": _check(lambda: _load_config(require_vehicles=True))}
    if authority is None:
        checks["database"] = await run_in_threadpool(_check, repository.ping)
    if authority is not None:
        try:
            await authority.verify()
            checks["database"] = "ok"
            checks["run"] = "ok" if authority.status == "active" else "error"
        except DomainError:
            checks["database"] = "error"
            checks["run"] = "error"
    degraded = "error" in checks.values()
    if degraded:
        response.status_code = 503
    return ReadinessReport(status="degraded" if degraded else "ok", checks=checks)
