"use client";

import { indexSnapshot, resolveSceneLayout, type SceneLayout } from "@/components/station/engine/sceneLayout";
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
} from "@/lib/interactive/contract";
import { verifyDemoBackend } from "@/lib/interactive/connection";
import { clearDemoRoleIfCurrent, getDemoApiClient, getDemoRoleSession } from "@/lib/interactive/sessionStore";
import { enrichFrameWithFacts } from "@/lib/interactive/formatters";
import { ReconnectingSocket, type SocketLike, type SocketStatus } from "@/lib/ws/client";
import type { WsMessage } from "@/lib/ws/types";

type StationOverview = components["schemas"]["StationOverview"];
type StationConfig = components["schemas"]["StationConfig"];
type Booking = components["schemas"]["Booking"];
type StationEvent = components["schemas"]["StationEvent"];

const PAINTS = [0x526b83, 0xbc694c, 0x739c66, 0xe4d5af, 0x4d7180, 0xd4d9de];

function stableOrdinal(id: string): number {
  let acc = 0;
  for (let i = 0; i < id.length; i++) {
    acc = (acc * 31 + id.charCodeAt(i)) >>> 0;
  }
  return acc;
}

function toSceneVehicleModel(booking: Booking | undefined): VehicleModelCode {
  if (booking?.vehicle_pin) {
    switch (booking.vehicle_pin.visual_asset_key) {
      case "VF3": return "VF3";
      case "VF8": return "VF8_NEW_2026";
      case "VF9": return "VF9_123";
      default: return "GENERIC";
    }
  }
  const legacy = booking?.request.vehicle_model;
  if (legacy === "VF3" || legacy === "VF8_NEW_2026" || legacy === "VF9_123") return legacy;
  return "GENERIC";
}

export function mapLiveOverviewToSnapshot(
  overview: StationOverview,
  bookings: readonly Booking[],
  recentEvents: readonly StationEvent[],
  opts: {
    socketStatus: SocketStatus;
    profileId?: string;
    policyId?: string;
    config: StationConfig;
  },
): { snapshot: DemoWorldSnapshot; layout: SceneLayout } {
  const bookingsById = new Map(bookings.map((b) => [b.booking_id, b]));
  const atRiskSet = new Set(overview.at_risk_booking_ids ?? []);
  const { config } = opts;
  const topology = new Map(config.connectors.map((spec) => [spec.connector_id, spec]));
  if (overview.state.connectors.length !== topology.size || !Number.isFinite(Date.parse(overview.state.timestamp))) {
    throw new Error("Snapshot LIVE không khớp cấu hình trạm.");
  }

  const bays: DemoBayState[] = overview.state.connectors.map((conn) => {
    const spec = topology.get(conn.connector_id);
    if (!spec?.bay_id || !spec.cabinet_id || spec.max_power_kw !== conn.max_power_kw) {
      throw new Error(`Đầu nối live chưa có ánh xạ 3D: ${conn.connector_id}`);
    }
    const status: ConnectorStatus =
      conn.status === "throttled" && conn.power_kw === 0 ? "paused" : (conn.status as ConnectorStatus);
    return {
      connectorId: conn.connector_id,
      cabinetId: spec.cabinet_id,
      sceneBayId: spec.bay_id as SceneBayId,
      zone: spec.zone ?? "AC",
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
    const socTarget = booking?.request.soc_target ?? null;
    const total = booking?.energy.grid_energy_kwh;
    const delivered = session.delivered_grid_kwh;
    const socNowPct = booking && total !== undefined && total > 0 && delivered !== undefined && Number.isFinite(delivered)
      ? booking.request.soc_now + (booking.request.soc_target - booking.request.soc_now) * Math.min(1, Math.max(0, delivered / total))
      : null;
    const rawModel = booking?.request.vehicle_model;
    const visual = toSceneVehicleModel(booking);
    const label = booking?.vehicle_pin?.display_name ?? (rawModel?.startsWith("VINFAST_") ? undefined : rawModel);
    const ord = stableOrdinal(session.booking_id);

    return {
      bookingId: session.booking_id,
      isHero: false,
      displayName: session.booking_id,
      vehicleModel: visual,
      vehicleModelLabel: visual === "GENERIC" ? `${label ?? "Chưa rõ mẫu xe"} · hình minh họa` : label,
      paintHex: PAINTS[ord % PAINTS.length],
      zone: bay?.zone ?? booking?.request.zone ?? null,
      connectorId: session.connector_id ?? null,
      physicalState,
      socNowPct,
      socTargetPct: socTarget,
      socEvidence: socNowPct === null ? "unknown" : "estimated",
      powerKw: bay?.powerKw ?? 0,
      deadlineIso: (booking?.service_class === "best_effort" ? booking.declared_departure_at : booking?.request.deadline) ?? null,
      bookingSource: booking?.source,
      bestEffort: booking?.service_class === "best_effort",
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
  const gridInputKw = overview.grid_input_kw;
  const gridInputLimitKw = overview.grid_input_limit_kw ?? overview.power_limit_kw;
  const interactiveScenario = overview.interactive_scenario ?? undefined;
  const label =
    opts.socketStatus === "open"
      ? "LIVE · Trạm demo biệt lập"
      : opts.socketStatus === "reconnecting"
        ? "LIVE · Đang kết nối lại WS…"
        : "LIVE · Đang đồng bộ REST…";

  const snapshot: DemoWorldSnapshot = {
    sourceKind: "live",
    sourceLabel: label,
    atRiskBookingIds: overview.at_risk_booking_ids ?? [],
    alerts: overview.alerts ?? [],
    energyCostTodayVnd: overview.energy_cost_today_vnd,
    profileId: interactiveScenario?.station_profile_id ?? opts.profileId ?? config.station_id,
    stationId: config.station_id,
    scenarioId: interactiveScenario?.scenario_id ?? "live_station",
    interactiveScenario,
    policyId: interactiveScenario?.policy_id ?? opts.policyId ?? "LIVE",
    timezone: config.timezone ?? "Asia/Ho_Chi_Minh",
    minuteIndex: interactiveScenario?.elapsed_minutes ?? overview.state.schedule_version,
    stationNowIso: overview.state.timestamp,
    gridInputKw,
    gridOutputKw,
    gridInputLimitKw,
    stationGridInputLimitKw: config.grid_input_limit_kw ?? config.power_limit_kw,
    bays,
    queueBookingIds: [...(overview.state.queue ?? [])],
    vehicles,
    events,
  };

  const layout = resolveSceneLayout(bays);
  indexSnapshot(snapshot, layout);
  return { snapshot, layout };
}

export interface LiveAdapterCallbacks {
  onSnapshot: (snapshot: DemoWorldSnapshot, layout: SceneLayout, overview: StationOverview) => void;
  onStatus: (status: SocketStatus, detail?: string) => void;
  onReady?: (ready: boolean) => void;
  onError: (message: string) => void;
}

export class DemoLiveAdapter {
  private socket: ReconnectingSocket | null = null;
  private overview: StationOverview | null = null;
  private config: StationConfig | null = null;
  private bookings: Booking[] = [];
  private events: StationEvent[] = [];
  private prevSnapshot: DemoWorldSnapshot | null = null;
  private socketStatus: SocketStatus = "idle";
  private liveProfile: string | null = null;
  private primaryPolicyId: string | undefined = undefined;
  private actionReady = false;
  private disposed = false;
  private generation?: number;
  private readonly abort = new AbortController();
  private restSequence = 0;

  constructor(
    private readonly callbacks: LiveAdapterCallbacks,
    private readonly createSocket?: (url: string) => SocketLike,
  ) {}

  public get isActionReady(): boolean {
    return this.actionReady;
  }

  private setActionReady(next: boolean): void {
    if (this.actionReady === next) return;
    this.actionReady = next;
    if (this.isCurrent()) this.callbacks.onReady?.(next);
  }

  public async start(): Promise<void> {
    const opSession = getDemoRoleSession("operator");
    if (!opSession) {
      const msg = "Cần đăng nhập tài khoản Ban quản lý (Operator) để mở chế độ LIVE.";
      this.callbacks.onError(msg);
      throw new Error(msg);
    }

    this.generation = opSession.generation;
    this.actionReady = false;
    this.callbacks.onReady?.(false);
    const connection = await verifyDemoBackend(this.abort.signal);
    if (!this.isCurrent()) return;
    this.liveProfile = connection.liveProfile;
    if (connection.runStatus === "completed") {
      await this.showFinalSnapshot();
      return;
    }
    if (connection.runId && connection.runStatus !== "active") throw new Error("Run chưa sẵn sàng.");
    await this.refreshRest(true);
    if (!this.isCurrent()) return;

    this.socket = new ReconnectingSocket({
      url: `${connection.ws}/api/v1/ws/operator`,
      expectedRunId: connection.runId,
      getToken: () => this.isCurrent() ? opSession.token : null,
      createSocket: this.createSocket,
      onStatus: (status, detail) => {
        if (!this.isCurrent()) return;
        if (status === "open") return; // Wait for the server's authenticated station snapshot.
        this.socketStatus = status;
        this.setActionReady(false);
        if (status === "unauthorized" || status === "forbidden") {
          clearDemoRoleIfCurrent("operator", opSession.generation);
          this.callbacks.onError("Phiên Operator đã hết hạn hoặc không hợp lệ — đã ngắt trạng thái LIVE.");
        }
        this.callbacks.onStatus(status, detail);
        if (status === "stale_run") void verifyDemoBackend(this.abort.signal).then((current) => {
          if (this.isCurrent() && current.runId === connection.runId && current.runStatus === "completed") {
            return this.showFinalSnapshot();
          }
        }).catch(() => {});
        if (this.isCurrent() && this.overview) this.emitCurrent();
      },
      onReconnect: () => {
        void this.refreshRest();
      },
      onMessage: (msg: WsMessage) => {
        if (!this.isCurrent()) return;
        if (msg.type === "station_snapshot") {
          const ts = msg.payload?.state ? Date.parse(msg.payload.state.timestamp) : NaN;
          if (!Number.isFinite(ts)) {
            this.handleInvalidWsSnapshot("Snapshot LIVE từ WebSocket không hợp lệ.");
            return;
          }
          if (this.isStaleOverview(msg.payload)) {
            this.handleInvalidWsSnapshot("Snapshot LIVE từ WebSocket cũ hơn trạng thái hiện tại.");
            return;
          }
          const result = this.validateAndEmit(msg.payload, this.bookings, this.events, "open");
          if (result.ok) {
            this.callbacks.onStatus("open");
            this.setActionReady(true);
          } else {
            this.handleInvalidWsSnapshot(result.error);
          }
        } else if (msg.type === "event") {
          const nextEvents = [msg.payload, ...this.events].slice(0, 20);
          if (this.overview) {
            const res = this.validateAndEmit(this.overview, this.bookings, nextEvents, this.socketStatus);
            if (!res.ok) this.callbacks.onError(res.error);
          } else {
            this.events = nextEvents;
          }
          void this.refreshRest();
        } else if (msg.type === "schedule_changed") {
          void this.refreshRest();
        }
      },
    });
    this.socket.start();
  }

  private async showFinalSnapshot() {
    const final = await unwrap(getDemoApiClient("operator").GET("/api/v1/demo/final-station", {
      signal: this.abort.signal,
    }));
    if (!this.isCurrent()) return;
    this.config = final.config;
    this.primaryPolicyId = final.policy_id;
    this.setActionReady(false);
    this.callbacks.onStatus("completed");
    const result = this.validateAndEmit(final.station, final.bookings, final.events, "completed");
    if (!result.ok) this.callbacks.onError(result.error);
  }

  private handleInvalidWsSnapshot(message: string): void {
    this.setActionReady(false);
    if (this.socketStatus === "open") {
      this.socketStatus = "reconnecting";
      this.callbacks.onStatus("reconnecting", message);
    }
    if (this.isCurrent() && this.overview) {
      this.emitCurrent();
    }
    if (this.isCurrent()) this.callbacks.onError(message);
  }

  private isCurrent(): boolean {
    return !this.disposed && this.generation !== undefined && getDemoRoleSession("operator")?.generation === this.generation;
  }

  private isStaleOverview(next: StationOverview): boolean {
    const previous = this.overview?.state;
    const current = next.state;
    if (!previous) return false;
    return Date.parse(current.timestamp) < Date.parse(previous.timestamp) ||
      (Date.parse(current.timestamp) === Date.parse(previous.timestamp) && current.schedule_version < previous.schedule_version);
  }

  public async refreshRest(initial = false): Promise<void> {
    if (!this.isCurrent()) return;
    const sequence = ++this.restSequence;
    const signal = this.abort.signal;
    const client = getDemoApiClient("operator");
    try {
      const [station, bookingList, eventList, config, policyList] = await Promise.all([
        unwrap(client.GET("/api/v1/operator/station", { signal })),
        unwrap(client.GET("/api/v1/operator/bookings", { signal })),
        unwrap(client.GET("/api/v1/operator/events", { params: { query: { limit: 20 } }, signal })),
        this.config ?? unwrap(client.GET("/api/v1/station/config", { signal })),
        this.primaryPolicyId
          ? Promise.resolve(null)
          : client.GET("/api/v1/simulation/policies", { signal }).then((res) => res.data ?? null).catch(() => null),
      ]);
      if (!this.isCurrent() || sequence !== this.restSequence) return;
      this.config = config;
      if (Array.isArray(policyList)) {
        const primary = policyList.find((p) => p && typeof p === "object" && p.primary === true);
        if (primary?.policy_id) this.primaryPolicyId = primary.policy_id;
      }
      const events = new Map([...eventList, ...this.events].map((event) => [event.event_id, event]));
      const mergedEvents = [...events.values()].sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at)).slice(0, 20);
      const candidate = this.overview && this.isStaleOverview(station) ? this.overview : station;
      const result = this.validateAndEmit(candidate, bookingList, mergedEvents, this.socketStatus);
      if (!result.ok) {
        if (initial) throw new Error(result.error);
        this.callbacks.onError(result.error);
      }
    } catch (err) {
      if (initial) throw err;
      if (!this.isCurrent() || sequence !== this.restSequence) return;
      this.callbacks.onError(err instanceof Error ? err.message : "Không đọc được dữ liệu trạm LIVE.");
    }
  }

  private validateAndEmit(
    candidate: StationOverview,
    bookings: readonly Booking[],
    events: readonly StationEvent[],
    status: SocketStatus,
  ): { ok: true } | { ok: false; error: string } {
    if (!this.isCurrent()) return { ok: false, error: "Phiên LIVE đã thay đổi." };
    if (!this.config) return { ok: false, error: "Chưa nhận cấu hình trạm LIVE." };
    try {
      const { snapshot, layout } = mapLiveOverviewToSnapshot(candidate, bookings, events, {
        socketStatus: status,
        profileId: this.liveProfile ?? undefined,
        policyId: this.primaryPolicyId,
        config: this.config,
      });
      const enriched = enrichFrameWithFacts(this.prevSnapshot, snapshot);
      this.overview = candidate;
      this.bookings = [...bookings];
      this.events = [...events];
      this.socketStatus = status;
      this.prevSnapshot = enriched;
      this.callbacks.onSnapshot(enriched, layout, candidate);
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : "Dữ liệu LIVE không khớp ánh xạ 3D." };
    }
  }

  private emitCurrent(): boolean {
    if (!this.overview || !this.isCurrent()) return false;
    const res = this.validateAndEmit(this.overview, this.bookings, this.events, this.socketStatus);
    if (!res.ok) {
      this.callbacks.onError(res.error);
      return false;
    }
    return true;
  }

  public stop(): void {
    this.actionReady = false;
    this.disposed = true;
    this.abort.abort();
    this.socket?.stop();
    this.socket = null;
  }
}

export const LiveStationAdapter = DemoLiveAdapter;
