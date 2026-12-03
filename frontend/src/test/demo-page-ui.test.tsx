import { readFileSync } from "node:fs";
import { s9IdleConnectors, s9StationConfig } from "./s9-station-fixture";
import { resolve } from "node:path";
import { gunzipSync } from "node:zlib";

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BattleComparisonBundle, DemoReplaySpecDto, DemoWorldSnapshot } from "@/lib/demo/contract";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/demo/demoSessionStore";
import { clearStaticTraceCache } from "@/lib/demo/replayAdapter";

const engineInstances: { resetScenes: ReturnType<typeof vi.fn>; applySnapshots: ReturnType<typeof vi.fn> }[] = [];

vi.mock("@/components/demo/engine/DualCanvasRenderer", () => {
  class MockDualCanvasRenderer {
    public readonly resetScenes = vi.fn();
    public readonly applySnapshots = vi.fn();
    public readonly setMode = vi.fn();
    public readonly setGraphicsPreset = vi.fn();
    public readonly setLabelsVisible = vi.fn();
    public readonly setSyncCameras = vi.fn();
    public readonly setNight = vi.fn();
    public readonly applyPreset = vi.fn();
    public readonly getInspectInfo = vi.fn(() => null);
    public readonly dispose = vi.fn();

    constructor(
      _host: HTMLElement,
      _mode: string,
      _layout: unknown,
      callbacks?: {
        onStats?: (stats: { fps: number; drawCalls: number; effectiveTier: "medium" }) => void;
      },
    ) {
      engineInstances.push({ resetScenes: this.resetScenes, applySnapshots: this.applySnapshots });
      callbacks?.onStats?.({ fps: 60, drawCalls: 18, effectiveTier: "medium" });
    }
  }
  return { DualCanvasRenderer: MockDualCanvasRenderer };
});

import { DemoWorkspace } from "@/components/demo/DemoWorkspace";

function readTraceFile(filename: string): Uint8Array {
  return new Uint8Array(readFileSync(resolve(process.cwd(), "public/demo/traces", filename)));
}

function stubStaticTraceFetch(extraHandler?: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const eveningBytes = readTraceFile("hybrid_evening.battle.json.gz");
  const powerDropBytes = readTraceFile("hybrid_power_drop.battle.json.gz");

  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input instanceof Request ? input.url : String(input);
    if (url.endsWith("/demo/traces/hybrid_evening.battle.json.gz")) {
      return new Response(new Uint8Array(eveningBytes), { status: 200 });
    }
    if (url.endsWith("/demo/traces/hybrid_power_drop.battle.json.gz")) {
      return new Response(new Uint8Array(powerDropBytes), { status: 200 });
    }
    if (url.endsWith("/api/v1/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
    if (extraHandler) return extraHandler(url, init);
    return new Response(JSON.stringify({ detail: "Not mocked" }), { status: 500 });
  });
}

afterEach(() => {
  cleanup();
  clearStaticTraceCache();
  resetAllDemoSessions();
  engineInstances.length = 0;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("DemoWorkspace UI & Offline/Replay Flow (G3/G5)", () => {
  it("applies a pending clone only after Operator login and a successful response", async () => {
    setDemoRoleSession({ token: "resident-token", role: "resident", userId: "resident-id", displayName: "Cư dân kiểm thử" });
    const body = JSON.parse(gunzipSync(readTraceFile("hybrid_evening.battle.json.gz")).toString()) as BattleComparisonBundle;
    const booking = {
      booking_id: "CLONE-TEST",
      resident_id: "resident-id",
      status: "confirmed",
      created_at: "2026-11-23T20:00:00+07:00",
      request: {
        vehicle_model: "VF8_NEW_2026", mode: "walk_in", zone: "AC", soc_now: 52, soc_target: 85,
        arrival_time: "2026-11-23T20:00:00+07:00", deadline: "2026-11-24T06:30:00+07:00",
      },
      consent: { max_start_delay_minutes: 90, allow_power_reduction: false, emergency_curtailment: true },
    };
    const replayRequests: DemoReplaySpecDto[] = [];
    vi.stubGlobal("fetch", stubStaticTraceFetch((url, init) => {
      if (url.endsWith("/resident/bookings/current")) return Response.json(booking);
      if (url.endsWith("/demo/login")) return Response.json({ access_token: "operator-token", role: "operator", user_id: "op-id", display_name: "Op" });
      if (url.endsWith("/demo/replay")) {
        const spec = JSON.parse(String(init?.body)) as DemoReplaySpecDto;
        replayRequests.push(spec);
        if (replayRequests.length === 1) return Response.json({ detail: "busy" }, { status: 429 });
        if (replayRequests.length === 2) return Response.json({ detail: "bad input" }, { status: 422 });
        const hero = spec.hero_override!;
        const withClone = (side: BattleComparisonBundle["left"]) => ({ ...side, frames: side.frames.map((frame) => ({
          ...frame,
          sourceKind: "recomputed_replay",
          sourceLabel: "Replay tính lại",
          vehicles: frame.vehicles.map((car) => car.isHero ? { ...car, displayName: hero.display_name, sourceBookingId: hero.source_booking_id } : car),
        })) });
        return Response.json({ ...body, revision: spec.revision, hero, left: withClone(body.left), right: withClone(body.right) });
      }
      return Response.json({ detail: "not found" }, { status: 404 });
    }));

    render(<DemoWorkspace />);
    await screen.findByText("Biểu giá giả định");
    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: /Trợ lý Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: /Tải đơn hiện tại/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Đưa bản sao/ }));
    await screen.findByText(/Đã chọn đơn/);
    expect(replayRequests).toHaveLength(0);
    expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("0");
    fireEvent.click(screen.getByRole("button", { name: /Sang góc nhìn Ban quản lý/ }));
    const pendingButton = () => screen.getByRole("button", { name: /Áp dụng bản sao đã chọn/ }) as HTMLButtonElement;
    expect(pendingButton().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Email Operator"), { target: { value: "op@example.invalid" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "demo" } });
    const login = screen.getByRole("button", { name: "Đăng nhập Operator" }) as HTMLButtonElement;
    await waitFor(() => expect(login.disabled).toBe(false));
    fireEvent.click(login);
    await waitFor(() => expect(pendingButton().disabled).toBe(false));
    expect(getDemoRoleSession("resident")?.token).toBe("resident-token");
    expect(replayRequests).toHaveLength(0);

    for (const message of [/đang chạy/, /bad input/]) {
      fireEvent.click(pendingButton());
      await waitFor(() => expect(screen.getAllByRole("alert").some((alert) => message.test(alert.textContent ?? ""))).toBe(true));
      expect(screen.queryByText(/Đã áp dụng bản sao vào replay/)).toBeNull();
      expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("0");
    }
    fireEvent.click(pendingButton());
    await screen.findByText(/Đã áp dụng bản sao vào replay/);
    expect(replayRequests[2]).toEqual(replayRequests[0]);
    expect(replayRequests[2].hero_override).toMatchObject({ mode: "walk_in", zone: "AC", allow_power_reduction: false, consent_max_delay_minutes: 90 });
    expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("475");

    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: "Đăng xuất Cư dân" }));
    await waitFor(() => expect(screen.queryByText("Bản sao S9")).toBeNull());
    expect(getDemoRoleSession("operator")?.token).toBe("operator-token");
  }, 15000);

  it(
    "loads real Python S9 offline traces, switches scenario, opens Battle KPI modal, resets playback, and retains last good bundle on replay error",
    async () => {
    const fetchMock = stubStaticTraceFetch((url) => {
      if (url.includes("/api/v1/demo/replay")) {
        return new Response(JSON.stringify({ detail: "Hệ thống đang bận mô phỏng." }), { status: 429 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<DemoWorkspace initialOperatorToken="op-token-for-ui-test" />);

    // 1. Offline initial load without backend call
    await screen.findByText("Biểu giá giả định", {}, { timeout: 5000 });
    expect(screen.getByText(/S9 · 9 cổng/i)).toBeTruthy();
    expect(screen.getAllByText("B0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("M3a").length).toBeGreaterThan(0);
    expect(fetchMock.mock.calls.every(([u]) => !String(u).includes("/api/v1/demo/replay"))).toBe(true);

    // 2. Open KPI modal and inspect honest official KPIs
    fireEvent.click(screen.getByRole("button", { name: /KPI MT1–MT6/i }));
    const dialog = await screen.findByRole("dialog", { name: /Bảng đối chiếu KPI Battle Mode/i });
    expect(dialog.textContent).toContain("B0 vs M3a");
    expect(dialog.textContent).toContain("62.50%");
    expect(dialog.textContent).toContain("1.018.933 ₫");
    expect(dialog.textContent).toContain("955.040 ₫");
    expect(dialog.textContent).toContain("(-6.27%)");
    expect(dialog.textContent).toContain("Biểu giá giả định mô phỏng (verified=false)");
    fireEvent.click(screen.getByRole("button", { name: /Đóng/i }));

    // 3. Switch offline scenario to Sụt nguồn & lỗi đầu nối · S9
    fireEvent.click(screen.getByRole("button", { name: /Sụt nguồn & lỗi đầu nối · S9/i }));
    await waitFor(
      () => {
        expect(screen.getByText(/Sụt nguồn và lỗi đầu nối · S9/i)).toBeTruthy();
      },
      { timeout: 10000 },
    );
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("hybrid_power_drop.battle.json.gz"))).toBe(true);

    // 4. Playback reset increments reset counter without re-calling backend
    fireEvent.click(screen.getByRole("button", { name: /Đặt lại phát \(0\)/i }));
    expect(screen.getByRole("button", { name: /Đặt lại phát \(1\)/i })).toBeTruthy();

    // 5. Recomputed replay failure (429) surfaces error banner while keeping last good S9 bundle rendered
    fireEvent.click(screen.getByRole("button", { name: /⚡ Sụt 150 kW/i }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Một lượt tính replay khác đang chạy");
    expect(screen.getAllByText("B0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("M3a").length).toBeGreaterThan(0);

    // Engine received genuine adapted snapshots from Python S9 bundle
    const lastCall = engineInstances[0]?.applySnapshots.mock.calls.at(-1) as
      | [DemoWorldSnapshot, DemoWorldSnapshot]
      | undefined;
    expect(lastCall?.[0].bays).toHaveLength(9);
    expect(lastCall?.[1].bays).toHaveLength(9);
    },
    15000,
  );

  it(
    "R1: Live remains selected through connection and Operator session loss, and interactions recover after verification",
    async () => {
      setDemoRoleSession({
        token: "op-f1-jwt",
        role: "operator",
        userId: "op-f1",
        displayName: "Operator F1",
      });
      setDemoRoleSession({
        token: "res-f1-jwt",
        role: "resident",
        userId: "res-f1",
        displayName: "Resident F1",
      });

      const s9Station = {
        power_limit_kw: 260,
        grid_input_kw: 10.5,
        grid_input_limit_kw: 260,
        at_risk_booking_ids: [],
        interactive_scenario: {
          station_profile_id: "hybrid_9port",
          scenario_id: "typical_day",
          name: "Ngày điển hình · S9",
          policy_id: "M3a",
          started_at: "2026-11-23T12:00:00+07:00",
          duration_minutes: 1440,
          elapsed_minutes: 480,
          status: "running",
        },
        state: {
          timestamp: "2026-11-23T20:00:00+07:00",
          schedule_version: 1,
          queue: [],
          connectors: [
            { connector_id: "AC-01-1", zone: "AC", status: "charging", max_power_kw: 11, booking_id: "BK-1", power_kw: 10.5 },
            { connector_id: "AC-02-1", zone: "AC", status: "idle", max_power_kw: 11, booking_id: null, power_kw: 0 },
            { connector_id: "DC-01-1", zone: "DC", status: "idle", max_power_kw: 60, booking_id: null, power_kw: 0 },
            { connector_id: "DC-01-2", zone: "DC", status: "idle", max_power_kw: 60, booking_id: null, power_kw: 0 },
            ...s9IdleConnectors(["AC-01-1", "AC-02-1", "DC-01-1", "DC-01-2"]),
          ],
          sessions: [{ booking_id: "BK-1", connector_id: "AC-01-1", delivered_grid_kwh: 1, target_energy_kwh: 10, status: "charging" }],
        },
      };

      const sockets: {
        sent: string[];
        onopen: (() => void) | null;
        onmessage: ((ev: { data: string }) => void) | null;
        onclose: ((ev: { code: number; reason: string }) => void) | null;
        onerror: (() => void) | null;
        send: (data: string) => void;
        close: ReturnType<typeof vi.fn>;
      }[] = [];

      class FakeWebSocket {
        public sent: string[] = [];
        public onopen: (() => void) | null = null;
        public onmessage: ((ev: { data: string }) => void) | null = null;
        public onclose: ((ev: { code: number; reason: string }) => void) | null = null;
        public onerror: (() => void) | null = null;
        public close = vi.fn();
        public send = (data: string) => {
          this.sent.push(data);
        };
        constructor() {
          sockets.push(this);
        }
      }
      vi.stubGlobal("WebSocket", FakeWebSocket);

      let incidentPosts = 0;
      let failStationStartup = false;
      let serverPaused = false;
      let serverHoldCount = 0;
      const clockHoldEvents: { method: string; auth: string }[] = [];
      vi.stubGlobal(
        "fetch",
        stubStaticTraceFetch((url, init) => {
          const method = init?.method ?? "GET";
          const auth = new Headers(init?.headers).get("Authorization") ?? "";
          if (url.endsWith("/station/config")) return Response.json(s9StationConfig);
          if (url.includes("/api/v1/operator/station")) {
            return failStationStartup ? Response.json({ detail: "Station unavailable" }, { status: 503 }) : Response.json(s9Station);
          }
          if (url.endsWith("/demo/login")) {
            return Response.json({ access_token: "op-f1-restored", role: "operator", user_id: "op-f1", display_name: "Operator F1" });
          }
          if (url.includes("/api/v1/operator/bookings")) return Response.json([]);
          if (url.includes("/api/v1/operator/events")) return Response.json([]);
          if (url.endsWith("/api/v1/simulation/scenarios")) {
            return Response.json([
              {
                scenario_id: "hybrid_evening",
                name: "Đỉnh sạc tối · S9",
                description: "Kịch bản Battle đỉnh tối",
                duration_hours: 12,
                start_time: "2026-11-23T18:00:00+07:00",
                seed: 42,
              },
            ]);
          }
          if (url.endsWith("/api/v1/simulation/policies")) {
            return Response.json([
              { policy_id: "B0", name: "FCFS", description: "Baseline", primary: false, ac_algorithm: "fcfs", dc_algorithm: "fcfs", coordinator_mode: "none" },
              { policy_id: "M3a", name: "Global-Coord", description: "Primary", primary: true, ac_algorithm: "mpc", dc_algorithm: "milp", coordinator_mode: "global" },
            ]);
          }
          if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
            const body = init?.body ? JSON.parse(String(init.body)) : {};
            clockHoldEvents.push({ method, auth });
            serverPaused = true;
            serverHoldCount += 1;
            return Response.json({
              hold_id: body.hold_id ?? "res-hold-1",
              ttl_seconds: 120,
              clock: {
                station_now: "2026-11-23T20:02:00+07:00",
                time_scale: 60,
                state: "paused",
                paused: true,
                pause_reason: "interaction_freeze",
                active_hold_count: serverHoldCount,
                safety_hold: false,
                hold_ttl_seconds: 120,
                heartbeat_interval_seconds: 30,
              },
            });
          }
          if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
            clockHoldEvents.push({ method, auth });
            // Simulate another external hold remaining active so S1 checks workspace stays paused after drawer closes
            return Response.json({
              hold_id: url.split("/").pop(),
              released: true,
              clock: {
                station_now: "2026-11-23T20:02:00+07:00",
                time_scale: 60,
                state: serverPaused ? "paused" : "running",
                paused: serverPaused,
                pause_reason: serverPaused ? "interaction_freeze" : null,
                active_hold_count: serverHoldCount,
                safety_hold: false,
                hold_ttl_seconds: 120,
                heartbeat_interval_seconds: 30,
              },
            });
          }
          if (url.endsWith("/api/v1/demo/clock")) {
            return Response.json({
              station_now: "2026-11-23T20:02:00+07:00",
              time_scale: 60,
              state: serverPaused ? "paused" : "running",
              paused: serverPaused,
              pause_reason: serverPaused ? "interaction_freeze" : null,
              active_hold_count: serverHoldCount,
              safety_hold: false,
              hold_ttl_seconds: 120,
              heartbeat_interval_seconds: 30,
            });
          }
          if (url.includes("/api/v1/demo/incidents")) {
            incidentPosts += 1;
            return Response.json({ status: "accepted" }, { status: 202 });
          }
          return Response.json({ detail: "not found" }, { status: 404 });
        }),
      );

      render(<DemoWorkspace />);
      await screen.findByText("Biểu giá giả định", {}, { timeout: 5000 });

      // Enter LIVE mode: REST succeeds immediately while WS handshake has not finished
      fireEvent.click(screen.getByRole("button", { name: /📡 Kết nối Live/i }));
      await screen.findByText("Sự cố trạm LIVE:", {}, { timeout: 5000 });
      await screen.findByText(/Đang chờ snapshot WS đã xác thực/);
      expect(sockets).toHaveLength(1);
      expect(screen.queryByText(/Ngày điển hình · S9/)).toBeNull();

      const btnDrop40 = () => screen.getByRole("button", { name: /Giảm lưới 40 kW/i }) as HTMLButtonElement;
      const btnRestore = () => screen.getByRole("button", { name: /Khôi phục (nguồn|260 kW)/i }) as HTMLButtonElement;
      const btnFaultDc = () => screen.getByRole("button", { name: /Lỗi (cổng DC|DC-01-2)/i }) as HTMLButtonElement;
      const btnRestoreDc = () => screen.getByRole("button", { name: /Khôi phục (cổng DC|DC-01-2)/i }) as HTMLButtonElement;
      const btnBattle = () => screen.getByRole("button", { name: /⚔️ Battle Mode/i }) as HTMLButtonElement;

      // All 4 buttons + Battle Mode disabled while REST-only (delayed WS auth), clicking triggers 0 POSTs and never opens Battle
      for (const btn of [btnDrop40(), btnRestore(), btnFaultDc(), btnRestoreDc(), btnBattle()]) {
        expect(btn.disabled).toBe(true);
        fireEvent.click(btn);
      }
      expect(incidentPosts).toBe(0);
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

      // Invalid WS snapshot leaves buttons & Battle disabled and emits error without POST
      sockets[0].onopen?.();
      sockets[0].onmessage?.({
        data: JSON.stringify({
          type: "station_snapshot",
          payload: {
            ...s9Station,
            state: { ...s9Station.state, timestamp: "not-a-timestamp", schedule_version: 2 },
          },
        }),
      });
      await screen.findByRole("alert");
      expect(btnDrop40().disabled).toBe(true);
      expect(btnBattle().disabled).toBe(true);
      expect(incidentPosts).toBe(0);

      // Authenticated valid WS snapshot enables buttons & Battle; clicking sends POST /api/v1/demo/incidents
      sockets[0].onmessage?.({
        data: JSON.stringify({
          type: "station_snapshot",
          payload: {
            ...s9Station,
            state: { ...s9Station.state, timestamp: "2026-11-23T20:01:00+07:00", schedule_version: 2 },
          },
        }),
      });
      await waitFor(() => expect(btnDrop40().disabled).toBe(false));
      expect(btnBattle().disabled).toBe(false);
      expect(screen.queryByText(/Đang chờ snapshot WS đã xác thực/)).toBeNull();
      expect(screen.getByText(/Ngày điển hình · S9 \(typical_day\).*480\/1440 phút/)).toBeTruthy();
      fireEvent.click(btnDrop40());
      await waitFor(() => expect(incidentPosts).toBe(1));

      // G4 v2 R1/R2: Open Battle while verified, then stale WS snapshot closes Battle & disables trigger
      fireEvent.click(btnBattle());
      await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });

      // R1: Stale WS snapshot (same timestamp, lower schedule_version) after ready disables ALL 4 buttons + Battle and closes modal
      sockets[0].onmessage?.({
        data: JSON.stringify({
          type: "station_snapshot",
          payload: {
            ...s9Station,
            grid_input_limit_kw: 50,
            state: { ...s9Station.state, timestamp: "2026-11-23T20:01:00+07:00", schedule_version: 1 },
          },
        }),
      });
      await waitFor(() => {
        for (const btn of [btnDrop40(), btnRestore(), btnFaultDc(), btnRestoreDc(), btnBattle()]) {
          expect(btn.disabled).toBe(true);
        }
      });
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
      expect(screen.getByText(/LIVE · Đang kết nối lại WS/)).toBeTruthy();
      expect(screen.getByText(/\/ 260 kW/)).toBeTruthy();
      expect(screen.queryByText(/\/ 50 kW/)).toBeNull();
      for (const btn of [btnDrop40(), btnRestore(), btnFaultDc(), btnRestoreDc()]) {
        fireEvent.click(btn);
      }
      expect(incidentPosts).toBe(1);

      // Fresh valid WS snapshot restores all 4 incident buttons & Battle trigger WITHOUT auto-reopening Battle modal
      sockets[0].onmessage?.({
        data: JSON.stringify({
          type: "station_snapshot",
          payload: {
            ...s9Station,
            state: { ...s9Station.state, timestamp: "2026-11-23T20:01:30+07:00", schedule_version: 3 },
          },
        }),
      });
      await waitFor(() => {
        for (const btn of [btnDrop40(), btnRestore(), btnFaultDc(), btnRestoreDc(), btnBattle()]) {
          expect(btn.disabled).toBe(false);
        }
      });
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

      // Open Battle again, then unexpected WS close (1006) closes Battle modal & disables actions
      fireEvent.click(btnBattle());
      await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
      sockets[0].onclose?.({ code: 1006, reason: "dropped" });
      await waitFor(() => expect(btnDrop40().disabled).toBe(true));
      expect(btnBattle().disabled).toBe(true);
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
      expect(screen.getByText(/LIVE · Đang kết nối lại WS/)).toBeTruthy();
      fireEvent.click(btnDrop40());
      expect(incidentPosts).toBe(1);

      // Reconnect timer creates sockets[1]; fresh valid WS snapshot re-enables actions WITHOUT auto-reopening Battle
      await waitFor(() => expect(sockets).toHaveLength(2), { timeout: 2500 });
      sockets[1].onopen?.();
      sockets[1].onmessage?.({
        data: JSON.stringify({
          type: "station_snapshot",
          payload: {
            ...s9Station,
            state: { ...s9Station.state, timestamp: "2026-11-23T20:02:00+07:00", schedule_version: 3 },
          },
        }),
      });
      await waitFor(() => expect(btnDrop40().disabled).toBe(false));
      expect(btnBattle().disabled).toBe(false);
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

      // G4: Operator Live shows Battle Mode trigger; opening & switching to Resident ends Battle lifecycle without touching Live WS or clock
      fireEvent.click(btnBattle());
      await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
      await screen.findByText("Kịch bản Battle đỉnh tối");
      expect(sockets[1].close).not.toHaveBeenCalled();
      expect(clockHoldEvents).toHaveLength(0);
      fireEvent.click(screen.getByRole("button", { name: /Đóng ×/i }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull());
      expect(sockets[1].close).not.toHaveBeenCalled();
      expect(screen.getByText("Sự cố trạm LIVE:")).toBeTruthy();

      // Re-open Battle then switch to Resident -> Battle closes and does NOT reopen when switching back later
      fireEvent.click(btnBattle());
      await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
      fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/i }));
      await waitFor(() => expect(screen.queryByText("Sự cố trạm LIVE:")).toBeNull());
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
      expect(screen.queryByRole("button", { name: /⚔️ Battle Mode/i })).toBeNull();
      expect(sockets[1].close).not.toHaveBeenCalled();
      expect(screen.getByText(/Trạm LIVE \(Góc nhìn Cư dân\)/)).toBeTruthy();
      expect(screen.getByText(/Ngày điển hình · S9 \(typical_day\).*480\/1440 phút/)).toBeTruthy();

      // Open Resident assistant drawer -> acquires hold with RESIDENT JWT (never Operator JWT)
      fireEvent.click(screen.getByRole("button", { name: /Trợ lý Cư dân/i }));
      await waitFor(() =>
        expect(clockHoldEvents).toContainEqual({ method: "POST", auth: "Bearer res-f1-jwt" }),
      );
      await waitFor(() => expect(screen.getByTestId("workspace-clock-status").textContent).toContain("Đã tạm dừng"));

      // Close drawer while server still reports another active hold (S1) -> release with RESIDENT JWT, workspace STAYS paused
      fireEvent.click(screen.getByRole("button", { name: "Đóng bảng trợ lý" }));
      await waitFor(() =>
        expect(clockHoldEvents).toContainEqual({ method: "DELETE", auth: "Bearer res-f1-jwt" }),
      );
      expect(screen.getByTestId("workspace-clock-status").textContent).toContain("Đã tạm dừng");

      fireEvent.click(screen.getByRole("button", { name: /Trợ lý Cư dân/i }));
      await screen.findByPlaceholderText("Nhập hoặc nói nhu cầu sạc…");
      await act(async () => { sockets[1].onclose?.({ code: 4401, reason: "expired" }); });
      expect(getDemoRoleSession("operator")).toBeNull();
      expect(getDemoRoleSession("resident")?.token).toBe("res-f1-jwt");
      expect(screen.getByText("LIVE · Cần đăng nhập Operator")).toBeTruthy();
      expect(screen.getByText(/Trạm LIVE \(Góc nhìn Cư dân\)/)).toBeTruthy();
      expect(screen.queryByLabelText("Thanh tua thời gian mô phỏng")).toBeNull();
      expect(screen.queryByText("Biểu giá giả định")).toBeNull();
      expect(screen.queryByPlaceholderText("Nhập hoặc nói nhu cầu sạc…")).toBeNull();
      expect(screen.getByTestId("workspace-clock-status").textContent).toContain("Chưa xác minh đồng hồ");
      await waitFor(() => expect(clockHoldEvents.filter(({ method }) => method === "DELETE")).toEqual([
        { method: "DELETE", auth: "Bearer res-f1-jwt" },
        { method: "DELETE", auth: "Bearer res-f1-jwt" },
      ]));

      const loginOperator = async () => {
        if (!screen.queryByLabelText("Email Operator")) {
          fireEvent.click(screen.getByRole("button", { name: "Đăng nhập Operator" }));
        }
        fireEvent.change(screen.getByLabelText("Email Operator"), { target: { value: "op@example.invalid" } });
        fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "demo" } });
        const submit = screen.getByRole("button", { name: "Đăng nhập Operator" }) as HTMLButtonElement;
        await waitFor(() => expect(submit.disabled).toBe(false));
        fireEvent.click(submit);
      };
      await loginOperator();
      await waitFor(() => expect(sockets).toHaveLength(3));
      await act(async () => { sockets[2].onclose?.({ code: 4403, reason: "forbidden" }); });
      expect(screen.getByText("LIVE · Cần đăng nhập Operator")).toBeTruthy();
      expect(screen.queryByLabelText("Thanh tua thời gian mô phỏng")).toBeNull();

      failStationStartup = true;
      await loginOperator();
      await screen.findByText("LIVE · Mất kết nối");
      expect(screen.queryByLabelText("Thanh tua thời gian mô phỏng")).toBeNull();
      expect(btnDrop40().disabled).toBe(true);
      expect(screen.queryByPlaceholderText("Nhập câu hỏi về trạm…")).toBeNull();
      failStationStartup = false;
      fireEvent.click(screen.getByRole("button", { name: "Thử kết nối lại Live" }));
      await waitFor(() => expect(sockets).toHaveLength(4));
      await act(async () => {
        sockets[3].onopen?.();
        sockets[3].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: s9Station }) });
      });
      await waitFor(() => expect(btnDrop40().disabled).toBe(false));

      // Probe R2-A: Open Battle under verified Live, expire Operator via WS 4401 -> modal closes; re-login + verified WS MUST NOT auto-reopen
      fireEvent.click(btnBattle());
      await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
      await act(async () => { sockets[3].onclose?.({ code: 4401, reason: "expired" }); });
      expect(getDemoRoleSession("operator")).toBeNull();
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
      expect(screen.getByText("LIVE · Cần đăng nhập Operator")).toBeTruthy();
      await loginOperator();
      await waitFor(() => expect(sockets).toHaveLength(5));
      await act(async () => {
        sockets[4].onopen?.();
        sockets[4].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: s9Station }) });
      });
      await waitFor(() => expect(btnBattle().disabled).toBe(false));
      expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

      fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/i }));
      await screen.findByPlaceholderText("Nhập hoặc nói nhu cầu sạc…");
      expect(getDemoRoleSession("resident")?.token).toBe("res-f1-jwt");

      // Explicitly exit LIVE -> closes active socket and returns to Replay
      fireEvent.click(screen.getByRole("button", { name: /Live \(Thoát về Replay\)/i }));
      await waitFor(() => expect(sockets[4].close).toHaveBeenCalled());
      expect(screen.getByLabelText("Thanh tua thời gian mô phỏng")).toBeTruthy();
      expect(screen.queryByRole("complementary", { name: "Bảng trợ lý Demo 3D" })).toBeNull();
    },
    15000,
  );
});
