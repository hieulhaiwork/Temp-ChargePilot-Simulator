"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  AndroidTimePicker,
  BatteryBarSlider,
  nowRoundedMinutes,
  slotFromTotal,
  slotToIso,
  slotToTotal,
  type ClockSlot,
} from "@/components/resident/BookingControls";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { newIdempotencyKey, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatDate, formatKwh, formatTime, formatVnd } from "@/lib/format";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";
import { useStationClock } from "@/lib/stationClock";

type ChargeRequest = components["schemas"]["ChargeRequest"];
type ScheduleProposal = components["schemas"]["ScheduleProposal"];
type Booking = components["schemas"]["Booking"];

export function ResidentBookingForm({ onBooked }: { onBooked?: (booking: Booking) => void }) {
  const api = useApiClient();
  const queryClient = useQueryClient();
  const stationClock = useStationClock();
  const clockRef = stationClock?.stationNowIso ?? null;

  const vehicles = useQuery({
    queryKey: ["catalog", "vehicles"],
    queryFn: () => unwrap(api.GET("/api/v1/vehicles")),
    staleTime: 5 * 60_000,
  });
  const tariff = useQuery({
    queryKey: ["catalog", "tariff"],
    queryFn: () => unwrap(api.GET("/api/v1/tariff")),
    staleTime: 5 * 60_000,
  });
  const me = useQuery({
    queryKey: ["auth", "me"],
    queryFn: () => unwrap(api.GET("/api/v1/auth/me")),
  });

  const [vehicle, setVehicle] = useState("");
  const [socNow, setSocNow] = useState(30);
  const [socTarget, setSocTarget] = useState(80);
  const [zone, setZone] = useState<"AC" | "DC">("DC");
  const [mode, setMode] = useState<"reservation" | "walk_in">("walk_in");
  const [arrivalSlot, setArrivalSlot] = useState<ClockSlot>(() => slotFromTotal(nowRoundedMinutes(clockRef) + 30));
  const [deadlineSlot, setDeadlineSlot] = useState<ClockSlot>(() => slotFromTotal(nowRoundedMinutes(clockRef) + 60));
  const [proposal, setProposal] = useState<{ request: ChargeRequest; proposal: ScheduleProposal; key: string } | null>(null);
  const [confirmed, setConfirmed] = useState<Booking | null>(null);

  const model = vehicle || me.data?.vehicle_model || vehicles.data?.[0]?.vehicle_model || "";
  const minTarget = Math.min(100, socNow + 5);
  const nowTotal = nowRoundedMinutes(clockRef);
  const minArrivalTotal = nowTotal + 5;
  const startTotal = mode === "reservation" ? Math.max(minArrivalTotal, slotToTotal(arrivalSlot)) : nowTotal;
  const minDeadlineTotal = startTotal + 15;

  const request: ChargeRequest = {
    vehicle_model: model,
    soc_now: socNow,
    soc_target: socTarget,
    mode,
    zone,
    arrival_time: mode === "reservation" ? slotToIso(arrivalSlot, clockRef) : null,
    deadline: slotToIso(deadlineSlot, clockRef),
  };

  const estimate = useQuery({
    queryKey: ["energy-estimate", model, socNow, socTarget],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/energy-estimates", {
          params: { query: { vehicle_model: model, soc_now: socNow, soc_target: socTarget } },
        }),
      ),
    enabled: Boolean(model) && socTarget > socNow && socTarget <= 100,
  });

  const quote = useMutation({
    mutationFn: (body: ChargeRequest) => unwrap(api.POST("/api/v1/resident/quotes", { body })),
    onSuccess: (result, body) => {
      setConfirmed(null);
      setProposal({ request: body, proposal: result, key: newIdempotencyKey() });
    },
  });

  const confirm = useMutation({
    mutationFn: (draft: { request: ChargeRequest; key: string }) =>
      unwrap(
        api.POST("/api/v1/resident/bookings", {
          body: draft.request,
          params: { header: { "Idempotency-Key": draft.key } },
        }),
      ),
    onSuccess: (booking) => {
      setProposal(null);
      setConfirmed(booking);
      void queryClient.invalidateQueries({ queryKey: ["resident"] });
      onBooked?.(booking);
    },
  });

  useReportInteractionBusy(quote.isPending || confirm.isPending);

  const handleSubmitQuote = (e: FormEvent) => {
    e.preventDefault();
    if (!model || socTarget <= socNow) return;
    quote.mutate(request);
  };

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      <div className="rounded-lg border border-sky-400/30 bg-sky-500/10 p-2.5 text-[11px] text-sky-100">
        Biểu mẫu đặt lịch trực tiếp qua Live API (hoạt động độc lập với LLM). Mọi con số năng lượng và khung giờ do hệ thống tính toán.
      </div>

      {confirmed && (
        <div role="status" className="rounded-lg border border-emerald-400/40 bg-emerald-500/15 p-3 text-[11.5px] text-emerald-100">
          <div className="font-bold">Đã xác nhận lịch sạc #{confirmed.booking_id}</div>
          <div className="mt-1 text-slate-200">
            Cổng: <b>{confirmed.connector_id ?? "Đang xếp hàng"}</b> · Dự kiến xong: <b>{formatTime(confirmed.planned_end)}</b> · Chi phí ước tính: <b>{formatVnd(confirmed.estimated_cost_vnd)}</b>
          </div>
        </div>
      )}

      {proposal ? (
        <div className="flex flex-col gap-2.5 rounded-xl border border-emerald-400/35 bg-white/5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-white">Phương án đề xuất</span>
            <span
              className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                proposal.proposal.feasible ? "bg-emerald-500/20 text-emerald-200" : "bg-rose-500/20 text-rose-200"
              }`}
            >
              {proposal.proposal.feasible ? "Kịp giờ lấy xe" : "Chưa kịp hạn"}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-300">
            <span>Đầu nối: <b className="text-white">{proposal.proposal.connector_id ?? "Hàng chờ"}</b></span>
            <span>Chi phí: <b className="text-white">{formatVnd(proposal.proposal.estimated_cost_vnd)}</b></span>
            <span>Bắt đầu: <b className="text-white">{formatTime(proposal.proposal.planned_start)}</b></span>
            <span>Đạt {proposal.request.soc_target}%: <b className="text-white">{formatTime(proposal.proposal.planned_end)}</b></span>
            <span>Điện pin: <b className="text-white">{formatKwh(proposal.proposal.energy.battery_energy_kwh)}</b></span>
            <span>Hạn: <b className="text-white">{formatTime(proposal.request.deadline)} {formatDate(proposal.request.deadline)}</b></span>
          </div>
          {confirm.isError && <ErrorPanel error={confirm.error} />}
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={!proposal.proposal.feasible || confirm.isPending}
              onClick={() => confirm.mutate({ request: proposal.request, key: proposal.key })}
              className="flex-1 rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
            >
              {confirm.isPending ? "Đang xác nhận…" : "Xác nhận đặt lịch"}
            </button>
            <button
              type="button"
              disabled={confirm.isPending}
              onClick={() => setProposal(null)}
              className="rounded-lg bg-white/10 px-3 py-2 font-semibold text-slate-200 hover:bg-white/20"
            >
              Sửa yêu cầu
            </button>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmitQuote} className="flex flex-col gap-3">
          <label className="flex flex-col gap-1">
            <span className="font-semibold text-slate-300">Mẫu xe</span>
            <select
              aria-label="Mẫu xe"
              value={model}
              onChange={(e) => setVehicle(e.target.value)}
              className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-2 text-xs text-white"
            >
              {vehicles.data?.map((v) => (
                <option key={v.vehicle_model} value={v.vehicle_model}>
                  {v.display_name} ({v.usable_capacity_kwh} kWh)
                </option>
              ))}
            </select>
          </label>

          <div className="grid grid-cols-2 gap-2">
            <div className="flex flex-col gap-1">
              <span className="font-semibold text-slate-300">Vùng sạc</span>
              <div className="grid grid-cols-2 gap-1">
                {(["AC", "DC"] as const).map((z) => (
                  <button
                    key={z}
                    type="button"
                    aria-pressed={zone === z}
                    onClick={() => setZone(z)}
                    className={`rounded-lg py-1.5 font-bold ${
                      zone === z ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200"
                    }`}
                  >
                    {z}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <span className="font-semibold text-slate-300">Hình thức</span>
              <div className="grid grid-cols-2 gap-1">
                {([["walk_in", "Tại bãi"], ["reservation", "Đặt trước"]] as const).map(([m, label]) => (
                  <button
                    key={m}
                    type="button"
                    aria-pressed={mode === m}
                    onClick={() => setMode(m)}
                    className={`rounded-lg py-1.5 font-bold ${
                      mode === m ? "bg-sky-400 text-slate-950" : "bg-white/10 text-slate-200"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-white/95 p-2.5 text-slate-900">
            <BatteryBarSlider
              label="Pin hiện tại"
              value={socNow}
              minAllowed={0}
              maxAllowed={95}
              fillColor="#0ea5e9"
              onChange={(v) => {
                setSocNow(v);
                if (socTarget < Math.min(100, v + 5)) setSocTarget(Math.min(100, v + 5));
              }}
            />
            <div className="mt-2">
              <BatteryBarSlider
                label="Pin mục tiêu"
                value={socTarget}
                minAllowed={minTarget}
                maxAllowed={100}
                baseFillPercent={socNow}
                fillColor="#10b981"
                onChange={(v) => setSocTarget(Math.max(minTarget, v))}
              />
            </div>
            {estimate.data && (
              <p className="mt-2 text-[11px] font-medium text-emerald-900">
                Cần nạp: <b>{formatKwh(estimate.data.battery_energy_kwh)}</b> vào pin (lưới:{" "}
                <b>{formatKwh(estimate.data.grid_energy_kwh)}</b>)
              </p>
            )}
          </div>

          <div className="rounded-xl border border-white/10 bg-white/95 p-2.5 text-slate-900">
            {mode === "reservation" && (
              <div className="mb-3">
                <AndroidTimePicker
                  label="Giờ dự kiến đến bãi"
                  value={arrivalSlot}
                  minAllowedTotal={minArrivalTotal}
                  tariffPeriods={tariff.data?.periods}
                  onChange={setArrivalSlot}
                />
              </div>
            )}
            <AndroidTimePicker
              label="Giờ cần lấy xe (hạn)"
              value={deadlineSlot}
              minAllowedTotal={minDeadlineTotal}
              tariffPeriods={tariff.data?.periods}
              onChange={setDeadlineSlot}
            />
          </div>

          {quote.isError && <ErrorPanel error={quote.error} />}

          <button
            type="submit"
            disabled={!model || quote.isPending || socTarget <= socNow}
            className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
          >
            {quote.isPending ? "Đang tính phương án…" : "Xem phương án sạc"}
          </button>
        </form>
      )}
    </div>
  );
}
