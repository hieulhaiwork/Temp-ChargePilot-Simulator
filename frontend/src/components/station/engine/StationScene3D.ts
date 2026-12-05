/**
 * Reusable Three.js 3D Scene Engine cho ChargePilot (/demo).
 *
 * - Giữ ĐẦY ĐỦ toàn bộ chi tiết không gian từ `index.html` ở mọi mức cấu hình.
 * - Hỗ trợ 3 mức đồ hoạ động (`low` | `medium` | `high`): chỉ giảm chất lượng dựng hình
 *   (bóng đổ, Sky, đèn ban đêm, castShadow của cây/toà nhà), KHÔNG cắt bỏ kiến trúc.
 * - Sửa triệt để 3 bug G1:
 *   1. Huỷ animation cũ ngay khi snapshot đổi trạng thái (hết hoàn toàn "xác xe").
 *   2. Lộ trình waypoint từ làn chờ Tây → khu DC Đông đi vòng đúng chiều một chiều qua lối Bắc (z = -17.5).
 *   3. Gộp nhãn CSS2D gọn gàng: mỗi ô có xe chỉ hiện 1 nhãn thống nhất (không đè chữ trụ lên xe).
 */

import * as THREE from "three";
import { Sky } from "three/examples/jsm/objects/Sky.js";
import { CSS2DObject } from "three/examples/jsm/renderers/CSS2DRenderer.js";

import type {
  ConnectorStatus,
  DemoVehicleState,
  DemoWorldSnapshot,
  LiveConnectorId,
  VehicleModelCode,
} from "@/lib/interactive/contract";

import {
  AMBIENT_PARKED_CARS,
  HEAD,
  LAYOUT,
  VEHICLE_SPECS,
  WAITING_SLOTS,
  Y,
  acquireSharedAssets,
  canvasTexture,
  releaseSharedAssets,
  type BaySpec,
  type SharedSceneAssets,
} from "./sharedAssets";
import { indexSnapshot, type MappedBay, type SceneLayout } from "./sceneLayout";

export type GraphicsTier = "low" | "medium" | "high";

export interface GraphicsConfig {
  pixelRatioCap: number; // 0.9 | 1.25 | 2.0
  shadowMapSize: 0 | 1024 | 2048; // 0 = tắt bóng đổ
  treeShadows: boolean;
  bumpMaps: boolean;
  anisotropy: 1 | 4 | 16;
  skyDome: boolean;
  nightStreetlights: boolean;
}

export const GRAPHICS_PRESETS: Record<GraphicsTier, GraphicsConfig> = {
  low: {
    pixelRatioCap: 0.9,
    shadowMapSize: 0,
    treeShadows: false,
    bumpMaps: false,
    anisotropy: 1,
    skyDome: false,
    nightStreetlights: false,
  },
  medium: {
    pixelRatioCap: 1.25,
    shadowMapSize: 1024,
    treeShadows: false,
    bumpMaps: true,
    anisotropy: 4,
    skyDome: true,
    nightStreetlights: true,
  },
  high: {
    pixelRatioCap: 2.0,
    shadowMapSize: 2048,
    treeShadows: true,
    bumpMaps: true,
    anisotropy: 16,
    skyDome: true,
    nightStreetlights: true,
  },
};

export interface PickedObjectInfo {
  kind: "vehicle" | "charger";
  id: string;
  title: string;
  subtitle: string;
  details: string[];
}

interface ConnectorVisual {
  connectorId: LiveConnectorId;
  chargerObj: THREE.Group;
  kind: "ac" | "dc";
  ledMat: THREE.MeshStandardMaterial;
  outletLocal: THREE.Vector3;
  holsterLocal: THREE.Vector3;
  cableMesh: THREE.Mesh | null;
  cableCurve: THREE.CatmullRomCurve3 | null;
  pulseMeshes: THREE.Mesh[];
  pulsePhase: number;
  powerKw: number;
  maxPowerKw: number;
  status: ConnectorStatus;
  handleGroup: THREE.Group | null;
  tagEl: HTMLDivElement;
  tagObj: CSS2DObject;
  bay: MappedBay;
  lastCableKey: string;
}

interface WaypointAnim {
  targetConnectorId: LiveConnectorId | null;
  points: THREE.Vector3[];
  headings: number[];
  segmentIndex: number;
  t: number;
  speed: number;
  delaySeconds: number;
}

interface VehicleVisual {
  bookingId: string;
  model: VehicleModelCode;
  root: THREE.Group;
  bodyMat: THREE.MeshStandardMaterial;
  shadowGeo: THREE.PlaneGeometry;
  plumbobMesh: THREE.Mesh | null;
  plumbobMat: THREE.MeshStandardMaterial | null;
  guideMesh: THREE.Mesh | null;
  tagEl: HTMLDivElement;
  tagObj: CSS2DObject;
  state: DemoVehicleState;
  anim: WaypointAnim | null;
  targetPos: THREE.Vector3;
  targetHeading: number;
}

const LED_COLORS: Record<ConnectorStatus, number> = {
  idle: 0x39d98a,
  charging: 0x3aa6ff,
  throttled: 0xf59e0b,
  paused: 0xf59e0b,
  finished: 0x2dd4bf,
  fault: 0xff4d4d,
};

const STATUS_VI: Record<ConnectorStatus, string> = {
  idle: "Trống",
  charging: "Đang sạc",
  throttled: "Giảm tải",
  paused: "Tạm dừng · Giữ cổng",
  finished: "Đầy · Chưa rút",
  fault: "LỖI TRỤ",
};

const DAY_BG = new THREE.Color(0xc9d9e8);
const NIGHT_BG = new THREE.Color(0x0a1221);
const SUN_DIR = new THREE.Vector3(0.62, 0.68, 0.39).normalize();

function bayParkPose(bay: BaySpec, model: VehicleModelCode): { pos: THREE.Vector3; heading: number } {
  const spec = VEHICLE_SPECS[model];
  const west = bay.row === "innerWest";
  const heading = west ? HEAD.E : HEAD.W;
  const frontAxleOffset = spec.xF - spec.L / 2;
  const hx = Math.cos(heading);
  const xBase = west ? -1.5 - spec.wr : 1.5 + spec.wr;
  return {
    pos: new THREE.Vector3(xBase - hx * frontAxleOffset, Y.paver - 0.004, bay.zc),
    heading,
  };
}

function buildStaticGroup(
  geos: Record<string, THREE.BufferGeometry>,
  materials: Record<string, THREE.Material>,
  opts: { cast?: boolean; receive?: boolean; noCast?: string[] } = {},
): THREE.Group {
  const { cast = true, receive = true, noCast = [] } = opts;
  const g = new THREE.Group();
  for (const [key, geo] of Object.entries(geos)) {
    const mat = materials[key];
    if (!mat) continue;
    const mesh = new THREE.Mesh(geo, mat);
    mesh.castShadow = cast && !noCast.includes(key);
    mesh.receiveShadow = receive;
    mesh.name = key;
    g.add(mesh);
  }
  return g;
}

function lerpAngle(a: number, b: number, t: number): number {
  let diff = ((b - a + Math.PI) % (Math.PI * 2)) - Math.PI;
  if (diff < -Math.PI) diff += Math.PI * 2;
  return a + diff * t;
}

export class StationScene3D {
  public readonly scene: THREE.Scene;
  public readonly camera: THREE.PerspectiveCamera;

  private readonly assets: SharedSceneAssets;
  private readonly environmentMaterials: Record<string, THREE.Material>;
  private readonly sun: THREE.DirectionalLight;
  private readonly hemi: THREE.HemisphereLight;
  private readonly sky: Sky;
  private readonly nightLights = new THREE.Group();
  private readonly nightWindowMeshes: THREE.InstancedMesh[] = [];
  private readonly vegMeshes: THREE.InstancedMesh[] = [];
  private readonly buildingGroups: THREE.Group[] = [];
  private readonly chargerRoot = new THREE.Group();
  private readonly vehicleRoot = new THREE.Group();
  private readonly cableRoot = new THREE.Group();
  private readonly guideRoot = new THREE.Group();
  private readonly ownedMats: THREE.Material[] = [];
  private readonly ownedGeos: THREE.BufferGeometry[] = [];
  private readonly ownedTextures: THREE.Texture[] = [];
  private readonly connectors = new Map<LiveConnectorId, ConnectorVisual>();
  private readonly vehicles = new Map<string, VehicleVisual>();
  private readonly departingVehicles: VehicleVisual[] = [];
  private readonly queueOverflowEl: HTMLDivElement;
  private readonly queueOverflowObj: CSS2DObject;
  private readonly raycaster = new THREE.Raycaster();
  private readonly lampLensMat: THREE.MeshStandardMaterial;
  private readonly pulseGeo: THREE.SphereGeometry;
  private readonly pulseMatNormal: THREE.MeshStandardMaterial;
  private readonly pulseMatThrottled: THREE.MeshStandardMaterial;
  private readonly guideMat: THREE.MeshStandardMaterial;

  private lastSnapshot: DemoWorldSnapshot | null = null;
  private config: GraphicsConfig = { ...GRAPHICS_PRESETS.medium };
  private isNight = false;
  private labelsVisible = true;
  private disposed = false;

  constructor(private readonly layout: SceneLayout, initialConfig: GraphicsConfig = GRAPHICS_PRESETS.medium) {
    this.config = { ...initialConfig };
    this.assets = acquireSharedAssets();

    this.scene = new THREE.Scene();
    this.scene.background = DAY_BG.clone();
    this.scene.fog = new THREE.Fog(0xcfd9e2, 140, 520);

    this.camera = new THREE.PerspectiveCamera(40, 1, 0.5, 900);
    this.camera.position.set(11, 28, 32);
    this.camera.lookAt(0, 0, -6);

    // Clone riêng material lampLens để bật/tắt sáng đèn đường độc lập từng scene
    this.lampLensMat = (this.assets.materials.lampLens as THREE.MeshStandardMaterial).clone();
    this.ownedMats.push(this.lampLensMat);

    // Xung điện chạy dọc dây sạc (tỷ lệ theo powerKw / maxPowerKw)
    this.pulseGeo = new THREE.SphereGeometry(0.062, 8, 8);
    this.ownedGeos.push(this.pulseGeo);
    this.pulseMatNormal = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 2.8,
      roughness: 0.2,
    });
    this.pulseMatThrottled = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xf59e0b,
      emissiveIntensity: 2.6,
      roughness: 0.2,
    });
    this.guideMat = new THREE.MeshStandardMaterial({
      color: 0x34d399,
      emissive: 0x10b981,
      emissiveIntensity: 1.8,
      transparent: true,
      opacity: 0.78,
      roughness: 0.3,
    });
    this.ownedMats.push(this.pulseMatNormal, this.pulseMatThrottled, this.guideMat);

    // Sky (bật ở Medium / High ban ngày)
    this.sky = new Sky();
    this.sky.scale.setScalar(2000);
    this.sky.material.uniforms.turbidity.value = 4.5;
    this.sky.material.uniforms.rayleigh.value = 1.4;
    this.sky.material.uniforms.mieCoefficient.value = 0.004;
    this.sky.material.uniforms.mieDirectionalG.value = 0.82;
    this.sky.material.uniforms.sunPosition.value.copy(SUN_DIR);
    this.scene.add(this.sky);

    // Lighting
    this.sun = new THREE.DirectionalLight(0xfff0dc, 2.6);
    this.sun.position.copy(SUN_DIR).multiplyScalar(110);
    this.sun.target.position.set(0, 0, -5);
    this.sun.shadow.camera.left = -46;
    this.sun.shadow.camera.right = 46;
    this.sun.shadow.camera.top = 46;
    this.sun.shadow.camera.bottom = -46;
    this.sun.shadow.camera.near = 15;
    this.sun.shadow.camera.far = 230;
    this.sun.shadow.bias = -0.00035;
    this.sun.shadow.normalBias = 0.025;
    this.scene.add(this.sun, this.sun.target);

    this.hemi = new THREE.HemisphereLight(0xd6e6ff, 0x6b6150, 0.65);
    this.scene.add(this.hemi);

    // Static environment (100% chi tiết từ index.html — không cắt bỏ ở bất kỳ mức cấu hình nào)
    const sceneMats: Record<string, THREE.Material> = { ...this.assets.materials, lampLens: this.lampLensMat };
    for (const key of ["asphalt", "road", "paver", "paverWarm", "paverPink", "concrete"]) {
      const material = sceneMats[key].clone();
      sceneMats[key] = material;
      this.ownedMats.push(material);
    }
    this.environmentMaterials = sceneMats;
    this.scene.add(buildStaticGroup(this.assets.groundGeos, sceneMats, { cast: false, receive: true }));
    this.scene.add(buildStaticGroup(this.assets.paintGeos, sceneMats, { cast: false, receive: true }));
    this.scene.add(buildStaticGroup(this.assets.propsGeos, sceneMats, { cast: true, receive: true }));
    this.scene.add(buildStaticGroup(this.assets.elecGeos, sceneMats, { cast: true, receive: true }));
    this.scene.add(
      buildStaticGroup(this.assets.lightFixGeos, sceneMats, {
        cast: true,
        receive: true,
        noCast: ["lampLens"],
      }),
    );

    this.buildBuildings(sceneMats);
    this.buildSigns();
    this.buildDecals();
    this.buildVegetation();
    this.buildAmbientParkedCars();
    this.buildChargers();
    this.buildNightLights();

    this.scene.add(this.nightLights);
    this.scene.add(this.chargerRoot);
    this.scene.add(this.guideRoot);
    this.scene.add(this.cableRoot);
    this.scene.add(this.vehicleRoot);

    this.queueOverflowEl = document.createElement("div");
    this.queueOverflowEl.style.cssText =
      "font:700 11px/1.2 system-ui,sans-serif;padding:4px 8px;border-radius:999px;background:#7c2d12ee;color:#fef3c7;border:1px solid #f59e0b;white-space:nowrap;box-shadow:0 2px 8px rgba(0,0,0,0.45);";
    this.queueOverflowObj = new CSS2DObject(this.queueOverflowEl);
    this.queueOverflowObj.position.set(-15.6, 2.5, 10.6);
    this.queueOverflowObj.visible = false;
    this.scene.add(this.queueOverflowObj);

    this.applyGraphicsConfig(initialConfig);
  }

  private buildBuildings(mats: Record<string, THREE.Material>): void {
    for (const entry of this.assets.buildings) {
      const g = buildStaticGroup(entry.geos, mats, {
        cast: true,
        receive: true,
        noCast: ["railGlass", "lampLens"],
      });
      g.position.set(entry.pos[0], entry.pos[1], entry.pos[2]);
      g.rotation.y = entry.ry;
      if (entry.nightWindowMatrices.length > 0) {
        const im = new THREE.InstancedMesh(
          this.assets.nightWindowGeo,
          this.assets.materials.winLit,
          entry.nightWindowMatrices.length,
        );
        entry.nightWindowMatrices.forEach((m, i) => im.setMatrixAt(i, m));
        im.visible = false;
        g.add(im);
        this.nightWindowMeshes.push(im);
      }
      this.scene.add(g);
      this.buildingGroups.push(g);
    }
  }

  private buildSigns(): void {
    const signMatCache = new Map<string, THREE.MeshStandardMaterial>();
    for (const [k, tex] of Object.entries(this.assets.signTextures)) {
      const m = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.45, transparent: true });
      signMatCache.set(k, m);
      this.ownedMats.push(m);
    }
    for (const p of this.assets.signPlacements) {
      const mat = signMatCache.get(p.texKey);
      if (!mat) continue;
      const geo = new THREE.PlaneGeometry(p.w, p.h);
      this.ownedGeos.push(geo);
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(p.x, p.y, p.z);
      mesh.rotation.y = p.ry;
      this.scene.add(mesh);
    }
  }

  private buildDecals(): void {
    const addDecal = (tex: THREE.CanvasTexture, w: number, h: number, x: number, z: number, rotY: number) => {
      const geo = new THREE.PlaneGeometry(w, h);
      geo.rotateX(-Math.PI / 2);
      geo.rotateY(rotY);
      geo.translate(x, Y.decal, z);
      const mat = new THREE.MeshStandardMaterial({
        map: tex,
        transparent: true,
        depthWrite: false,
        roughness: 0.65,
        polygonOffset: true,
        polygonOffsetFactor: -4,
      });
      this.ownedGeos.push(geo);
      this.ownedMats.push(mat);
      const mesh = new THREE.Mesh(geo, mat);
      mesh.receiveShadow = true;
      this.scene.add(mesh);
    };

    for (const bay of this.layout.byConnector.values()) {
      const r = LAYOUT[bay.row];
      const mouthX = bay.row === "innerWest" ? r.x0 + 1.05 : r.x1 - 1.05;
      const rot = bay.row === "innerWest" ? -Math.PI / 2 : Math.PI / 2;
      const label = canvasTexture(256, 128, (ctx, width, height) => {
        ctx.fillStyle = bay.kind === "ac" ? "#e9f7ee" : "#e6f2fc";
        ctx.font = "700 58px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(bay.connectorId, width / 2, height / 2, width - 8);
      });
      this.ownedTextures.push(label);
      addDecal(label, 2.0, 0.9, mouthX, bay.zc, rot);
      addDecal(bay.kind === "ac" ? this.assets.evAcTex : this.assets.evDcTex, 1.2, 1.2, bay.xc, bay.zc, rot);
    }
    for (const slot of WAITING_SLOTS) {
      addDecal(this.assets.waitTex, 1.8, 0.85, slot.x + 1.1, slot.z, Math.PI / 2);
    }
    addDecal(this.assets.stopTex, 3.2, 2.0, 9.5, 10.4, Math.PI);
    addDecal(this.assets.stopTex, 2.8, 1.8, 2.4, -17.5, Math.PI / 2);
  }

  private buildVegetation(): void {
    const m4 = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const col = new THREE.Color();

    for (const kind of ["round", "tall", "small"] as const) {
      const list = this.assets.treePlacements.filter((t) => t.kind === kind);
      if (!list.length) continue;
      const fol = new THREE.InstancedMesh(this.assets.treeGeos[kind].fol, this.assets.materials.foliage, list.length);
      const trunk = new THREE.InstancedMesh(this.assets.treeGeos[kind].trunk, this.assets.materials.trunk, list.length);
      list.forEach((t, i) => {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), i * 1.37);
        m4.compose(new THREE.Vector3(t.x, t.y, t.z), q, new THREE.Vector3(t.s, t.s, t.s));
        fol.setMatrixAt(i, m4);
        trunk.setMatrixAt(i, m4);
        col.setHSL(0.22 + (i % 4) * 0.018, 0.45, 0.24 + (i % 3) * 0.03);
        fol.setColorAt(i, col);
      });
      fol.receiveShadow = true;
      trunk.receiveShadow = true;
      this.scene.add(fol, trunk);
      this.vegMeshes.push(fol, trunk);
    }

    const shrubs = this.assets.shrubPlacements;
    if (shrubs.length) {
      const sm = new THREE.InstancedMesh(this.assets.shrubGeo, this.assets.materials.foliage, shrubs.length);
      shrubs.forEach(([x, z, s, y], i) => {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), i * 0.9);
        m4.compose(new THREE.Vector3(x, y + s * 0.35, z), q, new THREE.Vector3(s, s * 0.75, s));
        sm.setMatrixAt(i, m4);
        col.setHSL(0.24 + (i % 3) * 0.025, 0.45, 0.22 + (i % 2) * 0.04);
        sm.setColorAt(i, col);
      });
      sm.receiveShadow = true;
      this.scene.add(sm);
      this.vegMeshes.push(sm);
    }
  }

  private buildAmbientParkedCars(): void {
    for (const item of AMBIENT_PARKED_CARS) {
      const spec = VEHICLE_SPECS[item.model];
      const bodyMat = new THREE.MeshStandardMaterial({ color: item.color, roughness: 0.34, metalness: 0.35 });
      this.ownedMats.push(bodyMat);
      const group = new THREE.Group();
      for (const [k, geo] of Object.entries(this.assets.vehicleGeos[item.model])) {
        const mat = k === "body" ? bodyMat : this.assets.materials[k];
        if (!mat) continue;
        const m = new THREE.Mesh(geo, mat);
        m.castShadow = this.config.shadowMapSize > 0;
        m.receiveShadow = true;
        group.add(m);
      }
      const shGeo = new THREE.PlaneGeometry(spec.L + 0.7, spec.W + 0.6);
      shGeo.rotateX(-Math.PI / 2);
      this.ownedGeos.push(shGeo);
      const sh = new THREE.Mesh(shGeo, this.assets.materials.carShadow);
      sh.position.y = Y.shadow - (Y.paver - 0.004);
      group.add(sh);
      group.position.set(item.x, Y.paver - 0.004, item.z);
      group.rotation.y = item.heading;
      this.scene.add(group);
    }
  }

  private buildNightLights(): void {
    this.nightLights.visible = false;
    for (const sp of this.assets.streetlightSpots) {
      const s = new THREE.SpotLight(0xffe0b5, 160, 28, 1.05, 0.6, 2);
      s.position.set(sp.x, sp.y, sp.z);
      s.target.position.set(sp.tx, 0, sp.tz);
      this.nightLights.add(s, s.target);
    }
    for (const c of this.layout.placements) {
      const p = c.pos.clone().add(new THREE.Vector3(c.kind === "dc" ? 0.9 : -0.8, 1.6, 0));
      const l = new THREE.PointLight(c.kind === "dc" ? 0xbfe2ff : 0xc9f2d8, 4, 7, 2);
      l.position.copy(p);
      this.nightLights.add(l);
    }
  }

  private buildChargers(): void {
    const byBay = new Map([...this.layout.byConnector.values()].map((bay) => [bay.sceneBayId, bay]));
    for (const c of this.layout.placements) {
      const bays = c.bays.flatMap((id) => {
        const bay = byBay.get(id);
        return bay ? [bay] : [];
      });
      const cabinetId = bays[0].cabinetId;
      const tpl = c.kind === "ac" ? this.assets.acTemplate : this.assets.dcTemplate;
      const group = buildStaticGroup(tpl.geos, this.assets.materials, { cast: true, receive: true });
      group.position.copy(c.pos);
      group.rotation.y = c.rotY;
      group.name = cabinetId;
      group.userData.pick = { kind: "charger", id: cabinetId };
      this.chargerRoot.add(group);
      group.updateMatrixWorld(true);

      const outletWorldPositions = tpl.outlets.map((outlet) => group.localToWorld(outlet.clone()));
      for (const bay of bays) {
        const idx = outletWorldPositions.reduce((nearest, position, i) =>
          Math.abs(position.z - bay.zc) < Math.abs(outletWorldPositions[nearest].z - bay.zc) ? i : nearest, 0);
        const ledMat = new THREE.MeshStandardMaterial({
          color: 0x111111,
          emissive: LED_COLORS.idle,
          emissiveIntensity: 2.0,
        });
        const ledGeo =
          c.kind === "ac"
            ? new THREE.BoxGeometry(0.22, 0.024, 0.016)
            : new THREE.BoxGeometry(0.024, 1.05, 0.024);
        this.ownedGeos.push(ledGeo);
        const ledMesh = new THREE.Mesh(ledGeo, ledMat);
        if (c.kind === "ac") {
          ledMesh.position.set(0, 1.2, 0.095);
        } else {
          ledMesh.position.set(idx === 0 ? -0.34 : 0.34, 1.0, 0.28);
        }
        group.add(ledMesh);

        const tagEl = document.createElement("div");
        tagEl.style.cssText =
          "font:600 9.5px/1.15 system-ui,sans-serif;padding:1.5px 5px;border-radius:4px;background:rgba(15,23,29,0.72);color:#cbd5e1;border:1px solid rgba(57,217,138,0.4);white-space:nowrap;opacity:0.65;";
        tagEl.textContent = bay.connectorId;
        const tagObj = new CSS2DObject(tagEl);
        tagObj.position.set(bay.row === "innerWest" ? -2.2 : 2.2, 1.9, bay.zc);
        this.scene.add(tagObj);

        const pulseMeshes: THREE.Mesh[] = [];
        for (let p = 0; p < 3; p++) {
          const pm = new THREE.Mesh(this.pulseGeo, this.pulseMatNormal);
          pm.visible = false;
          this.cableRoot.add(pm);
          pulseMeshes.push(pm);
        }

        const visual: ConnectorVisual = {
          connectorId: bay.connectorId,
          chargerObj: group,
          kind: c.kind,
          ledMat,
          outletLocal: tpl.outlets[idx].clone(),
          holsterLocal: tpl.holsters[idx].clone(),
          cableMesh: null,
          cableCurve: null,
          pulseMeshes,
          pulsePhase: Math.random(),
          powerKw: 0,
          maxPowerKw: bay.maxPowerKw,
          status: "idle",
          handleGroup: null,
          tagEl,
          tagObj,
          bay,
          lastCableKey: "",
        };
        this.connectors.set(bay.connectorId, visual);
        this.holsterCable(visual);
      }
    }
  }

  /** Áp dụng bảng cấu hình đồ hoạ thống nhất — KHÔNG thay đổi độ sáng hay cắt bỏ không gian. */
  public applyGraphicsConfig(cfg: GraphicsConfig): void {
    this.config = { ...cfg };
    const castShadows = cfg.shadowMapSize > 0;
    this.sun.castShadow = castShadows;
    if (castShadows && this.sun.shadow.mapSize.x !== cfg.shadowMapSize) {
      this.sun.shadow.mapSize.set(cfg.shadowMapSize, cfg.shadowMapSize);
      this.sun.shadow.map?.dispose();
      this.sun.shadow.map = null;
    }

    const bumpMul = cfg.bumpMaps ? (cfg.anisotropy >= 16 ? 1.15 : 0.7) : 0;
    const baseBump: Record<string, number> = {
      asphalt: 0.55,
      road: 0.55,
      paver: 0.95,
      paverWarm: 0.8,
      paverPink: 0.95,
      concrete: 0.5,
    };
    for (const [k, base] of Object.entries(baseBump)) {
      const mat = this.environmentMaterials[k];
      if (mat instanceof THREE.MeshStandardMaterial) {
        mat.bumpScale = base * bumpMul;
      }
    }

    for (const m of this.vegMeshes) m.castShadow = castShadows && cfg.treeShadows;

    for (const g of this.buildingGroups) {
      g.traverse((obj) => {
        if (obj instanceof THREE.Mesh && obj.name !== "railGlass" && obj.name !== "lampLens") {
          obj.castShadow = castShadows;
        }
      });
    }

    for (const vis of this.vehicles.values()) {
      vis.root.traverse((obj) => {
        if (obj instanceof THREE.Mesh && obj.material !== this.assets.materials.carShadow) {
          obj.castShadow = castShadows;
        }
      });
    }

    this.applyAtmosphere();
  }

  private applyAtmosphere(): void {
    const useSky = !this.isNight && this.config.skyDome;
    this.sky.visible = useSky;
    this.scene.background = useSky ? null : (this.isNight ? NIGHT_BG : DAY_BG).clone();
    if (this.scene.fog instanceof THREE.Fog) {
      this.scene.fog.color.set(this.isNight ? 0x0a1221 : 0xcfd9e2);
      this.scene.fog.near = this.isNight ? 80 : 140;
      this.scene.fog.far = this.isNight ? 320 : 520;
    }

    // Độ sáng ban ngày đồng nhất 100% giữa Thấp / Trung / Cao (không bị nhảy trắng xoá!)
    this.sun.intensity = this.isNight ? 0.32 : 2.55;
    this.sun.color.set(this.isNight ? 0x8ea8ff : 0xfff0dc);
    this.hemi.intensity = this.isNight ? (this.config.nightStreetlights ? 0.24 : 0.42) : 0.52;
    this.lampLensMat.emissiveIntensity = this.isNight ? 8 : 0;

    for (const im of this.nightWindowMeshes) im.visible = this.isNight;
    this.nightLights.visible = this.isNight && this.config.nightStreetlights;

    for (const con of this.connectors.values()) {
      con.ledMat.emissiveIntensity = this.isNight ? 3.5 : 2.1;
    }
  }

  private clearConnectorCable(con: ConnectorVisual): void {
    if (con.cableMesh) {
      this.cableRoot.remove(con.cableMesh);
      con.cableMesh.geometry.dispose();
      con.cableMesh = null;
    }
    con.cableCurve = null;
    for (const pm of con.pulseMeshes) pm.visible = false;
    if (con.handleGroup) {
      this.cableRoot.remove(con.handleGroup);
      con.handleGroup = null;
    }
  }

  private holsterCable(con: ConnectorVisual): void {
    if (con.lastCableKey === "holster") return;
    this.clearConnectorCable(con);
    const a = con.chargerObj.localToWorld(con.outletLocal.clone());
    const h = con.chargerObj.localToWorld(con.holsterLocal.clone());
    const fwd = new THREE.Vector3(0, 0, 1).applyQuaternion(con.chargerObj.quaternion);
    const low = a.clone().lerp(h, 0.5).add(fwd.clone().multiplyScalar(0.22));
    low.y = Y.kerb + 0.28;
    const pts = [
      a,
      a.clone().add(fwd.clone().multiplyScalar(0.08)).add(new THREE.Vector3(0, -0.3, 0)),
      low,
      h.clone().add(fwd.clone().multiplyScalar(0.1)).add(new THREE.Vector3(0, -0.25, 0)),
      h.clone().add(new THREE.Vector3(0, -0.06, 0)),
    ];
    const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal");
    const tubeGeo = new THREE.TubeGeometry(curve, 24, con.kind === "dc" ? 0.027 : 0.018, 6, false);
    con.cableMesh = new THREE.Mesh(tubeGeo, this.assets.materials.cable);
    this.cableRoot.add(con.cableMesh);

    const handle = buildStaticGroup(this.assets.handleGeos, this.assets.materials, { cast: false, receive: false });
    handle.position.copy(h).add(fwd.clone().multiplyScalar(0.02));
    handle.lookAt(h.clone().add(new THREE.Vector3(0, -1, 0)).add(fwd.clone().multiplyScalar(0.02)));
    con.handleGroup = handle;
    this.cableRoot.add(handle);
    con.lastCableKey = "holster";
  }

  private plugCableToCar(con: ConnectorVisual, car: VehicleVisual): void {
    const key = `plug:${car.bookingId}:${car.root.position.x.toFixed(2)}:${car.root.position.z.toFixed(2)}`;
    if (con.lastCableKey === key) return;
    this.clearConnectorCable(con);

    const spec = VEHICLE_SPECS[car.model];
    const a = con.chargerObj.localToWorld(con.outletLocal.clone());
    const side = con.bay.row === "innerWest" ? -1 : 1;
    const localPort = new THREE.Vector3(spec.xF - spec.L / 2, spec.beltY - 0.12, side * (spec.W / 2 + 0.01));
    car.root.updateMatrixWorld(true);
    const p = car.root.localToWorld(localPort);
    const out = new THREE.Vector3(0, 0, side).applyQuaternion(car.root.quaternion);
    const end = p.clone().add(out.clone().multiplyScalar(0.17));
    const toEnd = end.clone().sub(a);
    toEnd.y = 0;
    toEnd.normalize();

    const pts = [
      a,
      a.clone().add(toEnd.clone().multiplyScalar(0.12)).add(new THREE.Vector3(0, -0.28, 0)),
      a.clone().lerp(end, 0.5).setY(0.24),
      end.clone().add(out.clone().multiplyScalar(0.28)).add(new THREE.Vector3(0, -0.32, 0)),
      end,
    ];
    const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal");
    con.cableCurve = curve;
    const tubeGeo = new THREE.TubeGeometry(curve, 28, con.kind === "dc" ? 0.027 : 0.018, 6, false);
    con.cableMesh = new THREE.Mesh(tubeGeo, this.assets.materials.cable);
    this.cableRoot.add(con.cableMesh);

    const handle = buildStaticGroup(this.assets.handleGeos, this.assets.materials, { cast: false, receive: false });
    handle.position.copy(p).add(out.clone().multiplyScalar(0.09));
    handle.lookAt(p);
    con.handleGroup = handle;
    this.cableRoot.add(handle);
    con.lastCableKey = key;
  }

  private createVehicleVisual(v: DemoVehicleState): VehicleVisual {
    const spec = VEHICLE_SPECS[v.vehicleModel];
    const bodyMat = new THREE.MeshStandardMaterial({
      color: v.paintHex,
      roughness: 0.3,
      metalness: 0.38,
    });
    const root = new THREE.Group();
    const geos = this.assets.vehicleGeos[v.vehicleModel];
    for (const [k, geo] of Object.entries(geos)) {
      const mat = k === "body" ? bodyMat : this.assets.materials[k];
      if (!mat) continue;
      const m = new THREE.Mesh(geo, mat);
      m.castShadow = this.config.shadowMapSize > 0;
      m.receiveShadow = true;
      root.add(m);
    }

    const shadowGeo = new THREE.PlaneGeometry(spec.L + 0.7, spec.W + 0.6);
    shadowGeo.rotateX(-Math.PI / 2);
    const sh = new THREE.Mesh(shadowGeo, this.assets.materials.carShadow);
    sh.position.y = Y.shadow - (Y.paver - 0.004);
    root.add(sh);

    const plumbobMat = new THREE.MeshStandardMaterial({
      color: 0x22c55e,
      emissive: 0x16a34a,
      emissiveIntensity: 0.95,
      roughness: 0.25,
    });
    const plumbobMesh = new THREE.Mesh(this.assets.plumbobGeo, plumbobMat);
    plumbobMesh.position.set(0, spec.H + 1.15, 0);
    plumbobMesh.visible = v.isHero;
    root.add(plumbobMesh);

    const tagEl = document.createElement("div");
    tagEl.style.cssText =
      "font:600 10px/1.2 system-ui,sans-serif;padding:2px 6px;border-radius:5px;background:rgba(12,18,24,0.9);color:#f4f7f8;border:1px solid rgba(255,255,255,0.22);white-space:nowrap;";
    const tagObj = new CSS2DObject(tagEl);
    tagObj.position.set(0, spec.H + (v.isHero ? 1.8 : 0.7), 0);
    root.add(tagObj);

    root.userData.pick = { kind: "vehicle", id: v.bookingId };
    this.vehicleRoot.add(root);

    return {
      bookingId: v.bookingId,
      model: v.vehicleModel,
      root,
      bodyMat,
      shadowGeo,
      plumbobMesh,
      plumbobMat,
      guideMesh: null,
      tagEl,
      tagObj,
      state: v,
      anim: null,
      targetPos: new THREE.Vector3(),
      targetHeading: HEAD.E,
    };
  }

  private clearVehicleGuidePath(vis: VehicleVisual): void {
    if (vis.guideMesh) {
      this.guideRoot.remove(vis.guideMesh);
      vis.guideMesh.geometry.dispose();
      vis.guideMesh = null;
    }
  }

  private updateVehicleGuidePath(vis: VehicleVisual): void {
    this.clearVehicleGuidePath(vis);
    if (!vis.anim || vis.anim.targetConnectorId === null) return;
    const pts: THREE.Vector3[] = [];
    for (const raw of vis.anim.points) {
      const p = new THREE.Vector3(raw.x, Y.line + 0.025, raw.z);
      if (pts.length === 0 || pts[pts.length - 1].distanceTo(p) > 0.05) {
        pts.push(p);
      }
    }
    if (pts.length < 2) return;
    const curve = new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.2);
    const geo = new THREE.TubeGeometry(curve, Math.max(16, pts.length * 8), 0.045, 5, false);
    vis.guideMesh = new THREE.Mesh(geo, this.guideMat);
    this.guideRoot.add(vis.guideMesh);
  }

  private disposeVehicleVisual(vis: VehicleVisual): void {
    this.clearVehicleGuidePath(vis);
    this.vehicleRoot.remove(vis.root);
    vis.bodyMat.dispose();
    vis.shadowGeo.dispose();
    if (vis.plumbobMat) vis.plumbobMat.dispose();
    vis.tagEl.remove();
  }

  /**
   * Bug fix #2: Đường đi waypoint tuân thủ giao thông một chiều của sân:
   *  - Làn Tây (x = -9.5) chạy lên Bắc (-z)
   *  - Lối Bắc (z = -17.5) chạy sang Đông (+x)
   *  - Làn Đông (x = +9.5) chạy xuống Nam (+z)
   * Tuyệt đối KHÔNG cắt ngang qua dải phân cách & hàng xe AC.
   */
  private buildWaypointPath(from: THREE.Vector3, to: THREE.Vector3, bay: MappedBay): WaypointAnim {
    const y = Y.paver - 0.004;
    const pts: THREE.Vector3[] = [from.clone()];

    if (bay.row === "innerWest") {
      pts.push(new THREE.Vector3(-9.5, y, from.z));
      pts.push(new THREE.Vector3(-9.5, y, bay.zc));
      pts.push(to.clone());
    } else {
      // Từ làn Tây vòng lên lối Bắc → qua làn Đông → rẽ phải vào ô DC
      if (from.x < 0) {
        pts.push(new THREE.Vector3(-9.5, y, from.z));
        pts.push(new THREE.Vector3(-9.5, y, -17.5));
        pts.push(new THREE.Vector3(9.5, y, -17.5));
      } else {
        pts.push(new THREE.Vector3(9.5, y, from.z));
      }
      pts.push(new THREE.Vector3(9.5, y, bay.zc));
      pts.push(to.clone());
    }

    const headings: number[] = pts.map((pt, i) => {
      if (i === pts.length - 1) return bay.row === "innerWest" ? HEAD.E : HEAD.W;
      const next = pts[i + 1];
      return Math.atan2(-(next.z - pt.z), next.x - pt.x);
    });

    return {
      targetConnectorId: bay.connectorId,
      points: pts,
      headings,
      segmentIndex: 0,
      t: 0,
      speed: 17.5,
      delaySeconds: 0,
    };
  }

  /** Di chuyển mượt cho xe dồn hàng trong làn chờ (chờ 0.65s để xe trước thoát khỏi ô rồi mới tiến lên). */
  private buildQueueShiftPath(from: THREE.Vector3, to: THREE.Vector3, heading: number, delaySeconds: number): WaypointAnim {
    const y = Y.paver - 0.004;
    const laneX = -11.4;
    const pts = [
      from.clone(),
      new THREE.Vector3(laneX, y, from.z),
      new THREE.Vector3(laneX, y, to.z),
      to.clone(),
    ];
    const headings = pts.map((pt, i) => {
      if (i === pts.length - 1) return heading;
      const next = pts[i + 1];
      return Math.atan2(-(next.z - pt.z), next.x - pt.x);
    });
    return {
      targetConnectorId: null,
      points: pts,
      headings,
      segmentIndex: 0,
      t: 0,
      speed: 7.5,
      delaySeconds,
    };
  }

  /** Xe mới đến làn chờ: xuất phát từ cổng ENTRY (x = -9.5, z = 14) lái mượt vào ô chờ. */
  private buildEntryToQueuePath(to: THREE.Vector3, heading: number): WaypointAnim {
    const y = Y.paver - 0.004;
    const pts = [
      new THREE.Vector3(-9.5, y, 14.5),
      new THREE.Vector3(-9.5, y, to.z),
      to.clone(),
    ];
    const headings = pts.map((pt, i) => {
      if (i === pts.length - 1) return heading;
      const next = pts[i + 1];
      return Math.atan2(-(next.z - pt.z), next.x - pt.x);
    });
    return {
      targetConnectorId: null,
      points: pts,
      headings,
      segmentIndex: 0,
      t: 0,
      speed: 16.0,
      delaySeconds: 0,
    };
  }

  /** Xe rời trạm: lái theo chiều một chiều ra cổng EXIT (x = 9.5, z = 16.5) rồi mới xoá. */
  private buildExitPath(from: THREE.Vector3): WaypointAnim {
    const y = Y.paver - 0.004;
    const pts: THREE.Vector3[] = [from.clone()];
    if (from.x < 0) {
      // Từ bên Tây (AC / làn chờ): ra làn Tây → vòng lên lối Bắc → qua làn Đông → ra EXIT
      pts.push(new THREE.Vector3(-9.5, y, from.z));
      pts.push(new THREE.Vector3(-9.5, y, -17.5));
      pts.push(new THREE.Vector3(9.5, y, -17.5));
    } else {
      pts.push(new THREE.Vector3(9.5, y, from.z));
    }
    pts.push(new THREE.Vector3(9.5, y, 16.5));

    const headings = pts.map((pt, i) => {
      if (i === pts.length - 1) return HEAD.S;
      const next = pts[i + 1];
      return Math.atan2(-(next.z - pt.z), next.x - pt.x);
    });
    return {
      targetConnectorId: null,
      points: pts,
      headings,
      segmentIndex: 0,
      t: 0,
      speed: 12.0,
      delaySeconds: 0,
    };
  }

  /** Cập nhật toàn bộ cảnh 3D theo `DemoWorldSnapshot` từ bên ngoài. */
  public applySnapshot(snap: DemoWorldSnapshot): void {
    if (this.disposed) return;
    const bayByConnector = indexSnapshot(snap, this.layout);
    const prevMinute = this.lastSnapshot?.minuteIndex ?? null;
    const isSmoothStep = this.lastSnapshot?.publicView === snap.publicView && prevMinute !== null && snap.minuteIndex > prevMinute && snap.minuteIndex - prevMinute <= 8;
    this.lastSnapshot = snap;

    // Nếu người dùng tua nhảy xa (scrub) thì dọn sạch các xe đang chạy ra cổng EXIT
    if (!isSmoothStep && this.departingVehicles.length > 0) {
      for (const dv of this.departingVehicles) this.disposeVehicleVisual(dv);
      this.departingVehicles.length = 0;
    }

    const visibleQueueIds = snap.queueBookingIds.slice(0, WAITING_SLOTS.length);
    const overflowCount = Math.max(0, snap.queueBookingIds.length - WAITING_SLOTS.length);
    this.queueOverflowObj.visible = this.labelsVisible && overflowCount > 0;
    if (overflowCount > 0) {
      this.queueOverflowEl.textContent = `+${overflowCount} xe khác đang chờ`;
    }

    const activeIds = new Set<string>();

    for (const v of snap.vehicles) {
      const inVisibleQueue = v.connectorId === null && visibleQueueIds.includes(v.bookingId);
      const inBay = v.connectorId !== null;
      if (!inBay && !inVisibleQueue) continue;
      activeIds.add(v.bookingId);

      let vis = this.vehicles.get(v.bookingId);
      const isNew = !vis;
      if (!vis) {
        vis = this.createVehicleVisual(v);
        this.vehicles.set(v.bookingId, vis);
      }

      const prevConnector = vis.state.connectorId;
      vis.state = v;

      let targetPos: THREE.Vector3;
      let targetHeading: number;
      let targetBaySpec: MappedBay | null = null;

      if (v.connectorId) {
        targetBaySpec = this.layout.byConnector.get(v.connectorId) ?? null;
        if (!targetBaySpec) continue;
        const pose = bayParkPose(targetBaySpec, v.vehicleModel);
        targetPos = pose.pos;
        targetHeading = pose.heading;
      } else {
        const qIdx = visibleQueueIds.indexOf(v.bookingId);
        const slot = WAITING_SLOTS[Math.max(0, qIdx)];
        targetPos = new THREE.Vector3(slot.x, Y.paver - 0.004, slot.z);
        targetHeading = slot.heading;
      }

      // Xe mới đến khi đang chạy mượt: LUÔN chạy từ cổng ENTRY vào ô WAIT hoặc thẳng vào cổng sạc theo đường 1 chiều
      if (isNew) {
        if (isSmoothStep) {
          const entryPos = new THREE.Vector3(-9.5, Y.paver - 0.004, 14.5);
          // Đếm số xe đang ở gần cổng ENTRY để giãn nhịp xuất phát, tránh 2 xe đè nhau trên làn Tây
          let entryCrowd = 0;
          for (const other of this.vehicles.values()) {
            if (other !== vis && other.anim && other.root.position.x < -7 && other.root.position.z > 6) {
              entryCrowd += 1;
            }
          }
          if (targetBaySpec === null) {
            vis.anim = this.buildEntryToQueuePath(targetPos, targetHeading);
          } else {
            vis.anim = this.buildWaypointPath(entryPos, targetPos, targetBaySpec);
            vis.anim.speed = 18.5;
          }
          vis.anim.delaySeconds = entryCrowd * 0.55;
          vis.root.position.copy(entryPos);
          vis.root.rotation.y = HEAD.N;
        } else {
          vis.anim = null;
          vis.root.position.copy(targetPos);
          vis.root.rotation.y = targetHeading;
        }
      } else if (!isSmoothStep && snap.minuteIndex !== prevMinute) {
        vis.anim = null;
        vis.root.position.copy(targetPos);
        vis.root.rotation.y = targetHeading;
      } else if (prevConnector === null && targetBaySpec !== null) {
        // Xe đi từ làn chờ vào cổng → chạy ngay theo waypoint một chiều
        vis.anim = this.buildWaypointPath(vis.root.position, targetPos, targetBaySpec);
      } else if (prevConnector === null && targetBaySpec === null && vis.targetPos.distanceTo(targetPos) > 0.25) {
        // Chỉ dồn hàng khi Ô CHỜ ĐÍCH thực sự thay đổi (tránh reset delay liên tục khiến xe đứng kẹt ở cổng ENTRY!)
        const qIdx = Math.max(0, visibleQueueIds.indexOf(v.bookingId));
        vis.anim = this.buildQueueShiftPath(vis.root.position, targetPos, targetHeading, 0.45 + qIdx * 0.2);
      } else if (prevConnector !== v.connectorId) {
        // Quay về làn chờ hoặc nhảy cổng khác → huỷ anim cũ & đặt đúng vị trí mới ngay
        vis.anim = null;
        vis.root.position.copy(targetPos);
        vis.root.rotation.y = targetHeading;
      } else if (vis.anim && vis.anim.targetConnectorId !== v.connectorId) {
        vis.anim = null;
        vis.root.position.copy(targetPos);
        vis.root.rotation.y = targetHeading;
      } else if (!vis.anim && vis.root.position.distanceTo(targetPos) > 0.15) {
        vis.root.position.copy(targetPos);
        vis.root.rotation.y = targetHeading;
      }

      vis.targetPos.copy(targetPos);
      vis.targetHeading = targetHeading;
      this.updateVehicleGuidePath(vis);

      // Bug fix #3: Gộp thông tin cổng + xe thành 1 nhãn duy nhất gọn gàng (không chồng nhãn trụ & nhãn xe)
      const model = v.vehicleModelLabel?.split(" · ")[0] ?? VEHICLE_SPECS[v.vehicleModel]?.name ?? "Xe";
      const soc = v.socNowPct === null ? "" : ` · ${v.socEvidence === "estimated" ? "≈" : ""}${Math.round(v.socNowPct)}%`;
      const status = v.physicalState === "plugged_finished" ? "Đã đầy"
        : v.physicalState === "plugged_throttled" ? "Giảm tải"
        : v.physicalState === "plugged_paused" ? "Tạm dừng"
        : v.physicalState === "plugged_charging" ? "Đang sạc" : "Chờ";
      vis.tagEl.textContent = snap.publicView
        ? (v.connectorId ? `${v.connectorId} · Có xe` : "Xe chờ")
        : `${v.connectorId ?? "Chờ"} · ${model}${soc}${v.connectorId ? ` · ${v.powerKw.toFixed(1)} kW` : ""} · ${status}`;
      vis.tagEl.style.borderColor = snap.publicView ? "rgba(255,255,255,0.25)" : v.atRisk
        ? "#ef4444"
        : v.physicalState === "plugged_finished" ? "#60a5fa"
        : v.physicalState === "plugged_throttled" ? "#f97316"
        : v.physicalState === "plugged_paused" ? "#facc15"
        : v.physicalState === "plugged_charging" ? "#34d399" : "rgba(255,255,255,0.22)";
      vis.tagObj.visible = this.labelsVisible;

      if (vis.plumbobMesh && vis.plumbobMat) {
        vis.plumbobMesh.visible = v.isHero;
        if (v.isHero) {
          const tone = v.atRisk
            ? 0xef4444
            : v.physicalState === "plugged_throttled" || v.physicalState === "plugged_paused" || v.physicalState === "queued"
              ? 0xf59e0b
              : 0x22c55e;
          vis.plumbobMat.color.setHex(tone);
          vis.plumbobMat.emissive.setHex(tone);
        }
      }
    }

    // Chỉ cho xe rời cổng EXIT khi snapshot đưa sự kiện rời bãi.
    const departed = new Set(snap.events.filter((event) => event.type === "vehicle_departed").map((event) => event.bookingId));
    for (const [id, vis] of this.vehicles) {
      if (!activeIds.has(id)) {
        this.vehicles.delete(id);
        if (isSmoothStep && departed.has(id) && this.departingVehicles.length < 6) {
          vis.anim = this.buildExitPath(vis.root.position);
          vis.targetPos.copy(vis.anim.points[vis.anim.points.length - 1]);
          vis.targetHeading = HEAD.S;
          vis.tagEl.textContent = snap.publicView ? "Xe rời bãi" : `${vis.state.displayName} · Rời bãi`;
          vis.tagEl.style.borderColor = "rgba(255,255,255,0.22)";
          vis.tagObj.visible = this.labelsVisible;
          this.departingVehicles.push(vis);
        } else {
          this.disposeVehicleVisual(vis);
        }
      }
    }

    // Công suất và chiếm dụng đều lấy từ snapshot đã kiểm tra.
    for (const [cid, con] of this.connectors) {
      const bayState = bayByConnector.get(cid);
      const status: ConnectorStatus = bayState?.status ?? "idle";
      const powerKw = bayState?.powerKw ?? 0;
      con.status = status;
      con.powerKw = powerKw;
      con.ledMat.emissive.setHex(snap.publicView && status === "paused" ? 0x94a3b8 : LED_COLORS[status]);
      con.ledMat.emissiveIntensity = this.isNight ? 3.5 : 2.1;

      const occupantId = bayState?.occupiedBookingId ?? null;
      const occupant = occupantId ? this.vehicles.get(occupantId) : undefined;
      const isParkedHere = Boolean(occupant && occupant.state.connectorId === cid && !occupant.anim);

      if (isParkedHere && occupant) {
        this.plugCableToCar(con, occupant);
      } else {
        this.holsterCable(con);
      }

      // Gọn nhãn cổng trống (chỉ hiện mã nhỏ mờ tránh đè chữ thành cụm); cổng LỖI hiện nổi bật đỏ
      if (status === "fault") {
        con.tagEl.textContent = `🚨 ${cid} · LỖI TRỤ`;
        con.tagEl.style.borderColor = "#ef4444";
        con.tagEl.style.background = "rgba(127,29,29,0.92)";
        con.tagEl.style.color = "#fee2e2";
        con.tagEl.style.opacity = "1";
        con.tagEl.style.fontSize = "10.5px";
      } else {
        con.tagEl.textContent = cid;
        con.tagEl.style.borderColor = "rgba(57,217,138,0.4)";
        con.tagEl.style.background = "rgba(15,23,29,0.72)";
        con.tagEl.style.color = "#cbd5e1";
        con.tagEl.style.opacity = "0.62";
        con.tagEl.style.fontSize = "9.5px";
      }
      con.tagObj.visible = this.labelsVisible && (!occupant || status === "fault");
    }
  }

  public tick(dtSeconds: number, elapsedSeconds: number): void {
    if (this.disposed) return;
    const dt = Math.min(dtSeconds, 0.1);

    for (const vis of this.vehicles.values()) {
      if (vis.plumbobMesh && vis.plumbobMesh.visible) {
        vis.plumbobMesh.rotation.y = elapsedSeconds * 1.8;
        const spec = VEHICLE_SPECS[vis.model];
        vis.plumbobMesh.position.y = spec.H + 1.15 + Math.sin(elapsedSeconds * 3.0) * 0.12;
      }

      if (vis.anim) {
        const a = vis.anim;
        if (a.delaySeconds > 0) {
          a.delaySeconds = Math.max(0, a.delaySeconds - dt);
          continue;
        }
        const p0 = a.points[a.segmentIndex];
        const p1 = a.points[a.segmentIndex + 1];
        const segDir = new THREE.Vector3().subVectors(p1, p0);
        const segLen = Math.max(0.01, segDir.length());
        segDir.divideScalar(segLen);

        // Chống đè nhau trên đường: nếu có xe đang di chuyển ngay phía trước trong khoảng < 5.6m cùng hướng → nhường đường
        let blockedAhead = false;
        for (const other of this.vehicles.values()) {
          if (other === vis || !other.anim) continue;
          const dx = other.root.position.x - vis.root.position.x;
          const dz = other.root.position.z - vis.root.position.z;
          const distSq = dx * dx + dz * dz;
          if (distSq > 0.01 && distSq < 5.6 * 5.6) {
            const ahead = dx * segDir.x + dz * segDir.z;
            if (ahead > 0.8) {
              blockedAhead = true;
              break;
            }
          }
        }
        if (blockedAhead) continue;

        a.t += (a.speed * dt) / segLen;
        if (a.t >= 1) {
          vis.root.position.copy(p1);
          vis.root.rotation.y = a.headings[a.segmentIndex + 1];
          a.segmentIndex += 1;
          a.t = 0;
          if (a.segmentIndex >= a.points.length - 1) {
            vis.root.position.copy(vis.targetPos);
            vis.root.rotation.y = vis.targetHeading;
            vis.anim = null;
            this.clearVehicleGuidePath(vis);
            if (vis.state.connectorId) {
              const con = this.connectors.get(vis.state.connectorId);
              if (con) this.plugCableToCar(con, vis);
            }
          }
        } else {
          vis.root.position.lerpVectors(p0, p1, a.t);
          vis.root.rotation.y = lerpAngle(vis.root.rotation.y, a.headings[a.segmentIndex], Math.min(1, dt * 10));
        }
      }
    }

    // Hiệu ứng xung điện chạy dọc dây sạc (tốc độ tỷ lệ theo powerKw / maxPowerKw; vàng khi giảm tải)
    for (const con of this.connectors.values()) {
      const active = Boolean(con.cableCurve && con.powerKw > 0.05);
      if (!active || !con.cableCurve) {
        for (const pm of con.pulseMeshes) pm.visible = false;
        continue;
      }
      const ratio = Math.min(1, Math.max(0.08, con.powerKw / Math.max(1, con.maxPowerKw)));
      const speed = 0.35 + ratio * 1.45;
      con.pulsePhase = (con.pulsePhase + dt * speed) % 1;
      const mat = con.status === "throttled" ? this.pulseMatThrottled : this.pulseMatNormal;
      const scale = 0.75 + ratio * 0.55;
      for (let i = 0; i < con.pulseMeshes.length; i++) {
        const pm = con.pulseMeshes[i];
        const t = (con.pulsePhase + i / con.pulseMeshes.length) % 1;
        pm.material = mat;
        pm.scale.setScalar(scale);
        con.cableCurve.getPointAt(t, pm.position);
        pm.visible = true;
      }
    }

    // Cập nhật các xe đang lái ra cổng EXIT rồi tự huỷ khi ra khỏi bãi
    for (let i = this.departingVehicles.length - 1; i >= 0; i--) {
      const vis = this.departingVehicles[i];
      const a = vis.anim;
      if (!a) {
        this.disposeVehicleVisual(vis);
        this.departingVehicles.splice(i, 1);
        continue;
      }
      const p0 = a.points[a.segmentIndex];
      const p1 = a.points[a.segmentIndex + 1];
      const segLen = Math.max(0.01, p0.distanceTo(p1));
      a.t += (a.speed * dt) / segLen;
      if (a.t >= 1) {
        vis.root.position.copy(p1);
        vis.root.rotation.y = a.headings[a.segmentIndex + 1];
        a.segmentIndex += 1;
        a.t = 0;
        if (a.segmentIndex >= a.points.length - 1) {
          this.disposeVehicleVisual(vis);
          this.departingVehicles.splice(i, 1);
        }
      } else {
        vis.root.position.lerpVectors(p0, p1, a.t);
        vis.root.rotation.y = lerpAngle(vis.root.rotation.y, a.headings[a.segmentIndex], Math.min(1, dt * 10));
      }
    }
  }

  public setNight(night: boolean): void {
    this.isNight = night;
    this.applyAtmosphere();
  }

  public setLabelsVisible(visible: boolean): void {
    this.labelsVisible = visible;
    for (const vis of this.vehicles.values()) vis.tagObj.visible = visible;
    for (const [cid, con] of this.connectors) {
      const bay = this.lastSnapshot?.bays.find((b) => b.connectorId === cid);
      const hasCar = Boolean(bay?.occupiedBookingId && this.vehicles.has(bay.occupiedBookingId));
      con.tagObj.visible = visible && (!hasCar || bay?.status === "fault");
    }
    this.queueOverflowObj.visible = visible && (this.lastSnapshot?.queueBookingIds.length ?? 0) > WAITING_SLOTS.length;
  }

  /** Lấy thông tin Inspect mới nhất theo `kind` + `id` (để thẻ Inspect tự cập nhật sống mỗi phút). */
  public getInspectInfo(kind: "vehicle" | "charger", id: string): PickedObjectInfo | null {
    if (this.disposed) return null;
    if (kind === "vehicle") {
      const vis = this.vehicles.get(id);
      if (!vis) return null;
      const v = vis.state;
      if (this.lastSnapshot?.publicView) return {
        kind: "vehicle", id: v.bookingId, title: "Xe minh họa", subtitle: "Quan sát chỉ đọc",
        details: [v.connectorId ?? "Đang chờ"],
      };
      return {
        kind: "vehicle",
        id: v.bookingId,
        title: v.displayName,
        subtitle: `${v.vehicleModelLabel ?? VEHICLE_SPECS[v.vehicleModel].name} · ${this.lastSnapshot?.policyId ?? ""}`,
        details: [
          `Trạng thái: ${v.physicalState}`,
          v.socNowPct === null ? "Pin: chưa có dữ liệu" :
            `Pin: ${v.socEvidence === "estimated" ? "ước tính " : ""}${Math.round(v.socNowPct)}% → ${v.socTargetPct}%`,
          `Công suất: ${v.powerKw} kW`,
          `Cổng: ${v.connectorId ?? "Đang xếp hàng"}`,
        ],
      };
    }

    const chargerBays = (this.lastSnapshot?.bays ?? []).filter((b) => b.cabinetId === id);
    if (chargerBays.length === 0) return null;
    return {
      kind: "charger",
      id,
      title: `Trụ sạc ${id}`,
      subtitle: this.lastSnapshot?.policyId ?? "",
      details: chargerBays.map(
        (b) => this.lastSnapshot?.publicView
          ? `${b.connectorId}: ${b.status === "fault" ? "Lỗi" : b.occupiedBookingId ? "Có xe" : b.status === "idle" ? "Trống" : "Đang bận"}`
          : `${b.connectorId}: ${STATUS_VI[b.status]} (${b.powerKw.toFixed(1)}/${b.maxPowerKw} kW) · Xe: ${b.occupiedBookingId ?? "Trống"}`,
      ),
    };
  }

  public pickAtNdc(ndcX: number, ndcY: number): PickedObjectInfo | null {
    if (this.disposed) return null;
    this.raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), this.camera);
    const targets: THREE.Object3D[] = [...this.vehicleRoot.children, ...this.chargerRoot.children];
    const hit = this.raycaster.intersectObjects(targets, true)[0];
    if (!hit) return null;
    let obj: THREE.Object3D | null = hit.object;
    while (obj && !obj.userData.pick) obj = obj.parent;
    if (!obj?.userData.pick) return null;

    const pick = obj.userData.pick as { kind: "vehicle" | "charger"; id: string };
    return this.getInspectInfo(pick.kind, pick.id);
  }

  public reset(): void {
    for (const vis of this.vehicles.values()) {
      this.disposeVehicleVisual(vis);
    }
    this.vehicles.clear();
    for (const dv of this.departingVehicles) {
      this.disposeVehicleVisual(dv);
    }
    this.departingVehicles.length = 0;
    for (const con of this.connectors.values()) {
      con.lastCableKey = "";
      con.status = "idle";
      con.powerKw = 0;
      this.holsterCable(con);
      con.ledMat.emissive.setHex(LED_COLORS.idle);
      con.tagEl.textContent = `${con.connectorId} · Trống`;
      con.tagObj.visible = this.labelsVisible;
    }
    this.queueOverflowObj.visible = false;
    this.lastSnapshot = null;
  }

  public dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.reset();
    for (const con of this.connectors.values()) {
      this.clearConnectorCable(con);
      con.ledMat.dispose();
      con.tagEl.remove();
    }
    this.connectors.clear();
    this.scene.traverse((object) => {
      if (object instanceof THREE.InstancedMesh) object.dispose();
    });
    for (const g of this.ownedGeos) g.dispose();
    for (const m of this.ownedMats) m.dispose();
    for (const texture of this.ownedTextures) texture.dispose();
    this.sun.shadow.dispose();
    this.sky.geometry.dispose();
    this.sky.material.dispose();
    this.queueOverflowEl.remove();
    releaseSharedAssets();
  }
}
