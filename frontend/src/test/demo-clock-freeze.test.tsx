import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DemoAssistantDrawer } from "@/components/demo/DemoAssistantDrawer";
import { nowRoundedMinutes, slotToIso } from "@/components/resident/BookingControls";
import { NegotiationCard } from "@/components/resident/NegotiationCard";
import type { components } from "@/lib/api/schema";
import { ApiClientContext } from "@/lib/api/apiScope";
import { resetAllDemoSessions, setDemoRoleSession } from "@/lib/demo/demoSessionStore";
import type { DemoWorldSnapshot } from "@/lib/demo/contract";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";

vi.mock("@/components/resident/ChatPanel", () => ({
  ChatPanel: ({ role }: { role: string }) => <div data-testid={`mock-chat-${role}`}>ChatPanel({role})</div>,
}));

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
    resetAllDemoSessions();
  });

  afterEach(() => {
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
        return makeJsonResponse(CLOCK_FROZEN_RESPONSE);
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
      <DemoAssistantDrawer
        role="operator"
        sourceMode="live"
        snapshot={BASE_SNAPSHOT}
        bundle={null}
        activeHeroOverride={null}
        pendingHeroOverride={null}
        onJumpToMinute={vi.fn()}
        onApplyHeroClone={vi.fn()}
        onClearHeroClone={vi.fn()}
        onClose={vi.fn()}
        onSwitchRole={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("mock-chat-operator")).toBeTruthy();
    });
    expect(screen.getByText(/Đã tạm dừng/)).toBeTruthy();

    unmount();
    await waitFor(() => {
      const deleteCall = fetchMock.mock.calls.find(([req, init]) => {
        const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
        const method = init?.method ?? (req instanceof Request ? req.method : "GET");
        return url.includes("/api/v1/demo/clock/holds/operator-hold-1") && method === "DELETE";
      });
      expect(deleteCall).toBeTruthy();
    });
  });

  it("C5: Replay mode NEVER calls /api/v1/demo/clock/holds", async () => {
    setDemoRoleSession({
      role: "operator",
      userId: "op-1",
      displayName: "Operator",
      token: "op-jwt-token",
    });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(makeJsonResponse({}));

    render(
      <DemoAssistantDrawer
        role="operator"
        sourceMode="replay"
        snapshot={{ ...BASE_SNAPSHOT, sourceKind: "replay" }}
        bundle={null}
        activeHeroOverride={null}
        pendingHeroOverride={null}
        onJumpToMinute={vi.fn()}
        onApplyHeroClone={vi.fn()}
        onClearHeroClone={vi.fn()}
        onClose={vi.fn()}
        onSwitchRole={vi.fn()}
      />,
    );

    expect(screen.getByTestId("mock-chat-operator")).toBeTruthy();
    const clockCalls = fetchMock.mock.calls.filter(([req]) => {
      const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
      return url.includes("/api/v1/demo/clock");
    });
    expect(clockCalls).toHaveLength(0);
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
      <DemoAssistantDrawer
        role="operator"
        sourceMode="live"
        snapshot={BASE_SNAPSHOT}
        bundle={null}
        activeHeroOverride={null}
        pendingHeroOverride={null}
        onJumpToMinute={vi.fn()}
        onApplyHeroClone={vi.fn()}
        onClearHeroClone={vi.fn()}
        onClose={vi.fn()}
        onSwitchRole={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Không thể xác nhận tạm dừng");
    });
    expect(screen.queryByTestId("mock-chat-operator")).toBeNull();
    expect(screen.queryByText(/Đã tạm dừng/)).toBeNull();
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
});
