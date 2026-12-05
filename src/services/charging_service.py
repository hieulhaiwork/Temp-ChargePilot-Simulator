"""Application service cho luồng đặt lịch sạc của cư dân — điểm vào CHUNG của Agent và API.

Vì sao tồn tại: tool của Agent (F1) và form thủ công (NFR: LLM lỗi vẫn đặt được lịch)
phải đi CÙNG một đường nghiệp vụ, nếu không hai đường sẽ lệch nhau. Agent chỉ được
gọi các hàm ở đây — không gọi thẳng optimizer/guard/simulator (FR5; khoá bởi
tests/test_architecture.py).

Đồng bộ / bất đồng bộ (ADR-007):
  - hàm CHỈ ĐỌC là `def` (router chạy trong threadpool): quote, current_booking,
    session_view, queue_status, explain;
  - hàm PHÁT SỰ KIỆN là `async def` vì event_bus.publish → control_loop.on_event chạy ngay
    trong request: book, cancel, change.

Lỗi nghiệp vụ: ném services.errors.DomainError (không ném HTTPException).
`resident_id` LUÔN do phía gọi lấy từ token (router) hoặc RunnableConfig (tool) — ADR-006.

Owner: TV3. Task: T2.2 (gán đầu nối, hàng đợi, idempotency), T2.5 (Agent), T2.8 (đổi yêu cầu).
"""

import hashlib
import logging
import math
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.models.api import (
    BookingChangeRequest,
    ErrorCode,
    Notification,
    NotificationKind,
    QueueStatus,
    ResidentSessionView,
)
from src.models.charging import (
    Alternative,
    AlternativeKind,
    Booking,
    BookingSource,
    BookingStatus,
    ChargeMode,
    ChargeRequest,
    ConsentScope,
    ProposalCertainty,
    ScheduleProposal,
    VehicleSpec,
)
from src.models.events import EventType, StationEvent
from src.models.station import StationConfig
from src.services import admission, catalog, event_bus, repository
from src.services.energy import estimate_energy
from src.services.errors import DomainError
from src.services.runtime import StationRuntime, get_runtime, visit_of

logger = logging.getLogger(__name__)

QUOTE_ID = "quote-what-if"
_BOOKING_ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_BOOKING_ID_PREFIX = "CP-"
_BOOKING_ID_LEN = 6


def _notify_resident(rt: StationRuntime, resident_id: str, *, kind: NotificationKind, title: str, body: str) -> None:
    if not rt.live:
        return
    repository.add_notification(
        resident_id,
        Notification(
            notification_id=f"ntf-{uuid4().hex[:12]}",
            kind=kind,
            title=title,
            body=body,
            created_at=rt.clock(),
        ),
    )


def _new_booking_id() -> str:
    """Sinh mã đặt lịch ngắn gọn dạng CP-XXXXXX (bỏ 0/O/1/I tránh nhầm), kiểm tra tránh trùng DB."""
    for _ in range(10):
        code = _BOOKING_ID_PREFIX + "".join(secrets.choice(_BOOKING_ID_ALPHABET) for _ in range(_BOOKING_ID_LEN))
        if not repository.booking_id_exists(code):
            return code
    return _BOOKING_ID_PREFIX + "".join(secrets.choice(_BOOKING_ID_ALPHABET) for _ in range(8))


UNMET_TOL_KWH = 0.05  # dưới mức này coi như đủ (sai số làm tròn của LP)
# Final Review §4.6: số lần chạy lại admission khi tập booking đổi giữa lúc tính và lúc commit; hết lượt → PROPOSAL_EXPIRED
BOOKING_COMMIT_ATTEMPTS = 3
ACTIVE = (BookingStatus.CONFIRMED, BookingStatus.QUEUED, BookingStatus.CHARGING)


# ---- helpers -----------------------------------------------------------------------------


def _vehicle(model: str) -> VehicleSpec:
    try:
        return catalog.get_vehicle(model)
    except catalog.UnknownVehicleError:
        raise DomainError(ErrorCode.NOT_FOUND, f"Không có mẫu xe {model!r} trong danh mục") from None


def vehicle_power_cap(config: StationConfig, request: ChargeRequest, vehicle: VehicleSpec) -> float:
    """min(cổng tốt nhất của vùng, giới hạn của xe) — CODE tính lúc đặt, optimizer/guard không gọi catalog."""
    ports = [c.max_power_kw for c in config.connectors if c.zone == request.zone]
    if not ports:
        raise DomainError(ErrorCode.NOT_FOUND, f"Bãi không có cổng vùng {request.zone}")
    if request.zone == "DC":
        if vehicle.max_dc_kw is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Xe {vehicle.vehicle_model} không sạc DC")
        return min(max(ports), vehicle.max_dc_kw)
    return min(max(ports), vehicle.max_ac_power_kw)


def _local(dt: datetime, rt: StationRuntime) -> str:
    return dt.astimezone(ZoneInfo(rt.config.timezone)).strftime("%H:%M %d/%m")


def _request_hash(request: ChargeRequest) -> str:
    snapshot = catalog.current_vehicle_catalog()
    if snapshot.versioned:
        request = canonical_charge_request(request)
    pin = snapshot.pin(request.vehicle_model)
    data = request.model_dump_json()
    if pin is not None:
        data += "|" + pin.model_dump_json()
    return hashlib.sha256(data.encode()).hexdigest()


def canonical_charge_request(request: ChargeRequest) -> ChargeRequest:
    canonical = _vehicle(request.vehicle_model).vehicle_model
    return request if request.vehicle_model == canonical else request.model_copy(update={"vehicle_model": canonical})


def resolve_owned_request(
    request: ChargeRequest, resident_id: str, *, explicit: bool = False, scheduled: bool = False
) -> ChargeRequest:
    """Server resolves the exact car/model pin. Historical unpinned research fixtures are not product."""
    snapshot = catalog.current_vehicle_catalog()
    if not snapshot.versioned:
        if request.owned_vehicle_id is not None:
            raise DomainError(ErrorCode.NOT_FOUND, "Không có xe thuộc sở hữu trong fixture lịch sử")
        return request
    user = repository.get_user(resident_id)
    if user is None or user.deleted_at is not None:
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy tài khoản")
    if scheduled:
        if user.account_kind != "background" or user.origin_run_id != snapshot.run_id or request.owned_vehicle_id:
            raise DomainError(ErrorCode.FORBIDDEN, "Yêu cầu nền không thuộc run hiện tại")
        return canonical_charge_request(request)
    if user.account_kind != "account" or user.role.value != "resident":
        raise DomainError(ErrorCode.FORBIDDEN, "Cần tài khoản cư dân")
    canonical = canonical_charge_request(request)
    cars = repository.list_owned_vehicles(resident_id)
    if request.owned_vehicle_id is not None:
        car = next((car for car in cars if car.vehicle_id == request.owned_vehicle_id), None)
        if car is None:
            raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy xe")
        if car.vehicle_model != canonical.vehicle_model:
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Mẫu xe không khớp xe thuộc sở hữu")
    else:
        if explicit:
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Cần chọn xe thuộc sở hữu")
        found = [car for car in cars if car.vehicle_model == canonical.vehicle_model]
        if len(found) != 1:
            raise DomainError(ErrorCode.BOOKING_CONFLICT, "Hãy chọn đúng một xe thuộc sở hữu (không thể tự suy đoán)")
        car = found[0]
    pin = snapshot.pin(car.vehicle_model)
    if pin is None or pin.model_id != car.model_id:
        raise DomainError(ErrorCode.BOOKING_CONFLICT, "Xe không có revision trong phiên mô phỏng")
    return canonical.model_copy(update={"owned_vehicle_id": car.vehicle_id})


def chat_booking_key(thread_id: str, quote_id: str) -> str:
    """Opaque key within the existing 80-character idempotency column."""
    return f"chat:{hashlib.sha256(f'{thread_id}:{quote_id}'.encode()).hexdigest()}"


def chat_booking_receipt(request: ChargeRequest, resident_id: str, thread_id: str, quote_id: str) -> Booking | None:
    return repository.find_idempotent(
        chat_booking_key(thread_id, quote_id), resident_id, _request_hash(resolve_owned_request(request, resident_id))
    )


def _hypothetical(rt: StationRuntime, request: ChargeRequest, resident_id: str, booking_id: str) -> Booking:
    vehicle = _vehicle(request.vehicle_model)
    if vehicle.vehicle_model != request.vehicle_model:
        request = request.model_copy(update={"vehicle_model": vehicle.vehicle_model})
    energy = estimate_energy(vehicle, request.soc_now, request.soc_target, config=rt.config)
    return Booking(
        booking_id=booking_id,
        resident_id=resident_id,
        request=request,
        status=BookingStatus.CONFIRMED,
        energy=energy,
        vehicle_pin=catalog.current_vehicle_catalog().pin(request.vehicle_model),
        max_charge_power_kw=vehicle_power_cap(rt.config, request, vehicle),
        schedule_version=0,
        created_at=rt.clock(),
    )


def _consent_assumption(consent: ConsentScope) -> str:
    """Final Acceptance §2.4: quote chưa có consent cuối của booking ⇒ ghi rõ consent đã giả định (code sinh)."""
    return (
        "Giả định phạm vi đồng ý (consent) chưa chốt: lùi giờ bắt đầu tối đa "
        f"{consent.max_start_delay_minutes} phút, {'được' if consent.allow_power_reduction else 'không được'} giảm "
        f"công suất, {'có' if consent.emergency_curtailment else 'không'} đồng ý giảm tải khẩn cấp; khi đặt lịch, "
        "kết quả được tính lại với consent thật của lịch sạc"
    )


async def _what_if(
    rt: StationRuntime, candidate: Booking, exclude: str | None = None, *, assume_consent: bool = False
) -> ScheduleProposal:
    """Admission: chạy policy thực thi trên bản fork của trạm với booking giả định — KHÔNG giữ chỗ (ADR-019 Phase 3).

    `assume_consent=True` (quote): consent của `candidate` chỉ là giả định ⇒ thêm vào `assumptions`. book / change
    chạy trên consent thật của booking nên không thêm.
    """
    result = await admission.evaluate(rt, candidate, exclude=exclude)
    if result.validity != admission.VALIDITY_DETERMINISTIC:
        # RT3-CONTRACT 1.2 §5.5 / D-04 (F03-DESIGN: INDETERMINATE never maps to feasible=True nor to an HTTP success that
        # commits): never turn an unreliable rollout into a feasibility verdict — 503 + Retry-After, nothing persisted.
        logger.warning("admission INDETERMINATE for %s: %s", candidate.booking_id, result.indeterminate_reasons)
        raise DomainError(
            ErrorCode.ADMISSION_INDETERMINATE,
            "Hệ thống chưa tính xong lịch sạc một cách tin cậy (đang tải cao); chưa có kết luận khả thi hay không — "
            "vui lòng thử lại sau ít giây",
            retry_after=admission.ADMISSION_RETRY_AFTER_S,
        )
    energy = candidate.energy
    need = energy.grid_energy_kwh
    unmet = result.unmet_kwh
    connector_id = result.connector_id
    planned_start = result.charge_start or result.plugged_at
    planned_end = result.charge_end
    if planned_end and planned_end > candidate.request.deadline:
        planned_end = candidate.request.deadline
    queue_position = result.queue_position
    feasible = connector_id is not None and unmet <= UNMET_TOL_KWH
    reasons = [f"Cần {energy.grid_energy_kwh:.1f} kWh (tính bằng code từ dung lượng pin và hiệu suất, FR3)"]
    if result.safety_interrupted:
        reasons.append("Mô phỏng dừng vì trạng thái an toàn chưa được xác nhận")
    if connector_id:
        reasons.append(f"Đầu nối {connector_id}, công suất tối đa {candidate.max_charge_power_kw:g} kW")
    if planned_start and planned_end:
        reasons.append(f"Dự kiến sạc {_local(planned_start, rt)} → {_local(planned_end, rt)}")
    if queue_position:
        reasons.append(f"Đang hết cổng {candidate.request.zone}: vị trí {queue_position} trong hàng đợi")
    if unmet > UNMET_TOL_KWH:
        reasons.append(f"Thiếu khoảng {unmet:.1f} kWh so với yêu cầu trước giờ lấy xe")
    reasons.append(f"Mô phỏng theo đúng chiến lược đang vận hành ({result.policy}) trên bản sao trạng thái trạm")
    if result.approvals_for_candidate:
        reasons.append(
            f"Phụ thuộc phê duyệt: {result.approvals_for_candidate} lệnh của xe này cần bạn đồng ý (vượt phạm vi đã cho "
            "phép); kết quả trên coi như chưa được duyệt"
        )
    if result.approvals_for_others:
        reasons.append(
            f"Phụ thuộc phê duyệt: {result.approvals_for_others} lệnh của xe khác đang chờ duyệt; khi được duyệt / từ chối "
            "lịch của bạn có thể đổi"
        )
    reasons.append("Đây là ước tính theo trạng thái trạm lúc này, không phải cam kết bảo đảm (xem giả định)")
    if feasible and planned_end:
        # Căn mốc giây về 0 để khớp chính xác với giờ HH:MM hiển thị trên UI (tránh lệch 1 phút do cắt giây).
        dl_min = candidate.request.deadline.replace(second=0, microsecond=0)
        end_min = planned_end.replace(second=0, microsecond=0)
        slack = max(0.0, (dl_min - end_min).total_seconds() / 60)
    else:
        slack = None
    alternatives = [] if feasible else _alternatives(rt, candidate, need - unmet, planned_start, connector_id)
    return ScheduleProposal(
        feasible=feasible,
        energy=energy,
        vehicle_pin=candidate.vehicle_pin,
        owned_vehicle_id=candidate.request.owned_vehicle_id,
        connector_id=connector_id,
        planned_start=planned_start,
        planned_end=planned_end,
        estimated_cost_vnd=result.cost_vnd,
        slack_minutes=round(slack) if slack is not None else None,
        queue_position=queue_position,
        reasons=reasons,
        alternatives=alternatives,
        certainty=ProposalCertainty.CONDITIONAL if result.depends_on_approval else ProposalCertainty.ESTIMATE,
        approvals_pending_for_booking=result.approvals_for_candidate,
        approvals_pending_for_others=result.approvals_for_others,
        assumptions=[
            *admission.ASSUMPTIONS,
            *([admission.SIMULATION_ASSUMPTION] if admission.assumes_on_time_decisions(result.policy) else []),
            *([_consent_assumption(candidate.consent)] if assume_consent else []),
        ],
    )


def _with_changes(req: ChargeRequest, **changes) -> ChargeRequest:
    """Yêu cầu đã chỉnh sẵn cho một phương án (G6). Validator chạy lại để không tạo yêu cầu sai."""
    return ChargeRequest.model_validate({**req.model_dump(), **changes})


def _alternatives(
    rt: StationRuntime, candidate: Booking, deliverable_kwh: float, start: datetime | None, connector_id: str | None
) -> list[Alternative]:
    """FR4 — editable suggestions, not a guarantee of feasibility. Never repeat an unchanged request."""
    req = candidate.request
    vehicle = _vehicle(req.vehicle_model)
    now = rt.clock()
    begin = max(start or req.arrival_time or now, now)
    hours_needed = candidate.energy.grid_energy_kwh / candidate.max_charge_power_kw
    later = max(begin + timedelta(hours=hours_needed), req.deadline + timedelta(minutes=15))
    later = later.replace(second=0, microsecond=0) + timedelta(minutes=15 - later.minute % 15)
    interactive = getattr(rt, "interactive", None)
    limit = None
    if interactive is not None and req.mode == ChargeMode.RESERVATION:
        limit = min(now + timedelta(hours=12), interactive.start + timedelta(minutes=interactive.duration_minutes))
        later = min(later, limit.replace(second=0, microsecond=0))
    options = []
    if later > req.deadline:
        options.append(
            Alternative(
                kind=AlternativeKind.OTHER_TIME,
                description=f"Lấy xe lúc {_local(later, rt)} để đạt {req.soc_target:g}% (gợi ý, cần tính lại)",
                deadline=later,
                request=_with_changes(req, deadline=later),
            )
        )
    efficiency = candidate.energy.efficiency
    reachable = math.floor(req.soc_now + max(deliverable_kwh, 0) * efficiency / vehicle.usable_capacity_kwh * 100)
    if req.soc_now < reachable < req.soc_target and (limit is None or req.deadline <= limit):
        options.append(
            Alternative(
                kind=AlternativeKind.LOWER_TARGET,
                description=f"Thử sạc tới {reachable}% để kịp giờ lấy xe (cần tính lại)",
                soc_target=reachable,
                request=_with_changes(req, soc_target=reachable),
            )
        )
    if not options:
        options.append(
            Alternative(
                kind=AlternativeKind.OTHER_TIME,
                description="Chưa có phương án thay thế trong khung giờ hợp lệ. Hãy sửa giờ đến, vùng sạc hoặc mục tiêu pin.",
            )
        )
    return options


def _ensure_no_active_booking(resident_id: str) -> None:
    current = repository.active_booking(resident_id)
    if current is not None:
        raise DomainError(ErrorCode.BOOKING_CONFLICT, f"Bạn đã có lịch sạc {current.booking_id} đang hiệu lực")


def _own_active(booking_id: str, resident_id: str) -> Booking:
    booking = repository.get_booking(booking_id)
    if booking is None or booking.resident_id != resident_id:
        raise DomainError(ErrorCode.NOT_FOUND, "Không tìm thấy lịch sạc này")  # không lộ booking của người khác
    if booking.status not in ACTIVE:
        raise DomainError(ErrorCode.BOOKING_CONFLICT, f"Lịch sạc đã ở trạng thái {booking.status.value}")
    return booking


# ---- API ---------------------------------------------------------------------------------


def _continuous_request(
    rt: StationRuntime, request: ChargeRequest, *, booking_id: str | None = None, form_window: bool = False
) -> None:
    """Validate an Interactive reservation and reject stale Continuous mutations."""
    if (
        rt.interactive is not None
        and booking_id is None
        and request.mode == ChargeMode.RESERVATION
        and request.arrival_time is not None
        and request.arrival_time < rt.simulator.now
    ):
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Giờ đến theo lịch đã qua. Hãy chọn giờ sớm nhất còn khả dụng.")
    if form_window and rt.interactive is not None and booking_id is None and request.mode == ChargeMode.RESERVATION:
        latest = min(
            rt.simulator.now + timedelta(hours=12),
            rt.interactive.start + timedelta(minutes=rt.interactive.duration_minutes),
        )
        if request.deadline > latest:
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Đặt lịch trong 12 giờ và trước khi run kết thúc.")
    if rt.interaction_mode != "continuous":
        return
    now = rt.simulator.now
    if rt.horizon_reached() or rt.has_pending_safety():
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Trạm đang kết thúc run hoặc xử lý an toàn. Hãy thử lại.")
    if request.deadline <= now or (
        booking_id is None and request.arrival_time is not None and request.arrival_time < now
    ):
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Giờ đến hoặc hạn sạc đã qua. Hãy cập nhật yêu cầu.")
    if booking_id and any(e.booking_id == booking_id and e.type == EventType.VEHICLE_DEPARTED for e in rt.outbox):
        raise DomainError(ErrorCode.BOOKING_CONFLICT, "Xe đã rời trạm. Hãy tải lại lịch sạc.")


def quote(request: ChargeRequest, resident_id: str, *, form_window: bool = False) -> ScheduleProposal:
    """What-if cho màn S3: hỏi bộ tối ưu phương án, KHÔNG giữ chỗ.

    Cách làm (ADR-019 Phase 3): chạy policy đang vận hành trên bản fork của trạm với booking giả định
    (`services/admission.py`), đọc điện thiếu. Không khả thi thì PHẢI trả ≥ 1 phương án thay thế (FR4 —
    ScheduleProposal ép điều này). `reasons` do code sinh từ kết quả, Agent chỉ diễn đạt lại.
    """
    rt = get_runtime()
    rt.sync_clock()
    # Final Acceptance §2.4: quote giữ consent mặc định như cũ (chưa có consent cuối) nhưng ghi rõ giả định đó.
    request = resolve_owned_request(request, resident_id)
    _continuous_request(rt, request, form_window=form_window)
    candidate = _hypothetical(rt, request, resident_id, QUOTE_ID)
    return admission.run_sync(_what_if(rt, candidate, assume_consent=True))


def quote_change(booking_id: str, patch: BookingChangeRequest, resident_id: str) -> ScheduleProposal:
    """G2 — xem trước lịch sau khi đổi yêu cầu; KHÔNG giữ chỗ, KHÔNG đổi booking."""
    rt = get_runtime()
    rt.sync_clock()
    booking = _own_active(booking_id, resident_id)
    new_req = resolve_owned_request(_changed_request(booking, patch), resident_id)
    _continuous_request(rt, new_req, booking_id=booking_id)
    candidate = _hypothetical(rt, new_req, resident_id, booking.booking_id).model_copy(
        update={"consent": booking.consent}
    )
    return admission.run_sync(_what_if(rt, candidate, exclude=booking.booking_id, assume_consent=False))


@dataclass(frozen=True)
class AcceptedQuote:
    proposal: ScheduleProposal
    expires_at: float

    def verify(self, fresh: ScheduleProposal) -> None:
        """S3 estimates allow up to 5 minutes and max(5%, 5,000 VND) of drift."""
        shown = self.proposal
        time_changed = any(
            (old != new) if old is None or new is None else abs(new - old) > timedelta(minutes=5)
            for old, new in ((shown.planned_start, fresh.planned_start), (shown.planned_end, fresh.planned_end))
        )
        old_cost, new_cost = shown.estimated_cost_vnd, fresh.estimated_cost_vnd
        cost_changed = (
            (old_cost != new_cost)
            if old_cost is None or new_cost is None
            else abs(new_cost - old_cost) > max(5_000, old_cost * 0.05)
        )
        if (
            time.time() >= self.expires_at
            or not shown.feasible
            or not fresh.feasible
            or shown.connector_id != fresh.connector_id
            or shown.energy != fresh.energy
            or shown.vehicle_pin != fresh.vehicle_pin
            or shown.owned_vehicle_id != fresh.owned_vehicle_id
            or bool(shown.queue_position) != bool(fresh.queue_position)
            or shown.certainty != fresh.certainty
            or time_changed
            or cost_changed
        ):
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Phương án đã thay đổi hoặc hết hạn. Hãy lấy thẻ mới.")


async def book(
    request: ChargeRequest,
    resident_id: str,
    consent: ConsentScope | None = None,
    idempotency_key: str | None = None,
    *,
    accepted_quote: AcceptedQuote | None = None,
    scheduled_at: datetime | None = None,
    form_window: bool = False,
) -> Booking:
    """Chốt lịch (sau khi cư dân bấm "Xác nhận" ở S3). Phát BOOKING_CREATED → control_loop tính lại ngay.

    - consent=None → lấy ConsentScope mặc định trong hồ sơ cư dân (F8, FR13).
    - idempotency_key: cùng key + cùng request trả lại booking cũ; khác request → DomainError
      IDEMPOTENCY_MISMATCH. Lịch đã huỷ trả xung đột. Luồng chat dùng khoá theo từng báo giá (ADR-008).
    - Cư dân đã có booking đang hiệu lực → DomainError BOOKING_CONFLICT (mặc định Q6).
    - Tính lại mà không còn khả thi (trạm đã đổi từ lúc quote) → DomainError PROPOSAL_EXPIRED.

    Đồng thời (Final Review §4.6) — optimistic concurrency: admission chạy NGOÀI khoá (không giữ trạm suốt rollout);
    commit dưới `rt.booking_lock` kiểm lại idempotency, booking hiệu lực của cư dân và `rt.booking_version`. Tập booking
    đổi giữa lúc tính và lúc commit ⇒ chạy lại admission (tối đa BOOKING_COMMIT_ATTEMPTS), hết lượt ⇒ PROPOSAL_EXPIRED.
    Consent parity: admission chạy với ĐÚNG consent sẽ lưu vào booking (quote giữ consent mặc định như cũ).
    """
    # Scheduled background requests have one durable identity and enter the same admission and commit path.
    if scheduled_at is not None and idempotency_key is None:
        raise ValueError("Scheduled booking requires a scenario event ID")
    request = resolve_owned_request(request, resident_id, scheduled=scheduled_at is not None)
    request_hash = _request_hash(request)
    if idempotency_key:
        existing = repository.find_idempotent(idempotency_key, resident_id, request_hash)
        if existing is not None:
            return existing
    _ensure_no_active_booking(resident_id)
    rt = get_runtime()
    user = repository.get_user(resident_id)
    chosen = consent or (user.consent if user else ConsentScope())
    booking_id = _new_booking_id()
    booking: Booking | None = None
    event: StationEvent | None = None
    for _attempt in range(BOOKING_COMMIT_ATTEMPTS):
        rt.sync_clock()
        seen = rt.admission_fingerprint()  # Final Acceptance §2.3: booking + nguồn / cổng lỗi / policy
        seen_minute = rt.simulator.now
        if scheduled_at is None:
            _continuous_request(rt, request, form_window=form_window)
        source = BookingSource.SCENARIO_RESERVATION if scheduled_at is not None else BookingSource.RESIDENT_APP
        candidate = _hypothetical(rt, request, resident_id, booking_id).model_copy(
            update={"consent": chosen, "source": source, "declared_departure_at": request.deadline}
        )
        proposal = await _what_if(rt, candidate)
        if not proposal.feasible:
            raise DomainError(
                ErrorCode.PROPOSAL_EXPIRED,
                "Phương án không còn kịp hạn — " + "; ".join(a.description for a in proposal.alternatives),
            )
        async with rt.booking_lock, rt.booking_commit_boundary():
            if idempotency_key:
                existing = repository.find_idempotent(idempotency_key, resident_id, request_hash)
                if existing is not None:
                    return existing
            if scheduled_at is None:
                if rt.interactive is not None and request.mode == ChargeMode.RESERVATION:
                    rt.sync_clock()
                _continuous_request(rt, request, form_window=form_window)
                if rt.interaction_mode == "continuous" and rt.simulator.now != seen_minute:
                    continue
            _ensure_no_active_booking(resident_id)
            # IDs are globally unique, including terminal runs. Concurrent
            # admissions must never merge into an existing booking.
            if repository.booking_id_exists(booking_id):
                booking_id = _new_booking_id()
                continue
            if rt.admission_fingerprint() != seen:
                continue  # booking khác / nguồn / cổng đổi trong lúc tính: admission của mình dựa trên trạng thái cũ
            if accepted_quote is not None:
                accepted_quote.verify(proposal)
            booking = candidate.model_copy(
                update={
                    "status": BookingStatus.QUEUED if proposal.queue_position else BookingStatus.CONFIRMED,
                    "connector_id": proposal.connector_id,
                    "planned_start": proposal.planned_start,
                    "planned_end": proposal.planned_end,
                    "estimated_cost_vnd": proposal.estimated_cost_vnd,
                    "schedule_version": rt.plan.version if rt.plan else 0,
                    "created_at": scheduled_at if scheduled_at is not None else datetime.now(UTC),
                }
            )
            repository.save_booking(booking, idempotency_key=idempotency_key, request_hash=request_hash)
            if scheduled_at is None:
                slot_note = f"Cổng {booking.connector_id}" if booking.connector_id else "Đang xếp hàng chờ cổng"
                _notify_resident(
                    rt,
                    resident_id,
                    kind=NotificationKind.INFO,
                    title="Đặt lịch sạc thành công",
                    body=(
                        f"Mã {booking.booking_id} · {slot_note} · "
                        f"{booking.request.soc_now}% → {booking.request.soc_target}% "
                        f"(hạn {booking.request.deadline.strftime('%H:%M')})."
                    ),
                )
            rt.booking_version += 1
            event = StationEvent(
                type=EventType.BOOKING_CREATED, occurred_at=rt.simulator.now, booking_id=booking_id, detail=source.value
            )
            if scheduled_at is not None:
                event = event.model_copy(update={"event_id": idempotency_key})
            rt.queue_events([*rt.simulator.upsert_vehicle(visit_of(booking, rt.simulator.now)), event])
        break
    if booking is None or event is None:
        raise DomainError(
            ErrorCode.PROPOSAL_EXPIRED,
            "Trạm vừa nhận thêm lịch sạc khác trong lúc tính — vui lòng xem lại phương án",
        )
    if scheduled_at is None:
        await event_bus.publish(event)
    else:
        from src.services import control_loop

        await control_loop.on_event(event, rt)
    return repository.get_booking(booking.booking_id) or booking


async def cancel(booking_id: str, resident_id: str) -> Booking:
    """Huỷ booking đang hiệu lực, phát BOOKING_CANCELLED.

    Final Acceptance §2.2: trạng thái được kiểm LẠI dưới `rt.booking_lock` — hai lần huỷ đồng thời chỉ một lần đổi
    trạng thái + một sự kiện (lần kia BOOKING_CONFLICT); booking đã kết thúc trong lúc chờ khoá không bị ghi đè.
    """
    _own_active(booking_id, resident_id)  # kiểm nhanh (NOT_FOUND / đã kết thúc) trước khi chờ khoá
    rt = get_runtime()
    async with rt.booking_lock, rt.booking_commit_boundary():
        booking = _own_active(booking_id, resident_id)
        _continuous_request(rt, booking.request, booking_id=booking_id)
        cancelled = booking.model_copy(update={"status": BookingStatus.CANCELLED})
        repository.save_booking(cancelled)
        _notify_resident(
            rt,
            resident_id,
            kind=NotificationKind.INFO,
            title="Đã huỷ lịch sạc",
            body=f"Lịch sạc {booking.booking_id} đã được huỷ theo yêu cầu của bạn.",
        )
        rt.booking_version += 1
        rt.sync_clock()
        event = StationEvent(type=EventType.BOOKING_CANCELLED, occurred_at=rt.simulator.now, booking_id=booking_id)
        rt.queue_events([*rt.simulator.remove_vehicle(booking_id), event])
        repository.invalidate_open_negotiation_proposals(booking_id, now=rt.simulator.now, reason="booking_cancelled")
    await event_bus.publish(event)
    return cancelled


def _changed_request(booking: Booking, patch: BookingChangeRequest) -> ChargeRequest:
    try:
        return ChargeRequest.model_validate({**booking.request.model_dump(), **patch.model_dump(exclude_none=True)})
    except ValueError as exc:
        raise DomainError(ErrorCode.BOOKING_CONFLICT, f"Yêu cầu mới không hợp lệ: {exc}") from None


async def change(booking_id: str, patch: BookingChangeRequest, resident_id: str) -> Booking:
    """FR8 "đổi yêu cầu": đổi soc_target / deadline của booking đang hiệu lực, phát BOOKING_CHANGED.

    Dựng lại ChargeRequest (validator chạy lại) và tính lại kWh bằng services.energy (FR3).
    Không khả thi → DomainError kèm phương án thay thế (FR4), booking cũ giữ nguyên.

    Final Acceptance §2 — optimistic concurrency như `book`: admission NGOÀI khoá, trên ĐÚNG consent của booking;
    commit dưới `rt.booking_lock` kiểm lại (a) booking vẫn hiệu lực (đã huỷ / kết thúc ⇒ BOOKING_CONFLICT, không "sống
    lại") và (b) `rt.admission_fingerprint()` (booking khác / nguồn / cổng lỗi / policy đổi ⇒ chạy lại admission, tối đa
    BOOKING_COMMIT_ATTEMPTS, hết lượt ⇒ PROPOSAL_EXPIRED). Bản ghi mới dựng từ booking ĐỌC LẠI dưới khoá. Không giữ khoá
    suốt rollout; khoá chỉ có hiệu lực trong một worker (xem `StationRuntime.admission_fingerprint`).
    """
    _changed_request(_own_active(booking_id, resident_id), patch)  # kiểm nhanh: booking + yêu cầu mới hợp lệ
    rt = get_runtime()
    updated: Booking | None = None
    event: StationEvent | None = None
    for _attempt in range(BOOKING_COMMIT_ATTEMPTS):
        rt.sync_clock()
        seen = rt.admission_fingerprint()
        seen_minute = rt.simulator.now
        current = _own_active(booking_id, resident_id)
        request = _changed_request(current, patch)
        _continuous_request(rt, request, booking_id=booking_id)
        candidate = _hypothetical(rt, request, resident_id, booking_id).model_copy(update={"consent": current.consent})
        proposal = await _what_if(rt, candidate, exclude=booking_id)
        if not proposal.feasible:
            raise DomainError(
                ErrorCode.PROPOSAL_EXPIRED,
                "Không đổi được — " + "; ".join(a.description for a in proposal.alternatives),
            )
        async with rt.booking_lock, rt.booking_commit_boundary():
            latest = _own_active(booking_id, resident_id)
            _continuous_request(rt, latest.request, booking_id=booking_id)
            if rt.interaction_mode == "continuous" and rt.simulator.now != seen_minute:
                continue
            if rt.admission_fingerprint() != seen or latest.request != current.request:
                continue  # trạng thái admission dựa vào đã đổi trong lúc tính ⇒ tính lại trên trạng thái mới
            updated = latest.with_revised_commitment(request, candidate.energy).model_copy(
                update={
                    "max_charge_power_kw": candidate.max_charge_power_kw,
                    "planned_start": proposal.planned_start or latest.planned_start,
                    "planned_end": proposal.planned_end,
                    "estimated_cost_vnd": proposal.estimated_cost_vnd,
                }
            )
            repository.save_booking(updated)
            rt.booking_version += 1
            event = StationEvent(type=EventType.BOOKING_CHANGED, occurred_at=rt.simulator.now, booking_id=booking_id)
            rt.queue_events([*rt.simulator.upsert_vehicle(visit_of(updated, rt.simulator.now)), event])
            repository.invalidate_open_negotiation_proposals(booking_id, now=rt.simulator.now, reason="booking_changed")
        break
    if updated is None or event is None:
        raise DomainError(
            ErrorCode.PROPOSAL_EXPIRED,
            "Trạm vừa thay đổi (lịch sạc khác / nguồn / đầu nối) trong lúc tính — vui lòng xem lại phương án",
        )
    await event_bus.publish(event)
    return repository.get_booking(booking_id) or updated


def current_booking(resident_id: str) -> Booking | None:
    """Thẻ xe ở S2: lịch hiện tại (đầu nối, khung giờ)."""
    return repository.active_booking(resident_id)


def session_view(resident_id: str) -> ResidentSessionView:
    """S2 (FR15): booking + lịch công suất + tiến độ sạc + % pin ước tính của chính cư dân."""
    booking = repository.active_booking(resident_id)
    if booking is None:
        return ResidentSessionView()
    rt = get_runtime()
    rt.sync_clock()
    state = rt.simulator.state()
    progress = next((s for s in state.sessions if s.booking_id == booking.booking_id), None)
    plan = next((s for s in rt.plan.sessions if s.booking_id == booking.booking_id), None) if rt.plan else None
    soc = None
    if progress is not None:
        vehicle = _vehicle(booking.request.vehicle_model)
        gained = progress.delivered_grid_kwh * booking.energy.efficiency / vehicle.usable_capacity_kwh * 100
        soc = round(min(booking.request.soc_now + gained, booking.request.soc_target), 1)
    return ResidentSessionView(booking=booking, plan=plan, progress=progress, soc_estimate=soc)


def queue_status(resident_id: str) -> QueueStatus:
    """US2 / AC2 — vị trí hàng đợi + thời gian chờ dự kiến (từ lịch hiện hành; F6 hoãn)."""
    rt = get_runtime()
    rt.sync_clock()
    state = rt.simulator.state()
    booking = repository.active_booking(resident_id)
    if booking is None or booking.booking_id not in state.queue:
        return QueueStatus(booking_id=booking.booking_id if booking else None, queue_length=len(state.queue))
    position = state.queue.index(booking.booking_id) + 1
    session = next((s for s in rt.plan.sessions if s.booking_id == booking.booking_id), None) if rt.plan else None
    start = session.slots[0].start if session and session.slots else None
    wait = max((start - rt.clock()).total_seconds() / 60, 0) if start else None
    return QueueStatus(
        booking_id=booking.booking_id,
        position=position,
        queue_length=len(state.queue),
        estimated_wait_minutes=round(wait) if wait is not None else None,
        estimated_start=start,
    )


def explain(resident_id: str) -> list[str]:
    """US3 — lý do lịch được xếp/thay đổi, lấy từ nhật ký quyết định (không suy diễn)."""
    booking = repository.active_booking(resident_id)
    if booking is None:
        return ["Bạn chưa có lịch sạc nào đang hiệu lực."]
    rt = get_runtime()
    facts = [
        f"Mã đặt lịch {booking.booking_id}: cần {booking.energy.grid_energy_kwh:.1f} kWh để từ {booking.request.soc_now:g}% "
        f"lên {booking.request.soc_target:g}% trước {_local(booking.request.deadline, rt)}."
    ]
    if booking.connector_id:
        facts.append(f"Đầu nối {booking.connector_id}, tối đa {booking.max_charge_power_kw:g} kW (min cổng và xe).")
    session = next((s for s in rt.plan.sessions if s.booking_id == booking.booking_id), None) if rt.plan else None
    if session and session.slots:
        tz = ZoneInfo(rt.config.timezone)
        prices = {rt.tariff.price_at(s.start.astimezone(tz)) for s in session.slots}
        facts.append(
            f"Lịch hiện hành v{rt.plan.version}: sạc {_local(session.slots[0].start, rt)} → "
            f"{_local(session.slots[-1].start + timedelta(minutes=rt.plan.step_minutes), rt)}, "
            f"giá {min(prices):,.0f}–{max(prices):,.0f} VND/kWh (giá điện đầu vào, chưa VAT) — bộ tối ưu chọn giờ rẻ nếu vẫn kịp hạn."
        )
    for entry in reversed(repository.list_decisions(limit=20, booking_id=booking.booking_id)):
        at = _local(entry.timestamp, rt)
        cmd = entry.command
        what = f"{cmd.type.value} {cmd.power_kw:g} kW" if cmd.power_kw is not None else cmd.type.value
        if entry.verdict is not None and not entry.verdict.passed:
            facts.append(f"{at}: lệnh {what} bị Guard chặn — " + "; ".join(v.detail for v in entry.verdict.violations))
        elif entry.executed:
            facts.append(
                f"{at}: {cmd.source.value} áp {what} trên {cmd.connector_id}"
                + (f" ({cmd.reason})" if cmd.reason else "")
            )
        else:
            facts.append(f"{at}: {what} — {entry.note or 'chưa thực thi'}")
    return facts
