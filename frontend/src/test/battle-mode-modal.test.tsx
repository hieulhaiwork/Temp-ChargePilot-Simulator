import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BattleKpiModal } from "@/components/battle/BattleKpiModal";
import { BattleModeModal } from "@/components/battle/BattleModeModal";
import type { BattleKpiBundle } from "@/lib/interactive/contract";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/interactive/sessionStore";

const viewportPropsSpy = vi.fn();

vi.mock("@/components/station/StationSceneViewport", () => ({
  StationSceneViewport: (props: {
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
    cumulativeCostVnd: policyId === "M2b" ? minuteIndex * 1500 : minuteIndex * 1200,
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
      {
        connectorId: "AC-02-1",
        cabinetId: "AC-02",
        sceneBayId: "AC-02",
        zone: "AC",
        status: "paused",
        occupiedBookingId: "bk-2",
        powerKw: 0,
        maxPowerKw: 11,
      },
    ],
    queueBookingIds: ["bk-q1"],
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
      {
        bookingId: "bk-2",
        isHero: false,
        displayName: "Xe 2 (đang tạm dừng)",
        sourceBookingId: null,
        vehicleModel: "VF8_NEW_2026",
        paintHex: 0x526b83,
        zone: "AC",
        connectorId: "AC-02-1",
        physicalState: "plugged_paused",
        socNowPct: 60,
        socTargetPct: 80,
        powerKw: 0,
        deadlineIso: "2026-12-03T20:00:00+07:00",
        atRisk: false,
      },
      {
        bookingId: "bk-q1",
        isHero: false,
        displayName: "Xe 3 (đang xếp hàng)",
        sourceBookingId: null,
        vehicleModel: "VF8_NEW_2026",
        paintHex: 0x526b83,
        zone: "AC",
        connectorId: null,
        physicalState: "queued",
        socNowPct: 35,
        socTargetPct: 80,
        powerKw: 0,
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
    vi.useRealTimers();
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

    // R3.1 & R3.4: Active charging counts only powerKw > 0 (1 charging, 2 connected, 1 queued) & frame cumulative cost
    expect(screen.getByTestId("battle-left-metrics").textContent).toContain("Đang sạc: 1");
    expect(screen.getByTestId("battle-left-metrics").textContent).toContain("Đang cắm: 2");
    expect(screen.getByTestId("battle-left-metrics").textContent).toContain("Đang chờ: 1");
    expect(screen.getByTestId("battle-left-metrics").textContent).toContain("Chi phí tích lũy: 0 ₫");
    expect(screen.getByTestId("battle-right-metrics").textContent).toContain("Chi phí tích lũy: 0 ₫");

    // Synchronized timeline slider uses dynamic horizon 120 (NOT hardcoded 1440) and updates frame cumulative cost
    const slider = screen.getByLabelText("Thanh tua thời gian Battle") as HTMLInputElement;
    expect(slider.max).toBe("120");
    fireEvent.change(slider, { target: { value: "45" } });
    expect(screen.getByTestId("battle-viewport").textContent).toBe("battle:M2b@45|custom-policy-v2@45");
    expect(screen.getByTestId("battle-left-metrics").textContent).toContain("Chi phí tích lũy: 67.500 ₫");
    expect(screen.getByTestId("battle-right-metrics").textContent).toContain("Chi phí tích lũy: 54.000 ₫");

    // KPI modal shows real dynamic policy names, KPIs, and neutral highlight on tied MT2 & MT4 (0 vs 0)
    fireEvent.click(screen.getByRole("button", { name: /Bảng KPI MT1–MT6/i }));
    const kpiDialog = await screen.findByRole("dialog", { name: /Bảng đối chiếu KPI Battle Mode/i });
    expect(kpiDialog.textContent).toContain("M2b vs custom-policy-v2");
    expect(kpiDialog.textContent).toContain("185.000 ₫");
    expect(kpiDialog.querySelector('tr[data-kpi-code="MT4"]')?.getAttribute("data-highlight")).toBe("neutral");
    expect(kpiDialog.querySelector('tr[data-kpi-code="MT2"]')?.getAttribute("data-highlight")).toBe("neutral");
    expect(kpiDialog.querySelector('tr[data-kpi-code="MT1"]')?.getAttribute("data-highlight")).toBe("right");
    expect(kpiDialog.querySelector('tr[data-kpi-code="MT3"]')?.getAttribute("data-highlight")).toBe("right");
  });

  it("Product Polish: shows display names in the selectors, sends internal ids, labels results by name and keeps ids for provenance", async () => {
    setDemoRoleSession({ role: "operator", userId: "op-1", displayName: "Op", token: "op-jwt-polish" });
    const polished = [
      { policy_id: "B0", version: "1", description: "FCFS", primary: false, display_name: "FCFS + Equal Share",
        dispatch_ac: "fifo", dispatch_dc: "fcfs", optimizer_ac: "equal_share", optimizer_dc: "equal_share", coordinator: "fixed_share" },
      { policy_id: "M3a", version: "1", description: "LP", primary: false, display_name: "FIFO/LLF + Rolling LP",
        dispatch_ac: "fifo", dispatch_dc: "llf", optimizer_ac: "ac_rolling_lp", optimizer_dc: "rolling_lp", coordinator: "fixed_share" },
      { policy_id: "RT3-C2", version: "1", description: "RT3", primary: true, display_name: "Lookahead/LLF + LP V2",
        dispatch_ac: "ac_lookahead_fast", dispatch_dc: "llf", optimizer_ac: "ac_rolling_lp_v2", optimizer_dc: "rolling_lp_rt",
        coordinator: "reclaim_share" },
    ];
    let posted: Record<string, unknown> | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJson({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/simulation/scenarios")) return makeJson(MOCK_SCENARIOS);
      if (url.includes("/api/v1/simulation/policies")) return makeJson(polished);
      if (url.includes("/api/v1/demo/battle") && method === "POST") {
        const body = input instanceof Request ? await input.clone().text() : String(init?.body ?? "");
        posted = JSON.parse(body) as Record<string, unknown>;
        return makeJson(makeBattleResponse("B0", "RT3-C2", 120));
      }
      return makeJson({ detail: "not found" }, 404);
    });

    render(<BattleModeModal stationProfileId="hybrid_9port" onClose={vi.fn()} />);
    const runBtn = (await screen.findByRole("button", { name: /Bắt đầu Battle/i })) as HTMLButtonElement;
    await waitFor(() => expect(runBtn.disabled).toBe(false));

    const leftSelect = screen.getByLabelText("Policy bên trái") as HTMLSelectElement;
    const rightSelect = screen.getByLabelText("Policy bên phải") as HTMLSelectElement;
    // option text = display name · id (· Live); option value = internal id; default B0 (left) vs Live (right)
    expect(Array.from(leftSelect.options).map((o) => [o.value, o.textContent])).toEqual([
      ["B0", "FCFS + Equal Share"],
      ["M3a", "FIFO/LLF + Rolling LP"],
      ["RT3-C2", "Lookahead/LLF + LP V2 · Live"],
    ]);
    expect([leftSelect.value, rightSelect.value]).toEqual(["B0", "RT3-C2"]);
    // component panels show the registry values of the selected policy and follow the selection
    expect(screen.getByTestId("battle-left-components").textContent).toBe(
      "AC DispatchfifoDC DispatchfcfsAC Power Allocationequal_shareDC Power Allocationequal_shareAC/DC Power Coordinatorfixed_share",
    );
    expect(screen.getByTestId("battle-right-components").textContent).toBe(
      "AC Dispatchac_lookahead_fastDC DispatchllfAC Power Allocationac_rolling_lp_v2DC Power Allocationrolling_lp_rtAC/DC Power Coordinatorreclaim_share",
    );
    fireEvent.change(leftSelect, { target: { value: "M3a" } });
    expect(screen.getByTestId("battle-left-components").textContent).toContain("AC Power Allocationac_rolling_lp");
    fireEvent.change(leftSelect, { target: { value: "B0" } });

    fireEvent.click(runBtn);
    await waitFor(() => expect(posted).not.toBeNull());
    expect(posted).toMatchObject({ left_policy_id: "B0", right_policy_id: "RT3-C2" });
    await waitFor(() =>
      expect(screen.getByRole("heading", { level: 2 }).textContent).toContain(
        "FCFS + Equal Share vs Lookahead/LLF + LP V2",
      ),
    );
    expect(document.body.textContent).toContain("Phải: Lookahead/LLF + LP V2");
    // internal ids are never displayed (they stay the option values / API payload)
    // (the mocked 3D viewport prints its own "battle:<id>@<min>" probe; the real overlay uses policyNameOf)
    const visible = (document.body.textContent ?? "").replace(/battle:[^▶]*/, "");
    expect(visible).not.toMatch(/B0|RT3-C2|M3a/);
  });

  it("Product Polish: BattleKpiModal names policies (default table) and never shows internal ids", () => {
    const bundle = makeBattleResponse("B0", "RT3-C2", 10) as unknown as BattleKpiBundle;
    render(<BattleKpiModal bundle={bundle} onClose={vi.fn()} />);
    const text = document.body.textContent ?? "";
    expect(text).toContain("FCFS + Equal Share vs Lookahead/LLF + LP V2");
    expect(text).toMatch(/Trái:[^·]+· Phải:/); // provenance keeps run ids, by side
    expect(text).not.toMatch(/B0|RT3-C2/);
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

  it("R2-B & R3.3: ignores stale Operator generation A response when generation B supersedes it, and plays accurately at 60x", async () => {
    const genA = setDemoRoleSession({ role: "operator", userId: "op-a", displayName: "Op A", token: "op-jwt-a" });
    setDemoRoleSession({ role: "resident", userId: "res-1", displayName: "Res", token: "res-jwt-keep" });
    let resolvePending!: (res: Response) => void;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) {
        return makeJson({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      }
      if (url.includes("/api/v1/simulation/scenarios")) return makeJson(MOCK_SCENARIOS);
      if (url.includes("/api/v1/simulation/policies")) return makeJson(MOCK_POLICIES);
      if (url.includes("/api/v1/demo/battle") && method === "POST") {
        return new Promise<Response>((resolve) => {
          resolvePending = resolve;
        });
      }
      return makeJson({ detail: "not found" }, 404);
    });

    const onClose = vi.fn();
    const { unmount } = render(
      <BattleModeModal stationProfileId="hybrid_9port" sessionGeneration={genA.generation} onClose={onClose} />,
    );
    const runBtn = (await screen.findByRole("button", { name: /Bắt đầu Battle/i })) as HTMLButtonElement;
    await waitFor(() => expect(runBtn.disabled).toBe(false));

    // Start Battle under generation A and hold response pending
    fireEvent.click(runBtn);
    await waitFor(() => expect(resolvePending).toBeTypeOf("function"));

    // Supersede Operator session with generation B while modal stays mounted
    const genB = setDemoRoleSession({ role: "operator", userId: "op-b", displayName: "Op B", token: "op-jwt-b" });
    await waitFor(() => expect(onClose).toHaveBeenCalled());

    // Resolve stale generation A response -> MUST NOT render viewport and MUST NOT clear generation B or Resident
    await act(async () => {
      resolvePending(makeJson(makeBattleResponse("M2b", "custom-policy-v2", 120)));
      await Promise.resolve();
    });
    expect(screen.queryByTestId("battle-viewport")).toBeNull();
    expect(getDemoRoleSession("operator")?.generation).toBe(genB.generation);
    expect(getDemoRoleSession("resident")?.token).toBe("res-jwt-keep");
    unmount();

    // R3.3: Playback speed accuracy at 60x (60 simulation minutes / real second) & clamping at horizon 120
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = init?.method ?? (input instanceof Request ? input.method : "GET");
      if (url.includes("/api/v1/demo/capability")) return makeJson({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port" });
      if (url.includes("/api/v1/simulation/scenarios")) return makeJson(MOCK_SCENARIOS);
      if (url.includes("/api/v1/simulation/policies")) return makeJson(MOCK_POLICIES);
      if (url.includes("/api/v1/demo/battle") && method === "POST") return makeJson(makeBattleResponse("M2b", "custom-policy-v2", 120));
      return makeJson({ detail: "not found" }, 404);
    });

    render(<BattleModeModal stationProfileId="hybrid_9port" sessionGeneration={genB.generation} onClose={vi.fn()} />);
    const runBtnB = (await screen.findByRole("button", { name: /Bắt đầu Battle/i })) as HTMLButtonElement;
    await waitFor(() => expect(runBtnB.disabled).toBe(false));
    fireEvent.click(runBtnB);
    await waitFor(() => expect(screen.getByTestId("battle-viewport")).toBeTruthy());

    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText("Tốc độ phát Battle"), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: /Phát/i }));
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByTestId("battle-viewport").textContent).toBe("battle:M2b@60|custom-policy-v2@60");
    await act(async () => {
      vi.advanceTimersByTime(1500);
    });
    // Clamped cleanly at horizon 120 and auto-paused
    expect(screen.getByTestId("battle-viewport").textContent).toBe("battle:M2b@120|custom-policy-v2@120");
    expect(screen.getByRole("button", { name: /▶ Phát/i })).toBeTruthy();
  });

  it("R3.2: BattleKpiModal highlights symmetrically across left/right swap, handles MT2/MT4 trade-offs, and avoids fake % on zero baseline cost", () => {
    const raw = makeBattleResponse("PolicyA", "PolicyB", 10) as unknown as BattleKpiBundle;
    // Left strictly better on MT1, MT2 (both mean & P90), MT3 (0 baseline cost), MT4 (0/0 vs 2/1)
    const bundle: BattleKpiBundle = {
      ...raw,
      left: {
        ...raw.left,
        finalKpis: {
          ...raw.left.finalKpis,
          onTimeRate: 0.9,
          waitMeanMinutes: 3.0,
          waitP90Minutes: 8,
          energyCostVnd: 0,
          powerLimitViolations: 0,
          appliedConstraintViolations: 0,
        },
      },
      right: {
        ...raw.right,
        finalKpis: {
          ...raw.right.finalKpis,
          onTimeRate: 0.7,
          waitMeanMinutes: 6.0,
          waitP90Minutes: 15,
          energyCostVnd: 50000,
          powerLimitViolations: 2,
          appliedConstraintViolations: 1,
        },
      },
    };

    const { rerender } = render(<BattleKpiModal bundle={bundle} onClose={vi.fn()} />);
    const dialog = screen.getByRole("dialog", { name: /Bảng đối chiếu KPI Battle Mode/i });
    expect(dialog.querySelector('tr[data-kpi-code="MT1"]')?.getAttribute("data-highlight")).toBe("left");
    expect(dialog.querySelector('tr[data-kpi-code="MT2"]')?.getAttribute("data-highlight")).toBe("left");
    expect(dialog.querySelector('tr[data-kpi-code="MT3"]')?.getAttribute("data-highlight")).toBe("left");
    expect(dialog.querySelector('tr[data-kpi-code="MT4"]')?.getAttribute("data-highlight")).toBe("left");
    // Baseline cost === 0 must NOT render fake percentage or NaN/Infinity
    const mt3Text = dialog.querySelector('tr[data-kpi-code="MT3"]')?.textContent ?? "";
    expect(mt3Text).not.toContain("%");
    expect(mt3Text).not.toContain("NaN");
    expect(mt3Text).not.toContain("Infinity");

    // Swap left & right -> highlights flip symmetrically to "right"
    const swapped: BattleKpiBundle = { ...bundle, left: bundle.right, right: bundle.left };
    rerender(<BattleKpiModal bundle={swapped} onClose={vi.fn()} />);
    expect(dialog.querySelector('tr[data-kpi-code="MT1"]')?.getAttribute("data-highlight")).toBe("right");
    expect(dialog.querySelector('tr[data-kpi-code="MT2"]')?.getAttribute("data-highlight")).toBe("right");
    expect(dialog.querySelector('tr[data-kpi-code="MT3"]')?.getAttribute("data-highlight")).toBe("right");
    expect(dialog.querySelector('tr[data-kpi-code="MT4"]')?.getAttribute("data-highlight")).toBe("right");

    // Trade-off on MT2 (left lower mean, right lower P90) & tie 0/0 on MT4 -> both MUST be neutral
    const tradeoff: BattleKpiBundle = {
      ...bundle,
      left: {
        ...bundle.left,
        finalKpis: { ...bundle.left.finalKpis, waitMeanMinutes: 3.0, waitP90Minutes: 20, powerLimitViolations: 0, appliedConstraintViolations: 0 },
      },
      right: {
        ...bundle.right,
        finalKpis: { ...bundle.right.finalKpis, waitMeanMinutes: 5.0, waitP90Minutes: 10, powerLimitViolations: 0, appliedConstraintViolations: 0 },
      },
    };
    rerender(<BattleKpiModal bundle={tradeoff} onClose={vi.fn()} />);
    expect(dialog.querySelector('tr[data-kpi-code="MT2"]')?.getAttribute("data-highlight")).toBe("neutral");
    expect(dialog.querySelector('tr[data-kpi-code="MT4"]')?.getAttribute("data-highlight")).toBe("neutral");
  });
});
