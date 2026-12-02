import { afterEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/lib/api/schema";
import {
  clearDemoRoleSession,
  getDemoRoleSession,
  resetAllDemoSessions,
  setDemoRoleSession,
} from "@/lib/demo/demoSessionStore";
import {
  DemoLiveAdapter,
  injectLiveDemoIncident,
  isLocalDemoBackendUrl,
  mapLiveOverviewToSnapshot,
} from "@/lib/demo/liveAdapter";
import type { SocketLike } from "@/lib/ws/client";

type StationOverview = components["schemas"]["StationOverview"];
type Booking = components["schemas"]["Booking"];
type StationEvent = components["schemas"]["StationEvent"];

function makeCanonicalOverview(overrides: Partial<StationOverview> = {}): StationOverview {
  return {
    power_limit_kw: 106,
    grid_input_kw: 41.2,
    grid_input_limit_kw: 106,
    at_risk_booking_ids: ["BK-DC-PAUSED"],
    state: {
      timestamp: "2026-11-23T20:00:00+07:00",
      schedule_version: 7,
      queue: ["BK-QUEUED"],
      connectors: [
        { connector_id: "AC-01-1", zone: "AC", status: "charging", max_power_kw: 11, booking_id: "BK-AC-1", power_kw: 10.5 },
        { connector_id: "AC-02-1", zone: "AC", status: "available", max_power_kw: 11, booking_id: null, power_kw: 0 },
        { connector_id: "DC-01-1", zone: "DC", status: "throttled", max_power_kw: 60, booking_id: "BK-DC-PAUSED", power_kw: 0 },
        { connector_id: "DC-01-2", zone: "DC", status: "fault", max_power_kw: 60, booking_id: null, power_kw: 0 },
      ],
      sessions: [
        { booking_id: "BK-AC-1", connector_id: "AC-01-1", delivered_grid_kwh: 10, target_energy_kwh: 20, status: "charging" },
        { booking_id: "BK-DC-PAUSED", connector_id: "DC-01-1", delivered_grid_kwh: 5, target_energy_kwh: 20, status: "paused" },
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
  it("allows only loopback localhost URLs for isolated live demo", () => {
    expect(isLocalDemoBackendUrl("http://localhost:8000")).toBe(true);
    expect(isLocalDemoBackendUrl("http://127.0.0.1:8000")).toBe(true);
    expect(isLocalDemoBackendUrl("http://[::1]:8000")).toBe(true);
    expect(isLocalDemoBackendUrl("https://api.chargepilot.vn")).toBe(false);
    expect(isLocalDemoBackendUrl("https://staging.example.com")).toBe(false);
    expect(isLocalDemoBackendUrl("not-a-url")).toBe(false);
  });

  it("maps canonical StationOverview into snapshot & 3D layout and rejects unknown connectors", () => {
    const { snapshot, layout } = mapLiveOverviewToSnapshot(makeCanonicalOverview(), makeBookings(), makeEvents(), {
      socketStatus: "open",
    });

    expect(snapshot.sourceKind).toBe("live");
    expect(snapshot.sourceLabel).toBe("LIVE · Trạm demo biệt lập");
    expect(snapshot.profileId).toBe("CANONICAL");
    expect(layout.placements).toHaveLength(3);
    expect(layout.byConnector.size).toBe(4);

    const pausedBay = snapshot.bays.find((b) => b.connectorId === "DC-01-1");
    expect(pausedBay?.status).toBe("paused");
    const faultBay = snapshot.bays.find((b) => b.connectorId === "DC-01-2");
    expect(faultBay?.status).toBe("fault");

    const vAc = snapshot.vehicles.find((v) => v.bookingId === "BK-AC-1");
    expect(vAc?.socNowPct).toBeCloseTo(55, 5);
    expect(vAc?.atRisk).toBe(false);
    const vDc = snapshot.vehicles.find((v) => v.bookingId === "BK-DC-PAUSED");
    expect(vDc?.physicalState).toBe("plugged_paused");
    expect(vDc?.atRisk).toBe(true);
    expect(vDc?.socNowPct).toBeCloseTo(35, 5);

    const badOverview = makeCanonicalOverview();
    badOverview.state.connectors[0].connector_id = "UNKNOWN-99";
    expect(() =>
      mapLiveOverviewToSnapshot(badOverview, [], [], { socketStatus: "open" }),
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
    await expect(injectLiveDemoIncident({ type: "connector_fault", connector_id: "DC-01-2" })).rejects.toThrow(/Operator/);
  });

  it("streams REST + WS snapshots, prepends WS events, injects incident, and clears Operator session on 4401", async () => {
    setDemoRoleSession({
      token: "op-live-jwt",
      role: "operator",
      userId: "op-1",
      displayName: "Operator Demo",
    });

    const overview1 = makeCanonicalOverview();
    const overview2 = makeCanonicalOverview({ power_limit_kw: 70, grid_input_limit_kw: 70 });
    let stationCalls = 0;

    const jsonOk = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : input.toString();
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
      if (url.includes("/api/v1/simulation/incidents")) {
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
    expect(created).toHaveLength(1);

    created[0].onopen?.();
    expect(JSON.parse(created[0].sent[0])).toEqual({ type: "auth", token: "op-live-jwt" });
    expect(statuses).toContain("open");

    created[0].onmessage?.({
      data: JSON.stringify({
        type: "station_snapshot",
        payload: overview2,
        sent_at: "2026-11-23T20:01:00+07:00",
      }),
    });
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

    await injectLiveDemoIncident({ type: "power_limit_change", new_power_limit_kw: 40 });
    expect(
      fetchMock.mock.calls.some(([u]) =>
        (u instanceof Request ? u.url : String(u)).includes("/api/v1/simulation/incidents"),
      ),
    ).toBe(true);

    // 4401 đóng terminal từ server phải xóa phiên Operator trong RAM và báo lỗi
    created[0].onclose?.({ code: 4401, reason: "Token expired" });
    expect(getDemoRoleSession("operator")).toBeNull();
    expect(errors.some((m) => m.includes("hết hạn"))).toBe(true);

    adapter.stop();
  });
});
