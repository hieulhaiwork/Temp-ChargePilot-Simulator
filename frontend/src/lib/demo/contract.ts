export type Zone = "AC" | "DC";
export type LiveConnectorId = string;
export type SceneBayId = "AC-01" | "AC-02" | "AC-03" | "DC-01-A" | "DC-01-B" | "DC-02-A" | "DC-02-B" | "DC-03-A" | "DC-03-B";
export type ConnectorStatus = "idle" | "charging" | "throttled" | "paused" | "finished" | "fault";
export type DataSourceKind = "mock_g1" | "replay" | "recomputed_replay" | "live";
export type VehicleModelCode = "VF3" | "VF8_NEW_2026" | "VF9_123";
export type VehiclePhysicalState =
  | "queued"
  | "plugged_charging"
  | "plugged_throttled"
  | "plugged_paused"
  | "plugged_finished";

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
  readonly paintHex: number;
  readonly zone: Zone;
  readonly connectorId: LiveConnectorId | null;
  readonly physicalState: VehiclePhysicalState;
  readonly socNowPct: number;
  readonly socTargetPct: number;
  readonly powerKw: number;
  readonly deadlineIso: string;
  readonly atRisk?: boolean | null;
}

export interface DemoEventRecord {
  readonly eventId: string;
  readonly type: string;
  readonly occurredAtIso: string;
  readonly connectorId?: LiveConnectorId | null;
  readonly bookingId?: string | null;
  readonly newPowerLimitKw?: number | null;
}

export interface DemoWorldSnapshot {
  readonly sourceKind: DataSourceKind;
  readonly sourceLabel: string;
  readonly profileId: string;
  readonly scenarioId: string;
  readonly policyId: string;
  readonly timezone: string;
  readonly minuteIndex: number;
  readonly stationNowIso: string;
  readonly gridInputKw: number;
  readonly gridInputLimitKw: number;
  readonly bays: readonly DemoBayState[];
  readonly queueBookingIds: readonly string[];
  readonly vehicles: readonly DemoVehicleState[];
  readonly events: readonly DemoEventRecord[];
}
