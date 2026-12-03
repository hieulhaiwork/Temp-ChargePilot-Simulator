import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OperatorControlPanel } from "@/components/operator/OperatorControlPanel";
import { nowRoundedMinutes, slotToIso } from "@/components/resident/BookingControls";
import { MissingSlotsQuickFill } from "@/components/resident/ChatPanel";
import { NegotiationCard } from "@/components/resident/NegotiationCard";
import { ResidentPhonePanel } from "@/components/resident/ResidentPhonePanel";
import type { components } from "@/lib/api/schema";
import { ApiClientContext } from "@/lib/api/apiScope";
import type { DemoClockStatus } from "@/lib/interactive/clockClient";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/interactive/sessionStore";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import { useLiveClockStatus } from "@/lib/interactive/useLiveClockStatus";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";

let mockChatBusy = false;

vi.mock("@/components/resident/ChatPanel", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/resident/ChatPanel")>();
  return {
    ...actual,
    ChatPanel: ({ role }: { role: string }) => {
      useReportInteractionBusy(mockChatBusy);
      return <div data-testid={`mock-chat-${role}`}>ChatPanel({role})</div>;
    },
  };
});

const BASE_SNAPSHOT: DemoWorldSnapshot = {
  sourceKind: "live",
  sourceLabel: "LIVE",
  profileId: "hybrid_9port",
  scenarioId: "hybrid_evening",
  policyId: "M3a",
  timezone: "Asia/Ho_Chi_Minh",
  minuteIndex: 0,
  stationNowIso: "2026-12-02T18:30:00+07:00",
  gridInputKw: 40,
  gridOutputKw: 38,
  gridInputLimitKw: 260,
  bays: [],
  queueBookingIds: [],
  vehicles: [],
  events: [],
};

const CLOCK_FROZEN_RESPONSE = {
  hold_id: "operator-hold-1",
  ttl_seconds: 120,
  clock: {
    station_now: "2026-12-02T18:30:00+07:00",
    time_scale: 60,
    state: "paused",
    paused: true,
    pause_reason: "interaction_freeze",
    active_hold_count: 1,
    safety_hold: false,
    hold_ttl_seconds: 120,
    heartbeat_interval_seconds: 30,
  },
};

function makeJsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("G2 Demo clock freeze & station time helpers", () => {
  beforeEach(() => {
    mockChatBusy = false;
    resetAllDemoSessions();
  });

  afterEach(() => {
    mockChatBusy = false;
    cleanup();
    resetAllDemoSessions();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("C3/C4: Live drawer acquires hold before rendering ChatPanel and releases on unmount", async () => {
    setDemoRoleSession({
      role: "operator",
      userId: "op-1",
      displayName: "Operator",
      token: "op-jwt-token",
    });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        return makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: body.hold_id ?? "operator-hold-1" });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
        return makeJsonResponse({
          hold_id: "operator-hold-1",
          released: true,
          clock: { ...CLOCK_FROZEN_RESPONSE.clock, state: "running", paused: false, active_hold_count: 0 },
        });
      }
      return makeJsonResponse({}, 404);
    });

    const { unmount } = render(
      <OperatorControlPanel
        liveReady
        snapshot={BASE_SNAPSHOT}
        canOpenBattle={false}
        onOpenBattle={vi.fn()}
        onClose={vi.fn()}
        onSwitchToResident={vi.fn()}
      />,
    );

    // R1: Default "Trạm & Lịch" is read-only monitoring and MUST NOT acquire a clock hold.
    expect(screen.getByText(/Quan sát trạm LIVE/i)).toBeTruthy();
    expect(
      fetchMock.mock.calls.some(([req, init]) => {
        const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
        const method = init?.method ?? (req instanceof Request ? req.method : "GET");
        return url.includes("/api/v1/demo/clock/holds") && method === "POST";
      }),
    ).toBe(false);

    // Switching to AI Copilot acquires hold before rendering ChatPanel.
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));
    await waitFor(() => {
      expect(screen.getByTestId("mock-chat-operator")).toBeTruthy();
    });
    expect(screen.getByText(/đã tạm dừng/i)).toBeTruthy();

    unmount();
    await waitFor(() => {
      const deleteCall = fetchMock.mock.calls.find(([req, init]) => {
        const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
        const method = init?.method ?? (req instanceof Request ? req.method : "GET");
        return url.includes("/api/v1/demo/clock/holds/operator-") && method === "DELETE";
      });
      expect(deleteCall).toBeTruthy();
    });
  });

  it("R1: Read-only Operator/Resident views & Battle Mode do not hold clock; switching off active tabs releases hold", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Operator", token: "op-jwt-r1" });
    setDemoRoleSession({ role: "resident", userId: "res-1", displayName: "Resident", token: "res-jwt-r1" });
    const holdCalls: { method: string; auth: string }[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      const auth = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined)).get("Authorization") ?? "";
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
        holdCalls.push({ method, auth });
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        return makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: body.hold_id });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
        holdCalls.push({ method, auth });
        return makeJsonResponse({ hold_id: "x", released: true, clock: { ...CLOCK_FROZEN_RESPONSE.clock, paused: false, active_hold_count: 0 } });
      }
      if (url.includes("/api/v1/resident/session")) return makeJsonResponse({ booking: null });
      if (url.includes("/api/v1/resident/queue")) return makeJsonResponse({ position: null, queue_length: 0 });
      if (url.includes("/api/v1/resident/profile")) {
        return makeJsonResponse({ display_name: "Resident", vehicle_model: null, default_soc_target: 80, consent: { max_start_delay_minutes: 30, allow_power_reduction: true, emergency_curtailment: true } });
      }
      if (url.includes("/api/v1/resident/notifications")) return makeJsonResponse([]);
      if (url.includes("/api/v1/resident/negotiations")) return makeJsonResponse([]);
      if (url.includes("/api/v1/resident/approvals")) return makeJsonResponse([]);
      if (url.includes("/api/v1/vehicles")) return makeJsonResponse([]);
      if (url.includes("/api/v1/tariff")) return makeJsonResponse({ currency: "VND", verified: false, source: "Synthetic", periods: [] });
      if (url.includes("/api/v1/auth/me")) return makeJsonResponse({ user_id: "res-1", role: "resident", display_name: "Resident" });
      if (url.includes("/api/v1/operator/")) return makeJsonResponse([]);
      return makeJsonResponse({ items: [], has_more: false, next_cursor: null });
    });

    const opProps = {
      liveReady: true,
      snapshot: BASE_SNAPSHOT,
      canOpenBattle: true,
      onOpenBattle: vi.fn(),
      onClose: vi.fn(),
      onSwitchToResident: vi.fn(),
    };
    const { rerender, unmount } = render(<OperatorControlPanel {...opProps} />);

    // Default "Trạm & Lịch" -> 0 holds
    expect(holdCalls).toHaveLength(0);

    // Copilot -> acquires hold; back to "Trạm & Lịch" -> releases hold
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));
    await waitFor(() => expect(screen.getByTestId("mock-chat-operator")).toBeTruthy());
    expect(holdCalls).toEqual([{ method: "POST", auth: "Bearer op-jwt-r1" }]);

    fireEvent.click(screen.getByRole("tab", { name: /Trạm & Lịch/ }));
    await waitFor(() => expect(holdCalls).toHaveLength(2));
    expect(holdCalls[1]).toEqual({ method: "DELETE", auth: "Bearer op-jwt-r1" });

    // Copilot again, then Battle Mode opens -> immediately releases hold
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));
    await waitFor(() => expect(screen.getByTestId("mock-chat-operator")).toBeTruthy());
    rerender(<OperatorControlPanel {...opProps} battleOpen />);
    await waitFor(() => expect(holdCalls.filter((c) => c.method === "DELETE")).toHaveLength(2));
    unmount();

    // Resident phone panel: read-only tabs ("Lịch sạc", "Hồ sơ", "Thông báo") create 0 holds
    const resStartCount = holdCalls.length;
    const resRender = render(
      <ResidentPhonePanel
        liveReady
        snapshot={BASE_SNAPSHOT}
        onClose={vi.fn()}
        onSwitchToOperator={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("tab", { name: "Hồ sơ" }));
    fireEvent.click(screen.getByRole("tab", { name: "Thông báo" }));
    fireEvent.click(screen.getByRole("tab", { name: "Lịch sạc" }));
    await new Promise((r) => setTimeout(r, 30));
    expect(holdCalls.slice(resStartCount)).toHaveLength(0);

    // Switching to "Đặt lịch" acquires Resident hold; returning to "Lịch sạc" releases it
    fireEvent.click(screen.getByRole("tab", { name: "Đặt lịch" }));
    await waitFor(() =>
      expect(holdCalls.slice(resStartCount)).toContainEqual({ method: "POST", auth: "Bearer res-jwt-r1" }),
    );
    fireEvent.click(screen.getByRole("tab", { name: "Lịch sạc" }));
    await waitFor(() =>
      expect(holdCalls.slice(resStartCount)).toContainEqual({ method: "DELETE", auth: "Bearer res-jwt-r1" }),
    );
    resRender.unmount();
  });

  it("C6: Failed acquire shows error alert and does NOT show fake pause or open ChatPanel", async () => {
    setDemoRoleSession({
      role: "operator",
      userId: "op-1",
      displayName: "Operator",
      token: "op-jwt-token",
    });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      return makeJsonResponse({ detail: "Trạm đang có sự cố an toàn chờ xử lý" }, 409);
    });

    render(
      <OperatorControlPanel
        liveReady
        snapshot={BASE_SNAPSHOT}
        canOpenBattle={false}
        onOpenBattle={vi.fn()}
        onClose={vi.fn()}
        onSwitchToResident={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Không thể xác nhận tạm dừng");
    });
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    expect(screen.queryByText(/đã tạm dừng/i)).toBeNull();
  });

  it("C8: BookingControls and NegotiationCard ExpiryCountdown follow authoritative station time & pause", () => {
    // BookingControls across midnight rollover using station time instead of browser wall clock.
    const lateStationIso = "2026-12-02T23:47:00+07:00";
    expect(nowRoundedMinutes(lateStationIso)).toBe(23 * 60 + 50);
    expect(slotToIso({ hour: 1, minute: 15, dayOffset: 1 }, lateStationIso)).toBe("2026-12-03T01:15:00+07:00");

    // NegotiationCard ExpiryCountdown stays frozen when stationClock.paused === true.
    vi.useFakeTimers();
    const proposal: components["schemas"]["ResidentProposal"] = {
      proposal_id: "prop-1",
      booking_id: "bk-1",
      status: "proposed",
      version: 1,
      expires_at: "2026-12-02T18:40:00+07:00",
      server_now: "2026-12-02T18:30:00+07:00",
      explanation: "Cần điều chỉnh lịch sạc",
      original: { target_soc_pct: 80, deadline: "2026-12-02T20:00:00+07:00" },
      current: { target_soc_pct: 80, deadline: "2026-12-02T20:00:00+07:00" },
      current_predicted_shortfall_kwh: 5.0,
      applied: false,
      options: [],
    };
    const frozenClock: StationClockSnapshot = {
      stationNowIso: "2026-12-02T18:30:00+07:00",
      timezone: "Asia/Ho_Chi_Minh",
      paused: true,
      timeScale: 60,
      state: "paused",
    };
    const qc = new QueryClient();
    const dummyApi = {} as never;
    render(
      <QueryClientProvider client={qc}>
        <ApiClientContext.Provider value={dummyApi}>
          <StationClockContext.Provider value={frozenClock}>
            <NegotiationCard proposal={proposal} />
          </StationClockContext.Provider>
        </ApiClientContext.Provider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Hết hạn sau 10:00/)).toBeTruthy();
    act(() => {
      vi.advanceTimersByTime(120_000);
    });
    // Still 10:00 left after 2 real minutes because station clock is paused!
    expect(screen.getByText(/Hết hạn sau 10:00/)).toBeTruthy();
  });

  it("T03 (P1-04A): Hanging heartbeat past TTL exits frozen state and blocks interaction", async () => {
    vi.useFakeTimers();
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-t03" });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        return makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: body.hold_id });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "PATCH") {
        return new Promise<Response>(() => {}); // hanging heartbeat
      }
      return makeJsonResponse({ hold_id: "x", released: true, clock: { ...CLOCK_FROZEN_RESPONSE.clock, paused: false } });
    });

    render(
      <OperatorControlPanel
        liveReady
        snapshot={BASE_SNAPSHOT}
        canOpenBattle={false}
        onOpenBattle={vi.fn()}
        onClose={vi.fn()}
        onSwitchToResident={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId("mock-chat-operator")).toBeTruthy();

    await act(async () => {
      vi.advanceTimersByTime(121_000);
    });
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain("Không thể xác nhận tạm dừng");
  });

  it("T04 & T05 (P1-04B/race): Reactivating returns to acquiring and late acquire response cleans up", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-t04" });
    let postCount = 0;
    let resolveSecondPost!: (res: Response) => void;
    let secondHoldId = "";
    const deletedHolds: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
        postCount += 1;
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        if (postCount === 1) {
          return makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: body.hold_id });
        }
        secondHoldId = body.hold_id;
        return new Promise<Response>((resolve) => {
          resolveSecondPost = resolve;
        });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
        deletedHolds.push(url.split("/").pop() ?? "");
        return makeJsonResponse({ hold_id: "x", released: true, clock: { ...CLOCK_FROZEN_RESPONSE.clock, paused: false } });
      }
      return makeJsonResponse({}, 404);
    });

    const props = {
      snapshot: BASE_SNAPSHOT,
      canOpenBattle: false,
      onOpenBattle: vi.fn(),
      onClose: vi.fn(),
      onSwitchToResident: vi.fn(),
    };
    const { rerender, unmount } = render(<OperatorControlPanel {...props} liveReady />);
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));
    await waitFor(() => expect(screen.getByTestId("mock-chat-operator")).toBeTruthy());

    // Deactivate (Live unverified) -> releases first hold
    rerender(<OperatorControlPanel {...props} liveReady={false} />);
    await waitFor(() => expect(deletedHolds.length).toBe(1));

    // Reactivate with same session while second POST is pending -> MUST be acquiring (NOT stale frozen!)
    rerender(<OperatorControlPanel {...props} liveReady />);
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    expect(screen.getByText(/Đang xác nhận đóng băng/)).toBeTruthy();

    // Unmount before second POST resolves, then resolve late -> cleans up secondHoldId
    unmount();
    await waitFor(() => expect(secondHoldId).not.toBe(""));
    resolveSecondPost(makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: secondHoldId }));
    await waitFor(() => expect(deletedHolds).toContain(secondHoldId));
  });

  it("R2: Busy mutation keeps the lease and logout blocks interaction before a delayed release", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-logout" });
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const deleteAuthHeaders: string[] = [];
    const acquiredHolds: string[] = [];
    const onClockStatusChange = vi.fn();
    let resolveHeartbeat: ((response: Response) => void) | undefined;
    let resolveDelete: ((response: Response) => void) | undefined;
    let heartbeatCount = 0;
    let chatWasOpenAtDelete = true;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/demo/clock/holds") && method === "POST") {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        acquiredHolds.push(body.hold_id);
        return makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: body.hold_id });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "PATCH") {
        heartbeatCount += 1;
        return new Promise<Response>((resolve) => { resolveHeartbeat = resolve; });
      }
      if (url.includes("/api/v1/demo/clock/holds/") && method === "DELETE") {
        const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
        deleteAuthHeaders.push(headers.get("Authorization") ?? "");
        if (deleteAuthHeaders.length > 1) return makeJsonResponse({ released: true });
        chatWasOpenAtDelete = screen.queryByTestId("mock-chat-operator") !== null;
        return new Promise<Response>((resolve) => { resolveDelete = resolve; });
      }
      return makeJsonResponse({}, 404);
    });

    mockChatBusy = true;
    const onClose = vi.fn();
    const onSwitchRole = vi.fn();
    const drawerProps = {
      snapshot: BASE_SNAPSHOT,
      canOpenBattle: false,
      onOpenBattle: vi.fn(),
      onClose,
      onSwitchToResident: onSwitchRole,
      onClockStatusChange,
    };
    const { rerender } = render(<OperatorControlPanel {...drawerProps} liveReady />);
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));

    await waitFor(() => expect(screen.getByTestId("mock-chat-operator")).toBeTruthy());
    // While mutation busy: close, logout, and switch-role are disabled and do not fire
    const closeBtn = screen.getByRole("button", { name: "Đóng bảng ban quản lý" }) as HTMLButtonElement;
    const logoutBtn = screen.getByRole("button", { name: /Đăng xuất Operator/ }) as HTMLButtonElement;
    const switchBtn = screen.getByRole("button", { name: /Sang giao diện Cư dân/ }) as HTMLButtonElement;
    await waitFor(() => expect(closeBtn.disabled).toBe(true));
    expect(logoutBtn.disabled).toBe(true);
    expect(switchBtn.disabled).toBe(true);
    fireEvent.click(closeBtn);
    fireEvent.click(switchBtn);
    expect(onClose).not.toHaveBeenCalled();
    expect(onSwitchRole).not.toHaveBeenCalled();

    // Disconnection blocks new input while a protected mutation still owns the lease.
    rerender(<OperatorControlPanel {...drawerProps} liveReady={false} />);
    expect(screen.getByTestId("mock-chat-operator").closest("[hidden][inert]")).toBeTruthy();
    expect(closeBtn.disabled).toBe(true);
    expect(deleteAuthHeaders).toHaveLength(0);
    rerender(<OperatorControlPanel {...drawerProps} liveReady />);
    expect(screen.getByTestId("mock-chat-operator").closest("[hidden]")).toBeNull();

    // Mutation finishes -> logout releases hold using exact session JWT BEFORE clearing session
    mockChatBusy = false;
    rerender(<OperatorControlPanel {...drawerProps} liveReady snapshot={{ ...BASE_SNAPSHOT, minuteIndex: 1 }} />);
    await waitFor(() => expect(logoutBtn.disabled).toBe(false));
    fireEvent(document, new Event("visibilitychange"));
    await waitFor(() => expect(resolveHeartbeat).toBeDefined());
    fireEvent.click(logoutBtn);
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    await waitFor(() => expect(deleteAuthHeaders).toContain("Bearer op-jwt-logout"));
    expect(chatWasOpenAtDelete).toBe(false);
    expect(getDemoRoleSession("operator")?.token).toBe("op-jwt-logout");

    await act(async () => {
      resolveHeartbeat?.(makeJsonResponse({ ...CLOCK_FROZEN_RESPONSE, hold_id: acquiredHolds[0] }));
    });
    await act(async () => { fireEvent(document, new Event("visibilitychange")); });
    expect(heartbeatCount).toBe(1);
    expect(onClockStatusChange).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();

    await act(async () => { resolveDelete?.(makeJsonResponse({ detail: "release unavailable" }, 503)); });
    await waitFor(() => expect(getDemoRoleSession("operator")).toBeNull());
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    expect(deleteAuthHeaders).toEqual(["Bearer op-jwt-logout"]);

    act(() => {
      setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-new" });
    });
    fireEvent.click(screen.getByRole("tab", { name: /AI Copilot/ }));
    await screen.findByTestId("mock-chat-operator");
    expect(acquiredHolds).toHaveLength(2);
    expect(acquiredHolds[1]).not.toBe(acquiredHolds[0]);
  });

  it("R3: Clock confirmations share a 15-second freshness deadline scoped to the Live connection", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
    const { generation } = setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-clock" });
    const paused: DemoClockStatus = { ...CLOCK_FROZEN_RESPONSE.clock, state: "paused", pause_reason: "interaction_freeze" };
    const running: DemoClockStatus = { ...paused, state: "running", paused: false, pause_reason: null, active_hold_count: 0 };
    let pollResponse: DemoClockStatus | null = null;
    let deferPoll = false;
    let resolveOldPoll: ((response: Response) => void) | undefined;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/api/v1/demo/capability")) {
        return makeJsonResponse({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (deferPoll) return new Promise<Response>((resolve) => { resolveOldPoll = resolve; });
      return pollResponse ? makeJsonResponse(pollResponse) : makeJsonResponse({}, 503);
    });
    const { result, rerender } = renderHook(({ enabled }) => useLiveClockStatus(enabled, generation), {
      initialProps: { enabled: true },
    });
    const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

    expect(result.current.status).toBeNull();
    act(() => result.current.apply(paused));
    await advance(14_000);
    expect(result.current.status).toEqual(paused);
    const renewed = { ...paused, active_hold_count: 2 };
    act(() => result.current.apply(renewed));
    await advance(14_999);
    expect(result.current.status).toEqual(renewed);
    await advance(1);
    expect(result.current.status).toBeNull();

    act(() => result.current.apply(paused));
    await advance(14_000);
    pollResponse = running;
    await act(async () => result.current.refresh());
    expect(result.current.status).toEqual(running);
    pollResponse = null;
    await advance(14_999);
    expect(result.current.status).toEqual(running);
    await advance(1);
    expect(result.current.status).toBeNull();

    deferPoll = true;
    await act(async () => result.current.refresh());
    expect(resolveOldPoll).toBeDefined();
    const oldApply = result.current.apply;
    rerender({ enabled: false });
    deferPoll = false;
    rerender({ enabled: true });
    act(() => result.current.apply(renewed));
    await act(async () => {
      oldApply(running);
      resolveOldPoll?.(makeJsonResponse(running));
    });
    expect(result.current.status).toEqual(renewed);
  });

  it("P2-02: MissingSlotsQuickFill across midnight submits '00:15 ngày mai' and hides standalone link when embedded", () => {
    const onSubmit = vi.fn();
    const lateClock: StationClockSnapshot = {
      stationNowIso: "2026-12-02T23:45:00+07:00",
      timezone: "Asia/Ho_Chi_Minh",
      paused: true,
      timeScale: 60,
      state: "paused",
    };
    render(
      <StationClockContext.Provider value={lateClock}>
        <MissingSlotsQuickFill
          draft={{ soc_now: 40, soc_target: 80, zone: "AC", deadline: "2026-12-03T07:00:00+07:00" }}
          sliderSoc={40}
          onSliderSocChange={vi.fn()}
          embedded
          onSubmit={onSubmit}
        />
      </StationClockContext.Provider>,
    );

    expect(screen.queryByText("Mở form đầy đủ")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Đặt lịch hẹn" }));
    fireEvent.click(screen.getByRole("button", { name: "Gửi thông tin còn thiếu" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0]).toContain("00:15 ngày mai");
    expect(onSubmit.mock.calls[0][0]).not.toContain("hôm nay");
  });
});
