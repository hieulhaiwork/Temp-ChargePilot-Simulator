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
import { demoFetch } from "@/lib/demo/demoConnection";
import { clearDemoRoleIfCurrent, getDemoRoleSession } from "@/lib/demo/demoSessionStore";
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
      "Hai policy chạy cùng workload, seed và sự cố. Đọc số vi phạm trên bảng KPI cuối ngày.",
  },
  {
    id: "ch3",
    title: "Chương 3/4 · Khung giá thấp điểm 22:00",
    minuteByScenario: { hybrid_evening: 600, hybrid_power_drop: 600 },
    part: "operator",
    battle: true,
    camera: "dc",
    narrative:
      "Từ 22:00 giá điện giả định giảm xuống 1.200 ₫/kWh. So sánh công suất và chi phí hai policy trên cùng khung giá.",
  },
  {
    id: "ch4",
    title: "Chương 4/4 · Trước hạn 06:30 & Bảng KPI MT1–MT6",
    minuteByScenario: { hybrid_evening: 1109, hybrid_power_drop: 1109 },
    part: "operator",
    battle: true,
    camera: "aerial",
    narrative:
      "Trace mẫu ghi khoảng 58,0% lúc 06:29, dưới mục tiêu 85%. Bảng KPI MT1–MT6 có số đúng hạn, chi phí và an toàn của mỗi policy.",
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

const HORIZON = 1440;
const STATION_TIMEZONE = "Asia/Ho_Chi_Minh";
const SHA256 = /^[0-9a-f]{64}$/;
const EXPECTED_SOURCE_LABEL: Record<"replay" | "recomputed_replay", string> = {
  replay: "Replay đóng gói",
  recomputed_replay: "Replay tính lại",
};
const HARD_VIOLATION_KINDS = new Set(["aggregate_power", "charging_model", "acceptance"]);
export const DEFAULT_DEMO_HERO: BattleComparisonBundle["hero"] = {
  display_name: "Nguyễn Minh Anh",
  vehicle_model: "VF8_NEW_2026",
  zone: "AC",
  mode: null,
  soc_now: 52,
  soc_target: 85,
  arrival_minute: 480,
  deadline_minute: 1110,
  source_booking_id: null,
  consent_max_delay_minutes: null,
  allow_power_reduction: true,
  emergency_curtailment: true,
};
const S9 = new Map<string, { cabinet: string; bay: string; zone: string; power: number }>();
for (const i of [1, 2, 3]) {
  const ac = `AC-0${i}`;
  const dc = `DC-0${i}`;
  S9.set(`${ac}-1`, { cabinet: ac, bay: ac, zone: "AC", power: 11 });
  S9.set(`${dc}-1`, { cabinet: dc, bay: `${dc}-A`, zone: "DC", power: 60 });
  S9.set(`${dc}-2`, { cabinet: dc, bay: `${dc}-B`, zone: "DC", power: 60 });
}
const connectorStatuses = new Set(["idle", "charging", "throttled", "paused", "finished", "fault"]);
const models = new Set(["VF3", "VF8_NEW_2026", "VF9_123"]);
const vehicleStates = new Set(["queued", "plugged_charging", "plugged_throttled", "plugged_paused", "plugged_finished"]);
const eventTypes = new Set([
  "tick", "vehicle_arrived", "vehicle_departed", "booking_created", "booking_changed", "booking_cancelled",
  "connector_fault", "connector_restored", "power_limit_changed", "charge_completed", "replan_requested",
  "hard_limit_violated",
]);

function requireTrace(condition: unknown, message: string): asserts condition {
  if (!condition) throw new TraceValidationError(message);
}

function nonnegative(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function integer(value: unknown, max: number = Number.MAX_SAFE_INTEGER): value is number {
  return nonnegative(value) && Number.isInteger(value) && value <= max;
}

function stationIso(epoch: number): string {
  return `${new Date(epoch + 7 * 60 * 60_000).toISOString().slice(0, 19)}+07:00`;
}

type TraceExpectation = { source: "replay"; scenarioId: BattleComparisonBundle["scenarioId"] }
  | { source: "recomputed_replay"; spec: DemoReplaySpecDto };
type Incident = BattleComparisonBundle["incidents"][number];
type Hero = BattleComparisonBundle["hero"];

function incidentKey(event: Incident) {
  return JSON.stringify([event.at_minute, event.type, event.connector_id ?? null, event.new_power_limit_kw ?? null]);
}

function validateIncidents(value: unknown): readonly Incident[] {
  requireTrace(Array.isArray(value) && value.length <= 12, "Danh sách sự cố không hợp lệ.");
  const statuses = new Set<string>();
  for (const incident of value) {
    requireTrace(isRecord(incident) && integer(incident.at_minute, HORIZON - 1), "Phút sự cố không hợp lệ.");
    const isLimit = incident.type === "power_limit_change";
    requireTrace(isLimit
      ? incident.connector_id == null && nonnegative(incident.new_power_limit_kw) && incident.new_power_limit_kw > 0 && incident.new_power_limit_kw <= 260
      : (incident.type === "connector_fault" || incident.type === "connector_restored") &&
        typeof incident.connector_id === "string" && S9.has(incident.connector_id) && incident.new_power_limit_kw == null,
    "Thông số sự cố không thuộc S9.");
    const key = `${incident.at_minute}:${isLimit ? "grid" : incident.connector_id}`;
    requireTrace(!statuses.has(key), "Sự cố trùng tại cùng phút.");
    statuses.add(key);
  }
  return value;
}

function defaultIncidents(id: BattleComparisonBundle["scenarioId"]): readonly Incident[] {
  return id === "hybrid_evening" ? [] : [
    { at_minute: 420, type: "power_limit_change", new_power_limit_kw: 150 },
    { at_minute: 480, type: "connector_fault", connector_id: "DC-01-2" },
    { at_minute: 540, type: "power_limit_change", new_power_limit_kw: 260 },
    { at_minute: 600, type: "connector_restored", connector_id: "DC-01-2" },
  ];
}

function sameIncidents(left: readonly Incident[], right: readonly Incident[]): boolean {
  return JSON.stringify(left.map(incidentKey).sort()) === JSON.stringify(right.map(incidentKey).sort());
}

function validateHero(raw: unknown): Hero {
  requireTrace(isRecord(raw) && typeof raw.display_name === "string" && raw.display_name.trim() &&
    typeof raw.vehicle_model === "string" && models.has(raw.vehicle_model) &&
    (raw.zone === "AC" || raw.zone === "DC") && (raw.mode == null || raw.mode === "reservation" || raw.mode === "walk_in") &&
    nonnegative(raw.soc_now) && nonnegative(raw.soc_target) && raw.soc_target <= 100 && raw.soc_target > raw.soc_now &&
    integer(raw.arrival_minute, HORIZON - 1) && integer(raw.deadline_minute, HORIZON) && raw.deadline_minute > raw.arrival_minute &&
    (raw.source_booking_id == null || typeof raw.source_booking_id === "string") &&
    (raw.consent_max_delay_minutes == null || integer(raw.consent_max_delay_minutes, HORIZON)) &&
    typeof raw.allow_power_reduction === "boolean" && typeof raw.emergency_curtailment === "boolean", "Cam kết Hero trong trace không hợp lệ.");
  return raw as unknown as Hero;
}

function compareHero(a: Hero, b: Hero) {
  return a.display_name === b.display_name && a.vehicle_model === b.vehicle_model && a.zone === b.zone &&
    a.soc_now === b.soc_now && a.soc_target === b.soc_target && a.arrival_minute === b.arrival_minute &&
    a.deadline_minute === b.deadline_minute && (a.source_booking_id ?? null) === (b.source_booking_id ?? null) &&
    (a.consent_max_delay_minutes ?? null) === (b.consent_max_delay_minutes ?? null) && (a.mode ?? null) === (b.mode ?? null) &&
    (a.allow_power_reduction ?? true) === (b.allow_power_reduction ?? true) &&
    (a.emergency_curtailment ?? true) === (b.emergency_curtailment ?? true);
}

function validateTraceSide(raw: unknown, policy: "B0" | "M3a", scenario: string, seed: number, incidentCount: number): DemoTraceBundle {
  requireTrace(isRecord(raw) && raw.schemaVersion === "2" &&
    isRecord(raw.provenance) && isRecord(raw.tariff) && isRecord(raw.finalKpis), `Trace ${policy} thiếu schema/provenance/KPI.`);
  const prov = raw.provenance;
  requireTrace(prov.policyId === policy && prov.policyVersion === "1" && prov.profileId === "S9" &&
    prov.scenarioId === scenario && prov.seed === seed && prov.horizonMinutes === HORIZON && prov.stepMinutes === 1,
    `Policy, profile hoặc thời lượng của ${policy} không khớp hợp đồng S9.`);
  requireTrace(typeof prov.baseCommit === "string" && /^[0-9a-f]{40}$/.test(prov.baseCommit) &&
    typeof prov.runId === "string" && /^[0-9a-f]{12}$/.test(prov.runId) && typeof prov.policyDescription === "string" &&
    (prov.workingTreeDirty === true
      ? typeof prov.workingTreeFingerprint === "string" && SHA256.test(prov.workingTreeFingerprint)
      : prov.workingTreeDirty === false && prov.workingTreeFingerprint === null), `Provenance ${policy} không hợp lệ.`);
  for (const key of ["scenarioHash", "workloadHash", "stationConfigHash", "tariffHash", "experimentFingerprint"]) {
    requireTrace(typeof prov[key] === "string" && SHA256.test(prov[key]), `Hash ${key} không hợp lệ.`);
  }
  const counts = prov.incidents;
  requireTrace(isRecord(counts) && counts.planned === incidentCount && counts.applied === incidentCount && counts.skipped === 0, "Số sự cố không khớp trace.");
  requireTrace(typeof raw.tariff.verified === "boolean" && typeof raw.tariff.source === "string" &&
    typeof raw.scenarioDescription === "string" && typeof raw.scenarioName === "string" && raw.heroBookingId === "demo-hero",
    "Thiếu nguồn biểu giá hoặc định danh Hero.");
  requireTrace(Array.isArray(raw.frames) && raw.frames.length === HORIZON + 1, "Trace S9 cần đúng 1.441 frame.");
  requireTrace(Array.isArray(raw.keyEventMinutes) && Array.isArray(raw.keyEvents) &&
    raw.keyEventMinutes.every((minute, i, all) => integer(minute, HORIZON) && (i === 0 || all[i - 1] < minute)) &&
    raw.keyEvents.every((event) => isRecord(event) && integer(event.minuteIndex, HORIZON) &&
      ["tariff", "incident", "hero", "urgent"].includes(String(event.kind)) && typeof event.label === "string") &&
    JSON.stringify([...new Set(raw.keyEvents.map((event) => event.minuteIndex))].sort((a,b) => a-b)) === JSON.stringify(raw.keyEventMinutes),
    "Mốc trình bày không hợp lệ.");
  const kpi = raw.finalKpis;
  for (const key of ["onTimeRate", "waitMeanMinutes", "waitP90Minutes", "energyCostVnd", "deliveredEnergyKwh",
    "serviceRate", "unmetEnergyKwh", "peakLoadKw"]) requireTrace(nonnegative(kpi[key]), `KPI ${key} không hợp lệ.`);
  for (const key of ["powerLimitViolations", "appliedConstraintViolations", "blockedCommands", "servedCount", "onTimeCount", "totalFeasibleCount"]) {
    requireTrace(integer(kpi[key]), `KPI ${key} phải là số đếm.`);
  }
  const summary = kpi as unknown as DemoTraceBundle["finalKpis"];
  requireTrace(summary.serviceRate <= 1 && summary.onTimeRate <= 1 &&
    summary.onTimeCount <= summary.servedCount && summary.onTimeCount <= summary.totalFeasibleCount &&
    summary.onTimeRate === (summary.totalFeasibleCount === 0 ? 1 : summary.onTimeCount / summary.totalFeasibleCount) &&
    (summary.replanP95Seconds === null || nonnegative(summary.replanP95Seconds)), "Tỷ lệ và số đếm KPI không nhất quán.");
  return raw as unknown as DemoTraceBundle;
}

function validateFrame(
  frame: DemoWorldSnapshot, minute: number, expectedTime: string, source: "replay" | "recomputed_replay",
  prov: DemoTraceBundle["provenance"], layout: SceneLayout,
) {
  requireTrace(frame && frame.minuteIndex === minute && frame.stationNowIso === expectedTime,
    `Dấu thời gian hoặc minuteIndex sai tại phút ${minute}.`);
  requireTrace(frame.sourceKind === source && frame.profileId === "S9" && frame.scenarioId === prov.scenarioId &&
    frame.policyId === prov.policyId && frame.timezone === STATION_TIMEZONE &&
    frame.sourceLabel === EXPECTED_SOURCE_LABEL[source],
    `Nguồn, nhãn nguồn, profile hoặc policy của frame ${minute} không khớp.`);
  requireTrace(Array.isArray(frame.bays) && frame.bays.length === S9.size &&
    Array.isArray(frame.vehicles) && Array.isArray(frame.queueBookingIds) && Array.isArray(frame.events),
    `Frame ${minute} thiếu dữ liệu trạng thái.`);
  for (const bay of frame.bays) {
    const expected = bay && S9.get(bay.connectorId);
    requireTrace(expected && expected.bay === bay.sceneBayId && expected.cabinet === bay.cabinetId &&
      expected.zone === bay.zone && expected.power === bay.maxPowerKw && connectorStatuses.has(bay.status) &&
      nonnegative(bay.powerKw) && (bay.occupiedBookingId === null || typeof bay.occupiedBookingId === "string"), "Cổng S9 không hợp lệ.");
    const powered = bay.status === "charging" || bay.status === "throttled";
    requireTrace(powered ? bay.powerKw > 0 : bay.powerKw === 0, `Cổng ${bay.connectorId} phải có ${powered ? "> " : ""}0 kW theo trạng thái.`);
    requireTrace(bay.status === "fault" || (bay.status === "idle") === (bay.occupiedBookingId === null), "Trạng thái chiếm cổng không hợp lệ.");
  }
  for (const vehicle of frame.vehicles) {
    requireTrace(vehicle && typeof vehicle.bookingId === "string" && typeof vehicle.displayName === "string" &&
      typeof vehicle.isHero === "boolean" && models.has(vehicle.vehicleModel) && integer(vehicle.paintHex, 0xffffff) &&
      (vehicle.zone === "AC" || vehicle.zone === "DC") && vehicleStates.has(vehicle.physicalState) &&
      nonnegative(vehicle.socNowPct) && vehicle.socNowPct <= 100 && nonnegative(vehicle.socTargetPct) && vehicle.socTargetPct <= 100 &&
      nonnegative(vehicle.powerKw) && typeof vehicle.deadlineIso === "string" && Number.isFinite(Date.parse(vehicle.deadlineIso)),
      "Xe trong trace thiếu dữ liệu hoặc có giá trị không hợp lệ.");
    const bay = frame.bays.find((row) => row.connectorId === vehicle.connectorId);
    const state = bay ? `plugged_${bay.status === "fault" ? "paused" : bay.status}` : "queued";
    requireTrace(vehicle.physicalState === state && vehicle.powerKw === (bay?.powerKw ?? 0), "Công suất hoặc trạng thái xe lệch cổng.");
  }
  try {
    indexSnapshot(frame, layout);
  } catch (err) {
    throw new TraceValidationError(`Snapshot phút ${minute} không nhất quán: ${err instanceof Error ? err.message : String(err)}`);
  }
  const total = frame.bays.reduce((sum, bay) => sum + bay.powerKw, 0);
  requireTrace(nonnegative(frame.gridOutputKw) && nonnegative(frame.gridInputKw) &&
    Math.abs(total - frame.gridOutputKw) < 1e-5 && Math.abs(total / 0.95 - frame.gridInputKw) < 1e-5,
    `Công suất vào/ra lưới không nhất quán tại phút ${minute}.`);
  requireTrace(["off_peak", "normal", "peak"].includes(frame.tariffBand ?? "") &&
    nonnegative(frame.tariffPriceVndPerKwh) && frame.tariffPriceVndPerKwh > 0 &&
    integer(frame.cumulativeCostVnd), "Dữ liệu giá hoặc chi phí tích lũy không hợp lệ.");
}

export function validateBattleBundle(raw: unknown, expectation?: TraceExpectation): { bundle: BattleComparisonBundle; layout: SceneLayout } {
  requireTrace(isRecord(raw), "Gói dữ liệu battle không phải JSON object.");
  const scenario = raw.scenarioId;
  requireTrace(scenario === "hybrid_evening" || scenario === "hybrid_power_drop", "Kịch bản không thuộc demo.");
  requireTrace(integer(raw.seed, 2_147_483_647) && integer(raw.revision, 2_147_483_647), "Seed hoặc revision không hợp lệ.");
  const incidents = validateIncidents(raw.incidents);
  const hero = validateHero(raw.hero);
  const urgent = raw.urgentMinutes;
  requireTrace(Array.isArray(urgent) && urgent.length <= 3 && urgent.every((minute, i) =>
    integer(minute, HORIZON - 120) && (i === 0 || urgent[i - 1] < minute)), "Danh sách xe gấp không hợp lệ.");
  const start = typeof raw.scenarioStartIso === "string" ? Date.parse(raw.scenarioStartIso) : NaN;
  requireTrace(Number.isFinite(start) && raw.scenarioStartIso === stationIso(start) && stationIso(start).endsWith("T12:00:00+07:00"),
    "Mốc scenarioStartIso không hợp lệ.");
  const left = validateTraceSide(raw.left, "B0", scenario, raw.seed, incidents.length);
  const right = validateTraceSide(raw.right, "M3a", scenario, raw.seed, incidents.length);
  for (const key of ["baseCommit", "workingTreeDirty", "workingTreeFingerprint", "scenarioHash", "workloadHash", "stationConfigHash", "tariffHash"] as const) {
    requireTrace(left.provenance[key] === right.provenance[key], `Trace không công bằng: ${key} không khớp.`);
  }
  requireTrace(left.provenance.runId !== right.provenance.runId && left.provenance.experimentFingerprint !== right.provenance.experimentFingerprint &&
    left.tariff.verified === right.tariff.verified && left.tariff.source === right.tariff.source &&
    typeof raw.scenarioName === "string" && left.scenarioName === raw.scenarioName && right.scenarioName === raw.scenarioName,
    "Thông tin chung của hai nhánh Battle không nhất quán.");
  const source = expectation?.source ?? left.frames[0]?.sourceKind;
  requireTrace(source === "replay" || source === "recomputed_replay", "Nguồn trace không hợp lệ.");
  if (source === "replay") {
    requireTrace(raw.seed === 42 && raw.revision === 0 && urgent.length === 0 && compareHero(hero, DEFAULT_DEMO_HERO) &&
      sameIncidents(incidents, defaultIncidents(scenario)) &&
      (expectation?.source !== "replay" || expectation.scenarioId === scenario), "Trace đóng gói sai danh tính kịch bản.");
  } else if (expectation?.source === "recomputed_replay") {
    const spec = expectation.spec;
    const expectedHero = spec.hero_override ?? DEFAULT_DEMO_HERO;
    requireTrace(spec.scenario_id === scenario && spec.seed === raw.seed && spec.revision === raw.revision &&
      sameIncidents(incidents, spec.incidents ?? defaultIncidents(scenario)) &&
      JSON.stringify(urgent) === JSON.stringify([...spec.urgent_minutes].sort((a,b) => a-b)) &&
      compareHero(hero, expectedHero),
      "Kết quả replay không khớp kịch bản, revision, Hero, xe gấp hoặc sự cố đã yêu cầu.");
  }

  let layout: SceneLayout;
  try {
    layout = resolveSceneLayout(left.frames[0].bays);
  } catch {
    throw new TraceValidationError("Ánh xạ S9 không hợp lệ.");
  }
  const byMinute = new Map<number, Incident[]>();
  for (const event of incidents) byMinute.set(event.at_minute, [...(byMinute.get(event.at_minute) ?? []), event]);
  let gridLimit = 260;
  const faultedConnectors = new Set<string>();
  const expectedHeroDeadlineIso = stationIso(start + hero.deadline_minute * 60_000);
  const money = [0, 0];
  const previousCost = [0, 0];
  const peakOutput = [0, 0];
  const overLimit = [0, 0];
  const hardViolationEvents = [0, 0];
  const eventIds = [new Set<string>(), new Set<string>()];
  for (let minute = 0; minute <= HORIZON; minute++) {
    const expected = byMinute.get(minute) ?? [];
    for (const incident of expected) {
      if (incident.type === "power_limit_change") gridLimit = incident.new_power_limit_kw!;
      else if (incident.type === "connector_fault") faultedConnectors.add(incident.connector_id!);
      else if (incident.type === "connector_restored") faultedConnectors.delete(incident.connector_id!);
    }
    const l = left.frames[minute];
    const r = right.frames[minute];
    const time = stationIso(start + minute * 60_000);
    for (const [index, frame] of [l, r].entries()) {
      validateFrame(frame, minute, time, source, (index === 0 ? left : right).provenance, layout);
      requireTrace(frame.gridInputLimitKw === gridLimit && frame.cumulativeCostVnd! >= previousCost[index] &&
        Math.abs(frame.cumulativeCostVnd! - money[index]) <= 0.500001,
        `Trần lưới hoặc chi phí tích lũy lệch dữ kiện tại phút ${minute}.`);
      for (const bay of frame.bays) {
        requireTrace((bay.status === "fault") === faultedConnectors.has(bay.connectorId),
          `Trạng thái lỗi của cổng ${bay.connectorId} tại phút ${minute} không khớp lịch sự cố.`);
      }
      previousCost[index] = frame.cumulativeCostVnd!;
      const observed: Incident[] = [];
      let frameHardViolations = 0;
      for (const event of frame.events) {
        requireTrace(event && typeof event.eventId === "string" && event.eventId && !eventIds[index].has(event.eventId) &&
          eventTypes.has(event.type) && event.occurredAtIso === time &&
          (event.connectorId == null || S9.has(event.connectorId)), "Sự kiện trạm không hợp lệ.");
        eventIds[index].add(event.eventId);
        if (event.type === "hard_limit_violated") {
          requireTrace(
            minute >= 1 &&
              typeof event.detail === "string" &&
              event.detail.trim().length > 0 &&
              Array.isArray(event.violationKinds) &&
              event.violationKinds.length > 0 &&
              event.violationKinds.every((k) => HARD_VIOLATION_KINDS.has(k)) &&
              Array.isArray(event.violationBookingIds) &&
              event.violationBookingIds.every((id) => typeof id === "string"),
            `Sự kiện hard_limit_violated tại phút ${minute} thiếu bằng chứng hợp lệ.`,
          );
          frameHardViolations++;
          requireTrace(frameHardViolations <= 1, `Quá một sự kiện hard_limit_violated tại phút ${minute}.`);
          hardViolationEvents[index]++;
        }
        if (event.type === "power_limit_changed" || event.type === "connector_fault" || event.type === "connector_restored") {
          observed.push({
            at_minute: minute, type: event.type === "power_limit_changed" ? "power_limit_change" : event.type,
            connector_id: event.connectorId, new_power_limit_kw: event.newPowerLimitKw,
          });
        }
      }
      requireTrace(sameIncidents(observed, expected), `Sự cố tại phút ${minute} không khớp sự kiện runner.`);
      const heroMatches = frame.vehicles.filter((vehicle) => vehicle.isHero || vehicle.bookingId === "demo-hero");
      requireTrace(heroMatches.length <= 1, `Trùng xe Hero tại phút ${minute}.`);
      const heroVehicle = heroMatches[0];
      if (heroVehicle) requireTrace(
        heroVehicle.isHero === true &&
        heroVehicle.bookingId === "demo-hero" &&
        minute >= hero.arrival_minute &&
        (heroVehicle.sourceBookingId ?? null) === (hero.source_booking_id ?? null) && heroVehicle.vehicleModel === hero.vehicle_model &&
        heroVehicle.displayName === hero.display_name && heroVehicle.zone === hero.zone && heroVehicle.socTargetPct === hero.soc_target &&
        heroVehicle.deadlineIso === expectedHeroDeadlineIso,
        "Dữ liệu xe Hero lệch cam kết.");
      if (minute === hero.arrival_minute) requireTrace(heroVehicle?.socNowPct === hero.soc_now, "Trace thiếu xe Hero tại giờ đến.");
      for (const arrival of urgent) if (minute === arrival) requireTrace(frame.vehicles.some((vehicle) =>
        vehicle.bookingId === `demo-urgent-${arrival}` && !vehicle.isHero), "Trace thiếu xe gấp đã yêu cầu.");
      if (minute < HORIZON) {
        money[index] += frame.gridInputKw / 60 * frame.tariffPriceVndPerKwh!;
        peakOutput[index] = Math.max(peakOutput[index], frame.gridOutputKw!);
        if (frame.gridInputKw > gridLimit + 1e-6) overLimit[index]++;
      }
    }
    requireTrace(l.tariffBand === r.tariffBand && l.tariffPriceVndPerKwh === r.tariffPriceVndPerKwh, "Hai policy có biểu giá khác nhau.");
  }
  for (const [index, side] of [left, right].entries()) {
    const kpi = side.finalKpis;
    requireTrace(
      kpi.energyCostVnd === side.frames[HORIZON].cumulativeCostVnd &&
      kpi.powerLimitViolations === overLimit[index] &&
      Math.abs(kpi.peakLoadKw - peakOutput[index]) <= 0.000501 &&
      (kpi.appliedConstraintViolations === 0
        ? hardViolationEvents[index] === 0
        : hardViolationEvents[index] >= 1 && hardViolationEvents[index] <= kpi.appliedConstraintViolations),
      "KPI cuối ngày lệch bằng chứng trace.");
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
  const validated = validateBattleBundle(decoded, { source: "replay", scenarioId });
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
  const session = getDemoRoleSession("operator");
  const generation = session?.token === operatorToken ? session.generation : undefined;
  let res: Response;
  try {
    res = await demoFetch(`${API_URL}${API_PREFIX}/demo/replay`, {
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
    clearDemoRoleIfCurrent("operator", generation);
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
  return validateBattleBundle(body, { source: "recomputed_replay", spec });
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
  if (activeCount >= 8) return 7;
  if (activeCount >= 1) return 12;
  return 30;
}

function vehicleFactBubble(vehicle: DemoVehicleState, prevVehicle: DemoVehicleState | undefined, faultBayIds: Set<string>): ThoughtBubble {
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
    parts.push(
      `Trạm rảnh lúc ${formatStationClock(snap.stationNowIso, snap.timezone)}${band}`,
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
