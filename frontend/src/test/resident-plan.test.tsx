import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResidentNotificationsView } from "@/components/resident/ResidentNotificationsView";
import { ResidentPlanView } from "@/components/resident/ResidentPlanView";
import { Notice } from "@/components/ui/blocks";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const mockBooking = {
  booking_id: "bk-1",
  resident_id: "u-1",
  status: "charging" as const,
  connector_id: "DC-01-1",
  planned_start: "2026-11-25T10:00:00+07:00",
  planned_end: "2026-11-25T16:00:00+07:00",
  estimated_cost_vnd: 90000,
  created_at: "2026-11-25T08:00:00+07:00",
  request: {
    vehicle_model: "VF8_NEW_2026",
    soc_now: 30,
    soc_target: 80,
    deadline: "2026-11-25T19:00:00+07:00",
    mode: "reservation" as const,
    zone: "DC" as const,
  },
  energy: {
    vehicle_model: "VF8_NEW_2026",
    soc_now: 30,
    soc_target: 80,
    battery_energy_kwh: 30,
    grid_energy_kwh: 31.5,
    efficiency: 0.95,
  },
};

const mockResidentApproval: components["schemas"]["Approval"] = {
  approval_id: "ap-res-1",
  kind: "resident_consent",
  requested_from: "u-1",
  created_at: "2026-11-25T12:00:00+07:00",
  expires_at: "2026-11-25T12:15:00+07:00",
  current_power_kw: 60,
  effective_from: "2026-11-25T12:05:00+07:00",
  effective_until: "2026-11-25T12:35:00+07:00",
  impact_summary: "Giảm công suất tạm thời, vẫn kịp mục tiêu 80%",
  status: "pending",
  command: {
    command_id: "cmd-res-1",
    type: "set_power",
    connector_id: "DC-01-1",
    power_kw: 30,
    source: "optimizer",
    issued_by: "optimizer",
    reason: "Cân bằng tải giờ cao điểm",
    created_at: "2026-11-25T12:00:00+07:00",
    based_on_schedule_version: 2,
    based_on_state_at: "2026-11-25T12:00:00+07:00",
  },
  verdict: {
    command_id: "cmd-res-1",
    passed: true,
    checked_at: "2026-11-25T12:00:00+07:00",
    violations: [],
  },
};

describe("ResidentPlanView, ResidentNotificationsView & Notice (R5, R7, R8)", () => {
  it("R5: renders real soc_estimate & delivered_grid_kwh separately from registration SoC and battery energy; never fakes 0% when null", async () => {
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/session") {
        return {
          data: {
            booking: mockBooking,
            progress: {
              booking_id: "bk-1",
              connector_id: "DC-01-1",
              arrived_at: "2026-11-25T09:55:00+07:00",
              plugged_in_at: "2026-11-25T10:00:00+07:00",
              delivered_grid_kwh: 12.4,
            },
            soc_estimate: 54.5,
          },
          response: new Response(),
        } as never;
      }
      if (path === "/api/v1/resident/queue") {
        return { data: { position: 2, queue_length: 4, estimated_start: "2026-11-25T10:00:00+07:00" }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });
    const deleteSpy = vi.spyOn(api, "DELETE").mockResolvedValue({ data: { ...mockBooking, status: "cancelled" }, response: new Response() } as never);

    render(<ResidentPlanView liveReady />, { wrapper });
    await screen.findByText(/Lịch #bk-1/);
    expect(screen.getByTestId("resident-soc-estimate").textContent).toBe("54.5%");
    expect(screen.getByTestId("resident-delivered-grid").textContent).toMatch(/Điện đã lấy từ lưới:.*12[.,]4 kWh/);
    expect(screen.getByText(/SOC lúc đăng ký:/)).toBeTruthy();
    expect(screen.getByText(/Điện dự kiến vào pin:/)).toBeTruthy();
    expect(screen.getByText(/Vị trí hàng chờ:/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Huỷ lịch" }));
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận huỷ lịch" }));
    await waitFor(() =>
      expect(deleteSpy).toHaveBeenCalledWith("/api/v1/resident/bookings/{booking_id}", {
        params: { path: { booking_id: "bk-1" } },
      }),
    );

    cleanup();
    // When soc_estimate & progress are null -> show "Chưa có dữ liệu", NEVER fake 0%
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/session") {
        return { data: { booking: mockBooking, progress: null, soc_estimate: null }, response: new Response() } as never;
      }
      if (path === "/api/v1/resident/queue") {
        return { data: { position: null, queue_length: 0 }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    render(<ResidentPlanView liveReady />, { wrapper });
    const socEl = await screen.findByTestId("resident-soc-estimate");
    expect(socEl.textContent).toBe("Chưa có dữ liệu");
    expect(socEl.textContent).not.toContain("0%");
    expect(screen.getByTestId("resident-delivered-grid").textContent).toContain("Chưa có dữ liệu");
  });

  it("R7: live read-only ResidentPlanView refreshes session progress while Live Runtime runs and stops on unmount", async () => {
    vi.useFakeTimers();
    let pollCount = 0;
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/session") {
        pollCount += 1;
        return {
          data: {
            booking: mockBooking,
            progress: {
              booking_id: "bk-1",
              connector_id: "DC-01-1",
              arrived_at: "2026-11-25T09:55:00+07:00",
              delivered_grid_kwh: pollCount === 1 ? 10 : 18.5,
            },
            soc_estimate: pollCount === 1 ? 50.0 : 62.5,
          },
          response: new Response(),
        } as never;
      }
      if (path === "/api/v1/resident/queue") {
        return { data: { position: null, queue_length: 0 }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    const { unmount } = render(<ResidentPlanView liveReady />, { wrapper });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(screen.getByTestId("resident-soc-estimate").textContent).toBe("50.0%");

    // Advance 4s -> automatic live refresh updates SoC without needing a 2nd WebSocket
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4_100);
    });
    expect(screen.getByTestId("resident-soc-estimate").textContent).toBe("62.5%");

    const countBeforeUnmount = pollCount;
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(pollCount).toBe(countBeforeUnmount);
  });

  it("R8: ResidentNotificationsView displays impact details and distinguishes approved+executed, Guard-blocked 2nd check, pending execution, rejected, and expired", async () => {
    const outcomes: Array<{
      decision: "approve" | "reject";
      response: Partial<components["schemas"]["Approval"]>;
      expectedText: RegExp;
    }> = [
      { decision: "approve", response: { status: "approved", executed: true }, expectedText: /Đã đồng ý và thực thi thành công/ },
      { decision: "approve", response: { status: "approved", executed: false }, expectedText: /Safety Guard chặn ở bước kiểm tra an toàn lần 2/ },
      { decision: "approve", response: { status: "approved", executed: null }, expectedText: /đang chờ trạm xác nhận thực thi/ },
      { decision: "reject", response: { status: "rejected", executed: false }, expectedText: /Đã từ chối đề nghị điều chỉnh/ },
      { decision: "approve", response: { status: "expired", executed: false }, expectedText: /đã hết hạn/ },
    ];

    for (const tc of outcomes) {
      let decided = false;
      vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
        if (path === "/api/v1/resident/approvals") {
          return { data: decided ? [] : [mockResidentApproval], response: new Response() } as never;
        }
        if (path === "/api/v1/resident/negotiations") return { data: [], response: new Response() } as never;
        if (path === "/api/v1/resident/notifications") return { data: [], response: new Response() } as never;
        return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
      });
      vi.spyOn(api, "PATCH").mockImplementation(async () => {
        decided = true;
        return { data: { ...mockResidentApproval, ...tc.response }, response: new Response() } as never;
      });

      render(<ResidentNotificationsView liveReady />, { wrapper });
      await screen.findByText(/Giảm công suất tạm thời/);
      expect(screen.getByText(/Cân bằng tải giờ cao điểm/)).toBeTruthy();
      expect(screen.getByText(/60 kW/)).toBeTruthy();
      expect(screen.getByText(/30 kW/)).toBeTruthy();

      fireEvent.click(screen.getByRole("button", { name: tc.decision === "approve" ? "Đồng ý" : "Từ chối" }));
      const outcomeEl = await screen.findByTestId("resident-hitl-outcome");
      expect(outcomeEl.textContent).toMatch(tc.expectedText);

      cleanup();
      vi.restoreAllMocks();
    }
  });

  it("Notice supports block children without invalid <p> nesting", () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { container } = render(
      <Notice title="Có đề nghị" tone="gold" icon="alert">
        <p>Tóm tắt tác động</p>
        <div>Hành động</div>
      </Notice>,
    );
    expect(errorSpy).not.toHaveBeenCalled();
    expect(container.querySelectorAll("p p, p div")).toHaveLength(0);
  });
});
