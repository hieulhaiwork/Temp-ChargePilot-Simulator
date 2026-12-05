import { StrictMode, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ChargingKiosk } from "@/components/interactive/ChargingKiosk";
import type { components } from "@/lib/api/schema";
import { s9StationConfig } from "./s9-station-fixture";

const { transport } = vi.hoisted(() => ({ transport: vi.fn() }));
vi.mock("@/lib/interactive/connection", () => ({ demoFetch: transport }));

const clock: components["schemas"]["DemoClockStatusResponse"] = {
  station_now: "2026-12-05T12:00:00+07:00", time_scale: 30, state: "paused", paused: true,
  active_hold_count: 1, safety_hold: false, hold_ttl_seconds: 25, heartbeat_interval_seconds: 7.5,
};
const receipt: components["schemas"]["GuestArrivalResult"] = {
  status: "queued", guest_ticket: "test-receipt",
  visit: {
    display_code: "DEMO12", zone: "AC", vehicle_model: "VF3", status: "queued", run_status: "active",
    arrived_at: clock.station_now, station_now: clock.station_now, declared_departure_at: null,
    queue_position: 2, soc: 30,
  },
};

afterEach(() => { cleanup(); transport.mockReset(); });

it.each(["freeze", "continuous"] as const)("keeps one anonymous receipt through retry and reopening in %s", async (mode) => {
  const calls: Request[] = [];
  const arrivals: Array<{ key: string | null; body: unknown }> = [];
  transport.mockImplementation(async (request: Request) => {
    calls.push(request);
    expect(request.headers.has("Authorization")).toBe(false);
    expect(request.headers.get("X-Expected-Run-ID")).toBe("fixture-run");
    const path = new URL(request.url).pathname;
    if (path.endsWith("/vehicles")) return Response.json([{ vehicle_model: "VF3", display_name: "VinFast VF3" }]);
    if (path.endsWith("/station/config")) return Response.json(s9StationConfig);
    if (path.endsWith("/hold")) return request.method === "DELETE" ? new Response(null, { status: 204 }) : Response.json(clock);
    if (path.endsWith("/arrivals")) {
      arrivals.push({ key: request.headers.get("Idempotency-Key"), body: await request.json() });
      if (arrivals.length === 1) throw new Error("Simulation network loss");
      return Response.json(receipt);
    }
    if (path.endsWith("/status")) {
      expect(request.headers.get("X-Guest-Ticket")).toBe(receipt.guest_ticket);
      expect(new URL(request.url).search).toBe("");
      return Response.json(receipt.visit);
    }
    throw new Error("Unexpected request");
  });

  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const apply = vi.fn();
  function Workspace() {
    const [open, setOpen] = useState(false);
    const [launched, setLaunched] = useState(false);
    return <>
      <button onClick={() => { setLaunched(true); setOpen(true); }}>Đến trực tiếp</button>
      {launched && <ChargingKiosk initialAttempt={"f".repeat(64)} open={open} onClose={() => setOpen(false)} available runId="fixture-run" mode={mode}
        clock={clock} onClock={apply} onRefresh={() => {}} onBusy={() => {}} />}
    </>;
  }
  render(<StrictMode><QueryClientProvider client={query}><Workspace /></QueryClientProvider></StrictMode>);
  expect(screen.queryByRole("complementary", { name: "Charging Kiosk" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Đến trực tiếp" }));
  await screen.findByRole("option", { name: "VinFast VF3" });
  fireEvent.change(screen.getByLabelText("Mẫu xe"), { target: { value: "VF3" } });
  fireEvent.click(screen.getByRole("checkbox"));
  const submit = screen.getByRole<HTMLButtonElement>("button", { name: "Đưa xe vào trạm" });
  await waitFor(() => expect(submit.disabled).toBe(false));
  fireEvent.click(submit);
  fireEvent.click(submit);
  const retry = await screen.findByRole("button", { name: "Thử gửi lại" });
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(/Đang chờ ·/)).toBeNull();
  fireEvent.click(retry);
  await screen.findByText("Đang chờ · DEMO12");
  expect(screen.getByText("Không khai báo giờ rời")).toBeTruthy();
  expect(arrivals).toHaveLength(2);
  expect(arrivals[0]).toEqual(arrivals[1]);
  expect(arrivals[0].key).toMatch(/^[a-f0-9]{64}$/);
  expect(arrivals[0].body).toMatchObject({ zone: "AC", stay_minutes: null, accept_best_effort: true });
  fireEvent.click(screen.getByRole("button", { name: "Đóng Charging Kiosk" }));
  fireEvent.click(screen.getByRole("button", { name: "Đến trực tiếp" }));
  expect(screen.getByText("Đang chờ · DEMO12")).toBeTruthy();
  await waitFor(() => expect(calls.filter(r => r.url.endsWith("/hold")).map(r => r.method))
    .toEqual(mode === "freeze" ? ["POST", "DELETE"] : []));
  expect(apply).toHaveBeenCalledTimes(mode === "freeze" ? 1 : 0);
});
