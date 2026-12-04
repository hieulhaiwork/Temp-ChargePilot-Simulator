import { afterEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/lib/api/schema";
import {
  clearDemoRoleSession,
  getDemoRoleSession,
  resetAllDemoSessions,
  setDemoRoleSession,
} from "@/lib/interactive/sessionStore";
import {
  DemoLiveAdapter,
  mapLiveOverviewToSnapshot,
} from "@/lib/interactive/liveAdapter";
import { getDemoConnection } from "@/lib/interactive/connection";
import type { SocketLike } from "@/lib/ws/client";

import { s9IdleConnectors, s9StationConfig } from "./s9-station-fixture";

type StationOverview = components["schemas"]["StationOverview"];
const config = s9StationConfig as components["schemas"]["StationConfig"];

type Booking = components["schemas"]["Booking"];
type StationEvent = components["schemas"]["StationEvent"];

function makeS9Overview(overrides: Partial<StationOverview> = {}): StationOverview {
  return {
    power_limit_kw: 260,
    grid_input_kw: 41.2,
    grid_input_limit_kw: 260,
    at_risk_booking_ids: ["BK-DC-PAUSED"],
    state: {
      timestamp: "2026-11-23T20:00:00+07:00",
      schedule_version: 7,
      queue: ["BK-QUEUED"],
      connectors: [
        { connector_id: "AC-01-1", zone: "AC", status: "charging", max_power_kw: 11, booking_id: "BK-AC-1", power_kw: 10.5 },
        { connector_id: "AC-02-1", zone: "AC", status: "idle", max_power_kw: 11, booking_id: null, power_kw: 0 },
        { connector_id: "DC-01-1", zone: "DC", status: "throttled", max_power_kw: 60, booking_id: "BK-DC-PAUSED", power_kw: 0 },
        { connector_id: "DC-01-2", zone: "DC", status: "fault", max_power_kw: 60, booking_id: null, power_kw: 0 },
        ...s9IdleConnectors(["AC-01-1", "AC-02-1", "DC-01-1", "DC-01-2"]),
      ],
      sessions: [
        { booking_id: "BK-AC-1", connector_id: "AC-01-1", delivered_grid_kwh: 10, target_energy_kwh: 20, status: "charging" },
        { booking_id: "BK-DC-PAUSED", connector_id: "DC-01-1", delivered_grid_kwh: 5, target_energy_kwh: 20, status: "paused" },
        { booking_id: "BK-QUEUED", connector_id: null, delivered_grid_kwh: 0 },
      ],
    },
    ...overrides,
  } as unknown as StationOverview;
}

function makeBookings(): Booking[] {
  return [
    {
      booking_id: "BK-AC-1",
      resident_id: "res-1",
      status: "charging",
      connector_id: "AC-01-1",
      planned_start: "2026-11-23T19:30:00+07:00",
      planned_end: "2026-11-24T06:00:00+07:00",
      estimated_cost_vnd: 50000,
      schedule_version: 7,
      created_at: "2026-11-23T19:00:00+07:00",
      max_charge_power_kw: 11,
      consent: { max_start_delay_minutes: 60, allow_power_reduction: true, emergency_curtailment: true },
      energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 19, grid_energy_kwh: 20, efficiency: 0.95 },
      request: {
        vehicle_model: "VF8_NEW_2026",
        soc_now: 30,
        soc_target: 80,
        arrival_time: "2026-11-23T19:30:00+07:00",
        deadline: "2026-11-24T06:00:00+07:00",
        mode: "reservation",
        zone: "AC",
      },
    },
    {
      booking_id: "BK-DC-PAUSED",
      resident_id: "res-2",
      status: "paused",
      connector_id: "DC-01-1",
      planned_start: "2026-11-23T19:40:00+07:00",
      planned_end: "2026-11-23T21:00:00+07:00",
      estimated_cost_vnd: 75000,
      schedule_version: 7,
      created_at: "2026-11-23T19:10:00+07:00",
      max_charge_power_kw: 60,
      consent: { max_start_delay_minutes: 15, allow_power_reduction: true, emergency_curtailment: false },
      energy: { vehicle_model: "VF9_123", soc_now: 20, soc_target: 80, battery_energy_kwh: 19, grid_energy_kwh: 20, efficiency: 0.95 },
      request: {
        vehicle_model: "VF9_123",
        soc_now: 20,
        soc_target: 80,
        arrival_time: "2026-11-23T19:40:00+07:00",
        deadline: "2026-11-23T21:00:00+07:00",
        mode: "walk_in",
        zone: "DC",
      },
    },
  ] as Booking[];
}

function makeEvents(): StationEvent[] {
  return [
    {
      event_id: "evt-1",
      type: "power_limit_changed",
      occurred_at: "2026-11-23T19:55:00+07:00",
      connector_id: null,
      booking_id: null,
      new_power_limit_kw: 70,
      detail: "Giảm trần nguồn xuống 70 kW",
      violation_kinds: [],
      violation_booking_ids: [],
    },
  ] as StationEvent[];
}

function fakeSocketFactory() {
  const created: (SocketLike & { sent: string[] })[] = [];
  const createSocket = (): SocketLike => {
    const sent: string[] = [];
    const sock: SocketLike & { sent: string[] } = {
      sent,
      onopen: null,
      onmessage: null,
      onclose: null,
      onerror: null,
      send: (data: string) => {
        sent.push(data);
      },
      close: vi.fn(),
    };
    created.push(sock);
    return sock;
  };
  return { created, createSocket };
}

afterEach(() => {
  resetAllDemoSessions();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Demo LiveAdapter (G5)", () => {
  it("uses the pinned visual asset and display label independently of the canonical identity", () => {
    const bookings = makeBookings();
    const index = bookings.findIndex((booking) => booking.booking_id === "BK-AC-1");
    const booking = bookings[index];
    bookings[index] = {
      ...booking,
      request: { ...booking.request, vehicle_model: "VINFAST_VF8_P002" },
      vehicle_pin: {
        run_id: "g72", model_id: "vf8-model", model_revision_id: "vf8-revision",
        vehicle_model: "VINFAST_VF8_P002", display_name: "VinFast VF 8", visual_asset_key: "VF8",
        usable_capacity_kwh: 60.13, effective_efficiency: 0.98, content_hash: "a".repeat(64),
      },
    };
    const options = { socketStatus: "open" as const, config };
    const map = () => mapLiveOverviewToSnapshot(makeS9Overview(), bookings, [], options)
      .snapshot.vehicles.find((vehicle) => vehicle.bookingId === booking.booking_id);
    expect(map()).toMatchObject({ vehicleModel: "VF8_NEW_2026", vehicleModelLabel: "VinFast VF 8" });
    bookings[index] = { ...bookings[index], vehicle_pin: null };
    expect(map()).toMatchObject({ vehicleModel: "GENERIC", vehicleModelLabel: "Chưa rõ mẫu xe · hình minh họa" });
  });

  it("allows only loopback localhost URLs for isolated live demo", () => {
    expect(getDemoConnection("http://localhost:8000", "ws://localhost:8000")).toBeTruthy();
    expect(getDemoConnection("http://127.0.0.1:8000", "ws://127.0.0.1:8000")).toBeTruthy();
    expect(getDemoConnection("http://[::1]:8000", "ws://[::1]:8000")).toBeTruthy();
    expect(getDemoConnection("https://api.example.invalid", "wss://api.example.invalid")).toBeNull();
    expect(getDemoConnection("http://localhost:8000", "wss://remote.example.invalid")).toBeNull();
    expect(getDemoConnection("http://localhost:8000", "ws://localhost:8001")).toBeNull();
    expect(getDemoConnection("http://localhost:8000", "wss://localhost:8000")).toBeNull();
    expect(getDemoConnection("http://user:pw@localhost:8000", "ws://localhost:8000")).toBeNull();
    expect(getDemoConnection("not-a-url", "ws://localhost:8000")).toBeNull();
  });

  it("maps the S9 StationOverview into snapshot & 3D layout and rejects unknown connectors", () => {
    const { snapshot, layout } = mapLiveOverviewToSnapshot(makeS9Overview(), makeBookings(), makeEvents(), {
      socketStatus: "open", profileId: "hybrid_9port", policyId: "M3a", config,
    });

    expect(snapshot.sourceKind).toBe("live");
    expect(snapshot.sourceLabel).toBe("LIVE · Trạm demo biệt lập");
    expect(snapshot.profileId).toBe("hybrid_9port");
    expect(snapshot.stationId).toBe("CP-S9-DEMO");
    expect(snapshot.policyId).toBe("M3a");
    const scenario: components["schemas"]["InteractiveScenarioStatus"] = {
      station_profile_id: "hybrid_9port",
      scenario_id: "typical_day",
      name: "Ngày điển hình · S9",
      policy_id: "B0",
      started_at: "2026-11-23T12:00:00+07:00",
      duration_minutes: 1440,
      elapsed_minutes: 480,
      status: "running",
    };
    const { snapshot: interactive } = mapLiveOverviewToSnapshot(
      makeS9Overview({ interactive_scenario: scenario }), makeBookings(), makeEvents(),
      { socketStatus: "open", policyId: "M3a", config },
    );
    expect(interactive).toMatchObject({
      scenarioId: "typical_day",
      policyId: "B0",
      minuteIndex: 480,
      interactiveScenario: scenario,
      stationNowIso: snapshot.stationNowIso,
    });
    expect(interactive.vehicles).toEqual(snapshot.vehicles);
    expect(interactive.events).toEqual(snapshot.events);
    expect(layout.placements).toHaveLength(6);
    expect(layout.byConnector.size).toBe(9);
    expect(snapshot.stationGridInputLimitKw).toBe(260);
    expect(() => mapLiveOverviewToSnapshot(makeS9Overview(), makeBookings(), [], {
      socketStatus: "open",
      config: { ...config, connectors: config.connectors.map((spec) => (
        spec.connector_id === "AC-01-1" ? { ...spec, bay_id: "UNMAPPED" } : spec
      )) },
    })).toThrow(/UNMAPPED/);


    const pausedBay = snapshot.bays.find((b) => b.connectorId === "DC-01-1");
    expect(pausedBay?.status).toBe("paused");
    const faultBay = snapshot.bays.find((b) => b.connectorId === "DC-01-2");
    expect(faultBay?.status).toBe("fault");

    const vAc = snapshot.vehicles.find((v) => v.bookingId === "BK-AC-1");
    expect(vAc?.socNowPct).toBeCloseTo(55, 5);
    expect(vAc?.socEvidence).toBe("estimated");
    expect(snapshot.vehicles.find((v) => v.bookingId === "BK-QUEUED")).toMatchObject({ socNowPct: null, socTargetPct: null, zone: null, vehicleModelLabel: "Chưa rõ mẫu xe · hình minh họa" });
    expect(vAc?.atRisk).toBe(false);
    const vDc = snapshot.vehicles.find((v) => v.bookingId === "BK-DC-PAUSED");
    expect(vDc?.physicalState).toBe("plugged_paused");
    expect(vDc?.atRisk).toBe(true);
    expect(vDc?.socNowPct).toBeCloseTo(35, 5);

    const badOverview = makeS9Overview();
    badOverview.state.connectors[0].connector_id = "UNKNOWN-99";
    expect(() =>
      mapLiveOverviewToSnapshot(badOverview, [], [], { socketStatus: "open", config }),
    ).toThrow(/UNKNOWN-99/);
  });

  it("refuses LIVE mode without Operator RAM session", async () => {
    clearDemoRoleSession("operator");
    const onError = vi.fn();
    const adapter = new DemoLiveAdapter({
      onSnapshot: vi.fn(),
      onStatus: vi.fn(),
      onError,
    });
    await expect(adapter.start()).rejects.toThrow(/Operator/);
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("never starts a socket when capability or the authenticated initial REST snapshot fails", async () => {
    setDemoRoleSession({ token: "op", role: "operator", userId: "op", displayName: "Operator" });
    for (const capable of [false, true]) {
      const requested: string[] = [];
      vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
        const url = input instanceof Request ? input.url : String(input);
        requested.push(url);
        if (url.endsWith("/demo/capability")) return capable
          ? Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" })
          : Response.json({}, { status: 404 });
        return Response.json({ detail: "unavailable" }, { status: 503 });
      }));
      const { created, createSocket } = fakeSocketFactory();
      const onSnapshot = vi.fn();
      const adapter = new DemoLiveAdapter({ onSnapshot, onStatus: vi.fn(), onError: vi.fn() }, createSocket);
      await expect(adapter.start()).rejects.toThrow();
      expect(created).toHaveLength(0);
      expect(onSnapshot).not.toHaveBeenCalled();
      if (!capable) expect(requested).toEqual([expect.stringContaining("/demo/capability")]);
      adapter.stop();
    }
  });

  it("ignores an older snapshot and an expired socket from a replaced Operator generation", async () => {
    setDemoRoleSession({ token: "old", role: "operator", userId: "op-old", displayName: "Old" });
    const first = makeS9Overview();
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      if (url.endsWith("/station/config")) return Response.json(config);
      if (url.endsWith("/station")) return Response.json(first);
      return Response.json([]);
    }));
    const { created, createSocket } = fakeSocketFactory();
    const onSnapshot = vi.fn();
    const adapter = new DemoLiveAdapter({ onSnapshot, onStatus: vi.fn(), onError: vi.fn() }, createSocket);
    await adapter.start();
    created[0].onopen?.();
    const update = (overview: StationOverview) => created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: overview }) });
    update({ ...first, grid_input_limit_kw: 40, state: { ...first.state, timestamp: "2026-11-23T20:02:00+07:00" } });
    update(first);
    expect(onSnapshot.mock.calls.at(-1)?.[0].gridInputLimitKw).toBe(40);
    setDemoRoleSession({ token: "new", role: "operator", userId: "op-new", displayName: "New" });
    const count = onSnapshot.mock.calls.length;
    update(first);
    created[0].onclose?.({ code: 4401, reason: "expired" });
    expect(onSnapshot).toHaveBeenCalledTimes(count);
    expect(getDemoRoleSession("operator")?.token).toBe("new");
    adapter.stop();
  });

  it("streams REST + WS snapshots, prepends WS events, injects incident, and clears Operator session on 4401", async () => {
    setDemoRoleSession({
      token: "op-live-jwt",
      role: "operator",
      userId: "op-1",
      displayName: "Operator Demo",
    });

    const overview1 = makeS9Overview();
    const overview2 = makeS9Overview({ power_limit_kw: 70, grid_input_limit_kw: 70 });
    let stationCalls = 0;

    const jsonOk = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : input.toString();
      if (url.endsWith("/api/v1/demo/capability")) return jsonOk({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      if (url.endsWith("/station/config")) return jsonOk(config);
      if (url.endsWith("/api/v1/simulation/policies")) {
        return jsonOk([
          { policy_id: "B0", version: "1", dispatch_dc: "fcfs", optimizer_ac: "equal_share", optimizer_dc: "equal_share", coordinator: "fixed_share", description: "B0", frozen: true, primary: false, legacy_strategy: "B0" },
          { policy_id: "custom-v2", version: "2", dispatch_dc: "edf", optimizer_ac: "equal_share", optimizer_dc: "deadline_first", coordinator: "fixed_share", description: "Custom", frozen: false, primary: true, legacy_strategy: null },
        ]);
      }
      if (url.includes("/api/v1/operator/station")) {
        stationCalls += 1;
        return jsonOk(stationCalls === 1 ? overview1 : overview2);
      }
      if (url.includes("/api/v1/operator/bookings")) {
        return jsonOk(makeBookings());
      }
      if (url.includes("/api/v1/operator/events")) {
        return jsonOk(makeEvents());
      }
      if (url.includes("/api/v1/demo/incidents")) {
        const method = init?.method ?? (input instanceof Request ? input.method : "GET");
        const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
        expect(method).toBe("POST");
        expect(headers.get("Authorization")).toBe("Bearer op-live-jwt");
        return new Response(JSON.stringify({ status: "accepted" }), {
          status: 202,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { created, createSocket } = fakeSocketFactory();
    const snapshots: ReturnType<typeof mapLiveOverviewToSnapshot>["snapshot"][] = [];
    const statuses: string[] = [];
    const errors: string[] = [];

    const adapter = new DemoLiveAdapter(
      {
        onSnapshot: (snap) => snapshots.push(snap),
        onStatus: (status) => statuses.push(status),
        onError: (msg) => errors.push(msg),
      },
      createSocket,
    );

    await adapter.start();
    expect(snapshots.length).toBeGreaterThanOrEqual(1);
    expect(snapshots[snapshots.length - 1].profileId).toBe("hybrid_9port");
    expect(snapshots[snapshots.length - 1].stationId).toBe("CP-S9-DEMO");
    expect(snapshots[snapshots.length - 1].policyId).toBe("custom-v2");
    expect(created).toHaveLength(1);

    created[0].onopen?.();
    expect(JSON.parse(created[0].sent[0])).toEqual({ type: "auth", token: "op-live-jwt" });
    expect(statuses).not.toContain("open");

    created[0].onmessage?.({
      data: JSON.stringify({
        type: "station_snapshot",
        payload: overview2,
        sent_at: "2026-11-23T20:01:00+07:00",
      }),
    });
    expect(statuses).toContain("open");
    expect(snapshots[snapshots.length - 1].gridInputLimitKw).toBe(70);

    created[0].onmessage?.({
      data: JSON.stringify({
        type: "event",
        payload: {
          event_id: "evt-ws-2",
          type: "connector_fault",
          occurred_at: "2026-11-23T20:02:00+07:00",
          connector_id: "DC-01-2",
          booking_id: null,
          detail: "Lỗi đầu nối DC-01-2",
        },
        sent_at: "2026-11-23T20:02:00+07:00",
      }),
    });
    expect(snapshots[snapshots.length - 1].events[0]?.eventId).toBe("evt-ws-2");

    // 4401 đóng terminal từ server phải xóa phiên Operator trong RAM và báo lỗi
    created[0].onclose?.({ code: 4401, reason: "Token expired" });
    expect(getDemoRoleSession("operator")).toBeNull();
    expect(errors.some((m) => m.includes("hết hạn"))).toBe(true);

    adapter.stop();
  });

  it("gates actionReady strictly on validated fresh WS station_snapshot and clears readiness on stale, invalid, or reconnect", async () => {
    setDemoRoleSession({
      token: "op-live-ready-jwt",
      role: "operator",
      userId: "op-ready",
      displayName: "Operator Ready",
    });
    const initial = makeS9Overview();
    const stale = makeS9Overview({
      grid_input_limit_kw: 55,
      state: { ...initial.state, timestamp: "2026-11-23T19:59:00+07:00" },
    });
    const freshValid = makeS9Overview({
      grid_input_limit_kw: 88,
      state: { ...initial.state, timestamp: "2026-11-23T20:01:00+07:00", schedule_version: 8 },
    });
    const invalidNewer = makeS9Overview({
      grid_input_limit_kw: 44,
      state: {
        ...freshValid.state,
        timestamp: "2026-11-23T20:02:00+07:00",
        connectors: [
          { ...freshValid.state.connectors[0], connector_id: "BAD-PORT" },
          ...freshValid.state.connectors.slice(1),
        ],
      },
    });
    const reconnectFresh = makeS9Overview({
      grid_input_limit_kw: 260,
      state: { ...initial.state, timestamp: "2026-11-23T20:03:00+07:00", schedule_version: 9 },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : input.toString();
        if (url.endsWith("/api/v1/demo/capability")) {
          return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
        }
        if (url.endsWith("/station/config")) return Response.json(config);
        if (url.includes("/api/v1/operator/station")) return Response.json(initial);
        return Response.json([]);
      }),
    );

    const { created, createSocket } = fakeSocketFactory();
    const readyEvents: boolean[] = [];
    const statuses: string[] = [];
    const errors: string[] = [];
    const snapshots: ReturnType<typeof mapLiveOverviewToSnapshot>["snapshot"][] = [];

    const adapter = new DemoLiveAdapter(
      {
        onSnapshot: (snap) => snapshots.push(snap),
        onStatus: (status) => statuses.push(status),
        onReady: (ready) => readyEvents.push(ready),
        onError: (msg) => errors.push(msg),
      },
      createSocket,
    );

    await adapter.start();
    // Initial REST emits display snapshot, but actionReady MUST stay false before authenticated WS snapshot
    expect(snapshots).toHaveLength(2);
    expect(adapter.isActionReady).toBe(false);
    expect(readyEvents).toEqual([false]);
    expect(statuses).not.toContain("open");

    created[0].onopen?.();
    expect(adapter.isActionReady).toBe(false);

    // Stale WS snapshot (timestamp earlier than REST) is ignored and must not open readiness
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: stale }) });
    expect(adapter.isActionReady).toBe(false);
    expect(statuses).not.toContain("open");

    // Valid fresh WS snapshot enables actionReady
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: freshValid }) });
    expect(adapter.isActionReady).toBe(true);
    expect(readyEvents.at(-1)).toBe(true);
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(88);

    // Invalid newer WS snapshot must NOT overwrite internal valid overview and MUST drop actionReady
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: invalidNewer }) });
    expect(adapter.isActionReady).toBe(false);
    expect(readyEvents.at(-1)).toBe(false);
    expect(errors.at(-1)).toContain("BAD-PORT");
    // Display falls back to last valid overview (88 kW) with non-open label
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(88);
    expect(snapshots.at(-1)?.sourceLabel).toContain("Đang kết nối lại WS");

    // Re-authenticating with a fresh valid snapshot restores readiness; subsequent WS drop clears it
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: reconnectFresh }) });
    expect(adapter.isActionReady).toBe(true);
    created[0].onclose?.({ code: 1006, reason: "network drop" });
    expect(adapter.isActionReady).toBe(false);
    expect(snapshots.at(-1)?.sourceLabel).toContain("Đang kết nối lại WS");

    adapter.stop();
  });

  it("R1/R2: clears readiness on stale WS after ready (older timestamp or lower version), preserves display, recovers on fresh WS, and blocks stale REST rollback", async () => {
    setDemoRoleSession({
      token: "op-r1r2-jwt",
      role: "operator",
      userId: "op-r1r2",
      displayName: "Operator R1R2",
    });
    const base = makeS9Overview();
    const wsFresh1 = makeS9Overview({
      grid_input_limit_kw: 88,
      state: { ...base.state, timestamp: "2026-11-23T20:01:00+07:00", schedule_version: 8 },
    });
    const wsStaleOlderTs = makeS9Overview({
      grid_input_limit_kw: 55,
      state: { ...base.state, timestamp: "2026-11-23T20:00:00+07:00", schedule_version: 7 },
    });
    const wsFresh2 = makeS9Overview({
      grid_input_limit_kw: 92,
      state: { ...base.state, timestamp: "2026-11-23T20:02:00+07:00", schedule_version: 9 },
    });
    const wsStaleLowerVersion = makeS9Overview({
      grid_input_limit_kw: 60,
      state: { ...base.state, timestamp: "2026-11-23T20:02:00+07:00", schedule_version: 8 },
    });
    const wsFresh3 = makeS9Overview({
      grid_input_limit_kw: 96,
      state: { ...base.state, timestamp: "2026-11-23T20:02:00+07:00", schedule_version: 10 },
    });

    let restStationPayload: StationOverview = base;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : input.toString();
        if (url.endsWith("/api/v1/demo/capability")) {
          return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
        }
        if (url.endsWith("/station/config")) return Response.json(config);
        if (url.includes("/api/v1/operator/station")) return Response.json(restStationPayload);
        return Response.json([]);
      }),
    );

    const { created, createSocket } = fakeSocketFactory();
    const statuses: string[] = [];
    const errors: string[] = [];
    const snapshots: ReturnType<typeof mapLiveOverviewToSnapshot>["snapshot"][] = [];

    const adapter = new DemoLiveAdapter(
      {
        onSnapshot: (snap) => snapshots.push(snap),
        onStatus: (status) => statuses.push(status),
        onError: (msg) => errors.push(msg),
      },
      createSocket,
    );

    await adapter.start();
    created[0].onopen?.();

    // 1. Fresh WS enables readiness
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: wsFresh1 }) });
    expect(adapter.isActionReady).toBe(true);
    expect(statuses.at(-1)).toBe("open");
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(88);

    // 2. Stale WS (older timestamp) while ready MUST clear readiness, preserve last valid display (88 kW), and report error
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: wsStaleOlderTs }) });
    expect(adapter.isActionReady).toBe(false);
    expect(statuses.at(-1)).toBe("reconnecting");
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(88);
    expect(snapshots.at(-1)?.sourceLabel).toContain("Đang kết nối lại WS");
    expect(errors.at(-1)).toContain("cũ hơn");

    // 3. Subsequent valid WS restores readiness
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: wsFresh2 }) });
    expect(adapter.isActionReady).toBe(true);
    expect(statuses.at(-1)).toBe("open");
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(92);

    // 4. Same timestamp but lower schedule_version MUST also clear readiness and preserve 92 kW
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: wsStaleLowerVersion }) });
    expect(adapter.isActionReady).toBe(false);
    expect(statuses.at(-1)).toBe("reconnecting");
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(92);

    // 5. Higher schedule_version at same timestamp restores readiness
    created[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: wsFresh3 }) });
    expect(adapter.isActionReady).toBe(true);
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(96);

    // 6. R2: Stale REST (older timestamp OR same timestamp with lower version) after WS MUST NOT roll back 96 kW
    // even when this.overview did NOT change while refreshRest was in flight
    restStationPayload = wsStaleOlderTs;
    await adapter.refreshRest();
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(96);
    expect(adapter.isActionReady).toBe(true);

    restStationPayload = wsStaleLowerVersion;
    await adapter.refreshRest();
    expect(snapshots.at(-1)?.gridInputLimitKw).toBe(96);
    expect(adapter.isActionReady).toBe(true);

    adapter.stop();
  });

  it("maps a dynamic non-S9 7-port topology without hardcoded 4-port or S9 assumptions", () => {
    const sevenPortConfig: components["schemas"]["StationConfig"] = {
      ...config,
      station_id: "CP-7PORT-TEST",
      connectors: config.connectors.filter((c) => c.cabinet_id !== "DC-03"),
      cabinets: (config.cabinets ?? []).filter((c) => c.cabinet_id !== "DC-03"),
    };
    const sevenOverview: StationOverview = {
      ...makeS9Overview(),
      state: {
        ...makeS9Overview().state,
        connectors: makeS9Overview().state.connectors.filter((c) => !c.connector_id.startsWith("DC-03-")),
      },
    };
    const { snapshot, layout } = mapLiveOverviewToSnapshot(sevenOverview, makeBookings(), makeEvents(), {
      socketStatus: "open",
      profileId: "additional_7port",
      policyId: "B0",
      config: sevenPortConfig,
    });
    expect(snapshot.profileId).toBe("additional_7port");
    expect(snapshot.stationId).toBe("CP-7PORT-TEST");
    expect(snapshot.policyId).toBe("B0");
    expect(snapshot.bays).toHaveLength(7);
    expect(layout.byConnector.size).toBe(7);
  });
});
