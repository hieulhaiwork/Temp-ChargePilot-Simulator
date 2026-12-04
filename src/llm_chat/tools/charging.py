"""Tools nghiệp vụ sạc cho Agent F1 — Agent HIỂU yêu cầu, CODE tính toán và quyết định.

Ranh giới (FR5; khoá bởi tests/test_architecture.py): tools chỉ gọi src/services/*,
không import optimizer/guard/simulator. Agent không tự quyết công suất, không gửi lệnh
trạm, không ghi đè điều kiện an toàn — và KHÔNG có tool nào tạo Command.

Luồng đặt lịch qua chat (AC1):
    propose_charging_plan (what-if, màn S3 — kết quả đã gồm kWh do code tính)
    → confirm_booking  [RISKY → HITL interrupt: cư dân bấm "Xác nhận" ở S3 = resume approve]

Danh tính (ADR-006): `resident_id` KHÔNG phải tham số của tool. Tool nhận `config: RunnableConfig`
do LangChain tiêm — tham số này không nằm trong schema gửi cho LLM — và đọc
config["configurable"]["resident_id"] mà router đã đặt từ token đăng nhập.

Tham số `request: ChargeRequest` → LLM phải trả đúng schema; validator (target > now,
datetime có múi giờ, deadline sau giờ đến) chạy NGAY tại ranh giới tool (schema-first).

Trạng thái: lookup_vehicle, estimate_charging_energy và phần lấy resident_id chạy thật. Các tool
còn lại gọi charging_service đang là stub [T2.2/T2.5]; act_node ghi TOOL_ERROR vào trace.
Owner: TV3. Task: T2.5.
"""

import json

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from src.config import get_settings
from src.models.api import ErrorCode
from src.models.charging import ChargeRequest, ScheduleProposal
from src.services import catalog, charging_demo, charging_service
from src.services.energy import estimate_energy
from src.services.errors import DomainError

PROPOSAL_TOOL_NAME = "propose_charging_plan"  # act_node lưu kết quả tool này vào state.proposal (payload S3)
CONFIRM_TOOL_NAME = "confirm_booking"  # RISKY — có trong RISKY_TOOL_NAMES


def _svc():
    """Chọn charging_demo khi bật AGENT_DEMO_SERVICES=true (chạy thử khi T2.2 còn stub)."""
    return charging_demo if get_settings().agent_demo_services else charging_service


def _current_resident_id(config: RunnableConfig) -> str:
    """resident_id lấy từ phía server (token đăng nhập → routes.chat → config), KHÔNG do LLM điền.

    Nếu LLM điền được resident_id, một prompt injection có thể xem/sửa lịch của cư dân khác.
    Thiếu thì raise ngay — không có giá trị mặc định, không đoán.
    """
    resident_id = (config.get("configurable") or {}).get("resident_id")
    if not resident_id:
        raise DomainError(
            ErrorCode.UNAUTHENTICATED, "Không xác định được cư dân đang chat (thiếu resident_id phía server)"
        )
    return str(resident_id)


def _chat_idempotency_key(config: RunnableConfig) -> str | None:
    """Khoá idempotency của luồng chat (ADR-008): gắn theo từng proposal/quote, không khoá cả phiên 24h."""
    configurable = config.get("configurable") or {}
    thread_id = configurable.get("thread_id")
    quote_id = configurable.get("quote_id")
    if thread_id and quote_id:
        return charging_service.chat_booking_key(thread_id, quote_id)
    return None


@tool
def lookup_vehicle(vehicle_model: str) -> str:
    """Tra thông số một mẫu xe trong danh mục ChargePilot: dung lượng pin khả dụng, công suất sạc AC tối đa.

    Args:
        vehicle_model: Mã xe trong danh mục, ví dụ "VINFAST_VF3_P001". Truyền chuỗi rỗng "" để nhận danh sách mã hợp lệ.

    Returns:
        JSON thông số xe, hoặc JSON {"error": ..., "valid_models": [...]} nếu mã không có.
    """
    vehicles = catalog.load_vehicle_catalog()
    try:
        return catalog.get_vehicle(vehicle_model).model_dump_json()
    except catalog.UnknownVehicleError:
        pass
    return json.dumps(
        {"error": "unknown_vehicle_model", "vehicle_model": vehicle_model, "valid_models": sorted(vehicles)},
        ensure_ascii=False,
    )


@tool
def estimate_charging_energy(vehicle_model: str, soc_now: float, soc_target: float) -> str:
    """Tính điện năng cần nạp (kWh) bằng công thức FR3 của hệ thống. KHÔNG tự tính kWh bằng suy luận.

    Args:
        vehicle_model: Mã xe trong danh mục (xem lookup_vehicle).
        soc_now: % pin hiện tại, 0–100.
        soc_target: % pin mong muốn, 0–100, phải lớn hơn soc_now.

    Returns:
        JSON gồm battery_energy_kwh (nạp vào pin), grid_energy_kwh (lấy từ lưới), efficiency.
    """
    spec = catalog.get_vehicle(vehicle_model)
    return estimate_energy(spec, soc_now, soc_target).model_dump_json()


@tool
def propose_charging_plan(request: ChargeRequest, config: RunnableConfig) -> str:
    """Hỏi bộ tối ưu phương án sạc (what-if, CHƯA giữ chỗ): đầu nối, khung giờ, kWh, chi phí điện đầu vào ước tính (chưa VAT), lý do.

    Kết quả đã gồm kWh do hệ thống tính — không cần gọi estimate_charging_energy trước.
    Nếu không kịp hạn, kết quả kèm phương án thay thế (giờ khác, mức pin thấp hơn, vào hàng đợi).
    Thiếu trường nào trong request thì HỎI LẠI cư dân trước, không tự đoán.

    Args:
        request: Yêu cầu sạc; thời gian theo ISO 8601 CÓ múi giờ, vd "2026-11-17T07:00:00+07:00".
    """
    return _svc().quote(request, _current_resident_id(config)).model_dump_json()


@tool
async def confirm_booking(request: ChargeRequest, config: RunnableConfig) -> str:
    """[RISKY — cần cư dân xác nhận ở màn S3] Chốt lịch sạc theo phương án vừa đề xuất.

    Chỉ gọi SAU propose_charging_plan, khi cư dân muốn chốt. Hệ thống sẽ dừng để cư dân bấm Xác nhận.

    Args:
        request: Đúng yêu cầu đã dùng cho propose_charging_plan.

    Returns:
        JSON biên nhận gồm mã và trạng thái đặt lịch, đầu nối, khung giờ, điện năng và chi phí điện đầu vào ước tính (chưa VAT).
    """
    configurable = config.get("configurable") or {}
    key = _chat_idempotency_key(config)
    if key is None or not configurable.get("accepted_proposal"):
        raise DomainError(ErrorCode.NO_PENDING_CONFIRMATION, "Cần xác nhận thẻ phương án trước khi đặt lịch.")
    accepted = charging_service.AcceptedQuote(
        ScheduleProposal.model_validate(configurable["accepted_proposal"]),
        configurable["quote_expires_at"],
    )
    booking = await _svc().book(request, _current_resident_id(config), idempotency_key=key, accepted_quote=accepted)
    return booking.model_dump_json(
        include={
            "booking_id": True,
            "status": True,
            "connector_id": True,
            "planned_start": True,
            "planned_end": True,
            "estimated_cost_vnd": True,
            "energy": {"battery_energy_kwh", "grid_energy_kwh"},
        }
    )


@tool
def get_queue_status(config: RunnableConfig) -> str:
    """Vị trí trong hàng đợi và thời gian chờ dự kiến của cư dân đang chat (dùng khi cư dân đến mà hết đầu nối)."""
    return _svc().queue_status(_current_resident_id(config)).model_dump_json()


@tool
def explain_schedule(config: RunnableConfig) -> str:
    """Lý do lịch sạc hiện tại của cư dân được xếp hoặc bị thay đổi — lấy từ nhật ký quyết định, không suy diễn."""
    resident_id = _current_resident_id(config)
    service = _svc()
    reasons = service.explain(resident_id)
    booking = service.current_booking(resident_id)
    return json.dumps(
        {
            "reasons": reasons,
            "connector_id": booking.connector_id if booking else None,
            "energy": booking.energy.model_dump() if booking else None,
        },
        ensure_ascii=False,
    )


@tool
def get_tariff_info(time_hhmm: str | None = None, date_iso: str | None = None) -> str:
    """Tra giá điện đầu vào của trạm (chưa VAT, không phải giá dịch vụ cư dân).

    Args:
        time_hhmm: Giờ HH:MM. Bỏ trống để xem lịch biểu giá tuần.
        date_iso: Ngày YYYY-MM-DD. Nếu bỏ trống khi tra giờ, dùng ngày mô phỏng hiện tại và trả ngày đã resolve.
    """
    from src.services.tariff_query import tariff_info

    result = tariff_info(time_hhmm, date_iso)
    result["applies_to"] = "Cả trụ AC và DC dùng chung biểu giá điện đầu vào lưới"
    return json.dumps(result, ensure_ascii=False)


CHARGING_TOOLS = [
    lookup_vehicle,
    estimate_charging_energy,
    propose_charging_plan,
    confirm_booking,
    get_queue_status,
    explain_schedule,
    get_tariff_info,
]
