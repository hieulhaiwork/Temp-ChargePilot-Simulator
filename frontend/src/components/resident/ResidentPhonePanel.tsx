"use client";

import { useCallback, useLayoutEffect, useMemo, useState } from "react";
import { flushSync } from "react-dom";

import { RoleLoginForm } from "@/components/interactive/RoleLoginForm";
import { ChatPanel } from "@/components/resident/ChatPanel";
import { ResidentBookingForm } from "@/components/resident/ResidentBookingForm";
import { ResidentNotificationsView } from "@/components/resident/ResidentNotificationsView";
import { ResidentPlanView } from "@/components/resident/ResidentPlanView";
import { ResidentProfileView } from "@/components/resident/ResidentProfileView";
import { RoleSessionProvider } from "@/lib/interactive/RoleSessionProvider";
import { formatLiveClockStatus, useDemoClockFreeze, type DemoClockStatus } from "@/lib/interactive/clockClient";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import { InteractionBusyProvider } from "@/lib/interactive/interactionBusy";
import { clearDemoRoleIfCurrent, useDemoRoleSession } from "@/lib/interactive/sessionStore";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";

type ResidentTab = "chat" | "book" | "plan" | "notifications" | "profile";

export interface ResidentPhonePanelProps {
  liveReady: boolean;
  interactionMode?: "freeze" | "continuous";
  isLiveVerified?: () => boolean;
  snapshot: DemoWorldSnapshot | null;
  clockStatus?: DemoClockStatus | null;
  onClose: () => void;
  onSwitchToOperator: () => void;
  onClockStatusChange?: (status: DemoClockStatus) => void;
  onClockRefresh?: () => void;
  onInteractionBusyChange?: (busy: boolean) => void;
  onHeroBookingChange?: (hero: { bookingId: string; connectorId: string | null } | null) => void;
}

export function ResidentPhonePanel(props: ResidentPhonePanelProps) {
  const session = useDemoRoleSession("resident");
  return <ScopedResidentPhone key={`resident:${session?.generation ?? "anonymous"}`} {...props} />;
}

function ScopedResidentPhone({
  liveReady,
  interactionMode = "freeze",
  isLiveVerified,
  snapshot,
  clockStatus,
  onClose,
  onSwitchToOperator,
  onClockStatusChange,
  onClockRefresh,
  onInteractionBusyChange,
  onHeroBookingChange,
}: ResidentPhonePanelProps) {
  const residentSession = useDemoRoleSession("resident");
  const [bookingNotice, setBookingNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<ResidentTab>("plan");
  const [planNeedsFreeze, setPlanNeedsFreeze] = useState(false);
  const [notifNeedsFreeze, setNotifNeedsFreeze] = useState(false);
  const [interactionBusy, setInteractionBusy] = useState(false);
  const [profileSaving, setProfileSaving] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const exitBlocked = interactionBusy || profileSaving || loggingOut;
  useLayoutEffect(() => {
    onInteractionBusyChange?.(exitBlocked);
  }, [exitBlocked, onInteractionBusyChange]);
  useLayoutEffect(() => () => onInteractionBusyChange?.(false), [onInteractionBusyChange]);

  const handleSelectTab = (next: ResidentTab) => {
    if (exitBlocked) return;
    if (next !== "plan") setPlanNeedsFreeze(false);
    if (next !== "notifications") setNotifNeedsFreeze(false);
    setBookingNotice(null);
    setTab(next);
  };

  // Chỉ đóng băng đồng hồ khi Cư dân ở quy trình tương tác: Trợ lý AI, Đặt lịch, đang sửa/huỷ lịch, đang phản hồi HITL/thương lượng, hoặc có mutation đang chạy.
  // Xem "Lịch sạc", "Thông báo" (chỉ đọc), "Hồ sơ" (chỉ đọc) KHÔNG tạo clock hold.
  const tabRequiresFreeze =
    tab === "chat" ||
    tab === "book" ||
    (tab === "plan" && planNeedsFreeze) ||
    (tab === "notifications" && notifNeedsFreeze);
  const needsLiveFreeze = interactionMode === "freeze" && residentSession !== null && (tabRequiresFreeze || interactionBusy);
  // Giữ lease cho mutation đã gửi, kể cả khi kết nối trình chiếu bị gián đoạn.
  const holdActive = needsLiveFreeze && (liveReady || interactionBusy);
  const freeze = useDemoClockFreeze({
    active: holdActive,
    role: "resident",
    sessionGeneration: residentSession?.generation,
    reason: "resident_interaction",
    onClockStatusChange: liveReady && !loggingOut ? onClockStatusChange : undefined,
    onClockRefresh,
  });
  const { isHeld } = freeze;
  const continuousClockReady = interactionMode !== "continuous" || Boolean(clockStatus);
  const canWrite = useCallback((requiresHold = true) =>
    liveReady && continuousClockReady && !loggingOut && isLiveVerified?.() !== false && (!requiresHold || interactionMode === "continuous" || isHeld()),
  [liveReady, continuousClockReady, loggingOut, isLiveVerified, interactionMode, isHeld]);

  useLayoutEffect(() => {
    if (!residentSession) onHeroBookingChange?.(null);
  }, [residentSession, onHeroBookingChange]);

  const handleLogout = async () => {
    if (exitBlocked || !residentSession) return;
    flushSync(() => setLoggingOut(true));
    try {
      if (holdActive) await freeze.release();
    } finally {
      onHeroBookingChange?.(null);
      clearDemoRoleIfCurrent("resident", residentSession.generation);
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
      ? "Chờ xác minh kết nối trạm LIVE để mở tương tác."
      : !continuousClockReady ? "Đang xác minh đồng hồ trạm Continuous…" : null;
  const freezeReady = !unavailableMessage && (interactionMode === "continuous" || freeze.phase === "frozen");
  const freezeErrorText =
    unavailableMessage ?? (freeze.phase === "error" ? (freeze.error ?? "Không thể xác nhận tạm dừng đồng hồ trạm.") : null);
  const gatedTabReady = freezeReady;
  const keepGatedTabMounted = gatedTabReady || interactionBusy;

  return (
    <aside
      aria-label="Giao diện điện thoại Cư dân"
      className="pointer-events-auto flex h-full min-h-0 max-h-full w-[405px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-[26px] border-2 border-emerald-400/35 bg-[#0f171ef5] text-xs text-[#eef3f5] shadow-2xl backdrop-blur-md"
    >
      {/* Phone header */}
      <div className="flex items-start justify-between gap-2 border-b border-white/10 px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold tracking-wider uppercase">
            <span className="text-emerald-300">📱 Cư dân · Trạm LIVE</span>
            {residentSession && (
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9.5px] text-emerald-200">
                {residentSession.displayName}
              </span>
            )}
          </div>
          <h2 className="mt-0.5 text-sm font-bold text-white">Ứng dụng sạc điện Cư dân</h2>
        </div>
        <div className="flex items-center gap-1.5">
          {residentSession && (
            <button
              type="button"
              disabled={exitBlocked}
              onClick={() => void handleLogout()}
              className="rounded-lg bg-white/10 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-rose-500/30 disabled:opacity-45"
            >
              Đăng xuất Cư dân
            </button>
          )}
          <button
            type="button"
            disabled={exitBlocked}
            onClick={onClose}
            aria-label="Đóng bảng cư dân"
            className="rounded-lg bg-white/10 px-2.5 py-1 font-bold hover:bg-white/20 disabled:opacity-45"
          >
            ✕
          </button>
        </div>
      </div>

      {/* Freeze / Live monitoring status banner */}
      {residentSession && (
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

      {/* Phone tabs */}
      {residentSession && (
        <div role="tablist" aria-label="Chức năng cư dân" className="grid grid-cols-5 gap-1 border-b border-white/10 bg-black/25 p-1.5 text-[10.5px]">
          {(
            [
              ["plan", "Lịch sạc"],
              ["book", "Đặt lịch"],
              ["chat", "Trợ lý"],
              ["notifications", "Thông báo"],
              ["profile", "Hồ sơ"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              disabled={exitBlocked}
              onClick={() => handleSelectTab(id)}
              className={`rounded-lg py-1.5 font-semibold disabled:opacity-50 ${
                tab === id ? "bg-emerald-500 text-slate-950" : "bg-white/5 text-slate-200 hover:bg-white/15"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      )}

      {/* Body */}
      <div className={`showcase-scroll min-h-0 flex-1 ${tab === "chat" && residentSession ? "flex flex-col overflow-hidden" : "overflow-y-auto"}`}>
        {!residentSession ? (
          <RoleLoginForm role="resident" />
        ) : (
          <InteractionBusyProvider onBusyChange={setInteractionBusy}>
            <StationClockContext.Provider value={stationClock}>
              <RoleSessionProvider role="resident" canWrite={canWrite}>
                {(tab === "chat" || tab === "book") && (
                  <>
                    {!gatedTabReady && (
                      <div
                        role={freeze.phase === "error" && !unavailableMessage ? "alert" : "status"}
                        className="m-3 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-[11px] text-amber-100"
                      >
                        {unavailableMessage ??
                          (freeze.phase === "error"
                            ? "Không thể xác nhận tạm dừng đồng hồ trạm. Hãy bấm Thử lại hoặc đóng bảng cư dân."
                            : "Đang xác nhận đóng băng đồng hồ mô phỏng trước khi mở tương tác…")}
                      </div>
                    )}
                    {keepGatedTabMounted && (
                      <div hidden={!gatedTabReady} inert={!gatedTabReady} className={tab === "chat" ? "flex h-full min-h-0 flex-1 flex-col" : "min-h-full"}>
                        {tab === "chat" && (
                          <ChatPanel
                            role="resident"
                            embedded
                            theme="dark"
                            onOpenBook={() => handleSelectTab("book")}
                            onOpenPlan={() => handleSelectTab("plan")}
                          />
                        )}
                        {tab === "book" && (
                          <ResidentBookingForm
                            runEndMs={snapshot?.interactiveScenario
                              ? Date.parse(snapshot.interactiveScenario.started_at) + snapshot.interactiveScenario.duration_minutes * 60_000
                              : undefined}
                            onBooked={(booking) => {
                              onHeroBookingChange?.({
                                bookingId: booking.booking_id,
                                connectorId: booking.connector_id ?? null,
                              });
                              setBookingNotice(booking.booking_id);
                              setPlanNeedsFreeze(false);
                              setTab("plan");
                            }}
                          />
                        )}
                      </div>
                    )}
                  </>
                )}
                {tab === "plan" && bookingNotice && (
                  <div role="status" className="m-2 rounded-lg border border-emerald-400/40 bg-emerald-500/15 p-3 text-xs font-semibold text-emerald-100">
                    Đã tạo lịch sạc #{bookingNotice}
                    <button type="button" onClick={() => setBookingNotice(null)} className="ml-2 underline">Đóng</button>
                  </div>
                )}
                {tab === "plan" && (
                  <ResidentPlanView
                    liveReady={liveReady}
                    freezeReady={freezeReady}
                    freezeError={freezeErrorText}
                    onRetryFreeze={exitBlocked ? undefined : freeze.retry}
                    onNeedsFreezeChange={setPlanNeedsFreeze}
                    onGoBook={() => handleSelectTab("book")}
                    onActiveBookingChange={onHeroBookingChange}
                  />
                )}
                {tab === "notifications" && (
                  <ResidentNotificationsView
                    liveReady={liveReady}
                    freezeReady={freezeReady}
                    freezeError={freezeErrorText}
                    onRetryFreeze={exitBlocked ? undefined : freeze.retry}
                    onNeedsFreezeChange={setNotifNeedsFreeze}
                    interactionBusy={interactionBusy}
                  />
                )}
                {tab === "profile" && <ResidentProfileView liveReady={liveReady} onSavingChange={setProfileSaving} />}
              </RoleSessionProvider>
            </StationClockContext.Provider>
          </InteractionBusyProvider>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-between gap-2 border-t border-white/10 bg-black/30 px-3 py-2 text-[10.5px] text-slate-300">
        <span>Cùng Live Runtime</span>
        <button
          type="button"
          disabled={exitBlocked}
          onClick={onSwitchToOperator}
          className="font-semibold text-sky-300 hover:underline disabled:opacity-45"
        >
          Sang góc nhìn Ban quản lý →
        </button>
      </div>
    </aside>
  );
}
