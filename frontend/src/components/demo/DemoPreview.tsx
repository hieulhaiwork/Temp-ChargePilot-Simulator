"use client";

import { useState } from "react";

import type { DemoWorldSnapshot } from "@/lib/demo/contract";

import { DemoSceneViewport } from "./DemoSceneViewport";
import { DemoSpotlightTour, type TourStep } from "./DemoSpotlightTour";
import type { ViewMode } from "./engine/DualCanvasRenderer";
import { resolveSceneLayout, type SceneLayout } from "./engine/sceneLayout";

const emptyLayout = resolveSceneLayout([]);
const tourSteps: readonly TourStep[] = [
  { id: "station", target: "station-view", title: "Quan sát bãi sạc", description: "Kéo để xoay góc nhìn. Khi có dữ liệu, chọn một xe hoặc tủ sạc để xem trạng thái.", showLedLegend: true },
  { id: "controls", target: "scene-controls", title: "Điều khiển cảnh", description: "Chọn góc nhìn, bật nhãn hoặc mở hai cảnh khi có dữ liệu so sánh." },
];

interface Preview {
  layout: SceneLayout;
  left: readonly DemoWorldSnapshot[];
  right: readonly DemoWorldSnapshot[];
}

export function DemoPreview() {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mode, setMode] = useState<ViewMode>("single");
  const [minute, setMinute] = useState(0);
  const [tourOpen, setTourOpen] = useState(false);

  return (
    <main className="flex-1 bg-[#0d1c19] px-4 py-6 text-[#edf6f1] sm:px-8">
      <div className="mx-auto max-w-[100rem]">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Bãi sạc ChargePilot</h1>
            <p role="status" className="mt-1 text-sm text-[#bad5c8]">
              {preview ? preview.left[minute].sourceLabel : "Chưa có dữ liệu trạm"}
            </p>
          </div>
          {process.env.NODE_ENV === "development" && !preview && (
            <button type="button" className="min-h-10 rounded-md bg-emerald-300 px-4 text-sm font-semibold text-emerald-950" onClick={async () => {
              const { previewFixture } = await import("./previewFixture");
              setPreview(previewFixture());
            }}>Kiểm tra dựng cảnh</button>
          )}
          {preview && (
            <label className="flex items-center gap-3 text-sm">
              Phút {minute}
              <input aria-label="Phút mô phỏng kiểm thử" type="range" min={0} max={preview.left.length - 1} value={minute} onChange={(event) => setMinute(event.target.valueAsNumber)} />
            </label>
          )}
          <button type="button" className="min-h-10 rounded-md border border-white/20 px-4 text-sm" onClick={() => setTourOpen(true)}>Hướng dẫn</button>
        </header>
        <DemoSceneViewport
          key={preview ? "sample" : "empty"}
          layout={preview?.layout ?? emptyLayout}
          left={preview?.left[minute] ?? null}
          right={preview?.right[minute]}
          mode={mode}
          onModeChange={setMode}
        />
        <DemoSpotlightTour open={tourOpen} steps={tourSteps} onClose={() => setTourOpen(false)} />
      </div>
    </main>
  );
}
