"use client";

import { useEffect, useEffectEvent, useMemo, useRef, useState, type FormEvent } from "react";
import { flushSync } from "react-dom";

import { ChatPanel } from "@/components/resident/ChatPanel";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { Role } from "@/lib/auth/session";
import { DemoRoleSessionProvider } from "@/lib/demo/DemoRoleSessionProvider";
import { mapBookingToDemoHeroSpec } from "@/lib/demo/bookingMapper";
import { useDemoClockFreeze, type DemoClockStatus } from "@/lib/demo/clockClient";
import { verifyDemoBackend } from "@/lib/demo/demoConnection";
import { InteractionBusyProvider } from "@/lib/demo/interactionBusy";
import { StationClockContext, type StationClockSnapshot } from "@/lib/stationClock";
import type {
  BattleComparisonBundle,
  DemoVehicleSpecDto,
  DemoWorldSnapshot,
} from "@/lib/demo/contract";
import {
  clearDemoRoleIfCurrent,
  getDemoApiClient,
  getDemoRoleSession,
  loginDemoRole,
  useDemoRoleSession,
} from "@/lib/demo/demoSessionStore";
import {
  formatStationClock,
  formatStationDateTime,
  formatTariffBand,
} from "@/lib/demo/replayAdapter";

type Booking = components["schemas"]["Booking"];

export interface DemoAssistantDrawerProps {
  role: Role;
  sourceMode: "replay" | "live";
  liveReady: boolean;
  snapshot: DemoWorldSnapshot | null;
  bundle: BattleComparisonBundle | null;
  activeHeroOverride: DemoVehicleSpecDto | null;
  pendingHeroOverride: DemoVehicleSpecDto | null;
  onJumpToMinute: (minute: number) => void;
  onApplyHeroClone: (heroSpec: DemoVehicleSpecDto) => Promise<"pending" | "applied">;
  onClearHeroClone: () => Promise<void>;
  onClose: () => void;
  onSwitchRole: (nextRole: Role) => void;
  onClockStatusChange?: (status: DemoClockStatus) => void;
  onClockRefresh?: () => void;
  onInteractionBusyChange?: (busy: boolean) => void;
}

function RoleLoginForm({ role }: { role: Role }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const login = useRef<AbortController | null>(null);
  const isResident = role === "resident";

  useEffect(() => {
    const controller = new AbortController();
    void verifyDemoBackend(controller.signal).then(() => {
      if (!controller.signal.aborted) setReady(true);
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setError(error instanceof Error ? error.message : "Máy chủ demo chưa sẵn sàng.");
    });
    return () => {
      controller.abort();
      login.current?.abort();
    };
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy) return;
    setError(null);
    setBusy(true);
    try {
      login.current?.abort();
      const controller = new AbortController();
      login.current = controller;
      await loginDemoRole(role, email, password, controller.signal);
      setPassword("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 p-4">
      <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-[11.5px] leading-relaxed text-amber-100">
        <b>Đăng nhập {isResident ? "Cư dân (Resident)" : "Ban quản lý (Operator)"} (RAM-only):</b> Phiên đăng nhập
        này chỉ giữ trong RAM của `/demo`, tách biệt hoàn toàn giữa 2 vai trò và không ghi đè phiên sản phẩm.
      </div>
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Email {isResident ? "Cư dân" : "Operator"}</span>
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder={isResident ? "resident@..." : "operator@..."}
          className="rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Mật khẩu</span>
        <input
          type="password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400"
        />
      </label>
      {error && (
        <div role="alert" className="rounded-lg border border-rose-400/40 bg-rose-950/70 px-3 py-2 text-[11px] text-rose-200">
          {error}
        </div>
      )}
      <button
        type="submit"
        disabled={busy || !ready}
        className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
      >
        {busy ? "Đang xác thực…" : `Đăng nhập ${isResident ? "Cư dân" : "Operator"}`}
      </button>
    </form>
  );
}

export function DemoAssistantDrawer(props: DemoAssistantDrawerProps) {
  const session = useDemoRoleSession(props.role);
  return <ScopedDrawer key={`${props.role}:${session?.generation ?? "anonymous"}`} {...props} />;
}

function ScopedDrawer({
  role,
  sourceMode,
  liveReady,
  snapshot,
  bundle,
  activeHeroOverride,
  pendingHeroOverride,
  onJumpToMinute,
  onApplyHeroClone,
  onClearHeroClone,
  onClose,
  onSwitchRole,
  onClockStatusChange,
  onClockRefresh,
  onInteractionBusyChange,
}: DemoAssistantDrawerProps) {
  const residentSession = useDemoRoleSession("resident");
  const operatorSession = useDemoRoleSession("operator");

  const [residentTab, setResidentTab] = useState<"sample" | "real">(
    sourceMode === "live" || residentSession ? "real" : "sample",
  );
  const [confirmedBooking, setConfirmedBooking] = useState<Booking | null>(null);
  const [bookingLoading, setBookingLoading] = useState(false);
  const [cloneBusy, setCloneBusy] = useState(false);
  const [interactionBusy, setInteractionBusy] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [cloneMessage, setCloneMessage] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const bookingRequest = useRef<AbortController | null>(null);
  useEffect(() => () => bookingRequest.current?.abort(), []);

  const exitBlocked = interactionBusy || loggingOut;
  useEffect(() => {
    onInteractionBusyChange?.(exitBlocked);
    return () => onInteractionBusyChange?.(false);
  }, [exitBlocked, onInteractionBusyChange]);

  const isResident = role === "resident";
  const activeSession = isResident ? residentSession : operatorSession;
  const needsLiveFreeze =
    sourceMode === "live" && activeSession !== null && (!isResident || residentTab === "real");
  // Giữ lease cho mutation đã gửi, kể cả khi kết nối trình chiếu bị gián đoạn.
  const holdActive = needsLiveFreeze && (liveReady || interactionBusy);
  const freeze = useDemoClockFreeze({
    active: holdActive,
    role,
    sessionGeneration: activeSession?.generation,
    reason: isResident ? "resident_interaction" : "operator_copilot",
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
    if (exitBlocked || !activeSession) return;
    // Commit the unavailable UI before sending DELETE, which can resume station time.
    flushSync(() => setLoggingOut(true));
    try {
      if (holdActive) await freeze.release();
    } finally {
      clearDemoRoleIfCurrent(role, activeSession.generation);
      onClockRefresh?.();
      setLoggingOut(false);
    }
  };

  const stationClock = useMemo<StationClockSnapshot | null>(() => {
    if (freeze.clock) {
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
    }
    return null;
  }, [freeze.clock, snapshot?.timezone]);

  const unavailableMessage = loggingOut
    ? "Đang kết thúc phiên tương tác…"
    : sourceMode === "live" && !liveReady
      ? "Chờ xác minh kết nối trạm LIVE để mở tương tác."
      : null;
  const interactionReady = !unavailableMessage && (!needsLiveFreeze || freeze.phase === "frozen");
  // Giữ component đang xử lý mutation để theo dõi lúc hoàn tất, đồng thời chặn thao tác mới.
  const keepChatMounted = interactionReady || interactionBusy;
  const chat = keepChatMounted && (
    <div hidden={!interactionReady} inert={!interactionReady}>
      <InteractionBusyProvider onBusyChange={setInteractionBusy}>
        <StationClockContext.Provider value={stationClock}>
          <DemoRoleSessionProvider role={role}>
            <ChatPanel
              role={role}
              embedded={sourceMode === "live"}
              onBookingConfirmed={isResident ? (booking) => {
                if (booking.resident_id !== getDemoRoleSession("resident")?.userId) return;
                setConfirmedBooking(booking);
                setCloneMessage(null);
              } : undefined}
            />
          </DemoRoleSessionProvider>
        </StationClockContext.Provider>
      </InteractionBusyProvider>
    </div>
  );
  const heroSpec = bundle?.hero ?? null;
  const heroVehicle = snapshot?.vehicles.find((v) => v.isHero) ?? null;
  const tariff = snapshot?.tariffBand ? formatTariffBand(snapshot.tariffBand) : null;

  const fetchCurrentResidentBooking = async () => {
    if (!residentSession || unavailableMessage) return;
    bookingRequest.current?.abort();
    const controller = new AbortController();
    bookingRequest.current = controller;
    const current = () => !controller.signal.aborted && getDemoRoleSession("resident")?.generation === residentSession.generation;
    setBookingLoading(true);
    setCloneMessage(null);
    try {
      const booking = await unwrap(getDemoApiClient("resident").GET("/api/v1/resident/bookings/current", { signal: controller.signal }));
      if (!current()) return;
      if (booking && booking.resident_id !== residentSession.userId) throw new Error("Đơn trả về không thuộc phiên Cư dân.");
      setConfirmedBooking(booking ?? null);
      if (!booking) {
        setCloneMessage({
          tone: "err",
          text: "Tài khoản cư dân này chưa có đơn đặt lịch đang hiệu lực. Hãy đặt và bấm Xác nhận lịch trong khung chat.",
        });
      }
    } catch (err) {
      if (!current()) return;
      setCloneMessage({
        tone: "err",
        text: err instanceof Error ? err.message : "Không tải được đơn đặt lịch hiện tại.",
      });
    } finally {
      if (current()) setBookingLoading(false);
    }
  };

  const handleCloneBookingToDemo = async () => {
    if (!residentSession || !confirmedBooking || unavailableMessage) return;
    setCloneMessage(null);
    const mapped = mapBookingToDemoHeroSpec(
      confirmedBooking,
      residentSession.userId,
      residentSession.displayName,
      snapshot?.timezone ?? "Asia/Ho_Chi_Minh",
    );
    if (!mapped.ok) {
      setCloneMessage({ tone: "err", text: mapped.error });
      return;
    }
    await applyClone(mapped.heroSpec);
  };

  const applyClone = async (hero: DemoVehicleSpecDto) => {
    if (unavailableMessage) return;
    setCloneBusy(true);
    setCloneMessage(null);
    try {
      const outcome = await onApplyHeroClone(hero);
      setCloneMessage({
        tone: "ok",
        text: outcome === "applied"
          ? "Đã áp dụng bản sao vào replay S9. Đơn nguồn vẫn lưu tại trạm demo LIVE."
          : "Đã chọn đơn. Đăng nhập Operator rồi bấm Áp dụng bản sao đã chọn để chạy replay S9.",
      });
    } catch (err) {
      setCloneMessage({
        tone: "err",
        text: err instanceof Error ? err.message : "Không thể áp dụng bản sao vào mô phỏng.",
      });
    } finally {
      setCloneBusy(false);
    }
  };

  return (
    <aside
      aria-label="Bảng trợ lý Demo 3D"
      className="pointer-events-auto flex h-[calc(100vh-192px)] w-[395px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-2xl border border-white/20 bg-[#0f171ef5] text-xs text-[#eef3f5] shadow-2xl backdrop-blur-md"
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2 border-b border-white/10 px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold tracking-wider uppercase">
            <span className={isResident ? "text-emerald-300" : "text-sky-300"}>
              {isResident ? "Cư dân · Hero & AI-1 V4" : "Vận hành · Trace & AI-4"}
            </span>
            {activeSession && (
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9.5px] text-emerald-200">
                RAM Auth · {activeSession.displayName}
              </span>
            )}
          </div>
          <h3 className="mt-0.5 text-sm font-bold text-white">
            {isResident ? "Trải nghiệm Cư dân (Hero & Đặt lịch)" : "Điều phối & AI-4 Copilot"}
          </h3>
        </div>
        <div className="flex items-center gap-1">
          {activeSession && (
            <button
              type="button"
              disabled={exitBlocked}
              onClick={() => void handleLogout()}
              className="rounded-lg bg-white/10 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-white/20 disabled:opacity-50"
            >
              {loggingOut ? "Đang giải phóng…" : `Đăng xuất ${isResident ? "Cư dân" : "Operator"}`}
            </button>
          )}
          <button
            type="button"
            disabled={exitBlocked}
            onClick={() => {
              if (!exitBlocked) onClose();
            }}
            className="rounded-lg bg-white/10 px-2 py-1 text-xs font-semibold hover:bg-white/20 disabled:opacity-50"
            aria-label="Đóng bảng trợ lý"
          >
            ×
          </button>
        </div>
      </div>

      {interactionBusy && (
        <div role="status" className="border-b border-amber-400/30 bg-amber-500/20 px-3 py-1.5 text-[11px] text-amber-100">
          ⏳ Đang xử lý xác nhận trên máy chủ — giữ tạm dừng đồng hồ cho tới khi hoàn tất.
        </div>
      )}

      {/* Resident mode selector: Sample vs Real AI-1 V4 */}
      {isResident && (
        <div className="grid grid-cols-2 gap-1.5 border-b border-white/10 bg-white/[0.03] px-3 py-2">
          <button
            type="button"
            disabled={exitBlocked}
            onClick={() => setResidentTab("sample")}
            className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
              residentTab === "sample" ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
            }`}
          >
            {heroSpec?.source_booking_id ? "Bản sao S9" : "Hồ sơ mẫu (Sample)"}
          </button>
          <button
            type="button"
            disabled={exitBlocked}
            onClick={() => setResidentTab("real")}
            className={`rounded-lg px-2.5 py-1.5 font-semibold disabled:opacity-50 ${
              residentTab === "real" ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
            }`}
          >
            Đặt lịch thật (AI-1 V4)
          </button>
        </div>
      )}

      {/* Live Interaction Freeze status banner */}
      {holdActive && !unavailableMessage && (
        <div
          role={freeze.phase === "error" ? "alert" : "status"}
          className={`flex items-center justify-between gap-2 border-b border-white/10 px-3 py-2 text-[11px] ${
            freeze.phase === "frozen"
              ? "bg-amber-500/15 text-amber-100"
              : freeze.phase === "error"
                ? "bg-rose-950/80 text-rose-200"
                : "bg-sky-500/15 text-sky-100"
          }`}
        >
          <div>
            {freeze.phase === "frozen" && freeze.clock ? (
              <span>
                ⏸ <b>Đã tạm dừng</b> đồng hồ trạm tại{" "}
                <span className="font-mono font-bold">
                  {formatStationClock(freeze.clock.station_now, snapshot?.timezone ?? "Asia/Ho_Chi_Minh")}
                </span>{" "}
                trong lúc tương tác
              </span>
            ) : freeze.phase === "error" ? (
              <span>⚠️ Không thể xác nhận tạm dừng: {freeze.error ?? "Lỗi kết nối"}</span>
            ) : (
              <span>⏳ Đang xác nhận đóng băng đồng hồ trạm…</span>
            )}
          </div>
          {freeze.phase === "error" && (
            <button
              type="button"
              onClick={freeze.retry}
              className="shrink-0 rounded bg-rose-400/25 px-2 py-0.5 font-semibold text-rose-100 hover:bg-rose-400/40"
            >
              Thử lại
            </button>
          )}
        </div>
      )}

      {/* Body */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {isResident && residentTab === "sample" ? (
          <div className="flex flex-col gap-3 p-4">
            <div className="rounded-xl border border-white/15 bg-white/5 p-3.5">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="inline-block rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-200">
                    {heroSpec?.source_booking_id ? "BẢN SAO · REPLAY S9" : "SAMPLE · REPLAY S9"}
                  </span>
                  <h4 className="mt-1 text-sm font-bold text-white">
                    {heroSpec?.display_name ?? "Nguyễn Minh Anh"}
                  </h4>
                  <p className="text-[11px] text-slate-300">
                    {heroSpec
                      ? `${heroSpec.vehicle_model} · Vùng ${heroSpec.zone} · ${heroSpec.soc_now}% → ${heroSpec.soc_target}%`
                      : "VF8_NEW_2026 · Vùng AC · 52% → 85%"}
                  </p>
                </div>
                <span className="rounded bg-sky-500/20 px-2 py-0.5 font-mono text-[10.5px] text-sky-200">
                  {heroVehicle?.connectorId ?? "Chưa cắm cổng"}
                </span>
              </div>

              {heroVehicle ? (
                <div className="mt-3">
                  <div className="flex items-baseline justify-between font-mono">
                    <span className="text-lg font-bold text-emerald-300">
                      {heroVehicle.socNowPct === null ? "Chưa biết" : `${heroVehicle.socNowPct.toFixed(1)}%`}
                    </span>
                    <span className="text-[11px] text-slate-300">
                      Mục tiêu {heroVehicle.socTargetPct}% · {heroVehicle.powerKw} kW
                    </span>
                  </div>
                  <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-sky-400"
                      style={{ width: `${Math.min(100, Math.max(0, heroVehicle.socNowPct ?? 0))}%` }}
                    />
                  </div>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                    <span>
                      {heroVehicle.physicalState}
                      {heroVehicle.atRisk ? " · ⚠️ Nguy cơ trễ hạn" : ""}
                    </span>
                    {snapshot && tariff && (
                      <span>
                        {formatStationClock(snapshot.stationNowIso, snapshot.timezone)} · {tariff.label}
                      </span>
                    )}
                  </div>
                </div>
              ) : (
                <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-amber-400/25 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                  <span>Xe Hero chưa đến hoặc đã rời ở phút hiện tại.</span>
                  {heroSpec && (
                    <button
                      type="button"
                      onClick={() => onJumpToMinute(heroSpec.arrival_minute)}
                      className="shrink-0 rounded-md bg-amber-400 px-2 py-1 font-bold text-slate-950"
                    >
                      ⏭ Tua tới lúc đến
                    </button>
                  )}
                </div>
              )}

              {activeHeroOverride && (
                <div className="mt-2 flex items-center justify-between rounded-lg border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-100">
                  <span>Đang dùng bản sao từ đơn: {activeHeroOverride.source_booking_id ?? "Custom"}</span>
                  <button
                    type="button"
                    disabled={Boolean(unavailableMessage)}
                    onClick={() => void onClearHeroClone().catch((err: unknown) => setCloneMessage({ tone: "err", text: err instanceof Error ? err.message : "Không bỏ được bản sao." }))}
                    className="rounded bg-white/15 px-2 py-0.5 text-[10.5px] font-semibold"
                  >
                    Về mẫu S9
                  </button>
                </div>
              )}
              {cloneMessage?.tone === "err" && <p role="alert">{cloneMessage.text}</p>}
            </div>
          </div>
        ) : isResident ? (
          residentSession ? (
            <div className="flex flex-col bg-[#f6f8f9] text-[#11191f] select-text">
              <div className="border-b border-slate-200 bg-emerald-50 p-3 text-[11px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-emerald-950">Đơn đã xác nhận của {residentSession.displayName}</span>
                  <button
                    type="button"
                    disabled={bookingLoading || Boolean(unavailableMessage)}
                    onClick={() => void fetchCurrentResidentBooking()}
                    className="rounded border border-emerald-700/30 bg-white px-2 py-1 font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
                  >
                    {bookingLoading ? "Đang đọc…" : "Tải đơn hiện tại"}
                  </button>
                </div>

                {confirmedBooking ? (
                  <div className="mt-2 rounded-lg border border-emerald-200 bg-white p-2.5 text-[11px] text-slate-800">
                    <div className="font-semibold">
                      Mã: <code>{confirmedBooking.booking_id}</code> · {confirmedBooking.request.vehicle_model} (
                      {confirmedBooking.request.zone})
                    </div>
                    <div className="mt-0.5 text-slate-600">
                      Cam kết hiệu lực · Pin {confirmedBooking.request.soc_now}% → {confirmedBooking.request.soc_target}% · Hạn{" "}
                      {formatStationDateTime(confirmedBooking.request.deadline, snapshot?.timezone ?? "Asia/Ho_Chi_Minh")}
                    </div>
                    {confirmedBooking.original_request && (
                      <div className="mt-0.5 text-slate-600">
                        Cam kết gốc · {confirmedBooking.original_request.soc_target}% · Hạn {formatStationDateTime(confirmedBooking.original_request.deadline, snapshot?.timezone ?? "Asia/Ho_Chi_Minh")}
                      </div>
                    )}
                    <div className="mt-0.5 text-slate-500">
                      Lùi tối đa {confirmedBooking.consent?.max_start_delay_minutes ?? 0} phút. Replay giữ giờ địa phương và chuyển ngày sang cửa sổ S9. Mã nguồn do phiên Cư dân chọn.
                    </div>
                    <button
                      type="button"
                      disabled={cloneBusy || Boolean(unavailableMessage)}
                      onClick={() => void handleCloneBookingToDemo()}
                      className="mt-2 w-full rounded-lg bg-emerald-600 px-2.5 py-1.5 font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {cloneBusy ? "Đang đưa bản sao vào S9…" : "🚗 Đưa bản sao (clone) lịch này vào mô phỏng S9"}
                    </button>
                  </div>
                ) : (
                  <p className="mt-1.5 text-slate-600">
                    Chat với Trợ lý bên dưới và bấm <b>Xác nhận lịch</b>, hoặc bấm <b>Tải đơn hiện tại</b> để chọn đơn
                    đã đặt của bạn.
                  </p>
                )}

                {cloneMessage && (
                  <p
                    role={cloneMessage.tone === "err" ? "alert" : "status"}
                    className={`mt-2 rounded px-2 py-1 font-medium ${
                      cloneMessage.tone === "err" ? "bg-rose-100 text-rose-900" : "bg-emerald-100 text-emerald-900"
                    }`}
                  >
                    {cloneMessage.text}
                  </p>
                )}
              </div>

              <div className="p-3">
                {chat}
                {!interactionReady && (
                  <div className="rounded-lg border border-slate-300 bg-white p-3 text-xs text-slate-700">
                    {unavailableMessage ?? (freeze.phase === "error"
                      ? "Không thể mở tương tác khi máy chủ chưa xác nhận đóng băng đồng hồ trạm."
                      : "Đang đồng bộ và tạm dừng đồng hồ trạm trước khi mở khung chat…")}
                  </div>
                )}
              </div>
            </div>
          ) : (
            <RoleLoginForm role="resident" />
          )
        ) : (
          /* Operator Tab */
          <div className="flex flex-col">
            {pendingHeroOverride && (
              <div className="space-y-2 border-b border-white/10 p-3">
                <p>Bản sao đã chọn đang chờ áp dụng vào replay S9.</p>
                <button type="button" disabled={!operatorSession || cloneBusy || Boolean(unavailableMessage)} onClick={() => void applyClone(pendingHeroOverride)}
                  className="rounded bg-emerald-500 px-2.5 py-1.5 font-semibold text-slate-950 disabled:opacity-50">
                  Áp dụng bản sao đã chọn
                </button>
              </div>
            )}
            {cloneMessage && <p role={cloneMessage.tone === "err" ? "alert" : "status"} className="px-3 py-2">{cloneMessage.text}</p>}
            {sourceMode === "replay" && snapshot && (
              <div className="border-b border-white/10 bg-white/[0.03] p-3 text-[11px]">
                <div className="font-bold text-sky-300">
                  Dữ kiện Replay ({snapshot.policyId} · {formatStationClock(snapshot.stationNowIso, snapshot.timezone)})
                </div>
                <p className="mt-1 text-slate-300">
                  Lưới vào: <b>{snapshot.gridInputKw.toFixed(1)}</b> / {snapshot.gridInputLimitKw} kW · Hàng chờ:{" "}
                  <b>{snapshot.queueBookingIds.length}</b> xe.
                </p>
                {snapshot.events.length > 0 && (
                  <ul className="mt-1.5 space-y-1 text-slate-200">
                    {snapshot.events.slice(0, 4).map((ev) => (
                      <li key={ev.eventId}>
                        • {ev.type}
                        {ev.connectorId ? ` (${ev.connectorId})` : ""}
                        {ev.newPowerLimitKw !== null && ev.newPowerLimitKw !== undefined
                          ? ` → ${ev.newPowerLimitKw} kW`
                          : ""}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <div
              className={`border-b border-white/10 px-3 py-2 text-[11px] ${
                sourceMode === "live" && liveReady
                  ? "bg-emerald-500/15 text-emerald-200"
                  : "bg-amber-500/15 text-amber-100"
              }`}
            >
              {sourceMode === "live"
                ? liveReady ? "🟢 AI-4 Copilot đang đọc đúng Trạm Demo Live hiện tại." : "Chưa xác minh kết nối Trạm Demo Live."
                : "⚠️ AI-4 Copilot chỉ đọc Trạm Live của backend demo — không đọc băng ghi Replay S9 đang phát."}
            </div>

            {operatorSession ? (
              <div className="bg-[#f6f8f9] p-3 text-[#11191f] select-text">
                {chat}
                {!interactionReady && (
                  <div className="rounded-lg border border-slate-300 bg-white p-3 text-xs text-slate-700">
                    {unavailableMessage ?? (freeze.phase === "error"
                      ? "Không thể mở Copilot khi máy chủ chưa xác nhận đóng băng đồng hồ trạm."
                      : "Đang đồng bộ và tạm dừng đồng hồ trạm trước khi mở Copilot…")}
                  </div>
                )}
              </div>
            ) : (
              <RoleLoginForm role="operator" />
            )}
          </div>
        )}
      </div>

      {/* Footer role switch */}
      <div className="border-t border-white/10 bg-black/30 p-3">
        {isResident ? (
          <button
            type="button"
            disabled={exitBlocked}
            onClick={() => {
              if (!exitBlocked) onSwitchRole("operator");
            }}
            className="w-full rounded-xl bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
          >
            Sang góc nhìn Ban quản lý (Operator) →
          </button>
        ) : (
          <button
            type="button"
            disabled={exitBlocked}
            onClick={() => {
              if (!exitBlocked) onSwitchRole("resident");
            }}
            className="w-full rounded-xl bg-white/10 px-3 py-2 font-semibold text-slate-100 hover:bg-white/20 disabled:opacity-50"
          >
            ← Quay lại góc nhìn Cư dân (Hero)
          </button>
        )}
      </div>
    </aside>
  );
}
