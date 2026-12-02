import type { DemoBayState, DemoVehicleState, DemoWorldSnapshot } from "@/lib/demo/contract";

import { resolveSceneLayout } from "./engine/sceneLayout";

const bay: DemoBayState = {
  connectorId: "TEST-DC-1",
  cabinetId: "TEST-DC",
  sceneBayId: "DC-01-A",
  zone: "DC",
  maxPowerKw: 50,
  status: "idle",
  powerKw: 0,
  occupiedBookingId: null,
};

const car: DemoVehicleState = {
  bookingId: "test-car",
  displayName: "Xe kiểm thử",
  isHero: true,
  vehicleModel: "VF8_NEW_2026",
  paintHex: 0x437baa,
  zone: "DC",
  connectorId: null,
  physicalState: "queued",
  socNowPct: 52,
  socTargetPct: 85,
  powerKw: 0,
  deadlineIso: "2026-12-02T06:30:00+07:00",
};

function frame(policyId: string, minuteIndex: number, status: "queued" | "charging" | "finished"): DemoWorldSnapshot {
  const occupied = status !== "queued";
  const powerKw = status === "charging" ? 25 : 0;
  return {
    sourceKind: "mock_g1",
    sourceLabel: "Dữ liệu kiểm thử dựng cảnh · mock_g1",
    profileId: "graphics-test",
    scenarioId: "graphics-test",
    policyId,
    timezone: "Asia/Ho_Chi_Minh",
    minuteIndex,
    stationNowIso: `2026-12-02T06:0${minuteIndex}:00+07:00`,
    gridInputKw: powerKw,
    gridInputLimitKw: bay.maxPowerKw,
    bays: [{ ...bay, status: occupied ? status : "idle", occupiedBookingId: occupied ? car.bookingId : null, powerKw }],
    queueBookingIds: occupied ? [] : [car.bookingId],
    vehicles: [{
      ...car,
      connectorId: occupied ? bay.connectorId : null,
      physicalState: occupied ? `plugged_${status}` : "queued",
      socNowPct: status === "finished" ? 85 : 52,
      powerKw,
    }],
    events: [],
  };
}

export function previewFixture() {
  return {
    layout: resolveSceneLayout([bay]),
    left: [frame("Cảnh A", 0, "queued"), frame("Cảnh A", 1, "charging"), frame("Cảnh A", 2, "finished")],
    right: [frame("Cảnh B", 0, "queued"), frame("Cảnh B", 1, "queued"), frame("Cảnh B", 2, "charging")],
  };
}
