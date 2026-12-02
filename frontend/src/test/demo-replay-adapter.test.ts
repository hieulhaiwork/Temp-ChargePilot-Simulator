import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { gzipSync } from "node:zlib";

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  clearStaticTraceCache,
  computePresentationSpeed,
  decodeTraceResponse,
  DemoApiError,
  DemoAuthRequiredError,
  enrichFrameWithFacts,
  formatStationClock,
  formatTariffBand,
  getOfficialCumulativeCost,
  loadStaticBattleTrace,
  requestRecomputedReplay,
  TraceValidationError,
  validateBattleBundle,
} from "@/lib/demo/replayAdapter";
import type { BattleComparisonBundle, DemoReplaySpecDto } from "@/lib/demo/contract";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/demo/demoSessionStore";

type Mutable<T> = { -readonly [P in keyof T]: Mutable<T[P]> };

function readTraceFile(filename: string): Buffer {
  return readFileSync(resolve(process.cwd(), "public/demo/traces", filename));
}

afterEach(() => {
  clearStaticTraceCache();
  resetAllDemoSessions();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Demo ReplayAdapter (G2/G3)", () => {
  it("rejects all eight inconsistent variants from independent review", async () => {
    const raw = await decodeTraceResponse(new Response(new Uint8Array(readTraceFile("hybrid_evening.battle.json.gz")))) as BattleComparisonBundle;
    const mutations: ((copy: Mutable<BattleComparisonBundle>) => void)[] = [
      (copy) => { copy.left.provenance.policyId = "NON_EXISTENT"; },
      (copy) => { Object.assign(copy.left.frames[0], { sourceKind: "live", profileId: "BAD", policyId: "invalid" }); },
      (copy) => { copy.left.finalKpis.energyCostVnd = -1; copy.left.frames[0].cumulativeCostVnd = 1e12; },
      (copy) => { Object.assign(copy.left.frames[0], { gridInputKw: 10000, gridOutputKw: -1 }); },
      (copy) => { copy.incidents.push({ at_minute: 6, type: "connector_fault", connector_id: "DC-01-2" }); },
      (copy) => { for (const side of [copy.left, copy.right]) { side.provenance.horizonMinutes = 10; side.frames.splice(11); } },
      (copy) => { copy.scenarioStartIso = "garbage"; },
      (copy) => { copy.right.provenance.baseCommit = "e".repeat(40); },
    ];
    for (const mutate of mutations) {
      const copy = structuredClone(raw) as Mutable<BattleComparisonBundle>;
      mutate(copy);
      expect(() => validateBattleBundle(copy)).toThrow(TraceValidationError);
    }
  });

  it("rejects all six F2 review trace/source/KPI/fault/violation/default-hero invariants while allowing valid hard violation", async () => {
    const evening = (await decodeTraceResponse(
      new Response(new Uint8Array(readTraceFile("hybrid_evening.battle.json.gz"))),
    )) as BattleComparisonBundle;
    const powerDrop = (await decodeTraceResponse(
      new Response(new Uint8Array(readTraceFile("hybrid_power_drop.battle.json.gz"))),
    )) as BattleComparisonBundle;

    // 1. Fake LIVE sourceLabel while sourceKind=replay
    const badLabel = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    badLabel.right.frames[0].sourceLabel = "LIVE · Trạm thật";
    expect(() => validateBattleBundle(badLabel, { source: "replay", scenarioId: "hybrid_evening" })).toThrow(
      TraceValidationError,
    );

    // 2. Hero deadlineIso mutated away from top-level hero deadline_minute
    const badDeadline = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    const heroAt480 = badDeadline.right.frames[480].vehicles.find((v) => v.isHero);
    expect(heroAt480).toBeTruthy();
    heroAt480!.deadlineIso = "2026-11-24T09:00:00+07:00";
    expect(() => validateBattleBundle(badDeadline)).toThrow(/Hero/);

    // 3. peakLoadKw tampered far above non-final frame gridOutputKw max
    const badPeak = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    badPeak.right.finalKpis.peakLoadKw = 123456;
    expect(() => validateBattleBundle(badPeak)).toThrow(/KPI/);

    // 4. Faulted bay DC-01-2 switched to idle inside fault window 480..599
    const badFaultWindow = structuredClone(powerDrop) as Mutable<BattleComparisonBundle>;
    const bay500 = badFaultWindow.right.frames[500].bays.find((b) => b.connectorId === "DC-01-2");
    expect(bay500?.status).toBe("fault");
    bay500!.status = "idle";
    expect(() => validateBattleBundle(badFaultWindow)).toThrow(/lỗi của cổng DC-01-2/);

    // 5. Fabricated or contradictory hard_limit_violated vs legitimate non-zero hard violation
    const badViolationAtZero = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    badViolationAtZero.right.frames[0].events.push({
      eventId: "hard-0",
      type: "hard_limit_violated",
      occurredAtIso: badViolationAtZero.right.frames[0].stationNowIso,
      connectorId: null,
      bookingId: null,
      newPowerLimitKw: null,
      detail: "Fake frame 0 hard violation",
      violationKinds: ["aggregate_power"],
      violationBookingIds: [],
    });
    expect(() => validateBattleBundle(badViolationAtZero)).toThrow(TraceValidationError);

    const badZeroCounterWithEvent = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    badZeroCounterWithEvent.right.frames[10].events.push({
      eventId: "hard-10",
      type: "hard_limit_violated",
      occurredAtIso: badZeroCounterWithEvent.right.frames[10].stationNowIso,
      connectorId: null,
      bookingId: null,
      newPowerLimitKw: null,
      detail: "Contradictory KPI 0",
      violationKinds: ["aggregate_power"],
      violationBookingIds: [],
    });
    expect(() => validateBattleBundle(badZeroCounterWithEvent)).toThrow(TraceValidationError);

    const badEmptyKinds = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    badEmptyKinds.right.finalKpis.appliedConstraintViolations = 1;
    badEmptyKinds.right.frames[10].events.push({
      eventId: "hard-empty-kinds",
      type: "hard_limit_violated",
      occurredAtIso: badEmptyKinds.right.frames[10].stationNowIso,
      connectorId: null,
      bookingId: null,
      newPowerLimitKw: null,
      detail: "Missing kinds",
      violationKinds: [],
      violationBookingIds: [],
    });
    expect(() => validateBattleBundle(badEmptyKinds)).toThrow(TraceValidationError);

    // Valid synthetic hard violation with authentic counter + evidence PASSES (does not force zero)
    const validNonZeroViolation = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    validNonZeroViolation.right.finalKpis.appliedConstraintViolations = 1;
    validNonZeroViolation.right.frames[10].events.push({
      eventId: "hard-valid-10",
      type: "hard_limit_violated",
      occurredAtIso: validNonZeroViolation.right.frames[10].stationNowIso,
      connectorId: null,
      bookingId: null,
      newPowerLimitKw: null,
      detail: "Vi phạm trần cứng sau khi áp (aggregate_power)",
      violationKinds: ["aggregate_power"],
      violationBookingIds: [],
    });
    expect(() => validateBattleBundle(validNonZeroViolation)).not.toThrow();

    // 6. Recomputed bundle without hero_override silently replacing default Hero name/metadata
    const tamperedDefaultHero = structuredClone(evening) as Mutable<BattleComparisonBundle>;
    const specNoOverride: DemoReplaySpecDto = {
      scenario_id: "hybrid_evening",
      seed: 42,
      revision: 1,
      incidents: null,
      urgent_minutes: [],
      hero_override: null,
    };
    tamperedDefaultHero.revision = 1;
    tamperedDefaultHero.hero = { ...tamperedDefaultHero.hero, display_name: "Fake Hero Override" };
    for (const side of [tamperedDefaultHero.left, tamperedDefaultHero.right]) {
      for (const frame of side.frames) {
        frame.sourceKind = "recomputed_replay";
        frame.sourceLabel = "Replay tính lại";
        for (const v of frame.vehicles) {
          if (v.isHero) v.displayName = "Fake Hero Override";
        }
      }
    }
    expect(() =>
      validateBattleBundle(tamperedDefaultHero, { source: "recomputed_replay", spec: specNoOverride }),
    ).toThrow(TraceValidationError);
  });

  it("rejects a mismatched replay identity and preserves a newer Operator login on stale 401", async () => {
    const raw = await decodeTraceResponse(new Response(new Uint8Array(readTraceFile("hybrid_evening.battle.json.gz")))) as Mutable<BattleComparisonBundle>;
    const spec: DemoReplaySpecDto = { scenario_id: "hybrid_evening", revision: 4, seed: 42, urgent_minutes: [], incidents: null };
    raw.revision = 3;
    for (const side of [raw.left, raw.right]) for (const frame of side.frames) frame.sourceKind = "recomputed_replay";
    expect(() => validateBattleBundle(raw, { source: "recomputed_replay", spec })).toThrow(/revision/);

    const old = setDemoRoleSession({ token: "op-old", role: "operator", userId: "op", displayName: "Operator" });
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.endsWith("/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "CANONICAL" });
      setDemoRoleSession({ token: "op-new", role: "operator", userId: "new-op", displayName: "Operator" });
      return Response.json({ detail: "Expired" }, { status: 401 });
    }));
    await expect(requestRecomputedReplay(spec, old.token)).rejects.toThrow(DemoAuthRequiredError);
    expect(getDemoRoleSession("operator")?.token).toBe("op-new");
  });
  it("decodes and validates both real Python-exported S9 gzip bundles", async () => {
    for (const [filename, expectedIncidents, expectedCostRight] of [
      ["hybrid_evening.battle.json.gz", 0, 955040],
      ["hybrid_power_drop.battle.json.gz", 4, 953803],
    ] as const) {
      const gzBytes = readTraceFile(filename);
      const raw = await decodeTraceResponse(new Response(new Uint8Array(gzBytes)));
      const { bundle, layout } = validateBattleBundle(raw);

      expect(layout.byConnector.size).toBe(9);
      expect(bundle.left.provenance.policyId).toBe("B0");
      expect(bundle.right.provenance.policyId).toBe("M3a");
      expect(bundle.left.provenance.workloadHash).toBe(bundle.right.provenance.workloadHash);
      expect(bundle.left.frames).toHaveLength(1441);
      expect(bundle.right.frames).toHaveLength(1441);
      expect(bundle.left.provenance.incidents).toEqual({
        planned: expectedIncidents,
        applied: expectedIncidents,
        skipped: 0,
      });
      expect(bundle.right.finalKpis.energyCostVnd).toBe(expectedCostRight);
      expect(getOfficialCumulativeCost(bundle.right.frames[1440])).toBe(expectedCostRight);

      // Kiểm tra Hero Nguyễn Minh Anh xuất hiện đúng dữ liệu thật (không giả 85%)
      const heroLast = bundle.right.frames[1109].vehicles.find((v) => v.isHero);
      expect(heroLast?.displayName).toBe("Nguyễn Minh Anh");
      expect(heroLast?.socNowPct).toBeCloseTo(57.9759, 2);
      expect(heroLast?.socTargetPct).toBe(85);
      expect(heroLast?.atRisk).toBe(true);
    }
  });

  it("rejects malformed, unfair, non-monotonic, or skipped-incident bundles", async () => {
    const raw = (await decodeTraceResponse(
      new Response(new Uint8Array(readTraceFile("hybrid_evening.battle.json.gz"))),
    )) as {
      left: {
        schemaVersion: string;
        provenance: { workloadHash: string; incidents: { skipped: number } };
        frames: { stationNowIso: string; bays: { status: string; powerKw: number; connectorId: string }[] }[];
      };
      right: {
        provenance: { workloadHash: string; incidents: { skipped: number } };
      };
    };

    const clone = () => structuredClone(raw);

    // 1. Wrong schemaVersion
    const badSchema = clone();
    badSchema.left.schemaVersion = "1";
    expect(() => validateBattleBundle(badSchema)).toThrow(TraceValidationError);

    // 2. Workload hash mismatch
    const badWorkload = clone();
    badWorkload.right.provenance.workloadHash = "0".repeat(64);
    expect(() => validateBattleBundle(badWorkload)).toThrow(/workloadHash/);

    // 3. Skipped incidents > 0
    const badIncidents = clone();
    badIncidents.left.provenance.incidents.skipped = 1;
    badIncidents.right.provenance.incidents.skipped = 1;
    expect(() => validateBattleBundle(badIncidents)).toThrow(TraceValidationError);

    // 4. Non-monotonic timestamp
    const badTime = clone();
    badTime.left.frames[10].stationNowIso = badTime.left.frames[9].stationNowIso;
    expect(() => validateBattleBundle(badTime)).toThrow(/Dấu thời gian/);

    // 5. Bay power > 0 while paused
    const badPaused = clone();
    badPaused.left.frames[0].bays[0].status = "paused";
    badPaused.left.frames[0].bays[0].powerKw = 5;
    expect(() => validateBattleBundle(badPaused)).toThrow(/0 kW/);

    // 6. Unknown connector ID
    const badConn = clone();
    badConn.left.frames[0].bays[0].connectorId = "UNKNOWN-99";
    expect(() => validateBattleBundle(badConn)).toThrow(TraceValidationError);
  });

  it("formats station clock in station timezone regardless of host OS timezone and maps backend tariff labels", () => {
    const iso = "2026-11-23T22:00:00+07:00";
    expect(formatStationClock(iso, "Asia/Ho_Chi_Minh")).toBe("22:00");
    expect(formatStationClock("2026-11-23T15:00:00Z", "Asia/Ho_Chi_Minh")).toBe("22:00");
    expect(formatTariffBand("off_peak")).toEqual({ label: "Thấp điểm", tone: "offpeak" });
    expect(formatTariffBand("peak")).toEqual({ label: "Cao điểm", tone: "peak" });
    expect(formatTariffBand("normal")).toEqual({ label: "Bình thường", tone: "normal" });
  });

  it("loads static bundle via fetch gzip and adapts presentation speed around key events", async () => {
    const gz = readTraceFile("hybrid_power_drop.battle.json.gz");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(new Uint8Array(gz), { status: 200 })),
    );
    const { bundle } = await loadStaticBattleTrace("hybrid_power_drop");
    expect(computePresentationSpeed(bundle, 420)).toBe(4);
    expect(computePresentationSpeed(bundle, 50)).toBeGreaterThanOrEqual(8);

    const enriched = enrichFrameWithFacts(bundle.right.frames[479], bundle.right.frames[480]);
    const faultCar = enriched.vehicles.find((v) => v.connectorId === "DC-01-2");
    if (faultCar) {
      expect(faultCar.thoughtBubble?.icon).toBe("🚨");
    }
  });

  it("enforces Operator auth and clear errors on requestRecomputedReplay without falling back to mock", async () => {
    const spec: DemoReplaySpecDto = {
      scenario_id: "hybrid_evening",
      seed: 42,
      revision: 1,
      incidents: null,
      urgent_minutes: [],
      hero_override: null,
    };

    await expect(requestRecomputedReplay(spec, null)).rejects.toThrow(DemoAuthRequiredError);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Chưa bật demo" }), { status: 404 })),
    );
    await expect(requestRecomputedReplay(spec, "op-token")).rejects.toThrow(DemoApiError);

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => url.endsWith("/api/v1/demo/capability")
        ? Response.json({ protocol: "chargepilot-demo-v1", live_profile: "CANONICAL" })
        : new Response(JSON.stringify({ detail: "Đang bận" }), { status: 429, headers: { "Retry-After": "2" } })),
    );
    await expect(requestRecomputedReplay(spec, "op-token")).rejects.toThrow(/thử lại sau 2s/);

    // Invalid JSON gzip check
    const badGz = gzipSync(Buffer.from("{not-json"));
    await expect(decodeTraceResponse(new Response(new Uint8Array(badGz)))).rejects.toThrow(TraceValidationError);
  });
});
