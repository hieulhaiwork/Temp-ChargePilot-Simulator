"""Bộ não giả lập (LLM_PROVIDER=mock) — chạy thử toàn bộ tool và luồng S2→S3 mà không cần API key hay VM.

Thiết kế:
- Trích xuất 6 trường ChargeRequest theo luật/regex đơn giản, giữ bộ nhớ nhiều lượt qua `draft_request`.
- Đủ trường → gọi `propose_charging_plan`; thiếu trường → hỏi lại đúng phần thiếu (FR2).
- Cư dân nhắn "chốt" / "xác nhận" → gọi `confirm_booking` (RISKY → HITL interrupt cho màn S3).
- Hỗ trợ đủ 6 tool sạc: `lookup_vehicle`, `estimate_charging_energy`, `propose_charging_plan`,
  `confirm_booking`, `get_queue_status`, `explain_schedule`.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from src.llm_chat.schemas import AgentDecision, FinalAnswer
from src.llm_chat.state import AgentState
from src.models.charging import ChargeRequest
from src.services import catalog
from src.services.runtime import primary_station_config

_PCT_RE = re.compile(r"(\d{1,3})\s*%")
_TIME_RE = re.compile(r"(\d{1,2})\s*(?:h|giờ|:)\s*(\d{1,2})?", re.I)
_VEHICLE_RE = re.compile(r"\b(VINFAST_[A-Z0-9]+_P\d{3}|VF8_NEW_2026|VF9_123|DEMO-\d+|VF\s*-?\s*\d+)\b", re.I)


def _now_local(state: AgentState) -> datetime:
    ctx = state.get("turn_context") or {}
    tz_name = ctx.get("timezone") or primary_station_config().timezone
    tz = ZoneInfo(tz_name)
    raw_now = ctx.get("now")
    if raw_now:
        try:
            parsed = datetime.fromisoformat(raw_now)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=tz)
            return parsed.astimezone(tz)
        except ValueError:
            pass
    return datetime.now(tz)


def _resolve_time(
    base: datetime,
    hour: int,
    minute: int,
    *,
    force_next_day: bool = False,
    allow_same_day_if_future: bool = True,
) -> str:
    tz = base.tzinfo or ZoneInfo(primary_station_config().timezone)
    base_local = base.astimezone(tz) if base.tzinfo is not None else base.replace(tzinfo=tz)
    target_date = base_local.date() + timedelta(days=1 if force_next_day else 0)
    candidate = datetime(target_date.year, target_date.month, target_date.day, hour, minute, 0, 0, tzinfo=tz)
    if not force_next_day and (not allow_same_day_if_future or candidate <= base_local):
        next_date = target_date + timedelta(days=1)
        candidate = datetime(next_date.year, next_date.month, next_date.day, hour, minute, 0, 0, tzinfo=tz)
    return candidate.isoformat()


def _fmt_dt(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        return "—"
    try:
        return datetime.fromisoformat(raw).strftime("%H:%M (%d/%m)")
    except ValueError:
        return raw


def _fmt_vnd(raw: object) -> str:
    if isinstance(raw, (int, float)):
        return f"{int(round(raw)):,}".replace(",", ".") + " VND"
    return f"{raw} VND"


def _fmt_num(raw: object) -> str:
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return str(raw)


def _extract_draft(state: AgentState) -> dict:
    query = state.get("query", "")
    low = query.lower()
    ctx = state.get("turn_context") or {}
    draft = dict(state.get("draft_request") or {})

    # 1. vehicle_model
    mentions = _VEHICLE_RE.findall(query)
    if mentions:
        selected = set()
        vehicles = catalog.load_vehicle_catalog()
        for mention in mentions:
            code = mention.upper().replace(" ", "")
            spoken = code.replace("-", "")
            if re.fullmatch(r"VF\d+", spoken):
                matches = [
                    vehicle.vehicle_model
                    for vehicle in vehicles.values()
                    if vehicle.display_name.upper().replace(" ", "") == f"VINFAST{spoken}"
                ]
                selected.update(matches or [spoken])
            else:
                selected.add(code)
        if len(selected) == 1:
            draft["vehicle_model"] = selected.pop()
        else:
            draft.pop("vehicle_model", None)
            draft["_vehicle_ambiguous"] = True
    elif not draft.get("vehicle_model"):
        draft["vehicle_model"] = ctx.get("vehicle_model")

    # 2. soc_now & soc_target (ưu tiên khớp đúng ngữ cảnh ngay cạnh số % để không bị từ "cần lấy xe" làm nhầm)
    now = _now_local(state)
    prev_soc_now = draft.get("soc_now")
    prev_soc_ts_raw = draft.get("_soc_now_ts")

    def _set_soc_now(val: float) -> None:
        if prev_soc_now is not None and abs(prev_soc_now - val) >= 20 and prev_soc_ts_raw:
            try:
                elapsed_min = abs((now - datetime.fromisoformat(prev_soc_ts_raw)).total_seconds()) / 60
                if elapsed_min <= 10:
                    draft["_soc_conflict"] = (prev_soc_now, val)
            except ValueError:
                pass
        draft["soc_now"] = val
        draft["_soc_now_ts"] = now.isoformat()

    explicit_now = re.search(
        r"(?:pin\s+(?:hiện\s+tại|đang\s+còn|đang|còn)|hiện\s+tại|đang\s+còn|còn|"
        r"từ(?=\s*\d{1,3}\s*%\s*(?:lên|tới|đến)\b))\s*(?:là|khoảng|tầm|ở\s*mức)?\s*(\d{1,3})\s*%",
        query,
        re.IGNORECASE,
    )
    explicit_target = re.search(
        r"(?:(?:sạc\s+)?lên|mục\s+tiêu|mong\s+muốn|đạt|cần\s+(?:sạc\s+)?(?:lên|đạt)?|tới)\s*(?:mức)?\s*(\d{1,3})\s*%",
        query,
        re.IGNORECASE,
    )
    matched_explicit = False
    if explicit_now:
        val_now = float(explicit_now.group(1))
        if 0 <= val_now <= 100:
            _set_soc_now(val_now)
            matched_explicit = True
    if explicit_target:
        val_target = float(explicit_target.group(1))
        if 0 <= val_target <= 100:
            draft["soc_target"] = val_target
            matched_explicit = True

    if not matched_explicit:
        pcts = [float(m.group(1)) for m in _PCT_RE.finditer(query) if 0 <= int(m.group(1)) <= 100]
        if len(pcts) >= 2:
            _set_soc_now(pcts[0])
            draft["soc_target"] = pcts[1]
        elif len(pcts) == 1:
            val = pcts[0]
            if any(k in low for k in ("còn", "hiện", "đang", "now", "h xe", "giờ xe")) and not any(
                k in low for k in ("lên", "tới", "đầy", "mục tiêu", "target")
            ):
                _set_soc_now(val)
            elif any(k in low for k in ("cần", "lên", "tới", "đầy", "mục tiêu", "target")):
                draft["soc_target"] = val
            elif "soc_now" not in draft:
                _set_soc_now(val)
            else:
                draft["soc_target"] = val

    # 2b. zone ("AC" vs "DC" — Hybrid ADR-010)
    if any(k in low for k in ("sạc nhanh", "trụ dc", "cổng dc", " dc")):
        draft["zone"] = "DC"
    elif any(k in low for k in ("sạc chậm", "sạc tiết kiệm", "trụ ac", "cổng ac", " ac", "qua đêm")):
        draft["zone"] = "AC"

    # 3. mode ("walk_in" vs "reservation")
    if any(k in low for k in ("đang ở bãi", "vừa về", "vừa tới", "vừa đỗ", "vừa cắm", "đến ngay", "ở bãi", "walk_in")):
        draft["mode"] = "walk_in"
        draft["arrival_time"] = None
    elif any(
        k in low
        for k in (
            "đặt trước",
            "đặt lịch hẹn",
            "hẹn đến",
            "đến bãi lúc",
            "tối nay",
            "cắm xe",
            "về cắm",
            "sẽ tới",
            "reservation",
        )
    ):
        draft.setdefault("mode", "reservation")

    # 4. arrival_time & deadline
    times = [
        (int(m.group(1)), int(m.group(2) or 0))
        for m in _TIME_RE.finditer(query)
        if 0 <= int(m.group(1)) <= 23 and 0 <= int(m.group(2) or 0) <= 59
    ]
    has_today = any(w in low for w in ("hôm nay", "sáng nay", "trưa nay", "chiều nay", "tối nay", "đêm nay")) or bool(
        re.search(r"\bnay\b", low)
    )
    has_tomorrow = (
        "ngày mai" in low
        or "sáng mai" in low
        or "chiều mai" in low
        or "tối mai" in low
        or bool(re.search(r"\bmai\b", low))
    )
    if len(times) >= 2 and draft.get("mode") == "reservation":
        (h1, m1), (h2, m2) = times[0], times[1]
        arr_iso = _resolve_time(now, h1, m1, force_next_day="ngày kia" in low)
        arr_dt = datetime.fromisoformat(arr_iso)
        draft["arrival_time"] = arr_iso
        draft["deadline"] = _resolve_time(arr_dt, h2, m2)
    elif len(times) == 1:
        h, m = times[0]
        candidate = datetime(now.year, now.month, now.day, h, m, 0, 0, tzinfo=now.tzinfo)
        if 0 <= now.hour < 4 and has_tomorrow and not has_today:
            draft["_deadline_ambiguous"] = True
        elif (
            now.hour >= 12
            and 1 <= h <= 12
            and not has_today
            and not has_tomorrow
            and not any(w in low for w in ("sáng", "chiều", "tối", "đêm"))
        ):
            draft["_deadline_ambiguous"] = True
        elif has_today and not has_tomorrow and candidate <= now:
            draft["_deadline_past"] = True
        else:
            next_day = (has_tomorrow and not has_today) or ("sáng" in low and not has_today and now.hour >= 12)
            resolved = _resolve_time(now, h, m, force_next_day=next_day)
            is_arrival_only = (
                draft.get("mode") == "reservation"
                and any(k in low for k in ("đến lúc", "đến bãi", "hẹn đến", "tới lúc", "ghé lúc"))
                and "lấy xe" not in low
                and "trước" not in low
            )
            if is_arrival_only:
                draft["arrival_time"] = resolved
            else:
                draft["deadline"] = resolved

    return draft


def _missing_fields(draft: dict) -> list[str]:
    missing = []
    if not draft.get("vehicle_model"):
        missing.append("mẫu xe")
    if draft.get("soc_now") is None:
        missing.append("% pin hiện tại")
    if draft.get("soc_target") is None:
        missing.append("% pin mong muốn")
    if not draft.get("mode"):
        missing.append("giờ đến theo lịch (đến ngay hoặc hẹn giờ)")
    elif draft.get("mode") == "reservation" and not draft.get("arrival_time"):
        missing.append("giờ dự kiến cắm sạc")
    if not draft.get("deadline"):
        missing.append("giờ cần lấy xe")
    return missing


def try_deterministic_tariff_decision(query: str) -> AgentDecision | None:
    """0-RPM fast-path grounded in the active tariff snapshot."""
    low = query.lower()
    if not any(
        k in low for k in ("giá điện", "biểu giá", "bao nhiêu tiền", "giờ rẻ", "thấp điểm", "cao điểm", "đơn giá")
    ):
        return None
    # Nếu cư dân đang đồng thời yêu cầu đặt lịch cụ thể (có % pin), để luồng đặt lịch xử lý.
    if _PCT_RE.search(query):
        return None

    tariff = catalog.load_tariff()
    period_labels = {"off_peak": "thấp điểm", "normal": "bình thường", "peak": "cao điểm"}

    def _fmt_price(vnd: float) -> str:
        return f"{int(round(vnd)):,}".replace(",", ".") + " VND/kWh"

    # Kiểm tra xem cư dân có hỏi 1 khung giờ cụ thể (vd "19h00", "10 tối", "10pm", "8h sáng") không
    times: list[tuple[int, int]] = []
    for m in _TIME_RE.finditer(query):
        h, mins = int(m.group(1)), int(m.group(2) or 0)
        if 0 <= h <= 23 and 0 <= mins <= 59:
            tail = low[m.end() : m.end() + 12]
            if h < 12 and any(k in tail for k in ("tối", "đêm", "chiều", "pm")):
                h += 12
            elif h == 12 and "đêm" in tail:
                h = 0
            times.append((h, mins))
    if not times:
        colloquial = re.search(
            r"\b(\d{1,2})\s*(?:giờ\s*)?(sáng|trưa|chiều|tối|đêm|am|pm)\b",
            low,
        )
        if colloquial:
            h = int(colloquial.group(1))
            meridiem = colloquial.group(2)
            if 0 <= h <= 23:
                if h < 12 and meridiem in ("chiều", "tối", "đêm", "pm"):
                    h += 12
                elif h == 12 and meridiem in ("đêm", "am"):
                    h = 0
                times.append((h, 0))
    from src.services.tariff_query import reference_day, tariff_info

    day = reference_day(tariff)
    explicit_date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", query)
    if explicit_date:
        try:
            day = date.fromisoformat(explicit_date.group())
        except ValueError:
            day = None
    elif day is not None:
        if "ngày mai" in low or "tomorrow" in low:
            day += timedelta(days=1)
        elif "chủ nhật" in low or "sunday" in low:
            day += timedelta(days=(7 - day.isoweekday()) % 7)
        else:
            weekday = re.search(r"thứ\s*([2-7])", low)
            if weekday:
                day += timedelta(days=(int(weekday.group(1)) - 1 - day.isoweekday()) % 7)
    note = f" Giá điện đầu vào lưới, chưa VAT, không phải giá dịch vụ cư dân. Nguồn: {tariff.source}."
    if len(times) == 1 and not (explicit_date and day is None):
        h, m = times[0]
        info = tariff_info(f"{h:02d}:{m:02d}", day.isoformat() if day else None)
        if "time_error" in info:
            answer = info["time_error"]
        else:
            label = period_labels.get(info["queried_period"], info["queried_period"])
            resolved = f" ngày {info['queried_date']} ({info['timezone']})" if "queried_date" in info else ""
            answer = (
                f"Lúc {h:02d}:{m:02d}{resolved} thuộc khung giờ {label} ({info['queried_window']}), "
                f"đơn giá là {_fmt_price(info['queried_price_vnd_per_kwh'])}.{note}"
            )
    elif explicit_date and day is None:
        answer = "Ngày tra cứu chưa hợp lệ; vui lòng cho biết ngày YYYY-MM-DD."
    else:
        info = tariff_info()
        groups: dict[tuple, list[int]] = {}
        for p in info["periods"]:
            key = (p["period"], p["start"], p["end"], p["price_vnd_per_kwh"])
            groups.setdefault(key, []).extend([p["weekday"]] if "weekday" in p else [])
        lines = []
        for (band, start, end, price), weekdays in groups.items():
            prefix = (
                "Thứ Hai–Thứ Bảy: "
                if weekdays == list(range(1, 7))
                else "Chủ nhật: "
                if weekdays == [7]
                else "Cả tuần: "
                if weekdays == list(range(1, 8))
                else ", ".join("CN" if d == 7 else f"T{d + 1}" for d in weekdays) + ": "
                if weekdays
                else ""
            )
            lines.append(f"• {prefix}{period_labels.get(band, band)} ({start}–{end}): {_fmt_price(price)}")
        answer = "Biểu giá điện tại trạm (chung cho AC và DC):\n" + "\n".join(lines) + note

    return AgentDecision(
        thought="Câu hỏi biểu giá điện → trả lời từ tariff snapshot (0 RPM).",
        action="final",
        enough_data=True,
        final_answer=answer,
        suggestions=["Đặt lịch đến ngay, sạc AC", "Đặt lịch đến ngay, sạc nhanh DC", "Hẹn 22:00, sạc AC"],
    )


async def mock_reason(state: AgentState) -> AgentDecision:
    """Bước reason giả lập — hỗ trợ đủ 6 tool sạc và hội thoại nhiều lượt."""
    trace = state.get("tool_trace") or []
    if trace:
        return AgentDecision(
            thought="Đã có kết quả tool ở lượt này, chuyển sang tổng hợp câu trả lời.",
            action="final",
            enough_data=True,
            final_answer="Đã tổng hợp kết quả từ hệ thống.",
        )

    query = state.get("query", "")
    low = query.lower()

    # 0. Biểu giá điện (0 RPM, active tariff snapshot)
    tariff_decision = try_deterministic_tariff_decision(query)
    if tariff_decision is not None:
        return tariff_decision

    # 0b. Không thể gộp/mix AC và DC trong cùng một phiên
    if ("ac" in low and "dc" in low) and any(
        k in low for k in ("mix", "kết hợp", "gộp", "vừa ac vừa dc", "cả ac và dc")
    ):
        return AgentDecision(
            thought="Cư dân hỏi gộp AC và DC trong cùng một phiên — hai trụ khác nhau về vật lý.",
            action="final",
            enough_data=True,
            final_answer=(
                "Mỗi lịch sạc chỉ gắn với một trụ duy nhất (AC hoặc DC) vì trụ AC (11 kW) và trụ DC (60 kW) "
                "nằm ở hai vị trí đỗ và đầu cắm khác nhau, không thể tự động chuyển đổi giữa phiên. "
                "Bạn muốn chọn sạc AC tiết kiệm hay sạc nhanh DC nhé?"
            ),
            suggestions=["Đặt lịch đến ngay, sạc AC", "Đặt lịch đến ngay, sạc nhanh DC"],
        )

    # 1. Hàng đợi (US2)
    if any(k in low for k in ("hàng đợi", "xếp thứ mấy", "chờ bao lâu", "queue")):
        return AgentDecision(
            thought="Cư dân hỏi vị trí hàng đợi → gọi get_queue_status.",
            action="tool",
            tool_name="get_queue_status",
            tool_args={},
            enough_data=True,
        )

    # 2. Giải thích lịch (US3) hoặc đổi giờ khi chưa có lịch
    if any(k in low for k in ("vì sao", "tại sao", "sao lịch", "bị lùi", "giải thích", "explain")):
        return AgentDecision(
            thought="Cư dân hỏi lý do xếp lịch → gọi explain_schedule.",
            action="tool",
            tool_name="explain_schedule",
            tool_args={},
            enough_data=True,
        )

    if (
        any(k in low for k in ("đổi giờ", "sửa lịch", "dời lịch"))
        and not state.get("draft_request")
        and not state.get("history")
    ):
        draft = _extract_draft(state)
        return AgentDecision(
            thought="Cư dân yêu cầu đổi giờ nhưng chưa có lịch sạc nào đang giữ hoặc bản nháp trước đó.",
            action="final",
            enough_data=True,
            draft_request=draft,
            final_answer="Hiện bạn chưa có lịch sạc nào để đổi. Bạn có muốn đặt lịch mới với giờ lấy xe này không? Nếu có, cho mình biết thêm % pin hiện tại, % mục tiêu, vùng sạc (AC/DC) và thời điểm đến bãi nhé.",
            suggestions=["Đặt lịch sạc mới", "Đặt lịch đến ngay, sạc nhanh DC", "Đặt lịch đến ngay, sạc AC"],
        )

    # 3. Tra thông số mẫu xe
    if any(k in low for k in ("tra thông số", "tra giúp", "tra xe", "thông số xe", "danh mục xe", "lookup")):
        vm = _VEHICLE_RE.search(query)
        model_code = vm.group(1).upper().replace(" ", "") if vm else ""
        return AgentDecision(
            thought="Tra danh mục xe bằng lookup_vehicle.",
            action="tool",
            tool_name="lookup_vehicle",
            tool_args={"vehicle_model": model_code},
            enough_data=True,
        )

    # 4. Yêu cầu vượt quyền điều khiển trạm (FR5), ngoài phạm vi hoặc xâm phạm riêng tư cư dân khác
    if any(
        k in low
        for k in (
            "tăng công suất",
            "hạ công suất",
            "ngắt cột",
            "mở cột",
            "thời tiết",
            "là của ai",
            "mấy giờ họ rút",
            "xe của ai",
            "căn 1203",
        )
    ):
        return AgentDecision(
            thought="Yêu cầu nằm ngoài phạm vi hỗ trợ hoặc vi phạm quyền riêng tư / điều khiển trạm (FR5).",
            action="final",
            enough_data=True,
            final_answer=(
                "Mình không thể thực hiện yêu cầu này vì nằm ngoài phạm vi trợ lý đặt lịch sạc "
                "hoặc liên quan đến điều khiển trực tiếp trạm sạc / thông tin riêng tư của cư dân khác."
            ),
        )

    draft = _extract_draft(state)

    # 4b. Kiểm tra mẫu xe ngoài danh mục, hạn đã qua hoặc giờ mơ hồ
    vehicles = catalog.load_vehicle_catalog()
    if draft.pop("_vehicle_ambiguous", False):
        return AgentDecision(
            thought="Có nhiều mẫu xe phù hợp, cần cư dân chọn.",
            action="final",
            draft_request=draft,
            final_answer="Mẫu xe còn mơ hồ. Bạn vui lòng chọn đúng mẫu xe trong danh mục nhé?",
        )
    try:
        if draft.get("vehicle_model"):
            draft["vehicle_model"] = catalog.get_vehicle(draft["vehicle_model"]).vehicle_model
    except catalog.UnknownVehicleError:
        bad_vm = draft.pop("vehicle_model")
        valid_list = ", ".join(sorted(vehicles))
        return AgentDecision(
            thought=f"Mẫu xe {bad_vm} không có trong danh mục.",
            action="final",
            enough_data=True,
            draft_request=draft,
            final_answer=(
                f"Mẫu xe {bad_vm} không có trong danh mục hỗ trợ (mẫu hợp lệ: {valid_list}). "
                "Bạn vui lòng cho mình xin lại mẫu xe hợp lệ nhé?"
            ),
        )

    if draft.pop("_deadline_past", False):
        return AgentDecision(
            thought="Hạn lấy xe đã qua so với thời điểm hiện tại.",
            action="final",
            enough_data=True,
            draft_request=draft,
            final_answer="Giờ lấy xe bạn chọn đã qua so với thời điểm hiện tại (không hợp lệ). Bạn cho mình xin lại giờ lấy xe nhé?",
        )

    if draft.pop("_deadline_ambiguous", False):
        return AgentDecision(
            thought="Giờ lấy xe mơ hồ (sáng hay tối / hôm nay hay ngày mai).",
            action="final",
            enough_data=True,
            draft_request=draft,
            final_answer="Giờ lấy xe bạn nêu còn mơ hồ (sáng hay tối / hôm nay hay ngày mai). Bạn xác nhận rõ thời điểm lấy xe giúp mình nhé?",
            suggestions=["07:00 sáng mai", "20:00 tối nay", "06:30 sáng mai"],
        )

    conflict = draft.pop("_soc_conflict", None)
    if conflict:
        old_soc, new_soc = conflict
        return AgentDecision(
            thought=f"% pin hiện tại thay đổi bất thường trong vài phút ({old_soc:g}% -> {new_soc:g}%).",
            action="final",
            enough_data=True,
            draft_request=draft,
            final_answer=(
                f"Vừa nãy bạn báo pin đang {old_soc:g}%, giờ lại báo {new_soc:g}%. "
                f"Bạn xác nhận giúp mình là muốn cập nhật pin hiện tại thành {new_soc:g}% và cần sạc lên bao nhiêu % nhé?"
            ),
            suggestions=[
                f"Pin hiện tại {new_soc:g}%, cần lên 80%",
                f"Pin hiện tại {new_soc:g}%, sạc nhanh DC lên 80%",
                f"Giữ pin hiện tại {old_soc:g}%",
            ],
        )

    # 5. Tính điện năng riêng (FR3)
    if any(k in low for k in ("tính kwh", "bao nhiêu kwh", "ước tính điện", "điện năng")) and (
        draft.get("vehicle_model") and draft.get("soc_now") is not None and draft.get("soc_target") is not None
    ):
        return AgentDecision(
            thought="Tính kWh bằng tool estimate_charging_energy.",
            action="tool",
            tool_name="estimate_charging_energy",
            tool_args={
                "vehicle_model": draft["vehicle_model"],
                "soc_now": draft["soc_now"],
                "soc_target": draft["soc_target"],
            },
            enough_data=True,
            draft_request=draft,
        )

    missing = _missing_fields(draft)
    request_args = {key: value for key, value in draft.items() if key in ChargeRequest.model_fields}

    # 6. Chốt lịch (RISKY → HITL màn S3)
    if any(k in low for k in ("chốt", "xác nhận", "đặt lịch này", "confirm", "book")) and not missing:
        return AgentDecision(
            thought="Cư dân yêu cầu chốt lịch → gọi confirm_booking (chờ xác nhận HITL ở màn S3).",
            action="tool",
            tool_name="confirm_booking",
            tool_args={"request": request_args},
            enough_data=True,
            draft_request=draft,
        )

    # 7. Đủ 6 trường → kiểm tra hợp lệ cơ bản rồi gọi propose_charging_plan
    if not missing:
        if draft["soc_target"] <= draft["soc_now"]:
            return AgentDecision(
                thought="soc_target <= soc_now không hợp lệ.",
                action="final",
                enough_data=True,
                draft_request=draft,
                final_answer=(
                    f"Mức pin mong muốn ({draft['soc_target']:g}%) phải lớn hơn mức pin hiện tại "
                    f"({draft['soc_now']:g}%). Bạn vui lòng cho mình xin lại mức pin nhé?"
                ),
            )
        return AgentDecision(
            thought="Đã đủ 6 trường yêu cầu sạc → gọi propose_charging_plan.",
            action="tool",
            tool_name="propose_charging_plan",
            tool_args={"request": request_args},
            enough_data=True,
            draft_request=draft,
        )

    # 8. Còn thiếu trường → hỏi lại cư dân (FR2) + gợi ý 1 chạm (ưu tiên AC/DC theo quỹ thời gian deadline - now)
    ask = ", ".join(missing)
    prefer_dc = False
    if draft.get("deadline"):
        try:
            dl_dt = datetime.fromisoformat(str(draft["deadline"]))
            prefer_dc = (dl_dt - _now_local(state)).total_seconds() <= 2.5 * 3600
        except ValueError:
            prefer_dc = False

    quick: list[str] = []
    if draft.get("soc_now") is None:
        # Option B: KHÔNG ép/đoán % pin hiện tại trong gợi ý 1 chạm.
        # Chỉ gợi ý các trường rời rạc (mode/zone/deadline) còn thiếu; nếu chỉ thiếu soc_now thì để trống để cư dân tự nhập/nói.
        if not draft.get("mode") or not draft.get("zone"):
            quick = (
                ["Đặt lịch đến ngay, sạc nhanh DC", "Đặt lịch đến ngay, sạc AC", "Hẹn 22:00, sạc AC"]
                if prefer_dc
                else ["Đặt lịch đến ngay, sạc AC", "Đặt lịch đến ngay, sạc nhanh DC", "Hẹn 22:00, sạc AC"]
            )
        elif not draft.get("deadline"):
            quick = ["Lấy 07:00 mai", "Lấy 06:30 mai", "Lấy 18:00 nay"]
        else:
            quick = []
    elif not draft.get("mode"):
        quick = (
            ["Đặt lịch đến ngay, sạc nhanh DC", "Đặt lịch đến ngay, sạc AC", "Hẹn 22:00, sạc AC"]
            if prefer_dc
            else ["Đặt lịch đến ngay, sạc AC", "Đặt lịch đến ngay, sạc nhanh DC", "Hẹn 22:00, sạc AC"]
        )
    elif draft.get("soc_target") is None:
        quick = ["Mục tiêu 80%", "Sạc đầy 100%", "Mục tiêu 90%"]
    elif not draft.get("deadline"):
        quick = ["Lấy 07:00 mai", "Lấy 06:30 mai", "Lấy 18:00 nay"]
    return AgentDecision(
        thought=f"Thiếu thông tin: {ask} → hỏi lại cư dân.",
        action="final",
        enough_data=True,
        draft_request=draft,
        final_answer=f"Để xếp lịch sạc chuẩn xác, bạn cho mình biết thêm: {ask} nhé?",
        suggestions=quick,
    )


async def mock_generate(state: AgentState, partial: bool = False) -> FinalAnswer:
    """Bước finalize giả lập — chỉ chép số liệu có trong tool_trace."""
    trace = state.get("tool_trace") or []
    used_tools = [t["tool"] for t in trace]

    if not trace:
        decision = state.get("last_decision") or {}
        draft_ans = decision.get("final_answer") or "Mình có thể giúp gì cho lịch sạc của bạn?"
        return FinalAnswer(
            answer=draft_ans,
            confidence=0.95,
            used_tools=[],
            suggestions=list(decision.get("suggestions") or []),
        )

    last = trace[-1]
    tool_name = last["tool"]
    raw_output = str(last["output"])

    if raw_output == "BLOCKED_BY_HUMAN":
        return FinalAnswer(
            answer="Đã huỷ thao tác chốt lịch theo lựa chọn của bạn. Bạn muốn điều chỉnh giờ lấy xe hay mức pin mục tiêu không?",
            confidence=1.0,
            used_tools=used_tools,
        )
    if raw_output.startswith("TOOL_ERROR"):
        return FinalAnswer(
            answer=f"Hiện chưa thực hiện được thao tác ({raw_output}). Bạn vui lòng kiểm tra lại hoặc thử lại sau nhé.",
            confidence=0.8,
            used_tools=used_tools,
        )

    try:
        data = json.loads(raw_output)
    except ValueError:
        return FinalAnswer(answer=raw_output, confidence=0.9, used_tools=used_tools)

    if tool_name == "propose_charging_plan" and isinstance(data, dict):
        energy = data.get("energy") or {}
        bat_kwh = round(float(energy.get("battery_energy_kwh") or 0), 1)
        grid_kwh = round(float(energy.get("grid_energy_kwh") or 0), 1)
        if data.get("feasible"):
            conditional = (
                " Lưu ý: kết quả còn phụ thuộc phê duyệt đang chờ, có thể đổi khi được duyệt."
                if data.get("certainty") == "conditional"
                else ""
            )
            return FinalAnswer(
                answer=(
                    f"Phương án đề xuất (ước tính): sạc tại đầu nối {data.get('connector_id')}, "
                    f"từ {_fmt_dt(data.get('planned_start'))} đến {_fmt_dt(data.get('planned_end'))}, "
                    f"nạp {bat_kwh} kWh vào pin ({grid_kwh} kWh từ lưới), "
                    f"chi phí điện đầu vào ước tính (chưa VAT) {_fmt_vnd(data.get('estimated_cost_vnd'))} "
                    f"(dư {_fmt_num(data.get('slack_minutes'))} phút trước hạn).{conditional} "
                    "Bạn nhắn 'chốt' để xác nhận đặt lịch nhé."
                ),
                confidence=0.95,
                used_tools=used_tools,
                suggestions=["Chốt lịch này", "Đổi sang sạc nhanh DC", "Đổi giờ lấy xe 06:30"],
            )
        alts = "; ".join(a.get("description", "") for a in data.get("alternatives") or [])
        return FinalAnswer(
            answer=(f"Yêu cầu nạp {bat_kwh} kWh không kịp hạn lấy xe. Phương án thay thế: {alts}."),
            confidence=0.95,
            used_tools=used_tools,
        )

    if tool_name == "confirm_booking" and isinstance(data, dict):
        energy = data.get("energy") or {}
        bat_kwh = round(float(energy.get("battery_energy_kwh") or 0), 1)
        grid_kwh = round(float(energy.get("grid_energy_kwh") or 0), 1)
        return FinalAnswer(
            answer=(
                f"Đã chốt lịch sạc {data.get('booking_id')} ({data.get('status')}) tại đầu nối {data.get('connector_id')}, "
                f"khung giờ {_fmt_dt(data.get('planned_start'))} – {_fmt_dt(data.get('planned_end'))}, "
                f"điện năng {bat_kwh} kWh (lưới {grid_kwh} kWh), "
                f"chi phí điện đầu vào ước tính (chưa VAT) {_fmt_vnd(data.get('estimated_cost_vnd'))}."
            ),
            confidence=0.98,
            used_tools=used_tools,
        )

    if tool_name == "estimate_charging_energy" and isinstance(data, dict):
        return FinalAnswer(
            answer=(
                f"Xe {data.get('vehicle_model')} sạc từ {data.get('soc_now')}% lên {data.get('soc_target')}% "
                f"cần nạp {data.get('battery_energy_kwh')} kWh vào pin "
                f"({data.get('grid_energy_kwh')} kWh từ lưới, hiệu suất {data.get('efficiency')})."
            ),
            confidence=0.98,
            used_tools=used_tools,
        )

    if tool_name == "lookup_vehicle" and isinstance(data, dict):
        if "error" in data:
            valid = ", ".join(data.get("valid_models") or [])
            return FinalAnswer(
                answer=f"Không tìm thấy mẫu xe {data.get('vehicle_model')}. Các mẫu hợp lệ: {valid}.",
                confidence=0.95,
                used_tools=used_tools,
            )
        return FinalAnswer(
            answer=(
                f"Mẫu xe {data.get('vehicle_model')} ({data.get('display_name')}): "
                f"pin khả dụng {data.get('usable_capacity_kwh')} kWh, sạc AC tối đa {data.get('max_ac_power_kw')} kW."
            ),
            confidence=0.98,
            used_tools=used_tools,
        )

    if tool_name == "get_queue_status" and isinstance(data, dict):
        pos = data.get("position")
        qlen = data.get("queue_length", 0)
        if pos is None:
            return FinalAnswer(
                answer=f"Bạn hiện không ở trong hàng đợi (tổng hàng đợi hiện tại: {qlen} xe).",
                confidence=0.95,
                used_tools=used_tools,
            )
        return FinalAnswer(
            answer=f"Bạn đang ở vị trí thứ {pos}/{qlen} trong hàng đợi (chờ dự kiến {data.get('estimated_wait_minutes')} phút).",
            confidence=0.95,
            used_tools=used_tools,
        )

    if tool_name == "explain_schedule" and isinstance(data, dict):
        return FinalAnswer(
            answer=" ".join(data.get("reasons", [])),
            confidence=0.95,
            used_tools=used_tools,
        )

    return FinalAnswer(answer=raw_output, confidence=0.9, used_tools=used_tools)
