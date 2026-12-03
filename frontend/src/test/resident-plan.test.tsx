import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResidentPlanView } from "@/components/resident/ResidentPlanView";
import { Notice } from "@/components/ui/blocks";
import { api } from "@/lib/api/client";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("ResidentPlanView & Notice (consolidated inside Interactive Showcase)", () => {
  it("renders active resident booking, queue position, and cancels via scoped DELETE endpoint", async () => {
    const mockBooking = {
      booking_id: "bk-1",
      resident_id: "u-1",
      status: "confirmed",
      connector_id: "AC-01-1",
      planned_start: "2026-11-25T10:00:00+07:00",
      planned_end: "2026-11-25T16:00:00+07:00",
      estimated_cost_vnd: 90000,
      created_at: "2026-11-25T08:00:00+07:00",
      request: {
        vehicle_model: "VF8_NEW_2026",
        soc_now: 30,
        soc_target: 80,
        deadline: "2026-11-25T19:00:00+07:00",
        mode: "reservation",
        zone: "AC",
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

    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/resident/session") return { data: { booking: mockBooking }, response: new Response() } as never;
      if (path === "/api/v1/resident/queue") {
        return { data: { position: 2, queue_length: 4, estimated_start: "2026-11-25T10:00:00+07:00" }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });
    const deleteSpy = vi.spyOn(api, "DELETE").mockResolvedValue({ data: { ...mockBooking, status: "cancelled" }, response: new Response() } as never);

    render(<ResidentPlanView />, { wrapper });
    await screen.findByText(/Lịch #bk-1/);
    expect(screen.getByText(/Vị trí hàng chờ:/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Huỷ lịch" }));
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận huỷ lịch" }));
    await waitFor(() =>
      expect(deleteSpy).toHaveBeenCalledWith("/api/v1/resident/bookings/{booking_id}", {
        params: { path: { booking_id: "bk-1" } },
      }),
    );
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
