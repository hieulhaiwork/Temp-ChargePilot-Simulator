"use client";

import { useState, type FormEvent } from "react";

import { ChatPanel } from "@/components/resident/ChatPanel";
import { getToken, setSession, useSession, type Role } from "@/lib/auth/session";
import type { DemoWorldSnapshot } from "@/lib/demo/contract";
import { loginDemoAccount } from "@/lib/demo/demoAuth";
import {
  formatClockFromIso,
  getTariffBandFromIso,
  type CustomHeroBookingPayload,
  type DemoSamplePersona,
} from "@/lib/demo/replayAdapter";
import { API_PREFIX, API_URL } from "@/lib/env";

interface DemoAssistantDrawerProps {
  role: Role;
  snapshot: DemoWorldSnapshot | null;
  personas: readonly DemoSamplePersona[];
  selectedHeroBookingId: string | null;
  onSelectPersona: (persona: DemoSamplePersona) => void;
  onJumpToMinute: (minute: number) => void;
  onInjectCustomHero: (hero: CustomHeroBookingPayload) => Promise<void>;
  onClose: () => void;
  onSwitchPart: (nextPart: "resident" | "operator") => void;
}

function isoToSimMinuteFrom0600(iso: string): number {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return 720;
  const minsOfDay = d.getHours() * 60 + d.getMinutes();
  return (minsOfDay - 360 + 1440) % 1440;
}

export function DemoAssistantDrawer({
  role,
  snapshot,
  personas,
  selectedHeroBookingId,
  onSelectPersona,
  onJumpToMinute,
  onInjectCustomHero,
  onClose,
  onSwitchPart,
}: DemoAssistantDrawerProps) {
  const session = useSession();
  const isResident = role === "resident";
  const hasMatchingAuth = session?.role === role;

  // Ở Phần 1 (Cư dân): mặc định xem danh sách mẫu; chỉ khi bấm `+ Đặt lịch thật` mới hiện đăng nhập → ChatPanel
  const [residentMode, setResidentMode] = useState<"sample" | "live">("sample");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [syncNote, setSyncNote] = useState<string | null>(null);

  const activePersona =
    personas.find((p) => p.bookingId === selectedHeroBookingId) ?? personas[0] ?? null;

  const trackedCar =
    snapshot?.vehicles.find((v) =>
      residentMode === "live"
        ? v.bookingId === "demo-custom-hero" || v.isHero
        : v.bookingId === (activePersona?.bookingId ?? selectedHeroBookingId),
    ) ?? null;

  const tariff = snapshot ? getTariffBandFromIso(snapshot.stationNowIso) : null;
  const socPct = trackedCar ? Math.min(100, Math.max(0, Math.round(trackedCar.socNowPct))) : 0;

  const handleQuickLogin = async (e: FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setAuthBusy(true);
    try {
      const next = await loginDemoAccount(email, password);
      if (next.role !== role) {
        setAuthError(
          isResident
            ? "Tài khoản này thuộc vai trò Ban quản lý, hãy nhập tài khoản Cư dân."
            : "Tài khoản này thuộc vai trò Cư dân, hãy nhập tài khoản Ban quản lý (Operator).",
        );
        return;
      }
      setSession(next);
      setPassword("");
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Không kết nối được backend.");
    } finally {
      setAuthBusy(false);
    }
  };

  /** Lấy đơn đặt lịch thật mới nhất của cư dân đang đăng nhập để đưa vào bãi 3D Battle Mode với Plumbob. */
  const handleSyncLatestBookingTo3D = async () => {
    setSyncNote(null);
    setSyncBusy(true);
    try {
      const token = getToken();
      if (!token) {
        setSyncNote("Chưa có phiên đăng nhập Cư dân.");
        return;
      }
      const res = await fetch(`${API_URL}${API_PREFIX}/resident/bookings`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        setSyncNote(`Không đọc được lịch đặt (${res.status}).`);
        return;
      }
      const list = (await res.json()) as {
        booking_id: string;
        status: string;
        request: {
          vehicle_model: string;
          soc_now: number;
          soc_target: number;
          zone: "AC" | "DC";
          arrival_time: string;
          deadline: string;
        };
      }[];
      const active = list.find((b) => b.status !== "cancelled") ?? list[0];
      if (!active) {
        setSyncNote("Bạn chưa xác nhận đơn đặt lịch nào trong khung chat bên dưới.");
        return;
      }
      const arrMin = isoToSimMinuteFrom0600(active.request.arrival_time);
      const rawDep = isoToSimMinuteFrom0600(active.request.deadline);
      const depMin = rawDep > arrMin + 30 ? rawDep : Math.min(1440, arrMin + 180);

      await onInjectCustomHero({
        vehicle_model: active.request.vehicle_model,
        soc_now: Math.round(active.request.soc_now),
        soc_target: Math.round(active.request.soc_target),
        zone: active.request.zone === "DC" ? "DC" : "AC",
        arrival_minute: arrMin,
        deadline_minute: depMin,
        display_name: session?.displayName || "Xe của bạn",
      });
      setSyncNote("Đã đưa xe vừa đặt của bạn lên bãi 3D (có mũi tên xanh xoay trên nóc)!");
    } catch (err) {
      setSyncNote(err instanceof Error ? err.message : "Không đồng bộ được xe lên 3D.");
    } finally {
      setSyncBusy(false);
    }
  };

  return (
    <aside className="pointer-events-auto flex h-[calc(100vh-192px)] w-[385px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-2xl border border-white/20 bg-[#0f171ef2] text-xs text-[#eef3f5] shadow-2xl backdrop-blur-md">
      {/* Header */}
      <div className="flex items-start justify-between gap-2 border-b border-white/10 px-4 py-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-bold tracking-wider uppercase">
            <span className={isResident ? "text-emerald-300" : "text-sky-300"}>
              {isResident ? "Phần 1 · Người dùng (Cư dân)" : "Phần 2 · Ban quản lý (AI-4 Copilot)"}
            </span>
            {hasMatchingAuth && (
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9.5px] text-emerald-200">
                Live · {session.displayName}
              </span>
            )}
          </div>
          <h3 className="mt-0.5 text-sm font-bold text-white">
            {isResident
              ? residentMode === "live"
                ? "Đặt lịch & Trợ lý sạc AI thật"
                : "Chọn hồ sơ mẫu hoặc đặt lịch thật"
              : "Hỏi đáp điều phối WHY / WHAT-IF / HOW-TO"}
          </h3>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg bg-white/10 px-2 py-1 text-xs font-semibold hover:bg-white/20"
          aria-label="Thu gọn khung trợ lý"
        >
          ×
        </button>
      </div>

      {/* Phần 1 (Cư dân): Thanh danh sách kiểu `+ Đặt lịch thật` + các hồ sơ mẫu có sẵn */}
      {isResident && (
        <div className="flex flex-col gap-1 border-b border-white/10 bg-white/[0.03] px-3 py-2.5">
          <button
            type="button"
            onClick={() => setResidentMode("live")}
            className={`flex items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-semibold transition ${
              residentMode === "live"
                ? "bg-emerald-500 text-slate-950 shadow-sm"
                : "text-emerald-200 hover:bg-white/10"
            }`}
          >
            <span className="flex h-5 w-5 items-center justify-center rounded-md bg-black/20 text-sm font-bold">+</span>
            <span>
              {hasMatchingAuth ? "Đặt lịch thật bằng Trợ lý AI" : "Đặt lịch thật (Đăng nhập cư dân)"}
            </span>
          </button>

          {personas.map((p) => {
            const active = residentMode === "sample" && activePersona?.bookingId === p.bookingId;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setResidentMode("sample");
                  onSelectPersona(p);
                }}
                className={`flex items-center justify-between gap-2 rounded-xl px-2.5 py-1.5 text-left transition ${
                  active ? "bg-white/15 text-white ring-1 ring-emerald-400/50" : "text-slate-300 hover:bg-white/10"
                }`}
              >
                <div className="min-w-0">
                  <div className="truncate text-[11.5px] font-semibold">
                    🚗 {p.name} <span className="font-normal text-slate-400">· {p.roleTag}</span>
                  </div>
                </div>
                <span className="shrink-0 rounded bg-white/10 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                  {p.zone}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Nội dung chính */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {isResident && residentMode === "sample" ? (
          /* Chế độ xem mẫu: CHỈ hiện thẻ theo dõi xe mẫu đang chọn (chưa hiện khung chat AI khi chưa đăng nhập) */
          <div className="flex flex-col gap-3 p-4">
            {activePersona && (
              <div className="rounded-xl border border-white/15 bg-white/5 p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-[10px] font-semibold tracking-wider text-emerald-300 uppercase">
                      Hồ sơ mẫu · Mũi tên xanh trên 3D
                    </div>
                    <h4 className="mt-0.5 text-sm font-bold text-white">{activePersona.name}</h4>
                    <p className="text-[11px] text-slate-300">{activePersona.roleTag}</p>
                  </div>
                  <span className="rounded bg-sky-500/20 px-2 py-0.5 font-mono text-[10.5px] text-sky-200">
                    {trackedCar?.connectorId ?? "Chưa vào cổng"}
                  </span>
                </div>

                <p className="mt-2 rounded-lg bg-black/25 px-2.5 py-1.5 text-[11px] text-slate-200">
                  {activePersona.scenarioNote}
                </p>

                {trackedCar ? (
                  <div className="mt-3">
                    <div className="flex items-baseline justify-between font-mono">
                      <span className="text-lg font-bold text-emerald-300">{socPct}%</span>
                      <span className="text-[11px] text-slate-300">
                        Mục tiêu {trackedCar.socTargetPct}% · {trackedCar.powerKw} kW
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-sky-400 transition-all duration-300"
                        style={{ width: `${socPct}%` }}
                      />
                    </div>
                    <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                      <span>Trạng thái: {trackedCar.physicalState}</span>
                      {tariff && (
                        <span>
                          {formatClockFromIso(snapshot!.stationNowIso)} · {tariff.priceVnd.toLocaleString("vi-VN")}đ
                        </span>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-amber-400/25 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                    <span>Xe này chưa đến bãi ở phút hiện tại.</span>
                    <button
                      type="button"
                      onClick={() => onJumpToMinute(activePersona.arrivalMinute)}
                      className="shrink-0 rounded-md bg-amber-400 px-2 py-1 font-bold text-slate-950 hover:bg-amber-300"
                    >
                      ⏭ Tua tới lúc đến
                    </button>
                  </div>
                )}
              </div>
            )}

            <div className="rounded-xl border border-emerald-400/25 bg-emerald-500/10 p-3 text-[11px] leading-relaxed text-emerald-100">
              Muốn tự trải nghiệm đặt lịch bằng tiếng Việt/giọng nói và đưa chính xe của bạn lên bãi 3D? Bấm{" "}
              <b>+ Đặt lịch thật (Đăng nhập cư dân)</b> ở ngay phía trên.
            </div>
          </div>
        ) : hasMatchingAuth ? (
          /* Đã đăng nhập đúng vai trò → hiện khung Trợ lý AI thật (`<ChatPanel />`) */
          <div className="flex min-h-full flex-col bg-[#f6f8f9] text-[#11191f] select-text">
            {isResident && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-emerald-50 px-3 py-2 text-[11px]">
                <span className="font-semibold text-emerald-900">Đặt lịch xong? Đưa xe lên bãi 3D:</span>
                <button
                  type="button"
                  disabled={syncBusy}
                  onClick={handleSyncLatestBookingTo3D}
                  className="rounded-lg bg-emerald-600 px-2.5 py-1 font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  {syncBusy ? "Đang nạp vào 3D…" : "🚗 Đưa xe tôi vào 3D"}
                </button>
                {syncNote && <p className="w-full text-[10.5px] text-emerald-800">{syncNote}</p>}
              </div>
            )}
            <div className="p-3">
              <ChatPanel role={role} />
            </div>
          </div>
        ) : (
          /* Chưa đăng nhập vai trò này → form đăng nhập gọn 1 lần */
          <form onSubmit={handleQuickLogin} className="flex flex-col gap-3 p-4">
            <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-[11.5px] leading-relaxed text-amber-100">
              <b>Đăng nhập {isResident ? "Cư dân" : "Ban quản lý (Operator)"}:</b> Sau khi đăng nhập thành công, khung{" "}
              <b>{isResident ? "Trợ lý đặt lịch AI thật" : "AI-4 Copilot & Trigger sự cố thật"}</b> sẽ mở ngay tại đây.
            </div>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] font-semibold text-slate-300">Email</span>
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
            {authError && (
              <div className="rounded-lg border border-rose-400/40 bg-rose-950/70 px-3 py-2 text-[11px] text-rose-200">
                {authError}
              </div>
            )}
            <button
              type="submit"
              disabled={authBusy}
              className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              {authBusy ? "Đang đăng nhập…" : `Đăng nhập ${isResident ? "Cư dân" : "Ban quản lý"}`}
            </button>
          </form>
        )}
      </div>

      {/* Footer chuyển liền mạch giữa 2 phần demo */}
      <div className="border-t border-white/10 bg-black/30 p-3">
        {isResident ? (
          <button
            type="button"
            onClick={() => onSwitchPart("operator")}
            className="w-full rounded-xl bg-emerald-500 px-3 py-2.5 text-center font-bold text-slate-950 hover:bg-emerald-400"
          >
            Tiếp theo: Phần 2 · Ban quản lý &amp; Battle Mode →
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onSwitchPart("resident")}
            className="w-full rounded-xl bg-white/10 px-3 py-2 text-center font-semibold text-slate-100 hover:bg-white/20"
          >
            ← Quay lại Phần 1 · Người dùng (Cư dân)
          </button>
        )}
      </div>
    </aside>
  );
}
