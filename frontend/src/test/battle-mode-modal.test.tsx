import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BattleModeModal } from "@/components/demo/BattleModeModal";
import { resetAllDemoSessions, setDemoRoleSession } from "@/lib/demo/demoSessionStore";

const viewportPropsSpy = vi.fn();

vi.mock("@/components/demo/DemoSceneViewport", () => ({
  DemoSceneViewport: (props: {
    mode: string;
    left: { policyId: string; minuteIndex: number; sourceKind: string } | null;
    right?: { policyId: string; minuteIndex: number; sourceKind: string };
  }) => {
    viewportPropsSpy(props);
    return (
      <div data-testid="battle-viewport">
        {props.mode}:{props.left?.policyId}@{props.left?.minuteIndex}|{props.right?.policyId}@{props.right?.minuteIndex}
      </div>
    );
  },
}));

const MOCK_SCENARIOS = [
  {
    scenario_id: "short_custom_battle",
    station_profile: "hybrid_9port",
    purpose: "battle",
    name: "Kịch bản Battle 2h",
    description: "Kịch bản tùy biến không hardcode 24h",
    start_time: "18:00:00",
    duration_hours: 2,
    power_limit_kw: 260,
    n_vehicles: 4,
    seed: 77,
    session_source: "synthetic",
    incidents: [{ at_minute: 30, type: "power_limit_change", new_power_limit_kw: 150 }],
  },
];

const MOCK_POLICIES = [
  { policy_id: "M2b", version: "1", description: "LLF + DC LP", primary: false },
  { policy_id: "custom-policy-v2", version: "2", description: "Custom Registry Policy", primary: true },
];

function makeFrame(policyId: string, minuteIndex: number, limitKw = 260) {
  const hh = String(18 + Math.floor(minuteIndex / 60)).padStart(2, "0");
  const mm = String(minuteIndex % 60).padStart(2, "0");
  return {
    sourceKind: "battle",
    sourceLabel: "Battle mô phỏng",
    profileId: "hybrid_9port",
    scenarioId: "short_custom_battle",
    policyId,
    timezone: "Asia/Ho_Chi_Minh",
    minuteIndex,
    stationNowIso: `2026-12-03T${hh}:${mm}:00+07:00`,
    gridInputKw: policyId === "M2b" ? 42 : 36,
    gridOutputKw: policyId === "M2b" ? 40 : 34,
    gridInputLimitKw: limitKw,
    tariffBand: "peak",
    tariffPriceVndPerKwh: 3500,
    cumulativeCostVnd: minuteIndex * 100,
    bays: [
      {
        connectorId: "AC-01-1",
        cabinetId: "AC-01",
        sceneBayId: "AC-01",
        zone: "AC",
        status: "charging",
        occupiedBookingId: "bk-1",
        powerKw: 11,
        maxPowerKw: 11,
      },
    ],
    queueBookingIds: [],
    vehicles: [
      {
        bookingId: "bk-1",
        isHero: false,
        displayName: "Xe 1",
        sourceBookingId: null,
        vehicleModel: "VF8_NEW_2026",
        paintHex: 0x526b83,
        zone: "AC",
        connectorId: "AC-01-1",
        physicalState: "plugged_charging",
        socNowPct: 40 + minuteIndex * 0.1,
        socTargetPct: 80,
        powerKw: 11,
        deadlineIso: "2026-12-03T20:00:00+07:00",
        atRisk: false,
      },
    ],
    events: [],
  };
}

function makeBattleResponse(leftPolicyId: string, rightPolicyId: string, horizonMinutes = 120) {
  const makeSide = (policyId: string, runId: string, version: string, cost: number, onTimeRate: number) => ({
    schemaVersion: "2",
    scenarioName: "Kịch bản Battle 2h",
    scenarioDescription: "Kịch bản tùy biến không hardcode 24h",
    heroBookingId: null,
    tariff: { verified: false, source: "Synthetic TOU" },
    provenance: {
      runId,
      baseCommit: "25e7f15",
      workingTreeDirty: false,
      workingTreeFingerprint: null,
      policyId,
      policyVersion: version,
      policyDescription: `${policyId} desc`,
      profileId: "hybrid_9port",
      scenarioId: "short_custom_battle",
      seed: 77,
      scenarioHash: "sc-hash-1",
      workloadHash: "wl-hash-shared-123456",
      stationConfigHash: "cfg-hash-1",
      tariffHash: "tariff-hash-1",
      experimentFingerprint: `exp-${policyId}`,
      incidents: { planned: 1, applied: 1, skipped: 0 },
      horizonMinutes,
      stepMinutes: 1,
    },
    keyEvents: [],
    keyEventMinutes: [],
    frames: Array.from({ length: horizonMinutes + 1 }, (_, i) => makeFrame(policyId, i, i >= 30 ? 150 : 260)),
    finalKpis: {
      onTimeRate,
      waitMeanMinutes: 4.5,
      waitP90Minutes: 10,
      energyCostVnd: cost,
      deliveredEnergyKwh: 85.5,
      powerLimitViolations: 0,
      appliedConstraintViolations: 0,
      replanP95Seconds: 0.02,
      blockedCommands: 0,
      serviceRate: 1,
      unmetEnergyKwh: 0,
      peakLoadKw: 95,
      servedCount: 4,
      onTimeCount: 4,
      totalFeasibleCount: 4,
    },
  });

  return {
    sourceKind: "battle",
    stationProfileId: "hybrid_9port",
    scenarioId: "short_custom_battle",
    scenarioName: "Kịch bản Battle 2h",
    scenarioDescription: "Kịch bản tùy biến không hardcode 24h",
    scenarioStartIso: "2026-12-03T18:00:00+07:00",
    seed: 77,
    horizonMinutes,
    incidents: [{ at_minute: 30, type: "power_limit_change", new_power_limit_kw: 150 }],
    left: makeSide(leftPolicyId, "run-left", "1", 210000, 0.75),
    right: makeSide(rightPolicyId, "run-right", "2", 185000, 1.0),
  };
}

function makeJson(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

describe("G4 BattleModeModal", () => {
  beforeEach(() => {
    resetAllDemoSessions();
    viewportPropsSpy.mockClear();
  });

  afterEach(() => {
    cleanup();
    resetAllDemoSessions();
    vi.restoreAllMocks();
  });

  it("A & B: loads catalog without executing, enforces distinct policies, runs dynamic Battle with synced non-24h timeline and KPI modal", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-battle" });
    let battlePosts = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJson({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/simulation/scenarios")) return makeJson(MOCK_SCENARIOS);
      if (url.includes("/api/v1/simulation/policies")) return makeJson(MOCK_POLICIES);
      if (url.includes("/api/v1/demo/battle") && method === "POST") {
        battlePosts += 1;
        return makeJson(makeBattleResponse("M2b", "custom-policy-v2", 120));
      }
      return makeJson({ detail: "not found" }, 404);
    });

    render(<BattleModeModal stationProfileId="hybrid_9port" onClose={vi.fn()} />);

    const runBtn = (await screen.findByRole("button", { name: /Bắt đầu Battle/i })) as HTMLButtonElement;
    await waitFor(() => expect(runBtn.disabled).toBe(false));
    // AC01: Opening modal & loading catalog MUST NOT execute Battle
    expect(battlePosts).toBe(0);

    // Choosing identical policies disables Run
    const leftSelect = screen.getByLabelText("Policy bên trái") as HTMLSelectElement;
    const rightSelect = screen.getByLabelText("Policy bên phải") as HTMLSelectElement;
    fireEvent.change(leftSelect, { target: { value: "custom-policy-v2" } });
    expect(runBtn.disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain("khác nhau");

    // Select distinct dynamic policies and click Run
    fireEvent.change(leftSelect, { target: { value: "M2b" } });
    expect(rightSelect.value).toBe("custom-policy-v2");
    expect(runBtn.disabled).toBe(false);
    fireEvent.click(runBtn);

    await waitFor(() => expect(screen.getByTestId("battle-viewport")).toBeTruthy());
    expect(battlePosts).toBe(1);
    expect(screen.getByTestId("battle-viewport").textContent).toBe("battle:M2b@0|custom-policy-v2@0");

    // Synchronized timeline slider uses dynamic horizon 120 (NOT hardcoded 1440)
    const slider = screen.getByLabelText("Thanh tua thời gian Battle") as HTMLInputElement;
    expect(slider.max).toBe("120");
    fireEvent.change(slider, { target: { value: "45" } });
    expect(screen.getByTestId("battle-viewport").textContent).toBe("battle:M2b@45|custom-policy-v2@45");

    // KPI modal shows real dynamic policy names and KPIs
    fireEvent.click(screen.getByRole("button", { name: /Bảng KPI MT1–MT6/i }));
    const kpiDialog = await screen.findByRole("dialog", { name: /Bảng đối chiếu KPI Battle Mode/i });
    expect(kpiDialog.textContent).toContain("M2b vs custom-policy-v2");
    expect(kpiDialog.textContent).toContain("185.000 ₫");
  });

  it("C & D: ignores late response after close, prevents double-click, and shows backend error without static fallback", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-battle" });
    let resolvePending!: (res: Response) => void;
    let battlePosts = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJson({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/simulation/scenarios")) return makeJson(MOCK_SCENARIOS);
      if (url.includes("/api/v1/simulation/policies")) return makeJson(MOCK_POLICIES);
      if (url.includes("/api/v1/demo/battle") && method === "POST") {
        battlePosts += 1;
        if (battlePosts === 1) {
          return makeJson({ detail: "Một lượt mô phỏng Battle/Replay khác đang chạy" }, 429);
        }
        return new Promise<Response>((resolve) => {
          resolvePending = resolve;
        });
      }
      return makeJson({ detail: "not found" }, 404);
    });

    const onClose = vi.fn();
    const { unmount } = render(<BattleModeModal stationProfileId="hybrid_9port" onClose={onClose} />);
    const runBtn = (await screen.findByRole("button", { name: /Bắt đầu Battle/i })) as HTMLButtonElement;
    await waitFor(() => expect(runBtn.disabled).toBe(false));

    // First run -> backend 429 -> alert shown, NO static fallback viewport
    fireEvent.click(runBtn);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Một lượt mô phỏng Battle/Replay khác"));
    expect(screen.queryByTestId("battle-viewport")).toBeNull();

    // Second run -> pending; double-click does NOT issue duplicate POST
    fireEvent.click(runBtn);
    fireEvent.click(runBtn);
    await waitFor(() => expect(battlePosts).toBe(2));
    expect(screen.getByRole("status").textContent).toContain("Đang thực thi hai lượt mô phỏng mới");

    // Close modal while pending -> onClose called; late resolution does not throw or render
    fireEvent.click(screen.getByRole("button", { name: "Đóng ×" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    unmount();
    resolvePending(makeJson(makeBattleResponse("M2b", "custom-policy-v2", 120)));
  });
});
