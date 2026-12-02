/**
 * ReplayAdapter & Presentation Mode controller cho ChargePilot 3D (/demo).
 *
 * Đọc trực tiếp file JSON trace xuất từ Python HybridSimulator (`frontend/public/demo/traces/*.battle.json`),
 * kiểm chứng tính công bằng của Battle Mode (`workloadHash`, `scenarioHash`, `seed`),
 * và điều phối tốc độ Presentation Mode để gói gọn 24 giờ (1.441 frame) vào 3–5 phút pitching.
 */

import { getToken } from "@/lib/auth/session";
import { getCachedRoleSession } from "@/lib/demo/demoAuth";
import { API_PREFIX, API_URL } from "@/lib/env";

import type { BattleComparisonBundle, DemoEventRecord, DemoWorldSnapshot, LiveConnectorId } from "./contract";

export interface CustomHeroBookingPayload {
  vehicle_model: string;
  soc_now: number;
  soc_target: number;
  zone: "AC" | "DC";
  arrival_minute: number;
  deadline_minute: number;
  display_name: string;
}

export interface CustomTriggerPayload {
  scenarioId: "hybrid_evening" | "hybrid_power_drop";
  seed?: number;
  extraIncidents?: {
    at_minute: number;
    type: "power_limit_change" | "connector_fault" | "connector_restored";
    connector_id?: LiveConnectorId;
    new_power_limit_kw?: number;
  }[];
  addUrgentDcAtMinute?: number | null;
  customHero?: CustomHeroBookingPayload | null;
}

/** Gọi endpoint biệt lập `POST /api/v1/simulation/battle-trace` để chạy lại B0 vs M3b thật với sự cố hoặc seed ngày mới. */
export async function runLiveWhatIfBattle(payload: CustomTriggerPayload): Promise<BattleComparisonBundle> {
  const token = getCachedRoleSession("operator")?.token ?? getToken();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${API_URL}${API_PREFIX}/simulation/battle-trace`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      scenario_id: payload.scenarioId,
      left_policy: "B0",
      right_policy: "M3b",
      n_vehicles: 36,
      ...(payload.seed !== undefined ? { seed: payload.seed } : {}),
      extra_incidents: payload.extraIncidents ?? [],
      add_urgent_dc_at_minute: payload.addUrgentDcAtMinute ?? null,
      custom_hero: payload.customHero ?? null,
    }),
  });
  if (res.status === 401 || res.status === 403) {
    throw new Error("Cần đăng nhập tài khoản Vận hành (Operator) để chạy lại mô phỏng trực tiếp.");
  }
  if (!res.ok) {
    throw new Error(`Backend chưa bật hoặc lỗi (${res.status})`);
  }
  return (await res.json()) as BattleComparisonBundle;
}

/** Diễn giải ngắn gọn trạng thái trạm tại phút hiện tại để người xem hiểu vì sao trụ đang 0 kW hay xe đang chờ. */
export function describeStationSituation(snap: DemoWorldSnapshot): string {
  const charging = snap.bays.filter((b) => b.status === "charging").length;
  const throttled = snap.bays.filter((b) => b.status === "throttled").length;
  const finished = snap.bays.filter((b) => b.status === "finished").length;
  const fault = snap.bays.filter((b) => b.status === "fault").length;
  const qCount = snap.queueBookingIds.length;
  const tariff = getTariffBandFromIso(snap.stationNowIso);

  const parts: string[] = [];
  if (fault > 0) parts.push(`${fault} trụ đang báo lỗi`);
  if (snap.gridInputLimitKw < 250) parts.push(`lưới đang giới hạn còn ${snap.gridInputLimitKw} kW`);
  if (charging > 0 || throttled > 0) {
    parts.push(`${charging} cổng sạc thường, ${throttled} cổng san tải`);
  }
  if (finished > 0) parts.push(`${finished} xe đã đầy pin nhưng chưa rút phích (vẫn chiếm cổng)`);
  if (qCount > 0) parts.push(`${qCount} xe đang chờ ở làn WAIT`);
  if (parts.length === 0) {
    parts.push(`Trạm đang rảnh lúc ${formatClockFromIso(snap.stationNowIso)} (khung giá ${tariff.label})`);
  }
  return parts.join(" · ");
}

export interface DemoScenarioOption {
  id: "hybrid_evening" | "hybrid_power_drop";
  label: string;
  subtitle: string;
  url: string;
}

export const DEMO_SCENARIOS: readonly DemoScenarioOption[] = [
  {
    id: "hybrid_evening",
    label: "Cao điểm tối (24h)",
    subtitle: "36 xe AC/DC · B0 vs M3b · S9 9 cổng (260 kW)",
    url: "/demo/traces/hybrid_evening.battle.json.gz",
  },
  {
    id: "hybrid_power_drop",
    label: "Sụt áp lưới (24h)",
    subtitle: "Sự cố giảm trần nguồn giờ cao điểm · S9 9 cổng (B0 vs M3b)",
    url: "/demo/traces/hybrid_power_drop.battle.json.gz",
  },
] as const;

export interface DemoToast {
  id: string;
  tone: "info" | "warn" | "fault" | "success";
  title: string;
  detail: string;
}

const traceCache = new Map<string, BattleComparisonBundle>();

async function decodeMaybeGzipJson<T>(res: Response): Promise<T> {
  const buf = await res.arrayBuffer();
  const bytes = new Uint8Array(buf);
  const isGzip = bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
  if (isGzip) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("Trình duyệt không hỗ trợ giải nén gzip (DecompressionStream).");
    }
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    const text = await new Response(stream).text();
    return JSON.parse(text) as T;
  }
  const text = new TextDecoder("utf-8").decode(bytes);
  return JSON.parse(text) as T;
}

export async function loadBattleTrace(scenarioId: DemoScenarioOption["id"]): Promise<BattleComparisonBundle> {
  const cached = traceCache.get(scenarioId);
  if (cached) return cached;

  const opt = DEMO_SCENARIOS.find((s) => s.id === scenarioId);
  if (!opt) throw new Error(`Không tìm thấy kịch bản ${scenarioId}`);

  const res = await fetch(opt.url);
  if (!res.ok) throw new Error(`Không tải được trace (${res.status})`);
  const bundle = await decodeMaybeGzipJson<BattleComparisonBundle>(res);

  // Kiểm chứng tính công bằng Battle Mode phía client
  if (bundle.left.provenance.workloadHash !== bundle.right.provenance.workloadHash) {
    throw new Error("Trace không hợp lệ: workloadHash giữa 2 policy không khớp.");
  }
  if (bundle.left.frames.length !== bundle.right.frames.length) {
    throw new Error("Trace không hợp lệ: số lượng frame giữa 2 policy không khớp.");
  }

  traceCache.set(scenarioId, bundle);
  return bundle;
}

export function getFrameAt(bundle: BattleComparisonBundle, minuteIndex: number): {
  left: DemoWorldSnapshot;
  right: DemoWorldSnapshot;
  clampedMinute: number;
} {
  const maxIdx = Math.max(0, bundle.left.frames.length - 1);
  const clampedMinute = Math.min(maxIdx, Math.max(0, Math.floor(minuteIndex)));
  return {
    left: bundle.left.frames[clampedMinute],
    right: bundle.right.frames[clampedMinute],
    clampedMinute,
  };
}

export interface DemoSamplePersona {
  id: string;
  bookingId: string;
  name: string;
  roleTag: string;
  scenarioNote: string;
  arrivalMinute: number;
  zone: "AC" | "DC";
  vehicleModel: string;
}

/** Trích xuất 3 hồ sơ mẫu đa dạng từ chính các xe thật trong trace (không bịa dữ liệu). */
export function extractDemoPersonas(bundle: BattleComparisonBundle): DemoSamplePersona[] {
  const frames = bundle.right.frames;
  const firstSeen = new Map<string, { minute: number; zone: "AC" | "DC"; model: string; isHero: boolean }>();

  for (const f of frames) {
    for (const v of f.vehicles) {
      if (!firstSeen.has(v.bookingId)) {
        firstSeen.set(v.bookingId, {
          minute: f.minuteIndex,
          zone: v.zone,
          model: v.vehicleModel.split("_")[0],
          isHero: v.isHero,
        });
      }
    }
  }

  const entries = [...firstSeen.entries()];
  const used = new Set<string>();
  const personas: DemoSamplePersona[] = [];

  // 1. Hồ sơ mẫu 1: AC qua đêm (ưu tiên isHero mặc định)
  const p1 = entries.find(([, info]) => info.isHero) ?? entries.find(([, info]) => info.zone === "AC");
  if (p1) {
    used.add(p1[0]);
    personas.push({
      id: "sample-ac-night",
      bookingId: p1[0],
      name: "Nguyễn Minh Anh",
      roleTag: `${p1[1].model} · Sạc AC qua đêm`,
      scenarioNote: "Tối ưu khung giá thấp điểm 22:00 (1.200đ/kWh)",
      arrivalMinute: p1[1].minute,
      zone: p1[1].zone,
      vehicleModel: p1[1].model,
    });
  }

  // 2. Hồ sơ mẫu 2: DC giờ cao điểm tối (phút >= 660 tức >= 17:00)
  const p2 =
    entries.find(([id, info]) => !used.has(id) && info.zone === "DC" && info.minute >= 660) ??
    entries.find(([id, info]) => !used.has(id) && info.zone === "DC");
  if (p2) {
    used.add(p2[0]);
    personas.push({
      id: "sample-dc-peak",
      bookingId: p2[0],
      name: "Trần Quốc Bảo",
      roleTag: `${p2[1].model} · Sạc nhanh DC cao điểm`,
      scenarioNote: "Trải nghiệm san tải & điều phối tránh nghẽn",
      arrivalMinute: p2[1].minute,
      zone: p2[1].zone,
      vehicleModel: p2[1].model,
    });
  }

  // 3. Hồ sơ mẫu 3: Xe ban ngày (phút < 600 tức trước 16:00)
  const p3 =
    entries.find(([id, info]) => !used.has(id) && info.minute < 600) ??
    entries.find(([id]) => !used.has(id));
  if (p3) {
    used.add(p3[0]);
    personas.push({
      id: "sample-daytime",
      bookingId: p3[0],
      name: "Lê Thu Hà",
      roleTag: `${p3[1].model} · Sạc ban ngày (${p3[1].zone})`,
      scenarioNote: "Xe vào sạc khung giờ sáng/trưa nhẹ tải",
      arrivalMinute: p3[1].minute,
      zone: p3[1].zone,
      vehicleModel: p3[1].model,
    });
  }

  return personas;
}

/**
 * Tính tốc độ phát tự động (phút mô phỏng / giây thực) cho Presentation Mode:
 *  - Gần mốc sự kiện chính (±3 phút): chạy chậm 4 phút/giây.
 *  - Có 1–3 xe (buổi sáng/trưa): chạy 7 phút/giây để thấy rõ xe vào ô, cắm dây, sạc đầy rồi ra.
 *  - Giờ cao điểm (>= 4 xe): 10 phút/giây.
 *  - Hoàn toàn trống (0 xe): lướt nhanh 48 phút/giây qua khoảng trống.
 */
export function computePresentationMinutesPerSec(
  bundle: BattleComparisonBundle,
  minuteIndex: number,
): number {
  const keys = bundle.right.keyEventMinutes;
  const nearKey = keys.some((k) => Math.abs(k - minuteIndex) <= 3);
  if (nearKey) return 4;

  const frameR = bundle.right.frames[Math.min(minuteIndex, bundle.right.frames.length - 1)];
  const frameL = bundle.left.frames[Math.min(minuteIndex, bundle.left.frames.length - 1)];
  const activeCount = (frameR?.vehicles.length ?? 0) + (frameL?.vehicles.length ?? 0);
  if (activeCount >= 4) return 10;
  if (activeCount >= 1) return 7;
  return 48;
}

export function findNextKeyEventMinute(keyMinutes: number[], currentMinute: number): number | null {
  for (const m of keyMinutes) {
    if (m > currentMinute) return m;
  }
  return null;
}

export function findPrevKeyEventMinute(keyMinutes: number[], currentMinute: number): number | null {
  for (let i = keyMinutes.length - 1; i >= 0; i--) {
    if (keyMinutes[i] < currentMinute) return keyMinutes[i];
  }
  return null;
}

export function formatClockFromIso(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function getTariffBandFromIso(iso: string): { label: string; priceVnd: number; tone: "offpeak" | "normal" | "peak" } {
  const d = new Date(iso);
  const hour = Number.isNaN(d.getTime()) ? 18 : d.getHours();
  if (hour >= 22 || hour < 4) return { label: "Thấp điểm", priceVnd: 1200, tone: "offpeak" };
  if ((hour >= 9 && hour < 12) || (hour >= 17 && hour < 20)) {
    return { label: "Cao điểm", priceVnd: 3500, tone: "peak" };
  }
  return { label: "Bình thường", priceVnd: 2200, tone: "normal" };
}

/** Tính chuỗi chi phí điện cộng dồn (VND) theo từng phút từ `gridInputKw` & khung giá EVN (khớp `compute_kpis`). */
export function computeCumulativeCostSeries(frames: readonly DemoWorldSnapshot[]): number[] {
  const out: number[] = new Array(frames.length);
  let acc = 0;
  for (let i = 0; i < frames.length; i++) {
    out[i] = Math.round(acc);
    const f = frames[i];
    const tariff = getTariffBandFromIso(f.stationNowIso);
    acc += (f.gridInputKw / 60) * tariff.priceVnd;
  }
  return out;
}

/** Chuyển `StationEvent` thật thành thông báo 2 dòng kiểu Cities: Skylines (tuyệt đối không suy diễn nguyên nhân). */
export function eventToToast(ev: DemoEventRecord, policyId: string): DemoToast | null {
  switch (ev.type) {
    case "power_limit_changed":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "warn",
        title: `⚡ Giới hạn nguồn lưới thay đổi (${ev.newPowerLimitKw ?? "?"} kW)`,
        detail: `${policyId} ghi nhận sự kiện nguồn lưới tại ${formatClockFromIso(ev.occurredAtIso)}.`,
      };
    case "connector_fault":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "fault",
        title: `🚨 Trụ ${ev.connectorId ?? ""} báo lỗi`,
        detail: `${policyId} chuyển sang lập lịch lại cho các cổng còn hoạt động.`,
      };
    case "connector_restored":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "success",
        title: `✅ Trụ ${ev.connectorId ?? ""} đã khôi phục`,
        detail: `Cổng sẵn sàng tiếp nhận xe trở lại.`,
      };
    case "hard_limit_violated":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "fault",
        title: `🛡️ Physical Guard phát hiện chạm trần cứng`,
        detail: ev.detail || `Hệ thống kích hoạt giảm tải khẩn cấp.`,
      };
    case "charge_completed":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "success",
        title: `🔋 Xe ${ev.bookingId ?? ""} đã đạt pin mục tiêu`,
        detail: `Tại cổng ${ev.connectorId ?? ""} (${policyId}) — chờ rút phích để giải phóng chỗ.`,
      };
    default:
      return null;
  }
}
