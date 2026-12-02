import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { gunzipSync } from "node:zlib";

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BattleComparisonBundle, DemoReplaySpecDto, DemoWorldSnapshot } from "@/lib/demo/contract";
import { getDemoRoleSession, resetAllDemoSessions, setDemoRoleSession } from "@/lib/demo/demoSessionStore";
import { clearStaticTraceCache } from "@/lib/demo/replayAdapter";

const engineInstances: { resetScenes: ReturnType<typeof vi.fn>; applySnapshots: ReturnType<typeof vi.fn> }[] = [];

vi.mock("@/components/demo/engine/DualCanvasRenderer", () => {
  class MockDualCanvasRenderer {
    public readonly resetScenes = vi.fn();
    public readonly applySnapshots = vi.fn();
    public readonly setMode = vi.fn();
    public readonly setGraphicsPreset = vi.fn();
    public readonly setLabelsVisible = vi.fn();
    public readonly setSyncCameras = vi.fn();
    public readonly setNight = vi.fn();
    public readonly applyPreset = vi.fn();
    public readonly getInspectInfo = vi.fn(() => null);
    public readonly dispose = vi.fn();

    constructor(
      _host: HTMLElement,
      _mode: string,
      _layout: unknown,
      callbacks?: {
        onStats?: (stats: { fps: number; drawCalls: number; effectiveTier: "medium" }) => void;
      },
    ) {
      engineInstances.push({ resetScenes: this.resetScenes, applySnapshots: this.applySnapshots });
      callbacks?.onStats?.({ fps: 60, drawCalls: 18, effectiveTier: "medium" });
    }
  }
  return { DualCanvasRenderer: MockDualCanvasRenderer };
});

import { DemoWorkspace } from "@/components/demo/DemoWorkspace";

function readTraceFile(filename: string): Uint8Array {
  return new Uint8Array(readFileSync(resolve(process.cwd(), "public/demo/traces", filename)));
}

function stubStaticTraceFetch(extraHandler?: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const eveningBytes = readTraceFile("hybrid_evening.battle.json.gz");
  const powerDropBytes = readTraceFile("hybrid_power_drop.battle.json.gz");

  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input instanceof Request ? input.url : String(input);
    if (url.endsWith("/demo/traces/hybrid_evening.battle.json.gz")) {
      return new Response(new Uint8Array(eveningBytes), { status: 200 });
    }
    if (url.endsWith("/demo/traces/hybrid_power_drop.battle.json.gz")) {
      return new Response(new Uint8Array(powerDropBytes), { status: 200 });
    }
    if (url.endsWith("/api/v1/demo/capability")) return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "CANONICAL" });
    if (extraHandler) return extraHandler(url, init);
    return new Response(JSON.stringify({ detail: "Not mocked" }), { status: 500 });
  });
}

afterEach(() => {
  cleanup();
  clearStaticTraceCache();
  resetAllDemoSessions();
  engineInstances.length = 0;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("DemoWorkspace UI & Offline/Replay Flow (G3/G5)", () => {
  it("applies a pending clone only after Operator login and a successful response", async () => {
    setDemoRoleSession({ token: "resident-token", role: "resident", userId: "resident-id", displayName: "Cư dân kiểm thử" });
    const body = JSON.parse(gunzipSync(readTraceFile("hybrid_evening.battle.json.gz")).toString()) as BattleComparisonBundle;
    const booking = {
      booking_id: "CLONE-TEST",
      resident_id: "resident-id",
      status: "confirmed",
      created_at: "2026-11-23T20:00:00+07:00",
      request: {
        vehicle_model: "VF8_NEW_2026", mode: "walk_in", zone: "AC", soc_now: 52, soc_target: 85,
        arrival_time: "2026-11-23T20:00:00+07:00", deadline: "2026-11-24T06:30:00+07:00",
      },
      consent: { max_start_delay_minutes: 90, allow_power_reduction: false, emergency_curtailment: true },
    };
    const replayRequests: DemoReplaySpecDto[] = [];
    vi.stubGlobal("fetch", stubStaticTraceFetch((url, init) => {
      if (url.endsWith("/resident/bookings/current")) return Response.json(booking);
      if (url.endsWith("/demo/login")) return Response.json({ access_token: "operator-token", role: "operator", user_id: "op-id", display_name: "Op" });
      if (url.endsWith("/demo/replay")) {
        const spec = JSON.parse(String(init?.body)) as DemoReplaySpecDto;
        replayRequests.push(spec);
        if (replayRequests.length === 1) return Response.json({ detail: "busy" }, { status: 429 });
        if (replayRequests.length === 2) return Response.json({ detail: "bad input" }, { status: 422 });
        const hero = spec.hero_override!;
        const withClone = (side: BattleComparisonBundle["left"]) => ({ ...side, frames: side.frames.map((frame) => ({
          ...frame,
          sourceKind: "recomputed_replay",
          sourceLabel: "Replay tính lại",
          vehicles: frame.vehicles.map((car) => car.isHero ? { ...car, displayName: hero.display_name, sourceBookingId: hero.source_booking_id } : car),
        })) });
        return Response.json({ ...body, revision: spec.revision, hero, left: withClone(body.left), right: withClone(body.right) });
      }
      return Response.json({ detail: "not found" }, { status: 404 });
    }));

    render(<DemoWorkspace />);
    await screen.findByText("Biểu giá giả định");
    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: /Trợ lý Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: /Tải đơn hiện tại/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Đưa bản sao/ }));
    await screen.findByText(/Đã chọn đơn/);
    expect(replayRequests).toHaveLength(0);
    expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("0");
    fireEvent.click(screen.getByRole("button", { name: /Sang góc nhìn Ban quản lý/ }));
    const pendingButton = () => screen.getByRole("button", { name: /Áp dụng bản sao đã chọn/ }) as HTMLButtonElement;
    expect(pendingButton().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Email Operator"), { target: { value: "op@example.invalid" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "demo" } });
    const login = screen.getByRole("button", { name: "Đăng nhập Operator" }) as HTMLButtonElement;
    await waitFor(() => expect(login.disabled).toBe(false));
    fireEvent.click(login);
    await waitFor(() => expect(pendingButton().disabled).toBe(false));
    expect(getDemoRoleSession("resident")?.token).toBe("resident-token");
    expect(replayRequests).toHaveLength(0);

    for (const message of [/đang chạy/, /bad input/]) {
      fireEvent.click(pendingButton());
      await waitFor(() => expect(screen.getAllByRole("alert").some((alert) => message.test(alert.textContent ?? ""))).toBe(true));
      expect(screen.queryByText(/Đã áp dụng bản sao vào replay/)).toBeNull();
      expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("0");
    }
    fireEvent.click(pendingButton());
    await screen.findByText(/Đã áp dụng bản sao vào replay/);
    expect(replayRequests[2]).toEqual(replayRequests[0]);
    expect(replayRequests[2].hero_override).toMatchObject({ mode: "walk_in", zone: "AC", allow_power_reduction: false, consent_max_delay_minutes: 90 });
    expect((screen.getByLabelText("Thanh tua thời gian mô phỏng") as HTMLInputElement).value).toBe("475");

    fireEvent.click(screen.getByRole("button", { name: /1\. Cư dân/ }));
    fireEvent.click(screen.getByRole("button", { name: "Đăng xuất Cư dân" }));
    await waitFor(() => expect(screen.queryByText("Bản sao S9")).toBeNull());
    expect(getDemoRoleSession("operator")?.token).toBe("operator-token");
  }, 15000);

  it(
    "loads real Python S9 offline traces, switches scenario, opens Battle KPI modal, resets playback, and retains last good bundle on replay error",
    async () => {
    const fetchMock = stubStaticTraceFetch((url) => {
      if (url.includes("/api/v1/demo/replay")) {
        return new Response(JSON.stringify({ detail: "Hệ thống đang bận mô phỏng." }), { status: 429 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<DemoWorkspace initialOperatorToken="op-token-for-ui-test" />);

    // 1. Offline initial load without backend call
    await screen.findByText("Biểu giá giả định", {}, { timeout: 5000 });
    expect(screen.getByText(/S9 · 9 cổng/i)).toBeTruthy();
    expect(screen.getAllByText("B0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("M3a").length).toBeGreaterThan(0);
    expect(fetchMock.mock.calls.every(([u]) => !String(u).includes("/api/v1/demo/replay"))).toBe(true);

    // 2. Open KPI modal and inspect honest official KPIs
    fireEvent.click(screen.getByRole("button", { name: /KPI MT1–MT6/i }));
    const dialog = await screen.findByRole("dialog", { name: /Bảng đối chiếu KPI Battle Mode/i });
    expect(dialog.textContent).toContain("B0 vs M3a");
    expect(dialog.textContent).toContain("62.50%");
    expect(dialog.textContent).toContain("1.018.933 ₫");
    expect(dialog.textContent).toContain("955.040 ₫");
    expect(dialog.textContent).toContain("(-6.27%)");
    expect(dialog.textContent).toContain("Biểu giá giả định mô phỏng (verified=false)");
    fireEvent.click(screen.getByRole("button", { name: /Đóng/i }));

    // 3. Switch offline scenario to Sụt nguồn & lỗi đầu nối · S9
    fireEvent.click(screen.getByRole("button", { name: /Sụt nguồn & lỗi đầu nối · S9/i }));
    await waitFor(
      () => {
        expect(screen.getByText(/Sụt nguồn và lỗi đầu nối · S9/i)).toBeTruthy();
      },
      { timeout: 10000 },
    );
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("hybrid_power_drop.battle.json.gz"))).toBe(true);

    // 4. Playback reset increments reset counter without re-calling backend
    fireEvent.click(screen.getByRole("button", { name: /Đặt lại phát \(0\)/i }));
    expect(screen.getByRole("button", { name: /Đặt lại phát \(1\)/i })).toBeTruthy();

    // 5. Recomputed replay failure (429) surfaces error banner while keeping last good S9 bundle rendered
    fireEvent.click(screen.getByRole("button", { name: /⚡ Sụt 150 kW/i }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Một lượt tính replay khác đang chạy");
    expect(screen.getAllByText("B0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("M3a").length).toBeGreaterThan(0);

    // Engine received genuine adapted snapshots from Python S9 bundle
    const lastCall = engineInstances[0]?.applySnapshots.mock.calls.at(-1) as
      | [DemoWorldSnapshot, DemoWorldSnapshot]
      | undefined;
    expect(lastCall?.[0].bays).toHaveLength(9);
    expect(lastCall?.[1].bays).toHaveLength(9);
    },
    15000,
  );
});
