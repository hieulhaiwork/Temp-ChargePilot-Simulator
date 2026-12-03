import type { Object3D } from "three";
import { describe, expect, it, vi } from "vitest";

import { StationScene3D, GRAPHICS_PRESETS } from "@/components/station/engine/StationScene3D";
import { indexSnapshot, resolveSceneLayout } from "@/components/station/engine/sceneLayout";
import type { DemoBayState, DemoVehicleState, DemoWorldSnapshot } from "@/lib/interactive/contract";

const bay: DemoBayState = {
  connectorId: "test-connector",
  cabinetId: "test-cabinet",
  sceneBayId: "DC-01-B",
  zone: "DC",
  maxPowerKw: 32,
  status: "idle",
  powerKw: 0,
  occupiedBookingId: null,
};

const vehicle: DemoVehicleState = {
  bookingId: "test-vehicle",
  displayName: "Xe thử nghiệm",
  isHero: true,
  vehicleModel: "VF8_NEW_2026",
  paintHex: 0x336699,
  zone: "DC",
  connectorId: null,
  physicalState: "queued",
  socNowPct: 52,
  socTargetPct: 85,
  powerKw: 0,
  deadlineIso: "2026-12-02T06:30:00+07:00",
};

function snapshot(minuteIndex: number, currentBay = bay, car?: DemoVehicleState): DemoWorldSnapshot {
  return {
    sourceKind: "live",
    sourceLabel: "Dữ liệu kiểm thử",
    profileId: "test-profile",
    scenarioId: "test-scenario",
    timezone: "Asia/Ho_Chi_Minh",
    policyId: "test-policy",
    minuteIndex,
    stationNowIso: "2026-12-02T06:00:00+07:00",
    gridInputKw: currentBay.powerKw,
    gridInputLimitKw: 32,
    bays: [currentBay],
    vehicles: car ? [car] : [],
    queueBookingIds: car?.connectorId === null ? [car.bookingId] : [],
    events: [],
  };
}

function mockCanvas() {
  const noop = () => undefined;
  return vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => ({
    createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    createRadialGradient: () => ({ addColorStop: noop }),
    putImageData: noop,
    beginPath: noop,
    closePath: noop,
    arc: noop,
    moveTo: noop,
    lineTo: noop,
    stroke: noop,
    fill: noop,
    fillRect: noop,
    fillText: noop,
  } as unknown as CanvasRenderingContext2D));
}

function vehicleObject(scene: StationScene3D): Object3D {
  return scene.scene.getObjectsByProperty("type", "Group").find((group) =>
    group.userData.pick?.id === vehicle.bookingId)!;
}

describe("Demo 3D scene", () => {
  it("requires a one-to-one mapping of configured connector IDs to scene bays", () => {
    const layout = resolveSceneLayout([bay]);
    expect([...layout.byConnector.keys()]).toEqual([bay.connectorId]);
    expect(layout.placements).toHaveLength(1);
    expect(() => resolveSceneLayout([bay, { ...bay, connectorId: "duplicate-bay" }])).toThrow(/Ánh xạ cổng/);
    expect(() => resolveSceneLayout([{ ...bay, zone: "AC" }])).toThrow(/Ánh xạ cổng/);
    expect(() => resolveSceneLayout([{ ...bay, sceneBayId: "unknown" as typeof bay.sceneBayId }])).toThrow(/Ánh xạ cổng/);
    expect(() => indexSnapshot(snapshot(0, { ...bay, connectorId: "unknown" }), layout)).toThrow(/lệch cấu hình/);
  });

  it("checks that a finished vehicle occupies the same bay at zero kW", () => {
    const layout = resolveSceneLayout([bay]);
    const finished = { ...vehicle, connectorId: bay.connectorId, physicalState: "plugged_finished" as const };
    const occupied = { ...bay, occupiedBookingId: vehicle.bookingId, status: "finished" as const };
    expect(indexSnapshot(snapshot(1, occupied, finished), layout).get(bay.connectorId)).toEqual(occupied);
    expect(() => indexSnapshot(snapshot(1, bay, finished), layout)).toThrow(/Vị trí xe lệch/);
    expect(() => indexSnapshot(snapshot(1, occupied, vehicle), layout)).toThrow(/Xe chiếm cổng lệch/);
  });

  it("animates queue to bay and shares assets through ten reset cycles", () => {
    const getContext = mockCanvas();
    const layout = resolveSceneLayout([bay]);
    const left = new StationScene3D(layout, GRAPHICS_PRESETS.low);
    const right = new StationScene3D(layout, GRAPHICS_PRESETS.low);
    try {
      left.applySnapshot(snapshot(0, bay, vehicle));
      right.applySnapshot(snapshot(0));
      const root = vehicleObject(left);
      const queuePosition = root.position.clone();
      const finished = { ...vehicle, connectorId: bay.connectorId, physicalState: "plugged_finished" as const };
      const occupied = { ...bay, status: "finished" as const, occupiedBookingId: vehicle.bookingId };
      left.applySnapshot(snapshot(1, occupied, finished));
      expect(root.position.equals(queuePosition)).toBe(true);
      left.tick(0.1, 0.1);
      expect(root.position.equals(queuePosition)).toBe(false);
      for (let tick = 2; tick <= 100; tick++) left.tick(0.1, tick * 0.1);
      expect(root.position.x).toBeGreaterThan(0);
      expect(left.getInspectInfo("charger", bay.cabinetId)?.details[0]).toContain("0/32 kW");
      expect(left.getInspectInfo("charger", bay.cabinetId)?.details[0]).toContain(vehicle.bookingId);
      expect(right.getInspectInfo("vehicle", vehicle.bookingId)).toBeNull();
      expect(left.getInspectInfo("charger", "DC-02")).toBeNull();

      for (let cycle = 0; cycle < 10; cycle++) {
        left.reset();
        expect(vehicleObject(left)).toBeUndefined();
        left.applySnapshot(snapshot(0, bay, vehicle));
        expect(vehicleObject(left).position.equals(queuePosition)).toBe(true);
      }

      left.dispose();
      right.applySnapshot(snapshot(1, occupied, finished));
      expect(right.getInspectInfo("vehicle", vehicle.bookingId)).toBeTruthy();
    } finally {
      left.dispose();
      right.dispose();
      getContext.mockRestore();
    }
  });
});
