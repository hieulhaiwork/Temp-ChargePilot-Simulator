"use client";

import { useCallback, useLayoutEffect, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";

import { CopilotPanel } from "@/components/copilot/CopilotPanel";
import { RoleLoginForm } from "@/components/interactive/RoleLoginForm";
import { OperatorApprovalsView, type OperatorApprovalsSubTab } from "@/components/operator/OperatorApprovalsView";
import { OperatorStationView } from "@/components/operator/OperatorStationView";
import { ChatPanel } from "@/components/resident/ChatPanel";
import { RoleSessionProvider } from "@/lib/interactive/RoleSessionProvider";
import { formatLiveClockStatus, useDemoClockFreeze, type DemoClockStatus } from "@/lib/interactive/clockClient";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import { InteractionBusyProvider } from "@/lib/interactive/interactionBusy";
import { clearDemoRoleIfCurrent, useDemoRoleSession } from "@/lib/interactive/sessionStore";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";

type OperatorTab = "overview" | "schedule" | "approvals" | "copilot";

export interface OperatorControlPanelProps {
  liveReady: boolean;
  interactionMode?: "freeze" | "continuous";
  isLiveVerified?: () => boolean;
  snapshot: DemoWorldSnapshot | null;
  selectedCabinet?: string | null;
  selectedBooking?: string | null;
  onSelectCabinet?: (id: string) => void;
  onSelectBooking?: (id: string) => void;
  clockStatus?: DemoClockStatus | null;
  battleOpen?: boolean;
  canOpenBattle: boolean;
  onOpenBattle: () => void;
  battleReason?: string | null;
  resetAvailable?: boolean;
  canReset?: boolean;
  resetBusy?: boolean;
  resetError?: string | null;
  onReset?: () => void;
  onClose: () => void;
  onSwitchToResident: () => void;
  onClockStatusChange?: (status: DemoClockStatus) => void;
  onClockRefresh?: () => void;
  onInteractionBusyChange?: (busy: boolean) => void;
}

export function OperatorControlPanel(props: OperatorControlPanelProps) {
  const session = useDemoRoleSession("operator");
  return <ScopedOperatorPanel key={`operator:${session?.generation ?? "anonymous"}`} {...props} />;
}

function ScopedOperatorPanel({
  liveReady,
  interactionMode = "freeze",
  isLiveVerified,
  snapshot,
  selectedCabinet, selectedBooking, onSelectCabinet, onSelectBooking,
  clockStatus,
  battleOpen = false,
  canOpenBattle, onOpenBattle, battleReason,
  resetAvailable, canReset, resetBusy, resetError, onReset,
  onClose, onSwitchToResident,
  onClockStatusChange,
  onClockRefresh,
  onInteractionBusyChange,
}: OperatorControlPanelProps) {
  const operatorSession = useDemoRoleSession("operator");
  const [tab, setTab] = useState<OperatorTab>("overview");
  const [expanded, setExpanded] = useState(false);
  const [approvalsSubTab, setApprovalsSubTab] = useState<OperatorApprovalsSubTab>("pending");
  const [decisionNeedsFreeze, setDecisionNeedsFreeze] = useState(false);
  const [interactionBusy, setInteractionBusy] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const exitBlocked = interactionBusy || loggingOut || Boolean(resetBusy);
  useLayoutEffect(() => {
    onInteractionBusyChange?.(exitBlocked);
  }, [exitBlocked, onInteractionBusyChange]);
  useLayoutEffect(() => () => onInteractionBusyChange?.(false), [onInteractionBusyChange]);

  const tabRequiresFreeze = tab === "copilot" || (tab === "approvals" && decisionNeedsFreeze);
  const needsLiveFreeze = interactionMode === "freeze" && operatorSession !== null && (interactionBusy || (!battleOpen && tabRequiresFreeze));
  const holdActive = needsLiveFreeze && (liveReady || interactionBusy);
  const freeze = useDemoClockFreeze({
    active: holdActive,
    role: "operator",
    sessionGeneration: operatorSession?.generation,
    reason: "operator_copilot",
    onClockStatusChange: liveReady && !loggingOut ? onClockStatusChange : undefined,
    onClockRefresh,
  });
  const { isHeld } = freeze;
  const continuousClockReady = interactionMode !== "continuous" || Boolean(clockStatus);
  const canWrite = useCallback((requiresHold = true) =>
    liveReady && continuousClockReady && !loggingOut && isLiveVerified?.() !== false && (!requiresHold || interactionMode === "continuous" || isHeld()),
  [liveReady, continuousClockReady, loggingOut, isLiveVerified, interactionMode, isHeld]);

  const handleLogout = async () => {
    if (exitBlocked || !operatorSession) return;
    flushSync(() => setLoggingOut(true));
    try {
      if (holdActive) await freeze.release();
    } finally {
      clearDemoRoleIfCurrent("operator", operatorSession.generation);
      setLoggingOut(false);
    }
  };

  const verifiedClock = liveReady ? (clockStatus === undefined ? freeze.clock : clockStatus) : null;
  const stationClock = useMemo<StationClockSnapshot | null>(() => {
    const activeClock = liveReady && freeze.phase === "frozen" ? freeze.clock : verifiedClock;
    if (!activeClock) return null;
    return {
      stationNowIso: activeClock.station_now,
      timezone: snapshot?.timezone ?? "Asia/Ho_Chi_Minh",
      paused: activeClock.paused,
      timeScale: activeClock.time_scale,
      state: activeClock.state,
      pauseReason: activeClock.pause_reason ?? null,
      activeHoldCount: activeClock.active_hold_count,
      safetyHold: activeClock.safety_hold,
    };
  }, [freeze.clock, freeze.phase, liveReady, verifiedClock, snapshot?.timezone]);

  const unavailableMessage = loggingOut
    ? "Đang kết thúc phiên tương tác…"
    : !liveReady
      ? "Chờ xác minh kết nối trạm LIVE để mở thao tác vận hành."
      : !continuousClockReady ? "Đang xác minh đồng hồ trạm Continuous…" : null;
  const freezeReady = !unavailableMessage && (interactionMode === "continuous" || freeze.phase === "frozen");
  const copilotReady = freezeReady;
  const keepCopilotMounted = copilotReady || interactionBusy;

  return (
    <RoleSessionProvider role="operator" canWrite={canWrite}>
    <aside
      aria-label="Bảng điều khiển Ban quản lý"
      className={`pointer-events-auto flex h-full min-h-0 max-h-full max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-2xl border border-slate-600 bg-[#101923f8] text-xs text-slate-100 shadow-2xl backdrop-blur-md ${operatorSession ? expanded ? "w-[1020px]" : "w-[620px]" : "w-[420px]"}`}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2 border-b border-white/10 px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold tracking-wider uppercase">
            <span className="text-sky-300">CHARGEPILOT / OPERATOR</span>
            {operatorSession && (
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9.5px] text-emerald-200">
                {operatorSession.displayName}
              </span>
            )}
          </div>
          <h2 className="mt-0.5 text-sm font-bold text-white">Trung tâm vận hành trạm</h2>
        </div>
        <div className="flex items-center gap-1.5">
          {operatorSession && <button type="button" disabled={exitBlocked} aria-pressed={expanded} onClick={() => setExpanded(v => !v)}
            className="rounded-lg bg-white/10 px-2.5 py-1 font-semibold hover:bg-white/20">{expanded ? "Thu gọn" : "Mở rộng"}</button>}
          {operatorSession && (
            <button
              type="button"
              disabled={exitBlocked}
              onClick={() => void handleLogout()}
              className="rounded-lg bg-white/10 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-rose-500/30 disabled:opacity-45"
            >
              Đăng xuất Operator
            </button>
          )}
          <button
            type="button"
            disabled={exitBlocked}
            onClick={onClose}
            aria-label="Đóng bảng ban quản lý"
            className="rounded-lg bg-white/10 px-2.5 py-1 font-bold hover:bg-white/20 disabled:opacity-45"
          >
            ✕
          </button>
        </div>
      </div>

      {/* Freeze / Live monitoring status banner */}
      {operatorSession && (
        <div
          data-testid="live-freeze-banner"
          className={`flex items-center justify-between gap-2 border-b border-white/10 px-3 py-1.5 text-[11px] ${
            needsLiveFreeze && liveReady && freeze.phase === "error"
              ? "bg-rose-950/70 text-rose-100"
              : verifiedClock?.paused
                ? "bg-sky-500/15 text-sky-100"
                : verifiedClock
                  ? "bg-emerald-500/15 text-emerald-100"
                  : "bg-amber-500/15 text-amber-100"
          }`}
        >
          <span>
            {!needsLiveFreeze && "Quan sát trạm LIVE · "}
            {interactionMode === "continuous" && "Continuous · "}{formatLiveClockStatus(verifiedClock, snapshot?.timezone)}
            {needsLiveFreeze && (unavailableMessage
              ? ` · ${unavailableMessage}`
              : freeze.phase === "error"
                ? ` · ${freeze.error ?? "Máy chủ chưa xác nhận yêu cầu tạm dừng."}`
                : freeze.phase === "acquiring"
                  ? " · Đang yêu cầu tạm dừng…"
                  : "")}
          </span>
          {needsLiveFreeze && freeze.phase === "error" && !unavailableMessage && (
            <button
              type="button"
              onClick={freeze.retry}
              disabled={exitBlocked}
              className="shrink-0 rounded bg-white/15 px-2 py-0.5 text-[10.5px] font-bold hover:bg-white/25"
            >
              Thử lại
            </button>
          )}
        </div>
      )}

      {/* Tabs */}
      {operatorSession && (
        <div role="tablist" aria-label="Chức năng ban quản lý" className="grid grid-cols-2 gap-1 border-b border-white/10 bg-black/25 p-2 text-xs sm:grid-cols-4">
          {(
            [
              ["overview", "Tổng quan"],
              ["schedule", "Phiên & Lịch"],
              ["approvals", "Cảnh báo & Duyệt HITL"],
              ["copilot", "AI Copilot"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              disabled={exitBlocked}
              onClick={() => {
                if (exitBlocked) return;
                if (id !== "approvals") setDecisionNeedsFreeze(false);
                setTab(id);
              }}
              className={`rounded-lg py-1.5 font-semibold disabled:opacity-50 ${
                tab === id ? "bg-sky-500 text-slate-950" : "bg-white/5 text-slate-200 hover:bg-white/15"
              }`}
            >
              {label}{id === "approvals" && <PendingApprovalCount liveReady={liveReady} poll={tab !== "approvals"} />}
            </button>
          ))}
        </div>
      )}

      {/* Body */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {!operatorSession ? (
          <RoleLoginForm role="operator" />
        ) : (
          <InteractionBusyProvider onBusyChange={setInteractionBusy}>
            <StationClockContext.Provider value={stationClock}>
                {(tab === "overview" || tab === "schedule") && <OperatorStationView
                  snapshot={snapshot} liveReady={liveReady} view={tab} selectedCabinet={selectedCabinet} selectedBooking={selectedBooking}
                  onSelectCabinet={onSelectCabinet} onSelectBooking={onSelectBooking}
                  onOpenAlerts={() => { if (!exitBlocked) setTab("approvals"); }}
                  onOpenCopilot={() => { if (!exitBlocked) setTab("copilot"); }}
                />}
                {tab === "approvals" && (
                  <OperatorApprovalsView
                    liveReady={liveReady}
                    subTab={approvalsSubTab}
                    onSubTabChange={(next) => {
                      if (!exitBlocked) setApprovalsSubTab(next);
                    }}
                    onNeedsFreezeChange={setDecisionNeedsFreeze}
                    freezeReady={freezeReady}
                    freezeError={freeze.phase === "error" && !unavailableMessage}
                    freezeMessage={
                      unavailableMessage ??
                      (freeze.phase === "error"
                        ? "Không thể xác nhận tạm dừng đồng hồ trạm. Hãy bấm Thử lại trước khi duyệt HITL."
                        : "Đang xác nhận đóng băng đồng hồ mô phỏng trước khi mở thao tác duyệt HITL…")
                    }
                    onRetryFreeze={freeze.retry}
                  />
                )}
                {tab === "copilot" && (
                  <>
                    {!copilotReady && (
                      <div
                        role={freeze.phase === "error" && !unavailableMessage ? "alert" : "status"}
                        className="m-3 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-[11px] text-amber-100"
                      >
                        {unavailableMessage ??
                          (freeze.phase === "error"
                            ? "Không thể xác nhận tạm dừng đồng hồ trạm. Hãy bấm Thử lại hoặc đóng bảng điều khiển."
                            : "Đang xác nhận đóng băng đồng hồ mô phỏng trước khi mở thao tác vận hành…")}
                      </div>
                    )}
                    {keepCopilotMounted && (
                      <div hidden={!copilotReady} inert={!copilotReady}>
                        <div className="flex flex-col gap-2 bg-white/95 text-slate-900">
                          <ChatPanel role="operator" embedded />
                          <details className="border-t border-slate-200 p-2 text-xs">
                            <summary className="cursor-pointer font-semibold text-slate-700">
                              Biểu mẫu phân tích AI-4 (WHY / WHAT-IF)
                            </summary>
                            <div className="mt-2">
                              <CopilotPanel role="operator" structuredOnly />
                            </div>
                          </details>
                        </div>
                      </div>
                    )}
                  </>
                )}
            </StationClockContext.Provider>
          </InteractionBusyProvider>
        )}
      </div>
      {operatorSession && <div className="flex flex-col gap-1 border-t border-white/10 p-2">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" disabled={!canOpenBattle || exitBlocked || battleOpen} onClick={onOpenBattle}
            title={battleReason ?? "Mở đối chứng độc lập"} className="rounded-lg bg-amber-500/25 px-2 py-1 font-semibold text-amber-100 disabled:opacity-45">
            Mở Battle Mode
          </button>
          {resetAvailable && <button type="button" disabled={!canReset || exitBlocked} onClick={onReset}
            className="rounded-lg bg-white/10 px-2 py-1 text-slate-100 disabled:opacity-45">Reset mô phỏng</button>}
        </div>
        {battleReason && <p className="text-[11px] text-slate-300">{battleReason}</p>}
        {resetBusy && <p role="status" className="text-xs text-sky-200">Đang khởi động run mới…</p>}
        {resetError && <p role="alert" className="text-xs text-rose-200">{resetError}</p>}
        <div className="flex justify-end">
        <button type="button" disabled={exitBlocked} onClick={onSwitchToResident} className="rounded px-2 py-1 text-emerald-200 hover:bg-white/10 disabled:opacity-45">← Sang giao diện Cư dân</button>
        </div>
      </div>}
    </aside>
    </RoleSessionProvider>
  );
}


function PendingApprovalCount({liveReady, poll}: {liveReady: boolean; poll: boolean}) {
  const api = useApiClient();
  const query = useQuery({
    queryKey: ["operator", "approvals"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/approvals")),
    enabled: liveReady && poll,
    refetchInterval: liveReady && poll ? 4000 : false,
  });
  if (!liveReady || query.isError || !Array.isArray(query.data)) return null;
  const count = query.data.filter(a => a.status === "pending").length;
  return <span aria-label={`${count} yêu cầu đang chờ`} className={`ml-1 inline-block rounded-full px-1.5 text-[10px] ${count ? "bg-amber-400 text-slate-950" : "bg-white/15 text-slate-200"}`}>{count}</span>;
}
