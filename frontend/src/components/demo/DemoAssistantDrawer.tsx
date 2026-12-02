"use client";

import { useState, type FormEvent } from "react";

import { ChatPanel } from "@/components/resident/ChatPanel";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { Role } from "@/lib/auth/session";
import { DemoRoleSessionProvider } from "@/lib/demo/DemoRoleSessionProvider";
import { mapBookingToDemoHeroSpec } from "@/lib/demo/bookingMapper";
import type {
  BattleComparisonBundle,
  DemoVehicleSpecDto,
  DemoWorldSnapshot,
} from "@/lib/demo/contract";
import {
  clearDemoRoleSession,
  getDemoApiClient,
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
  snapshot: DemoWorldSnapshot | null;
  bundle: BattleComparisonBundle | null;
  activeHeroOverride: DemoVehicleSpecDto | null;
  onJumpToMinute: (minute: number) => void;
  onApplyHeroClone: (heroSpec: DemoVehicleSpecDto) => Promise<void>;
  onClearHeroClone: () => Promise<void>;
  onClose: () => void;
  onSwitchRole: (nextRole: Role) => void;
}

function RoleLoginForm({ role }: { role: Role }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isResident = role === "resident";

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await loginDemoRole(role, email, password);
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
        disabled={busy}
        className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
      >
        {busy ? "Đang xác thực…" : `Đăng nhập ${isResident ? "Cư dân" : "Operator"}`}
      </button>
    </form>
  );
}

export function DemoAssistantDrawer({
  role,
  sourceMode,
  snapshot,
  bundle,
  activeHeroOverride,
  onJumpToMinute,
  onApplyHeroClone,
  onClearHeroClone,
  onClose,
  onSwitchRole,
}: DemoAssistantDrawerProps) {
  const residentSession = useDemoRoleSession("resident");
  const operatorSession = useDemoRoleSession("operator");

  const [residentTab, setResidentTab] = useState<"sample" | "real">("sample");
  const [confirmedBooking, setConfirmedBooking] = useState<Booking | null>(null);
  const [bookingLoading, setBookingLoading] = useState(false);
  const [cloneBusy, setCloneBusy] = useState(false);
  const [cloneMessage, setCloneMessage] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const isResident = role === "resident";
  const activeSession = isResident ? residentSession : operatorSession;
  const heroSpec = bundle?.hero ?? null;
  const heroVehicle = snapshot?.vehicles.find((v) => v.isHero) ?? null;
  const tariff = snapshot ? formatTariffBand(snapshot.tariffBand) : null;

  const fetchCurrentResidentBooking = async () => {
    if (!residentSession) return;
    setBookingLoading(true);
    setCloneMessage(null);
    try {
      const booking = await unwrap(getDemoApiClient("resident").GET("/api/v1/resident/bookings/current"));
      setConfirmedBooking(booking ?? null);
      if (!booking) {
        setCloneMessage({
          tone: "err",
          text: "Tài khoản cư dân này chưa có đơn đặt lịch đang hiệu lực. Hãy đặt và bấm Xác nhận lịch trong khung chat.",
        });
      }
    } catch (err) {
      setCloneMessage({
        tone: "err",
        text: err instanceof Error ? err.message : "Không tải được đơn đặt lịch hiện tại.",
      });
    } finally {
      setBookingLoading(false);
    }
  };

  const handleCloneBookingToDemo = async () => {
    if (!residentSession || !confirmedBooking) return;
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
    setCloneBusy(true);
    try {
      await onApplyHeroClone(mapped.heroSpec);
      setCloneMessage({
        tone: "ok",
        text: operatorSession
          ? `Đã đưa bản sao đơn ${confirmedBooking.booking_id} vào mô phỏng S9 (không ghi vào trạm live).`
          : `Đã chọn bản sao đơn ${confirmedBooking.booking_id}. Hãy chuyển sang tab Operator và đăng nhập Ban quản lý để chạy recomputed replay.`,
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
              onClick={() => clearDemoRoleSession(role)}
              className="rounded-lg bg-white/10 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-white/20"
            >
              Đăng xuất {isResident ? "Cư dân" : "Operator"}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-white/10 px-2 py-1 text-xs font-semibold hover:bg-white/20"
            aria-label="Đóng bảng trợ lý"
          >
            ×
          </button>
        </div>
      </div>

      {/* Resident mode selector: Sample vs Real AI-1 V4 */}
      {isResident && (
        <div className="grid grid-cols-2 gap-1.5 border-b border-white/10 bg-white/[0.03] px-3 py-2">
          <button
            type="button"
            onClick={() => setResidentTab("sample")}
            className={`rounded-lg px-2.5 py-1.5 font-semibold ${
              residentTab === "sample" ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
            }`}
          >
            Hồ sơ mẫu (Sample)
          </button>
          <button
            type="button"
            onClick={() => setResidentTab("real")}
            className={`rounded-lg px-2.5 py-1.5 font-semibold ${
              residentTab === "real" ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
            }`}
          >
            Đặt lịch thật (AI-1 V4)
          </button>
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
                    SAMPLE · REPLAY (Không phải tài khoản thật)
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
                      {heroVehicle.socNowPct.toFixed(1)}%
                    </span>
                    <span className="text-[11px] text-slate-300">
                      Mục tiêu {heroVehicle.socTargetPct}% · {heroVehicle.powerKw} kW
                    </span>
                  </div>
                  <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-sky-400"
                      style={{ width: `${Math.min(100, Math.max(0, heroVehicle.socNowPct))}%` }}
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

              <p className="mt-3 rounded-lg bg-black/30 px-2.5 py-2 text-[11px] leading-relaxed text-slate-300">
                Trong trace S9 mặc định, Hero AC chỉ đạt ~58,0% tại 06:29 do giới hạn tốc độ AC 11 kW và nghẽn trạm —
                đây là tình huống kích hoạt thương lượng AI-1 &amp; xác nhận HITL thật.
              </p>

              {activeHeroOverride && (
                <div className="mt-2 flex items-center justify-between rounded-lg border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-100">
                  <span>Đang dùng bản sao từ đơn: {activeHeroOverride.source_booking_id ?? "Custom"}</span>
                  <button
                    type="button"
                    onClick={() => void onClearHeroClone()}
                    className="rounded bg-white/15 px-2 py-0.5 text-[10.5px] font-semibold"
                  >
                    Về mẫu S9
                  </button>
                </div>
              )}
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
                    disabled={bookingLoading}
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
                      Pin {confirmedBooking.request.soc_now}% → {confirmedBooking.request.soc_target}% · Hạn{" "}
                      {formatStationDateTime(confirmedBooking.request.deadline, snapshot?.timezone ?? "Asia/Ho_Chi_Minh")}
                    </div>
                    <div className="mt-0.5 text-slate-500">
                      Consent: lùi tối đa {confirmedBooking.consent?.max_start_delay_minutes ?? 0} phút · bản sao test S9
                      không sửa đơn gốc.
                    </div>
                    <button
                      type="button"
                      disabled={cloneBusy}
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
                <DemoRoleSessionProvider role="resident">
                  <ChatPanel
                    role="resident"
                    onBookingConfirmed={(booking) => {
                      setConfirmedBooking(booking);
                      setCloneMessage(null);
                    }}
                  />
                </DemoRoleSessionProvider>
              </div>
            </div>
          ) : (
            <RoleLoginForm role="resident" />
          )
        ) : (
          /* Operator Tab */
          <div className="flex flex-col">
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
                sourceMode === "live"
                  ? "bg-emerald-500/15 text-emerald-200"
                  : "bg-amber-500/15 text-amber-100"
              }`}
            >
              {sourceMode === "live"
                ? "🟢 AI-4 Copilot đang đọc đúng Trạm Demo Live hiện tại."
                : "⚠️ AI-4 Copilot chỉ đọc Trạm Live của backend demo — không đọc băng ghi Replay S9 đang phát."}
            </div>

            {operatorSession ? (
              <div className="bg-[#f6f8f9] p-3 text-[#11191f] select-text">
                <DemoRoleSessionProvider role="operator">
                  <ChatPanel role="operator" />
                </DemoRoleSessionProvider>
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
            onClick={() => onSwitchRole("operator")}
            className="w-full rounded-xl bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400"
          >
            Sang góc nhìn Ban quản lý (Operator) →
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onSwitchRole("resident")}
            className="w-full rounded-xl bg-white/10 px-3 py-2 font-semibold text-slate-100 hover:bg-white/20"
          >
            ← Quay lại góc nhìn Cư dân (Hero)
          </button>
        )}
      </div>
    </aside>
  );
}
