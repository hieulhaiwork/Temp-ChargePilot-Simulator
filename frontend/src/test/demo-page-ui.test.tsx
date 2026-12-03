import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import HomePage from "@/app/page";
import DemoRedirectPage from "@/app/demo/page";
import LoginRedirectPage from "@/app/login/page";
import OperatorRedirectPage from "@/app/operator/page";
import ResidentRedirectPage from "@/app/resident/page";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/interactive/sessionStore";

import { s9IdleConnectors, s9StationConfig } from "./s9-station-fixture";

const { redirectMock } = vi.hoisted(() => ({
  redirectMock: vi.fn((path: string) => {
    throw new Error(`NEXT_REDIRECT:${path}`);
  }),
}));

vi.mock("next/navigation", () => ({
  redirect: redirectMock,
}));

vi.mock("@/components/station/engine/DualCanvasRenderer", () => {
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
      callbacks?.onStats?.({ fps: 60, drawCalls: 18, effectiveTier: "medium" });
    }
  }
  return { DualCanvasRenderer: MockDualCanvasRenderer };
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

afterEach(() => {
  cleanup();
  resetAllDemoSessions();
  redirectMock.mockClear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("G5 Unified Interactive Showcase (Canonical / & Live-only consolidation)", () => {
  it("renders Live-only Interactive Showcase at / without fetching static replay traces, preserves Live WS across role switches, enforces scoped auth for Resident form & Operator approvals, and preserves G2/G4 v2 lifecycles", async () => {
    setDemoRoleSession({ token: "op-g5-jwt", role: "operator", userId: "op-g5", displayName: "Operator G5" });
    setDemoRoleSession({ token: "res-g5-jwt", role: "resident", userId: "res-g5", displayName: "Resident G5" });

    const sockets: {
      onopen: (() => void) | null;
      onmessage: ((ev: { data: string }) => void) | null;
      onclose: ((ev: { code: number; reason: string }) => void) | null;
      onerror: (() => void) | null;
      send: ReturnType<typeof vi.fn>;
      close: ReturnType<typeof vi.fn>;
    }[] = [];

    class FakeWebSocket {
      public onopen: (() => void) | null = null;
      public onmessage: ((ev: { data: string }) => void) | null = null;
      public onclose: ((ev: { code: number; reason: string }) => void) | null = null;
      public onerror: (() => void) | null = null;
      public send = vi.fn();
      public close = vi.fn();
      constructor() {
        sockets.push(this);
      }
    }
    vi.stubGlobal("WebSocket", FakeWebSocket);

    const fetchedUrls: string[] = [];
    const clockHoldEvents: { method: string; auth: string }[] = [];
    const bookingAuthHeaders: string[] = [];
    const approvalAuthHeaders: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = input instanceof Request ? input.url : String(input);
        const method = init?.method ?? (input instanceof Request ? input.method : "GET");
        const auth = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined)).get("Authorization") ?? "";
        fetchedUrls.push(url);

        if (url.endsWith("/api/v1/demo/capability")) {
          return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
        }
        if (url.endsWith("/api/v1/demo/login")) {
          return Response.json({ access_token: "op-g5-relogin", role: "operator", user_id: "op-g5", display_name: "Operator G5" });
        }
        if (url.endsWith("/api/v1/station/config")) return Response.json(s9StationConfig);
        if (url.includes("/api/v1/operator/station")) return Response.json(s9Station);
        if (url.includes("/api/v1/operator/bookings")) return Response.json([]);
        if (url.includes("/api/v1/operator/events")) return Response.json([]);
        if (url.includes("/api/v1/operator/schedule")) {
          return Response.json({ version: 1, created_at: "2026-11-23T20:00:00+07:00", horizon_start: "2026-11-23T20:00:00+07:00", step_minutes: 15, strategy: "M3a", sessions: [] });
        }
        if (url.includes("/api/v1/operator/approvals") && method === "GET") {
          return Response.json([
            {
              approval_id: "ap-op-1",
              kind: "operator_review",
              requested_from: "operator",
              created_at: "2026-11-23T20:00:00+07:00",
              impact_summary: "Duyệt giới hạn AC-01-1",
              status: "pending",
              command: {
                command_id: "cmd-1",
                type: "set_power",
                connector_id: "AC-01-1",
                power_kw: 11,
                source: "optimizer",
                issued_by: "optimizer",
                reason: "Cân tải",
                created_at: "2026-11-23T20:00:00+07:00",
                based_on_schedule_version: 1,
                based_on_state_at: "2026-11-23T20:00:00+07:00",
              },
              verdict: { command_id: "cmd-1", passed: true, checked_at: "2026-11-23T20:00:00+07:00", violations: [] },
            },
          ]);
        }
        if (url.includes("/api/v1/operator/approvals/ap-op-1") && method === "PATCH") {
          approvalAuthHeaders.push(auth);
          return Response.json({ approval_id: "ap-op-1", status: "approved", executed: true });
        }
        if (url.endsWith("/api/v1/simulation/scenarios")) {
          return Response.json([
            {
              scenario_id: "hybrid_evening",
              name: "Đỉnh sạc tối · S9",
              description: "Kịch bản Battle đỉnh tối",
              duration_hours: 24,
              start_time: "12:00:00",
              power_limit_kw: 260,
              n_vehicles: 16,
              seed: 42,
              incidents: [],
            },
          ]);
        }
        if (url.endsWith("/api/v1/simulation/policies")) {
          return Response.json([
            { policy_id: "B0", version: "1", description: "FCFS", primary: false },
            { policy_id: "M3a", version: "1", description: "Global-Coord", primary: true },
          ]);
        }
        if (url.endsWith("/api/v1/vehicles")) {
          return Response.json([{ vehicle_model: "VF8_NEW_2026", display_name: "VinFast VF8", battery_kwh: 87.7, ac_max_kw: 11, dc_max_kw: 150 }]);
        }
        if (url.endsWith("/api/v1/tariff")) {
          return Response.json({ currency: "VND", verified: false, source: "Synthetic", periods: [] });
        }
        if (url.endsWith("/api/v1/auth/me")) {
          return Response.json({ user_id: "res-g5", role: "resident", display_name: "Resident G5", vehicle_model: "VF8_NEW_2026" });
        }
        if (url.includes("/api/v1/energy-estimates")) {
          return Response.json({ vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 });
        }
        if (url.endsWith("/api/v1/resident/quotes") && method === "POST") {
          bookingAuthHeaders.push(auth);
          return Response.json({
            feasible: true,
            connector_id: "DC-01-1",
            planned_start: "2026-11-23T20:05:00+07:00",
            planned_end: "2026-11-23T20:50:00+07:00",
            slack_minutes: 10,
            energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 },
            estimated_cost_vnd: 120000,
            reasons: [],
            assumptions: [],
            certainty: "estimate",
          });
        }
        if (url.endsWith("/api/v1/resident/bookings") && method === "POST") {
          bookingAuthHeaders.push(auth);
          return Response.json({
            booking_id: "BK-REAL-1",
            resident_id: "res-g5",
            status: "confirmed",
            connector_id: "DC-01-1",
            planned_start: "2026-11-23T20:05:00+07:00",
            planned_end: "2026-11-23T20:50:00+07:00",
            estimated_cost_vnd: 120000,
            created_at: "2026-11-23T20:00:00+07:00",
            request: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, deadline: "2026-11-23T21:00:00+07:00", mode: "walk_in", zone: "DC" },
            energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 },
          });
        }
        if (url.includes("/api/v1/resident/session")) return Response.json({ booking: null });
        if (url.includes("/api/v1/resident/queue")) return Response.json({ position: null, queue_length: 0 });
        if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
          const body = init?.body ? JSON.parse(String(init.body)) : {};
          clockHoldEvents.push({ method, auth });
          return Response.json({
            hold_id: body.hold_id ?? "hold-1",
            ttl_seconds: 120,
            clock: {
              station_now: "2026-11-23T20:00:00+07:00",
              time_scale: 60,
              state: "paused",
              paused: true,
              pause_reason: "interaction_freeze",
              active_hold_count: 1,
              safety_hold: false,
              hold_ttl_seconds: 120,
              heartbeat_interval_seconds: 30,
            },
          });
        }
        if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
          clockHoldEvents.push({ method, auth });
          return Response.json({
            hold_id: url.split("/").pop(),
            released: true,
            clock: {
              station_now: "2026-11-23T20:00:00+07:00",
              time_scale: 60,
              state: "running",
              paused: false,
              pause_reason: null,
              active_hold_count: 0,
              safety_hold: false,
              hold_ttl_seconds: 120,
              heartbeat_interval_seconds: 30,
            },
          });
        }
        if (url.endsWith("/api/v1/demo/clock")) {
          return Response.json({
            station_now: "2026-11-23T20:00:00+07:00",
            time_scale: 60,
            state: "paused",
            paused: true,
            pause_reason: "interaction_freeze",
            active_hold_count: 1,
            safety_hold: false,
            hold_ttl_seconds: 120,
            heartbeat_interval_seconds: 30,
          });
        }
        return Response.json({ detail: "not found" }, { status: 404 });
      }),
    );

    // 1. Canonical "/" renders Interactive Showcase directly (Live-only, NO replay controls, NO static trace fetch)
    render(<HomePage />);
    await waitFor(() => expect(sockets).toHaveLength(1));
    expect(fetchedUrls.some((u) => u.includes("/demo/traces/") || u.includes("/api/v1/demo/replay"))).toBe(false);
    expect(screen.queryByLabelText("Thanh tua thời gian mô phỏng")).toBeNull();
    expect(screen.queryByText(/Sự cố trạm LIVE/i)).toBeNull();

    // 2. R1: Battle button MUST be disabled before verified Live WS snapshot
    const btnBattle = () => screen.getByRole("button", { name: /⚔️ Battle Mode/i }) as HTMLButtonElement;
    expect(btnBattle().disabled).toBe(true);
    fireEvent.click(btnBattle());
    expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

    // Verify Live WS snapshot -> enables Battle & shows Interactive scenario metadata
    await act(async () => {
      sockets[0].onopen?.();
      sockets[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: s9Station }) });
    });
    await waitFor(() => expect(btnBattle().disabled).toBe(false));
    expect(screen.getByText(/Ngày điển hình · S9 \(typical_day\).*480\/1440 phút/)).toBeTruthy();

    // 3. Operator HITL approvals tab uses strictly Operator JWT
    fireEvent.click(screen.getByRole("tab", { name: /Duyệt HITL/ }));
    const approveBtn = await screen.findByRole("button", { name: "Duyệt" });
    fireEvent.click(approveBtn);
    await waitFor(() => expect(approvalAuthHeaders).toEqual(["Bearer op-g5-jwt"]));

    // 4. Switch to Resident -> keeps SAME Live WebSocket open (no duplicate WS, no reset), hides Battle button, acquires Resident clock hold
    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    expect(sockets).toHaveLength(1);
    expect(sockets[0].close).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /⚔️ Battle Mode/i })).toBeNull();
    await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "POST", auth: "Bearer res-g5-jwt" }));

    // 5. Resident structured booking form submits real quote & booking using strictly Resident JWT (never Operator JWT)
    fireEvent.click(screen.getByRole("tab", { name: "Đặt lịch" }));
    const quoteBtn = await screen.findByRole("button", { name: "Xem phương án sạc" });
    await waitFor(() => expect((quoteBtn as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(quoteBtn);
    const confirmBtn = await screen.findByRole("button", { name: "Xác nhận đặt lịch" });
    fireEvent.click(confirmBtn);
    await waitFor(() => expect(bookingAuthHeaders).toEqual(["Bearer res-g5-jwt", "Bearer res-g5-jwt"]));

    // 6. Close Resident phone -> releases Resident clock hold cleanly
    fireEvent.click(screen.getByRole("button", { name: "Đóng bảng cư dân" }));
    await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "DELETE", auth: "Bearer res-g5-jwt" }));

    // 7. Switch back to Operator -> same Live WS still active; Battle opens, WS 4401 closes it, re-login does NOT reopen, zero static replay fetch
    fireEvent.click(screen.getByRole("button", { name: /2\. Ban quản lý/ }));
    expect(sockets).toHaveLength(1);
    fireEvent.click(btnBattle());
    await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
    await act(async () => {
      sockets[0].onclose?.({ code: 4401, reason: "expired" });
    });
    expect(getDemoRoleSession("operator")).toBeNull();
    expect(getDemoRoleSession("resident")?.token).toBe("res-g5-jwt");
    expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
    expect(fetchedUrls.some((u) => u.includes("/demo/traces/"))).toBe(false);

    // Re-login Operator -> reconnects Live WS -> Battle stays closed until explicitly clicked
    fireEvent.click(screen.getByRole("button", { name: "Đăng nhập Operator" }));
    fireEvent.change(screen.getByLabelText("Email Operator"), { target: { value: "op@example.invalid" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "demo" } });
    const submitLogin = screen.getByRole("button", { name: "Đăng nhập Operator" }) as HTMLButtonElement;
    await waitFor(() => expect(submitLogin.disabled).toBe(false));
    fireEvent.click(submitLogin);
    await waitFor(() => expect(sockets).toHaveLength(2));
    await act(async () => {
      sockets[1].onopen?.();
      sockets[1].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: s9Station }) });
    });
    await waitFor(() => expect(btnBattle().disabled).toBe(false));
    expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
  }, 15000);

  it("retires legacy /demo, /login, /resident, and /operator routes as lightweight redirects to /", () => {
    for (const Page of [DemoRedirectPage, LoginRedirectPage, ResidentRedirectPage, OperatorRedirectPage]) {
      expect(() => Page()).toThrow("NEXT_REDIRECT:/");
    }
    expect(redirectMock).toHaveBeenCalledTimes(4);
    expect(redirectMock).toHaveBeenCalledWith("/");
  });
});
