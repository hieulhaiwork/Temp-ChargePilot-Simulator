import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StationSceneViewport } from "@/components/station/StationSceneViewport";
import type { components } from "@/lib/api/schema";
import { mapPublicObservation, usePublicObservation } from "@/lib/interactive/usePublicObservation";
import { s9StationConfig } from "./s9-station-fixture";

const { fetchMock, createRenderer, applySnapshots, applyPreset, disposeRenderer } = vi.hoisted(() => ({
  fetchMock: vi.fn(), createRenderer: vi.fn(), applySnapshots: vi.fn(), applyPreset: vi.fn(), disposeRenderer: vi.fn(),
}));
vi.mock("@/components/station/engine/DualCanvasRenderer", () => ({
  DualCanvasRenderer: class {
    constructor() { createRenderer(); }
    setMode = vi.fn();
    setGraphicsPreset = vi.fn();
    setLabelsVisible = vi.fn();
    setSyncCameras = vi.fn();
    setNight = vi.fn();
    getInspectInfo = vi.fn();
    applySnapshots = applySnapshots;
    applyPreset = applyPreset;
    dispose = disposeRenderer;
  },
}));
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

afterEach(() => { cleanup(); vi.clearAllMocks(); fetchMock.mockReset(); });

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

  it("preserves camera and WebGL renderer across anonymous observation polls; rebuilds only for changed topology", async () => {
    function ObservedScene() {
      const observation = usePublicObservation();
      return observation.frame && <>
        <button onClick={observation.refresh}>Cập nhật quan sát</button>
        <StationSceneViewport layout={observation.frame.layout} left={observation.frame.snapshot} mode="single" />
      </>;
    }

    fetchMock.mockResolvedValueOnce(Response.json(payload));
    render(<ObservedScene />);
    await waitFor(() => expect(createRenderer).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(applySnapshots).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Góc nhìn"), { target: { value: "top" } });
    expect(applyPreset).toHaveBeenCalledExactlyOnceWith("top");

    // Polls reconstruct the Map and reorder connectors, but only telemetry changes.
    fetchMock.mockResolvedValueOnce(Response.json({
      ...payload, timestamp: "2026-12-05T12:03:00+07:00", bays: [...payload.bays].reverse(), grid_input_kw: 15,
    }));
    fireEvent.click(screen.getByRole("button", { name: "Cập nhật quan sát" }));
    await waitFor(() => expect(applySnapshots).toHaveBeenCalledWith(expect.objectContaining({ gridInputKw: 15 }), undefined));
    expect(createRenderer).toHaveBeenCalledTimes(1);
    expect(disposeRenderer).not.toHaveBeenCalled();
    expect(applyPreset).toHaveBeenCalledExactlyOnceWith("top");

    // Real topology changes still require new geometry and a new renderer.
    fetchMock.mockResolvedValueOnce(Response.json({
      ...payload, bays: payload.bays.map((bay, i) => i === 0 ? {...bay, max_power_kw: 12} : bay),
    }));
    fireEvent.click(screen.getByRole("button", { name: "Cập nhật quan sát" }));
    await waitFor(() => expect(createRenderer).toHaveBeenCalledTimes(2));
    expect(disposeRenderer).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(applySnapshots).toHaveBeenCalledWith(expect.objectContaining({
      bays: expect.arrayContaining([expect.objectContaining({maxPowerKw: 12})]),
    }), undefined));
  });
});
