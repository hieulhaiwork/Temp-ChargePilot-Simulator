"use client";

import { resolveSceneLayout, type SceneLayout } from "@/components/demo/engine/sceneLayout";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type {
  ConnectorStatus,
  DemoBayState,
  DemoEventRecord,
  DemoVehicleState,
  DemoWorldSnapshot,
  SceneBayId,
  VehicleModelCode,
  VehiclePhysicalState,
  Zone,
} from "@/lib/demo/contract";
import { clearDemoRoleSession, getDemoApiClient, getDemoRoleSession } from "@/lib/demo/demoSessionStore";
import { enrichFrameWithFacts } from "@/lib/demo/replayAdapter";
import { API_URL, WS_URL } from "@/lib/env";
import { ReconnectingSocket, type SocketLike, type SocketStatus } from "@/lib/ws/client";
import type { WsMessage } from "@/lib/ws/types";

type StationOverview = components["schemas"]["StationOverview"];
type Booking = components["schemas"]["Booking"];
type StationEvent = components["schemas"]["StationEvent"];
type IncidentPayload = components["schemas"]["Incident"];

const CONNECTOR_TOPOLOGY: Record<string, { cabinetId: string; sceneBayId: SceneBayId; zone: Zone }> = {
  "AC-01-1": { cabinetId: "AC-01", sceneBayId: "AC-01", zone: "AC" },
  "AC-02-1": { cabinetId: "AC-02", sceneBayId: "AC-02", zone: "AC" },
  "AC-03-1": { cabinetId: "AC-03", sceneBayId: "AC-03", zone: "AC" },
  "DC-01-1": { cabinetId: "DC-01", sceneBayId: "DC-01-A", zone: "DC" },
  "DC-01-2": { cabinetId: "DC-01", sceneBayId: "DC-01-B", zone: "DC" },
  "DC-02-1": { cabinetId: "DC-02", sceneBayId: "DC-02-A", zone: "DC" },
  "DC-02-2": { cabinetId: "DC-02", sceneBayId: "DC-02-B", zone: "DC" },
  "DC-03-1": { cabinetId: "DC-03", sceneBayId: "DC-03-A", zone: "DC" },
  "DC-03-2": { cabinetId: "DC-03", sceneBayId: "DC-03-B", zone: "DC" },
};

const PAINTS = [0x526b83, 0xbc694c, 0x739c66, 0xe4d5af, 0x4d7180, 0xd4d9de];
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);

export function isLocalDemoBackendUrl(rawUrl: string = API_URL): boolean {
  try {
    const parsed = new URL(rawUrl);
    return LOCAL_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

function stableOrdinal(id: string): number {
  let acc = 0;
  for (let i = 0; i < id.length; i++) {
    acc = (acc * 31 + id.charCodeAt(i)) >>> 0;
  }
  return acc;
}

function toSceneVehicleModel(model: string): VehicleModelCode {
  if (model === "VF3" || model === "VF8_NEW_2026" || model === "VF9_123") return model;
  return "VF8_NEW_2026";
}

export function mapLiveOverviewToSnapshot(
  overview: StationOverview,
  bookings: readonly Booking[],
  recentEvents: readonly StationEvent[],
  opts: {
    socketStatus: SocketStatus;
    policyId?: string;
    timezone?: string;
  },
): { snapshot: DemoWorldSnapshot; layout: SceneLayout } {
  const bookingsById = new Map(bookings.map((b) => [b.booking_id, b]));
  const atRiskSet = new Set(overview.at_risk_booking_ids ?? []);
  const timezone = opts.timezone ?? "Asia/Ho_Chi_Minh";

  const bays: DemoBayState[] = overview.state.connectors.map((conn) => {
    const meta = CONNECTOR_TOPOLOGY[conn.connector_id];
    if (!meta) {
      throw new Error(`Đầu nối live chưa có ánh xạ 3D: ${conn.connector_id}`);
    }
    const status: ConnectorStatus =
      conn.status === "throttled" && conn.power_kw === 0 ? "paused" : (conn.status as ConnectorStatus);
    return {
      connectorId: conn.connector_id,
      cabinetId: meta.cabinetId,
      sceneBayId: meta.sceneBayId,
      zone: meta.zone,
      maxPowerKw: conn.max_power_kw,
      status,
      occupiedBookingId: conn.booking_id ?? null,
      powerKw: conn.power_kw,
    };
  });

  const bayById = new Map(bays.map((b) => [b.connectorId, b]));
  const vehicles: DemoVehicleState[] = (overview.state.sessions ?? []).map((session) => {
    const booking = bookingsById.get(session.booking_id);
    const bay = session.connector_id ? bayById.get(session.connector_id) : undefined;
    let physicalState: VehiclePhysicalState = bay ? (`plugged_${bay.status}` as VehiclePhysicalState) : "queued";
    if ((physicalState as string) === "plugged_fault") {
      physicalState = "plugged_paused";
    }
    const socStart = booking?.request.soc_now ?? 20;
    const socTarget = booking?.request.soc_target ?? 80;
    const gridTotal = Math.max(1e-6, booking?.energy.grid_energy_kwh ?? 20);
    const ratio = Math.min(1, Math.max(0, (session.delivered_grid_kwh ?? 0) / gridTotal));
    const socNowPct = Math.min(100, Math.max(0, socStart + (socTarget - socStart) * ratio));
    const rawModel = booking?.request.vehicle_model ?? "VF8_NEW_2026";
    const ord = stableOrdinal(session.booking_id);

    return {
      bookingId: session.booking_id,
      sourceBookingId: session.booking_id,
      isHero: false,
      displayName: rawModel === "DEMO-60" ? `${session.booking_id} (DEMO-60)` : session.booking_id,
      vehicleModel: toSceneVehicleModel(rawModel),
      paintHex: PAINTS[ord % PAINTS.length],
      zone: booking?.request.zone === "DC" ? "DC" : "AC",
      connectorId: session.connector_id ?? null,
      physicalState,
      socNowPct,
      socTargetPct: socTarget,
      powerKw: bay?.powerKw ?? 0,
      deadlineIso: booking?.request.deadline ?? overview.state.timestamp,
      atRisk: atRiskSet.has(session.booking_id),
    };
  });

  const events: DemoEventRecord[] = recentEvents.map((ev) => ({
    eventId: ev.event_id ?? `${ev.type}-${ev.occurred_at}`,
    type: ev.type,
    occurredAtIso: ev.occurred_at,
    connectorId: ev.connector_id ?? null,
    bookingId: ev.booking_id ?? null,
    newPowerLimitKw: ev.new_power_limit_kw ?? null,
    detail: ev.detail ?? "",
    violationKinds: ev.violation_kinds ?? [],
    violationBookingIds: ev.violation_booking_ids ?? [],
  }));

  const gridOutputKw = bays.reduce((sum, b) => sum + b.powerKw, 0);
  const gridInputKw = overview.grid_input_kw ?? gridOutputKw;
  const gridInputLimitKw = overview.grid_input_limit_kw ?? overview.power_limit_kw;
  const label =
    opts.socketStatus === "open"
      ? "LIVE · Trạm demo biệt lập"
      : opts.socketStatus === "reconnecting"
        ? "LIVE · Đang kết nối lại WS…"
        : "LIVE · Đang đồng bộ REST…";

  const snapshot: DemoWorldSnapshot = {
    sourceKind: "live",
    sourceLabel: label,
    profileId: bays.length === 4 ? "CANONICAL" : `LIVE-${bays.length}`,
    scenarioId: "live_station",
    policyId: opts.policyId ?? "LIVE",
    timezone,
    minuteIndex: overview.state.schedule_version,
    stationNowIso: overview.state.timestamp,
    gridInputKw,
    gridOutputKw,
    gridInputLimitKw,
    bays,
    queueBookingIds: [...(overview.state.queue ?? [])],
    vehicles,
    events,
  };

  return { snapshot, layout: resolveSceneLayout(bays) };
}

export interface LiveAdapterCallbacks {
  onSnapshot: (snapshot: DemoWorldSnapshot, layout: SceneLayout, overview: StationOverview) => void;
  onStatus: (status: SocketStatus, detail?: string) => void;
  onError: (message: string) => void;
}

export class DemoLiveAdapter {
  private socket: ReconnectingSocket | null = null;
  private overview: StationOverview | null = null;
  private bookings: Booking[] = [];
  private events: StationEvent[] = [];
  private prevSnapshot: DemoWorldSnapshot | null = null;
  private socketStatus: SocketStatus = "idle";
  private disposed = false;

  constructor(
    private readonly callbacks: LiveAdapterCallbacks,
    private readonly createSocket?: (url: string) => SocketLike,
  ) {}

  public async start(): Promise<void> {
    if (!isLocalDemoBackendUrl(API_URL)) {
      const msg = "Chế độ LIVE chỉ được phép kết nối backend local (localhost / 127.0.0.1), cấm trỏ production.";
      this.callbacks.onError(msg);
      throw new Error(msg);
    }
    const opSession = getDemoRoleSession("operator");
    if (!opSession) {
      const msg = "Cần đăng nhập tài khoản Ban quản lý (Operator) để mở chế độ LIVE.";
      this.callbacks.onError(msg);
      throw new Error(msg);
    }

    await this.refreshRest();
    if (this.disposed) return;

    this.socket = new ReconnectingSocket({
      url: `${WS_URL}/api/v1/ws/operator`,
      getToken: () => getDemoRoleSession("operator")?.token ?? null,
      createSocket: this.createSocket,
      onStatus: (status, detail) => {
        if (this.disposed) return;
        this.socketStatus = status;
        if (status === "unauthorized" || status === "forbidden") {
          clearDemoRoleSession("operator");
          this.callbacks.onError("Phiên Operator đã hết hạn hoặc không hợp lệ — đã ngắt trạng thái LIVE.");
        }
        this.callbacks.onStatus(status, detail);
        this.emitCurrent();
      },
      onReconnect: () => {
        void this.refreshRest();
      },
      onMessage: (msg: WsMessage) => {
        if (this.disposed) return;
        if (msg.type === "station_snapshot") {
          this.overview = msg.payload;
          this.emitCurrent();
        } else if (msg.type === "event") {
          this.events = [msg.payload, ...this.events].slice(0, 20);
          this.emitCurrent();
          void this.refreshRest();
        } else if (msg.type === "schedule_changed") {
          void this.refreshRest();
        }
      },
    });
    this.socket.start();
  }

  public async refreshRest(): Promise<void> {
    if (this.disposed) return;
    const client = getDemoApiClient("operator");
    try {
      const [station, bookingList, eventList] = await Promise.all([
        unwrap(client.GET("/api/v1/operator/station")),
        unwrap(client.GET("/api/v1/operator/bookings")),
        unwrap(client.GET("/api/v1/operator/events", { params: { query: { limit: 20 } } })),
      ]);
      if (this.disposed) return;
      this.overview = station;
      this.bookings = bookingList;
      this.events = eventList;
      this.emitCurrent();
    } catch (err) {
      if (this.disposed) return;
      this.callbacks.onError(err instanceof Error ? err.message : "Không đọc được dữ liệu trạm LIVE.");
    }
  }

  private emitCurrent(): void {
    if (!this.overview) return;
    try {
      const { snapshot, layout } = mapLiveOverviewToSnapshot(this.overview, this.bookings, this.events, {
        socketStatus: this.socketStatus,
      });
      const enriched = enrichFrameWithFacts(this.prevSnapshot, snapshot);
      this.prevSnapshot = enriched;
      this.callbacks.onSnapshot(enriched, layout, this.overview);
    } catch (err) {
      this.callbacks.onError(err instanceof Error ? err.message : "Dữ liệu LIVE không khớp ánh xạ 3D.");
    }
  }

  public stop(): void {
    this.disposed = true;
    this.socket?.stop();
    this.socket = null;
  }
}

export async function injectLiveDemoIncident(incident: IncidentPayload): Promise<void> {
  if (!isLocalDemoBackendUrl(API_URL)) {
    throw new Error("Chỉ được phép bơm sự cố trên backend local biệt lập.");
  }
  if (!getDemoRoleSession("operator")) {
    throw new Error("Cần đăng nhập Operator để bơm sự cố vào trạm LIVE.");
  }
  await unwrap(getDemoApiClient("operator").POST("/api/v1/simulation/incidents", { body: incident }));
}
