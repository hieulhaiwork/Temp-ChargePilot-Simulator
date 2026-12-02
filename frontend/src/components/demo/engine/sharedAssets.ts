/**
 * Cache dùng chung (ref-counted) cho toàn bộ kiến trúc & mô hình của ChargePilot 3D Engine.
 *
 * Giữ ĐẦY ĐỦ mọi chi tiết tạo nên không gian từ prototype `index.html`:
 *  - 5 toà chung cư (ban công kính, cầu thang thép zic-zac, pin mặt trời mái, cửa sổ sáng đêm)
 *  - Phòng điện, trạm biến áp có hàng rào, tủ phân phối LV, biển cảnh báo & rãnh cáp
 *  - Đèn đường, biển phân khu AC/DC (S9: AC-01–03, DC-01–03), ENTRY/EXIT, Totem ChargePilot
 *  - Mũi tên một chiều, vạch STOP, vạch sang đường, ghế đá, cây & bụi cỏ instanced
 *  - Mô hình xe VF3 / VF8 / VF9 (vòm bánh, lốp lathe, đèn, kính)
 *
 * Tất cả hình học tĩnh được gộp (mergeGeometries) theo nhóm vật liệu để số draw call cực thấp,
 * còn 3 mức đồ hoạ (Thấp / Trung bình / Cao) chỉ điều chỉnh chất lượng dựng hình (shadow,
 * pixelRatio, Sky/PMREM, đèn ban đêm) mà KHÔNG cắt bỏ không gian.
 */

import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries, mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import type { LiveConnectorId, SceneBayId, VehicleModelCode } from "@/lib/demo/contract";

export const Y = {
  asphalt: 0.02,
  paver: 0.028,
  line: 0.036,
  decal: 0.042,
  shadow: 0.046,
  kerb: 0.15,
} as const;

export const HEAD = {
  N: Math.PI / 2,
  S: -Math.PI / 2,
  E: 0,
  W: Math.PI,
} as const;

export const LAYOUT = {
  site: { x0: -19, x1: 19, z0: -21, z1: 13 },
  spine: { x0: -0.9, x1: 0.9, z0: -11, z1: 7 },
  innerWest: { x0: -6, x1: -0.9 },
  innerEast: { x0: 0.9, x1: 6 },
  laneWest: { x0: -13, x1: -6 },
  laneEast: { x0: 6, x1: 13 },
  outerWest: { x0: -18.5, x1: -13, z0: -12, z1: 10 },
  outerEast: { x0: 13, x1: 18.5, z0: -12, z1: 10 },
} as const;

export interface BaySpec {
  connectorId: LiveConnectorId;
  sceneBayId: SceneBayId;
  kind: "ac" | "dc";
  row: "innerWest" | "innerEast";
  z0: number;
  z1: number;
  zc: number;
  xc: number;
  chargerId: string;
}

export interface ChargerSpec {
  id: string;
  kind: "ac" | "dc";
  pos: THREE.Vector3;
  rotY: number;
  connectors: LiveConnectorId[];
}

export interface WaitingSlotSpec {
  id: string;
  x: number;
  z: number;
  heading: number;
}

/** Đầy đủ 9 đầu nối hoạt động của cấu hình mở rộng S9 (3 AC + 6 DC, khớp hệt index.html). */
export const ADR010_BAYS: readonly BaySpec[] = [
  { connectorId: "AC-01-1", sceneBayId: "AC-01", kind: "ac", row: "innerWest", z0: -11, z1: -8.2, zc: -9.6, xc: -3.45, chargerId: "AC-01" },
  { connectorId: "AC-02-1", sceneBayId: "AC-02", kind: "ac", row: "innerWest", z0: -8.2, z1: -5.4, zc: -6.8, xc: -3.45, chargerId: "AC-02" },
  { connectorId: "AC-03-1", sceneBayId: "AC-03", kind: "ac", row: "innerWest", z0: -5.4, z1: -2.6, zc: -4.0, xc: -3.45, chargerId: "AC-03" },
  { connectorId: "DC-01-1", sceneBayId: "DC-01-A", kind: "dc", row: "innerEast", z0: -11, z1: -8, zc: -9.5, xc: 3.45, chargerId: "DC-01" },
  { connectorId: "DC-01-2", sceneBayId: "DC-01-B", kind: "dc", row: "innerEast", z0: -8, z1: -5, zc: -6.5, xc: 3.45, chargerId: "DC-01" },
  { connectorId: "DC-02-1", sceneBayId: "DC-02-A", kind: "dc", row: "innerEast", z0: -5, z1: -2, zc: -3.5, xc: 3.45, chargerId: "DC-02" },
  { connectorId: "DC-02-2", sceneBayId: "DC-02-B", kind: "dc", row: "innerEast", z0: -2, z1: 1, zc: -0.5, xc: 3.45, chargerId: "DC-02" },
  { connectorId: "DC-03-1", sceneBayId: "DC-03-A", kind: "dc", row: "innerEast", z0: 1, z1: 4, zc: 2.5, xc: 3.45, chargerId: "DC-03" },
  { connectorId: "DC-03-2", sceneBayId: "DC-03-B", kind: "dc", row: "innerEast", z0: 4, z1: 7, zc: 5.5, xc: 3.45, chargerId: "DC-03" },
];

export const ADR010_CHARGERS: readonly ChargerSpec[] = [
  { id: "AC-01", kind: "ac", pos: new THREE.Vector3(-0.42, Y.kerb, -9.6), rotY: -Math.PI / 2, connectors: ["AC-01-1"] },
  { id: "AC-02", kind: "ac", pos: new THREE.Vector3(-0.42, Y.kerb, -6.8), rotY: -Math.PI / 2, connectors: ["AC-02-1"] },
  { id: "AC-03", kind: "ac", pos: new THREE.Vector3(-0.42, Y.kerb, -4.0), rotY: -Math.PI / 2, connectors: ["AC-03-1"] },
  { id: "DC-01", kind: "dc", pos: new THREE.Vector3(0.36, Y.kerb, -8.0), rotY: Math.PI / 2, connectors: ["DC-01-1", "DC-01-2"] },
  { id: "DC-02", kind: "dc", pos: new THREE.Vector3(0.36, Y.kerb, -2.0), rotY: Math.PI / 2, connectors: ["DC-02-1", "DC-02-2"] },
  { id: "DC-03", kind: "dc", pos: new THREE.Vector3(0.36, Y.kerb, 4.0), rotY: Math.PI / 2, connectors: ["DC-03-1", "DC-03-2"] },
];

/** Xe đỗ thường tĩnh ở các ô viền cam (bối cảnh cư dân như index.html, không sạc). */
export const AMBIENT_PARKED_CARS: readonly { model: VehicleModelCode; color: number; x: number; z: number; heading: number }[] = [
  { model: "VF8_NEW_2026", color: 0x4a5057, x: -3.55, z: -1.0, heading: HEAD.E },
  { model: "VF3", color: 0xd65a3c, x: -3.15, z: 5.4, heading: HEAD.W },
  { model: "VF8_NEW_2026", color: 0x8cc63f, x: -15.65, z: -10.6, heading: HEAD.W },
  { model: "VF9_123", color: 0x15171a, x: -15.5, z: -7.85, heading: HEAD.W },
  { model: "VF3", color: 0xeceeee, x: -15.9, z: -2.4, heading: HEAD.E },
  { model: "VF8_NEW_2026", color: 0x6f5844, x: 15.65, z: -10.2, heading: HEAD.E },
  { model: "VF9_123", color: 0x15171a, x: 15.5, z: -1.9, heading: HEAD.E },
  { model: "VF8_NEW_2026", color: 0xeceeee, x: 15.65, z: 0.85, heading: HEAD.E },
];

/** 4 vị trí xe chờ vật lý ở làn phía tây; nếu > 4 xe hiển thị badge `+N xe khác đang chờ`. */
export const WAITING_SLOTS: readonly WaitingSlotSpec[] = [
  { id: "WAIT-1", x: -15.6, z: 3.125, heading: HEAD.E },
  { id: "WAIT-2", x: -15.6, z: 5.875, heading: HEAD.E },
  { id: "WAIT-3", x: -15.6, z: 8.625, heading: HEAD.E },
];

export interface VehicleDimensions {
  code: VehicleModelCode;
  name: string;
  L: number;
  W: number;
  H: number;
  wr: number;
  gc: number;
  xRw: number;
  xF: number;
  noseY: number;
  beltY: number;
  xA: number;
  xW: number;
  xR: number;
  xC: number;
  tumble: number;
  splits: number[];
  rails: boolean;
  pano: boolean;
  rim: "rim" | "rimDark";
}

export const VEHICLE_SPECS: Record<VehicleModelCode, VehicleDimensions> = {
  VF3: {
    code: "VF3",
    name: "VF3 — Xe đô thị nhỏ gọn",
    L: 3.19,
    W: 1.68,
    H: 1.62,
    wr: 0.3,
    gc: 0.17,
    xRw: 0.56,
    xF: 2.635,
    noseY: 0.86,
    beltY: 0.95,
    xA: 2.45,
    xW: 2.0,
    xR: 0.2,
    xC: 0.08,
    tumble: 0.12,
    splits: [0.36],
    rails: false,
    pano: false,
    rim: "rimDark",
  },
  VF8_NEW_2026: {
    code: "VF8_NEW_2026",
    name: "VF8 — SUV điện cỡ trung",
    L: 4.75,
    W: 1.93,
    H: 1.67,
    wr: 0.37,
    gc: 0.19,
    xRw: 0.86,
    xF: 3.81,
    noseY: 0.86,
    beltY: 0.99,
    xA: 3.5,
    xW: 2.55,
    xR: 0.6,
    xC: 0.2,
    tumble: 0.15,
    splits: [0.2, 0.55],
    rails: true,
    pano: true,
    rim: "rim",
  },
  VF9_123: {
    code: "VF9_123",
    name: "VF9 — SUV điện cỡ lớn",
    L: 5.12,
    W: 2.0,
    H: 1.72,
    wr: 0.39,
    gc: 0.2,
    xRw: 0.97,
    xF: 4.12,
    noseY: 0.9,
    beltY: 1.03,
    xA: 3.82,
    xW: 2.85,
    xR: 0.36,
    xC: 0.12,
    tumble: 0.15,
    splits: [0.22, 0.56],
    rails: true,
    pano: true,
    rim: "rim",
  },
};

export interface SignPlacement {
  texKey: string;
  w: number;
  h: number;
  x: number;
  y: number;
  z: number;
  ry: number;
}

export interface StreetlightSpotSpec {
  x: number;
  y: number;
  z: number;
  tx: number;
  tz: number;
}

export interface BuildingEntry {
  geos: Record<string, THREE.BufferGeometry>;
  pos: [number, number, number];
  ry: number;
  nightWindowMatrices: THREE.Matrix4[];
}

const TAU = Math.PI * 2;

function mulberry32(seed: number) {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function rbox(w: number, h: number, d: number, r = 0.03, seg = 2) {
  const rad = Math.max(0.0008, Math.min(r, Math.min(w, h, d) / 2 - 0.0008));
  return new RoundedBoxGeometry(w, h, d, seg, rad);
}

const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d);
const cyl = (rt: number, rb: number, h: number, s = 14) => new THREE.CylinderGeometry(rt, rb, h, s);

function T(
  g: THREE.BufferGeometry,
  x = 0,
  y = 0,
  z = 0,
  rx = 0,
  ry = 0,
  rz = 0,
): THREE.BufferGeometry {
  if (rx) g.rotateX(rx);
  if (ry) g.rotateY(ry);
  if (rz) g.rotateZ(rz);
  g.translate(x, y, z);
  return g;
}

class Bucket {
  private map = new Map<string, THREE.BufferGeometry[]>();

  add(key: string, geom: THREE.BufferGeometry, planar?: number) {
    const g = geom.index ? geom.toNonIndexed() : geom;
    for (const n of Object.keys(g.attributes)) {
      if (!["position", "normal", "uv"].includes(n)) g.deleteAttribute(n);
    }
    if (!g.attributes.normal) g.computeVertexNormals();
    const p = g.attributes.position;
    if (planar) {
      const uv = new Float32Array(p.count * 2);
      for (let i = 0; i < p.count; i++) {
        uv[2 * i] = p.getX(i) / planar;
        uv[2 * i + 1] = p.getZ(i) / planar;
      }
      g.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
    } else if (!g.attributes.uv) {
      g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(p.count * 2), 2));
    }
    g.clearGroups();
    const list = this.map.get(key) ?? [];
    list.push(g);
    this.map.set(key, list);
    return g;
  }

  geometries(offset?: [number, number, number]): Record<string, THREE.BufferGeometry> {
    const out: Record<string, THREE.BufferGeometry> = {};
    for (const [k, list] of this.map) {
      const merged = mergeGeometries(list, false);
      list.forEach((g) => g.dispose());
      if (!merged) continue;
      if (offset) merged.translate(offset[0], offset[1], offset[2]);
      merged.computeBoundingSphere();
      out[k] = merged;
    }
    return out;
  }
}

function pixelCanvas(size: number, fn: (x: number, y: number, o: [number, number, number]) => void) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d")!;
  const img = ctx.createImageData(size, size);
  const d = img.data;
  const o: [number, number, number] = [0, 0, 0];
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      fn(x, y, o);
      const i = (y * size + x) * 4;
      d[i] = o[0];
      d[i + 1] = o[1];
      d[i + 2] = o[2];
      d[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return c;
}

export function canvasTexture(
  w: number,
  h: number,
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void,
  srgb = true,
) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  draw(ctx, w, h);
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function boltPath(ctx: CanvasRenderingContext2D, cx: number, cy: number, s: number) {
  ctx.beginPath();
  ctx.moveTo(cx + 0.12 * s, cy - 0.5 * s);
  ctx.lineTo(cx - 0.28 * s, cy + 0.08 * s);
  ctx.lineTo(cx - 0.02 * s, cy + 0.08 * s);
  ctx.lineTo(cx - 0.12 * s, cy + 0.5 * s);
  ctx.lineTo(cx + 0.28 * s, cy - 0.08 * s);
  ctx.lineTo(cx + 0.02 * s, cy - 0.08 * s);
  ctx.closePath();
}

function buildVehicleTemplate(s: VehicleDimensions): Record<string, THREE.BufferGeometry> {
  const B = new Bucket();
  const { L, W, H, wr, gc, xRw, xF, noseY, beltY, xA, xW, xR, xC, tumble } = s;
  const ar = wr + 0.06;

  const p = new THREE.Shape();
  p.moveTo(0.16, gc);
  p.lineTo(xRw - ar, gc);
  p.absarc(xRw, wr, ar, Math.PI, 0, true);
  p.lineTo(xRw + ar, gc);
  p.lineTo(xF - ar, gc);
  p.absarc(xF, wr, ar, Math.PI, 0, true);
  p.lineTo(xF + ar, gc);
  p.lineTo(L - 0.16, gc);
  p.quadraticCurveTo(L, gc, L, gc + 0.16);
  p.lineTo(L, noseY - 0.14);
  p.quadraticCurveTo(L, noseY, L - 0.2, noseY + 0.01);
  p.quadraticCurveTo((L - 0.2 + xA) / 2, beltY + 0.01, xA, beltY);
  p.lineTo(xC + 0.1, beltY);
  p.quadraticCurveTo(0, beltY, 0, beltY - 0.14);
  p.lineTo(0, gc + 0.16);
  p.quadraticCurveTo(0, gc, 0.16, gc);
  const lower = new THREE.ExtrudeGeometry(p, {
    depth: W - 0.16,
    bevelEnabled: true,
    bevelThickness: 0.08,
    bevelSize: 0.04,
    bevelSegments: 2,
    curveSegments: 14,
  });
  lower.translate(0, 0, -(W - 0.16) / 2);
  B.add("body", lower);

  const b = beltY - 0.04;
  const Ht = H - 0.04;
  const Wc = W - 2 * tumble;
  const r0 = new THREE.Vector2(xC + 0.04, b);
  const r1 = new THREE.Vector2(xR, Ht);
  const f1 = new THREE.Vector2(xW, Ht);
  const f0 = new THREE.Vector2(xA, b);
  const c = new THREE.Shape();
  c.moveTo(r0.x, r0.y);
  const pr = r0.clone().lerp(r1, 0.8);
  c.lineTo(pr.x, pr.y);
  c.quadraticCurveTo(r1.x, r1.y, r1.x + 0.25, Ht);
  c.lineTo(f1.x - 0.3, Ht);
  const pf = f1.clone().lerp(f0, 0.2);
  c.quadraticCurveTo(f1.x, f1.y, pf.x, pf.y);
  c.lineTo(f0.x, f0.y);
  c.lineTo(r0.x, r0.y);
  const cab = new THREE.ExtrudeGeometry(c, {
    depth: Wc - 0.12,
    bevelEnabled: true,
    bevelThickness: 0.06,
    bevelSize: 0.035,
    bevelSegments: 2,
    curveSegments: 10,
  });
  cab.translate(0, 0, -(Wc - 0.12) / 2);
  B.add("body", cab);

  const slopeGlass = (pa: THREE.Vector2, pb: THREE.Vector2, width: number, out: THREE.Vector2) => {
    const v = pb.clone().sub(pa);
    const g = box(v.length(), 0.012, width);
    g.rotateZ(Math.atan2(v.y, v.x));
    const m = pa.clone().add(pb).multiplyScalar(0.5).add(out.clone().multiplyScalar(0.042));
    g.translate(m.x, m.y, 0);
    B.add("carGlass", g);
  };
  {
    const v = f1.clone().sub(f0);
    const n = new THREE.Vector2(v.y, -v.x).normalize();
    slopeGlass(f0.clone().lerp(f1, 0.05), f0.clone().lerp(f1, 0.78), Wc - 0.16, n);
  }
  {
    const v = r1.clone().sub(r0);
    const n = new THREE.Vector2(-v.y, v.x).normalize();
    slopeGlass(r0.clone().lerp(r1, 0.12), r0.clone().lerp(r1, 0.76), Wc - 0.22, n);
  }
  if (s.pano) {
    B.add("carGlass", T(box(xW - xR - 0.6, 0.01, Wc - 0.42), (xW + xR) / 2 + 0.05, H + 0.002, 0));
  }

  const y1 = b + 0.08;
  const y2 = Ht - 0.11;
  const xr = (y: number) => r0.x + ((r1.x - r0.x) * (y - b)) / (Ht - b);
  const xf = (y: number) => f0.x + ((f1.x - f0.x) * (y - b)) / (Ht - b);
  const RB = xr(y1) + 0.1;
  const RT = xr(y2) + 0.13;
  const FB = xf(y1) - 0.08;
  const FT = xf(y2) - 0.12;
  const cuts = s.splits.map((t) => RT + (FT - RT) * t);
  const edges: (number | null)[] = [null, ...cuts, null];
  for (let i = 0; i < edges.length - 1; i++) {
    const a = edges[i];
    const e = edges[i + 1];
    const sh = new THREE.Shape();
    const ax0 = a === null ? RB : a + 0.055;
    const ax1 = a === null ? RT : a + 0.055;
    const ex0 = e === null ? FB : e - 0.055;
    const ex1 = e === null ? FT : e - 0.055;
    sh.moveTo(ax0, y1);
    sh.lineTo(ax1, y2);
    sh.lineTo(ex1, y2);
    sh.lineTo(ex0, y1);
    sh.closePath();
    const g = new THREE.ExtrudeGeometry(sh, { depth: Wc + 0.014, bevelEnabled: false });
    g.translate(0, 0, -(Wc + 0.014) / 2);
    B.add("carGlass", g);
  }

  for (const side of [1, -1]) {
    if (s.rails) {
      for (const xc of cuts) B.add("trim", T(box(0.11, y2 - y1 + 0.06, 0.006), xc, (y1 + y2) / 2, side * (Wc / 2 + 0.004)));
    }
    B.add("trim", T(box(0.06, 0.035, 0.12), xf(y1) - 0.04, b + 0.1, side * (Wc / 2 + 0.05)));
    B.add("body", T(rbox(0.11, 0.1, 0.2, 0.035, 2), xf(y1) - 0.06, b + 0.13, side * (Wc / 2 + 0.15)));
    for (const wx of [xRw, xF]) {
      B.add("trim", T(new THREE.TorusGeometry(ar + 0.012, 0.042, 6, 16, Math.PI), wx, wr, side * (W / 2 - 0.025)));
    }
    B.add(
      "trim",
      T(rbox(xF - xRw - 2 * ar - 0.06, 0.13, 0.06, 0.025), (xF + xRw) / 2, gc + 0.065, side * (W / 2 - 0.01)),
    );
    if (s.rails) {
      B.add("chrome", T(rbox(xW - xR - 0.2, 0.04, 0.05, 0.018), (xW + xR) / 2, H + 0.015, side * (Wc / 2 - 0.12)));
    }
  }

  for (const side of [1, -1]) {
    B.add("lampF", T(box(0.025, 0.03, W * 0.42), L + 0.045, noseY - 0.13, side * W * 0.215, side * -0.07));
    B.add("lampF", T(rbox(0.04, 0.085, 0.3, 0.02), L + 0.035, noseY - 0.3, side * (W / 2 - 0.27)));
    B.add("lampR", T(box(0.022, 0.05, W * 0.43), -0.045, beltY - 0.17, side * W * 0.215));
  }
  B.add("chrome", T(box(0.02, 0.07, 0.15), L + 0.055, noseY - 0.17, 0));
  B.add("trim", T(rbox(0.2, 0.24, W - 0.12, 0.06), L - 0.04, gc + 0.13, 0));
  B.add("trim", T(rbox(0.2, 0.24, W - 0.12, 0.06), 0.04, gc + 0.13, 0));

  const pts = [
    [0.64, -0.11],
    [0.9, -0.117],
    [0.985, -0.095],
    [1, -0.045],
    [1, 0.045],
    [0.985, 0.095],
    [0.9, 0.117],
    [0.64, 0.11],
  ].map(([r, y]) => new THREE.Vector2(r * wr, y));
  for (const wx of [xRw, xF]) {
    for (const side of [1, -1]) {
      const zc = side * (W / 2 - 0.135);
      B.add("tire", T(new THREE.LatheGeometry(pts, 20), wx, wr, zc, Math.PI / 2));
      B.add("rimDark", T(cyl(0.64 * wr, 0.64 * wr, 0.17, 16), wx, wr, zc, Math.PI / 2));
      B.add(s.rim, T(cyl(0.22 * wr, 0.22 * wr, 0.05, 12), wx, wr, zc + side * 0.095, Math.PI / 2));
      B.add(s.rim, T(new THREE.TorusGeometry(0.58 * wr, 0.022, 6, 18), wx, wr, zc + side * 0.093));
    }
  }
  return B.geometries([-L / 2, 0, 0]);
}

function buildApartmentData(
  opts: { w: number; d: number; floors: number; seed: number; accent: "wood" | "facadeGrey"; stairs?: number },
  pos: [number, number, number],
  ry = 0,
): BuildingEntry {
  const { w, d, floors, seed, accent, stairs = 0 } = opts;
  const rnd = mulberry32(seed);
  const B = new Bucket();
  const GF = 4.2;
  const FH = 3.1;
  const UH = floors * FH;
  const TH = GF + UH;
  const nb = Math.max(3, Math.round(w / 3.6));
  const bw = w / nb;

  B.add("paverWarm", T(box(w + 3, 0.15, d + 3), 0, 0.075, 0), 2);
  B.add("bglass", T(box(w - 1.4, GF - 0.2, d - 1.4), 0, 0.15 + (GF - 0.2) / 2, 0));
  for (let i = 0; i <= nb; i++) {
    const cx = -w / 2 + 0.25 + (i * (w - 0.5)) / nb;
    for (const sz of [1, -1]) B.add("facade", T(box(0.5, GF, 0.5), cx, GF / 2, sz * (d / 2 - 0.25)));
  }
  B.add("bglass", T(box(w - 0.8, UH, d - 0.8), 0, GF + UH / 2, 0));
  for (const sx of [1, -1]) B.add("facade", T(box(0.7, UH + 0.2, d + 0.02), sx * (w / 2 - 0.35), GF + UH / 2 + 0.1, 0));
  for (let k = 0; k <= floors; k++) B.add("facade", T(box(w + 0.1, 0.34, d + 0.1), 0, GF + k * FH, 0));
  for (let i = 1; i < nb; i++) {
    const cx = -w / 2 + i * bw;
    for (const sz of [1, -1]) B.add("facade", T(box(0.3, UH, 0.6), cx, GF + UH / 2, sz * (d / 2 - 0.2)));
  }

  const stairBays = new Set<number>();
  if (stairs) {
    for (let s = 0; s < stairs; s++) stairBays.add(Math.round(((s + 0.5) * nb) / stairs - 0.5));
  }

  const nightWindowMatrices: THREE.Matrix4[] = [];
  const q = new THREE.Quaternion();
  for (let k = 0; k < floors; k++) {
    const y = GF + k * FH;
    for (let i = 0; i < nb; i++) {
      const cx = -w / 2 + (i + 0.5) * bw;
      const balcony = !stairBays.has(i) && ((i + k) % 2 === 0) !== (rnd() < 0.15);
      if (balcony) {
        B.add("facade", T(box(bw - 0.4, 0.22, 1.5), cx, y + 0.06, d / 2 + 0.75));
        B.add("railGlass", T(box(bw - 0.5, 1.0, 0.03), cx, y + 0.72, d / 2 + 1.46));
        B.add("steel", T(box(bw - 0.42, 0.05, 0.07), cx, y + 1.24, d / 2 + 1.46));
      } else {
        B.add(accent, T(box(bw - 0.4, 0.85, 0.12), cx, y + 0.6, d / 2 - 0.35));
      }
      B.add("darkPanel", T(box(0.06, FH - 0.5, 0.06), cx, y + FH / 2 + 0.1, d / 2 - 0.38));
      if (rnd() < 0.5) B.add(accent, T(box(bw - 0.4, 0.85, 0.12), cx, y + 0.6, -(d / 2 - 0.35)));
      if (rnd() < 0.36) {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), 0);
        nightWindowMatrices.push(
          new THREE.Matrix4().compose(
            new THREE.Vector3(cx, y + 1.7, d / 2 - 0.384),
            q,
            new THREE.Vector3(bw - 0.55, 1.9, 1),
          ),
        );
      }
      if (rnd() < 0.3) {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI);
        nightWindowMatrices.push(
          new THREE.Matrix4().compose(
            new THREE.Vector3(cx, y + 1.7, -(d / 2 - 0.384)),
            q,
            new THREE.Vector3(bw - 0.55, 1.9, 1),
          ),
        );
      }
    }
  }

  for (const i of stairBays) {
    const cx = -w / 2 + (i + 0.5) * bw;
    const z = d / 2 + 1.5;
    const run = bw - 0.6;
    for (let k = 0; k <= floors; k++) {
      const yb = k === 0 ? 0.15 : GF + (k - 1) * FH;
      const yt = GF + k * FH;
      const rise = k === 0 ? GF - 0.15 : FH;
      const dir = k % 2 ? 1 : -1;
      const ang = Math.atan2(rise, run);
      const len = Math.hypot(rise, run);
      const flight = box(len, 0.14, 1.1);
      flight.rotateZ(dir * ang);
      flight.translate(cx, yb + rise / 2, z);
      B.add("blackSteel", flight);
      for (const s of [-0.55, 0.55]) {
        const rail = box(len, 0.04, 0.04);
        rail.rotateZ(dir * ang);
        rail.translate(cx, yb + rise / 2 + 1.0, z + s);
        B.add("blackSteel", rail);
      }
      B.add("blackSteel", T(box(bw + 0.2, 0.12, 1.3), cx, yt, z));
    }
    for (const s of [-1, 1]) {
      for (const zz of [z - 0.6, z + 0.6]) B.add("blackSteel", T(box(0.12, TH, 0.12), cx + s * (bw / 2 + 0.05), TH / 2, zz));
    }
  }

  // Roof parapet, plant room, PV solar arrays
  for (const sz of [1, -1]) B.add("facade", T(box(w + 0.1, 1.0, 0.25), 0, TH + 0.5, sz * (d / 2 - 0.08)));
  for (const sx of [1, -1]) B.add("facade", T(box(0.25, 1.0, d), sx * (w / 2 - 0.08), TH + 0.5, 0));
  B.add("facadeGrey", T(box(w * 0.22, 2.6, d * 0.45), -w * 0.22, TH + 1.47, -d * 0.12));
  for (let r = 0; r < 3; r++) {
    for (let cI = 0; cI < Math.floor((w * 0.45) / 1.8); cI++) {
      B.add("solar", T(box(1.7, 0.05, 1.0), w * 0.04 + cI * 1.8, TH + 0.65, -d / 2 + 2.2 + r * 2.3, 0.3));
    }
  }

  // Entrance canopy + doors
  B.add("facade", T(box(6, 0.28, 3.2), 0, GF - 0.5, d / 2 + 1.3));
  for (const s of [-1, 1]) B.add("steel", T(cyl(0.07, 0.07, GF - 0.64, 10), s * 2.7, (GF - 0.64) / 2 + 0.15, d / 2 + 2.6));
  B.add("lampLens", T(box(5.2, 0.02, 2.6), 0, GF - 0.65, d / 2 + 1.3));
  B.add("darkPanel", T(box(2.8, 2.7, 0.12), 0, 1.5, d / 2 - 0.62));
  B.add("bglass", T(box(2.5, 2.4, 0.1), 0, 1.38, d / 2 - 0.55));

  return { geos: B.geometries(), pos, ry, nightWindowMatrices };
}

function blobGeo(r: number, seed: number) {
  let g: THREE.BufferGeometry = new THREE.IcosahedronGeometry(r, 1);
  g.deleteAttribute("normal");
  g.deleteAttribute("uv");
  g = mergeVertices(g);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i);
    const y = p.getY(i);
    const z = p.getZ(i);
    const n =
      1 +
      0.13 * Math.sin(x * 3.1 + seed) * Math.cos(z * 2.7 - seed) +
      0.09 * Math.sin(y * 4.3 + x * 2.1 + seed * 2);
    p.setXYZ(i, x * n, y * n * 0.92, z * n);
  }
  g.computeVertexNormals();
  return g;
}

export interface SharedSceneAssets {
  textures: Record<string, THREE.Texture>;
  materials: Record<string, THREE.Material>;
  groundGeos: Record<string, THREE.BufferGeometry>;
  paintGeos: Record<string, THREE.BufferGeometry>;
  propsGeos: Record<string, THREE.BufferGeometry>;
  elecGeos: Record<string, THREE.BufferGeometry>;
  lightFixGeos: Record<string, THREE.BufferGeometry>;
  buildings: BuildingEntry[];
  signPlacements: SignPlacement[];
  signTextures: Record<string, THREE.CanvasTexture>;
  streetlightSpots: StreetlightSpotSpec[];
  acTemplate: { geos: Record<string, THREE.BufferGeometry>; outlets: THREE.Vector3[]; holsters: THREE.Vector3[] };
  dcTemplate: { geos: Record<string, THREE.BufferGeometry>; outlets: THREE.Vector3[]; holsters: THREE.Vector3[] };
  handleGeos: Record<string, THREE.BufferGeometry>;
  vehicleGeos: Record<VehicleModelCode, Record<string, THREE.BufferGeometry>>;
  treeGeos: Record<"round" | "tall" | "small", { fol: THREE.BufferGeometry; trunk: THREE.BufferGeometry }>;
  shrubGeo: THREE.BufferGeometry;
  treePlacements: { kind: "round" | "tall" | "small"; x: number; z: number; s: number; y: number }[];
  shrubPlacements: [number, number, number, number][];
  bayDecalTextures: Record<LiveConnectorId, THREE.CanvasTexture>;
  evAcTex: THREE.CanvasTexture;
  evDcTex: THREE.CanvasTexture;
  waitTex: THREE.CanvasTexture;
  stopTex: THREE.CanvasTexture;
  plumbobGeo: THREE.OctahedronGeometry;
  nightWindowGeo: THREE.PlaneGeometry;
}

let cachedAssets: SharedSceneAssets | null = null;
let refCount = 0;

function createSharedAssets(): SharedSceneAssets {
  const rand = mulberry32(19);
  const per = (x: number, y: number, s: number, kx: number, ky: number) =>
    Math.sin(((TAU * x) / s) * kx) * Math.sin(((TAU * y) / s) * ky);

  const toTex = (c: HTMLCanvasElement, srgb = true) => {
    const t = new THREE.CanvasTexture(c);
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = 4;
    if (srgb) t.colorSpace = THREE.SRGBColorSpace;
    return t;
  };

  const asphaltCanvas = pixelCanvas(256, (x, y, o) => {
    let v = 66 + (rand() - 0.5) * 20 + 5 * per(x, y, 256, 2, 3);
    const r = rand();
    if (r < 0.035) v += 24;
    else if (r < 0.06) v -= 14;
    o[0] = v;
    o[1] = v + 1;
    o[2] = v + 4;
  });
  const grassCanvas = pixelCanvas(256, (x, y, o) => {
    const lf = 10 * per(x, y, 256, 2, 2);
    const n = (rand() - 0.5) * 22;
    o[0] = 70 + lf * 0.5 + n * 0.5;
    o[1] = 112 + lf + n;
    o[2] = 44 + n * 0.4;
  });
  const concreteCanvas = pixelCanvas(256, (x, y, o) => {
    let v = 178 + (rand() - 0.5) * 14 + 5 * per(x, y, 256, 3, 2);
    if (x % 128 < 2 || y % 128 < 2) v -= 26;
    o[0] = v;
    o[1] = v - 1;
    o[2] = v - 5;
  });
  const paverCanvas = pixelCanvas(256, (x, y, o) => {
    const bh = 13;
    const bw = 26;
    const row = Math.floor(y / bh);
    const xo = (x + (row % 2) * 13) % 256;
    const joint = y % bh < 1 || xo % bw < 1;
    const v = joint ? 94 : 138 + (rand() - 0.5) * 16;
    o[0] = v;
    o[1] = v + 1;
    o[2] = v + 3;
  });

  const carShadowTex = canvasTexture(128, 128, (ctx) => {
    const g = ctx.createRadialGradient(64, 64, 10, 64, 64, 64);
    g.addColorStop(0, "rgba(0,0,0,0.58)");
    g.addColorStop(0.6, "rgba(0,0,0,0.3)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 128, 128);
  });

  const brandPlate = canvasTexture(256, 64, (ctx, w, h) => {
    ctx.fillStyle = "#272c32";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#eef3f5";
    ctx.font = "600 28px system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.fillText("ChargePilot", 48, h / 2 + 1);
    ctx.fillStyle = "#4d9be0";
    boltPath(ctx, 24, h / 2, 34);
    ctx.fill();
  });

  const evSymbol = (color: string) =>
    canvasTexture(128, 128, (ctx) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 8;
      ctx.beginPath();
      ctx.arc(64, 64, 50, 0, TAU);
      ctx.stroke();
      ctx.fillStyle = color;
      boltPath(ctx, 64, 64, 72);
      ctx.fill();
    });

  const paintText = (text: string, color = "#f1efe8", size = 84) =>
    canvasTexture(256, 128, (ctx, w, h) => {
      ctx.fillStyle = color;
      ctx.font = `700 ${size}px system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, w / 2, h / 2);
    });

  const signTextures: Record<string, THREE.CanvasTexture> = {
    warn: canvasTexture(128, 128, (ctx) => {
      ctx.fillStyle = "#f2c230";
      ctx.beginPath();
      ctx.moveTo(64, 9);
      ctx.lineTo(120, 113);
      ctx.lineTo(8, 113);
      ctx.closePath();
      ctx.fill();
      ctx.lineWidth = 6;
      ctx.strokeStyle = "#111";
      ctx.stroke();
      ctx.fillStyle = "#111";
      boltPath(ctx, 64, 75, 60);
      ctx.fill();
    }),
    room: canvasTexture(512, 128, (ctx, w, h) => {
      ctx.fillStyle = "#e8ecee";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#1a2026";
      ctx.font = "700 40px system-ui, sans-serif";
      ctx.fillText("ELECTRICAL ROOM · S9", 88, 60);
      ctx.font = "600 24px system-ui, sans-serif";
      ctx.fillStyle = "#56636c";
      ctx.fillText("Main distribution · charger feeders", 88, 102);
      ctx.fillStyle = "#f2c230";
      boltPath(ctx, 44, 64, 72);
      ctx.fill();
    }),
    zone: canvasTexture(512, 224, (ctx, w, h) => {
      ctx.fillStyle = "#f2f4f5";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#4fae6e";
      ctx.fillRect(0, 0, w / 2 - 4, h);
      ctx.fillStyle = "#3d8fd1";
      ctx.fillRect(w / 2 + 4, 0, w / 2 - 4, h);
      ctx.fillStyle = "#fff";
      ctx.textAlign = "center";
      ctx.font = "700 88px system-ui, sans-serif";
      ctx.fillText("AC", w / 4, 112);
      ctx.fillText("DC", (3 * w) / 4, 112);
      ctx.font = "600 26px system-ui, sans-serif";
      ctx.fillText("◀ AC-01 – 03", w / 4, 178);
      ctx.fillText("DC-01 – 03 ▶", (3 * w) / 4, 178);
    }),
    entry: canvasTexture(256, 80, (ctx, w, h) => {
      ctx.fillStyle = "#1f5f8f";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#fff";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = "700 42px system-ui, sans-serif";
      ctx.fillText("ENTRY ▲", w / 2, h / 2);
    }),
    exit: canvasTexture(256, 80, (ctx, w, h) => {
      ctx.fillStyle = "#1f5f8f";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#fff";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = "700 42px system-ui, sans-serif";
      ctx.fillText("EXIT ▼", w / 2, h / 2);
    }),
    totem: canvasTexture(256, 768, (ctx, w, h) => {
      ctx.fillStyle = "#20262c";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#eef3f5";
      ctx.fillRect(48, 56, 160, 160);
      ctx.fillStyle = "#20262c";
      boltPath(ctx, 128, 136, 120);
      ctx.fill();
      ctx.fillStyle = "#eef3f5";
      ctx.textAlign = "center";
      ctx.font = "700 40px system-ui, sans-serif";
      ctx.fillText("Charge", w / 2, 300);
      ctx.fillText("Pilot", w / 2, 348);
      ctx.font = "600 22px system-ui, sans-serif";
      ctx.fillStyle = "#a8b5bd";
      ctx.fillText("S9 Demo · 260 kW", w / 2, 430);
      ctx.fillStyle = "#58b97c";
      ctx.fillRect(48, 520, 160, 64);
      ctx.fillStyle = "#4a9ad6";
      ctx.fillRect(48, 600, 160, 64);
      ctx.fillStyle = "#fff";
      ctx.font = "700 36px system-ui, sans-serif";
      ctx.fillText("AC ×3", w / 2, 564);
      ctx.fillText("DC ×6", w / 2, 644);
    }),
  };

  const textures: Record<string, THREE.Texture> = {
    asphalt: toTex(asphaltCanvas),
    asphaltBump: toTex(asphaltCanvas, false),
    grass: toTex(grassCanvas),
    concrete: toTex(concreteCanvas),
    concreteBump: toTex(concreteCanvas, false),
    paver: toTex(paverCanvas),
    paverBump: toTex(paverCanvas, false),
    carShadow: carShadowTex,
    brandPlate,
  };

  const std = (o: THREE.MeshStandardMaterialParameters) => new THREE.MeshStandardMaterial(o);
  const materials: Record<string, THREE.Material> = {
    asphalt: std({ map: textures.asphalt, bumpMap: textures.asphaltBump, bumpScale: 0.45, roughness: 0.92, color: 0xf0f0f0 }),
    road: std({ map: textures.asphalt, bumpMap: textures.asphaltBump, bumpScale: 0.45, roughness: 0.9, color: 0xd2d2d2 }),
    paver: std({ map: textures.paver, bumpMap: textures.paverBump, bumpScale: 0.8, roughness: 0.86, color: 0xffffff }),
    paverWarm: std({ map: textures.paver, bumpMap: textures.paverBump, bumpScale: 0.65, roughness: 0.86, color: 0xd9c9b8 }),
    paverPink: std({ map: textures.paver, bumpMap: textures.paverBump, bumpScale: 0.8, roughness: 0.86, color: 0xf0a19c }),
    concrete: std({ map: textures.concrete, bumpMap: textures.concreteBump, bumpScale: 0.4, roughness: 0.88, color: 0xd9d6cf }),
    curb: std({ map: textures.concrete, roughness: 0.82, color: 0xf4f2ec }),
    grass: std({ map: textures.grass, roughness: 1.0, color: 0xffffff }),
    soil: std({ color: 0x4b3a2c, roughness: 1 }),
    paintWhite: std({ color: 0xefede6, roughness: 0.62, polygonOffset: true, polygonOffsetFactor: -2 }),
    paintAmber: std({ color: 0xd9822f, roughness: 0.66, polygonOffset: true, polygonOffsetFactor: -2 }),
    paintYellow: std({ color: 0xe8bf3c, roughness: 0.64, polygonOffset: true, polygonOffsetFactor: -2 }),
    paintGreen: std({ color: 0x4fae6e, roughness: 0.64, polygonOffset: true, polygonOffsetFactor: -2 }),
    paintBlue: std({ color: 0x3d8fd1, roughness: 0.64, polygonOffset: true, polygonOffsetFactor: -2 }),
    carGlass: std({ color: 0x101922, roughness: 0.1, metalness: 0.35 }),
    trim: std({ color: 0x17191c, roughness: 0.55, metalness: 0.1 }),
    chrome: std({ color: 0xd4d8dc, roughness: 0.2, metalness: 0.9 }),
    tire: std({ color: 0x141516, roughness: 0.92, side: THREE.DoubleSide }),
    rim: std({ color: 0xb4b9be, roughness: 0.3, metalness: 0.85 }),
    rimDark: std({ color: 0x2a2d31, roughness: 0.4, metalness: 0.65 }),
    lampF: std({ color: 0xeaf2fa, roughness: 0.15, emissive: 0xffffff, emissiveIntensity: 0.25 }),
    lampR: std({ color: 0x6c0b0e, roughness: 0.2, emissive: 0xff2222, emissiveIntensity: 0.35 }),
    carShadow: new THREE.MeshBasicMaterial({
      color: 0x000000,
      transparent: true,
      depthWrite: false,
      map: carShadowTex,
      polygonOffset: true,
      polygonOffsetFactor: -6,
    }),
    chargerWhite: std({ color: 0xeef1f2, roughness: 0.32, metalness: 0.08 }),
    graphite: std({ color: 0x272c32, roughness: 0.42, metalness: 0.45 }),
    screen: std({ color: 0x0b1520, roughness: 0.15, emissive: 0x142c40, emissiveIntensity: 0.5 }),
    steel: std({ color: 0x8c9399, roughness: 0.38, metalness: 0.8 }),
    cable: std({ color: 0x15171a, roughness: 0.5 }),
    red: std({ color: 0xc0262a, roughness: 0.35, emissive: 0x400000 }),
    bollard: std({ color: 0xd9a51f, roughness: 0.42, metalness: 0.35 }),
    reflect: std({ color: 0xf4f4f0, roughness: 0.25 }),
    transformer: std({ color: 0x5e6c62, roughness: 0.55, metalness: 0.35 }),
    cabinetGrey: std({ color: 0xc5cacd, roughness: 0.5, metalness: 0.3 }),
    fence: std({ color: 0x3a4046, roughness: 0.5, metalness: 0.6 }),
    brandPlate: std({ map: brandPlate, roughness: 0.4 }),
    facade: std({ color: 0xeceae5, roughness: 0.78 }),
    facadeGrey: std({ color: 0x8b9298, roughness: 0.7 }),
    wood: std({ color: 0xa47b55, roughness: 0.7 }),
    darkPanel: std({ color: 0x2f3439, roughness: 0.6 }),
    slate: std({ color: 0x3c4248, roughness: 0.75 }),
    greenWall: std({ color: 0x4d7a36, roughness: 0.95 }),
    blackSteel: std({ color: 0x15171a, roughness: 0.5, metalness: 0.6 }),
    bglass: std({ color: 0x2a3d4e, roughness: 0.12, metalness: 0.25 }),
    railGlass: std({ color: 0xbcd6e2, roughness: 0.1, transparent: true, opacity: 0.35, depthWrite: false }),
    solar: std({ color: 0x132238, roughness: 0.15, metalness: 0.45 }),
    winLit: new THREE.MeshBasicMaterial({ color: 0xffcf96 }),
    foliage: std({ color: 0xffffff, roughness: 0.88 }),
    trunk: std({ color: 0x57463a, roughness: 0.95 }),
    hedge: std({ color: 0x3f6a2c, roughness: 0.95 }),
    pole: std({ color: 0x3b4147, roughness: 0.45, metalness: 0.7 }),
    bench: std({ color: 0x8a6a4c, roughness: 0.75 }),
    lampLens: std({ color: 0xf3efe6, roughness: 0.3, emissive: 0xffe3b8, emissiveIntensity: 0 }),
  };

  // --- Ground (giữ đầy đủ sân, đường, vỉa hè hồng, lối vào/ra) ---
  const ground = new Bucket();
  const PL: Record<string, number> = {
    asphalt: 4.5,
    road: 4.5,
    paver: 2,
    paverPink: 2,
    paverWarm: 2,
    concrete: 2,
    curb: 2,
    grass: 6,
  };
  const slab = (key: string, x0: number, x1: number, z0: number, z1: number, y0: number, y1: number) => {
    const g = box(x1 - x0, y1 - y0, z1 - z0);
    g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
    ground.add(key, g, PL[key] ?? 2);
  };
  const raised = (x0: number, x1: number, z0: number, z1: number, key: string, top = 0.15, sides = "nsew") => {
    const k = 0.15;
    const ix0 = x0 + (sides.includes("w") ? k : 0);
    const ix1 = x1 - (sides.includes("e") ? k : 0);
    const iz0 = z0 + (sides.includes("n") ? k : 0);
    const iz1 = z1 - (sides.includes("s") ? k : 0);
    slab(key, ix0, ix1, iz0, iz1, 0, top);
    if (sides.includes("n")) slab("curb", x0, x1, z0, z0 + k, 0, 0.16);
    if (sides.includes("s")) slab("curb", x0, x1, z1 - k, z1, 0, 0.16);
    if (sides.includes("w")) slab("curb", x0, x0 + k, iz0, iz1, 0, 0.16);
    if (sides.includes("e")) slab("curb", x1 - k, x1, iz0, iz1, 0, 0.16);
  };
  const lawn = new THREE.PlaneGeometry(520, 520);
  lawn.rotateX(-Math.PI / 2);
  ground.add("grass", lawn, 6);
  slab("asphalt", -19, 19, -21, 13, -0.1, Y.asphalt);
  slab("asphalt", -13, -6, 13, 15.5, -0.1, Y.asphalt);
  slab("asphalt", 6, 13, 13, 15.5, -0.1, Y.asphalt);
  slab("road", -180, 180, 15.5, 23, -0.1, Y.asphalt - 0.004);
  slab("paver", -6, -0.9, -11, 7, -0.05, Y.paver);
  slab("paver", 0.9, 6, -11, 7, -0.05, Y.paver);
  slab("paver", -18.5, -13, -12, 10, -0.05, Y.paver);
  slab("paver", 13, 18.5, -12, 10, -0.05, Y.paver);
  raised(-0.9, 0.9, -11, 7, "concrete", 0.15, "ew");
  raised(-6, 6, 7, 13, "grass", 0.12);
  raised(-6, 6, -14, -11, "grass", 0.12);
  raised(-20.2, -18.5, -14, 12, "paverWarm", 0.15, "e");
  raised(18.5, 19.5, -14, 12, "grass", 0.12, "w");
  raised(19.5, 22, -26, 15.5, "paverPink", 0.15, "");
  raised(22, 24.5, -14, 15.5, "grass", 0.12, "");
  raised(-60, 60, -25, -21, "paver", 0.15, "s");
  raised(-30, 30, -28.5, -25, "paverWarm", 0.15, "");
  raised(-28, -13, 13, 15.5, "paver", 0.15, "n");
  raised(-6, 6, 13, 15.5, "paver", 0.15, "");
  raised(13, 19.5, 13, 15.5, "paver", 0.15, "n");
  raised(22, 60, 13, 15.5, "paver", 0.15, "");
  raised(-180, 180, 23, 25.5, "paver", 0.15, "n");
  slab("concrete", -13, -6, 13, 15.5, -0.05, Y.asphalt + 0.006);
  slab("concrete", 6, 13, 13, 15.5, -0.05, Y.asphalt + 0.006);

  // --- Markings (9 ô S9: 3 AC + 6 DC, mũi tên một chiều, STOP, vạch sang đường, rãnh cáp thép) ---
  const paint = new Bucket();
  const line = (key: string, x0: number, x1: number, z0: number, z1: number) => {
    const g = box(Math.abs(x1 - x0), Y.line - Y.asphalt, Math.abs(z1 - z0));
    g.translate((x0 + x1) / 2, (Y.line + Y.asphalt) / 2, (z0 + z1) / 2);
    paint.add(key, g);
  };
  const outline = (key: string, x0: number, x1: number, z0: number, z1: number, open: "w" | "e", w = 0.12) => {
    const i = 0.07;
    line(key, x0 + i, x1 - i, z0 + i, z0 + i + w);
    line(key, x0 + i, x1 - i, z1 - i - w, z1 - i);
    if (open !== "w") line(key, x0 + i, x0 + i + w, z0 + i, z1 - i);
    if (open !== "e") line(key, x1 - i - w, x1 - i, z0 + i, z1 - i);
  };
  const arrow = (x: number, z: number, dx: number, dz: number, s = 1.1) => {
    const sh = new THREE.Shape();
    sh.moveTo(-0.16, -1.6);
    sh.lineTo(0.16, -1.6);
    sh.lineTo(0.16, 0.2);
    sh.lineTo(0.5, 0.2);
    sh.lineTo(0, 1.25);
    sh.lineTo(-0.5, 0.2);
    sh.lineTo(-0.16, 0.2);
    sh.closePath();
    const g = new THREE.ShapeGeometry(sh);
    g.scale(s, s, s);
    g.rotateX(-Math.PI / 2);
    g.rotateY(Math.atan2(-dx, -dz));
    g.translate(x, Y.line - 0.002, z);
    paint.add("paintWhite", g);
  };
  for (const b of ADR010_BAYS) {
    const r = LAYOUT[b.row];
    outline(b.kind === "ac" ? "paintGreen" : "paintBlue", r.x0, r.x1, b.z0, b.z1, b.row === "innerWest" ? "w" : "e");
  }
  for (let i = 0; i < 4; i++) {
    const z0 = -1 + i * 2.75;
    outline("paintYellow", -18.5, -13, z0, z0 + 2.75, "e", 0.11);
  }
  for (const [z0, z1] of [
    [-2.6, 0.6],
    [0.6, 3.8],
    [3.8, 7],
  ]) {
    outline("paintAmber", -6, -0.9, z0, z1, "w", 0.09);
  }
  for (let i = 0; i < 6; i++) {
    const z0 = -12 + i * 2.75;
    outline("paintAmber", 13, 18.5, z0, z0 + 2.75, "w", 0.09);
  }
  // Mũi tên một chiều (Tây lên Bắc, Bắc sang Đông, Đông xuống Nam)
  arrow(-9.5, 4, 0, -1);
  arrow(-9.5, -7, 0, -1);
  arrow(-7, -17.5, 1, 0);
  arrow(7, -17.5, 1, 0);
  arrow(9.5, -8, 0, 1);
  arrow(9.5, 2, 0, 1);
  line("paintWhite", 6.2, 12.8, 12.25, 12.65);
  line("paintWhite", 4.4, 4.75, -20.6, -14.4);
  for (let i = 0; i < 7; i++) {
    const z = -20.4 + i * 0.95;
    line("paintWhite", -1.8, 1.8, z, z + 0.5);
  }
  for (const [x0, x1] of [
    [-13, -6],
    [6, 13],
  ]) {
    for (let x = x0 + 0.4; x < x1 - 0.3; x += 0.95) line("paintWhite", x, x + 0.5, 13.3, 15.2);
  }
  for (let x = -150; x < 150; x += 6) line("paintYellow", x, x + 3, 19.15, 19.35);
  line("paintWhite", -180, 180, 15.75, 15.9);
  line("paintWhite", -180, 180, 22.6, 22.75);
  // Nắp rãnh cáp từ phòng điện sang đảo sạc
  for (let x = -20; x < -6.3; x += 1.0) paint.add("steel", T(box(0.96, 0.012, 0.42), x + 0.5, Y.line - 0.004, -12.8));
  for (let z = -12.6; z < -11.3; z += 0.9) paint.add("steel", T(box(0.42, 0.012, 0.86), 0, 0.126, z + 0.43));

  // --- Props (bollards, wheel stops, planters, hedges, benches, sign posts, totem) ---
  const props = new Bucket();
  const signPlacements: SignPlacement[] = [];
  const bollard = (x: number, z: number, y0: number = Y.kerb) => {
    props.add("bollard", T(cyl(0.085, 0.085, 0.86, 12), x, y0 + 0.43, z));
    props.add("reflect", T(cyl(0.087, 0.087, 0.06, 12), x, y0 + 0.68, z));
    props.add("steel", T(cyl(0.13, 0.14, 0.03, 12), x, y0 + 0.015, z));
  };
  for (const c of ADR010_CHARGERS) {
    if (c.kind === "ac") {
      bollard(-0.74, c.pos.z - 0.48);
      bollard(-0.74, c.pos.z + 0.48);
    } else {
      bollard(0.76, c.pos.z - 0.66);
      bollard(0.76, c.pos.z + 0.66);
    }
  }
  for (const b of ADR010_BAYS) {
    props.add("concrete", T(rbox(0.16, 0.12, 1.7, 0.04), b.row === "innerWest" ? -1.32 : 1.32, Y.paver + 0.06, b.zc));
  }
  for (const z of [-1.0, 2.2, 5.4]) {
    props.add("darkPanel", T(rbox(0.9, 0.5, 1.4, 0.05), 0, Y.kerb + 0.25, z));
    props.add("soil", T(box(0.8, 0.02, 1.3), 0, Y.kerb + 0.5, z));
  }
  props.add("hedge", T(rbox(4.2, 0.85, 1.0, 0.25, 2), -3.2, 0.54, 8.2));
  props.add("hedge", T(rbox(1.0, 0.85, 4.6, 0.25, 2), -5.2, 0.54, 10.4));
  props.add("hedge", T(rbox(3.0, 0.7, 0.9, 0.22, 2), 3.9, 0.47, 8.1));
  for (const [x, z, r] of [
    [-31, -12.5, 0.3],
    [-35, 3.5, -0.2],
  ]) {
    props.add("bench", T(box(1.8, 0.06, 0.45), x, 0.45, z, 0, r));
    props.add("bench", T(box(1.8, 0.4, 0.06), x, 0.72, z - 0.22, 0, r));
    props.add("steel", T(box(1.6, 0.42, 0.4), x, 0.21, z, 0, r));
  }

  const addSignPost = (texKey: string, x: number, z: number, ry: number, w = 1.6, h = 0.7, height = 2.4) => {
    props.add("pole", T(cyl(0.045, 0.045, height, 10), x - Math.cos(ry) * (w / 2 - 0.08), height / 2, z + Math.sin(ry) * (w / 2 - 0.08)));
    props.add("pole", T(cyl(0.045, 0.045, height, 10), x + Math.cos(ry) * (w / 2 - 0.08), height / 2, z - Math.sin(ry) * (w / 2 - 0.08)));
    props.add("graphite", T(box(w + 0.04, h + 0.04, 0.03), x, height - h / 2, z, 0, ry));
    signPlacements.push({
      texKey,
      w,
      h,
      x: x + Math.sin(ry) * 0.02,
      y: height - h / 2,
      z: z + Math.cos(ry) * 0.02,
      ry,
    });
    signPlacements.push({
      texKey,
      w,
      h,
      x: x - Math.sin(ry) * 0.02,
      y: height - h / 2,
      z: z - Math.cos(ry) * 0.02,
      ry: ry + Math.PI,
    });
  };
  addSignPost("zone", 0, -12.6, 0, 1.6, 0.7, 2.4);
  addSignPost("zone", 0, 7.9, Math.PI, 1.6, 0.7, 2.4);
  addSignPost("entry", -13.9, 13.8, 0, 1.3, 0.42, 2.2);
  addSignPost("exit", 13.9, 13.8, 0, 1.3, 0.42, 2.2);
  // Totem ChargePilot ngoài mặt đường
  props.add("graphite", T(rbox(0.9, 2.9, 0.32, 0.05), 3.2, 1.57, 11.2));
  signPlacements.push({ texKey: "totem", w: 0.78, h: 2.34, x: 3.2, y: 1.68, z: 11.37, ry: 0 });

  // --- Electrical room + Fenced Transformer + LV Distribution Cabinet ---
  const elec = new Bucket();
  const ex0 = -27;
  const ex1 = -20.6;
  const ez0 = -11;
  const ez1 = 1.5;
  const eh = 3.3;
  elec.add("slate", T(box(ex1 - ex0, eh, ez1 - ez0), (ex0 + ex1) / 2, eh / 2, (ez0 + ez1) / 2));
  elec.add("darkPanel", T(box(ex1 - ex0 + 0.4, 0.3, ez1 - ez0 + 0.4), (ex0 + ex1) / 2, eh + 0.15, (ez0 + ez1) / 2));
  for (let z = ez0 + 0.8; z < ez1 - 0.8; z += 2.6) {
    elec.add("greenWall", T(rbox(0.12, 2.4, 1.0, 0.04), ex1 + 0.06, 1.55, z));
    elec.add("steel", T(box(0.06, 2.2, 0.95), ex1 + 0.03, 1.2, z + 1.3));
    elec.add("darkPanel", T(box(0.07, 0.5, 0.8), ex1 + 0.04, 2.7, z + 1.3));
  }
  for (const [x, z] of [
    [-25.5, -8],
    [-23.5, -3],
    [-25, 0],
  ]) {
    elec.add("cabinetGrey", T(cyl(0.35, 0.35, 0.5, 14), x, eh + 0.55, z));
  }
  const tx = -23.8;
  const tz = 5.2;
  elec.add("concrete", T(box(5.6, 0.15, 4.6), tx, 0.075, tz));
  elec.add("transformer", T(rbox(2.2, 1.7, 1.6, 0.05), tx, 1.0, tz));
  elec.add("transformer", T(rbox(2.35, 0.08, 1.75, 0.03), tx, 1.89, tz));
  for (let x = tx - 2.7; x <= tx + 2.7; x += 0.28) {
    for (const z of [tz - 2.2, tz + 2.2]) {
      if (!(z > tz && Math.abs(x - tx) < 0.7)) elec.add("fence", T(box(0.03, 1.9, 0.03), x, 1.0, z));
    }
  }
  for (let z = tz - 2.2; z <= tz + 2.2; z += 0.28) {
    for (const x of [tx - 2.7, tx + 2.7]) elec.add("fence", T(box(0.03, 1.9, 0.03), x, 1.0, z));
  }
  for (const y of [0.35, 1.75]) {
    for (const z of [tz - 2.2, tz + 2.2]) elec.add("fence", T(box(5.4, 0.04, 0.04), tx, y, z));
    for (const x of [tx - 2.7, tx + 2.7]) elec.add("fence", T(box(0.04, 0.04, 4.4), x, y, tz));
  }
  const dx = -21.6;
  const dz = -13.2;
  elec.add("concrete", T(box(2.3, 0.15, 0.95), dx, 0.075, dz));
  elec.add("cabinetGrey", T(rbox(2.0, 1.9, 0.6, 0.03), dx, 1.1, dz));
  for (const ox of [-1.0, 0, 1.0]) bollard(dx + ox, dz + 0.95, 0.02);
  signPlacements.push({ texKey: "warn", w: 0.45, h: 0.45, x: -23.8, y: 1.25, z: 4.39, ry: Math.PI });
  signPlacements.push({ texKey: "warn", w: 0.32, h: 0.32, x: -21.6, y: 1.75, z: -12.89, ry: 0 });
  signPlacements.push({ texKey: "room", w: 2.4, h: 0.6, x: -20.52, y: 2.55, z: -5.2, ry: Math.PI / 2 });

  // --- Streetlights (giữ nguyên toàn bộ cột đèn & vị trí SpotLight ban đêm) ---
  const lightFix = new Bucket();
  const streetlightSpots: StreetlightSpotSpec[] = [];
  const addStreetlight = (x: number, z: number, ddx: number, ddz: number, y0 = 0, hasSpot = true) => {
    const h = 7;
    const ang = Math.atan2(ddz, ddx);
    lightFix.add("pole", T(cyl(0.06, 0.1, h, 10), x, y0 + h / 2, z));
    lightFix.add("pole", T(cyl(0.17, 0.2, 0.5, 10), x, y0 + 0.25, z));
    const arm = box(1.4, 0.07, 0.07);
    arm.translate(0.7, 0, 0);
    arm.rotateY(-ang);
    arm.translate(x, y0 + h - 0.05, z);
    lightFix.add("pole", arm);
    const head = rbox(0.66, 0.1, 0.28, 0.04);
    head.translate(1.48, 0, 0);
    head.rotateY(-ang);
    head.translate(x, y0 + h - 0.08, z);
    lightFix.add("pole", head);
    const lens = box(0.54, 0.012, 0.2);
    lens.translate(1.48, -0.056, 0);
    lens.rotateY(-ang);
    lens.translate(x, y0 + h - 0.08, z);
    lightFix.add("lampLens", lens);
    if (hasSpot) {
      const px = x + Math.cos(ang) * 1.48;
      const pz = z + Math.sin(ang) * 1.48;
      streetlightSpots.push({
        x: px,
        y: y0 + h - 0.2,
        z: pz,
        tx: px + Math.cos(ang) * 1.2,
        tz: pz + Math.sin(ang) * 1.2,
      });
    }
  };
  addStreetlight(0, -12.4, 0, 1, 0.12);
  addStreetlight(0, 9.2, 0, -1, 0.12);
  addStreetlight(-19.35, -6, 1, 0, 0.15);
  addStreetlight(-19.35, 6, 1, 0, 0.15);
  addStreetlight(19.0, -6, -1, 0, 0.12);
  addStreetlight(19.0, 6, -1, 0, 0.12);
  addStreetlight(-12, -22, 0, 1, 0.15);
  addStreetlight(12, -22, 0, 1, 0.15);
  for (const x of [-45, -20, 20, 45]) addStreetlight(x, 24.5, 0, -1, 0.15, false);

  // --- Đầy đủ 5 toà chung cư từ index.html ---
  const buildings: BuildingEntry[] = [
    buildApartmentData({ w: 46, d: 14, floors: 7, seed: 5, accent: "facadeGrey", stairs: 3 }, [0, 0, -37], 0),
    buildApartmentData({ w: 26, d: 13, floors: 10, seed: 9, accent: "wood" }, [-46, 0, -18], Math.PI / 2),
    buildApartmentData({ w: 30, d: 12, floors: 5, seed: 13, accent: "wood" }, [-22, 0, 38], Math.PI),
    buildApartmentData({ w: 26, d: 12, floors: 6, seed: 21, accent: "facadeGrey" }, [24, 0, 38], Math.PI),
    buildApartmentData({ w: 22, d: 14, floors: 8, seed: 33, accent: "wood" }, [44, 0, -18], -Math.PI / 2),
  ];

  // --- Charger Templates ---
  const acB = new Bucket();
  acB.add("concrete", T(rbox(0.56, 0.1, 0.42, 0.03), 0, 0.05, 0));
  acB.add("graphite", T(rbox(0.2, 1.02, 0.14, 0.04, 2), 0, 0.6, -0.02));
  acB.add("chargerWhite", T(rbox(0.36, 0.54, 0.17, 0.06, 2), 0, 1.34, 0));
  acB.add("screen", T(rbox(0.3, 0.44, 0.02, 0.008), 0, 1.35, 0.083));
  acB.add("graphite", T(rbox(0.41, 0.045, 0.21, 0.018), 0, 1.63, 0.005));
  acB.add("graphite", T(rbox(0.09, 0.15, 0.11, 0.02), 0.225, 1.22, 0.02));
  acB.add("brandPlate", T(new THREE.PlaneGeometry(0.26, 0.052), 0, 1.13, 0.0945));

  const dcB = new Bucket();
  dcB.add("concrete", T(rbox(1.02, 0.14, 0.74, 0.03), 0, 0.07, 0));
  dcB.add("chargerWhite", T(rbox(0.78, 1.78, 0.54, 0.06, 2), 0, 1.03, 0));
  for (const s of [-1, 1]) {
    dcB.add("graphite", T(rbox(0.07, 1.72, 0.58, 0.03), s * 0.39, 1.02, 0));
    dcB.add("graphite", T(rbox(0.08, 0.17, 0.13, 0.025), s * 0.46, 1.32, 0.12));
  }
  dcB.add("graphite", T(rbox(0.98, 0.09, 0.72, 0.03), 0, 1.965, 0.02));
  dcB.add("screen", T(rbox(0.5, 0.36, 0.02, 0.01), 0, 1.5, 0.272));
  dcB.add("red", T(cyl(0.035, 0.035, 0.03, 12), 0.24, 1.2, 0.282, Math.PI / 2));
  dcB.add("brandPlate", T(new THREE.PlaneGeometry(0.36, 0.072), 0, 1.82, 0.2715));

  const hB = new Bucket();
  hB.add("graphite", T(rbox(0.075, 0.09, 0.17, 0.03, 2), 0, 0, 0));
  hB.add("steel", T(cyl(0.032, 0.032, 0.035, 10), 0, 0, 0.1, Math.PI / 2));

  // --- Full Vegetation (3 kiểu cây + bụi cỏ từ index.html) ---
  const treeKinds: Record<"round" | "tall" | "small", { blobs: [number, number, number, number][]; trunk: number }> = {
    round: {
      blobs: [
        [0, 4.3, 0, 1.9],
        [1.2, 3.9, 0.4, 1.4],
        [-1.1, 4.0, -0.3, 1.5],
        [0.3, 5.3, -0.2, 1.5],
        [-0.4, 4.7, 1.0, 1.3],
      ],
      trunk: 3.6,
    },
    tall: {
      blobs: [
        [0, 3.6, 0, 1.25],
        [0, 4.9, 0, 1.15],
        [0, 6.1, 0, 0.9],
        [0.3, 4.3, 0.3, 1.0],
      ],
      trunk: 3.3,
    },
    small: {
      blobs: [
        [0, 2.6, 0, 1.1],
        [0.6, 2.3, 0.3, 0.8],
        [-0.6, 2.4, -0.2, 0.85],
        [0, 3.2, 0, 0.8],
      ],
      trunk: 2.2,
    },
  };
  const treeGeos = Object.fromEntries(
    (Object.entries(treeKinds) as ["round" | "tall" | "small", { blobs: [number, number, number, number][]; trunk: number }][]).map(
      ([k, t], ki) => {
        const folParts = t.blobs.map(([x, y, z, r], i) => {
          const g = blobGeo(r, i * 3.7 + ki);
          g.translate(x, y, z);
          return g;
        });
        const fol = mergeGeometries(folParts, false)!;
        folParts.forEach((g) => g.dispose());
        const trParts = [
          T(cyl(0.11, 0.17, t.trunk, 8), 0, t.trunk / 2, 0).toNonIndexed(),
          T(cyl(0.05, 0.08, 1.3, 6), 0.32, t.trunk - 0.4, 0, 0, 0, -0.6).toNonIndexed(),
          T(cyl(0.05, 0.08, 1.2, 6), -0.3, t.trunk - 0.6, 0.1, 0.5, 0, 0.6).toNonIndexed(),
        ];
        const trunk = mergeGeometries(trParts, false)!;
        trParts.forEach((g) => g.dispose());
        return [k, { fol, trunk }];
      },
    ),
  ) as Record<"round" | "tall" | "small", { fol: THREE.BufferGeometry; trunk: THREE.BufferGeometry }>;

  const treePlacements: { kind: "round" | "tall" | "small"; x: number; z: number; s: number; y: number }[] = [];
  const addTree = (kind: "round" | "tall" | "small", x: number, z: number, s = 1, y = 0) =>
    treePlacements.push({ kind, x, z, s, y });
  addTree("round", 0, 10.2, 1.25, 0.12);
  addTree("small", -3.8, -12.5, 0.9, 0.12);
  addTree("small", 3.9, -12.4, 0.85, 0.12);
  for (const z of [-9, -1, 7]) addTree("tall", 23.3, z, 0.95, 0.12);
  for (const [x, z] of [
    [-32, -24],
    [-36, -16],
    [-30, -9],
    [-34, -2],
    [-31, 6],
    [-38, 9],
    [-29, -16.5],
  ]) {
    addTree("round", x, z, 0.8 + rand() * 0.4);
  }
  for (const x of [-27, -12, 12, 27]) addTree("small", x, -26.8, 0.85, 0.15);
  for (let x = -55; x <= 55; x += 11) {
    if (Math.abs(x - 28) > 3) addTree("round", x + rand() * 2, 27.5 + rand() * 2, 0.85 + rand() * 0.35);
  }
  for (const [x, z] of [
    [30, -6],
    [33, 4],
    [29, 9],
    [36, -12],
    [31, -20],
    [-24, 18],
    [-40, 20],
    [40, 19],
  ]) {
    addTree(rand() < 0.5 ? "round" : "tall", x, z, 0.8 + rand() * 0.45);
  }

  const shrubPlacements: [number, number, number, number][] = [];
  for (let x = -5.4; x <= 5.4; x += 0.9) if (Math.abs(x) > 1.4) shrubPlacements.push([x, 12.3, 0.55, 0.12]);
  for (let z = -13; z <= 14; z += 1.4) shrubPlacements.push([23.9, z, 0.52, 0.12]);
  for (let z = -13.5; z <= 11; z += 1.5) shrubPlacements.push([18.95, z, 0.42, 0.12]);
  for (let x = -5; x <= 5; x += 1.4) shrubPlacements.push([x, -11.6, 0.42, 0.12]);
  for (const [x, z] of [
    [-14, -26.9],
    [-16, -26.9],
    [14, -26.9],
    [16, -26.9],
  ]) {
    shrubPlacements.push([x, z, 0.6, 0.15]);
  }
  const shrubGeo = blobGeo(0.6, 7);

  const bayDecalTextures: Record<LiveConnectorId, THREE.CanvasTexture> = {
    "AC-01-1": paintText("AC-01-1", "#e9f7ee", 58),
    "AC-02-1": paintText("AC-02-1", "#e9f7ee", 58),
    "AC-03-1": paintText("AC-03-1", "#e9f7ee", 58),
    "DC-01-1": paintText("DC-01-1", "#e6f2fc", 58),
    "DC-01-2": paintText("DC-01-2", "#e6f2fc", 58),
    "DC-02-1": paintText("DC-02-1", "#e6f2fc", 58),
    "DC-02-2": paintText("DC-02-2", "#e6f2fc", 58),
    "DC-03-1": paintText("DC-03-1", "#e6f2fc", 58),
    "DC-03-2": paintText("DC-03-2", "#e6f2fc", 58),
  };

  return {
    textures,
    materials,
    groundGeos: ground.geometries(),
    paintGeos: paint.geometries(),
    propsGeos: props.geometries(),
    elecGeos: elec.geometries(),
    lightFixGeos: lightFix.geometries(),
    buildings,
    signPlacements,
    signTextures,
    streetlightSpots,
    acTemplate: {
      geos: acB.geometries(),
      outlets: [new THREE.Vector3(-0.11, 1.02, 0.03)],
      holsters: [new THREE.Vector3(0.225, 1.2, 0.09)],
    },
    dcTemplate: {
      geos: dcB.geometries(),
      outlets: [new THREE.Vector3(-0.47, 1.0, 0.16), new THREE.Vector3(0.47, 1.0, 0.16)],
      holsters: [new THREE.Vector3(-0.47, 1.3, 0.2), new THREE.Vector3(0.47, 1.3, 0.2)],
    },
    handleGeos: hB.geometries(),
    vehicleGeos: {
      VF3: buildVehicleTemplate(VEHICLE_SPECS.VF3),
      VF8_NEW_2026: buildVehicleTemplate(VEHICLE_SPECS.VF8_NEW_2026),
      VF9_123: buildVehicleTemplate(VEHICLE_SPECS.VF9_123),
    },
    treeGeos,
    shrubGeo,
    treePlacements,
    shrubPlacements,
    bayDecalTextures,
    evAcTex: evSymbol("#5cc07f"),
    evDcTex: evSymbol("#4d9be0"),
    waitTex: paintText("WAIT", "#f2c94a", 92),
    stopTex: paintText("STOP", "#f1efe8", 110),
    plumbobGeo: new THREE.OctahedronGeometry(0.38, 0),
    nightWindowGeo: new THREE.PlaneGeometry(1, 1),
  };
}

export function acquireSharedAssets(): SharedSceneAssets {
  if (!cachedAssets) {
    cachedAssets = createSharedAssets();
  }
  refCount += 1;
  return cachedAssets;
}

export function releaseSharedAssets(): void {
  refCount = Math.max(0, refCount - 1);
  if (refCount > 0 || !cachedAssets) return;
  const a = cachedAssets;
  const disposeMap = (m: Record<string, THREE.BufferGeometry | THREE.Material | THREE.Texture>) => {
    for (const v of Object.values(m)) v.dispose();
  };
  disposeMap(a.textures);
  disposeMap(a.materials);
  disposeMap(a.groundGeos);
  disposeMap(a.paintGeos);
  disposeMap(a.propsGeos);
  disposeMap(a.elecGeos);
  disposeMap(a.lightFixGeos);
  for (const b of a.buildings) disposeMap(b.geos);
  disposeMap(a.signTextures);
  disposeMap(a.acTemplate.geos);
  disposeMap(a.dcTemplate.geos);
  disposeMap(a.handleGeos);
  for (const modelGeos of Object.values(a.vehicleGeos)) disposeMap(modelGeos);
  for (const tg of Object.values(a.treeGeos)) {
    tg.fol.dispose();
    tg.trunk.dispose();
  }
  a.shrubGeo.dispose();
  disposeMap(a.bayDecalTextures);
  a.evAcTex.dispose();
  a.evDcTex.dispose();
  a.waitTex.dispose();
  a.stopTex.dispose();
  a.plumbobGeo.dispose();
  a.nightWindowGeo.dispose();
  cachedAssets = null;
}
