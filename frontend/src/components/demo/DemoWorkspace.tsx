"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BattleKpiModal } from "@/components/demo/BattleKpiModal";
import { BattleModeModal } from "@/components/demo/BattleModeModal";
import { DemoAssistantDrawer } from "@/components/demo/DemoAssistantDrawer";
import { useLiveClockStatus } from "@/lib/demo/useLiveClockStatus";
import { DemoSceneViewport } from "@/components/demo/DemoSceneViewport";
import { DemoSpotlightTour, type TourStep } from "@/components/demo/DemoSpotlightTour";
import { ApiError } from "@/lib/api/errors";
import type {
  CameraPresetKey,
  DualCanvasRenderer,
  GraphicsPresetMode,
  HardwareStats,
} from "@/components/demo/engine/DualCanvasRenderer";
import { GRAPHICS_PRESETS, type GraphicsConfig, type GraphicsTier } from "@/components/demo/engine/StationScene3D";
import { resolveSceneLayout, type SceneLayout } from "@/components/demo/engine/sceneLayout";
import type {
  BattleComparisonBundle,
  DemoKeyEvent,
  DemoReplaySpecDto,
  DemoScheduledIncident,
  DemoVehicleSpecDto,
  DemoWorldSnapshot,
} from "@/lib/demo/contract";
import { clearDemoRoleIfCurrent, getDemoRoleSession, useDemoRoleSession } from "@/lib/demo/demoSessionStore";
import { DemoLiveAdapter, injectLiveDemoIncident } from "@/lib/demo/liveAdapter";
import {
  computePresentationSpeed,
  DEMO_SCENARIOS,
  describeStationSituation,
  enrichFrameWithFacts,
  eventToToast,
  findNextKeyEventMinute,
  findPrevKeyEventMinute,
  formatStationClock,
  formatStationDateTime,
  formatTariffBand,
  getBundleKeyEvents,
  getFrameAt,
  getOfficialCumulativeCost,
  isStationNightHour,
  loadStaticBattleTrace,
  requestRecomputedReplay,
  STORY_CHAPTERS,
  type DemoScenarioOption,
  type DemoToast,
} from "@/lib/demo/replayAdapter";

import type { SocketStatus } from "@/lib/ws/client";

type DemoPart = "resident" | "operator";

const TOUR_STEPS: readonly TourStep[] = [
  {
    id: "flow",
    target: "flow-tabs",
    title: "Luồng demo 2 phần & Battle B0 vs M3a",
    description:
      "Chuyển giữa góc nhìn Cư dân (Hero Persona) và Ban quản lý (Battle Mode B0 vs M3a trên cùng workload & sự cố). Mọi số liệu đều xuất từ Python simulator.",
  },
  {
    id: "scenarios",
    target: "scenario-bar",
    title: "Chọn kịch bản hoặc chạy lại có sự cố",
    description:
      "Chế độ offline đổi tức thì giữa Cao điểm tối và Sụt nguồn & lỗi đầu nối. Khi kết nối backend demo với tài khoản Operator, bạn có thể bật/tắt sự cố hoặc thêm xe gấp mà vẫn giữ nguyên Hero.",
  },
  {
    id: "timeline",
    target: "timeline-bar",
    title: "Điều khiển 24h (12:00 → 12:00) & Thuyết trình",
    description:
      "Phát/Dừng, đổi tốc độ tự động (tự dừng ngắn tại các mốc sự kiện chính), nhảy tới sự kiện kế tiếp (⏭) hoặc tua bất kỳ phút nào. Click trực tiếp lên xe/trụ để xem thông số.",
    showLedLegend: true,
  },
  {
    id: "kpi",
    target: "kpi-btn",
    title: "Bảng đối chiếu KPI MT1–MT6",
    description:
      "Hiển thị đầy đủ MT1–MT6, công suất đỉnh đầu ra, độ lệch chi phí/đúng hạn thật và nhãn nguồn/biểu giá giả định.",
  },
];

const TIER_LABEL: Record<GraphicsTier | "custom", string> = {
  low: "Thấp",
  medium: "Trung",
  high: "Cao",
  custom: "Tuỳ chỉnh",
};

const EMPTY_LAYOUT = resolveSceneLayout([]);

function layoutSignature(layout: SceneLayout): string {
  return [...layout.byConnector.values()]
    .map((b) => `${b.connectorId}:${b.sceneBayId}:${b.cabinetId}:${b.maxPowerKw}`)
    .sort()
    .join("|");
}

function defaultSpec(scenarioId: DemoScenarioOption["id"] = "hybrid_evening"): DemoReplaySpecDto {
  return {
    scenario_id: scenarioId,
    seed: 42,
    revision: 0,
    incidents: null,
    urgent_minutes: [],
    hero_override: null,
  };
}

function isIncidentEqual(a: DemoScheduledIncident, b: DemoScheduledIncident): boolean {
  return (
    a.at_minute === b.at_minute &&
    a.type === b.type &&
    (a.connector_id ?? null) === (b.connector_id ?? null) &&
    (a.new_power_limit_kw ?? null) === (b.new_power_limit_kw ?? null)
  );
}

export interface DemoWorkspaceProps {
  /** Cho phép unit test hoặc G4/G5 truyền token Operator từ RAM store mà không dùng sessionStorage. */
  initialOperatorToken?: string | null;
}

export function DemoWorkspace({ initialOperatorToken = null }: DemoWorkspaceProps = {}) {
  const engineRef = useRef<DualCanvasRenderer | null>(null);
  const fracMinuteRef = useRef(0);
  const requestSeqRef = useRef(0);
  const activeAbortRef = useRef<AbortController | null>(null);
  const liveIncidentAbortRef = useRef<AbortController | null>(null);
  const pausedKeysRef = useRef<Set<number>>(new Set());

  const [part, setPart] = useState<DemoPart>("operator");
  const [sourceMode, setSourceMode] = useState<"replay" | "live">("replay");
  const [battleSplit, setBattleSplit] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  type AppliedReplay = { spec: DemoReplaySpecDto; bundle: BattleComparisonBundle; layout: SceneLayout; owner?: number };
  const [replays, setReplays] = useState<{ active: AppliedReplay | null; anonymous: AppliedReplay | null }>({ active: null, anonymous: null });
  const [pendingHero, setPendingHero] = useState<{ hero: DemoVehicleSpecDto; owner: number } | null>(null);
  const [liveAttemptId, setLiveAttemptId] = useState(0);
  const [liveState, setLiveState] = useState<{
    attemptId: number;
    generation: number;
    snapshot: DemoWorldSnapshot | null;
    layout: SceneLayout;
    socketStatus: SocketStatus;
    actionReady: boolean;
  } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingInitial, setLoadingInitial] = useState(true);

  const operatorSession = useDemoRoleSession("operator");
  const residentGeneration = useDemoRoleSession("resident")?.generation;
  const activeReplay = replays.active?.owner !== undefined && replays.active.owner !== residentGeneration ? replays.anonymous : replays.active;
  const spec = activeReplay?.spec ?? defaultSpec("hybrid_evening");
  const bundle = activeReplay?.bundle ?? null;
  const bundleLayout = activeReplay?.layout ?? EMPTY_LAYOUT;
  const selectedHero = pendingHero?.owner === residentGeneration ? pendingHero?.hero ?? null : null;
  const operatorToken = initialOperatorToken ?? operatorSession?.token ?? null;
  const [triggerBusy, setTriggerBusy] = useState(false);
  const [triggerStatus, setTriggerStatus] = useState<string | null>(null);
  const [triggerError, setTriggerError] = useState<string | null>(null);
  const [interactionBusy, setInteractionBusy] = useState(false);

  const [minuteIndex, setMinuteIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [presentationMode, setPresentationMode] = useState(true);
  const [pausedBanner, setPausedBanner] = useState<DemoKeyEvent | null>(null);
  const [speedMode, setSpeedMode] = useState<"auto" | number>("auto");
  const [storyChapterIdx, setStoryChapterIdx] = useState<number | null>(null);
  const [showKpiModal, setShowKpiModal] = useState(false);
  const [battleModalOwner, setBattleModalOwner] = useState<{ generation: number; attemptId: number } | null>(null);
  const [showTour, setShowTour] = useState(false);

  const [presetMode, setPresetMode] = useState<GraphicsPresetMode>("auto");
  const [gfxConfig, setGfxConfig] = useState<GraphicsConfig>({ ...GRAPHICS_PRESETS.medium });
  const [gfxMenuOpen, setGfxMenuOpen] = useState(false);
  const [syncCameras, setSyncCameras] = useState(true);
  const [nightOverride, setNightOverride] = useState<boolean | null>(null);
  const [labelsOn, setLabelsOn] = useState(true);
  const [resetCount, setResetCount] = useState(0);
  const [stats, setStats] = useState<HardwareStats | null>(null);
  const [pickedTarget, setPickedTarget] = useState<{
    side: "left" | "right";
    kind: "vehicle" | "charger";
    id: string;
  } | null>(null);

  const operatorGeneration = operatorSession?.generation;
  const currentLive =
    sourceMode === "live" &&
    operatorGeneration !== undefined &&
    liveState !== null &&
    liveState.attemptId === liveAttemptId &&
    liveState.generation === operatorGeneration
      ? liveState
      : null;
  const displayLiveSnapshot = currentLive?.snapshot ?? null;
  const liveActionReady = Boolean(
    currentLive &&
      currentLive.actionReady &&
      currentLive.socketStatus === "open" &&
      currentLive.snapshot !== null,
  );
  const canOpenBattle =
    sourceMode === "live" &&
    part === "operator" &&
    operatorGeneration !== undefined &&
    liveActionReady &&
    !interactionBusy;
  const showBattleModal =
    battleModalOwner !== null &&
    sourceMode === "live" &&
    part === "operator" &&
    operatorGeneration !== undefined &&
    battleModalOwner.generation === operatorGeneration &&
    battleModalOwner.attemptId === liveAttemptId &&
    liveActionReady;
  const liveClock = useLiveClockStatus(liveActionReady, operatorGeneration);
  const liveNeedsAuth = operatorGeneration === undefined ||
    currentLive?.socketStatus === "unauthorized" || currentLive?.socketStatus === "forbidden";
  const liveDisconnected = currentLive?.socketStatus === "closed" || currentLive?.socketStatus === "not_implemented";
  const liveSourceLabel = liveNeedsAuth
    ? "LIVE · Cần đăng nhập Operator"
    : liveDisconnected
      ? "LIVE · Mất kết nối"
      : currentLive?.socketStatus === "reconnecting"
        ? "LIVE · Đang kết nối lại WS"
        : "Đang xác thực và đồng bộ LIVE…";
  const sampleStory = sourceMode === "replay" && bundle?.left.frames[0].sourceKind === "replay";
  const viewMode = sourceMode === "live" ? "single" : part === "operator" && battleSplit ? "battle" : "single";
  const activeLayout = sourceMode === "live" ? (displayLiveSnapshot ? currentLive!.layout : EMPTY_LAYOUT) : bundleLayout;

  // Vòng đời LiveAdapter khi bật chế độ LIVE (Operator RAM JWT trên backend local biệt lập)
  useEffect(() => {
    if (sourceMode !== "live" || operatorGeneration === undefined) return;
    let active = true;
    const attempt = liveAttemptId;
    const generation = operatorGeneration;
    let socketStatus: SocketStatus = "connecting";
    let ready = false;
    let latest: { snapshot: DemoWorldSnapshot; layout: SceneLayout } | null = null;
    const publish = () => {
      const verified = ready ? latest : null;
      const status = socketStatus;
      setLiveState((prev) => {
        const sameAttempt = prev?.attemptId === attempt && prev.generation === generation;
        const previousLayout = sameAttempt ? prev.layout : EMPTY_LAYOUT;
        return {
          attemptId: attempt,
          generation,
          snapshot: verified?.snapshot ?? (sameAttempt ? prev.snapshot : null),
          layout: verified && layoutSignature(previousLayout) !== layoutSignature(verified.layout)
            ? verified.layout
            : previousLayout,
          socketStatus: status,
          actionReady: verified !== null,
        };
      });
    };
    const adapter = new DemoLiveAdapter({
      onSnapshot: (snap, nextLayout) => {
        if (!active) return;
        latest = { snapshot: snap, layout: nextLayout };
        if (ready) {
          publish();
          setTriggerError(null);
        }
      },
      onReady: (nextReady) => {
        if (!active) return;
        ready = nextReady;
        if (!ready) {
          liveIncidentAbortRef.current?.abort();
          setBattleModalOwner(null);
        }
        if (ready) setTriggerError(null);
        publish();
      },
      onStatus: (status) => {
        if (!active) return;
        socketStatus = status;
        if (status !== "open") {
          ready = false;
          liveIncidentAbortRef.current?.abort();
          setBattleModalOwner(null);
          setTriggerStatus(null);
        }
        publish();
      },
      onError: (msg) => {
        if (active) setTriggerError(msg);
      },
    });
    void adapter.start().catch((error: unknown) => {
      if (!active) return;
      setTriggerError(error instanceof Error ? error.message : "Không mở được trạm LIVE.");
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        clearDemoRoleIfCurrent("operator", generation);
      }
      socketStatus = "closed";
      ready = false;
      setBattleModalOwner(null);
      publish();
      adapter.stop();
    });
    return () => {
      active = false;
      adapter.stop();
      liveIncidentAbortRef.current?.abort();
    };
  }, [sourceMode, operatorGeneration, liveAttemptId]);

  const applyValidatedResult = useCallback(
    (next: { bundle: BattleComparisonBundle; layout: SceneLayout }, spec: DemoReplaySpecDto, resetPlayback: boolean, owner?: number) => {
      setReplays((previous) => {
        const layout = previous.active && layoutSignature(previous.active.layout) === layoutSignature(next.layout)
          ? previous.active.layout : next.layout;
        const active = { ...next, layout, spec, owner };
        return { active, anonymous: owner === undefined ? active : previous.anonymous };
      });
      setLoadError(null);
      if (resetPlayback) {
        fracMinuteRef.current = 0;
        pausedKeysRef.current.clear();
        setPausedBanner(null);
        setMinuteIndex(0);
        engineRef.current?.resetScenes();
      }
    },
    [],
  );

  useEffect(() => () => {
    if (residentGeneration === undefined) return;
    setPendingHero((pending) => pending?.owner === residentGeneration ? null : pending);
    setReplays((previous) => previous.active?.owner === residentGeneration
      ? { ...previous, active: previous.anonymous } : previous);
  }, [residentGeneration]);

  // Nạp trace tĩnh offline mặc định lúc khởi động (không cần backend/login)
  useEffect(() => {
    let cancelled = false;
    loadStaticBattleTrace("hybrid_evening")
      .then((res) => {
        if (cancelled) return;
        applyValidatedResult(res, defaultSpec("hybrid_evening"), true);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(err instanceof Error ? err.message : "Không tải được dữ liệu replay.");
      })
      .finally(() => {
        if (!cancelled) setLoadingInitial(false);
      });
    return () => {
      cancelled = true;
      activeAbortRef.current?.abort();
    };
  }, [applyValidatedResult]);

  const isDefaultStaticSpec = (candidate: DemoReplaySpecDto) =>
    candidate.seed === 42 &&
    candidate.incidents === null &&
    candidate.urgent_minutes.length === 0 &&
    candidate.hero_override === null;

  const runSpecOrStatic = useCallback(
    async (nextSpec: DemoReplaySpecDto, opts: { resetPlayback: boolean; statusText?: string }): Promise<{ ok: true } | { ok: false; error: string }> => {
      setTriggerError(null);
      setPausedBanner(null);
      activeAbortRef.current?.abort();
      const controller = new AbortController();
      activeAbortRef.current = controller;
      const reqId = ++requestSeqRef.current;
      const isStatic = isDefaultStaticSpec(nextSpec);
      const owner = nextSpec.hero_override?.source_booking_id ? getDemoRoleSession("resident")?.generation : undefined;
      const loginGeneration = getDemoRoleSession("operator")?.generation;
      const superseded = "Yêu cầu replay đã được thay thế hoặc phiên đăng nhập đã đổi.";
      setTriggerBusy(true);
      setTriggerStatus(opts.statusText ?? (isStatic ? "Đang nạp trace đóng gói…" : "Đang chạy lại Python Simulator (B0 vs M3a)…"));

      try {
        if (nextSpec.hero_override?.source_booking_id && owner === undefined) throw new Error("Phiên Cư dân đã đổi.");
        const res = isStatic ? await loadStaticBattleTrace(nextSpec.scenario_id)
          : await requestRecomputedReplay(nextSpec, operatorToken, controller.signal);
        if (reqId !== requestSeqRef.current || controller.signal.aborted) return { ok: false, error: superseded };
        if ((!isStatic && getDemoRoleSession("operator")?.generation !== loginGeneration) ||
          (owner !== undefined && getDemoRoleSession("resident")?.generation !== owner)) throw new Error(superseded);
        applyValidatedResult(res, nextSpec, opts.resetPlayback, owner);
        setTriggerStatus(isStatic ? null : "Đã cập nhật replay chạy lại từ Python Simulator.");
        return { ok: true };
      } catch (err) {
        if (reqId !== requestSeqRef.current || controller.signal.aborted) return { ok: false, error: superseded };
        const message = err instanceof Error ? err.message : "Không chạy lại được mô phỏng.";
        setTriggerError(message);
        setTriggerStatus(null);
        return { ok: false, error: message };
      } finally {
        if (reqId === requestSeqRef.current) setTriggerBusy(false);
      }
    },
    [applyValidatedResult, operatorToken],
  );

  const handleSelectScenario = (scenarioId: DemoScenarioOption["id"]) => {
    setPlaying(false);
    setStoryChapterIdx(null);
    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      scenario_id: scenarioId,
      revision: spec.revision + 1,
      incidents: null,
    };
    void runSpecOrStatic(nextSpec, { resetPlayback: true });
  };

  const toggleCustomIncident = (windowDef: readonly DemoScheduledIncident[], label: string) => {
    setPlaying(false);
    const currentIncidents: DemoScheduledIncident[] =
      spec.incidents !== null && spec.incidents !== undefined
        ? [...spec.incidents]
        : [...(bundle?.incidents ?? [])];
    const hasAll = windowDef.every((item) => currentIncidents.some((cur) => isIncidentEqual(cur, item)));
    const nextIncidents = hasAll
      ? currentIncidents.filter((cur) => !windowDef.some((item) => isIncidentEqual(cur, item)))
      : [...currentIncidents.filter((cur) => !windowDef.some((item) => isIncidentEqual(cur, item))), ...windowDef];

    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      revision: spec.revision + 1,
      incidents: nextIncidents,
    };
    void runSpecOrStatic(nextSpec, {
      resetPlayback: false,
      statusText: `Đang tính lại B0 vs M3a với ${label} (giữ nguyên Hero & các sự cố khác)…`,
    });
  };

  const toggleUrgentVehicle = () => {
    setPlaying(false);
    const arrival = minuteIndex;
    if (spec.urgent_minutes.length === 0 && arrival > 1320) {
      setTriggerError("Xe gấp cần đủ 120 phút trong ngày mô phỏng. Hãy chọn phút 1320 trở về trước.");
      return;
    }
    const nextUrgents = spec.urgent_minutes.length > 0 ? [] : [arrival];
    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      revision: spec.revision + 1,
      urgent_minutes: nextUrgents,
    };
    void runSpecOrStatic(nextSpec, {
      resetPlayback: false,
      statusText:
        nextUrgents.length > 0
          ? `Đang thêm xe gấp DC tại phút ${arrival} (giữ nguyên Hero)…`
          : "Đang chạy lại không có xe gấp DC…",
    });
  };

  const handleStartNextDay = () => {
    setPlaying(false);
    const nextSeed = spec.seed + 1;
    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      seed: nextSeed,
      revision: spec.revision + 1,
    };
    void runSpecOrStatic(nextSpec, {
      resetPlayback: true,
      statusText: `Đang sinh ngày mô phỏng mới (seed ${nextSeed}) từ Python Simulator…`,
    });
  };

  const handleResetPlayback = () => {
    setPlaying(false);
    setStoryChapterIdx(null);
    setPausedBanner(null);
    pausedKeysRef.current.clear();
    fracMinuteRef.current = 0;
    setMinuteIndex(0);
    engineRef.current?.resetScenes();
    setResetCount((c) => c + 1);
  };

  const handleResetScenario = () => {
    setPlaying(false);
    setStoryChapterIdx(null);
    setTriggerError(null);
    const clean = defaultSpec(spec.scenario_id);
    setPendingHero(null);
    setResetCount((c) => c + 1);
    void runSpecOrStatic(clean, { resetPlayback: true });
  };

  const handleApplyHeroClone = async (heroSpec: DemoVehicleSpecDto): Promise<"pending" | "applied"> => {
    setPlaying(false);
    const owner = getDemoRoleSession("resident")?.generation;
    if (owner === undefined) throw new Error("Cần phiên Cư dân đang đăng nhập để chọn bản sao.");
    setPendingHero({ hero: heroSpec, owner });
    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      revision: spec.revision + 1,
      hero_override: heroSpec,
    };
    if (!operatorToken) {
      return "pending";
    }
    const result = await runSpecOrStatic(nextSpec, {
      resetPlayback: false,
      statusText: "Đang chạy replay S9 với bản sao đã chọn…",
    });
    if (!result.ok) throw new Error(result.error);
    setPendingHero(null);
    seekTo(Math.max(0, heroSpec.arrival_minute - 5));
    return "applied";
  };

  const handleClearHeroClone = async () => {
    setPlaying(false);
    const nextSpec: DemoReplaySpecDto = {
      ...spec,
      revision: spec.revision + 1,
      hero_override: null,
    };
    const result = await runSpecOrStatic(nextSpec, { resetPlayback: false });
    if (!result.ok) throw new Error(result.error);
  };

  const currentFrames = useMemo(() => {
    if (!bundle) return null;
    const { left, right, clampedMinute } = getFrameAt(bundle, minuteIndex);
    const prevIdx = clampedMinute > 0 ? clampedMinute - 1 : null;
    const prevLeft = prevIdx !== null ? bundle.left.frames[prevIdx] : null;
    const prevRight = prevIdx !== null ? bundle.right.frames[prevIdx] : null;
    return {
      clampedMinute,
      left: enrichFrameWithFacts(prevLeft, left),
      right: enrichFrameWithFacts(prevRight, right),
    };
  }, [bundle, minuteIndex]);

  const activeSnap: DemoWorldSnapshot | null =
    sourceMode === "live" ? displayLiveSnapshot : (currentFrames?.right ?? null);
  const interactiveScenario = liveActionReady ? displayLiveSnapshot?.interactiveScenario : undefined;
  const liveNominalKw = displayLiveSnapshot?.stationGridInputLimitKw;
  const liveFaultConnector = displayLiveSnapshot?.bays.find((bay) => bay.sceneBayId === "DC-01-B")?.connectorId;
  const effectiveNight =
    nightOverride ?? (activeSnap ? isStationNightHour(activeSnap.stationNowIso, activeSnap.timezone) : false);

  const keyEvents = useMemo(() => (bundle ? getBundleKeyEvents(bundle) : []), [bundle]);
  const keyEventMinutes = bundle?.right.keyEventMinutes ?? [];
  const majorPauseByMinute = useMemo(() => {
    const map = new Map<number, DemoKeyEvent>();
    for (const ev of keyEvents) {
      if (ev.kind === "incident" || ev.kind === "hero" || ev.kind === "urgent" || ev.kind === "tariff") {
        if (!map.has(ev.minuteIndex)) map.set(ev.minuteIndex, ev);
      }
    }
    return map;
  }, [keyEvents]);

  // Vòng lặp playback 24h với tự dừng ngắn tại key events trong Presentation Mode
  useEffect(() => {
    if (!playing || !bundle || sourceMode !== "replay") return;
    const maxMin = bundle.left.frames.length - 1;
    let lastTs = performance.now();
    let timerId = 0;

    const tick = () => {
      const now = performance.now();
      const dtSec = Math.min(0.25, (now - lastTs) / 1000);
      lastTs = now;
      const curFloor = Math.floor(fracMinuteRef.current);
      const speed = speedMode === "auto" ? computePresentationSpeed(bundle, curFloor) : speedMode;
      const nextFrac = Math.min(maxMin, fracMinuteRef.current + speed * dtSec);
      const nextInt = Math.floor(nextFrac);

      if (presentationMode && nextInt > curFloor) {
        for (let m = curFloor + 1; m <= nextInt; m++) {
          const hit = majorPauseByMinute.get(m);
          if (hit && !pausedKeysRef.current.has(m)) {
            pausedKeysRef.current.add(m);
            fracMinuteRef.current = m;
            setMinuteIndex(m);
            setPausedBanner(hit);
            setPlaying(false);
            return;
          }
        }
      }

      fracMinuteRef.current = nextFrac;
      setMinuteIndex((prev) => (prev === nextInt ? prev : nextInt));
      if (nextInt >= maxMin) {
        setPlaying(false);
        return;
      }
      timerId = window.setTimeout(tick, 100);
    };

    timerId = window.setTimeout(tick, 100);
    return () => window.clearTimeout(timerId);
  }, [playing, bundle, sourceMode, speedMode, presentationMode, majorPauseByMinute]);

  // Tự tiếp tục sau 2.6 giây khi tạm dừng tại key event (nếu người dùng chưa bấm tiếp/dừng)
  useEffect(() => {
    if (!pausedBanner || sourceMode !== "replay") return;
    const timer = window.setTimeout(() => {
      setPausedBanner(null);
      setPlaying(true);
    }, 2600);
    return () => window.clearTimeout(timer);
  }, [pausedBanner, sourceMode]);

  const seekTo = (min: number) => {
    const maxMin = bundle ? bundle.left.frames.length - 1 : 1440;
    const clamped = Math.max(0, Math.min(maxMin, Math.floor(min)));
    fracMinuteRef.current = clamped;
    setPausedBanner(null);
    setMinuteIndex(clamped);
  };

  const goToStoryChapter = (idx: number) => {
    const ch = STORY_CHAPTERS[idx];
    if (!ch || !sampleStory) return;
    setStoryChapterIdx(idx);
    setPart(ch.part);
    setBattleSplit(ch.battle);
    setNightOverride(null);
    const targetMin = ch.minuteByScenario[spec.scenario_id];
    pausedKeysRef.current.add(targetMin);
    seekTo(targetMin);
    engineRef.current?.applyPreset(ch.camera);
    setPlaying(false);
  };

  const toasts = useMemo<DemoToast[]>(() => {
    if (sourceMode === "live") {
      return (displayLiveSnapshot?.events ?? []).flatMap((event) => {
        const toast = eventToToast(event, "LIVE", displayLiveSnapshot?.timezone);
        return toast ? [toast] : [];
      }).slice(0, 2);
    }
    if (!bundle || !currentFrames) return [];
    const cur = currentFrames.clampedMinute;
    const from = Math.max(0, cur - 3);
    const out: DemoToast[] = [];
    for (let m = cur; m >= from; m--) {
      const f = bundle.right.frames[m];
      if (!f) continue;
      for (const ev of f.events) {
        const t = eventToToast(ev, f.policyId, f.timezone);
        if (t) out.push(t);
        if (out.length >= 2) return out;
      }
    }
    return out;
  }, [bundle, currentFrames, sourceMode, displayLiveSnapshot]);

  const livePickedInfo = useMemo(() => {
    if (!pickedTarget) return null;
    const snap =
      sourceMode === "live"
        ? displayLiveSnapshot
        : currentFrames
          ? viewMode === "single" || pickedTarget.side === "right"
            ? currentFrames.right
            : currentFrames.left
          : null;
    if (!snap) return null;
    if (pickedTarget.kind === "vehicle") {
      const v = snap.vehicles.find((x) => x.bookingId === pickedTarget.id);
      if (!v) return null;
      return {
        side: pickedTarget.side,
        kind: "vehicle" as const,
        title: v.displayName,
        subtitle: `${v.vehicleModelLabel ?? v.vehicleModel} · ${snap.policyId} · Hạn ${formatStationDateTime(v.deadlineIso, snap.timezone)}`,
        details: [
          `Trạng thái: ${v.physicalState}${v.atRisk ? " (nguy cơ trễ hạn)" : ""}`,
          v.socNowPct === null ? "Pin: chưa có dữ liệu" :
            `Pin: ${v.socEvidence === "estimated" ? "ước tính " : ""}${v.socNowPct.toFixed(1)}% → ${v.socTargetPct}%`,
          `Công suất: ${v.powerKw} kW`,
          `Cổng: ${v.connectorId ?? "Đang xếp hàng"}`,
          ...(v.sourceBookingId ? [`Bản sao từ đơn: ${v.sourceBookingId}`] : []),
        ],
      };
    }
    const bays = snap.bays.filter((b) => b.cabinetId === pickedTarget.id);
    if (bays.length === 0) return null;
    return {
      side: pickedTarget.side,
      kind: "charger" as const,
      title: `Trụ sạc ${pickedTarget.id}`,
      subtitle:
        snap.stationId && snap.stationId !== snap.profileId
          ? `${snap.policyId} · Profile ${snap.profileId} (${snap.stationId})`
          : `${snap.policyId} · Profile ${snap.profileId}`,
      details: bays.map(
        (b) => `${b.connectorId}: ${b.status} (${b.powerKw}/${b.maxPowerKw} kW) · Xe: ${b.occupiedBookingId ?? "Trống"}`,
      ),
    };
  }, [pickedTarget, currentFrames, viewMode, sourceMode, displayLiveSnapshot]);

  const maxMinute = bundle ? bundle.left.frames.length - 1 : 1440;
  const atEnd = bundle !== null && minuteIndex >= maxMinute;
  const activeChapter = sampleStory && storyChapterIdx !== null ? STORY_CHAPTERS[storyChapterIdx] : null;
  const tariffBand = activeSnap?.tariffBand ? formatTariffBand(activeSnap.tariffBand) : null;

  const powerDropWindow: readonly DemoScheduledIncident[] = [
    { at_minute: 420, type: "power_limit_change", new_power_limit_kw: 150 },
    { at_minute: 540, type: "power_limit_change", new_power_limit_kw: 260 },
  ];
  const faultDcWindow: readonly DemoScheduledIncident[] = [
    { at_minute: 480, type: "connector_fault", connector_id: "DC-01-2" },
    { at_minute: 600, type: "connector_restored", connector_id: "DC-01-2" },
  ];

  const activeIncidentList = spec.incidents ?? bundle?.incidents ?? [];
  const hasPowerDrop150 = powerDropWindow.every((w) => activeIncidentList.some((x) => isIncidentEqual(x, w)));
  const hasFaultDc012 = faultDcWindow.every((w) => activeIncidentList.some((x) => isIncidentEqual(x, w)));

  const leftCost = currentFrames ? getOfficialCumulativeCost(currentFrames.left) : null;
  const rightCost = currentFrames ? getOfficialCumulativeCost(currentFrames.right) : null;

  const heroSpec: DemoVehicleSpecDto | null = bundle?.hero ?? null;
  const heroVehicleRight = currentFrames?.right.vehicles.find((v) => v.isHero) ?? null;

  const handleExitLive = () => {
    if (interactionBusy) return;
    liveIncidentAbortRef.current?.abort();
    setBattleModalOwner(null);
    setDrawerOpen(false);
    setSourceMode("replay");
    setLiveState(null);
    setTriggerStatus(null);
    setTriggerBusy(false);
  };

  const handleSwitchToLive = () => {
    setPlaying(false);
    setStoryChapterIdx(null);
    setPausedBanner(null);
    setShowKpiModal(false);
    setBattleModalOwner(null);
    setPickedTarget(null);
    setTriggerError(null);
    setPart("operator");
    if (!operatorSession) setDrawerOpen(true);
    setSourceMode("live");
  };

  const handleLiveRecovery = () => {
    if (interactionBusy) return;
    setTriggerError(null);
    setBattleModalOwner(null);
    if (liveNeedsAuth) {
      clearDemoRoleIfCurrent("operator", operatorGeneration);
      setPart("operator");
      setDrawerOpen(true);
      return;
    }
    setLiveAttemptId((id) => id + 1);
    setLiveState(null);
  };

  const switchPart = (next: DemoPart) => {
    if (interactionBusy) return;
    if (next !== "operator") setBattleModalOwner(null);
    setPart(next);
    if (sourceMode === "replay") {
      setBattleSplit(next === "operator");
    }
  };

  const handleOpenBattle = () => {
    if (!canOpenBattle || operatorGeneration === undefined) return;
    setBattleModalOwner({ generation: operatorGeneration, attemptId: liveAttemptId });
  };

  const handleLiveIncident = async (
    incident: { type: "power_limit_change" | "connector_fault" | "connector_restored"; connector_id?: string | null; new_power_limit_kw?: number | null },
    label: string,
  ) => {
    if (!liveActionReady || part !== "operator" || sourceMode !== "live") return;
    const controller = new AbortController();
    liveIncidentAbortRef.current?.abort();
    liveIncidentAbortRef.current = controller;
    const generation = operatorGeneration;
    const current = () => !controller.signal.aborted && getDemoRoleSession("operator")?.generation === generation;
    setTriggerBusy(true);
    setTriggerError(null);
    setTriggerStatus(`Đang gửi sự cố LIVE (${label})…`);
    try {
      await injectLiveDemoIncident(incident, controller.signal);
      if (current()) setTriggerStatus(`Đã gửi sự cố LIVE: ${label}.`);
    } catch (err) {
      if (current()) {
        setTriggerError(err instanceof Error ? err.message : "Không gửi được sự cố tới trạm LIVE.");
        setTriggerStatus(null);
      }
    } finally {
      if (liveIncidentAbortRef.current === controller) setTriggerBusy(false);
    }
  };

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#0d1318] text-[#eef3f5] select-none">
      {/* 1 WebGLRenderer duy nhất cho Single / Battle */}
      {activeSnap && !showBattleModal && <DemoSceneViewport
        layout={activeLayout}
        left={
          sourceMode === "live"
            ? displayLiveSnapshot
            : viewMode === "battle"
              ? (currentFrames?.left ?? null)
              : (currentFrames?.right ?? null)
        }
        right={sourceMode === "live" ? undefined : viewMode === "battle" ? currentFrames?.right : undefined}
        mode={viewMode}
        graphics={presetMode}
        syncCameras={syncCameras}
        labelsVisible={labelsOn}
        night={effectiveNight}
        showControls={false}
        className="absolute inset-0 h-full w-full"
        onEngineReady={(engine) => {
          engineRef.current = engine;
        }}
        onStats={setStats}
        onPick={(picked) =>
          setPickedTarget(picked ? { side: picked.side, kind: picked.info.kind, id: picked.info.id } : null)
        }
        onConfigSync={(cfg) => setGfxConfig({ ...cfg })}
      />}

      {viewMode === "battle" && (
        <div className="pointer-events-none absolute inset-y-0 left-1/2 z-10 w-[2px] -translate-x-1/2 bg-white/30 shadow-[0_0_12px_rgba(0,0,0,0.6)]" />
      )}

      {/* Thanh điều khiển trên */}
      <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex flex-col gap-2 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* Nhãn nguồn & Profile minh bạch */}
          <div className="pointer-events-auto flex items-center gap-3 rounded-xl border border-white/15 bg-[#10171de0] px-3 py-2 backdrop-blur-md">
            <div>
              <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
                <span>ChargePilot Demo 3D</span>
                <span
                  className={`rounded px-1.5 py-0.5 text-[10.5px] font-bold ${
                    sourceMode === "live"
                      ? liveActionReady ? "bg-rose-500/25 text-rose-200" : "bg-amber-500/25 text-amber-200"
                      : "bg-emerald-500/20 text-emerald-300"
                  }`}
                >
                  {sourceMode === "live" && !liveActionReady
                    ? `${liveSourceLabel}${activeSnap ? " · Dữ liệu lần xác minh trước" : ""}`
                    : activeSnap?.sourceLabel ?? (loadingInitial ? "Đang nạp…" : "Chưa có dữ liệu")}
                </span>
                <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10.5px] text-slate-200">
                  {activeSnap
                    ? activeSnap.stationId && activeSnap.stationId !== activeSnap.profileId
                      ? `${activeSnap.profileId} (${activeSnap.stationId}) · ${activeSnap.bays.length} cổng`
                      : `${activeSnap.profileId} · ${activeSnap.bays.length} cổng`
                    : sourceMode === "live"
                      ? "Trạm LIVE"
                      : "S9 · 9 cổng"}
                </span>
                {sourceMode === "replay" && bundle && !bundle.right.tariff.verified && (
                  <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-200">
                    Biểu giá giả định
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-300">
                {interactiveScenario ? (
                  <>
                    {interactiveScenario.name} ({interactiveScenario.scenario_id}) · Bắt đầu{" "}
                    {formatStationDateTime(interactiveScenario.started_at, activeSnap?.timezone)} ·{" "}
                    {interactiveScenario.elapsed_minutes}/{interactiveScenario.duration_minutes} phút
                    {interactiveScenario.status === "blocked" && " · Kịch bản bị chặn"}
                    {interactiveScenario.status === "horizon_complete" && " · Đã hết thời lượng kịch bản"}
                  </>
                ) : sourceMode === "live" ? "Trạm LIVE" : bundle ? (
                  <>
                    {bundle.scenarioName} · seed {bundle.seed} · rev {bundle.revision} · hash{" "}
                    <code className="text-sky-300">{bundle.left.provenance.workloadHash.slice(0, 12)}</code>
                  </>
                ) : (
                  "Đang tải và kiểm chứng dữ liệu từ Python Simulator…"
                )}
              </p>
            </div>
          </div>

          {/* Role view, Battle toggle, Presentation mode */}
          <div
            data-tour="flow-tabs"
            className="pointer-events-auto flex flex-wrap items-center gap-1 rounded-xl border border-white/15 bg-[#10171de0] p-1 text-xs backdrop-blur-md"
          >
            <button
              type="button"
              disabled={interactionBusy}
              onClick={() => switchPart("resident")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                part === "resident" ? "bg-emerald-500 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              1. Cư dân (Hero)
            </button>
            <button
              type="button"
              disabled={interactionBusy}
              onClick={() => switchPart("operator")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                part === "operator" ? "bg-emerald-500 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              2. Vận hành
            </button>
            {part === "operator" && bundle && sourceMode === "replay" && (
              <button
                type="button"
                onClick={() => setBattleSplit((b) => !b)}
                className={`rounded-lg px-2 py-1.5 text-[11px] font-semibold ${
                  battleSplit ? "bg-sky-500/25 text-sky-200" : "bg-white/10 text-slate-300"
                }`}
              >
                {battleSplit
                  ? `Battle ${bundle.left.provenance.policyId}|${bundle.right.provenance.policyId}`
                  : `Đơn cảnh ${bundle.right.provenance.policyId}`}
              </button>
            )}
            {(part === "operator" || sourceMode === "live") && (<button
              type="button"
              disabled={interactionBusy}
              onClick={() => (sourceMode === "live" ? handleExitLive() : handleSwitchToLive())}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                sourceMode === "live"
                  ? "bg-rose-500 text-white"
                  : "bg-white/10 text-slate-200 hover:bg-white/20"
              }`}
            >
              {sourceMode === "live" ? "🟢 Live (Thoát về Replay)" : "📡 Kết nối Live"}
            </button>)}
            {sourceMode === "live" && part === "operator" && operatorSession !== null && (
              <button
                type="button"
                disabled={!canOpenBattle}
                title={
                  canOpenBattle
                    ? "Mở đối chứng Battle Mode độc lập"
                    : "Cần kết nối Live WebSocket đã xác minh trước khi mở Battle Mode"
                }
                onClick={handleOpenBattle}
                className="rounded-lg bg-amber-500/25 px-2.5 py-1.5 font-semibold text-amber-100 hover:bg-amber-500/40 disabled:opacity-50"
              >
                ⚔️ Battle Mode
              </button>
            )}
            {sourceMode === "live" && (liveNeedsAuth ? part !== "operator" || !drawerOpen : liveDisconnected) && (
              <button
                type="button"
                disabled={interactionBusy}
                onClick={handleLiveRecovery}
                className="rounded-lg bg-amber-400 px-2.5 py-1.5 font-semibold text-slate-950 disabled:opacity-50"
              >
                {liveNeedsAuth ? "Đăng nhập Operator" : "Thử kết nối lại Live"}
              </button>
            )}
            {sampleStory && (<button
              type="button"
              onClick={() => (storyChapterIdx === null ? goToStoryChapter(0) : setStoryChapterIdx(null))}
              className={`rounded-lg px-2.5 py-1.5 font-semibold ${
                storyChapterIdx !== null ? "bg-amber-400 text-slate-950" : "bg-amber-500/20 text-amber-200"
              }`}
            >
              🎬 Thuyết trình
            </button>)}
            <button
              type="button"
              data-tour="assistant-btn"
              disabled={interactionBusy && drawerOpen}
              onClick={() => {
                if (!interactionBusy) setDrawerOpen((o) => !o);
              }}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                drawerOpen ? "bg-sky-400 text-slate-950" : "bg-sky-500/20 text-sky-200 hover:bg-sky-500/30"
              }`}
            >
              🤖 {part === "resident" ? "Trợ lý Cư dân" : "AI-4 & Vận hành"}
            </button>
          </div>

          {/* KPI, Đồ họa, Ngày/Đêm, Nhãn, 2 nút Reset, ? */}
          <div className="pointer-events-auto relative flex flex-wrap items-center gap-1.5 rounded-xl border border-white/15 bg-[#10171de0] p-1.5 text-xs backdrop-blur-md">
            {sourceMode === "replay" && bundle && (
              <button
                type="button"
                data-tour="kpi-btn"
                onClick={() => setShowKpiModal(true)}
                className={`rounded-lg px-2.5 py-1.5 font-bold ${
                  atEnd ? "bg-emerald-500 text-slate-950" : "bg-sky-500/25 text-sky-200 hover:bg-sky-500/35"
                }`}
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
              >
                {syncCameras ? "Cam đồng bộ" : "Cam rời"}
              </button>
            )}
            <button
              type="button"
              onClick={() => setGfxMenuOpen((o) => !o)}
              className="rounded-lg bg-white/10 px-2 py-1.5 font-semibold hover:bg-white/20"
            >
              ⚙ {presetMode === "auto" ? `Tự động (${stats ? TIER_LABEL[stats.effectiveTier] : "Trung"})` : TIER_LABEL[presetMode]}
            </button>
            <button
              type="button"
              onClick={() => setNightOverride((cur) => !(cur ?? effectiveNight))}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
            >
              {effectiveNight ? "☀ Ngày" : "🌙 Đêm"}
            </button>
            <button
              type="button"
              onClick={() => setLabelsOn((l) => !l)}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
            >
              {labelsOn ? "Ẩn nhãn" : "Nhãn"}
            </button>
            {sourceMode === "replay" && (<button
              type="button"
              onClick={handleResetPlayback}
              className="rounded-lg bg-white/10 px-2 py-1.5 font-semibold hover:bg-white/20"
              title="Đặt lại con trỏ phát về phút 0 (giữ nguyên kịch bản & cấu hình)"
            >
              ↺ Đặt lại phát ({resetCount})
            </button>)}
            {sourceMode === "replay" && (<button
              type="button"
              onClick={handleResetScenario}
              className="rounded-lg bg-rose-500/25 px-2 py-1.5 font-semibold text-rose-200 hover:bg-rose-500/35"
              title="Khôi phục kịch bản gốc (seed 42, bỏ sự cố tùy chỉnh)"
            >
              ⟲ Reset kịch bản
            </button>)}
            <button
              type="button"
              onClick={() => setShowTour(true)}
              className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 font-bold hover:bg-emerald-500 hover:text-slate-950"
              aria-label="Hướng dẫn từng bước"
            >
              ?
            </button>

            {gfxMenuOpen && (
              <div className="absolute top-full right-0 z-30 mt-2 w-64 rounded-xl border border-white/20 bg-[#10171df2] p-3 text-xs shadow-2xl">
                <div className="mb-2 flex items-center justify-between">
                  <span className="font-bold">Đồ họa</span>
                  <button type="button" onClick={() => setGfxMenuOpen(false)} className="rounded bg-white/10 px-2 py-0.5">
                    Đóng
                  </button>
                </div>
                <div className="grid grid-cols-4 gap-1">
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
                      onClick={() => setPresetMode(key)}
                      className={`rounded-lg py-1.5 text-[11px] font-semibold ${
                        presetMode === key ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-slate-400">
                  Shadow: {gfxConfig.shadowMapSize}px · DPR ≤ {gfxConfig.pixelRatioCap}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* HUD tải lưới + chi phí chính thức + Hero summary */}
        {activeSnap && (
          <div className={`grid gap-3 ${viewMode === "battle" ? "grid-cols-2" : "grid-cols-1 max-w-2xl"}`}>
            {viewMode === "battle" && currentFrames && bundle ? (
              <>
                <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/30 bg-[#10171dd9] px-3 py-2 text-xs backdrop-blur-md">
                  <div>
                    <span className="font-bold text-amber-300">{currentFrames.left.policyId}</span>
                    <span className="ml-2 text-slate-200">
                      Lưới vào: <b>{currentFrames.left.gridInputKw.toFixed(1)}</b> / {currentFrames.left.gridInputLimitKw} kW
                      {currentFrames.left.gridOutputKw !== undefined && (
                        <> · Đầu ra: {currentFrames.left.gridOutputKw.toFixed(1)} kW</>
                      )}
                    </span>
                    <span className="ml-2 font-mono text-[11px] text-amber-200">
                      · Chi phí:{" "}
                      <b>
                        {leftCost !== null
                          ? `${leftCost.toLocaleString("vi-VN")} ₫`
                          : `Cuối ngày ${Math.round(bundle.left.finalKpis.energyCostVnd).toLocaleString("vi-VN")} ₫`}
                      </b>
                    </span>
                  </div>
                  <span className="rounded bg-white/10 px-2 py-0.5 text-[11px]">
                    Chờ: <b>{currentFrames.left.queueBookingIds.length}</b> xe
                  </span>
                </div>

                <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/35 bg-[#10171dd9] px-3 py-2 text-xs backdrop-blur-md">
                  <div>
                    <span className="font-bold text-emerald-300">{currentFrames.right.policyId}</span>
                    <span className="ml-2 text-slate-200">
                      Lưới vào: <b>{currentFrames.right.gridInputKw.toFixed(1)}</b> / {currentFrames.right.gridInputLimitKw} kW
                      {currentFrames.right.gridOutputKw !== undefined && (
                        <> · Đầu ra: {currentFrames.right.gridOutputKw.toFixed(1)} kW</>
                      )}
                    </span>
                    <span className="ml-2 font-mono text-[11px] text-emerald-200">
                      · Chi phí:{" "}
                      <b>
                        {rightCost !== null
                          ? `${rightCost.toLocaleString("vi-VN")} ₫`
                          : `Cuối ngày ${Math.round(bundle.right.finalKpis.energyCostVnd).toLocaleString("vi-VN")} ₫`}
                      </b>
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] text-emerald-200">
                      Chờ: <b>{currentFrames.right.queueBookingIds.length}</b> xe
                    </span>
                    {stats && (
                      <span className="font-mono text-[10.5px] text-slate-300">
                        {stats.fps} FPS · {stats.drawCalls} draws
                      </span>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-400/30 bg-[#10171dd9] px-3 py-2 text-xs backdrop-blur-md">
                <div>
                  <span className="font-bold text-emerald-300">{activeSnap.policyId}</span>
                  <span className="ml-2 text-slate-200">
                    Lưới: <b>{activeSnap.gridInputKw.toFixed(1)}</b> / {activeSnap.gridInputLimitKw} kW
                  </span>
                  <span className="ml-2 text-slate-300">· {describeStationSituation(activeSnap)}</span>
                </div>
                {sourceMode === "replay" && heroSpec && (
                  <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] text-emerald-200">
                    Hero {heroSpec.display_name}:{" "}
                    {heroVehicleRight?.socNowPct != null ? `${heroVehicleRight.socNowPct.toFixed(1)}% / ${heroSpec.soc_target}%` : "Chưa tới / đã rời"}
                  </span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Story chapter card */}
        {activeChapter && (
          <div className="pointer-events-auto mx-auto flex max-w-2xl items-center justify-between gap-4 rounded-xl border border-amber-400/45 bg-[#141c24ee] px-4 py-2.5 text-xs shadow-2xl">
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
                  className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950"
                >
                  Tiếp theo →
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowKpiModal(true)}
                  className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950"
                >
                  Mở KPI MT1–MT6
                </button>
              )}
              <button
                type="button"
                onClick={() => setStoryChapterIdx(null)}
                className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
              >
                ×
              </button>
            </div>
          </div>
        )}

        {/* Banner tạm dừng ngắn tại Key Event trong Presentation Mode */}
        {sourceMode === "replay" && pausedBanner && (
          <div className="pointer-events-auto mx-auto flex items-center gap-3 rounded-xl border border-sky-400/50 bg-[#0f171ef2] px-4 py-2 text-xs shadow-xl">
            <span className="font-semibold text-sky-200">
              ⏸ Điểm nhấn ({activeSnap ? formatStationClock(activeSnap.stationNowIso, activeSnap.timezone) : "--:--"}):{" "}
              {pausedBanner.label}
            </span>
            <button
              type="button"
              onClick={() => {
                setPausedBanner(null);
                setPlaying(true);
              }}
              className="rounded bg-sky-400 px-2 py-0.5 font-bold text-slate-950"
            >
              Tiếp tục
            </button>
          </div>
        )}

        {toasts.length > 0 && !activeChapter && (
          <div className="pointer-events-none mx-auto flex max-w-md flex-col gap-1.5">
            {toasts.map((t) => (
              <div
                key={t.id}
                className={`rounded-xl border px-3.5 py-2 text-xs shadow-xl ${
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

        {sourceMode === "replay" && loadError && (
          <div role="alert" className="pointer-events-auto mx-auto rounded-xl border border-rose-400/50 bg-rose-950/90 px-4 py-2 text-xs text-rose-200">
            Lỗi tải/kiểm chứng trace: {loadError}
          </div>
        )}
      </div>

      {/* Ngăn trợ lý Resident (Sample / AI-1 V4) & Operator (Trace / AI-4) */}
      {drawerOpen && (
        <div className="pointer-events-none absolute top-24 right-3 z-20">
          <DemoAssistantDrawer
            role={part}
            sourceMode={sourceMode}
            liveReady={liveActionReady}
            snapshot={sourceMode === "live" && !liveActionReady ? null : activeSnap}
            bundle={bundle}
            activeHeroOverride={spec.hero_override ?? null}
            pendingHeroOverride={selectedHero}
            onJumpToMinute={seekTo}
            onApplyHeroClone={handleApplyHeroClone}
            onClearHeroClone={handleClearHeroClone}
            onClose={() => {
              if (!interactionBusy) setDrawerOpen(false);
            }}
            onSwitchRole={switchPart}
            onClockStatusChange={liveClock.apply}
            onClockRefresh={liveClock.refresh}
            onInteractionBusyChange={setInteractionBusy}
          />
        </div>
      )}

      {/* Thẻ Inspect trực tiếp */}
      {livePickedInfo && (
        <aside className="pointer-events-auto absolute bottom-36 left-3 z-20 max-w-sm rounded-xl border border-sky-400/40 bg-[#10171de8] p-3 text-xs shadow-xl">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold tracking-wider text-sky-300 uppercase">
                {viewMode === "battle" ? (livePickedInfo.side === "left" ? "Bên trái" : "Bên phải") : "Cảnh 3D"} ·{" "}
                {livePickedInfo.kind}
              </div>
              <h2 className="mt-0.5 text-sm font-bold">{livePickedInfo.title}</h2>
              <p className="text-[11px] text-slate-300">{livePickedInfo.subtitle}</p>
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
            {livePickedInfo.details.map((line) => (
              <li key={line}>• {line}</li>
            ))}
          </ul>
        </aside>
      )}

      {/* Thanh điều khiển đáy */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 flex flex-wrap items-end justify-between gap-2 p-3 pl-14">
        <div className="pointer-events-auto flex w-full max-w-4xl flex-col gap-2 rounded-xl border border-white/15 bg-[#10171de8] p-3 backdrop-blur-md">
          {/* Hàng 1: Kịch bản offline + recomputed replay HOẶC sự cố Live + đồng hồ trạm */}
          <div data-tour="scenario-bar" className="flex flex-wrap items-center justify-between gap-2 text-xs">
            {sourceMode === "live" ? (
              part === "operator" ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-semibold text-rose-200">Sự cố trạm LIVE:</span>
                {!liveActionReady && (
                  <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[11px] text-amber-200">
                    Đang chờ snapshot WS đã xác thực…
                  </span>
                )}
                <button
                  type="button"
                  disabled={triggerBusy || !liveActionReady || (liveNominalKw ?? 0) < 40}
                  onClick={() =>
                    void handleLiveIncident({ type: "power_limit_change", new_power_limit_kw: 40 }, "giảm lưới 40 kW")
                  }
                  className="rounded-lg bg-amber-500/25 px-2.5 py-1 font-semibold text-amber-200 hover:bg-amber-500/40 disabled:opacity-45"
                >
                  ⚡ Giảm lưới 40 kW
                </button>
                <button
                  type="button"
                  disabled={triggerBusy || !liveActionReady || liveNominalKw === undefined}
                  onClick={() =>
                    liveNominalKw !== undefined &&
                    void handleLiveIncident({ type: "power_limit_change", new_power_limit_kw: liveNominalKw }, `khôi phục ${liveNominalKw} kW`)
                  }
                  className="rounded-lg bg-emerald-500/25 px-2.5 py-1 font-semibold text-emerald-200 hover:bg-emerald-500/40 disabled:opacity-45"
                >
                  ✅ Khôi phục {liveNominalKw === undefined ? "nguồn" : `${liveNominalKw} kW`}
                </button>
                <button
                  type="button"
                  disabled={triggerBusy || !liveActionReady || !liveFaultConnector}
                  onClick={() =>
                    liveFaultConnector &&
                    void handleLiveIncident({ type: "connector_fault", connector_id: liveFaultConnector }, `lỗi ${liveFaultConnector}`)
                  }
                  className="rounded-lg bg-rose-500/25 px-2.5 py-1 font-semibold text-rose-200 hover:bg-rose-500/40 disabled:opacity-45"
                >
                  🚨 Lỗi {liveFaultConnector ?? "cổng DC"}
                </button>
                <button
                  type="button"
                  disabled={triggerBusy || !liveActionReady || !liveFaultConnector}
                  onClick={() =>
                    liveFaultConnector &&
                    void handleLiveIncident({ type: "connector_restored", connector_id: liveFaultConnector }, `khôi phục ${liveFaultConnector}`)
                  }
                  className="rounded-lg bg-sky-500/25 px-2.5 py-1 font-semibold text-sky-200 hover:bg-sky-500/40 disabled:opacity-45"
                >
                  🔧 Khôi phục {liveFaultConnector ?? "cổng DC"}
                </button>
              </div>
              ) : (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-semibold text-emerald-200">
                    🟢 Trạm LIVE (Góc nhìn Cư dân) — mở Trợ lý Cư dân để đặt lịch và tạm dừng đồng hồ
                  </span>
                </div>
              )
            ) : (
            <div className="flex flex-wrap items-center gap-1.5">
              {DEMO_SCENARIOS.map((sc) => (
                <button
                  key={sc.id}
                  type="button"
                  disabled={triggerBusy}
                  onClick={() => handleSelectScenario(sc.id)}
                  className={`rounded-lg px-2.5 py-1 font-semibold ${
                    spec.scenario_id === sc.id ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200 hover:bg-white/20"
                  }`}
                >
                  {sc.label}
                </button>
              ))}
              <span className="mx-1 text-slate-500">|</span>
              <button
                type="button"
                disabled={triggerBusy}
                onClick={() => toggleCustomIncident(powerDropWindow, "sụt lưới 150 kW (19:00–21:00)")}
                className={`rounded-lg px-2 py-1 font-semibold ${
                  hasPowerDrop150 ? "bg-amber-400 text-slate-950" : "bg-amber-500/20 text-amber-200 hover:bg-amber-500/35"
                }`}
              >
                ⚡ Sụt 150 kW
              </button>
              <button
                type="button"
                disabled={triggerBusy}
                onClick={() => toggleCustomIncident(faultDcWindow, "lỗi trụ DC-01-2 (20:00–22:00)")}
                className={`rounded-lg px-2 py-1 font-semibold ${
                  hasFaultDc012 ? "bg-rose-400 text-slate-950" : "bg-rose-500/20 text-rose-200 hover:bg-rose-500/35"
                }`}
              >
                🚨 Lỗi DC-01-2
              </button>
              <button
                type="button"
                disabled={triggerBusy}
                onClick={toggleUrgentVehicle}
                className={`rounded-lg px-2 py-1 font-semibold ${
                  spec.urgent_minutes.length > 0 ? "bg-sky-400 text-slate-950" : "bg-sky-500/20 text-sky-200 hover:bg-sky-500/35"
                }`}
              >
                ➕ Xe gấp DC
              </button>
              <button
                type="button"
                disabled={triggerBusy}
                onClick={handleStartNextDay}
                className="rounded-lg bg-white/10 px-2 py-1 font-semibold hover:bg-white/20"
              >
                ⏭ Sang ngày mới (seed {spec.seed + 1})
              </button>
            </div>
            )}

            <div className="flex items-center gap-2 font-mono">
              <span className="font-bold text-white">
                {activeSnap ? formatStationClock(activeSnap.stationNowIso, activeSnap.timezone) : "--:--"}
              </span>
              {sourceMode === "live" && (
                <span
                  data-testid="workspace-clock-status"
                  className={`rounded px-1.5 py-0.5 font-sans text-[10.5px] font-semibold ${
                    liveClock.status === null
                      ? "bg-slate-500/30 text-slate-200"
                      : liveClock.status.safety_hold
                        ? "bg-rose-500/25 text-rose-200"
                        : liveClock.status.paused
                          ? "bg-amber-500/25 text-amber-200"
                          : "bg-emerald-500/20 text-emerald-200"
                  }`}
                >
                  {liveClock.status === null
                    ? "⏳ Chưa xác minh đồng hồ"
                    : liveClock.status.safety_hold
                      ? "🛑 Giữ an toàn"
                      : liveClock.status.paused
                        ? "⏸ Đã tạm dừng"
                        : "▶ Đang chạy"}
                </span>
              )}
              {activeSnap && tariffBand && (
                <span
                  className={`rounded px-1.5 py-0.5 font-sans text-[10.5px] font-semibold ${
                    tariffBand.tone === "offpeak"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : tariffBand.tone === "peak"
                        ? "bg-rose-500/20 text-rose-300"
                        : "bg-amber-500/20 text-amber-200"
                  }`}
                >
                  {tariffBand.label}
                  {activeSnap.tariffPriceVndPerKwh !== undefined
                    ? ` · ${activeSnap.tariffPriceVndPerKwh.toLocaleString("vi-VN")} ₫`
                    : ""}
                </span>
              )}
            </div>
          </div>

          {(triggerError || (triggerStatus && (sourceMode === "replay" || liveActionReady))) && (
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <p role={triggerError ? "alert" : "status"} className={triggerError ? "text-rose-300" : "text-sky-300"}>
                {triggerError ?? triggerStatus}
              </p>
              {sourceMode === "replay" && triggerError && !operatorToken && (
                <button
                  type="button"
                  disabled={interactionBusy}
                  onClick={() => {
                    switchPart("operator");
                    setDrawerOpen(true);
                  }}
                  className="rounded bg-emerald-500 px-2 py-0.5 text-[10.5px] font-bold text-slate-950"
                >
                  Đăng nhập Operator →
                </button>
              )}
            </div>
          )}

          {/* Hàng 2: Playback & Timeline */}
          {sourceMode === "replay" && <div data-tour="timeline-bar" className="flex flex-wrap items-center gap-1.5 text-xs">
            <button
              type="button"
              disabled={!bundle}
              onClick={() => {
                if (atEnd) seekTo(0);
                setPausedBanner(null);
                setPlaying((p) => !p);
              }}
              className="rounded-lg bg-emerald-500 px-3 py-1 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
            >
              {playing ? "⏸ Dừng" : atEnd ? "↻ Phát lại" : "▶ Phát"}
            </button>
            <button
              type="button"
              onClick={() => {
                const prev = findPrevKeyEventMinute(keyEventMinutes, minuteIndex);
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
                const next = findNextKeyEventMinute(keyEventMinutes, minuteIndex);
                if (next !== null) seekTo(next);
              }}
              className="rounded-lg bg-white/10 px-2.5 py-1 font-semibold hover:bg-white/20"
              title="Sự kiện tiếp theo"
            >
              ⏭ Sự kiện kế
            </button>
            <button
              type="button"
              aria-pressed={presentationMode}
              onClick={() => setPresentationMode((v) => !v)}
              className={`rounded px-2 py-1 text-[11px] font-semibold ${
                presentationMode ? "bg-amber-400 text-slate-950" : "bg-white/10 text-slate-200"
              }`}
              title="Tạm dừng ngắn tại các mốc sự kiện chính khi thuyết trình 3–5 phút"
            >
              Pause mốc chính
            </button>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setSpeedMode("auto")}
                className={`rounded px-2 py-1 text-[11px] font-semibold ${
                  speedMode === "auto" ? "bg-emerald-400 text-slate-950" : "bg-white/10 text-slate-200"
                }`}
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
          </div>}
        </div>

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
              onClick={() => engineRef.current?.applyPreset(key as CameraPresetKey)}
              className="rounded-lg px-2.5 py-1.5 font-medium text-slate-200 hover:bg-white/15"
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {sourceMode === "replay" && showKpiModal && bundle && <BattleKpiModal bundle={bundle} onClose={() => setShowKpiModal(false)} />}
      {showBattleModal && operatorGeneration !== undefined && (
        <BattleModeModal
          key={`battle-${operatorGeneration}-${liveAttemptId}`}
          stationProfileId={displayLiveSnapshot?.profileId ?? activeSnap?.profileId ?? "hybrid_9port"}
          sessionGeneration={operatorGeneration}
          onClose={() => setBattleModalOwner(null)}
        />
      )}
      <DemoSpotlightTour open={showTour} steps={TOUR_STEPS} onClose={() => setShowTour(false)} />
    </div>
  );
}
