import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import HomePage from "@/app/page";
import DemoRedirectPage from "@/app/demo/page";
import LoginRedirectPage from "@/app/login/page";
import OperatorRedirectPage from "@/app/operator/page";
import ResidentRedirectPage from "@/app/resident/page";
import { ResidentBookingForm } from "@/components/resident/ResidentBookingForm";
import { api } from "@/lib/api/client";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/interactive/sessionStore";
import { StationClockContext } from "@/lib/stationClock";

import { s9IdleConnectors, s9StationConfig } from "./s9-station-fixture";

const { redirectMock } = vi.hoisted(() => ({
  redirectMock: vi.fn((path: string) => {
    throw new Error(`NEXT_REDIRECT:${path}`);
  }),
}));

// G5's legacy fixtures intentionally omit run IDs. G8.3's run-fenced
// observation is covered separately; supply its verified clock in this UI regression.
vi.mock("@/lib/interactive/usePublicObservation", () => ({
  usePublicObservation: () => ({
    frame: null, ready: true, error: null,
    clock: {station_now: "2026-11-23T20:00:00+07:00", time_scale: 60, state: "paused", paused: true,
      pause_reason: "safety_hold", active_hold_count: 0, safety_hold: true, hold_ttl_seconds: 120, heartbeat_interval_seconds: 30},
    isVerified: () => true, apply: () => {}, refresh: () => {},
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
  it.each(["freeze", "continuous"] as const)("renders Live-only Interactive Showcase with %s mode, role-scoped auth, booking & HITL, isolated Battle", async (interactionMode) => {
    const freeze = interactionMode === "freeze";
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
    let settleApproval!: (response: Response) => void;
    const pendingApproval = new Promise<Response>((resolve) => { settleApproval = resolve; });
    const safetyClock = {
      station_now: "2026-11-23T20:00:00+07:00",
      time_scale: 60,
      state: "paused",
      paused: true,
      pause_reason: "safety_hold",
      active_hold_count: 0,
      safety_hold: true,
      hold_ttl_seconds: 120,
      heartbeat_interval_seconds: 30,
    };
    const readClock = vi.fn(() => Response.json(safetyClock));

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = input instanceof Request ? input.url : String(input);
        const method = init?.method ?? (input instanceof Request ? input.method : "GET");
        const auth = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined)).get("Authorization") ?? "";
        fetchedUrls.push(url);

        if (url.endsWith("/api/v1/demo/capability")) {
          return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port", local_operator_bootstrap: true, interaction_mode: interactionMode });
        }
        if (url.endsWith("/api/v1/demo/operator/session")) {
          expect(JSON.parse(String(init?.body))).toEqual({});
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
          return pendingApproval;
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
        if (url.endsWith("/api/v1/resident/vehicles")) {
          return Response.json([{ vehicle_id: "car-vf8", model_id: "model-vf8", nickname: "Xe VF8", is_default: true, vehicle_model: "VF8_NEW_2026", display_name: "VinFast VF8" }]);
        }
        if (url.includes("/api/v1/tariff/at?")) {
          return Response.json({at: "2026-11-23T20:00:00+07:00", weekday: 1, period: "peak", window: "17:30–22:30", price_vnd_per_kwh: 4212, vat_included: false, purpose: "grid_procurement"});
        }
        if (url.endsWith("/api/v1/tariff")) {
          return Response.json({ currency: "VND", verified: false, source: "Synthetic", periods: [] });
        }
        if (url.endsWith("/api/v1/auth/me")) {
          return Response.json({ user_id: "res-g5", role: "resident", display_name: "Resident G5", vehicle_model: "VF8_NEW_2026", default_vehicle_id: "car-vf8" });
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
            clock: safetyClock,
          });
        }
        if (url.endsWith("/api/v1/demo/clock")) return readClock();
        return Response.json({ detail: "not found" }, { status: 404 });
      }),
    );

    // 1. Canonical "/" renders Interactive Showcase directly (Live-only, NO replay controls, NO static trace fetch)
    const workspaceClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={workspaceClient}><HomePage /></QueryClientProvider>);
    const assertCameraRow = (panelLabel?: string) => {
      const host = screen.getByTestId("workspace-right-controls");
      const camera = screen.getByRole("group", { name: "Góc nhìn camera" });
      expect(host.className).toContain("grid-rows-[minmax(0,1fr)_auto]");
      expect(host.children).toHaveLength(2);
      expect(host.lastElementChild).toBe(camera);
      for (const name of ["Toàn cảnh", "Từ trên", "Khu AC", "Khu DC"]) {
        expect((screen.getByRole("button", {name}) as HTMLButtonElement).disabled).toBe(false);
      }
      if (panelLabel) {
        const panel = screen.getByLabelText(panelLabel);
        expect(host.firstElementChild?.contains(panel)).toBe(true);
        expect(panel.className).toContain("max-h-full");
        expect(panel.contains(camera)).toBe(false);
      }
    };
    assertCameraRow("Bảng điều khiển Ban quản lý");
    fireEvent.click(screen.getByRole("button", {name:"Mở rộng"}));
    assertCameraRow("Bảng điều khiển Ban quản lý");
    fireEvent.click(screen.getByRole("button", {name:"Thu gọn"}));
    await waitFor(() => expect(sockets).toHaveLength(1));
    expect(fetchedUrls.some((u) => u.includes("/demo/traces/") || u.includes("/api/v1/demo/replay"))).toBe(false);
    expect(screen.queryByLabelText("Thanh tua thời gian mô phỏng")).toBeNull();
    expect(screen.queryByText(/Sự cố trạm LIVE/i)).toBeNull();

    // 2. R1: Battle button MUST be disabled before verified Live WS snapshot
    const btnBattle = () => screen.getByRole("button", { name: /⚔️ Battle Mode/i }) as HTMLButtonElement;
    expect(btnBattle().disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Mở Battle Mode" }).disabled).toBe(true);
    fireEvent.click(btnBattle());
    expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();

    // Verify Live WS snapshot -> enables Battle & shows Interactive scenario metadata
    await act(async () => {
      sockets[0].onopen?.();
      sockets[0].onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: s9Station }) });
    });
    await waitFor(() => expect(btnBattle().disabled).toBe(false));
    expect(screen.getByText(/Ngày điển hình · Bắt đầu .*24h/)).toBeTruthy();

    // R11/R12: Viewing approval cards leaves the backend safety pause and hold ownership alone.
    await waitFor(() => expect(screen.getByTestId("live-freeze-banner").textContent).toMatch(/Đã tạm dừng.*0 hold/));
    expect(clockHoldEvents).toHaveLength(0);
    fireEvent.click(screen.getByRole("tab", { name: /Duyệt HITL/ }));
    expect(await screen.findByText("Duyệt giới hạn AC-01-1")).toBeTruthy();
    expect(clockHoldEvents).toHaveLength(0);
    fireEvent.click(screen.getByRole("tab", { name: /Tổng quan/ }));
    expect(clockHoldEvents).toHaveLength(0);
    fireEvent.click(screen.getByRole("tab", { name: /Duyệt HITL/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Mở quyết định" }));
    const approveBtn = await screen.findByRole<HTMLButtonElement>("button", { name: "Duyệt" });
    await waitFor(() => expect(approveBtn.disabled).toBe(false));
    expect(clockHoldEvents).toEqual(freeze ? [{ method: "POST", auth: "Bearer op-g5-jwt" }] : []);
    fireEvent.click(approveBtn);
    await waitFor(() => expect(approvalAuthHeaders).toEqual(["Bearer op-g5-jwt"]));

    // A pending decision retains its lease on attempts to close the panel, leave HITL, or switch role.
    fireEvent.click(screen.getByRole("button", { name: "Đóng bảng ban quản lý" }));
    fireEvent.click(screen.getByRole("tab", { name: /Tổng quan/ }));
    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    expect(screen.getByRole("tab", { name: /Duyệt HITL/ }).getAttribute("aria-selected")).toBe("true");
    expect(clockHoldEvents).toHaveLength(freeze ? 1 : 0);

    readClock.mockClear();
    await act(async () => settleApproval(Response.json({ approval_id: "ap-op-1", status: "approved", executed: true })));
    await screen.findByText(/Đã duyệt và thực thi thành công/);
    if (freeze) {
      await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "DELETE", auth: "Bearer op-g5-jwt" }));
      await waitFor(() => expect(readClock).toHaveBeenCalled());
    } else expect(clockHoldEvents).toHaveLength(0);
    await waitFor(() => expect(screen.getByTestId("workspace-clock-status").textContent).toMatch(/Đã tạm dừng.*0 hold/));

    // 4. Switch to Resident -> keeps SAME Live WebSocket open, releases Operator hold, hides Battle button, stays read-only on "Lịch sạc" with NO Resident hold yet
    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    expect(sockets).toHaveLength(1);
    expect(sockets[0].close).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /⚔️ Battle Mode/i })).toBeNull();
    if (freeze) await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "DELETE", auth: "Bearer op-g5-jwt" }));
    expect(clockHoldEvents.some((e) => e.auth === "Bearer res-g5-jwt")).toBe(false);

    assertCameraRow("Giao diện điện thoại Cư dân");

    // 5. Opening "Đặt lịch" acquires Resident clock hold; confirming booking uses Resident JWT, switches back to "Lịch sạc" and releases Resident hold
    fireEvent.click(screen.getByRole("tab", { name: "Đặt lịch" }));
    if (freeze) await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "POST", auth: "Bearer res-g5-jwt" }));
    const quoteBtn = await screen.findByRole("button", { name: "Xem phương án sạc" });
    await waitFor(() => expect((quoteBtn as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(quoteBtn);
    const confirmBtn = await screen.findByRole("button", { name: "Xác nhận đặt lịch" });
    fireEvent.click(confirmBtn);
    await waitFor(() => expect(bookingAuthHeaders).toEqual(["Bearer res-g5-jwt", "Bearer res-g5-jwt"]));
    if (freeze) await waitFor(() => expect(clockHoldEvents).toContainEqual({ method: "DELETE", auth: "Bearer res-g5-jwt" }));
    else expect(clockHoldEvents).toHaveLength(0);

    // 6. Close Resident phone
    fireEvent.click(screen.getByRole("button", { name: "Đóng bảng cư dân" }));
    assertCameraRow();

    // 7. Switch back to Operator -> same Live WS still active; Battle opens, WS 4401 closes it, re-login does NOT reopen, zero static replay fetch
    fireEvent.click(screen.getByRole("button", { name: /2\. Ban quản lý/ }));
    expect(sockets).toHaveLength(1);
    if (!screen.queryByRole("button", { name: "Mở Battle Mode" })) fireEvent.click(screen.getByRole("button", { name: /Bảng Ban quản lý/ }));
    fireEvent.click(screen.getByRole("button", { name: "Mở Battle Mode" }));
    await screen.findByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i });
    await act(async () => {
      sockets[0].onclose?.({ code: 4401, reason: "expired" });
    });
    expect(getDemoRoleSession("operator")).toBeNull();
    expect(getDemoRoleSession("resident")?.token).toBe("res-g5-jwt");
    expect(screen.queryByRole("dialog", { name: /Battle Mode — Đối chứng thuật toán độc lập/i })).toBeNull();
    expect(fetchedUrls.some((u) => u.includes("/demo/traces/"))).toBe(false);

    // Re-login Operator -> reconnects Live WS -> Battle stays closed until explicitly clicked
    if (!screen.queryByRole("button", { name: "Vào vận hành cục bộ" })) fireEvent.click(screen.getByRole("button", { name: /Bảng Ban quản lý/ }));
    const submitLogin = await screen.findByRole<HTMLButtonElement>("button", { name: "Vào vận hành cục bộ" });
    expect(screen.getByLabelText("Email Operator")).toBeTruthy();
    assertCameraRow("Bảng điều khiển Ban quản lý");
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

  it("R2: ResidentBookingForm auto-adjusts deadline after arrival_time (including midnight rollover) and never submits arrival > deadline", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/vehicles") {
        return { data: [{ vehicle_id: "car-vf8", model_id: "model-vf8", nickname: "Xe VF8", is_default: true, vehicle_model: "VF8_NEW_2026", display_name: "VinFast VF8" }], response: new Response() } as never;
      }
      if (path === "/api/v1/tariff/at") {
        return { data: { at: "2026-11-23T20:00:00+07:00", weekday: 1, period: "peak", window: "17:30–22:30", price_vnd_per_kwh: 4212, vat_included: false, purpose: "grid_procurement" }, response: new Response() } as never;
      }
      if (path === "/api/v1/tariff") {
        return { data: { currency: "VND", verified: false, source: "Synthetic", periods: [] }, response: new Response() } as never;
      }
      if (path === "/api/v1/auth/me") {
        return { data: { user_id: "res-1", role: "resident", display_name: "Res", vehicle_model: "VF8_NEW_2026", default_vehicle_id: "car-vf8" }, response: new Response() } as never;
      }
      if (path === "/api/v1/energy-estimates") {
        return { data: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });
    const submittedPayloads: Array<{ arrival_time?: string | null; deadline: string; mode: string }> = [];
    vi.spyOn(api, "POST").mockImplementation(async (path: string, init?: { body?: typeof submittedPayloads[number] }) => {
      if (path === "/api/v1/resident/quotes" && init?.body) {
        submittedPayloads.push(init.body);
        return {
          data: {
            feasible: true,
            connector_id: "DC-01-1",
            planned_start: init.body.arrival_time ?? "2026-11-23T22:30:00+07:00",
            planned_end: init.body.deadline,
            energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 },
            estimated_cost_vnd: 120000,
            certainty: "estimate",
            approvals_pending_for_booking: 0,
            approvals_pending_for_others: 0,
          },
          response: new Response(),
        } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    render(
      <QueryClientProvider client={qc}>
        <StationClockContext.Provider
          value={{
            stationNowIso: "2026-11-23T20:30:00+07:00",
            timezone: "Asia/Ho_Chi_Minh",
            paused: true,
            timeScale: 60,
            state: "paused",
          }}
        >
          <ResidentBookingForm />
        </StationClockContext.Provider>
      </QueryClientProvider>,
    );

    // The form opens as a reservation at the earliest slot (20:30).
    await screen.findByText(/VinFast VF8/);
    expect(screen.queryByRole("button", { name: "Tại bãi" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Đặt trước" })).toBeNull();

    // Advance arrival hour from 20:30 -> 22:30 (past 21:00 deadline)
    const arrivalHour = screen.getByRole("spinbutton", { name: "Giờ dự kiến đến bãi — giờ" });
    fireEvent.keyDown(arrivalHour, { key: "ArrowUp" });
    fireEvent.keyDown(arrivalHour, { key: "ArrowUp" });

    // Submit quote -> deadline must be strictly after arrival_time (auto-adjusted to 23:00)
    fireEvent.click(screen.getByRole("button", { name: "Xem phương án sạc" }));
    await waitFor(() => expect(submittedPayloads).toHaveLength(1));
    expect(submittedPayloads[0].mode).toBe("reservation");
    expect(submittedPayloads[0].arrival_time).toBe("2026-11-23T22:30:00+07:00");
    expect(submittedPayloads[0].deadline).toBe("2026-11-23T23:00:00+07:00");
    expect(Date.parse(submittedPayloads[0].deadline)).toBeGreaterThan(Date.parse(submittedPayloads[0].arrival_time!));

    // Return to form and push arrival to 23:30 -> deadline rolls over past midnight to 00:00 next day
    fireEvent.click(screen.getByRole("button", { name: "Sửa yêu cầu" }));
    const arrivalHourAgain = screen.getByRole("spinbutton", { name: "Giờ dự kiến đến bãi — giờ" });
    fireEvent.keyDown(arrivalHourAgain, { key: "ArrowUp" });
    fireEvent.click(screen.getByRole("button", { name: "Xem phương án sạc" }));
    await waitFor(() => expect(submittedPayloads).toHaveLength(2));
    expect(submittedPayloads[1].arrival_time).toBe("2026-11-23T23:30:00+07:00");
    expect(submittedPayloads[1].deadline).toBe("2026-11-24T00:00:00+07:00");
    expect(Date.parse(submittedPayloads[1].deadline)).toBeGreaterThan(Date.parse(submittedPayloads[1].arrival_time!));
  });

  it("R4: ResidentBookingForm renders infeasible alternatives (requiring re-quote) and certainty='conditional' approval dependency", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/vehicles") {
        return { data: [{ vehicle_id: "car-vf8", model_id: "model-vf8", nickname: "Xe VF8", is_default: true, vehicle_model: "VF8_NEW_2026", display_name: "VinFast VF8" }], response: new Response() } as never;
      }
      if (path === "/api/v1/tariff/at") {
        return { data: { at: "2026-11-23T20:00:00+07:00", weekday: 1, period: "peak", window: "17:30–22:30", price_vnd_per_kwh: 4212, vat_included: false, purpose: "grid_procurement" }, response: new Response() } as never;
      }
      if (path === "/api/v1/tariff") {
        return { data: { currency: "VND", verified: false, source: "Synthetic", periods: [] }, response: new Response() } as never;
      }
      if (path === "/api/v1/auth/me") {
        return { data: { user_id: "res-1", role: "resident", display_name: "Res", vehicle_model: "VF8_NEW_2026", default_vehicle_id: "car-vf8" }, response: new Response() } as never;
      }
      if (path === "/api/v1/energy-estimates") {
        return { data: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    let quoteCall = 0;
    const postSpy = vi.spyOn(api, "POST").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/quotes") {
        quoteCall += 1;
        if (quoteCall === 1) {
          return {
            data: {
              feasible: false,
              connector_id: null,
              queue_position: 3,
              planned_start: null,
              planned_end: null,
              energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 80, battery_energy_kwh: 43.8, grid_energy_kwh: 46.1, efficiency: 0.95 },
              estimated_cost_vnd: null,
              reasons: ["Công suất còn lại trước hạn không đủ cho 80%"],
              assumptions: ["Tính theo tải hiện tại của trạm"],
              certainty: "estimate",
              approvals_pending_for_booking: 0,
              approvals_pending_for_others: 0,
              alternatives: [
                { kind: "lower_target", description: "Giảm mục tiêu xuống 60%", soc_target: 60 },
              ],
            },
            response: new Response(),
          } as never;
        }
        return {
          data: {
            feasible: true,
            connector_id: "DC-01-1",
            planned_start: "2026-11-23T20:05:00+07:00",
            planned_end: "2026-11-23T20:45:00+07:00",
            slack_minutes: 15,
            energy: { vehicle_model: "VF8_NEW_2026", soc_now: 30, soc_target: 60, battery_energy_kwh: 26.3, grid_energy_kwh: 27.7, efficiency: 0.95 },
            estimated_cost_vnd: 75000,
            reasons: ["Đủ công suất nếu đề nghị điều chỉnh được phê duyệt"],
            assumptions: ["Không có sự cố sụt nguồn mới"],
            certainty: "conditional",
            approvals_pending_for_booking: 1,
            approvals_pending_for_others: 2,
            alternatives: [],
          },
          response: new Response(),
        } as never;
      }
      return { error: { detail: "unexpected" }, response: new Response(null, { status: 500 }) } as never;
    });

    render(
      <QueryClientProvider client={qc}>
        <StationClockContext.Provider
          value={{
            stationNowIso: "2026-11-23T20:00:00+07:00",
            timezone: "Asia/Ho_Chi_Minh",
            paused: true,
            timeScale: 60,
            state: "paused",
          }}
        >
          <ResidentBookingForm />
        </StationClockContext.Provider>
      </QueryClientProvider>,
    );

    await screen.findByText(/VinFast VF8/);
    fireEvent.click(screen.getByRole("button", { name: "Xem phương án sạc" }));

    // Infeasible proposal displays reasons and alternatives, confirm button disabled
    await screen.findByTestId("proposal-alternatives");
    expect(screen.getByText(/Chưa kịp giờ lấy xe/)).toBeTruthy();
    expect(screen.getByText(/Công suất còn lại trước hạn không đủ cho 80%/)).toBeTruthy();
    expect(screen.getByText("Giảm mục tiêu xuống 60%")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Xác nhận đặt lịch" }) as HTMLButtonElement).disabled).toBe(true);

    // Applying alternative automatically re-quotes (NEVER auto-confirms)
    fireEvent.click(screen.getByRole("button", { name: "Áp dụng để tính lại" }));
    await waitFor(() => expect(postSpy).toHaveBeenCalledTimes(2));
    expect(postSpy.mock.calls[1][0]).toBe("/api/v1/resident/quotes");
    expect(postSpy.mock.calls[1][1]).toMatchObject({ body: { soc_target: 60 } });

    // Fresh conditional feasible proposal -> explicit confirmation (NOT auto-booked).
    const conditionalBox = await screen.findByTestId("proposal-conditional");
    expect(screen.getByText("Ước tính kịp giờ lấy xe")).toBeTruthy();
    expect(conditionalBox.textContent).toContain("1 đề nghị cho xe của bạn");
    expect(conditionalBox.textContent).toContain("2 đề nghị khác trong trạm");
    expect(screen.getByText(/Không có sự cố sụt nguồn mới/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Xác nhận đặt lịch" }) as HTMLButtonElement).disabled).toBe(false);
    expect(postSpy).toHaveBeenCalledTimes(2);
  });
});
