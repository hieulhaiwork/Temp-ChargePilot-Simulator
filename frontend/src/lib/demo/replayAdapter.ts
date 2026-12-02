import { indexSnapshot, resolveSceneLayout, type SceneLayout } from "@/components/demo/engine/sceneLayout";
import type {
  BattleComparisonBundle,
  DemoEventRecord,
  DemoKeyEvent,
  DemoReplaySpecDto,
  DemoTraceBundle,
  DemoVehicleState,
  DemoWorldSnapshot,
  ThoughtBubble,
} from "@/lib/demo/contract";
import { API_PREFIX, API_URL } from "@/lib/env";

export interface DemoScenarioOption {
  readonly id: "hybrid_evening" | "hybrid_power_drop";
  readonly label: string;
  readonly subtitle: string;
  readonly url: string;
}

export const DEMO_SCENARIOS: readonly DemoScenarioOption[] = [
  {
    id: "hybrid_evening",
    label: "Cao điểm tối · S9",
    subtitle: "16 xe nền + 1 xe Hero · B0 vs M3a · S9 9 cổng (260 kW)",
    url: "/demo/traces/hybrid_evening.battle.json.gz",
  },
  {
    id: "hybrid_power_drop",
    label: "Sụt nguồn & lỗi đầu nối · S9",
    subtitle: "Sụt lưới 260 → 150 kW (19:00–21:00) & lỗi DC-01-2 (20:00–22:00)",
    url: "/demo/traces/hybrid_power_drop.battle.json.gz",
  },
] as const;

export interface DemoToast {
  readonly id: string;
  readonly tone: "info" | "warn" | "fault" | "success";
  readonly title: string;
  readonly detail: string;
}

export interface StoryChapter {
  readonly id: string;
  readonly title: string;
  readonly minuteByScenario: Record<"hybrid_evening" | "hybrid_power_drop", number>;
  readonly part: "resident" | "operator";
  readonly battle: boolean;
  readonly camera: "aerial" | "top" | "ac" | "dc";
  readonly narrative: string;
  readonly openKpiAtEnd?: boolean;
}

export const STORY_CHAPTERS: readonly StoryChapter[] = [
  {
    id: "ch1",
    title: "Chương 1/4 · Cư dân Hero vào bãi (19:55)",
    minuteByScenario: { hybrid_evening: 475, hybrid_power_drop: 475 },
    part: "resident",
    battle: false,
    camera: "ac",
    narrative:
      "Cư dân Nguyễn Minh Anh (VF8, 52% → 85%, đến 20:00, hạn 06:30) chuẩn bị vào bãi S9 (9 cổng · 260 kW). Có thể đăng nhập Cư dân để đặt lịch thật qua AI-1 V4.",
  },
  {
    id: "ch2",
    title: "Chương 2/4 · Đối chiếu Battle B0 vs M3a",
    minuteByScenario: { hybrid_evening: 480, hybrid_power_drop: 420 },
    part: "operator",
    battle: true,
    camera: "aerial",
    narrative:
      "Cùng workload, cùng seed và cùng sự cố — trái là B0 (FCFS), phải là M3a (ChargePilot Optimizer). Guard giữ 0 vi phạm trần cứng.",
  },
  {
    id: "ch3",
    title: "Chương 3/4 · Khung giá thấp điểm 22:00",
    minuteByScenario: { hybrid_evening: 600, hybrid_power_drop: 600 },
    part: "operator",
    battle: true,
    camera: "dc",
    narrative:
      "Từ 22:00 giá điện giả định giảm xuống 1.200 ₫/kWh — M3a dịch chuyển tải sang khung giờ rẻ hơn so với B0.",
  },
  {
    id: "ch4",
    title: "Chương 4/4 · Trước hạn 06:30 & Bảng KPI MT1–MT6",
    minuteByScenario: { hybrid_evening: 1109, hybrid_power_drop: 1109 },
    part: "operator",
    battle: true,
    camera: "aerial",
    narrative:
      "Tại 06:29 (phút 1109), Hero chỉ đạt ~58,0% thay vì 85% do nghẽn — phản ánh đúng nhu cầu thương lượng AI-1/HITL. Mở KPI MT1–MT6 để xem trade-off đầy đủ.",
    openKpiAtEnd: true,
  },
] as const;

export class TraceValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "TraceValidationError";
  }
}

export class DemoAuthRequiredError extends Error {
  constructor(
    public readonly requiredRole: "resident" | "operator",
    message: string,
  ) {
    super(message);
    this.name = "DemoAuthRequiredError";
  }
}

export class DemoApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "DemoApiError";
  }
}

const staticBundleCache = new Map<string, { bundle: BattleComparisonBundle; layout: SceneLayout }>();

export function clearStaticTraceCache(): void {
  staticBundleCache.clear();
}

export async function decompressGzipBytes(bytes: Uint8Array): Promise<string> {
  if (typeof DecompressionStream === "undefined") {
    throw new TraceValidationError("Môi trường trình duyệt không hỗ trợ DecompressionStream('gzip').");
  }
  const source = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes);
      controller.close();
    },
  });
  const decompressed = source.pipeThrough(new DecompressionStream("gzip") as unknown as TransformStream<Uint8Array, Uint8Array>);
  return await new Response(decompressed).text();
}

export async function decodeTraceResponse(res: Response): Promise<unknown> {
  const buf = await res.arrayBuffer();
  const bytes = new Uint8Array(buf);
  const isGzip = bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
  const text = isGzip ? await decompressGzipBytes(bytes) : new TextDecoder("utf-8").decode(bytes);
  try {
    return JSON.parse(text);
  } catch (err) {
    throw new TraceValidationError(
      `Dữ liệu trace JSON không hợp lệ: ${err instanceof Error ? err.message : String(err)}`,
    );
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertNonEmptyString(value: unknown, field: string): string {
  if (typeof value !== "string" || value.trim().length === 0) {
    throw new TraceValidationError(`Trường ${field} thiếu hoặc rỗng.`);
  }
  return value;
}

function assertFiniteNumber(value: unknown, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new TraceValidationError(`Trường ${field} phải là số hữu hạn.`);
  }
  return value;
}

function validateTraceSide(
  rawSide: unknown,
  sideName: "left" | "right",
  expectedScenarioId: string,
  expectedSeed: number,
): DemoTraceBundle {
  if (!isRecord(rawSide)) {
    throw new TraceValidationError(`Thiếu dữ liệu nhánh ${sideName}.`);
  }
  if (rawSide.schemaVersion !== "2") {
    throw new TraceValidationError(`schemaVersion nhánh ${sideName} phải là "2".`);
  }
  if (!isRecord(rawSide.provenance) || !isRecord(rawSide.finalKpis) || !isRecord(rawSide.tariff)) {
    throw new TraceValidationError(`Thiếu provenance/finalKpis/tariff ở nhánh ${sideName}.`);
  }

  const prov = rawSide.provenance;
  assertNonEmptyString(prov.policyId, `${sideName}.provenance.policyId`);
  assertNonEmptyString(prov.policyVersion, `${sideName}.provenance.policyVersion`);
  assertNonEmptyString(prov.profileId, `${sideName}.provenance.profileId`);
  assertNonEmptyString(prov.scenarioHash, `${sideName}.provenance.scenarioHash`);
  assertNonEmptyString(prov.workloadHash, `${sideName}.provenance.workloadHash`);
  assertNonEmptyString(prov.stationConfigHash, `${sideName}.provenance.stationConfigHash`);
  assertNonEmptyString(prov.tariffHash, `${sideName}.provenance.tariffHash`);
  assertNonEmptyString(prov.experimentFingerprint, `${sideName}.provenance.experimentFingerprint`);

  if (prov.scenarioId !== expectedScenarioId) {
    throw new TraceValidationError(`scenarioId nhánh ${sideName} không khớp gói battle.`);
  }
  if (prov.seed !== expectedSeed) {
    throw new TraceValidationError(`seed nhánh ${sideName} không khớp gói battle.`);
  }

  const horizonMinutes = assertFiniteNumber(prov.horizonMinutes, `${sideName}.provenance.horizonMinutes`);
  const stepMinutes = assertFiniteNumber(prov.stepMinutes, `${sideName}.provenance.stepMinutes`);
  if (horizonMinutes <= 0 || stepMinutes !== 1) {
    throw new TraceValidationError(`Horizon/step nhánh ${sideName} không hợp lệ.`);
  }

  if (!isRecord(prov.incidents)) {
    throw new TraceValidationError(`Thiếu incidents ở nhánh ${sideName}.`);
  }
  const planned = assertFiniteNumber(prov.incidents.planned, `${sideName}.incidents.planned`);
  const applied = assertFiniteNumber(prov.incidents.applied, `${sideName}.incidents.applied`);
  const skipped = assertFiniteNumber(prov.incidents.skipped, `${sideName}.incidents.skipped`);
  if (skipped !== 0 || applied !== planned) {
    throw new TraceValidationError(
      `Sự cố nhánh ${sideName} không trọn vẹn (planned=${planned}, applied=${applied}, skipped=${skipped}).`,
    );
  }

  if (!Array.isArray(rawSide.frames) || rawSide.frames.length !== horizonMinutes + 1) {
    throw new TraceValidationError(
      `Số frame nhánh ${sideName} phải bằng ${horizonMinutes + 1}, nhận được ${Array.isArray(rawSide.frames) ? rawSide.frames.length : 0}.`,
    );
  }

  return rawSide as unknown as DemoTraceBundle;
}

function validateFrameInvariants(frame: DemoWorldSnapshot, expectedMinute: number, prevTimeMs: number | null): number {
  if (frame.minuteIndex !== expectedMinute) {
    throw new TraceValidationError(`Thứ tự minuteIndex sai: kỳ vọng ${expectedMinute}, nhận ${frame.minuteIndex}.`);
  }
  const timeMs = Date.parse(frame.stationNowIso);
  if (!Number.isFinite(timeMs)) {
    throw new TraceValidationError(`stationNowIso không hợp lệ tại phút ${expectedMinute}.`);
  }
  if (prevTimeMs !== null && timeMs - prevTimeMs !== 60_000) {
    throw new TraceValidationError(`Dấu thời gian không đều 1 phút tại phút ${expectedMinute}.`);
  }
  for (const bay of frame.bays) {
    if (bay.status === "fault" && bay.powerKw !== 0) {
      throw new TraceValidationError(`Cổng lỗi ${bay.connectorId} không được cấp công suất > 0.`);
    }
    if ((bay.status === "paused" || bay.status === "finished" || bay.status === "idle") && bay.powerKw !== 0) {
      throw new TraceValidationError(`Cổng ${bay.connectorId} ở trạng thái ${bay.status} phải có 0 kW.`);
    }
    if (bay.status === "throttled" && bay.powerKw <= 0) {
      throw new TraceValidationError(`Cổng ${bay.connectorId} ở trạng thái throttled phải có công suất > 0.`);
    }
  }
  for (const vehicle of frame.vehicles) {
    if (
      (vehicle.physicalState === "queued" ||
        vehicle.physicalState === "plugged_paused" ||
        vehicle.physicalState === "plugged_finished") &&
      vehicle.powerKw !== 0
    ) {
      throw new TraceValidationError(
        `Xe ${vehicle.bookingId} (${vehicle.physicalState}) phải có powerKw = 0 tại phút ${expectedMinute}.`,
      );
    }
    if (vehicle.physicalState === "plugged_throttled" && vehicle.powerKw <= 0) {
      throw new TraceValidationError(
        `Xe ${vehicle.bookingId} (plugged_throttled) phải có powerKw > 0 tại phút ${expectedMinute}.`,
      );
    }
  }
  return timeMs;
}

export function validateBattleBundle(raw: unknown): { bundle: BattleComparisonBundle; layout: SceneLayout } {
  if (!isRecord(raw)) {
    throw new TraceValidationError("Gói dữ liệu battle không phải JSON object.");
  }
  const scenarioId = raw.scenarioId;
  if (scenarioId !== "hybrid_evening" && scenarioId !== "hybrid_power_drop") {
    throw new TraceValidationError(`Kịch bản không hợp lệ: ${String(scenarioId)}.`);
  }
  const seed = assertFiniteNumber(raw.seed, "seed");
  const left = validateTraceSide(raw.left, "left", scenarioId, seed);
  const right = validateTraceSide(raw.right, "right", scenarioId, seed);

  if (left.provenance.policyId === right.provenance.policyId) {
    throw new TraceValidationError("Hai nhánh Battle Mode không được trùng policyId.");
  }
  const parityKeys = [
    "profileId",
    "scenarioHash",
    "workloadHash",
    "stationConfigHash",
    "tariffHash",
    "horizonMinutes",
    "stepMinutes",
  ] as const;
  for (const key of parityKeys) {
    if (left.provenance[key] !== right.provenance[key]) {
      throw new TraceValidationError(`Trace không công bằng: trường ${key} giữa 2 policy không khớp.`);
    }
  }
  if (
    left.provenance.incidents.planned !== right.provenance.incidents.planned ||
    left.provenance.incidents.applied !== right.provenance.incidents.applied
  ) {
    throw new TraceValidationError("Trace không công bằng: số lượng sự cố giữa 2 policy không khớp.");
  }

  const firstBays = left.frames[0]?.bays ?? [];
  const rightFirstBays = right.frames[0]?.bays ?? [];
  if (firstBays.length === 0 || firstBays.length !== rightFirstBays.length) {
    throw new TraceValidationError("Danh sách cổng giữa 2 policy không khớp hoặc rỗng.");
  }

  let layout: SceneLayout;
  try {
    layout = resolveSceneLayout(firstBays);
  } catch (err) {
    throw new TraceValidationError(err instanceof Error ? err.message : "Ánh xạ cổng 3D không hợp lệ.");
  }

  let prevLeftMs: number | null = null;
  let prevRightMs: number | null = null;
  for (let i = 0; i < left.frames.length; i++) {
    const lf = left.frames[i];
    const rf = right.frames[i];
    prevLeftMs = validateFrameInvariants(lf, i, prevLeftMs);
    prevRightMs = validateFrameInvariants(rf, i, prevRightMs);
    try {
      indexSnapshot(lf, layout);
      indexSnapshot(rf, layout);
    } catch (err) {
      throw new TraceValidationError(
        `Snapshot phút ${i} không nhất quán: ${err instanceof Error ? err.message : String(err)}`,
      );
    }
    if (lf.stationNowIso !== rf.stationNowIso) {
      throw new TraceValidationError(`Mốc thời gian 2 policy lệch nhau tại phút ${i}.`);
    }
  }

  return { bundle: raw as unknown as BattleComparisonBundle, layout };
}

export async function loadStaticBattleTrace(
  scenarioId: DemoScenarioOption["id"],
): Promise<{ bundle: BattleComparisonBundle; layout: SceneLayout }> {
  const cached = staticBundleCache.get(scenarioId);
  if (cached) return cached;

  const opt = DEMO_SCENARIOS.find((s) => s.id === scenarioId);
  if (!opt) {
    throw new TraceValidationError(`Không tìm thấy kịch bản ${scenarioId}.`);
  }
  const res = await fetch(opt.url);
  if (!res.ok) {
    throw new TraceValidationError(`Không tải được trace đóng gói (${res.status}).`);
  }
  const decoded = await decodeTraceResponse(res);
  const validated = validateBattleBundle(decoded);
  staticBundleCache.set(scenarioId, validated);
  return validated;
}

export async function requestRecomputedReplay(
  spec: DemoReplaySpecDto,
  operatorToken: string | null,
  signal?: AbortSignal,
): Promise<{ bundle: BattleComparisonBundle; layout: SceneLayout }> {
  if (!operatorToken) {
    throw new DemoAuthRequiredError(
      "operator",
      "Cần đăng nhập tài khoản Ban quản lý (Operator) để chạy lại mô phỏng trên backend biệt lập.",
    );
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${API_PREFIX}/demo/replay`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${operatorToken}`,
      },
      body: JSON.stringify(spec),
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new DemoApiError(0, "Không kết nối được backend demo biệt lập.");
  }

  const body = (await res.json().catch(() => null)) as { detail?: string } | null;
  if (res.status === 401) {
    throw new DemoAuthRequiredError("operator", body?.detail || "Phiên Operator hết hạn hoặc không hợp lệ.");
  }
  if (res.status === 403) {
    throw new DemoAuthRequiredError("operator", body?.detail || "Chỉ tài khoản Operator mới được chạy replay.");
  }
  if (res.status === 404) {
    throw new DemoApiError(404, body?.detail || "Backend chưa bật chế độ demo (CHARGEPILOT_DEMO_ENABLED=1).");
  }
  if (res.status === 429) {
    const retryAfter = res.headers.get("Retry-After") ?? "2";
    throw new DemoApiError(429, `Một lượt tính replay khác đang chạy — thử lại sau ${retryAfter}s.`);
  }
  if (!res.ok) {
    throw new DemoApiError(res.status, body?.detail || `Lỗi máy chủ demo (${res.status}).`);
  }
  return validateBattleBundle(body);
}

export function getFrameAt(
  bundle: BattleComparisonBundle,
  minuteIndex: number,
): {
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

export function formatStationClock(iso: string, timezone = "Asia/Ho_Chi_Minh"): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return new Intl.DateTimeFormat("vi-VN", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(d);
}

export function formatStationDateTime(iso: string, timezone = "Asia/Ho_Chi_Minh"): string {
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

export function getOfficialCumulativeCost(frame: DemoWorldSnapshot): number | null {
  return typeof frame.cumulativeCostVnd === "number" && Number.isFinite(frame.cumulativeCostVnd)
    ? frame.cumulativeCostVnd
    : null;
}

export function getBundleKeyEvents(bundle: BattleComparisonBundle): readonly DemoKeyEvent[] {
  if (Array.isArray(bundle.right.keyEvents) && bundle.right.keyEvents.length > 0) {
    return bundle.right.keyEvents;
  }
  return (bundle.right.keyEventMinutes ?? []).map((minuteIndex) => ({
    minuteIndex,
    kind: "incident" as const,
    label: `Sự kiện tại phút ${minuteIndex}`,
  }));
}

export function findNextKeyEventMinute(keyMinutes: readonly number[], currentMinute: number): number | null {
  for (const m of keyMinutes) {
    if (m > currentMinute) return m;
  }
  return null;
}

export function findPrevKeyEventMinute(keyMinutes: readonly number[], currentMinute: number): number | null {
  for (let i = keyMinutes.length - 1; i >= 0; i--) {
    if (keyMinutes[i] < currentMinute) return keyMinutes[i];
  }
  return null;
}

export function computePresentationSpeed(bundle: BattleComparisonBundle, minuteIndex: number): number {
  const keys = bundle.right.keyEventMinutes ?? [];
  if (keys.some((k) => Math.abs(k - minuteIndex) <= 3)) {
    return 4;
  }
  const frameR = bundle.right.frames[Math.min(minuteIndex, bundle.right.frames.length - 1)];
  const frameL = bundle.left.frames[Math.min(minuteIndex, bundle.left.frames.length - 1)];
  const activeCount = (frameR?.vehicles.length ?? 0) + (frameL?.vehicles.length ?? 0);
  if (activeCount >= 8) return 8;
  if (activeCount >= 1) return 12;
  return 40;
}

function vehicleFactBubble(vehicle: DemoVehicleState, prevVehicle: DemoVehicleState | undefined, faultBayIds: Set<string>): ThoughtBubble {
  if (vehicle.connectorId && faultBayIds.has(vehicle.connectorId)) {
    return { icon: "🚨", label: "Cổng lỗi · 0 kW" };
  }
  if (vehicle.physicalState === "plugged_finished") {
    return { icon: "✅", label: `Đạt ${Math.round(vehicle.socNowPct)}% · Giữ cổng` };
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
  const charging = snap.bays.filter((b) => b.status === "charging").length;
  const throttled = snap.bays.filter((b) => b.status === "throttled").length;
  const paused = snap.bays.filter((b) => b.status === "paused").length;
  const finished = snap.bays.filter((b) => b.status === "finished").length;
  const fault = snap.bays.filter((b) => b.status === "fault").length;
  const qCount = snap.queueBookingIds.length;
  const band = formatTariffBand(snap.tariffBand);

  const parts: string[] = [];
  if (fault > 0) parts.push(`${fault} cổng lỗi`);
  if (charging > 0 || throttled > 0) parts.push(`${charging} sạc thường, ${throttled} giảm tải`);
  if (paused > 0) parts.push(`${paused} tạm dừng 0 kW`);
  if (finished > 0) parts.push(`${finished} đầy chưa rút`);
  if (qCount > 0) parts.push(`${qCount} xe xếp hàng`);
  if (parts.length === 0) {
    parts.push(
      `Trạm rảnh lúc ${formatStationClock(snap.stationNowIso, snap.timezone)} (${band.label})`,
    );
  }
  return parts.join(" · ");
}

export function eventToToast(ev: DemoEventRecord, policyId: string, timezone = "Asia/Ho_Chi_Minh"): DemoToast | null {
  const at = formatStationClock(ev.occurredAtIso, timezone);
  switch (ev.type) {
    case "power_limit_changed":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "warn",
        title: `⚡ Trần nguồn lưới đổi thành ${ev.newPowerLimitKw ?? "?"} kW`,
        detail: `${policyId} ghi nhận lúc ${at}.`,
      };
    case "connector_fault":
      return {
        id: `${policyId}-${ev.eventId}`,
        tone: "fault",
        title: `🚨 Đầu nối ${ev.connectorId ?? ""} báo lỗi`,
        detail: `${policyId} lập lịch lại cho các cổng còn hoạt động (${at}).`,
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
        detail: `Tại ${ev.connectorId ?? "cổng"} (${policyId}, ${at}) — giữ cổng tới khi rời.`,
      };
    default:
      return null;
  }
}
