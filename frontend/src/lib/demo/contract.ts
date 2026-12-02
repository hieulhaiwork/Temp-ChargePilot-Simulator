/**
 * Hợp đồng dữ liệu v2.1 cho ChargePilot 3D Digital Twin & Battle Mode (/demo).
 *
 * Dùng cấu hình S9 (9 đầu nối: 3 trụ AC × 1 cổng + 3 trụ DC × 2 cổng; trần lưới 260 kW)
 * và tách biệt rạch ròi:
 *   - Chiếm dụng cổng vật lý (`occupiedBookingId`) vs cấp điện (`powerKw`)
 *   - `plugged_throttled` (đang sạc giảm công suất, powerKw > 0) vs `plugged_paused` (tạm ngưng, 0 kW)
 *     vs `plugged_finished` (đã đủ pin nhưng vẫn chiếm cổng, 0 kW).
 */

export type LiveConnectorId =
  | "AC-01-1"
  | "AC-02-1"
  | "AC-03-1"
  | "DC-01-1"
  | "DC-01-2"
  | "DC-02-1"
  | "DC-02-2"
  | "DC-03-1"
  | "DC-03-2";

export type SceneBayId =
  | "AC-01"
  | "AC-02"
  | "AC-03"
  | "DC-01-A"
  | "DC-01-B"
  | "DC-02-A"
  | "DC-02-B"
  | "DC-03-A"
  | "DC-03-B";

export type ConnectorStatus = "idle" | "charging" | "throttled" | "finished" | "fault";
export type VehicleModelCode = "VF3" | "VF8_NEW_2026" | "VF9_123";
export type DataSourceKind = "mock_g1" | "replay" | "live";

export type VehiclePhysicalState =
  | "queued"
  | "driving_in"
  | "plugged_charging"
  | "plugged_throttled" // Đang sạc nhưng bị giới hạn công suất (0 < powerKw < max)
  | "plugged_paused" // Đang cắm sạc nhưng tạm ngừng cấp điện (0 kW)
  | "plugged_finished" // Đã đạt SOC mục tiêu (0 kW) nhưng VẪN chiếm cổng
  | "driving_out";

export const CONNECTOR_TO_SCENE_BAY: Record<LiveConnectorId, SceneBayId> = {
  "AC-01-1": "AC-01",
  "AC-02-1": "AC-02",
  "AC-03-1": "AC-03",
  "DC-01-1": "DC-01-A",
  "DC-01-2": "DC-01-B",
  "DC-02-1": "DC-02-A",
  "DC-02-2": "DC-02-B",
  "DC-03-1": "DC-03-A",
  "DC-03-2": "DC-03-B",
};

export const SCENE_BAY_TO_CONNECTOR: Record<SceneBayId, LiveConnectorId> = {
  "AC-01": "AC-01-1",
  "AC-02": "AC-02-1",
  "AC-03": "AC-03-1",
  "DC-01-A": "DC-01-1",
  "DC-01-B": "DC-01-2",
  "DC-02-A": "DC-02-1",
  "DC-02-B": "DC-02-2",
  "DC-03-A": "DC-03-1",
  "DC-03-B": "DC-03-2",
};

export const LIVE_CONNECTOR_IDS: readonly LiveConnectorId[] = [
  "AC-01-1",
  "AC-02-1",
  "AC-03-1",
  "DC-01-1",
  "DC-01-2",
  "DC-02-1",
  "DC-02-2",
  "DC-03-1",
  "DC-03-2",
] as const;

export interface DemoBayState {
  connectorId: LiveConnectorId;
  sceneBayId: SceneBayId;
  zone: "AC" | "DC";
  status: ConnectorStatus;
  /** ID xe đang chiếm dụng vật lý cổng này (null chỉ khi cổng thực sự trống). 0 kW ≠ cổng trống! */
  occupiedBookingId: string | null;
  powerKw: number;
  maxPowerKw: number; // 11 (AC) hoặc 60 (DC)
}

export interface DemoVehicleState {
  bookingId: string;
  residentId: string;
  isHero: boolean;
  displayName: string;
  vehicleModel: VehicleModelCode;
  paintHex: number;
  zone: "AC" | "DC";
  connectorId: LiveConnectorId | null;
  physicalState: VehiclePhysicalState;
  socNowPct: number;
  socTargetPct: number;
  powerKw: number;
  deadlineIso: string;
  atRisk: boolean;
}

export interface DemoEventRecord {
  eventId: string;
  type:
    | "vehicle_arrived"
    | "vehicle_departed"
    | "charge_completed"
    | "connector_fault"
    | "connector_restored"
    | "power_limit_changed"
    | "hard_limit_violated";
  occurredAtIso: string;
  connectorId?: LiveConnectorId | null;
  bookingId?: string | null;
  newPowerLimitKw?: number | null;
  detail?: string;
}

export interface DemoWorldSnapshot {
  sourceKind: DataSourceKind;
  sourceLabel: string;
  scenarioId?: string;
  policyId: string; // Không hardcode M3a: nhận động B0 | M2b | M3a | M3b
  minuteIndex: number;
  stationNowIso: string;
  gridInputKw: number;
  gridInputLimitKw: number;
  utilizationPct: number;
  bays: DemoBayState[];
  queueBookingIds: string[];
  vehicles: DemoVehicleState[];
  events: DemoEventRecord[];
}

export interface TraceProvenance {
  runId: string;
  gitCommit: string;
  policyId: string;
  policyVersion: string;
  scenarioId: string;
  scenarioHash: string;
  workloadHash: string;
  experimentFingerprint: string;
  incidents: {
    planned: number;
    applied: number;
    skipped: number;
  };
}

export interface DemoKpiSummaryV2 {
  onTimeRate: number; // MT1
  waitMeanMinutes: number; // MT2
  waitP90Minutes: number; // MT2
  energyCostVnd: number; // MT3
  deliveredEnergyKwh: number;
  powerLimitViolations: number; // MT4
  appliedConstraintViolations: number;
  replanP95Seconds: number | null; // MT5
  blockedCommands: number; // MT6
  serviceRate: number;
  unmetEnergyKwh: number;
  peakLoadKw: number;
  servedCount: number;
  onTimeCount: number;
  totalFeasibleCount: number;
}

export interface ReplayTraceBundle {
  schemaVersion: "1";
  provenance: TraceProvenance;
  scenarioName: string;
  seed: number;
  stepMinutes: 1;
  keyEventMinutes: number[];
  frames: DemoWorldSnapshot[]; // 1.441 snapshot cho 1.440 bước (bao gồm frame cuối)
  finalKpis: DemoKpiSummaryV2;
}

export interface BattleComparisonBundle {
  scenarioId: string;
  scenarioName: string;
  seed: number;
  left: ReplayTraceBundle;
  right: ReplayTraceBundle;
}
