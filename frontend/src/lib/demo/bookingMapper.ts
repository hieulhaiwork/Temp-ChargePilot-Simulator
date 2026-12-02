import type { components } from "@/lib/api/schema";
import type { DemoVehicleSpecDto, VehicleModelCode } from "@/lib/demo/contract";
import { getStationHourMinute } from "@/lib/demo/replayAdapter";

type Booking = components["schemas"]["Booking"];

const SUPPORTED_DEMO_MODELS = new Set<VehicleModelCode>(["VF3", "VF8_NEW_2026", "VF9_123"]);

export type BookingMappingResult =
  | { ok: true; heroSpec: DemoVehicleSpecDto }
  | { ok: false; error: string };

/**
 * Ánh xạ một đơn đặt lịch thật đã xác nhận sang bản sao (clone) chạy trong mô phỏng S9 (cửa sổ 24h bắt đầu 12:00).
 * Không bao giờ tự cắt xén (clamp) giờ lấy xe hoặc đổi SOC/vùng để làm đẹp kết quả.
 */
export function mapBookingToDemoHeroSpec(
  booking: Booking,
  residentUserId: string,
  displayName: string,
  timezone = "Asia/Ho_Chi_Minh",
): BookingMappingResult {
  if (booking.resident_id !== residentUserId) {
    return { ok: false, error: "Lịch đặt này không thuộc tài khoản cư dân đang đăng nhập." };
  }
  if (booking.status === "cancelled" || booking.status === "completed") {
    return {
      ok: false,
      error: `Lịch ${booking.booking_id} đang ở trạng thái ${booking.status} — chỉ đồng bộ được lịch đang hiệu lực.`,
    };
  }
  const model = booking.request.vehicle_model as VehicleModelCode;
  if (!SUPPORTED_DEMO_MODELS.has(model)) {
    return {
      ok: false,
      error: `Mẫu xe ${booking.request.vehicle_model} không thuộc danh mục hỗ trợ trên cảnh 3D (VF3, VF8_NEW_2026, VF9_123).`,
    };
  }
  const zone = booking.request.zone === "DC" ? "DC" : booking.request.zone === "AC" ? "AC" : null;
  if (!zone) {
    return { ok: false, error: `Vùng sạc không hợp lệ: ${String(booking.request.zone)}.` };
  }

  const socNow = Number(booking.request.soc_now);
  const socTarget = Number(booking.request.soc_target);
  if (!Number.isFinite(socNow) || !Number.isFinite(socTarget) || socNow < 0 || socTarget > 100 || socTarget <= socNow) {
    return { ok: false, error: "Thông số % pin hiện tại / mục tiêu không hợp lệ." };
  }

  const arrivalIso = booking.request.arrival_time ?? booking.created_at;
  const arrivalMs = Date.parse(arrivalIso);
  const deadlineMs = Date.parse(booking.request.deadline);
  if (!Number.isFinite(arrivalMs) || !Number.isFinite(deadlineMs) || deadlineMs <= arrivalMs) {
    return { ok: false, error: "Thời gian đến hoặc hạn lấy xe không hợp lệ." };
  }

  const mode = booking.request.mode;
  const consent = booking.consent;
  const delay = consent?.max_start_delay_minutes ?? 0;
  if ((mode !== "walk_in" && mode !== "reservation") || !Number.isInteger(delay) || delay < 0 || delay > 1440) {
    return { ok: false, error: "Chế độ đặt lịch hoặc phạm vi đồng ý nằm ngoài hợp đồng replay S9." };
  }
  if (arrivalMs % 60_000 !== 0 || deadlineMs % 60_000 !== 0) {
    return { ok: false, error: "Giờ đến và hạn cần nằm đúng mốc phút để đưa sang replay S9." };
  }

  const durationMinutes = (deadlineMs - arrivalMs) / 60_000;
  if (durationMinutes <= 0 || durationMinutes > 1440) {
    return {
      ok: false,
      error: `Thời lượng đỗ (${durationMinutes} phút) vượt quá cửa sổ mô phỏng 24h.`,
    };
  }

  const arrivalHm = getStationHourMinute(arrivalIso, timezone);
  if (!arrivalHm) {
    return { ok: false, error: "Không đọc được giờ đến theo múi giờ trạm." };
  }
  const arrivalMinuteFrom1200 = ((arrivalHm.hour * 60 + arrivalHm.minute) - 720 + 1440) % 1440;
  const deadlineMinute = arrivalMinuteFrom1200 + durationMinutes;
  if (deadlineMinute > 1440) {
    return {
      ok: false,
      error:
        "Lịch đặt vượt quá mốc 12:00 trưa hôm sau của cửa sổ S9 (24h từ 12:00). Hệ thống không tự cắt xén giờ lấy xe — vui lòng chọn lịch có hạn trước 12:00 trưa mai.",
    };
  }

  return {
    ok: true,
    heroSpec: {
      display_name: displayName.trim() || "Xe cư dân",
      vehicle_model: model,
      zone,
      mode,
      soc_now: socNow,
      soc_target: socTarget,
      arrival_minute: arrivalMinuteFrom1200,
      deadline_minute: deadlineMinute,
      source_booking_id: booking.booking_id,
      consent_max_delay_minutes: delay,
      allow_power_reduction: booking.consent?.allow_power_reduction ?? true,
      emergency_curtailment: booking.consent?.emergency_curtailment ?? true,
    },
  };
}
