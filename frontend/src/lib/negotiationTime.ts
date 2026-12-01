/**
 * Chuẩn hoá và kiểm tra hợp lệ hạn lấy xe cho biểu mẫu cấu trúc AI-1 (Gate C / C03).
 *
 * Đồng nhất quy tắc với backend `src/services/copilot/negotiation_nl.py`:
 * - Kiểm tra chặt lịch dương (từ chối ngày không tồn tại như `2026-02-30`, không cho JS `Date` tự tràn sang tháng 3).
 * - Giờ `HH:MM` bằng đúng hạn hiện tại giữ nguyên cùng ngày (`relation: "equal"`), KHÔNG cộng +24h.
 * - Chỉ tự qua nửa đêm (+1 ngày) khi thực sự là kịch bản qua đêm (hạn hiện tại >= 18:00, giờ nhập < 06:00, chênh <= 12h).
 * - Giờ sớm hơn mơ hồ (vd `06:55` so với `07:00`) bị từ chối và yêu cầu nhập đầy đủ ngày giờ ISO.
 * - Cắt phần giây xuống phút tròn (floor, không bao giờ làm tròn lên vượt hạn cư dân nêu).
 */

const STATION_OFFSET = "+07:00";
const STATION_OFFSET_MS = 7 * 60 * 60 * 1000;
const TWELVE_HOURS_MS = 12 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

const HHMM_RE = /^(\d{1,2}):(\d{2})$/;
const STRICT_ISO_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})$/;

export type ResolvedDeadline =
  | { ok: true; iso: string; relation: "equal" | "later" }
  | { ok: false; error: string };

function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

function daysInMonth(year: number, month: number): number {
  if (month === 2) return isLeapYear(year) ? 29 : 28;
  if ([4, 6, 9, 11].includes(month)) return 30;
  return 31;
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatStationIso(utcMs: number): string {
  const local = new Date(utcMs + STATION_OFFSET_MS);
  const y = local.getUTCFullYear();
  const m = pad2(local.getUTCMonth() + 1);
  const d = pad2(local.getUTCDate());
  const hh = pad2(local.getUTCHours());
  const mm = pad2(local.getUTCMinutes());
  return `${y}-${m}-${d}T${hh}:${mm}:00${STATION_OFFSET}`;
}

function floorMinuteMs(ms: number): number {
  return Math.floor(ms / 60_000) * 60_000;
}

export function resolveStructuredDeadline(raw: string, referenceDeadlineIso: string): ResolvedDeadline {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { ok: false, error: "Chưa nhập hạn lấy xe." };
  }

  const refParsedMs = new Date(referenceDeadlineIso).getTime();
  if (Number.isNaN(refParsedMs)) {
    return { ok: false, error: "Không xác định được hạn hiện tại của lịch sạc." };
  }
  const refMs = floorMinuteMs(refParsedMs);

  // 1. Clock format HH:MM (station GMT+7 local time)
  const hhmm = HHMM_RE.exec(trimmed);
  if (hhmm) {
    const hour = Number(hhmm[1]);
    const minute = Number(hhmm[2]);
    if (hour > 23 || minute > 59) {
      return { ok: false, error: "Giờ lấy xe không hợp lệ (giờ phải từ 00–23, phút 00–59)." };
    }
    const refLocal = new Date(refMs + STATION_OFFSET_MS);
    const y = refLocal.getUTCFullYear();
    const m = pad2(refLocal.getUTCMonth() + 1);
    const d = pad2(refLocal.getUTCDate());
    const refHour = refLocal.getUTCHours();

    const sameDayIso = `${y}-${m}-${d}T${pad2(hour)}:${pad2(minute)}:00${STATION_OFFSET}`;
    const sameDayMs = new Date(sameDayIso).getTime();

    if (sameDayMs === refMs) {
      return { ok: true, iso: sameDayIso, relation: "equal" };
    }
    if (sameDayMs > refMs) {
      return { ok: true, iso: sameDayIso, relation: "later" };
    }

    // Genuine cross-midnight ONLY (late-evening deadline >= 18:00 to early-morning clock < 06:00 within 12h).
    const nextDayMs = sameDayMs + DAY_MS;
    if (refHour >= 18 && hour < 6 && nextDayMs - refMs <= TWELVE_HOURS_MS) {
      return { ok: true, iso: formatStationIso(nextDayMs), relation: "later" };
    }

    return {
      ok: false,
      error: `Giờ ${pad2(hour)}:${pad2(minute)} sớm hơn hạn hiện tại (${pad2(refHour)}:${pad2(refLocal.getUTCMinutes())}). Nếu muốn gia hạn sang ngày hôm sau, vui lòng nhập đầy đủ ngày giờ ISO (vd YYYY-MM-DDTHH:MM:00+07:00).`,
    };
  }

  // 2. Strict ISO-8601 with explicit timezone & real calendar check (no JS Date overflow!).
  const isoMatch = STRICT_ISO_RE.exec(trimmed);
  if (!isoMatch) {
    return {
      ok: false,
      error: "Hạn lấy xe cần có dạng HH:MM (vd 07:30) hoặc ISO có múi giờ (vd 2026-12-01T07:30:00+07:00).",
    };
  }
  const year = Number(isoMatch[1]);
  const month = Number(isoMatch[2]);
  const day = Number(isoMatch[3]);
  const hour = Number(isoMatch[4]);
  const minute = Number(isoMatch[5]);
  const second = isoMatch[6] !== undefined ? Number(isoMatch[6]) : 0;
  const tzPart = isoMatch[7];

  if (month < 1 || month > 12 || day < 1 || day > daysInMonth(year, month)) {
    return { ok: false, error: `Ngày ${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]} không tồn tại theo lịch dương.` };
  }
  if (hour > 23 || minute > 59 || second > 59) {
    return { ok: false, error: "Giờ/phút/giây trong mốc ISO không hợp lệ." };
  }
  if (tzPart !== "Z") {
    const tzH = Number(tzPart.slice(1, 3));
    const tzM = Number(tzPart.slice(4, 6));
    if (tzH > 23 || tzM > 59) {
      return { ok: false, error: "Múi giờ trong mốc ISO không hợp lệ." };
    }
  }

  const parsedMs = new Date(trimmed).getTime();
  if (Number.isNaN(parsedMs)) {
    return { ok: false, error: "Không thể đọc mốc thời gian ISO." };
  }
  const flooredMs = floorMinuteMs(parsedMs);
  if (flooredMs < refMs) {
    return {
      ok: false,
      error: "Hạn lấy xe đề xuất không thể sớm hơn hạn hiện tại của lịch sạc.",
    };
  }
  return {
    ok: true,
    iso: formatStationIso(flooredMs),
    relation: flooredMs === refMs ? "equal" : "later",
  };
}
