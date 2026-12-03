import type { components } from "@/lib/api/schema";

export type Zone = "AC" | "DC";
export type LiveConnectorId = string;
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
export type ConnectorStatus = "idle" | "charging" | "throttled" | "paused" | "finished" | "fault";
export type DataSourceKind = "mock_g1" | "replay" | "recomputed_replay" | "live" | "battle";
export type VehicleModelCode = string;
export type VehiclePhysicalState =
  | "queued"
  | "plugged_charging"
  | "plugged_throttled"
  | "plugged_paused"
  | "plugged_finished";

export interface ThoughtBubble {
  readonly icon: string;
  readonly label: string;
}

export interface DemoConnector {
  readonly connectorId: LiveConnectorId;
  readonly cabinetId: string;
  readonly sceneBayId: SceneBayId;
  readonly zone: Zone;
  readonly maxPowerKw: number;
}

export interface DemoBayState extends DemoConnector {
  readonly status: ConnectorStatus;
  readonly occupiedBookingId: string | null;
  readonly powerKw: number;
}

export interface DemoVehicleState {
  readonly bookingId: string;
  readonly sourceBookingId?: string | null;
  readonly isHero: boolean;
  readonly displayName: string;
  readonly vehicleModel: VehicleModelCode;
  readonly vehicleModelLabel?: string;
  readonly paintHex: number;
  readonly zone: Zone | null;
  readonly connectorId: LiveConnectorId | null;
  readonly physicalState: VehiclePhysicalState;
  readonly socNowPct: number | null;
  readonly socTargetPct: number | null;
  readonly socEvidence?: "estimated" | "unknown";
  readonly powerKw: number;
  readonly deadlineIso: string | null;
  readonly atRisk?: boolean | null;
  readonly thoughtBubble?: ThoughtBubble | null;
}

export interface DemoEventRecord {
  readonly eventId: string;
  readonly type: string;
  readonly occurredAtIso: string;
  readonly connectorId?: LiveConnectorId | null;
  readonly bookingId?: string | null;
  readonly newPowerLimitKw?: number | null;
  readonly detail?: string;
  readonly violationKinds?: readonly string[];
  readonly violationBookingIds?: readonly string[];
}

export interface DemoWorldSnapshot {
  readonly sourceKind: DataSourceKind;
  readonly sourceLabel: string;
  readonly profileId: string;
  readonly stationId?: string;
  readonly scenarioId: string;
  readonly interactiveScenario?: components["schemas"]["InteractiveScenarioStatus"];
  readonly policyId: string;
  readonly timezone: string;
  readonly minuteIndex: number;
  readonly stationNowIso: string;
  readonly gridInputKw: number;
  readonly gridOutputKw?: number;
  readonly gridInputLimitKw: number;
  readonly stationGridInputLimitKw?: number;
  readonly tariffBand?: string;
  readonly tariffPriceVndPerKwh?: number;
  readonly cumulativeCostVnd?: number | null;
  readonly bays: readonly DemoBayState[];
  readonly queueBookingIds: readonly string[];
  readonly vehicles: readonly DemoVehicleState[];
  readonly events: readonly DemoEventRecord[];
}

export interface DemoTariffMeta {
  readonly verified: boolean;
  readonly source: string;
}

export interface DemoIncidentCounts {
  readonly planned: number;
  readonly applied: number;
  readonly skipped: number;
}

export interface TraceProvenance {
  readonly runId: string;
  readonly baseCommit: string;
  readonly workingTreeDirty: boolean;
  readonly workingTreeFingerprint: string | null;
  readonly policyId: string;
  readonly policyVersion: string;
  readonly policyDescription: string;
  readonly profileId: string;
  readonly scenarioId: string;
  readonly seed: number;
  readonly scenarioHash: string;
  readonly workloadHash: string;
  readonly stationConfigHash: string;
  readonly tariffHash: string;
  readonly experimentFingerprint: string;
  readonly incidents: DemoIncidentCounts;
  readonly horizonMinutes: number;
  readonly stepMinutes: number;
}

export interface DemoKpiSummaryV2 {
  readonly onTimeRate: number;
  readonly waitMeanMinutes: number;
  readonly waitP90Minutes: number;
  readonly energyCostVnd: number;
  readonly deliveredEnergyKwh: number;
  readonly powerLimitViolations: number;
  readonly appliedConstraintViolations: number;
  readonly replanP95Seconds: number | null;
  readonly blockedCommands: number;
  readonly serviceRate: number;
  readonly unmetEnergyKwh: number;
  readonly peakLoadKw: number;
  readonly servedCount: number;
  readonly onTimeCount: number;
  readonly totalFeasibleCount: number;
}

export interface DemoKeyEvent {
  readonly minuteIndex: number;
  readonly kind: "tariff" | "incident" | "hero" | "urgent";
  readonly label: string;
}

export interface DemoScheduledIncident {
  readonly at_minute: number;
  readonly type: "power_limit_change" | "connector_fault" | "connector_restored";
  readonly connector_id?: string | null;
  readonly new_power_limit_kw?: number | null;
}

export interface DemoVehicleSpecDto {
  readonly display_name: string;
  readonly vehicle_model: VehicleModelCode;
  readonly zone: Zone;
  readonly mode?: "walk_in" | "reservation" | null;
  readonly soc_now: number;
  readonly soc_target: number;
  readonly arrival_minute: number;
  readonly deadline_minute: number;
  readonly source_booking_id?: string | null;
  readonly consent_max_delay_minutes?: number | null;
  readonly allow_power_reduction?: boolean;
  readonly emergency_curtailment?: boolean;
}

export interface DemoReplaySpecDto {
  readonly scenario_id: "hybrid_evening" | "hybrid_power_drop";
  readonly seed: number;
  readonly revision: number;
  readonly incidents?: readonly DemoScheduledIncident[] | null;
  readonly urgent_minutes: readonly number[];
  readonly hero_override?: DemoVehicleSpecDto | null;
}

export interface DemoTraceBundle {
  readonly schemaVersion: "2";
  readonly scenarioName: string;
  readonly scenarioDescription: string;
  readonly heroBookingId: string | null;
  readonly tariff: DemoTariffMeta;
  readonly provenance: TraceProvenance;
  readonly keyEvents: readonly DemoKeyEvent[];
  readonly keyEventMinutes: readonly number[];
  readonly frames: readonly DemoWorldSnapshot[];
  readonly finalKpis: DemoKpiSummaryV2;
}

export interface BattleKpiBundle {
  readonly scenarioId: string;
  readonly scenarioName: string;
  readonly seed: number;
  readonly left: DemoTraceBundle;
  readonly right: DemoTraceBundle;
}

export interface BattleRunBundle extends BattleKpiBundle {
  readonly sourceKind: "battle";
  readonly stationProfileId: string;
  readonly scenarioDescription: string;
  readonly scenarioStartIso: string;
  readonly horizonMinutes: number;
  readonly incidents: readonly DemoScheduledIncident[];
}

export interface BattleComparisonBundle extends BattleKpiBundle {
  readonly scenarioId: "hybrid_evening" | "hybrid_power_drop";
  readonly scenarioStartIso: string;
  readonly revision: number;
  readonly urgentMinutes: readonly number[];
  readonly hero: DemoVehicleSpecDto;
  readonly incidents: readonly DemoScheduledIncident[];
}
