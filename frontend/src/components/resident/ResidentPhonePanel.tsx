"use client";

import { useEffect, useEffectEvent, useMemo, useState } from "react";
import { flushSync } from "react-dom";

import { RoleLoginForm } from "@/components/interactive/RoleLoginForm";
import { ChatPanel } from "@/components/resident/ChatPanel";
import { ResidentBookingForm } from "@/components/resident/ResidentBookingForm";
import { ResidentNotificationsView } from "@/components/resident/ResidentNotificationsView";
import { ResidentPlanView } from "@/components/resident/ResidentPlanView";
import { ResidentProfileView } from "@/components/resident/ResidentProfileView";
import { RoleSessionProvider } from "@/lib/interactive/RoleSessionProvider";
import { useDemoClockFreeze, type DemoClockStatus } from "@/lib/interactive/clockClient";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import { formatStationClock } from "@/lib/interactive/formatters";
import { InteractionBusyProvider } from "@/lib/interactive/interactionBusy";
import { clearDemoRoleIfCurrent, useDemoRoleSession } from "@/lib/interactive/sessionStore";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";

type ResidentTab = "chat" | "book" | "plan" | "notifications" | "profile";

export interface ResidentPhonePanelProps {
  liveReady: boolean;
  snapshot: DemoWorldSnapshot | null;
  onClose: () => void;
  onSwitchToOperator: () => void;
  onClockStatusChange?: (status: DemoClockStatus) => void;
  onClockRefresh?: () => void;
  onInteractionBusyChange?: (busy: boolean) => void;
}

export function ResidentPhonePanel(props: ResidentPhonePanelProps) {
  const session = useDemoRoleSession("resident");
  return <ScopedResidentPhone key={`resident:${session?.generation ?? "anonymous"}`} {...props} />;
}

function ScopedResidentPhone({
  liveReady,
  snapshot,
  onClose,
  onSwitchToOperator,
  onClockStatusChange,
  onClockRefresh,
  onInteractionBusyChange,
}: ResidentPhonePanelProps) {
  const residentSession = useDemoRoleSession("resident");
  const [tab, setTab] = useState<ResidentTab>("chat");
  const [interactionBusy, setInteractionBusy] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const exitBlocked = interactionBusy || loggingOut;
  useEffect(() => {
    onInteractionBusyChange?.(exitBlocked);
    return () => onInteractionBusyChange?.(false);
  }, [exitBlocked, onInteractionBusyChange]);

  const needsLiveFreeze = residentSession !== null;
  // Giữ lease cho mutation đã gửi, kể cả khi kết nối trình chiếu bị gián đoạn.
  const holdActive = needsLiveFreeze && (liveReady || interactionBusy);
  const freeze = useDemoClockFreeze({
    active: holdActive,
    role: "resident",
    sessionGeneration: residentSession?.generation,
    reason: "resident_interaction",
  });

  const reportClock = useEffectEvent((clock: DemoClockStatus) => {
    if (holdActive && liveReady && !loggingOut) onClockStatusChange?.(clock);
  });
  useEffect(() => {
    if (freeze.clock) reportClock(freeze.clock);
  }, [freeze.clock]);

  useEffect(() => {
    if (!holdActive) return;
    return () => {
      onClockRefresh?.();
    };
  }, [holdActive, onClockRefresh]);

  const handleLogout = async () => {
    if (exitBlocked || !residentSession) return;
    flushSync(() => setLoggingOut(true));
    try {
      if (holdActive) await freeze.release();
    } finally {
      clearDemoRoleIfCurrent("resident", residentSession.generation);
      onClockRefresh?.();
      setLoggingOut(false);
    }
  };

  const stationClock = useMemo<StationClockSnapshot | null>(() => {
    if (!freeze.clock) return null;
    return {
      stationNowIso: freeze.clock.station_now,
      timezone: snapshot?.timezone ?? "Asia/Ho_Chi_Minh",
      paused: freeze.clock.paused,
      timeScale: freeze.clock.time_scale,
      state: freeze.clock.state,
      pauseReason: freeze.clock.pause_reason ?? null,
      activeHoldCount: freeze.clock.active_hold_count,
      safetyHold: freeze.clock.safety_hold,
    };
  }, [freeze.clock, snapshot?.timezone]);

  const unavailableMessage = loggingOut
    ? "Đang kết thúc phiên tương tác…"
    : !liveReady
      ? "Chờ xác minh kết nối trạm LIVE để mở tương tác."
      : null;
  const interactionReady = !unavailableMessage && (!needsLiveFreeze || freeze.phase === "frozen");
  const keepContentMounted = interactionReady || interactionBusy;

  return (
    <aside
      aria-label="Giao diện điện thoại Cư dân"
      className="pointer-events-auto flex h-[calc(100vh-148px)] w-[405px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-[26px] border-2 border-emerald-400/35 bg-[#0f171ef5] text-xs text-[#eef3f5] shadow-2xl backdrop-blur-md"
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

      {/* Freeze status banner */}
      {residentSession && (
        <div
          data-testid="live-freeze-banner"
          className={`flex items-center justify-between gap-2 border-b border-white/10 px-3 py-1.5 text-[11px] ${
            freeze.phase === "frozen"
              ? "bg-sky-500/15 text-sky-100"
              : freeze.phase === "error"
                ? "bg-rose-950/70 text-rose-100"
                : "bg-amber-500/15 text-amber-100"
          }`}
        >
          <span>
            {unavailableMessage
              ? `⏳ ${unavailableMessage}`
              : freeze.phase === "frozen" && freeze.clock
                ? `⏸ Thời gian trạm đã tạm dừng (${formatStationClock(freeze.clock.station_now, snapshot?.timezone)} · ${freeze.clock.active_hold_count} hold)`
                : freeze.phase === "error"
                  ? `Không tạm dừng được đồng hồ trạm: ${freeze.error ?? "lỗi kết nối"}`
                  : "⏳ Đang tạm dừng thời gian trạm…"}
          </span>
          {freeze.phase === "error" && !unavailableMessage && (
            <button
              type="button"
              onClick={freeze.retry}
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
              ["chat", "Trợ lý"],
              ["book", "Đặt lịch"],
              ["plan", "Lịch sạc"],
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
              onClick={() => setTab(id)}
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
      <div className="min-h-0 flex-1 overflow-y-auto">
        {!residentSession ? (
          <RoleLoginForm role="resident" />
        ) : (
          <>
            {!interactionReady && (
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
            {keepContentMounted && (
              <div hidden={!interactionReady} inert={!interactionReady}>
                <InteractionBusyProvider onBusyChange={setInteractionBusy}>
                  <StationClockContext.Provider value={stationClock}>
                    <RoleSessionProvider role="resident">
                      {tab === "chat" && (
                        <div className="bg-white/95 text-slate-900">
                          <ChatPanel
                            role="resident"
                            embedded
                            onOpenBook={() => setTab("book")}
                            onOpenPlan={() => setTab("plan")}
                          />
                        </div>
                      )}
                      {tab === "book" && <ResidentBookingForm onBooked={() => setTab("plan")} />}
                      {tab === "plan" && <ResidentPlanView onGoBook={() => setTab("book")} />}
                      {tab === "notifications" && <ResidentNotificationsView />}
                      {tab === "profile" && <ResidentProfileView />}
                    </RoleSessionProvider>
                  </StationClockContext.Provider>
                </InteractionBusyProvider>
              </div>
            )}
          </>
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
