import type {
  DemoEventRecord,
  DemoVehicleState,
  DemoWorldSnapshot,
  ThoughtBubble,
} from "@/lib/interactive/contract";
import { policyNameOf } from "@/lib/policies";
import type { components } from "@/lib/api/schema";

const bookingSourceLabels: Record<components["schemas"]["BookingSource"], string> = {
  resident_app: "Đặt trước (App)",
  scenario_reservation: "Đặt trước (kịch bản)",
  kiosk_walk_in: "Khách walk-in (Kiosk)",
  scenario_walk_in: "Khách walk-in (kịch bản)",
  legacy: "Lịch sạc cũ",
};

export function bookingSourceLabel(source?: components["schemas"]["BookingSource"]): string {
  return bookingSourceLabels[source ?? "legacy"];
}

export interface StationToast {
  readonly id: string;
  readonly tone: "info" | "warn" | "fault" | "success";
  readonly title: string;
  readonly detail: string;
}

export function formatStationClock(iso: string | null, timezone = "Asia/Ho_Chi_Minh"): string {
  if (iso === null) return "--:--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return new Intl.DateTimeFormat("vi-VN", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(d);
}

export function formatStationDateTime(iso: string | null, timezone = "Asia/Ho_Chi_Minh"): string {
  if (iso === null) return "chưa có dữ liệu";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return new Intl.DateTimeFormat("vi-VN", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    day: "2-digit",
    month: "2-digit",
    hour12: false,
  }).format(d);
}

export function getStationHourMinute(iso: string, timezone = "Asia/Ho_Chi_Minh"): { hour: number; minute: number } | null {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const hour = Number(parts.find((p) => p.type === "hour")?.value ?? NaN);
  const minute = Number(parts.find((p) => p.type === "minute")?.value ?? NaN);
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return null;
  return { hour: hour % 24, minute };
}

export function isStationNightHour(iso: string, timezone = "Asia/Ho_Chi_Minh"): boolean {
  const hm = getStationHourMinute(iso, timezone);
  if (!hm) return false;
  const h = hm.hour + hm.minute / 60;
  return h >= 18.5 || h < 5.75;
}

export function formatTariffBand(band?: string): { label: string; tone: "offpeak" | "normal" | "peak" } {
  if (band === "off_peak") return { label: "Thấp điểm", tone: "offpeak" };
  if (band === "peak") return { label: "Cao điểm", tone: "peak" };
  return { label: "Bình thường", tone: "normal" };
}

function vehicleFactBubble(
  vehicle: DemoVehicleState,
  prevVehicle: DemoVehicleState | undefined,
  faultBayIds: Set<string>,
): ThoughtBubble {
  if (vehicle.connectorId && faultBayIds.has(vehicle.connectorId)) {
    return { icon: "🚨", label: "Cổng lỗi · 0 kW" };
  }
  if (vehicle.physicalState === "plugged_finished") {
    return { icon: "✅", label: "Hoàn thành sạc · Giữ cổng" };
  }
  if (vehicle.physicalState === "plugged_throttled") {
    return { icon: "⚡", label: `Giảm tải ${vehicle.powerKw.toFixed(1)} kW` };
  }
  if (vehicle.physicalState === "plugged_paused") {
    return { icon: "⏸", label: "Tạm dừng · 0 kW" };
  }
  if (vehicle.physicalState === "plugged_charging") {
    return { icon: "⚡", label: `${vehicle.powerKw.toFixed(1)} kW` };
  }
  if (!prevVehicle) {
    return { icon: "⏳", label: "Mới đến bãi" };
  }
  if (vehicle.atRisk) {
    return { icon: "⚠️", label: "Chờ · Sát hạn" };
  }
  return { icon: "⏳", label: "Xếp hàng chờ" };
}

export function enrichFrameWithFacts(
  prev: DemoWorldSnapshot | null,
  curr: DemoWorldSnapshot,
): DemoWorldSnapshot {
  const prevById = new Map((prev?.vehicles ?? []).map((v) => [v.bookingId, v]));
  const faultBayIds = new Set(curr.bays.filter((b) => b.status === "fault").map((b) => b.connectorId));
  return {
    ...curr,
    vehicles: curr.vehicles.map((vehicle) => ({
      ...vehicle,
      thoughtBubble: vehicleFactBubble(vehicle, prevById.get(vehicle.bookingId), faultBayIds),
    })),
  };
}

export function describeStationSituation(snap: DemoWorldSnapshot): string {
  if (snap.publicView) {
    return `${snap.bays.filter(b => b.occupiedBookingId).length}/${snap.bays.length} cổng có xe · ${snap.queueBookingIds.length} xe chờ · ${snap.bays.filter(b => b.status === "fault").length} cổng lỗi`;
  }
  const charging = snap.bays.filter((b) => b.status === "charging").length;
  const throttled = snap.bays.filter((b) => b.status === "throttled").length;
  const paused = snap.bays.filter((b) => b.status === "paused").length;
  const finished = snap.bays.filter((b) => b.status === "finished").length;
  const fault = snap.bays.filter((b) => b.status === "fault").length;
  const qCount = snap.queueBookingIds.length;
  const band = snap.tariffBand ? ` (${formatTariffBand(snap.tariffBand).label})` : "";

  const parts: string[] = [];
  if (fault > 0) parts.push(`${fault} cổng lỗi`);
  if (charging > 0 || throttled > 0) parts.push(`${charging} sạc thường, ${throttled} giảm tải`);
  if (paused > 0) parts.push(`${paused} tạm dừng 0 kW`);
  if (finished > 0) parts.push(`${finished} đầy chưa rút`);
  if (qCount > 0) parts.push(`${qCount} xe xếp hàng`);
  if (parts.length === 0) {
    parts.push(`Trạm rảnh lúc ${formatStationClock(snap.stationNowIso, snap.timezone)}${band}`);
  }
  return parts.join(" · ");
}

export function eventToToast(ev: DemoEventRecord, policyId: string, timezone = "Asia/Ho_Chi_Minh"): StationToast | null {
  const at = formatStationClock(ev.occurredAtIso, timezone);
  switch (ev.type) {
    case "power_limit_changed":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "warn",
        title: `⚡ Trần nguồn lưới đổi thành ${ev.newPowerLimitKw ?? "?"} kW`,
        detail: `${policyNameOf(policyId)} ghi nhận lúc ${at}.`,
      };
    case "connector_fault":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "fault",
        title: `🚨 Đầu nối ${ev.connectorId ?? ""} báo lỗi`,
        detail: `${policyNameOf(policyId)} lập lịch lại cho các cổng còn hoạt động (${at}).`,
      };
    case "connector_restored":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "success",
        title: `✅ Đầu nối ${ev.connectorId ?? ""} đã khôi phục`,
        detail: `Cổng sẵn sàng tiếp nhận xe lúc ${at}.`,
      };
    case "hard_limit_violated":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "fault",
        title: "🛡️ Physical Guard: vi phạm trần cứng sau khi áp",
        detail: ev.detail || `Hệ thống kích hoạt cắt giảm khẩn cấp lúc ${at}.`,
      };
    case "charge_completed":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "success",
        title: `🔋 ${ev.bookingId ?? "Xe"} đạt pin mục tiêu`,
        detail: `Tại ${ev.connectorId ?? "cổng"} (${policyNameOf(policyId)}, ${at}) — giữ cổng tới khi rời.`,
      };
    default:
      return null;
  }
}
