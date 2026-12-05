import type { DemoBayState, DemoConnector, DemoWorldSnapshot } from "@/lib/interactive/contract";

import { SCENE_BAYS, SCENE_CHARGERS, type BaySpec } from "./sharedAssets";

export type MappedBay = BaySpec & DemoConnector;

export function resolveSceneLayout(connectors: readonly DemoConnector[]) {
  const usedBayIds = new Set<string>();
  const byConnector = new Map<string, MappedBay>();
  const cabinetByPlacement = new Map<string, string>();
  const placementByCabinet = new Map<string, string>();

  for (const connector of connectors) {
    const bay = SCENE_BAYS.find((candidate) => candidate.sceneBayId === connector.sceneBayId);
    if (
      !bay || bay.kind.toUpperCase() !== connector.zone ||
      !connector.connectorId || !connector.cabinetId ||
      !Number.isFinite(connector.maxPowerKw) || connector.maxPowerKw <= 0 ||
      usedBayIds.has(bay.sceneBayId) || byConnector.has(connector.connectorId)
    ) {
      throw new Error(`Ánh xạ cổng không hợp lệ: ${connector.connectorId} → ${connector.sceneBayId}`);
    }
    const cabinet = cabinetByPlacement.get(bay.chargerId);
    const placement = placementByCabinet.get(connector.cabinetId);
    if ((cabinet && cabinet !== connector.cabinetId) || (placement && placement !== bay.chargerId)) {
      throw new Error(`Ánh xạ tủ không hợp lệ: ${connector.cabinetId}`);
    }
    usedBayIds.add(bay.sceneBayId);
    cabinetByPlacement.set(bay.chargerId, connector.cabinetId);
    placementByCabinet.set(connector.cabinetId, bay.chargerId);
    byConnector.set(connector.connectorId, { ...bay, ...connector });
  }

  const placements = SCENE_CHARGERS.filter(({ id }) => cabinetByPlacement.has(id));
  return { byConnector, placements };
}

export type SceneLayout = ReturnType<typeof resolveSceneLayout>;

/** Identity of the static 3D topology, independent of telemetry and Map identity/order. */
export function sceneLayoutSignature(layout: SceneLayout): string {
  return JSON.stringify([...layout.byConnector.values()]
    .map(b => [b.connectorId, b.cabinetId, b.sceneBayId, b.zone, b.maxPowerKw])
    .sort((a, b) => String(a[0]).localeCompare(String(b[0]))));
}

export function indexSnapshot(snapshot: DemoWorldSnapshot, layout: SceneLayout) {
  const bays = new Map<string, DemoBayState>();
  const vehicles = new Map(snapshot.vehicles.map((vehicle) => [vehicle.bookingId, vehicle]));
  const queue = new Set(snapshot.queueBookingIds);
  if (vehicles.size !== snapshot.vehicles.length || queue.size !== snapshot.queueBookingIds.length) {
    throw new Error("Snapshot có mã phiên sạc trùng lặp");
  }

  for (const bay of snapshot.bays) {
    const mapped = layout.byConnector.get(bay.connectorId);
    if (
      !mapped || bays.has(bay.connectorId) ||
      bay.sceneBayId !== mapped.sceneBayId || bay.zone !== mapped.zone ||
      bay.cabinetId !== mapped.cabinetId || bay.maxPowerKw !== mapped.maxPowerKw
    ) {
      throw new Error(`Cổng trong snapshot lệch cấu hình: ${bay.connectorId}`);
    }
    if (bay.occupiedBookingId !== null) {
      const vehicle = vehicles.get(bay.occupiedBookingId);
      if (vehicle?.connectorId !== bay.connectorId || vehicle.zone !== bay.zone || vehicle.powerKw !== bay.powerKw) {
        throw new Error(`Xe chiếm cổng lệch snapshot: ${bay.connectorId}`);
      }
    }
    bays.set(bay.connectorId, bay);
  }
  if (bays.size !== layout.byConnector.size) {
    throw new Error("Snapshot thiếu cổng đã cấu hình");
  }
  for (const vehicle of snapshot.vehicles) {
    if (vehicle.connectorId === null ? !queue.has(vehicle.bookingId) :
      queue.has(vehicle.bookingId) || bays.get(vehicle.connectorId)?.occupiedBookingId !== vehicle.bookingId) {
      throw new Error(`Vị trí xe lệch snapshot: ${vehicle.bookingId}`);
    }
  }
  for (const bookingId of queue) {
    if (!vehicles.has(bookingId)) throw new Error(`Hàng chờ thiếu xe: ${bookingId}`);
  }
  return bays;
}
