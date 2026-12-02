import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DemoWorldSnapshot } from "@/lib/demo/contract";
import { resetAllDemoSessions } from "@/lib/demo/demoSessionStore";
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
    const url = typeof input === "string" ? input : input.toString();
    if (url.endsWith("/demo/traces/hybrid_evening.battle.json.gz")) {
      return new Response(new Uint8Array(eveningBytes), { status: 200 });
    }
    if (url.endsWith("/demo/traces/hybrid_power_drop.battle.json.gz")) {
      return new Response(new Uint8Array(powerDropBytes), { status: 200 });
    }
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
