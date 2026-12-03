/**
 * Single-Canvas Split-Screen Renderer cho ChargePilot 3D (/demo).
 *
 * - 1 WebGLRenderer duy nhất (`setScissor` + `setViewport`) + 2 CSS2DRenderer độc lập (`overflow: hidden`).
 * - Bảng cấu hình đồ hoạ thống nhất (`GraphicsConfig`): Preset `auto | low | medium | high | custom`
 *   cộng khả năng tinh chỉnh từng mục mà giữ nguyên 100% độ sáng & chi tiết không gian.
 * - Chỉ raycast tại `pointerup` (click), đo thực tế FPS / ms / drawCalls / geometries / textures.
 */

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";

import type { DemoWorldSnapshot } from "@/lib/interactive/contract";

import {
  GRAPHICS_PRESETS,
  StationScene3D,
  type GraphicsConfig,
  type GraphicsTier,
  type PickedObjectInfo,
} from "./StationScene3D";
import type { SceneLayout } from "./sceneLayout";

export type ViewMode = "single" | "battle";
export type CameraPresetKey = "aerial" | "top" | "ac" | "dc";
export type GraphicsPresetMode = "auto" | GraphicsTier | "custom";

export interface HardwareStats {
  fps: number;
  frameMs: number;
  drawCalls: number;
  geometries: number;
  textures: number;
  effectiveTier: GraphicsTier | "custom";
}

const CAMERA_PRESETS: Record<CameraPresetKey, { pos: [number, number, number]; target: [number, number, number] }> = {
  aerial: { pos: [11, 28, 32], target: [0, 0, -6] },
  top: { pos: [0, 56, -5.99], target: [0, 0, -6] },
  ac: { pos: [-14, 7.5, -2.5], target: [-3, 0.8, -8.2] },
  dc: { pos: [14, 7.5, -2.5], target: [3, 0.8, -8.0] },
};

export interface DualCanvasCallbacks {
  onPick?: (side: "left" | "right", info: PickedObjectInfo | null) => void;
  onStats?: (stats: HardwareStats) => void;
  onConfigSync?: (cfg: GraphicsConfig, effectiveTier: GraphicsTier | "custom") => void;
}

export class DualCanvasRenderer {
  private readonly host: HTMLElement;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly leftScene: StationScene3D;
  private readonly rightScene: StationScene3D;
  private readonly leftLabelRenderer: CSS2DRenderer;
  private readonly rightLabelRenderer: CSS2DRenderer;
  private readonly leftControls: OrbitControls;
  private readonly rightControls: OrbitControls;
  private readonly rightInteractOverlay: HTMLDivElement;
  private readonly resizeObserver: ResizeObserver;
  private readonly callbacks: DualCanvasCallbacks;

  private mode: ViewMode = "battle";
  private presetMode: GraphicsPresetMode = "auto";
  private effectiveTier: GraphicsTier | "custom" = "medium";
  private currentConfig: GraphicsConfig = { ...GRAPHICS_PRESETS.medium };
  private syncCameras = true;
  private rafId: number | null = null;
  private lastTime = 0;
  private elapsed = 0;
  private frameCount = 0;
  private statsAccMs = 0;
  private autoSampleCount = 0;
  private autoFpsSum = 0;
  private pointerDownPos: { x: number; y: number } | null = null;
  private disposed = false;

  constructor(host: HTMLElement, initialMode: ViewMode, layout: SceneLayout, callbacks: DualCanvasCallbacks = {}) {
    this.host = host;
    this.mode = initialMode;
    this.callbacks = callbacks;

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: "high-performance",
    });
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.84;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.info.autoReset = false;
    this.renderer.domElement.style.display = "block";
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.renderer.domElement.style.outline = "none";
    this.host.appendChild(this.renderer.domElement);

    const startTier: GraphicsTier = initialMode === "battle" ? "medium" : "high";
    this.effectiveTier = startTier;
    this.currentConfig = { ...GRAPHICS_PRESETS[startTier] };
    this.leftScene = new StationScene3D(layout, this.currentConfig);
    this.rightScene = new StationScene3D(layout, this.currentConfig);

    this.leftLabelRenderer = new CSS2DRenderer();
    Object.assign(this.leftLabelRenderer.domElement.style, {
      position: "absolute",
      top: "0",
      left: "0",
      height: "100%",
      pointerEvents: "none",
      overflow: "hidden",
    });
    this.host.appendChild(this.leftLabelRenderer.domElement);

    this.rightLabelRenderer = new CSS2DRenderer();
    Object.assign(this.rightLabelRenderer.domElement.style, {
      position: "absolute",
      top: "0",
      right: "0",
      height: "100%",
      pointerEvents: "none",
      overflow: "hidden",
    });
    this.host.appendChild(this.rightLabelRenderer.domElement);

    this.rightInteractOverlay = document.createElement("div");
    Object.assign(this.rightInteractOverlay.style, {
      position: "absolute",
      top: "0",
      right: "0",
      width: "50%",
      height: "100%",
      pointerEvents: "none",
      touchAction: "none",
    });
    this.host.appendChild(this.rightInteractOverlay);

    this.leftControls = new OrbitControls(this.leftScene.camera, this.renderer.domElement);
    this.configureControls(this.leftControls);

    this.rightControls = new OrbitControls(this.rightScene.camera, this.rightInteractOverlay);
    this.configureControls(this.rightControls);

    this.leftControls.addEventListener("change", () => {
      if (this.syncCameras && this.mode === "battle") {
        this.rightScene.camera.position.copy(this.leftScene.camera.position);
        this.rightControls.target.copy(this.leftControls.target);
        this.rightScene.camera.lookAt(this.rightControls.target);
      }
    });

    this.renderer.domElement.addEventListener("pointerdown", this.handlePointerDown);
    this.renderer.domElement.addEventListener("pointerup", this.handlePointerUp);
    this.rightInteractOverlay.addEventListener("pointerdown", this.handlePointerDown);
    this.rightInteractOverlay.addEventListener("pointerup", this.handlePointerUp);

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(this.host);

    this.applyPreset("aerial");
    this.setMode(initialMode);
    this.lastTime = performance.now();
    this.rafId = requestAnimationFrame(this.loop);
  }

  private configureControls(ctrl: OrbitControls): void {
    ctrl.enableDamping = true;
    ctrl.dampingFactor = 0.08;
    ctrl.maxPolarAngle = Math.PI / 2 - 0.04;
    ctrl.minDistance = 6;
    ctrl.maxDistance = 120;
  }

  private handlePointerDown = (e: PointerEvent): void => {
    this.pointerDownPos = { x: e.clientX, y: e.clientY };
  };

  private handlePointerUp = (e: PointerEvent): void => {
    if (!this.pointerDownPos) return;
    const dist = Math.hypot(e.clientX - this.pointerDownPos.x, e.clientY - this.pointerDownPos.y);
    this.pointerDownPos = null;
    if (dist > 5) return;

    const rect = this.host.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    const relX = e.clientX - rect.left;
    const relY = e.clientY - rect.top;

    if (this.mode === "single") {
      const ndcX = (relX / rect.width) * 2 - 1;
      const ndcY = -(relY / rect.height) * 2 + 1;
      this.callbacks.onPick?.("left", this.leftScene.pickAtNdc(ndcX, ndcY));
      return;
    }

    const halfW = rect.width / 2;
    const side: "left" | "right" = relX < halfW ? "left" : "right";
    const localX = side === "left" ? relX : relX - halfW;
    const ndcX = (localX / halfW) * 2 - 1;
    const ndcY = -(relY / rect.height) * 2 + 1;
    const targetScene = side === "left" ? this.leftScene : this.rightScene;
    this.callbacks.onPick?.(side, targetScene.pickAtNdc(ndcX, ndcY));
  };

  private applyConfigInternal(cfg: GraphicsConfig, tierLabel: GraphicsTier | "custom"): void {
    this.currentConfig = { ...cfg };
    this.effectiveTier = tierLabel;

    const dpr = window.devicePixelRatio || 1;
    this.renderer.setPixelRatio(Math.min(dpr, cfg.pixelRatioCap));
    this.renderer.shadowMap.enabled = cfg.shadowMapSize > 0;
    this.renderer.shadowMap.needsUpdate = true;

    const maxAniso = this.renderer.capabilities.getMaxAnisotropy();
    const targetAniso = Math.min(maxAniso, cfg.anisotropy);
    const visited = new Set<THREE.Texture>();
    for (const { scene } of [this.leftScene, this.rightScene]) {
      scene.traverse((obj) => {
        const map = obj instanceof THREE.Mesh && obj.material instanceof THREE.MeshStandardMaterial
          ? obj.material.map : null;
        if (map && !visited.has(map)) {
          visited.add(map);
          if (map.anisotropy !== targetAniso) {
            map.anisotropy = targetAniso;
            map.needsUpdate = true;
          }
        }
      });
    }

    this.leftScene.applyGraphicsConfig(cfg);
    this.rightScene.applyGraphicsConfig(cfg);
    this.callbacks.onConfigSync?.(this.currentConfig, this.effectiveTier);
    this.resize();
  }

  public setGraphicsPreset(preset: GraphicsPresetMode): void {
    this.presetMode = preset;
    this.autoSampleCount = 0;
    this.autoFpsSum = 0;
    if (preset === "auto") {
      const startTier: GraphicsTier = this.mode === "battle" ? "medium" : "high";
      this.applyConfigInternal(GRAPHICS_PRESETS[startTier], startTier);
    } else if (preset !== "custom") {
      this.applyConfigInternal(GRAPHICS_PRESETS[preset], preset);
    }
  }

  public setCustomGraphicsConfig(cfg: GraphicsConfig): void {
    this.presetMode = "custom";
    this.autoSampleCount = 0;
    this.autoFpsSum = 0;
    this.applyConfigInternal(cfg, "custom");
  }

  public setMode(mode: ViewMode): void {
    this.mode = mode;
    this.rightLabelRenderer.domElement.style.display = mode === "battle" ? "block" : "none";
    this.updateOverlayPointerEvents();
    if (this.presetMode === "auto") {
      this.autoSampleCount = 0;
      this.autoFpsSum = 0;
      const startTier: GraphicsTier = mode === "battle" ? "medium" : "high";
      this.applyConfigInternal(GRAPHICS_PRESETS[startTier], startTier);
    } else {
      this.resize();
    }
  }

  public setSyncCameras(sync: boolean): void {
    this.syncCameras = sync;
    if (sync) {
      this.rightScene.camera.position.copy(this.leftScene.camera.position);
      this.rightControls.target.copy(this.leftControls.target);
      this.rightScene.camera.lookAt(this.rightControls.target);
    }
    this.updateOverlayPointerEvents();
  }

  private updateOverlayPointerEvents(): void {
    this.rightInteractOverlay.style.pointerEvents =
      this.mode === "battle" && !this.syncCameras ? "auto" : "none";
  }

  public applyPreset(key: CameraPresetKey): void {
    const p = CAMERA_PRESETS[key];
    for (const [cam, ctrl] of [
      [this.leftScene.camera, this.leftControls],
      [this.rightScene.camera, this.rightControls],
    ] as const) {
      cam.position.set(p.pos[0], p.pos[1], p.pos[2]);
      ctrl.target.set(p.target[0], p.target[1], p.target[2]);
      ctrl.update();
    }
  }

  public setNight(night: boolean): void {
    this.renderer.toneMappingExposure = night ? 1.05 : 0.84;
    this.leftScene.setNight(night);
    this.rightScene.setNight(night);
  }

  public setLabelsVisible(visible: boolean): void {
    this.leftScene.setLabelsVisible(visible);
    this.rightScene.setLabelsVisible(visible);
  }

  public applySnapshots(left: DemoWorldSnapshot, right?: DemoWorldSnapshot): void {
    this.leftScene.applySnapshot(left);
    if (right) {
      this.rightScene.applySnapshot(right);
    }
  }

  public resetScenes(): void {
    this.leftScene.reset();
    this.rightScene.reset();
    this.callbacks.onPick?.("left", null);
  }

  public getInspectInfo(side: "left" | "right", kind: "vehicle" | "charger", id: string): PickedObjectInfo | null {
    const target = side === "left" || this.mode === "single" ? this.leftScene : this.rightScene;
    return target.getInspectInfo(kind, id);
  }

  public resize(): void {
    if (this.disposed) return;
    const w = this.host.clientWidth;
    const h = this.host.clientHeight;
    if (w <= 0 || h <= 0) return;

    this.renderer.setSize(w, h, false);

    if (this.mode === "single") {
      this.leftScene.camera.aspect = w / h;
      this.leftScene.camera.updateProjectionMatrix();
      this.leftLabelRenderer.setSize(w, h);
      this.leftLabelRenderer.domElement.style.width = `${w}px`;
    } else {
      const halfW = Math.max(1, Math.floor(w / 2));
      this.leftScene.camera.aspect = halfW / h;
      this.leftScene.camera.updateProjectionMatrix();
      this.rightScene.camera.aspect = (w - halfW) / h;
      this.rightScene.camera.updateProjectionMatrix();

      this.leftLabelRenderer.setSize(halfW, h);
      this.leftLabelRenderer.domElement.style.width = `${halfW}px`;
      this.rightLabelRenderer.setSize(w - halfW, h);
      this.rightLabelRenderer.domElement.style.width = `${w - halfW}px`;
    }
  }

  private loop = (now: number): void => {
    if (this.disposed) return;
    this.rafId = requestAnimationFrame(this.loop);

    const dtMs = Math.max(1, now - this.lastTime);
    this.lastTime = now;
    const dtSec = dtMs / 1000;
    this.elapsed += dtSec;

    this.leftControls.update();
    if (this.mode === "battle" && !this.syncCameras) {
      this.rightControls.update();
    }

    this.leftScene.tick(dtSec, this.elapsed);
    if (this.mode === "battle") {
      this.rightScene.tick(dtSec, this.elapsed);
    }

    const w = this.host.clientWidth;
    const h = this.host.clientHeight;
    if (w > 0 && h > 0) {
      this.renderer.info.reset();
      if (this.mode === "single") {
        this.renderer.setScissorTest(false);
        this.renderer.setViewport(0, 0, w, h);
        this.renderer.render(this.leftScene.scene, this.leftScene.camera);
        this.leftLabelRenderer.render(this.leftScene.scene, this.leftScene.camera);
      } else {
        const halfW = Math.floor(w / 2);
        this.renderer.setScissorTest(true);

        this.renderer.setViewport(0, 0, halfW, h);
        this.renderer.setScissor(0, 0, halfW, h);
        this.renderer.render(this.leftScene.scene, this.leftScene.camera);
        this.leftLabelRenderer.render(this.leftScene.scene, this.leftScene.camera);

        const rightW = w - halfW;
        this.renderer.setViewport(halfW, 0, rightW, h);
        this.renderer.setScissor(halfW, 0, rightW, h);
        this.renderer.render(this.rightScene.scene, this.rightScene.camera);
        this.rightLabelRenderer.render(this.rightScene.scene, this.rightScene.camera);

        this.renderer.setScissorTest(false);
      }
    }

    this.frameCount += 1;
    this.statsAccMs += dtMs;
    if (this.statsAccMs >= 500) {
      const avgMs = this.statsAccMs / this.frameCount;
      const fps = Math.round(1000 / Math.max(1, avgMs));

      if (this.presetMode === "auto") {
        this.autoSampleCount += 1;
        this.autoFpsSum += fps;
        if (this.autoSampleCount >= 5) {
          const avgFps = this.autoFpsSum / this.autoSampleCount;
          if (avgFps < 28 && this.effectiveTier === "high") {
            this.applyConfigInternal(GRAPHICS_PRESETS.medium, "medium");
          } else if (avgFps < 24 && this.effectiveTier === "medium") {
            this.applyConfigInternal(GRAPHICS_PRESETS.low, "low");
          }
          this.autoSampleCount = 0;
          this.autoFpsSum = 0;
        }
      }

      this.callbacks.onStats?.({
        fps,
        frameMs: Math.round(avgMs * 10) / 10,
        drawCalls: this.renderer.info.render.calls,
        geometries: this.renderer.info.memory.geometries,
        textures: this.renderer.info.memory.textures,
        effectiveTier: this.effectiveTier,
      });
      this.frameCount = 0;
      this.statsAccMs = 0;
    }
  };

  public dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    if (this.rafId !== null) cancelAnimationFrame(this.rafId);
    this.resizeObserver.disconnect();
    this.renderer.domElement.removeEventListener("pointerdown", this.handlePointerDown);
    this.renderer.domElement.removeEventListener("pointerup", this.handlePointerUp);
    this.rightInteractOverlay.removeEventListener("pointerdown", this.handlePointerDown);
    this.rightInteractOverlay.removeEventListener("pointerup", this.handlePointerUp);
    this.leftControls.dispose();
    this.rightControls.dispose();
    this.leftScene.dispose();
    this.rightScene.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
    this.leftLabelRenderer.domElement.remove();
    this.rightLabelRenderer.domElement.remove();
    this.rightInteractOverlay.remove();
  }
}
