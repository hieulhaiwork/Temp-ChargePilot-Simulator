import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@/lib/api/schema";
import { mapPublicObservation, usePublicObservation } from "@/lib/interactive/usePublicObservation";
import { s9StationConfig } from "./s9-station-fixture";

const { fetchMock } = vi.hoisted(() => ({ fetchMock: vi.fn() }));
vi.mock("@/lib/interactive/connection", () => ({
  demoFetch: fetchMock,
  getDemoRunStatus: () => "active",
  getDemoRunEpoch: () => 1,
  useDemoRunEpoch: () => 1,
}));

const payload: components["schemas"]["DemoObservation"] = {
  station_id: s9StationConfig.station_id, timezone: "Asia/Ho_Chi_Minh",
  timestamp: "2026-12-05T12:00:00+07:00",
  scenario: null, completed: false, clock: null,
  grid_input_kw: 8.9, grid_input_limit_kw: 260, queue_counts: {AC: 1, DC: 1},
  bays: s9StationConfig.connectors.map((spec, i) => ({
    connector_id: spec.connector_id, cabinet_id: spec.cabinet_id!, scene_bay_id: spec.bay_id!,
    zone: spec.zone, max_power_kw: spec.max_power_kw, occupied: i === 0, status: i === 0 ? "busy" : "idle",
  })),
};

afterEach(() => { fetchMock.mockReset(); });

describe("G8.3 public observation", () => {
  it("only derives generic vehicles from occupancy; no private SOC, names, schedule, or booking IDs", () => {
    const frame = mapPublicObservation(payload);
    expect(frame.publicView).toBe(true);
    expect(frame.vehicles.map(v => v.bookingId)).toEqual(["occupied-AC-01-1", "queue-AC-0", "queue-DC-0"]);
    expect(frame.vehicles.every(v => v.socNowPct === null && v.deadlineIso === null)).toBe(true);
    expect(frame.events).toEqual([]);
  });

  it("observes without an Operator credential and fails closed after transport error or completion", async () => {
    fetchMock.mockResolvedValueOnce(Response.json(payload));
    const {result, unmount} = renderHook(() => usePublicObservation());
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.isVerified()).toBe(true);
    expect(fetchMock.mock.calls[0][0]).toContain("/api/v1/demo/observation");
    expect(new Headers(fetchMock.mock.calls[0][1]?.headers).has("Authorization")).toBe(false);
    fetchMock.mockRejectedValueOnce(new Error("offline"));
    act(() => result.current.refresh());
    await waitFor(() => expect(result.current.ready).toBe(false));
    expect(result.current.isVerified()).toBe(false);
    fetchMock.mockResolvedValueOnce(Response.json({...payload, completed: true}));
    act(() => result.current.refresh());
    await waitFor(() => expect(result.current.frame?.completed).toBe(true));
    expect(result.current.ready).toBe(false);
    expect(result.current.isVerified()).toBe(false);
    unmount();
  });
});
