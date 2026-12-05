"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { BattleModeModal } from "@/components/battle/BattleModeModal";
import { ChargingKiosk, newKioskAttempt } from "@/components/interactive/ChargingKiosk";
import { SpotlightTour, type TourStep } from "@/components/interactive/SpotlightTour";
import { OperatorControlPanel } from "@/components/operator/OperatorControlPanel";
import { ResidentPhonePanel } from "@/components/resident/ResidentPhonePanel";
import { StationSceneViewport } from "@/components/station/StationSceneViewport";
import type {
  CameraPresetKey,
  DualCanvasRenderer,
  GraphicsPresetMode,
  HardwareStats,
} from "@/components/station/engine/DualCanvasRenderer";
import { type GraphicsTier, type PickedObjectInfo } from "@/components/station/engine/StationScene3D";
import { resolveSceneLayout, sceneLayoutSignature, type SceneLayout } from "@/components/station/engine/sceneLayout";
import { unwrap } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { formatLiveClockStatus } from "@/lib/interactive/clockClient";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import {
  bookingSourceLabel,
  describeStationSituation,
  eventToToast,
  formatStationDateTime,
  isStationNightHour,
  type StationToast,
} from "@/lib/interactive/formatters";
import { LiveStationAdapter } from "@/lib/interactive/liveAdapter";
import { clearDemoRoleIfCurrent, getDemoApiClient, isDemoRoleSessionCurrent, useDemoRoleSession } from "@/lib/interactive/sessionStore";
import { usePublicObservation } from "@/lib/interactive/usePublicObservation";
import { useLiveClockStatus } from "@/lib/interactive/useLiveClockStatus";
import { getDemoGuestKiosk, getDemoInteractionMode, getDemoRunId, getDemoRunStatus, getDemoSimulationResetEnabled, useDemoRunEpoch, verifyDemoBackend } from "@/lib/interactive/connection";
import type { SocketStatus } from "@/lib/ws/client";
import { policyNameOf } from "@/lib/policies";

type WorkspaceRole = "resident" | "operator";

const EMPTY_LAYOUT: SceneLayout = resolveSceneLayout([]);
const WIDE_WORKSPACE = "(min-width: 1440px)";

function subscribeWidth(callback: () => void) {
  const query = window.matchMedia?.(WIDE_WORKSPACE);
  query?.addEventListener("change", callback);
  return () => query?.removeEventListener("change", callback);
}

interface LiveConnectionState {
  attemptId: number;
  generation: number;
  snapshot: DemoWorldSnapshot | null;
  layout: SceneLayout;
  socketStatus: SocketStatus;
  verification: symbol | null;
}

const TOUR_STEPS: readonly TourStep[] = [
  {
    id: "scene",
    target: "scene",
    title: "Không gian trạm sạc 3D LIVE",
    description:
      "Mọi xe, đầu nối, công suất lưới và hàng đợi trong khung 3D đều phản ánh trực tiếp Primary Live Runtime. Nhấn vào xe hoặc trụ sạc để xem chi tiết.",
    showLedLegend: true,
  },
  {
    id: "roles",
    target: "role-tabs",
    title: "Chuyển đổi 2 vai trò trên cùng trạm LIVE",
    description:
      "Cư dân có giao diện điện thoại (đặt lịch form, trợ lý AI, xem lịch, thông báo & thương lượng, hồ sơ) và đồng hồ tuân theo chế độ Freeze/Continuous của run. Ban quản lý giám sát trạm, duyệt HITL, hỏi AI Copilot và mở Battle Mode.",
  },
  {
    id: "battle",
    target: "battle-btn",
    title: "Battle Mode độc lập (chỉ Ban quản lý)",
    description:
      "Chạy 2 simulator hoàn toàn tách biệt với trạm LIVE trên cùng kịch bản và workload để đối chứng bất kỳ 2 policy nào từ registry.",
  },
];

export function InteractiveShowcase() {
  const epoch = useDemoRunEpoch();
  // A closed/reconnecting WS cannot discover a different server generation
  // on its own. Capability is public and carries no account data.
  useEffect(() => {
    const controller = new AbortController();
    const timer = setInterval(() => {
      if (getDemoRunId()) void verifyDemoBackend(controller.signal).catch(() => {});
    }, 2500);
    return () => { clearInterval(timer); controller.abort(); };
  }, []);
  return <RunWorkspace key={epoch} />;
}

function RunWorkspace() {
  const operatorSession = useDemoRoleSession("operator");
  const operatorGeneration = operatorSession?.generation;

  const [role, setRole] = useState<WorkspaceRole>("operator");
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [interactionBusy, setInteractionBusy] = useState(false);
  const [kioskBusy, setKioskBusy] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);
  const [kioskOpen, setKioskOpen] = useState(false);
  const [kioskFirstAttempt, setKioskFirstAttempt] = useState<string | null>(null);
  const wideWorkspace = useSyncExternalStore(subscribeWidth, () => window.matchMedia?.(WIDE_WORKSPACE)?.matches ?? false, () => false);
  const showRoleDrawer = drawerOpen && (!kioskOpen || wideWorkspace || interactionBusy);

  const [liveAttemptId, setLiveAttemptId] = useState(1);
  const [liveState, setLiveState] = useState<LiveConnectionState | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [toasts, setToasts] = useState<readonly StationToast[]>([]);

  const [battleModalOwner, setBattleModalOwner] = useState<{ generation: number; attemptId: number } | null>(null);
  const [showTour, setShowTour] = useState(false);

  const [presetMode, setPresetMode] = useState<GraphicsPresetMode>("auto");
  const [effectiveTier, setEffectiveTier] = useState<GraphicsTier | "custom">("medium");
  const [gfxMenuOpen, setGfxMenuOpen] = useState(false);
  const [nightOverride, setNightOverride] = useState<boolean | null>(null);
  const [labelsOn, setLabelsOn] = useState(true);
  const [stats, setStats] = useState<HardwareStats | null>(null);
  const [pickedTarget, setPickedTarget] = useState<{
    side: "left" | "right";
    kind: "vehicle" | "charger";
    id: string;
  } | null>(null);
  const [residentHero, setResidentHero] = useState<{ bookingId: string; connectorId: string | null } | null>(null);

  const engineRef = useRef<DualCanvasRenderer | null>(null);
  const workspaceRef = useRef<HTMLDivElement | null>(null);
  const hudRef = useRef<HTMLDivElement | null>(null);
  const seenEventIdsRef = useRef<Set<string>>(new Set());
  const activeVerification = useRef<symbol | null>(null);

  useEffect(() => {
    const workspace = workspaceRef.current;
    const hud = hudRef.current;
    if (!workspace || !hud || typeof ResizeObserver === "undefined") return;
    const measure = () => workspace.style.setProperty("--workspace-hud-clearance", `${hud.offsetHeight + 20}px`);
    const resize = new ResizeObserver(measure);
    resize.observe(hud);
    measure();
    return () => resize.disconnect();
  }, []);

  const currentLive =
    operatorGeneration !== undefined &&
    liveState !== null &&
    liveState.attemptId === liveAttemptId &&
    liveState.generation === operatorGeneration
      ? liveState
      : null;

  const observer = usePublicObservation();
  // The browser never borrows a privileged identity to observe the station. Resident view
  // always uses the privacy-safe projection, even if this browser has an Operator session.
  const detailed = role === "operator" && operatorSession !== null && currentLive?.snapshot !== null && currentLive?.snapshot !== undefined;
  const displayLiveSnapshot = detailed ? currentLive!.snapshot : observer.frame?.snapshot ?? null;
  const sceneSnapshot = useMemo(() => {
    if (!displayLiveSnapshot || role !== "resident" || !residentHero) return displayLiveSnapshot;
    const { bookingId, connectorId } = residentHero;
    let matched = false;
    const vehicles = displayLiveSnapshot.vehicles.map((v) => {
      const isHero = v.bookingId === bookingId || (connectorId !== null && v.connectorId === connectorId);
      if (isHero) matched = true;
      return isHero === v.isHero ? v : { ...v, isHero };
    });
    return matched ? { ...displayLiveSnapshot, vehicles } : displayLiveSnapshot;
  }, [displayLiveSnapshot, role, residentHero]);

  const verification = currentLive?.verification ?? null;
  const liveActionReady = verification !== null;
  const isLiveVerified = useCallback(() =>
    verification !== null && verification === activeVerification.current &&
    isDemoRoleSessionCurrent("operator", operatorGeneration),
  [verification, operatorGeneration]);
  const liveClock = useLiveClockStatus(liveActionReady, operatorGeneration, isLiveVerified);

  // Completed-run Battle is read/compute only: ownership and RBAC are verified by the API.
  // Never turn this capability into live mutation readiness.
  const completedVerified = getDemoRunStatus() === "completed" && observer.frame?.completed === true && !observer.error;
  const battleReady = liveActionReady || completedVerified;
  const battleReason = interactionBusy || kioskBusy ? "Đợi thao tác đang xử lý hoàn tất."
    : resetBusy ? "Đang reset mô phỏng."
    : kioskOpen ? "Đóng Charging Kiosk trước khi mở Battle."
    : !battleReady ? "Cần kết nối Live WebSocket hoặc snapshot run đã hoàn tất được xác minh."
    : null;
  const canOpenBattle = role === "operator" && operatorGeneration !== undefined && !battleReason;
  const showBattleModal =
    battleModalOwner !== null &&
    role === "operator" &&
    operatorGeneration !== undefined &&
    battleModalOwner.generation === operatorGeneration &&
    battleModalOwner.attemptId === liveAttemptId &&
    battleReady;
  const resetAvailable = getDemoSimulationResetEnabled();
  const canReset = resetAvailable && canOpenBattle && !showBattleModal;

  const displayReady = detailed ? liveActionReady : observer.ready;
  const completed = detailed ? currentLive?.socketStatus === "completed" : observer.frame?.completed;
  const liveDisconnected = detailed
    ? ["closed", "not_implemented", "stale_run", "unauthorized", "forbidden"].includes(currentLive?.socketStatus ?? "")
    : Boolean(observer.error);
  const isStaleDisplay = displayLiveSnapshot !== null && !displayReady && !completed;
  const liveStatusLabel = completed ? "Run kết thúc · Chỉ xem" : displayReady
    ? (detailed ? "Mô phỏng · Đã xác minh" : "Mô phỏng · Quan sát")
    : liveDisconnected ? "Mất kết nối · Đang thử lại" : "Đang xác minh mô phỏng";

  // Kết nối duy nhất tới Primary Live Runtime khi Operator đã xác thực.
  useEffect(() => {
    if (operatorGeneration === undefined) return;
    let active = true;
    const attempt = liveAttemptId;
    const generation = operatorGeneration;
    let socketStatus: SocketStatus = "connecting";
    let ready = false;
    let verification: symbol | null = null;
    let latest: { snapshot: DemoWorldSnapshot; layout: SceneLayout } | null = null;

    const publish = () => {
      const verified = ready && socketStatus === "open" ? latest : null;
      verification = verified ? verification ?? Symbol() : null;
      activeVerification.current = verification;
      const publishedVerification = verification;
      const status = socketStatus;
      const displayed = verified ?? (status === "completed" ? latest : null);
      setLiveState((prev) => {
        const sameAttempt = prev?.attemptId === attempt && prev.generation === generation;
        const previousLayout = sameAttempt ? prev.layout : EMPTY_LAYOUT;
        return {
          attemptId: attempt,
          generation,
          snapshot: displayed?.snapshot ?? (sameAttempt ? prev.snapshot : null),
          layout:
            displayed && sceneLayoutSignature(previousLayout) !== sceneLayoutSignature(displayed.layout)
              ? displayed.layout
              : previousLayout,
          socketStatus: status,
          verification: publishedVerification,
        };
      });
    };

    const adapter = new LiveStationAdapter({
      onSnapshot: (snap, nextLayout) => {
        if (!active) return;
        latest = { snapshot: snap, layout: nextLayout };
        if (socketStatus === "completed") publish();
        if (ready) {
          publish();
          setLiveError(null);
          const freshToasts: StationToast[] = [];
          for (const ev of snap.events) {
            if (seenEventIdsRef.current.has(ev.eventId)) continue;
            seenEventIdsRef.current.add(ev.eventId);
            const toast = eventToToast(ev, snap.policyId, snap.timezone);
            if (toast) freshToasts.push(toast);
          }
          if (freshToasts.length > 0) {
            setToasts((prev) => [...freshToasts, ...prev].slice(0, 3));
          }
        }
      },
      onReady: (nextReady) => {
        if (!active) return;
        ready = nextReady;
        if (!ready) setBattleModalOwner(null);
        if (ready) setLiveError(null);
        publish();
      },
      onStatus: (status) => {
        if (!active) return;
        socketStatus = status;
        if (status !== "open") {
          ready = false;
          setBattleModalOwner(null);
        }
        publish();
      },
      onError: (msg) => {
        if (active) setLiveError(msg);
      },
    });

    void adapter.start().catch((error: unknown) => {
      if (!active) return;
      setLiveError(error instanceof Error ? error.message : "Không kết nối được tới Primary Live Runtime.");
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
      if (activeVerification.current === verification) activeVerification.current = null;
      adapter.stop();
    };
  }, [operatorGeneration, liveAttemptId]);

  const handleSwitchRole = (nextRole: WorkspaceRole) => {
    if (interactionBusy || kioskBusy || resetBusy) return;
    if (nextRole !== "operator") setBattleModalOwner(null);
    setRole(nextRole);
  };

  const handleOpenBattle = () => {
    if (!canOpenBattle || (!completedVerified && !isLiveVerified()) || !isDemoRoleSessionCurrent("operator", operatorGeneration) || operatorGeneration === undefined) return;
    setBattleModalOwner({ generation: operatorGeneration, attemptId: liveAttemptId });
  };

  const handleReset = async () => {
    if (!canReset || !isDemoRoleSessionCurrent("operator", operatorGeneration) ||
        (!completedVerified && !isLiveVerified())) return;
    if (!window.confirm("Khởi động run mới? Các lịch đang hoạt động của run cũ sẽ kết thúc; tài khoản và lịch sử được giữ lại.")) return;
    const previousRun = getDemoRunId();
    setResetBusy(true);
    setResetError(null);
    try {
      const result = await unwrap(getDemoApiClient("operator").POST("/api/v1/operator/simulation/resets"));
      if (result.previous_run_id !== previousRun) throw new Error("Run đã thay đổi.");
      // Run epoch remounts the workspace and refreshes session generations when a new run is claimed.
      for (let i = 0; i < 30; i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        if (getDemoRunId() !== previousRun) return;
        await verifyDemoBackend().catch(() => {});
        if (getDemoRunId() !== previousRun) return;
      }
      throw new Error("Chưa xác minh được run mới. Kiểm tra Launcher hoặc thử kết nối lại.");
    } catch (err) {
      if (getDemoRunId() === previousRun) {
        setResetError(err instanceof Error ? err.message : "Reset mô phỏng thất bại.");
        setResetBusy(false);
      }
    }
  };

  const handleLiveRecovery = () => {
    if (interactionBusy) return;
    activeVerification.current = null;
    setLiveError(null);
    setBattleModalOwner(null);
    if (!operatorSession || role === "resident") {
      observer.refresh();
      return;
    }
    setLiveAttemptId((id) => id + 1);
    setLiveState(null);
  };

  const handlePick = useCallback((picked: { side: "left" | "right"; info: PickedObjectInfo } | null) => {
    if (!picked) {
      setPickedTarget(null);
      return;
    }
    setPickedTarget({ side: picked.side, kind: picked.info.kind, id: picked.info.id });
  }, []);

  const inspectedDetail = useMemo(() => {
    if (!pickedTarget || !displayLiveSnapshot) return null;
    const snap = displayLiveSnapshot;
    if (snap.publicView) {
      if (pickedTarget.kind === "vehicle") {
        const v = snap.vehicles.find(x => x.bookingId === pickedTarget.id);
        return v ? { title: "Xe minh họa", subtitle: "Quan sát chỉ đọc", details: [v.connectorId ?? "Đang chờ", "Thông tin phiên sạc riêng tư không hiển thị."] } : null;
      }
      const bays = snap.bays.filter(b => b.cabinetId === pickedTarget.id);
      return bays.length ? { title: `Trụ sạc ${pickedTarget.id}`, subtitle: "Quan sát chỉ đọc", details: bays.map(b => `${b.connectorId}: ${b.status === "fault" ? "Lỗi" : b.occupiedBookingId ? "Có xe" : b.status === "idle" ? "Trống" : "Đang bận"}`) } : null;
    }
    if (pickedTarget.kind === "vehicle") {
      const v = snap.vehicles.find((x) => x.bookingId === pickedTarget.id);
      if (!v) return null;
      return {
        title: v.displayName,
        subtitle: `${v.vehicleModelLabel ?? v.vehicleModel} · ${bookingSourceLabel(v.bookingSource)}`,
        details: [
          v.bestEffort ? `Best effort · ${v.deadlineIso ? `Giờ rời ${formatStationDateTime(v.deadlineIso, snap.timezone)}` : "Không khai báo giờ rời"}` : `Hạn ${formatStationDateTime(v.deadlineIso, snap.timezone)}`,
          `Trạng thái: ${v.physicalState}${v.atRisk ? " (nguy cơ trễ hạn)" : ""}`,
          v.socNowPct === null
            ? "Pin: chưa có dữ liệu"
            : `Pin: ${v.socEvidence === "estimated" ? "ước tính " : ""}${v.socNowPct.toFixed(1)}% → ${v.socTargetPct}%`,
          `Công suất: ${v.powerKw.toFixed(1)} kW`,
          `Cổng: ${v.connectorId ?? "Đang xếp hàng"}`,
        ],
      };
    }
    const bays = snap.bays.filter((b) => b.cabinetId === pickedTarget.id);
    if (bays.length === 0) return null;
    return {
      title: `Trụ sạc ${pickedTarget.id}`,
      subtitle: `${policyNameOf(snap.policyId)} · Profile ${snap.profileId}`,
      details: bays.map(
        (b) => `${b.connectorId}: ${({idle:"Trống",charging:"Đang sạc",throttled:"Giảm tải",paused:"Tạm dừng",finished:"Sạc xong",fault:"Sự cố"})[b.status]} (${b.powerKw.toFixed(1)}/${b.maxPowerKw} kW) · Xe: ${b.occupiedBookingId ?? "Trống"}`,
      ),
    };
  }, [pickedTarget, displayLiveSnapshot]);

  const activeLayout = detailed && currentLive ? currentLive.layout : observer.frame?.layout ?? EMPTY_LAYOUT;
  const effectiveNight =
    nightOverride !== null
      ? nightOverride
      : displayLiveSnapshot
        ? isStationNightHour(displayLiveSnapshot.stationNowIso, displayLiveSnapshot.timezone)
        : false;
  const interactiveScenario = displayLiveSnapshot?.interactiveScenario;
  const clockStatus = detailed ? liveClock.status : observer.clock;
  const kioskAvailable = getDemoGuestKiosk() && !completed;
  const applyPublicClock = observer.apply;
  const applyOperatorClock = liveClock.apply;
  const applyKioskClock = useCallback((status: NonNullable<typeof clockStatus>) => {
    applyPublicClock(status);
    applyOperatorClock(status);
  }, [applyPublicClock, applyOperatorClock]);

  return (
    <div ref={workspaceRef} className="relative h-screen w-screen overflow-hidden bg-[#0d1318] text-[#eef3f5] select-none">
      {/* Fullscreen 3D Live Station Scene */}
      <div className="absolute inset-0" data-tour="scene">
        <StationSceneViewport
          layout={activeLayout}
          left={showBattleModal ? null : sceneSnapshot}
          mode="single"
          graphics={presetMode}
          labelsVisible={labelsOn}
          night={effectiveNight}
          showControls={false}
          onEngineReady={(engine) => {
            engineRef.current = engine;
          }}
          onStats={setStats}
          onPick={handlePick}
          onConfigSync={(_cfg, tier) => setEffectiveTier(tier)}
        />
      </div>

      {/* Top HUD */}
      <div className="pointer-events-none absolute inset-x-0 top-0 bottom-[84px] z-40 flex flex-col gap-2 p-3 sm:bottom-[58px]">
        <div ref={hudRef} className="flex shrink-0 flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* Station identity & Live scenario status */}
          <div className="pointer-events-auto flex items-center gap-3 rounded-xl border border-white/15 bg-[#10171de0] px-3 py-2 backdrop-blur-md">
            <div>
              <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
                <span>ChargePilot</span>
                <span
                  className={`rounded px-1.5 py-0.5 text-[10.5px] font-bold ${
                    displayReady ? "bg-emerald-500/25 text-emerald-200" : "bg-amber-500/25 text-amber-200"
                  }`}
                >
                  {liveStatusLabel}
                </span>
                {displayLiveSnapshot && (
                  <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10.5px] text-slate-200">
                    {displayLiveSnapshot.stationId ?? displayLiveSnapshot.profileId} · {displayLiveSnapshot.bays.length} cổng
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-300">
                {interactiveScenario
                  ? `${interactiveScenario.name.replace(/ · S\d+$/, "")} · Bắt đầu ${formatStationDateTime(interactiveScenario.started_at, displayLiveSnapshot?.timezone)} · ${Math.floor(interactiveScenario.duration_minutes / 60)}h · ${interactiveScenario.elapsed_minutes}/${interactiveScenario.duration_minutes} phút`
                  : displayReady && displayLiveSnapshot
                    ? `Trạm LIVE (${role === "resident" ? "Góc nhìn Cư dân" : "Góc nhìn Ban quản lý"}) · ${describeStationSituation(displayLiveSnapshot)}`
                    : "Trạm mô phỏng · Chờ dữ liệu đã xác minh"}
              </p>
            </div>
          </div>

          {/* Role switch, Battle Mode, Drawer toggle */}
          <div
            className="pointer-events-auto flex flex-wrap items-center gap-1 rounded-xl border border-white/15 bg-[#10171de0] p-1 text-xs backdrop-blur-md"
            data-tour="role-tabs"
          >
            <button
              type="button"
              disabled={interactionBusy || kioskBusy || resetBusy}
              onClick={() => handleSwitchRole("resident")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                role === "resident" ? "bg-emerald-500 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              1. Cư dân
            </button>
            <button
              type="button"
              disabled={interactionBusy || kioskBusy || resetBusy}
              onClick={() => handleSwitchRole("operator")}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                role === "operator" ? "bg-sky-400 text-slate-950" : "text-slate-200 hover:bg-white/15"
              }`}
            >
              2. Ban quản lý
            </button>

            {role === "operator" && operatorSession !== null && (
              <button
                type="button"
                data-tour="battle-btn"
                disabled={!canOpenBattle}
                title={
                  canOpenBattle
                    ? "Mở đối chứng Battle Mode độc lập"
                    : battleReason ?? "Đăng nhập Operator trước khi mở Battle"
                }
                onClick={handleOpenBattle}
                className="rounded-lg bg-amber-500/25 px-2.5 py-1.5 font-semibold text-amber-100 hover:bg-amber-500/40 disabled:opacity-50"
              >
                ⚔️ Battle Mode
              </button>
            )}

            {liveDisconnected && (
              <button
                type="button"
                disabled={interactionBusy}
                onClick={handleLiveRecovery}
                className="rounded-lg bg-amber-400 px-2.5 py-1.5 font-semibold text-slate-950 disabled:opacity-50"
              >
                Thử kết nối lại
              </button>
            )}

            <button
              type="button"
              disabled={kioskBusy || interactionBusy && drawerOpen || kioskOpen && !wideWorkspace}
              onClick={() => {
                if (!interactionBusy || !drawerOpen) setDrawerOpen((o) => !o);
              }}
              className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
                drawerOpen
                  ? "bg-white/20 text-white"
                  : role === "resident"
                    ? "bg-emerald-500/25 text-emerald-100 hover:bg-emerald-500/40"
                    : "bg-sky-500/25 text-sky-100 hover:bg-sky-500/40"
              }`}
            >
              {role === "resident" ? "📱 Giao diện Cư dân" : "🛠️ Bảng Ban quản lý"}
            </button>
          </div>

          {/* Graphics & View controls */}
          <div className="pointer-events-auto relative flex flex-wrap items-center gap-1.5 rounded-xl border border-white/15 bg-[#10171de0] p-1.5 text-xs backdrop-blur-md">
            <button
              type="button"
              onClick={() => setGfxMenuOpen((o) => !o)}
              className="rounded-lg bg-white/10 px-2 py-1.5 font-semibold hover:bg-white/20"
            >
              ⚙ {presetMode === "auto" ? `Tự động (${effectiveTier === "high" ? "Cao" : effectiveTier === "low" ? "Thấp" : "Trung"})` : presetMode}
            </button>
            {gfxMenuOpen && (
              <div className="absolute top-11 right-0 z-30 flex w-44 flex-col gap-1 rounded-xl border border-white/15 bg-[#0f171ef5] p-2 shadow-xl">
                {(["auto", "low", "medium", "high"] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => {
                      setPresetMode(mode);
                      setGfxMenuOpen(false);
                    }}
                    className={`rounded-lg px-2.5 py-1.5 text-left text-xs ${
                      presetMode === mode ? "bg-emerald-500 font-bold text-slate-950" : "hover:bg-white/10"
                    }`}
                  >
                    {mode === "auto" ? "Tự động" : mode === "low" ? "Thấp" : mode === "medium" ? "Trung bình" : "Cao"}
                  </button>
                ))}
                {stats && (
                  <div className="border-t border-white/10 pt-1 text-[10px] text-slate-400">
                    {stats.fps} FPS · {stats.drawCalls} draw calls
                  </div>
                )}
              </div>
            )}
            <button
              type="button"
              onClick={() => setNightOverride((n) => (n === null ? !effectiveNight : !n))}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
            >
              {effectiveNight ? "🌙 Đêm" : "☀ Ngày"}
            </button>
            <button
              type="button"
              onClick={() => setLabelsOn((l) => !l)}
              className="rounded-lg bg-white/10 px-2 py-1.5 hover:bg-white/20"
            >
              {labelsOn ? "Ẩn nhãn" : "Hiện nhãn"}
            </button>
            <button
              type="button"
              aria-label="Hướng dẫn từng bước"
              onClick={() => setShowTour(true)}
              className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 font-bold hover:bg-emerald-500 hover:text-slate-950"
            >
              ?
            </button>
          </div>
        </div>

        {/* Live Telemetry & Authoritative Clock Strip */}
        <div className="flex flex-wrap items-center gap-2">
          {displayLiveSnapshot && (
            <div className="pointer-events-auto flex flex-wrap items-center gap-2 rounded-xl border border-emerald-400/30 bg-[#10171dd9] px-3 py-1.5 text-xs backdrop-blur-md">
              <span className="font-bold text-emerald-300">{policyNameOf(displayLiveSnapshot.policyId)}</span>
              <span className="text-slate-200">
                Lưới: <b>{displayLiveSnapshot.gridInputKw.toFixed(1)}</b> / {displayLiveSnapshot.gridInputLimitKw.toFixed(1)} kW
              </span>
              <span className="text-slate-300">· {describeStationSituation(displayLiveSnapshot)}</span>
              {isStaleDisplay && (
                <span className="rounded bg-amber-500/25 px-1.5 py-0.5 text-[10.5px] font-bold text-amber-200">
                  Dữ liệu cũ · Chưa xác minh lại
                </span>
              )}
            </div>
          )}

          <div
            data-testid="workspace-clock-status"
            className="pointer-events-auto rounded-xl border border-white/15 bg-[#10171dd9] px-3 py-1.5 font-mono text-[11px] text-slate-200 backdrop-blur-md"
          >
            {formatLiveClockStatus(clockStatus, displayLiveSnapshot?.timezone)}
          </div>
        </div>

        {role === "operator" && operatorSession && liveError && (
          <div
            role="alert"
            className="pointer-events-auto max-w-xl rounded-xl border border-rose-400/40 bg-rose-950/85 px-3 py-2 text-xs text-rose-100 backdrop-blur-md"
          >
            {liveError}
          </div>
        )}
          {!kioskOpen && (
            <button type="button" aria-label="Đến trực tiếp" aria-expanded={kioskOpen}
              disabled={interactionBusy || kioskBusy || showBattleModal || resetBusy}
              onClick={() => {
                if (kioskFirstAttempt === null) setKioskFirstAttempt(newKioskAttempt());
                setKioskOpen(true);
              }}
              className="pointer-events-auto flex shrink-0 items-center gap-2 self-start rounded-xl border border-violet-400/50 bg-[#25213be8] px-3 py-2 text-xs font-bold text-violet-100 hover:bg-[#362952] disabled:opacity-50">
              <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                <path d="M5 17H3v-5l3-2 2-5h8l2 5 3 2v5h-2M8 17h8M6 10h12" />
                <circle cx="6.5" cy="17" r="1.5"/><circle cx="17.5" cy="17" r="1.5"/>
              </svg>
              Đến trực tiếp
            </button>
          )}
        </div>
        <div className="flex min-h-0 flex-col items-start">
          {kioskFirstAttempt !== null && <ChargingKiosk initialAttempt={kioskFirstAttempt}
            open={kioskOpen && (wideWorkspace || !interactionBusy)} onClose={() => setKioskOpen(false)}
            available={kioskAvailable} runId={getDemoRunId()} mode={getDemoInteractionMode()}
            clock={clockStatus} timezone={displayLiveSnapshot?.timezone}
            remainingMinutes={interactiveScenario && interactiveScenario.duration_minutes - interactiveScenario.elapsed_minutes}
            onClock={applyKioskClock} onRefresh={observer.refresh} onBusy={setKioskBusy} />}
        </div>
      </div>

      {/* Unverified / Disconnected Live Overlay (when no snapshot yet) */}
      {!displayLiveSnapshot && !drawerOpen && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center p-4">
          <div className="pointer-events-auto max-w-md rounded-2xl border border-white/20 bg-[#0f171ef0] p-5 text-center text-xs shadow-2xl backdrop-blur-md">
            <h2 className="text-base font-bold text-white">Chưa kết nối tới Primary Live Runtime</h2>
            <p className="mt-2 text-slate-300">
              Đang chờ dữ liệu quan sát từ máy chủ mô phỏng. Không sử dụng dữ liệu mẫu.
            </p>
            <button
              type="button"
              onClick={handleLiveRecovery}
              className="mt-4 rounded-lg bg-emerald-500 px-4 py-2 font-bold text-slate-950 hover:bg-emerald-400"
            >
              Thử kết nối lại
            </button>
          </div>
        </div>
      )}

      {/* Right Role Panel Host (Resident Phone OR Operator Control Panel) */}
      <div data-testid="workspace-right-controls" className="pointer-events-none fixed top-[max(84px,var(--workspace-hud-clearance,84px))] right-3 bottom-3 z-30 grid max-w-[calc(100vw-24px)] grid-rows-[minmax(0,1fr)_auto] gap-3 min-[1440px]:top-[84px]">
        <div className="flex min-h-0 justify-end">
          {showRoleDrawer && (role === "resident" ? (
            <ResidentPhonePanel
              liveReady={observer.ready}
              interactionMode={getDemoInteractionMode()}
              isLiveVerified={observer.isVerified}
              snapshot={observer.frame?.snapshot ?? null}
              clockStatus={observer.clock}
              onClose={() => {
                if (!interactionBusy) setDrawerOpen(false);
              }}
              onSwitchToOperator={() => handleSwitchRole("operator")}
              onClockStatusChange={observer.apply}
              onClockRefresh={observer.refresh}
              onInteractionBusyChange={setInteractionBusy}
              onHeroBookingChange={setResidentHero}
            />
          ) : (
            <OperatorControlPanel
              liveReady={liveActionReady && !resetBusy}
              interactionMode={getDemoInteractionMode()}
              isLiveVerified={isLiveVerified}
              snapshot={currentLive?.snapshot ?? null}
              clockStatus={liveClock.status}
              selectedCabinet={pickedTarget?.kind === "charger" ? pickedTarget.id : null}
              selectedBooking={pickedTarget?.kind === "vehicle" ? pickedTarget.id : null}
              onSelectCabinet={(id) => setPickedTarget({side: "left", kind: "charger", id})}
              onSelectBooking={(id) => setPickedTarget({side: "left", kind: "vehicle", id})}
              battleOpen={showBattleModal}
              canOpenBattle={canOpenBattle}
              battleReason={battleReason}
              resetAvailable={resetAvailable}
              canReset={canReset}
              resetBusy={resetBusy}
              resetError={resetError}
              onReset={() => void handleReset()}
              onOpenBattle={handleOpenBattle}
              onClose={() => {
                if (!interactionBusy) setDrawerOpen(false);
              }}
              onSwitchToResident={() => handleSwitchRole("resident")}
              onClockStatusChange={liveClock.apply}
              onClockRefresh={liveClock.refresh}
              onInteractionBusyChange={setInteractionBusy}
            />
          ))}
        </div>
        {/* Keep presets in a dedicated row, never underneath either drawer. */}
        <div role="group" aria-label="Góc nhìn camera" className="pointer-events-auto flex max-w-full flex-wrap justify-end gap-1 justify-self-end rounded-xl border border-white/15 bg-[#10171de0] p-1.5 text-xs backdrop-blur-md">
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

      {/* Live event toasts */}
      {!kioskOpen && role === "operator" && operatorSession !== null && toasts.length > 0 && (
        <div className="pointer-events-none fixed bottom-16 left-3 z-20 flex w-80 flex-col gap-1.5">
          {toasts.map((t) => (
            <div
              key={t.id}
              className="pointer-events-auto rounded-xl border border-white/15 bg-[#10171de8] px-3 py-2 text-xs shadow-lg backdrop-blur-md"
            >
              <div className="font-bold text-white">{t.title}</div>
              <div className="text-[11px] text-slate-300">{t.detail}</div>
            </div>
          ))}
        </div>
      )}

      {/* Inspected 3D vehicle / charger card */}
      {inspectedDetail && (!kioskOpen || wideWorkspace) && (
        <div className="pointer-events-auto fixed bottom-16 left-1/2 z-20 w-80 -translate-x-1/2 rounded-xl border border-white/20 bg-[#0f171ef0] p-3 text-xs shadow-2xl backdrop-blur-md">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="font-bold text-white">{inspectedDetail.title}</div>
              <div className="text-[10.5px] text-slate-300">{inspectedDetail.subtitle}</div>
            </div>
            <button
              type="button"
              onClick={() => setPickedTarget(null)}
              className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] hover:bg-white/20"
            >
              ✕
            </button>
          </div>
          <ul className="mt-2 flex flex-col gap-0.5 text-[11px] text-slate-200">
            {inspectedDetail.details.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Independent Battle Mode Modal (G4 v2 contract preserved) */}
      {showBattleModal && operatorGeneration !== undefined && (
        <BattleModeModal
          key={`battle-${operatorGeneration}-${liveAttemptId}`}
          stationProfileId={displayLiveSnapshot?.profileId ?? "hybrid_9port"}
          sessionGeneration={operatorGeneration}
          onClose={() => setBattleModalOwner(null)}
        />
      )}

      <SpotlightTour open={showTour} steps={TOUR_STEPS} onClose={() => setShowTour(false)} />
    </div>
  );
}
