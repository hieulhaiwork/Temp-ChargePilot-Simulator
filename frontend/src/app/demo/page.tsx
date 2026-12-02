"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BattleKpiModal } from "@/components/demo/BattleKpiModal";
import { DemoAssistantDrawer } from "@/components/demo/DemoAssistantDrawer";
import { DemoSpotlightTour, type TourStep } from "@/components/demo/DemoSpotlightTour";
import {
  DualCanvasRenderer,
  type CameraPresetKey,
  type GraphicsPresetMode,
  type HardwareStats,
} from "@/components/demo/engine/DualCanvasRenderer";
import {
  GRAPHICS_PRESETS,
  type GraphicsConfig,
  type GraphicsTier,
  type PickedObjectInfo,
} from "@/components/demo/engine/StationScene3D";
import type { BattleComparisonBundle } from "@/lib/demo/contract";
import { ensureDemoRole } from "@/lib/demo/demoAuth";
import {
  computeCumulativeCostSeries,
  computePresentationMinutesPerSec,
  describeStationSituation,
  eventToToast,
  extractDemoPersonas,
  findNextKeyEventMinute,
  findPrevKeyEventMinute,
  formatClockFromIso,
  getFrameAt,
  getTariffBandFromIso,
  loadBattleTrace,
  runLiveWhatIfBattle,
  type CustomHeroBookingPayload,
  type DemoSamplePersona,
  type DemoToast,
} from "@/lib/demo/replayAdapter";

type DemoPart = "resident" | "operator";

interface StoryChapter {
  id: string;
  title: string;
  minute: number;
  part: DemoPart;
  battle: boolean;
  camera: CameraPresetKey;
  narrative: string;
  openKpiAtEnd?: boolean;
}

const TOUR_STEPS: readonly TourStep[] = [
  {
    id: "flow",
    target: "flow-tabs",
    title: "Luồng demo 2 phần nối tiếp (Cư dân → Ban quản lý)",
    description:
      "Chuyển mượt từ góc nhìn Người dùng (đặt lịch sạc) sang Ban quản lý (điều phối & Battle Mode B0 vs M3b) trên cùng một màn hình, tự động chuyển phiên ngầm mà không cần đăng xuất.",
  },
  {
    id: "assistant",
    target: "assistant-btn",
    title: "Trợ lý AI thật (Chat / Giọng nói / AI-4 Copilot)",
    description:
      "Mở khung trò chuyện thật: ở Phần 1 là AI Agent đặt lịch cho cư dân; ở Phần 2 là AI-4 Copilot giúp ban quản lý hỏi WHY / WHAT-IF / HOW-TO trực tiếp.",
  },
  {
    id: "triggers",
    target: "trigger-bar",
    title: "Trigger sự cố trực tiếp vào Simulator",
    description:
      "Bấm ⚡ Sụt áp 150 kW, 🚨 Hỏng DC-01-2 hoặc ➕ Thêm xe gấp ngay tại phút đang xem để Python Simulator tính lại kết quả thật cho cả B0 và M3b.",
  },
  {
    id: "timeline",
    target: "timeline-bar",
    title: "Điều khiển thời gian 24 giờ",
    description:
      "Phát/Dừng, đổi tốc độ (4p/s → 60p/s), nhảy thẳng tới sự kiện kế tiếp (⏭) hoặc kéo thanh tua về bất kỳ thời điểm nào. Click trực tiếp vào xe/trụ 3D để xem thông số live.",
    showLedLegend: true,
  },
  {
    id: "kpi",
    target: "kpi-btn",
    title: "Bảng đối chiếu KPI MT1–MT6",
    description:
      "So sánh trực tiếp tỷ lệ đúng hạn (MT1), thời gian chờ (MT2), chi phí điện (MT3), vi phạm trần cứng (MT4 = 0) và hiệu quả phục vụ giữa B0 và M3b.",
  },
  {
    id: "tools",
    target: "tools-bar",
    title: "Đồ hoạ, Ngày/Đêm, Nhãn & Reset",
    description:
      "Tinh chỉnh mức đồ hoạ (Tự động / Thấp / Trung / Cao), bật/tắt chế độ Ngày–Đêm, ẩn/hiện nhãn 3D hoặc đặt lại cảnh sạch về giờ cao điểm.",
  },
  {
    id: "help",
    target: "help-btn",
    title: "Xem lại hướng dẫn bất cứ lúc nào",
    description: "Chỉ cần bấm nút ? này để mở lại phần hướng dẫn từng bước khi cần giới thiệu lại giao diện.",
  },
];

const STORY_CHAPTERS: readonly StoryChapter[] = [
  {
    id: "ch1",
    title: "Chương 1/4 · Trải nghiệm Cư dân (18:30)",
    minute: 750,
    part: "resident",
    battle: false,
    camera: "ac",
    narrative:
      "Cư dân Nguyễn Minh Anh đặt lịch sạc qua AI Agent thật; xe vào cổng AC theo lộ trình một chiều dưới trần lưới S9 (9 cổng · 260 kW).",
  },
  {
    id: "ch2",
    title: "Chương 2/4 · Ban quản lý & Battle Mode (19:30)",
    minute: 810,
    part: "operator",
    battle: true,
    camera: "aerial",
    narrative:
      "Chuyển sang Ban quản lý: so sánh trực tiếp B0 (FCFS, trái) và M3b (ChargePilot Dynamic Slack, phải) trên cùng 36 xe — giữ 0 vi phạm trần cứng.",
  },
  {
    id: "ch3",
    title: "Chương 3/4 · Giờ thấp điểm 22:15 (1.200 ₫/kWh)",
    minute: 975,
    part: "operator",
    battle: true,
    camera: "dc",
    narrative:
      "Từ 22:00 giá điện giảm gần 3 lần — M3b tận dụng khung giá rẻ để sạc đầy xe qua đêm trong khi B0 đã tốn nhiều chi phí ở giờ cao điểm.",
  },
  {
    id: "ch4",
    title: "Chương 4/4 · Sáng hôm sau & KPI MT1–MT6 (06:00)",
    minute: 1440,
    part: "operator",
    battle: true,
    camera: "aerial",
    narrative:
      "Hoàn thành trọn 24h (06:00 → 06:00). Mở bảng KPI MT1–MT6 để đối chiếu kết quả, hoặc bấm Sang ngày mới với seed mô phỏng mới.",
    openKpiAtEnd: true,
  },
];

const TIER_LABEL: Record<GraphicsTier | "custom", string> = {
  low: "Thấp",
  medium: "Trung",
  high: "Cao",
  custom: "Tuỳ chỉnh",
};

function isNightHour(iso: string): boolean {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return false;
  const h = d.getHours() + d.getMinutes() / 60;
  return h >= 18.5 || h < 5.75;
}

export default function Demo3DPage() {
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<DualCanvasRenderer | null>(null);

  const [part, setPart] = useState<DemoPart>("resident");
  const [battleSplit, setBattleSplit] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [selectedHeroId, setSelectedHeroId] = useState<string | null>(null);
  const [bundle, setBundle] = useState<BattleComparisonBundle | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [triggerBusy, setTriggerBusy] = useState(false);
  const [triggerStatus, setTriggerStatus] = useState<string | null>(null);
  const [triggerNeedsAuth, setTriggerNeedsAuth] = useState(false);
  // Các sự kiện có thời lượng tự khôi phục (toggle bật/tắt, tự tắt sáng khi thời gian chạy qua mốc khôi phục)
  const [activeTriggers, setActiveTriggers] = useState<{
    powerDrop150: { start: number; end: number } | null;
    powerDrop100: { start: number; end: number } | null;
    faultDc012: { start: number; end: number } | null;
    faultAc011: { start: number; end: number } | null;
    urgentCarAt: number | null;
  }>({
    powerDrop150: null,
    powerDrop100: null,
    faultDc012: null,
    faultAc011: null,
    urgentCarAt: null,
  });

  // Playback & 4-Chapter Story Director (chu kỳ 06:00 → 06:00 hôm sau, hỗ trợ sang Ngày mới với seed mới)
  const [dayNumber, setDayNumber] = useState(1);
  const [minuteIndex, setMinuteIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [pinControls, setPinControls] = useState(false);
  const [speedMode, setSpeedMode] = useState<"auto" | number>("auto");
  const [storyChapterIdx, setStoryChapterIdx] = useState<number | null>(null);
  const [showKpiModal, setShowKpiModal] = useState(false);
  const [showTour, setShowTour] = useState(false);

  // Chế độ Focus Mode: khi đang phát (và chưa mở tour/ghim công cụ), tự thụt các thanh UI phụ để nhìn rõ bãi 3D
  const focusPlaying = playing && !pinControls && !showTour && !showKpiModal;

  // Graphics, Camera & Day/Night
  const [presetMode, setPresetMode] = useState<GraphicsPresetMode>("auto");
  const [gfxConfig, setGfxConfig] = useState<GraphicsConfig>({ ...GRAPHICS_PRESETS.medium });
  const [gfxMenuOpen, setGfxMenuOpen] = useState(false);
  const [syncCameras, setSyncCameras] = useState(true);
  const [nightOverride, setNightOverride] = useState<boolean | null>(null);
  const [labelsOn, setLabelsOn] = useState(true);
  const [resetCount, setResetCount] = useState(0);
  const [stats, setStats] = useState<HardwareStats | null>(null);

  // Live Inspect target (lưu id để tự cập nhật sống mỗi phút, không bị đứng dữ liệu cũ!)
  const [pickedTarget, setPickedTarget] = useState<{
    side: "left" | "right";
    kind: "vehicle" | "charger";
    id: string;
  } | null>(null);

  const viewMode = part === "operator" && battleSplit ? "battle" : "single";
  const fracMinuteRef = useRef<number>(0);

  // Tự động chuyển phiên JWT ngầm theo Phần 1 (Cư dân) ↔ Phần 2 (Ban quản lý)
  useEffect(() => {
    void ensureDemoRole(part);
  }, [part]);

  const switchDemoPart = useCallback((next: DemoPart, opts?: { battle?: boolean; openDrawer?: boolean }) => {
    setPart(next);
    if (opts?.battle !== undefined) {
      setBattleSplit(opts.battle);
    } else if (next === "operator") {
      setBattleSplit(true);
    }
    if (opts?.openDrawer !== undefined) {
      setDrawerOpen(opts.openDrawer);
    } else {
      // Phần 1 mặc định mở khung đặt lịch cư dân; Phần 2 mặc định thu gọn để nhìn rộng Battle Mode (bấm Trợ lý AI để mở Copilot)
      setDrawerOpen(next === "resident");
    }
  }, []);

  // Khởi tạo Single-Canvas 3D Engine 1 lần duy nhất
  useEffect(() => {
    const host = canvasHostRef.current;
    if (!host) return;
    const engine = new DualCanvasRenderer(host, "battle", {
      onPick: (side, info) =>
        setPickedTarget(info ? { side, kind: info.kind, id: info.id } : null),
      onStats: (s) => setStats(s),
      onConfigSync: (cfg) => setGfxConfig({ ...cfg }),
    });
    engineRef.current = engine;
    return () => {
      engine.dispose();
      engineRef.current = null;
    };
  }, []);

  // Tải trace nền 9 cổng mặc định (06:00 → 06:00 hôm sau, đủ 24h)
  useEffect(() => {
    let cancelled = false;
    loadBattleTrace("hybrid_evening")
      .then((b) => {
        if (cancelled) return;
        setLoadError(null);
        setBundle(b);
        fracMinuteRef.current = 0;
        setMinuteIndex(0);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err instanceof Error ? err.message : "Lỗi tải trace");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    engineRef.current?.setMode(viewMode);
  }, [viewMode]);

  useEffect(() => {
    engineRef.current?.setSyncCameras(syncCameras);
  }, [syncCameras]);

  useEffect(() => {
    engineRef.current?.setLabelsVisible(labelsOn);
  }, [labelsOn]);

  const demoPersonas = useMemo<DemoSamplePersona[]>(() => {
    if (!bundle) return [];
    return extractDemoPersonas(bundle);
  }, [bundle]);

  const currentFrames = useMemo(() => {
    if (!bundle) return null;
    const raw = getFrameAt(bundle, minuteIndex);
    if (!selectedHeroId) return raw;
    const activePersona = demoPersonas.find((p) => p.bookingId === selectedHeroId);
    const retag = (snap: typeof raw.right) => ({
      ...snap,
      vehicles: snap.vehicles.map((v) => {
        const isSelected = v.bookingId === selectedHeroId;
        return {
          ...v,
          isHero: isSelected,
          displayName:
            isSelected && activePersona
              ? `${activePersona.name.split(" ").slice(-2).join(" ")} · ${v.vehicleModel.split("_")[0]}`
              : v.displayName,
        };
      }),
    });
    return {
      clampedMinute: raw.clampedMinute,
      left: retag(raw.left),
      right: retag(raw.right),
    };
  }, [bundle, minuteIndex, selectedHeroId, demoPersonas]);

  const costSeries = useMemo(() => {
    if (!bundle) return null;
    return {
      left: computeCumulativeCostSeries(bundle.left.frames),
      right: computeCumulativeCostSeries(bundle.right.frames),
    };
  }, [bundle]);

  const liveCostLeft = costSeries && currentFrames ? (costSeries.left[currentFrames.clampedMinute] ?? 0) : 0;
  const liveCostRight = costSeries && currentFrames ? (costSeries.right[currentFrames.clampedMinute] ?? 0) : 0;
  const liveSavePct = liveCostLeft > 0 ? Math.round(((liveCostLeft - liveCostRight) / liveCostLeft) * 100) : 0;

  const activeSnap = currentFrames ? currentFrames.right : null;
  const effectiveNight = nightOverride ?? (activeSnap ? isNightHour(activeSnap.stationNowIso) : false);

  useEffect(() => {
    engineRef.current?.setNight(effectiveNight);
  }, [effectiveNight]);

  // Đẩy snapshot thật vào 3D Engine
  useEffect(() => {
    if (!currentFrames || !engineRef.current) return;
    if (viewMode === "single") {
      engineRef.current.applySnapshots(currentFrames.right);
    } else {
      engineRef.current.applySnapshots(currentFrames.left, currentFrames.right);
    }
  }, [currentFrames, viewMode]);

  // Live Inspect info: tính trực tiếp từ snapshot phút hiện tại (không bao giờ bị dữ liệu cũ!)
  const livePickedInfo: { side: "left" | "right"; info: PickedObjectInfo } | null = useMemo(() => {
    if (!pickedTarget || !currentFrames) return null;
    const snap =
      viewMode === "single" || pickedTarget.side === "right" ? currentFrames.right : currentFrames.left;
    if (pickedTarget.kind === "vehicle") {
      const v = snap.vehicles.find((x) => x.bookingId === pickedTarget.id);
      if (!v) return null;
      return {
        side: pickedTarget.side,
        info: {
          kind: "vehicle",
          id: v.bookingId,
          title: v.displayName,
          subtitle: `${v.vehicleModel.split("_")[0]} · ${snap.policyId} · Hạn ${formatClockFromIso(v.deadlineIso)}`,
          details: [
            `Trạng thái: ${v.physicalState}`,
            `Pin: ${Math.round(v.socNowPct)}% → ${v.socTargetPct}%`,
            `Công suất: ${v.powerKw} kW`,
            `Cổng: ${v.connectorId ?? "Đang xếp hàng"}`,
          ],
        },
      };
    }
    const bays = snap.bays.filter((b) => b.sceneBayId.startsWith(pickedTarget.id));
    if (bays.length === 0) return null;
    return {
      side: pickedTarget.side,
      info: {
        kind: "charger",
        id: pickedTarget.id,
        title: `Trụ sạc ${pickedTarget.id}`,
        subtitle: `${snap.policyId} · Cấu hình S9 (9 cổng)`,
        details: bays.map(
          (b) => `${b.connectorId}: ${b.status} (${b.powerKw}/${b.maxPowerKw} kW) · Xe: ${b.occupiedBookingId ?? "Trống"}`,
        ),
      },
    };
  }, [pickedTarget, currentFrames, viewMode]);

  // Thông báo sự kiện 2 dòng từ StationEvent thật trong 3 phút gần nhất
  const toasts = useMemo<DemoToast[]>(() => {
    if (!bundle || !currentFrames) return [];
    const cur = currentFrames.clampedMinute;
    const from = Math.max(0, cur - 3);
    const out: DemoToast[] = [];
    for (let m = cur; m >= from; m--) {
      const f = bundle.right.frames[m];
      if (!f) continue;
      for (const ev of f.events) {
        const t = eventToToast(ev, f.policyId);
        if (t) out.push(t);
        if (out.length >= 2) return out;
      }
    }
    return out;
  }, [bundle, currentFrames]);

  // Vòng lặp phát lại mượt (hỗ trợ tốc độ Tự động Presentation Mode + thủ công)
  useEffect(() => {
    if (!playing || !bundle) return;
    const maxMin = bundle.left.frames.length - 1;
    let lastTs = performance.now();
    let timerId = 0;

    const tick = () => {
      const now = performance.now();
      const dtSec = Math.min(0.25, (now - lastTs) / 1000);
      lastTs = now;
      const effSpeed =
        speedMode === "auto"
          ? computePresentationMinutesPerSec(bundle, Math.floor(fracMinuteRef.current))
          : speedMode;
      const nextFrac = Math.min(maxMin, fracMinuteRef.current + effSpeed * dtSec);
      fracMinuteRef.current = nextFrac;
      const nextInt = Math.floor(nextFrac);
      setMinuteIndex(nextInt);
      if (nextInt >= maxMin) {
        setPlaying(false);
        return;
      }
      timerId = window.setTimeout(tick, 100);
    };

    timerId = window.setTimeout(tick, 100);
    return () => window.clearTimeout(timerId);
  }, [playing, bundle, speedMode]);

  // Phím tắt Space để Phát / Dừng (tự bật/tắt Focus Mode)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space" || showTour || showKpiModal || !bundle) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON") return;
      e.preventDefault();
      setPlaying((p) => {
        const next = !p;
        if (next) {
          setPinControls(false);
          setGfxMenuOpen(false);
        }
        return next;
      });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showTour, showKpiModal, bundle]);

  const maxMinute = bundle ? bundle.left.frames.length - 1 : 1440;
  const keyEvents = bundle?.right.keyEventMinutes ?? [];
  const tariff = activeSnap ? getTariffBandFromIso(activeSnap.stationNowIso) : null;
  const situationText = activeSnap ? describeStationSituation(activeSnap) : "";

  const seekTo = (min: number) => {
    const clamped = Math.max(0, Math.min(maxMinute, min));
    fracMinuteRef.current = clamped;
    setMinuteIndex(clamped);
  };

  // Điều hướng 4 Chương Thuyết trình
  const goToStoryChapter = (idx: number) => {
    const ch = STORY_CHAPTERS[idx];
    if (!ch) return;
    setStoryChapterIdx(idx);
    switchDemoPart(ch.part, { battle: ch.battle, openDrawer: ch.part === "resident" });
    setNightOverride(null); // Để tự động đồng bộ Ngày/Đêm theo giờ của chương
    seekTo(ch.minute);
    engineRef.current?.applyPreset(ch.camera);
    setPlaying(true);
  };

  // Toggle Sự Cố trực tiếp vào Python Simulator: tự động kèm mốc khôi phục (auto-restore) sau thời lượng cố định
  const toggleLiveTrigger = async (
    kind: "power_150" | "power_100" | "fault_dc" | "fault_ac" | "urgent_car",
  ) => {
    const wasPlaying = playing;
    setPlaying(false);
    setTriggerNeedsAuth(false);

    const endAt = (dur: number) => Math.min(maxMinute - 1, minuteIndex + dur);
    const isWindowActive = (w: { start: number; end: number } | null) =>
      w !== null && minuteIndex >= w.start && minuteIndex < w.end;

    const nextTriggers = { ...activeTriggers };
    if (kind === "power_150") {
      nextTriggers.powerDrop150 = isWindowActive(activeTriggers.powerDrop150)
        ? null
        : { start: minuteIndex, end: endAt(90) };
      if (nextTriggers.powerDrop150) nextTriggers.powerDrop100 = null;
    } else if (kind === "power_100") {
      nextTriggers.powerDrop100 = isWindowActive(activeTriggers.powerDrop100)
        ? null
        : { start: minuteIndex, end: endAt(60) };
      if (nextTriggers.powerDrop100) nextTriggers.powerDrop150 = null;
    } else if (kind === "fault_dc") {
      nextTriggers.faultDc012 = isWindowActive(activeTriggers.faultDc012)
        ? null
        : { start: minuteIndex, end: endAt(60) };
    } else if (kind === "fault_ac") {
      nextTriggers.faultAc011 = isWindowActive(activeTriggers.faultAc011)
        ? null
        : { start: minuteIndex, end: endAt(90) };
    } else if (kind === "urgent_car") {
      nextTriggers.urgentCarAt = activeTriggers.urgentCarAt !== null ? null : minuteIndex;
    }

    const extraIncidents: {
      at_minute: number;
      type: "power_limit_change" | "connector_fault" | "connector_restored";
      connector_id?: "DC-01-2" | "AC-01-1";
      new_power_limit_kw?: number;
    }[] = [];

    if (nextTriggers.powerDrop150) {
      extraIncidents.push(
        { at_minute: nextTriggers.powerDrop150.start, type: "power_limit_change", new_power_limit_kw: 150 },
        { at_minute: nextTriggers.powerDrop150.end, type: "power_limit_change", new_power_limit_kw: 260 },
      );
    }
    if (nextTriggers.powerDrop100) {
      extraIncidents.push(
        { at_minute: nextTriggers.powerDrop100.start, type: "power_limit_change", new_power_limit_kw: 100 },
        { at_minute: nextTriggers.powerDrop100.end, type: "power_limit_change", new_power_limit_kw: 260 },
      );
    }
    if (nextTriggers.faultDc012) {
      extraIncidents.push(
        { at_minute: nextTriggers.faultDc012.start, type: "connector_fault", connector_id: "DC-01-2" },
        { at_minute: nextTriggers.faultDc012.end, type: "connector_restored", connector_id: "DC-01-2" },
      );
    }
    if (nextTriggers.faultAc011) {
      extraIncidents.push(
        { at_minute: nextTriggers.faultAc011.start, type: "connector_fault", connector_id: "AC-01-1" },
        { at_minute: nextTriggers.faultAc011.end, type: "connector_restored", connector_id: "AC-01-1" },
      );
    }

    // Nếu người dùng đã tắt hết toàn bộ sự kiện → nạp lại trace sạch tức thì
    if (extraIncidents.length === 0 && nextTriggers.urgentCarAt === null && dayNumber === 1) {
      setActiveTriggers(nextTriggers);
      setTriggerBusy(true);
      try {
        const clean = await loadBattleTrace("hybrid_evening");
        setBundle(clean);
        setTriggerStatus("Đã tắt sự cố — quay về trạng thái trạm bình thường.");
        if (wasPlaying) setPlaying(true);
      } finally {
        setTriggerBusy(false);
      }
      return;
    }

    setTriggerBusy(true);
    setTriggerStatus("Đang chạy Python Simulator (B0 vs M3b) với cấu hình sự kiện mới…");

    try {
      const updated = await runLiveWhatIfBattle({
        scenarioId: "hybrid_evening",
        seed: bundle?.seed,
        extraIncidents,
        addUrgentDcAtMinute: nextTriggers.urgentCarAt,
      });
      setActiveTriggers(nextTriggers);
      setBundle(updated);
      setTriggerStatus("Đã cập nhật kết quả thật từ Python Simulator (tự khôi phục sau thời lượng sự cố)!");
      setPlaying(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Lỗi kết nối Backend Python.";
      if (msg.includes("Operator") || msg.includes("Vận hành")) {
        setTriggerNeedsAuth(true);
        setTriggerStatus(msg);
      } else if (kind === "power_150" && nextTriggers.powerDrop150) {
        const fallback = await loadBattleTrace("hybrid_power_drop");
        setActiveTriggers(nextTriggers);
        setBundle(fallback);
        setTriggerStatus("Chế độ offline: đã chuyển sang trace Sụt áp lưới xuất sẵn.");
        setPlaying(true);
      } else {
        setTriggerStatus(msg);
      }
    } finally {
      setTriggerBusy(false);
    }
  };

  const handleStartNextDay = async () => {
    if (!bundle) return;
    const nextSeed = bundle.seed + 1;
    setPlaying(false);
    setTriggerBusy(true);
    setTriggerStatus(`Đang sinh Ngày ${dayNumber + 1} (06:00 → 06:00 · seed ${nextSeed}) từ Python Simulator…`);
    try {
      const nextBundle = await runLiveWhatIfBattle({
        scenarioId: "hybrid_evening",
        seed: nextSeed,
      });
      setBundle(nextBundle);
      setDayNumber((d) => d + 1);
      setActiveTriggers({
        powerDrop150: null,
        powerDrop100: null,
        faultDc012: null,
        faultAc011: null,
        urgentCarAt: null,
      });
      engineRef.current?.resetScenes();
      seekTo(0);
      setTriggerStatus(`Đã sang Ngày ${dayNumber + 1} (seed ${nextSeed}) — dữ liệu mới hoàn toàn từ Simulator!`);
      setPinControls(false);
      setPlaying(true);
    } catch (err) {
      setTriggerStatus(
        err instanceof Error
          ? err.message
          : "Cần bật Backend Python và đăng nhập Vận hành để sinh ngày mới với seed mới.",
      );
    } finally {
      setTriggerBusy(false);
    }
  };

  const handleInjectCustomHero = async (hero: CustomHeroBookingPayload) => {
    setPlaying(false);
    setTriggerBusy(true);
    setTriggerStatus("Đang nạp đơn đặt lịch thật của bạn vào Python Simulator (B0 vs M3b)…");
    try {
      const updated = await runLiveWhatIfBattle({
        scenarioId: "hybrid_evening",
        seed: bundle?.seed,
        customHero: hero,
      });
      setBundle(updated);
      setSelectedHeroId("demo-custom-hero");
      engineRef.current?.resetScenes();
      seekTo(Math.max(0, hero.arrival_minute - 5));
      setTriggerStatus("Đã đưa xe thật của bạn lên bãi 3D (mũi tên xanh xoay trên nóc)!");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Không nạp được xe lên 3D.";
      if (msg.includes("Operator") || msg.includes("Vận hành")) {
        setTriggerNeedsAuth(true);
      }
      setTriggerStatus(msg);
      throw err;
    } finally {
      setTriggerBusy(false);
    }
  };

  const handleReset = () => {
    setPlaying(false);
    setStoryChapterIdx(null);
    engineRef.current?.resetScenes();
    seekTo(0);
    setResetCount((c) => c + 1);
  };

  const handleSelectPreset = (next: GraphicsPresetMode) => {
    setPresetMode(next);
    engineRef.current?.setGraphicsPreset(next);
  };

  const updateCustomField = <K extends keyof GraphicsConfig>(key: K, value: GraphicsConfig[K]) => {
    const next = { ...gfxConfig, [key]: value };
    setGfxConfig(next);
    setPresetMode("custom");
    engineRef.current?.setCustomGraphicsConfig(next);
  };

  const handlePreset = (key: CameraPresetKey) => {
    engineRef.current?.applyPreset(key);
  };

  const atEnd = bundle !== null && minuteIndex >= maxMinute;
  const activeChapter = storyChapterIdx !== null ? STORY_CHAPTERS[storyChapterIdx] : null;

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#0d1318] text-[#eef3f5] select-none">
      {/* Khung WebGL duy nhất (Single-Canvas Split-Screen) */}
      <div ref={canvasHostRef} className="absolute inset-0 h-full w-full" />

      {/* Đường chia dọc ở giữa khi bật Battle Mode */}
      {viewMode === "battle" && (
        <div className="pointer-events-none absolute inset-y-0 left-1/2 z-10 w-[2px] -translate-x-1/2 bg-white/30 shadow-[0_0_12px_rgba(0,0,0,0.6)]" />
      )}

      {/* Thanh trên cùng — tự thụt gọn khi đang phát (Focus Mode) */}
      <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex flex-col gap-2 p-3 transition-all duration-300">
        {!focusPlaying ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* Brand + Nhãn nguồn minh bạch */}
          <div className="pointer-events-auto flex items-center gap-3 rounded-xl border border-white/15 bg-[#10171dd9] px-3 py-2 backdrop-blur-md">
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold">
                <span>ChargePilot Experience 3D</span>
                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10.5px] font-bold text-emerald-300">
                  S9 · 9 cổng (3 AC + 6 DC)
                </span>
              </div>
              <p className="text-[11px] text-slate-300">
                Ngày {dayNumber} (06:00 → 06:00) · Trần lưới 260 kW ·{" "}
                {bundle ? (
                  <span>
                    seed {bundle.seed} · hash <code className="text-sky-300">{bundle.left.provenance.workloadHash}</code>
                  </span>
                ) : (
                  <span>Đang tải trace…</span>
                )}
              </p>
            </div>
          </div>

          {/* Luồng Demo 2 phần nối tiếp: Người dùng → Ban quản lý (không cần đổi tài khoản tay) */}
          <div
            data-tour="flow-tabs"
            className="pointer-events-auto flex flex-wrap items-center gap-1 rounded-xl border border-white/15 bg-[#10171dd9] p-1 text-xs backdrop-blur-md"
          >
            <button
              type="button"
              onClick={() => switchDemoPart("resident")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold transition ${
                part === "resident" ? "bg-emerald-500 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              1. Cư dân
            </button>
            <span className="px-0.5 text-slate-500">→</span>
            <button
              type="button"
              onClick={() => switchDemoPart("operator")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold transition ${
                part === "operator" ? "bg-emerald-500 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              2. Ban quản lý
            </button>
            {part === "operator" && (
              <button
                type="button"
                onClick={() => setBattleSplit((b) => !b)}
                className={`rounded-lg px-2 py-1.5 text-[11px] font-semibold ${
                  battleSplit ? "bg-sky-500/25 text-sky-200" : "bg-white/10 text-slate-300 hover:bg-white/20"
                }`}
                title="Chuyển giữa chế độ đối chiếu Battle Mode (B0 vs M3b) và đơn cảnh"
              >
                {battleSplit ? "Battle B0|M3b" : "Đơn cảnh"}
              </button>
            )}
            <button
              type="button"
              data-tour="assistant-btn"
              onClick={() => setDrawerOpen((o) => !o)}
              className={`rounded-lg px-2.5 py-1.5 font-semibold ${
                drawerOpen ? "bg-sky-400 text-slate-950" : "bg-sky-500/20 text-sky-200 hover:bg-sky-500/30"
              }`}
              title={part === "resident" ? "Mở/ẩn Trợ lý đặt lịch Cư dân" : "Mở/ẩn AI-4 Copilot Ban quản lý"}
            >
              🤖 {part === "resident" ? "Trợ lý Cư dân" : "AI-4 Copilot"}
            </button>
            <button
              type="button"
              onClick={() => (storyChapterIdx === null ? goToStoryChapter(0) : setStoryChapterIdx(null))}
              className={`rounded-lg px-2.5 py-1.5 font-semibold ${
                storyChapterIdx !== null
                  ? "bg-amber-400 text-slate-950"
                  : "bg-amber-500/20 text-amber-200 hover:bg-amber-500/30"
              }`}
              title="Chế độ đạo diễn 4 chương dẫn chuyện thuyết trình"
            >
              🎬 Thuyết trình
            </button>
          </div>

          {/* Công cụ: KPI, Đồ hoạ, Ngày/Đêm, Reset, ? */}
          <div
            data-tour="tools-bar"
            className="pointer-events-auto relative flex flex-wrap items-center gap-1.5 rounded-xl border border-white/15 bg-[#10171dd9] p-1.5 text-xs backdrop-blur-md"
          >
            {bundle && (
              <button
                type="button"
                data-tour="kpi-btn"
                onClick={() => setShowKpiModal(true)}
                className={`rounded-lg px-2.5 py-1.5 font-bold ${
                  atEnd ? "bg-emerald-500 text-slate-950" : "bg-sky-500/25 text-sky-200 hover:bg-sky-500/35"
                }`}
                title="Mở bảng đối chiếu KPI MT1–MT6 giữa B0 và M3b"
              >
                📊 KPI MT1–MT6
              </button>
            )}
            {viewMode === "battle" && (
              <button
                type="button"
                onClick={() => setSyncCameras((s) => !s)}
                className={`rounded-lg px-2 py-1.5 font-medium ${
                  syncCameras ? "bg-emerald-500/20 text-emerald-200" : "bg-white/10 text-slate-200"
                }`}
                title="Đồng bộ hoặc mở khoá góc nhìn giữa 2 bãi"
              >
                {syncCameras ? "Cam đồng bộ" : "Cam rời"}
              </button>
            )}
            <button
              type="button"
              onClick={() => setGfxMenuOpen((o) => !o)}
              className={`rounded-lg px-2 py-1.5 font-semibold ${
                gfxMenuOpen ? "bg-amber-500/30 text-amber-200" : "bg-white/10 text-slate-100 hover:bg-white/20"
              }`}
              title="Cài đặt đồ hoạ (Tự động / Thấp / Trung / Cao / Tuỳ chỉnh)"
            >
              ⚙ {presetMode === "auto" ? `Tự động (${stats ? TIER_LABEL[stats.effectiveTier] : "Trung"})` : TIER_LABEL[presetMode]}
            </button>
            <button
              type="button"
              onClick={() => setNightOverride((cur) => !(cur ?? effectiveNight))}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
              title="Chuyển Ngày / Đêm thủ công (mặc định tự động theo giờ)"
            >
              {effectiveNight ? "☀ Ngày" : "🌙 Đêm"}
            </button>
            <button
              type="button"
              onClick={() => setLabelsOn((l) => !l)}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
              title="Ẩn/hiện nhãn trên xe và trụ"
            >
              {labelsOn ? "Ẩn nhãn" : "Nhãn"}
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="rounded-lg bg-rose-500/25 px-2 py-1.5 font-semibold text-rose-200 hover:bg-rose-500/35"
              title="Đặt lại về 06:00 sáng"
            >
              Reset ({resetCount})
            </button>
            {playing && pinControls && (
              <button
                type="button"
                onClick={() => setPinControls(false)}
                className="rounded-lg bg-emerald-500/25 px-2 py-1.5 font-semibold text-emerald-200 hover:bg-emerald-500/35"
                title="Thu gọn lại thanh công cụ về chế độ Focus Mode"
              >
                ▲ Ẩn công cụ
              </button>
            )}
            <button
              type="button"
              data-tour="help-btn"
              onClick={() => setShowTour(true)}
              className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 text-xs font-bold text-white hover:bg-emerald-500 hover:text-slate-950"
              title="Hướng dẫn từng bước"
              aria-label="Hướng dẫn từng bước"
            >
              ?
            </button>

            {gfxMenuOpen && (
              <div className="absolute top-full right-0 z-30 mt-2 w-72 rounded-xl border border-white/20 bg-[#10171df2] p-3 text-xs shadow-2xl backdrop-blur-md">
                <div className="mb-2 flex items-center justify-between">
                  <span className="font-bold text-white">Cài đặt đồ hoạ</span>
                  <button
                    type="button"
                    onClick={() => setGfxMenuOpen(false)}
                    className="rounded bg-white/10 px-1.5 py-0.5 text-[11px] hover:bg-white/20"
                  >
                    Đóng
                  </button>
                </div>
                <div className="mb-3 grid grid-cols-4 gap-1">
                  {(
                    [
                      ["auto", "Tự động"],
                      ["low", "Thấp"],
                      ["medium", "Trung"],
                      ["high", "Cao"],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => handleSelectPreset(key)}
                      className={`rounded-lg py-1.5 text-[11px] font-semibold ${
                        presetMode === key
                          ? "bg-emerald-500 text-slate-950"
                          : "bg-white/10 text-slate-200 hover:bg-white/20"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="space-y-2 border-t border-white/10 pt-2.5 text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-300">Độ phân giải</span>
                    <select
                      value={gfxConfig.pixelRatioCap}
                      onChange={(e) => updateCustomField("pixelRatioCap", Number(e.target.value))}
                      className="rounded bg-[#1a2530] px-2 py-0.5 font-semibold text-white outline-none"
                    >
                      <option value={0.9}>0.9× (Nhẹ)</option>
                      <option value={1.25}>1.25× (Chuẩn)</option>
                      <option value={2.0}>2.0× (Sắc nét)</option>
                    </select>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-300">Đổ bóng (Shadow)</span>
                    <select
                      value={gfxConfig.shadowMapSize}
                      onChange={(e) =>
                        updateCustomField("shadowMapSize", Number(e.target.value) as 0 | 1024 | 2048)
                      }
                      className="rounded bg-[#1a2530] px-2 py-0.5 font-semibold text-white outline-none"
                    >
                      <option value={0}>Tắt</option>
                      <option value={1024}>1024 px</option>
                      <option value={2048}>2048 px</option>
                    </select>
                  </div>
                  <label className="flex cursor-pointer items-center justify-between">
                    <span className="text-slate-300">Bóng đổ cây cối</span>
                    <input
                      type="checkbox"
                      checked={gfxConfig.treeShadows}
                      disabled={gfxConfig.shadowMapSize === 0}
                      onChange={(e) => updateCustomField("treeShadows", e.target.checked)}
                    />
                  </label>
                  <label className="flex cursor-pointer items-center justify-between">
                    <span className="text-slate-300">Độ nổi bề mặt (Bump Map)</span>
                    <input
                      type="checkbox"
                      checked={gfxConfig.bumpMaps}
                      onChange={(e) => updateCustomField("bumpMaps", e.target.checked)}
                    />
                  </label>
                  <label className="flex cursor-pointer items-center justify-between">
                    <span className="text-slate-300">Bầu trời Sky ban ngày</span>
                    <input
                      type="checkbox"
                      checked={gfxConfig.skyDome}
                      onChange={(e) => updateCustomField("skyDome", e.target.checked)}
                    />
                  </label>
                  <label className="flex cursor-pointer items-center justify-between">
                    <span className="text-slate-300">Đèn đường ban đêm</span>
                    <input
                      type="checkbox"
                      checked={gfxConfig.nightStreetlights}
                      onChange={(e) => updateCustomField("nightStreetlights", e.target.checked)}
                    />
                  </label>
                </div>
              </div>
            )}
          </div>
        </div>
        ) : (
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setPinControls(true)}
              className="pointer-events-auto rounded-full border border-white/20 bg-[#10171dd9] px-3 py-1 text-[11px] font-semibold text-slate-200 backdrop-blur-md hover:bg-white/20"
              title="Hiện lại thanh công cụ trong khi đang phát"
            >
              ⚙ Hiện công cụ
            </button>
          </div>
        )}

        {/* Hàng HUD tải lưới + Giải thích trạng thái trạm tức thời */}
        {currentFrames && (
          <div className={`grid gap-3 ${viewMode === "battle" ? "grid-cols-2" : "grid-cols-1 max-w-2xl"}`}>
            {viewMode === "battle" ? (
              <>
                <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/30 bg-[#10171dd6] px-3 py-2 text-xs backdrop-blur-md">
                  <div>
                    <span className="font-bold text-amber-300">{currentFrames.left.policyId} (FCFS)</span>
                    <span className="ml-2 text-slate-200">
                      Lưới: <b>{currentFrames.left.gridInputKw}</b> / {currentFrames.left.gridInputLimitKw} kW (
                      {currentFrames.left.utilizationPct}%)
                    </span>
                    <span className="ml-2 font-mono text-[11px] text-amber-200">
                      · Tiền điện: <b>{liveCostLeft.toLocaleString("vi-VN")}đ</b>
                    </span>
                  </div>
                  <span className="rounded bg-white/10 px-2 py-0.5 text-[11px]">
                    Chờ: <b>{currentFrames.left.queueBookingIds.length}</b> xe
                  </span>
                </div>
                <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/35 bg-[#10171dd6] px-3 py-2 text-xs backdrop-blur-md">
                  <div>
                    <span className="font-bold text-emerald-300">{currentFrames.right.policyId} (ChargePilot)</span>
                    <span className="ml-2 text-slate-200">
                      Lưới: <b>{currentFrames.right.gridInputKw}</b> / {currentFrames.right.gridInputLimitKw} kW (
                      {currentFrames.right.utilizationPct}%)
                    </span>
                    <span className="ml-2 font-mono text-[11px] text-emerald-200">
                      · Tiền điện: <b>{liveCostRight.toLocaleString("vi-VN")}đ</b>
                      {liveSavePct > 0 && (
                        <span className="ml-1 rounded bg-emerald-500/25 px-1 py-0.5 text-[10px] font-bold text-emerald-200">
                          -{liveSavePct}%
                        </span>
                      )}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] text-emerald-200">
                      Chờ: <b>{currentFrames.right.queueBookingIds.length}</b> xe
                    </span>
                    {stats && (
                      <span className="font-mono text-[10.5px] text-slate-300">
                        <b className={stats.fps >= 30 ? "text-emerald-300" : "text-amber-300"}>{stats.fps} FPS</b>
                      </span>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/30 bg-[#10171dd6] px-3 py-2 text-xs backdrop-blur-md">
                <div>
                  <span className="font-bold text-emerald-300">{currentFrames.right.policyId}</span>
                  <span className="ml-2 text-slate-200">
                    Lưới: <b>{currentFrames.right.gridInputKw}</b> / {currentFrames.right.gridInputLimitKw} kW
                  </span>
                  <span className="ml-2 text-slate-300">· {situationText}</span>
                </div>
                {stats && (
                  <span className="font-mono text-[11px] text-slate-300">
                    <b className={stats.fps >= 30 ? "text-emerald-300" : "text-amber-300"}>{stats.fps} FPS</b>
                  </span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Story Card của Đạo diễn 4 Chương (chỉ hiện khi bấm 🎬 Thuyết trình) */}
        {activeChapter && (
          <div className="pointer-events-auto mx-auto flex max-w-2xl items-center justify-between gap-4 rounded-xl border border-amber-400/45 bg-[#141c24ee] px-4 py-2.5 text-xs shadow-2xl backdrop-blur-md">
            <div>
              <div className="font-bold text-amber-300">{activeChapter.title}</div>
              <p className="mt-0.5 text-[11.5px] text-slate-200">{activeChapter.narrative}</p>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              {storyChapterIdx! > 0 && (
                <button
                  type="button"
                  onClick={() => goToStoryChapter(storyChapterIdx! - 1)}
                  className="rounded-lg bg-white/10 px-2.5 py-1.5 font-semibold hover:bg-white/20"
                >
                  ← Trước
                </button>
              )}
              {storyChapterIdx! < STORY_CHAPTERS.length - 1 ? (
                <button
                  type="button"
                  onClick={() => goToStoryChapter(storyChapterIdx! + 1)}
                  className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-emerald-400"
                >
                  Tiếp theo →
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowKpiModal(true)}
                  className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-emerald-400"
                >
                  Mở KPI MT1–MT6
                </button>
              )}
              <button
                type="button"
                onClick={() => setStoryChapterIdx(null)}
                className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
                title="Thoát chế độ thuyết trình"
              >
                ×
              </button>
            </div>
          </div>
        )}

        {/* Thẻ kết thúc chu kỳ 24h: xem KPI hoặc sang Ngày mới với seed mới từ Python Simulator */}
        {atEnd && bundle && !activeChapter && (
          <div className="pointer-events-auto mx-auto flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-400/50 bg-[#0f171ef2] px-4 py-2.5 text-xs shadow-2xl backdrop-blur-md">
            <div>
              <div className="font-bold text-emerald-300">
                🌅 Kết thúc Ngày {dayNumber} (06:00 → 06:00 · seed {bundle.seed})
              </div>
              <p className="text-[11px] text-slate-300">
                Xem đối chiếu KPI MT1–MT6 hoặc sinh ngày mô phỏng mới hoàn toàn (seed {bundle.seed + 1}) để tránh lặp lại.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowKpiModal(true)}
                className="rounded-lg bg-sky-500/25 px-3 py-1.5 font-bold text-sky-200 hover:bg-sky-500/35"
              >
                📊 Xem KPI MT1–MT6
              </button>
              <button
                type="button"
                disabled={triggerBusy}
                onClick={handleStartNextDay}
                className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
              >
                {triggerBusy ? "Đang sinh ngày mới…" : `⏭ Sang Ngày ${dayNumber + 1} (seed ${bundle.seed + 1})`}
              </button>
            </div>
          </div>
        )}

        {/* Thông báo sự kiện 2 dòng từ StationEvent thật */}
        {toasts.length > 0 && !activeChapter && (
          <div className="pointer-events-none mx-auto flex max-w-md flex-col gap-1.5">
            {toasts.map((t) => (
              <div
                key={t.id}
                className={`rounded-xl border px-3.5 py-2 text-xs shadow-xl backdrop-blur-md ${
                  t.tone === "fault"
                    ? "border-rose-400/50 bg-rose-950/85 text-rose-100"
                    : t.tone === "warn"
                      ? "border-amber-400/50 bg-amber-950/85 text-amber-100"
                      : "border-emerald-400/40 bg-emerald-950/85 text-emerald-100"
                }`}
              >
                <div className="font-bold">{t.title}</div>
                <div className="text-[11px] opacity-90">{t.detail}</div>
              </div>
            ))}
          </div>
        )}

        {loadError && (
          <div className="pointer-events-auto mx-auto rounded-xl border border-rose-400/50 bg-rose-950/90 px-4 py-2 text-xs text-rose-200">
            Lỗi tải trace simulator: {loadError}
          </div>
        )}
      </div>

      {/* Khung Trợ lý AI thật (tự ẩn khi đang Focus Mode để không che bãi 3D) */}
      {drawerOpen && !focusPlaying && (
        <div className="pointer-events-none absolute top-24 right-3 z-20">
          <DemoAssistantDrawer
            role={part}
            snapshot={activeSnap}
            personas={demoPersonas}
            selectedHeroBookingId={selectedHeroId}
            onSelectPersona={(p) => setSelectedHeroId(p.bookingId)}
            onJumpToMinute={(m) => seekTo(m)}
            onInjectCustomHero={handleInjectCustomHero}
            onClose={() => setDrawerOpen(false)}
            onSwitchPart={(next) => switchDemoPart(next)}
          />
        </div>
      )}

      {/* Thẻ Inspect TỰ CẬP NHẬT LIVE theo từng phút */}
      {livePickedInfo && (
        <div className="pointer-events-auto absolute bottom-32 left-3 z-20 max-w-sm rounded-xl border border-sky-400/40 bg-[#10171de8] p-3 text-xs shadow-xl backdrop-blur-md">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold tracking-wider text-sky-300 uppercase">
                {viewMode === "battle"
                  ? livePickedInfo.side === "left"
                    ? "Bên trái (B0)"
                    : "Bên phải (M3b)"
                  : "Cảnh 3D"}{" "}
                · {livePickedInfo.info.kind} (Live)
              </div>
              <h2 className="mt-0.5 text-sm font-bold">{livePickedInfo.info.title}</h2>
              <p className="text-[11px] text-slate-300">{livePickedInfo.info.subtitle}</p>
            </div>
            <button
              type="button"
              onClick={() => setPickedTarget(null)}
              className="rounded bg-white/10 px-2 py-0.5 text-sm hover:bg-white/20"
            >
              ×
            </button>
          </div>
          <ul className="mt-2 space-y-1 text-[11px] text-slate-200">
            {livePickedInfo.info.details.map((line) => (
              <li key={line}>• {line}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Thanh điều khiển đáy: căn thoáng khỏi logo N góc trái; tự rút gọn thành 1 dòng khi đang phát */}
      <div
        className={`pointer-events-none absolute inset-x-0 bottom-0 z-20 flex flex-wrap items-end gap-2 p-3 pl-14 transition-all duration-300 ${
          focusPlaying ? "justify-center" : "justify-between"
        }`}
      >
        <div
          className={`pointer-events-auto flex w-full flex-col gap-2 rounded-xl border border-white/15 bg-[#10171de6] backdrop-blur-md transition-all duration-300 ${
            focusPlaying ? "max-w-4xl px-3 py-2" : "max-w-4xl p-3"
          }`}
        >
          {/* Hàng 1: Nút Toggle Sự Cố (luôn giữ hiển thị cả khi đang phát để bấm trực tiếp; tự khôi phục sau thời lượng) */}
          <div data-tour="trigger-bar" className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="text-[11px] font-semibold text-slate-400">Sự cố:</span>
              {(() => {
                const on150 =
                  activeTriggers.powerDrop150 !== null &&
                  minuteIndex >= activeTriggers.powerDrop150.start &&
                  minuteIndex < activeTriggers.powerDrop150.end;
                const on100 =
                  activeTriggers.powerDrop100 !== null &&
                  minuteIndex >= activeTriggers.powerDrop100.start &&
                  minuteIndex < activeTriggers.powerDrop100.end;
                const onDc =
                  activeTriggers.faultDc012 !== null &&
                  minuteIndex >= activeTriggers.faultDc012.start &&
                  minuteIndex < activeTriggers.faultDc012.end;
                const onAc =
                  activeTriggers.faultAc011 !== null &&
                  minuteIndex >= activeTriggers.faultAc011.start &&
                  minuteIndex < activeTriggers.faultAc011.end;
                const onUrg = activeTriggers.urgentCarAt !== null;
                return (
                  <>
                    <button
                      type="button"
                      disabled={triggerBusy}
                      onClick={() => toggleLiveTrigger("power_150")}
                      className={`rounded-lg px-2 py-1 font-semibold transition ${
                        on150
                          ? "bg-amber-400 text-slate-950 shadow-[0_0_12px_rgba(251,191,36,0.5)]"
                          : "bg-amber-500/20 text-amber-200 hover:bg-amber-500/35"
                      } disabled:opacity-40`}
                      title="Bật/tắt giảm trần lưới 260 → 150 kW trong 90 phút rồi tự khôi phục"
                    >
                      ⚡ Sụt 150 kW (90p)
                    </button>
                    <button
                      type="button"
                      disabled={triggerBusy}
                      onClick={() => toggleLiveTrigger("power_100")}
                      className={`rounded-lg px-2 py-1 font-semibold transition ${
                        on100
                          ? "bg-orange-400 text-slate-950 shadow-[0_0_12px_rgba(251,146,60,0.5)]"
                          : "bg-orange-500/20 text-orange-200 hover:bg-orange-500/35"
                      } disabled:opacity-40`}
                      title="Bật/tắt cắt tải khẩn cấp xuống 100 kW trong 60 phút rồi tự khôi phục"
                    >
                      🔥 Cắt tải 100 kW (60p)
                    </button>
                    <button
                      type="button"
                      disabled={triggerBusy}
                      onClick={() => toggleLiveTrigger("fault_dc")}
                      className={`rounded-lg px-2 py-1 font-semibold transition ${
                        onDc
                          ? "bg-rose-400 text-slate-950 shadow-[0_0_12px_rgba(251,113,133,0.5)]"
                          : "bg-rose-500/20 text-rose-200 hover:bg-rose-500/35"
                      } disabled:opacity-40`}
                      title="Bật/tắt lỗi trụ nhanh DC-01-2 trong 60 phút rồi tự khôi phục"
                    >
                      🚨 Hỏng DC-01-2 (60p)
                    </button>
                    <button
                      type="button"
                      disabled={triggerBusy}
                      onClick={() => toggleLiveTrigger("fault_ac")}
                      className={`rounded-lg px-2 py-1 font-semibold transition ${
                        onAc
                          ? "bg-fuchsia-400 text-slate-950 shadow-[0_0_12px_rgba(232,121,249,0.5)]"
                          : "bg-fuchsia-500/20 text-fuchsia-200 hover:bg-fuchsia-500/35"
                      } disabled:opacity-40`}
                      title="Bật/tắt lỗi trụ AC-01-1 trong 90 phút rồi tự khôi phục"
                    >
                      ⚠️ Hỏng AC-01-1 (90p)
                    </button>
                    <button
                      type="button"
                      disabled={triggerBusy}
                      onClick={() => toggleLiveTrigger("urgent_car")}
                      className={`rounded-lg px-2 py-1 font-semibold transition ${
                        onUrg
                          ? "bg-sky-400 text-slate-950 shadow-[0_0_12px_rgba(56,189,248,0.5)]"
                          : "bg-sky-500/20 text-sky-200 hover:bg-sky-500/35"
                      } disabled:opacity-40`}
                      title="Bật/tắt thêm 1 xe VF8 sạc nhanh gấp (20% → 80% trong 90 phút)"
                    >
                      ➕ Xe gấp
                    </button>
                  </>
                );
              })()}
            </div>

            {/* Đồng hồ + Khung giá EVN */}
            <div className="flex items-center gap-2 font-mono text-xs">
              <span className="font-bold text-white">
                {activeSnap ? formatClockFromIso(activeSnap.stationNowIso) : "--:--"}
              </span>
              {tariff && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-sans font-semibold ${
                    tariff.tone === "offpeak"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : tariff.tone === "peak"
                        ? "bg-rose-500/20 text-rose-300"
                        : "bg-amber-500/20 text-amber-200"
                  }`}
                >
                  {tariff.label} · {tariff.priceVnd.toLocaleString("vi-VN")}đ
                </span>
              )}
            </div>
          </div>

          {triggerStatus && (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-sky-300">
              <span>{triggerStatus}</span>
              {triggerNeedsAuth && (
                <button
                  type="button"
                  onClick={() => {
                    setTriggerNeedsAuth(false);
                    setPinControls(true);
                    switchDemoPart("operator", { openDrawer: true });
                  }}
                  className="rounded-md bg-emerald-500 px-2 py-0.5 text-[10.5px] font-bold text-slate-950 hover:bg-emerald-400"
                >
                  Kết nối Operator ngay →
                </button>
              )}
            </div>
          )}

          {/* Hàng 2: Phát / Dừng / Nhảy sự kiện / Tốc độ + Thanh tua */}
          <div data-tour="timeline-bar" className="flex flex-wrap items-center gap-1.5 text-xs">
            <button
              type="button"
              onClick={() => {
                if (atEnd) seekTo(0);
                setPlaying((p) => {
                  const next = !p;
                  if (next) {
                    setPinControls(false);
                    setGfxMenuOpen(false);
                  }
                  return next;
                });
              }}
              disabled={!bundle}
              className="rounded-lg bg-emerald-500 px-3 py-1 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
            >
              {playing ? "⏸ Dừng" : atEnd ? "↻ Phát lại" : "▶ Phát"}
            </button>
            <button
              type="button"
              onClick={() => {
                const prev = findPrevKeyEventMinute(keyEvents, minuteIndex);
                if (prev !== null) seekTo(prev);
              }}
              className="rounded-lg bg-white/10 px-2 py-1 hover:bg-white/20"
              title="Sự kiện trước"
            >
              ⏮
            </button>
            <button
              type="button"
              onClick={() => {
                const next = findNextKeyEventMinute(keyEvents, minuteIndex);
                if (next !== null) seekTo(next);
              }}
              className="rounded-lg bg-white/10 px-2.5 py-1 font-semibold hover:bg-white/20"
              title="Nhảy tới mốc sự kiện tiếp theo"
            >
              ⏭ Sự kiện kế
            </button>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setSpeedMode("auto")}
                className={`rounded px-2 py-1 text-[11px] font-semibold ${
                  speedMode === "auto" ? "bg-emerald-400 text-slate-950" : "bg-white/10 text-slate-200 hover:bg-white/20"
                }`}
                title="Tự động chạy chậm ở cao điểm/sự cố và lướt nhanh lúc vắng xe"
              >
                Tự động
              </button>
              {[4, 12, 30, 60].map((spd) => (
                <button
                  key={spd}
                  type="button"
                  onClick={() => setSpeedMode(spd)}
                  className={`rounded px-2 py-1 font-mono text-[11px] ${
                    speedMode === spd ? "bg-sky-500 font-bold text-slate-950" : "bg-white/10 text-slate-200"
                  }`}
                >
                  {spd}p/s
                </button>
              ))}
            </div>
            <input
              type="range"
              min={0}
              max={maxMinute}
              value={minuteIndex}
              onChange={(e) => seekTo(Number(e.target.value))}
              className="ml-1 h-2 min-w-[140px] flex-1 cursor-pointer accent-emerald-400"
              aria-label="Thanh tua thời gian mô phỏng"
            />
            {focusPlaying && (
              <span className="ml-1 font-mono text-xs font-bold text-white">
                {activeSnap ? formatClockFromIso(activeSnap.stationNowIso) : "--:--"}
              </span>
            )}
          </div>
        </div>

        {/* Camera Presets (ẩn khi đang phát Focus Mode để không rối tầm nhìn) */}
        {!focusPlaying && (
        <div className="pointer-events-auto flex gap-1 rounded-xl border border-white/15 bg-[#10171de0] p-1.5 text-xs backdrop-blur-md">
          {(
            [
              ["aerial", "Toàn cảnh"],
              ["top", "Từ trên"],
              ["ac", "Khu AC"],
              ["dc", "Khu DC"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => handlePreset(key)}
              className="rounded-lg px-2.5 py-1.5 font-medium text-slate-200 hover:bg-white/15"
            >
              {label}
            </button>
          ))}
        </div>
        )}
      </div>

      {showKpiModal && bundle && <BattleKpiModal bundle={bundle} onClose={() => setShowKpiModal(false)} />}
      <DemoSpotlightTour open={showTour} steps={TOUR_STEPS} onClose={() => setShowTour(false)} />
    </div>
  );
}
