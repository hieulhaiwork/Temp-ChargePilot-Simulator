"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { resolveSceneLayout } from "@/components/station/engine/sceneLayout";
import type { components } from "@/lib/api/schema";
import { API_URL } from "@/lib/env";
import { demoFetch, getDemoRunEpoch, getDemoRunStatus, useDemoRunEpoch } from "@/lib/interactive/connection";
import type { DemoBayState, DemoVehicleState, DemoWorldSnapshot, SceneBayId, Zone } from "@/lib/interactive/contract";
import type { DemoClockStatus } from "@/lib/interactive/clockClient";

type Observation = components["schemas"]["DemoObservation"];

export function mapPublicObservation(data: Observation): DemoWorldSnapshot {
  const bays: DemoBayState[] = data.bays.map(bay => ({
    connectorId: bay.connector_id, cabinetId: bay.cabinet_id, sceneBayId: bay.scene_bay_id as SceneBayId,
    zone: bay.zone, maxPowerKw: bay.max_power_kw,
    status: bay.status === "busy" ? "paused" : bay.status,
    occupiedBookingId: bay.occupied ? `occupied-${bay.connector_id}` : null,
    powerKw: 0, // private per-connector telemetry is intentionally omitted; UI must not display this zero
  }));
  const generic = (id: string, zone: Zone, connectorId: string | null): DemoVehicleState => ({
    bookingId: id, displayName: "Xe tại trạm", isHero: false, vehicleModel: "GENERIC",
    vehicleModelLabel: "Xe minh họa", paintHex: 0x64748b, zone, connectorId,
    physicalState: connectorId ? "plugged_paused" : "queued", socNowPct: null, socTargetPct: null,
    powerKw: 0, deadlineIso: null,
  });
  const vehicles = bays.flatMap(bay => bay.occupiedBookingId ? [generic(bay.occupiedBookingId, bay.zone, bay.connectorId)] : []);
  const queueBookingIds: string[] = [];
  for (const zone of ["AC", "DC"] as const) {
    for (let i = 0; i < (data.queue_counts[zone] ?? 0); i++) {
      const id = `queue-${zone}-${i}`;
      queueBookingIds.push(id);
      vehicles.push(generic(id, zone, null));
    }
  }
  return {
    sourceKind: "live", sourceLabel: "Quan sát mô phỏng · chỉ đọc", publicView: true,
    profileId: data.scenario?.station_profile_id ?? data.station_id, stationId: data.station_id,
    scenarioId: data.scenario?.scenario_id ?? "live_station", interactiveScenario: data.scenario ?? undefined,
    policyId: data.scenario?.policy_id ?? "—", timezone: data.timezone,
    minuteIndex: data.scenario?.elapsed_minutes ?? 0, stationNowIso: data.timestamp,
    gridInputKw: data.grid_input_kw, gridInputLimitKw: data.grid_input_limit_kw, bays, vehicles, queueBookingIds, events: [],
  };
}

const POLL_MS = 1500;
const MAX_AGE_MS = 5000;

export function usePublicObservation() {
  const epoch = useDemoRunEpoch();
  const verifiedEpoch = useRef<number | null>(null);
  const [frameEpoch, setFrameEpoch] = useState<number | null>(null);
  const [frame, setFrame] = useState<{ snapshot: DemoWorldSnapshot; layout: ReturnType<typeof resolveSceneLayout>; completed: boolean } | null>(null);
  const [clock, setClock] = useState<DemoClockStatus | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const validAt = useRef<number | null>(null);
  const refreshRef = useRef<() => void>(() => {});
  const clockRevision = useRef(0);
  const isVerified = useCallback(() => validAt.current !== null &&
    verifiedEpoch.current === getDemoRunEpoch() && performance.now() - validAt.current < MAX_AGE_MS && getDemoRunStatus() === "active", []);
  const apply = useCallback((status: DemoClockStatus) => {
    if (!isVerified()) return;
    clockRevision.current++;
    setClock(status);
  }, [isVerified]);
  const refresh = useCallback(() => refreshRef.current(), []);

  useEffect(() => {
    let disposed = false;
    let inFlight: AbortController | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      if (disposed || inFlight) return;
      clearTimeout(timer);
      const controller = new AbortController();
      inFlight = controller;
      const deadline = setTimeout(() => controller.abort(), 3500);
      const revision = clockRevision.current;
      try {
        const response = await demoFetch(`${API_URL}/api/v1/demo/observation`, {signal: controller.signal, cache: "no-store"});
        if (!response.ok) throw new Error("Chưa xác minh được dữ liệu quan sát trạm.");
        const data: Observation = await response.json();
        if (disposed || controller.signal.aborted) return;
        const snapshot = mapPublicObservation(data);
        const layout = resolveSceneLayout(snapshot.bays);
        verifiedEpoch.current = getDemoRunEpoch();
        setFrameEpoch(verifiedEpoch.current);
        validAt.current = data.completed ? null : performance.now();
        setFrame({snapshot, layout, completed: data.completed ?? false});
        if (revision === clockRevision.current) setClock(data.clock);
        setReady(!data.completed && getDemoRunStatus() === "active");
        setError(null);
      } catch {
        if (!disposed) {
          validAt.current = null;
          setReady(false);
          setClock(null);
          setError("Mất kết nối quan sát. Đang thử lại…");
        }
      } finally {
        clearTimeout(deadline);
        inFlight = null;
        if (!disposed) timer = setTimeout(() => void poll(), POLL_MS);
      }
    };
    refreshRef.current = () => void poll();
    void poll();
    return () => {
      disposed = true;
      validAt.current = null;
      clearTimeout(timer);
      inFlight?.abort();
      refreshRef.current = () => {};
    };
  }, []);

  const current = frameEpoch === epoch;
  return {frame: current ? frame : null, ready: current && ready, error, clock: current ? clock : null, apply, refresh, isVerified};
}
