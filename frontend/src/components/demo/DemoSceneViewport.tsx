"use client";

import { useEffect, useRef, useState } from "react";

import type { DemoWorldSnapshot } from "@/lib/demo/contract";

import type {
  CameraPresetKey,
  DualCanvasRenderer,
  GraphicsPresetMode,
  HardwareStats,
  ViewMode,
} from "./engine/DualCanvasRenderer";
import type { PickedObjectInfo } from "./engine/StationScene3D";
import type { SceneLayout } from "./engine/sceneLayout";

const cameraOptions: readonly { value: CameraPresetKey; label: string }[] = [
  { value: "aerial", label: "Toàn cảnh" },
  { value: "top", label: "Từ trên cao" },
  { value: "ac", label: "Khu AC" },
  { value: "dc", label: "Khu DC" },
];
const control = "min-h-10 rounded-md border border-white/20 bg-[#132522] px-3 text-sm text-white disabled:opacity-50";

interface Props {
  layout: SceneLayout;
  left: DemoWorldSnapshot | null;
  right?: DemoWorldSnapshot;
  mode: ViewMode;
  onModeChange: (mode: ViewMode) => void;
}

export function DemoSceneViewport({ layout, left, right, mode, onModeChange }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const [renderer, setRenderer] = useState<DualCanvasRenderer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<HardwareStats | null>(null);
  const [graphics, setGraphics] = useState<GraphicsPresetMode>("auto");
  const [syncCameras, setSyncCameras] = useState(true);
  const [labels, setLabels] = useState(true);
  const [night, setNight] = useState(false);
  const [picked, setPicked] = useState<{ side: "left" | "right"; info: PickedObjectInfo } | null>(null);

  useEffect(() => {
    let scene: DualCanvasRenderer | undefined;
    let cancelled = false;
    void import("./engine/DualCanvasRenderer").then(({ DualCanvasRenderer }) => {
      if (!host.current || cancelled) return;
      scene = new DualCanvasRenderer(host.current, "single", layout, {
        onPick: (side, info) => setPicked(info ? { side, info } : null),
        onStats: setStats,
      });
      setRenderer(scene);
      setError(null);
    }).catch(() => {
      if (!cancelled) {
        setRenderer(null);
        setError("Không mở được cảnh 3D. Trình duyệt cần hỗ trợ WebGL 2.");
      }
    });
    return () => {
      cancelled = true;
      scene?.dispose();
    };
  }, [layout]);

  useEffect(() => { renderer?.setMode(mode); }, [renderer, mode]);
  useEffect(() => { renderer?.setGraphicsPreset(graphics); }, [renderer, graphics]);
  useEffect(() => { renderer?.setLabelsVisible(labels); }, [renderer, labels]);
  useEffect(() => { renderer?.setSyncCameras(syncCameras); }, [renderer, syncCameras]);
  useEffect(() => { renderer?.setNight(night); }, [renderer, night]);
  useEffect(() => {
    if (left) renderer?.applySnapshots(left, right);
  }, [renderer, left, right]);

  const info = picked && renderer?.getInspectInfo(picked.side, picked.info.kind, picked.info.id);

  return (
    <section aria-label="Mô hình bãi sạc 3D" className="overflow-hidden rounded-2xl border border-white/15 bg-[#142822]">
      <div data-tour="scene-controls" className="flex flex-wrap items-center gap-2 border-b border-white/10 p-3">
        <button type="button" className={control} disabled={!right} onClick={() => onModeChange(mode === "single" ? "battle" : "single")}>
          {mode === "single" ? "Mở so sánh" : "Xem một cảnh"}
        </button>
        <select aria-label="Góc nhìn" className={control} defaultValue="aerial" onChange={(event) => renderer?.applyPreset(event.target.value as CameraPresetKey)}>
          {cameraOptions.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
        </select>
        <select aria-label="Đồ họa" className={control} value={graphics} onChange={(event) => setGraphics(event.target.value as GraphicsPresetMode)}>
          <option value="auto">Đồ họa tự động</option>
          <option value="low">Đồ họa thấp</option>
          <option value="medium">Đồ họa vừa</option>
          <option value="high">Đồ họa cao</option>
        </select>
        <button type="button" className={control} aria-pressed={labels} onClick={() => setLabels(!labels)}>Nhãn</button>
        <button type="button" className={control} aria-pressed={night} onClick={() => setNight(!night)}>Ban đêm</button>
        {mode === "battle" && (
          <button type="button" className={control} aria-pressed={syncCameras} onClick={() => setSyncCameras(!syncCameras)}>Đồng bộ góc nhìn</button>
        )}
        <button type="button" className={control} onClick={() => {
          renderer?.resetScenes();
          if (left) renderer?.applySnapshots(left, right);
        }}>Đặt lại cảnh</button>
      </div>
      <div data-tour="station-view" className="relative h-[62vh] min-h-80 bg-[#243e3b]">
        <div ref={host} className="absolute inset-0" />
        {error && <p role="alert" className="absolute bottom-4 left-4 rounded-lg bg-[#4b2422] px-4 py-3 text-sm">{error}</p>}
        {left && (
          <div className="pointer-events-none absolute inset-x-0 top-0 flex">
            {[left, ...(mode === "battle" && right ? [right] : [])].map((snapshot) => (
              <div key={snapshot.policyId} className="flex-1 p-3">
                <p className="inline-flex rounded-md bg-[#102320]/95 px-3 py-2 text-sm font-semibold">{snapshot.policyId}</p>
              </div>
            ))}
          </div>
        )}
        {info && (
          <aside className="absolute bottom-4 right-4 max-w-[min(24rem,90%)] rounded-lg bg-[#102320]/95 p-4 text-sm shadow-lg">
            <div className="flex items-center justify-between gap-4">
              <h2 className="font-semibold">{info.title}</h2>
              <button type="button" className="min-h-10 px-2" onClick={() => setPicked(null)} aria-label="Đóng thông tin">×</button>
            </div>
            <p className="text-emerald-200">{info.subtitle}</p>
            <ul className="mt-2 space-y-1">{info.details.map((line) => <li key={line}>{line}</li>)}</ul>
          </aside>
        )}
      </div>
      {stats && (
        <p className="px-4 py-2 text-xs tabular-nums text-[#c4d8d0]">
          {stats.fps} FPS · {stats.frameMs} ms · {stats.drawCalls} lượt vẽ · {stats.geometries} hình học · {stats.textures} kết cấu
        </p>
      )}
    </section>
  );
}
