import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChatPanel } from "@/components/resident/ChatPanel";
import type { components } from "@/lib/api/schema";
import { clearSession, getSession, setSession } from "@/lib/auth/session";
import { RoleSessionProvider as DemoRoleSessionProvider } from "@/lib/interactive/RoleSessionProvider";
import {
  getDemoApiClient,
  getDemoRoleSession,
  loginRoleCredentials,
  resetAllDemoSessions,
  setDemoRoleSession,
} from "@/lib/interactive/sessionStore";

type Booking = components["schemas"]["Booking"];

function makeBooking(overrides: Partial<Booking> = {}): Booking {
  return {
    source: "legacy",
    service_class: "committed",
    booking_id: "CP-TEST01",
    resident_id: "res-1",
    status: "confirmed",
    connector_id: null,
    planned_start: "2026-11-23T20:00:00+07:00",
    planned_end: "2026-11-24T06:30:00+07:00",
    estimated_cost_vnd: null,
    schedule_version: 1,
    created_at: "2026-11-23T19:30:00+07:00",
    max_charge_power_kw: 11,
    consent: { max_start_delay_minutes: 90, allow_power_reduction: true, emergency_curtailment: true },
    energy: { vehicle_model: "VF8_NEW_2026", soc_now: 52, soc_target: 85, battery_energy_kwh: 19.84, grid_energy_kwh: 20.24, efficiency: 0.98 },
    request: { vehicle_model: "VF8_NEW_2026", soc_now: 52, soc_target: 85, arrival_time: "2026-11-23T20:00:00+07:00", deadline: "2026-11-24T06:30:00+07:00", mode: "reservation", zone: "AC" },
    ...overrides,
  };
}

afterEach(() => {
  cleanup();
  resetAllDemoSessions();
  clearSession();
  window.sessionStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Demo dual-role RAM auth & ChatPanel boundary isolation (G4)", () => {
  it("checks non-demo localhost without sending a persona request or token", async () => {
    const fetchMock = vi.fn(async () => Response.json({ detail: "not demo" }, { status: 404 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(loginRoleCredentials("operator", "op@example.invalid", "pw")).rejects.toThrow(/chưa xác nhận/);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/demo/capability"), expect.not.objectContaining({ body: expect.anything(), headers: expect.anything() }));
    expect(getDemoRoleSession("operator")).toBeNull();
  });
  it("stores resident and operator tokens independently in RAM without touching product sessionStorage", async () => {
    setSession({
      token: "prod-operator-token",
      role: "operator",
      userId: "prod-op",
      displayName: "Prod Operator",
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (url, init) => {
        if (String(url).endsWith("/api/v1/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "CANONICAL" });
        expect(String(url)).toContain("/api/v1/auth/login");
        const body = JSON.parse(String(init?.body ?? "{}")) as { email: string; password: string };
        if (body.email === "res@example.invalid") {
          return new Response(
            JSON.stringify({
              access_token: "demo-res-jwt",
              token_type: "bearer",
              role: "resident",
              user_id: "res-1",
              display_name: "Demo Resident",
            }),
            { status: 200 },
          );
        }
        return new Response(
          JSON.stringify({
            access_token: "demo-op-jwt",
            token_type: "bearer",
            role: "operator",
            user_id: "op-1",
            display_name: "Demo Operator",
          }),
          { status: 200 },
        );
      }),
    );

    await loginRoleCredentials("resident", "res@example.invalid", "pw");
    await loginRoleCredentials("operator", "op@example.invalid", "pw");

    expect(getDemoRoleSession("resident")?.token).toBe("demo-res-jwt");
    expect(getDemoRoleSession("operator")?.token).toBe("demo-op-jwt");
    // Phiên sản phẩm trong sessionStorage vẫn nguyên vẹn
    expect(getSession()?.token).toBe("prod-operator-token");
    expect(window.sessionStorage.getItem("chargepilot.session")).toContain("prod-operator-token");

    // Sai vai trò phải từ chối và không ghi đè token hiện có
    await expect(loginRoleCredentials("operator", "res@example.invalid", "pw")).rejects.toThrow(/Ban quản lý/);
    expect(getDemoRoleSession("operator")?.token).toBe("demo-op-jwt");
  });

  it("clears only the affected role on 401 and routes ChatPanel calls through scoped RAM client", async () => {
    const resSession = setDemoRoleSession({
      token: "scoped-res-token",
      role: "resident",
      userId: "res-scoped",
      displayName: "Scoped Resident",
    });
    const opSession = setDemoRoleSession({
      token: "scoped-op-token",
      role: "operator",
      userId: "op-scoped",
      displayName: "Scoped Operator",
    });

    const quoteId = "c".repeat(32);
    const seenAuthHeaders: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/api/v1/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "CANONICAL" });
      const authHeader =
        input instanceof Request
          ? input.headers.get("Authorization")
          : (init?.headers as Record<string, string> | undefined)?.Authorization ?? null;
      if (authHeader) seenAuthHeaders.push(authHeader);

      if (url.includes("/api/v1/chat/stream")) {
        const reply = {
          response: "Xác nhận phương án",
          session_id: "scoped-chat-1",
          status: "needs_confirmation",
          pending: { tool: "confirm_booking", args: {}, quote_id: quoteId },
        };
        return new Response(`data: ${JSON.stringify({ type: "done", data: reply })}\n\n`, { status: 200 });
      }
      if (url.includes("/api/v1/chat/sessions/scoped-chat-1")) {
        return new Response(
          JSON.stringify({
            response: "Đã chốt lịch thành công",
            session_id: "scoped-chat-1",
            status: "answer",
            booking: makeBooking({ booking_id: "CP-CHAT-77", resident_id: resSession.userId }),
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/operator/station")) {
        return new Response(JSON.stringify({ detail: "Expired" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const onBookingConfirmed = vi.fn();
    render(
      <DemoRoleSessionProvider role="resident">
        <ChatPanel role="resident" onBookingConfirmed={onBookingConfirmed} />
      </DemoRoleSessionProvider>,
    );

    fireEvent.change(screen.getByLabelText("Tin nhắn cho Trợ lý sạc"), { target: { value: "Sạc VF8 85%" } });
    fireEvent.click(screen.getByRole("button", { name: "Gửi" }));

    const confirmBtn = await screen.findByRole("button", { name: /Xác nhận lịch/ });
    fireEvent.click(confirmBtn);

    await waitFor(() => expect(onBookingConfirmed).toHaveBeenCalledTimes(1));
    expect(onBookingConfirmed.mock.calls[0][0].booking_id).toBe("CP-CHAT-77");
    expect(seenAuthHeaders.every((h) => h === `Bearer ${resSession.token}`)).toBe(true);

    // 401 trên operator client chỉ xoá phiên operator, giữ nguyên phiên resident
    await getDemoApiClient("operator").GET("/api/v1/operator/station");
    expect(getDemoRoleSession("operator")).toBeNull();
    expect(getDemoRoleSession("resident")?.token).toBe(resSession.token);
    expect(opSession.token).toBe("scoped-op-token");
  });
});
