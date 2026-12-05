"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  AndroidTimePicker,
  VerticalBatteryPair,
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
import { useCanWrite } from "@/lib/auth/sessionScope";
import { getStationLocalParts, useStationClock } from "@/lib/stationClock";

type ChargeRequest = components["schemas"]["ChargeRequest"];
type ScheduleProposal = components["schemas"]["ScheduleProposal"];
type Alternative = components["schemas"]["Alternative"];
type Booking = components["schemas"]["Booking"];

const MIN_WINDOW_MINUTES = 15;

function defaultDurationForZone(zone: "AC" | "DC"): number {
  return zone === "DC" ? 30 : 60;
}

function isoToClockSlot(iso: string | null | undefined, stationNowIso?: string | null): ClockSlot | null {
  if (!iso || Number.isNaN(Date.parse(iso))) return null;
  const target = getStationLocalParts(iso);
  const today = getStationLocalParts(stationNowIso, 0);
  const dayOffset: 0 | 1 = target.ymd > today.ymd ? 1 : 0;
  return slotFromTotal(dayOffset * 24 * 60 + target.hour * 60 + target.minute);
}

export function ResidentBookingForm({ onBooked }: { onBooked?: (booking: Booking) => void }) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const stationClock = useStationClock();
  const clockRef = stationClock?.stationNowIso ?? null;

  const vehicles = useQuery({
    queryKey: ["resident", "owned-vehicles"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/vehicles")),
  });

  const [vehicle, setVehicle] = useState("");
  const [socNow, setSocNow] = useState(30);
  const [socTarget, setSocTarget] = useState(80);
  const [zone, setZone] = useState<"AC" | "DC">("DC");
  const [mode, setMode] = useState<"reservation" | "walk_in">("walk_in");
  const [arrivalSlot, setArrivalSlot] = useState<ClockSlot>(() => slotFromTotal(nowRoundedMinutes(clockRef) + 30));
  const [deadlineSlot, setDeadlineSlot] = useState<ClockSlot>(() => slotFromTotal(nowRoundedMinutes(clockRef) + 60));
  const [timeAdjustNotice, setTimeAdjustNotice] = useState<string | null>(null);
  const [proposal, setProposal] = useState<{ request: ChargeRequest; proposal: ScheduleProposal; key: string } | null>(null);
  const [confirmed, setConfirmed] = useState<Booking | null>(null);

  const selectedCar = vehicle
    ? vehicles.data?.find((car) => car.vehicle_id === vehicle)
    : vehicles.data?.find((car) => car.is_default) ?? (vehicles.data?.length === 1 ? vehicles.data[0] : undefined);
  const model = selectedCar?.vehicle_model ?? "";
  const minTarget = Math.min(100, socNow + 5);
  const arrivalTariffAt = clockRef ? slotToIso(arrivalSlot, clockRef) : null;
  const deadlineTariffAt = clockRef ? slotToIso(deadlineSlot, clockRef) : null;
  const arrivalTariff = useQuery({
    queryKey: ["catalog", "tariff-at", arrivalTariffAt],
    queryFn: () => unwrap(api.GET("/api/v1/tariff/at", { params: { query: { at: arrivalTariffAt! } } })),
    enabled: !!arrivalTariffAt && mode === "reservation",
    staleTime: 60_000,
  });
  const deadlineTariff = useQuery({
    queryKey: ["catalog", "tariff-at", deadlineTariffAt],
    queryFn: () => unwrap(api.GET("/api/v1/tariff/at", { params: { query: { at: deadlineTariffAt! } } })),
    enabled: !!deadlineTariffAt,
    staleTime: 60_000,
  });

  const nowTotal = nowRoundedMinutes(clockRef);
  const maxHorizonTotal = nowTotal + 24 * 60;
  const minArrivalTotal = nowTotal + 5;
  const startTotal = mode === "reservation" ? Math.max(minArrivalTotal, slotToTotal(arrivalSlot)) : nowTotal;
  const minDeadlineTotal = startTotal + MIN_WINDOW_MINUTES;

  const arrivalIso = mode === "reservation" ? slotToIso(arrivalSlot, clockRef) : null;
  const deadlineIso = slotToIso(deadlineSlot, clockRef);

  // R2: Kiểm tra ràng buộc thời gian theo giờ trạm trước khi cho phép gửi quote.
  const nowMs = clockRef ? Date.parse(clockRef) : Number.NaN;
  const arrivalMs = arrivalIso ? Date.parse(arrivalIso) : nowMs;
  const deadlineMs = Date.parse(deadlineIso);

  let timeValidationError: string | null = null;
  if (!Number.isFinite(deadlineMs) || (arrivalIso !== null && !Number.isFinite(arrivalMs))) {
    timeValidationError = "Mốc thời gian không hợp lệ.";
  } else if (mode === "reservation" && Number.isFinite(nowMs) && arrivalMs < nowMs) {
    timeValidationError = "Giờ dự kiến đến bãi phải sau thời điểm hiện tại của trạm.";
  } else if (mode === "reservation" && deadlineMs <= arrivalMs) {
    timeValidationError = "Giờ lấy xe (hạn) phải sau giờ dự kiến đến bãi.";
  } else if (mode === "reservation" && deadlineMs - arrivalMs < MIN_WINDOW_MINUTES * 60_000) {
    timeValidationError = `Khoảng thời gian sạc tối thiểu là ${MIN_WINDOW_MINUTES} phút tính từ giờ dự kiến đến bãi.`;
  } else if (mode === "walk_in" && Number.isFinite(nowMs) && deadlineMs - nowMs < MIN_WINDOW_MINUTES * 60_000) {
    timeValidationError = `Giờ lấy xe (hạn) phải sau thời điểm hiện tại ít nhất ${MIN_WINDOW_MINUTES} phút.`;
  }

  const request: ChargeRequest = {
    vehicle_model: model,
    owned_vehicle_id: selectedCar?.vehicle_id,
    soc_now: socNow,
    soc_target: socTarget,
    mode,
    zone,
    arrival_time: arrivalIso,
    deadline: deadlineIso,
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

  const busy = quote.isPending || confirm.isPending;
  useReportInteractionBusy(busy);

  const handleArrivalChange = (next: ClockSlot) => {
    const normalized = slotToTotal(next) < minArrivalTotal ? slotFromTotal(minArrivalTotal) : next;
    const nextArrivalTotal = slotToTotal(normalized);
    setArrivalSlot(normalized);
    if (slotToTotal(deadlineSlot) < nextArrivalTotal + MIN_WINDOW_MINUTES) {
      const adjusted = slotFromTotal(nextArrivalTotal + Math.max(MIN_WINDOW_MINUTES, defaultDurationForZone(zone)));
      setDeadlineSlot(adjusted);
      setTimeAdjustNotice("Đã tự động lùi giờ lấy xe sau giờ dự kiến đến bãi.");
    } else {
      setTimeAdjustNotice(null);
    }
  };

  const handleDeadlineChange = (next: ClockSlot) => {
    setTimeAdjustNotice(null);
    setDeadlineSlot(next);
  };

  const handleModeChange = (nextMode: "reservation" | "walk_in") => {
    setMode(nextMode);
    setTimeAdjustNotice(null);
    const offset = defaultDurationForZone(zone);
    if (nextMode === "reservation") {
      const normalizedArrival = slotToTotal(arrivalSlot) < minArrivalTotal ? slotFromTotal(minArrivalTotal) : arrivalSlot;
      setArrivalSlot(normalizedArrival);
      const arrTotal = slotToTotal(normalizedArrival);
      if (slotToTotal(deadlineSlot) < arrTotal + MIN_WINDOW_MINUTES) {
        setDeadlineSlot(slotFromTotal(arrTotal + Math.max(MIN_WINDOW_MINUTES, offset)));
        setTimeAdjustNotice("Đã điều chỉnh giờ lấy xe phù hợp với lịch đặt trước.");
      }
    } else if (slotToTotal(deadlineSlot) < nowTotal + MIN_WINDOW_MINUTES) {
      setDeadlineSlot(slotFromTotal(nowTotal + Math.max(MIN_WINDOW_MINUTES, offset)));
    }
  };

  const handleZoneChange = (nextZone: "AC" | "DC") => {
    setZone(nextZone);
    if (slotToTotal(deadlineSlot) < minDeadlineTotal) {
      setDeadlineSlot(slotFromTotal(startTotal + Math.max(MIN_WINDOW_MINUTES, defaultDurationForZone(nextZone))));
      setTimeAdjustNotice("Đã điều chỉnh giờ lấy xe phù hợp với vùng sạc đã chọn.");
    }
  };

  const handleApplyAlternative = (alt: Alternative) => {
    if (busy) return;
    if (alt.request) {
      if (alt.request.owned_vehicle_id) setVehicle(alt.request.owned_vehicle_id);
      setSocNow(alt.request.soc_now);
      setSocTarget(alt.request.soc_target);
      setZone(alt.request.zone);
      setMode(alt.request.mode);
      const altArrival = isoToClockSlot(alt.request.arrival_time, clockRef);
      if (altArrival) setArrivalSlot(altArrival);
      const altDeadline = isoToClockSlot(alt.request.deadline, clockRef);
      if (altDeadline) setDeadlineSlot(altDeadline);
    } else {
      if (alt.soc_target != null) {
        setSocTarget(Math.max(minTarget, Math.min(100, alt.soc_target)));
      }
      const altDeadline = isoToClockSlot(alt.deadline, clockRef);
      if (altDeadline) setDeadlineSlot(altDeadline);
    }
    // Luôn yêu cầu tính lại phương án (quote) trước khi xác nhận, không bao giờ tự động confirm.
    setProposal(null);
    setTimeAdjustNotice("Đã áp dụng gợi ý vào biểu mẫu — hãy bấm Xem phương án sạc để kiểm tra lại.");
  };

  const handleSubmitQuote = (e: FormEvent) => {
    e.preventDefault();
    if (!model || socTarget <= socNow || timeValidationError || busy || !canWrite()) return;
    quote.mutate(request);
  };

  const activeProposal = proposal?.proposal ?? null;
  const reasons = activeProposal?.reasons ?? [];
  const assumptions = activeProposal?.assumptions ?? [];
  const alternatives = activeProposal?.alternatives ?? [];

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      <div className="rounded-lg border border-sky-400/30 bg-sky-500/10 p-2.5 text-[11px] text-sky-100">
        Biểu mẫu đặt lịch trực tiếp qua Live API (hoạt động độc lập với LLM). Mọi con số năng lượng và khung giờ do hệ thống tính toán.
      </div>

      {confirmed && (
        <div role="status" className="rounded-lg border border-emerald-400/40 bg-emerald-500/15 p-3 text-[11.5px] text-emerald-100">
          <div className="font-bold">Đã xác nhận lịch sạc #{confirmed.booking_id}</div>
          <div className="mt-1 text-slate-200">
            Cổng: <b>{confirmed.connector_id ?? "Đang xếp hàng"}</b> · Dự kiến xong: <b>{formatTime(confirmed.planned_end)}</b> · Chi phí điện đầu vào ước tính (chưa VAT): <b>{formatVnd(confirmed.estimated_cost_vnd)}</b>
          </div>
        </div>
      )}

      {proposal && activeProposal ? (
        <div className="flex flex-col gap-2.5 rounded-xl border border-emerald-400/35 bg-white/5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-white">Phương án đề xuất</span>
            <span
              className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                activeProposal.feasible ? "bg-emerald-500/20 text-emerald-200" : "bg-rose-500/20 text-rose-200"
              }`}
            >
              {activeProposal.feasible ? "Ước tính kịp giờ lấy xe" : "Chưa kịp giờ lấy xe"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-300">
            <span>
              Đầu nối:{" "}
              <b className="text-white">
                {activeProposal.connector_id ??
                  (activeProposal.queue_position != null ? `Hàng chờ #${activeProposal.queue_position}` : "Hàng chờ")}
              </b>
            </span>
            <span>Chi phí điện đầu vào ước tính (chưa VAT): <b className="text-white">{formatVnd(activeProposal.estimated_cost_vnd)}</b></span>
            <span>Bắt đầu dự kiến: <b className="text-white">{formatTime(activeProposal.planned_start)}</b></span>
            <span>Đạt {proposal.request.soc_target}% dự kiến: <b className="text-white">{formatTime(activeProposal.planned_end)}</b></span>
            <span>Điện vào pin: <b className="text-white">{formatKwh(activeProposal.energy.battery_energy_kwh)}</b></span>
            <span>Điện lấy từ lưới: <b className="text-white">{formatKwh(activeProposal.energy.grid_energy_kwh)}</b></span>
            <span>Hạn lấy xe: <b className="text-white">{formatTime(proposal.request.deadline)} {formatDate(proposal.request.deadline)}</b></span>
            {activeProposal.slack_minutes != null && (
              <span>
                Độ dư hạn:{" "}
                <b className="text-white">
                  {activeProposal.slack_minutes >= 0 ? `+${activeProposal.slack_minutes} phút` : `${activeProposal.slack_minutes} phút`}
                </b>
              </span>
            )}
          </div>

          {/* R4: Certainty = conditional */}
          {activeProposal.certainty === "conditional" && (
            <div
              role="status"
              data-testid="proposal-conditional"
              className="rounded-lg border border-amber-400/40 bg-amber-500/15 p-2.5 text-[11px] text-amber-100"
            >
              <div className="font-bold">Phương án có điều kiện (chưa phải cam kết cố định)</div>
              <p className="mt-1 text-amber-50/90">
                Kế hoạch này phụ thuộc vào phê duyệt HITL đang chờ xử lý: {activeProposal.approvals_pending_for_booking} đề nghị cho xe của bạn và{" "}
                {activeProposal.approvals_pending_for_others} đề nghị khác trong trạm.
              </p>
            </div>
          )}

          {/* R4: Reasons */}
          {reasons.length > 0 && (
            <div className="rounded-lg border border-white/10 bg-black/25 p-2.5 text-[11px]">
              <div className="font-semibold text-slate-200">Lý do từ bộ lập lịch</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-300">
                {reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}

          {/* R4: Assumptions */}
          {assumptions.length > 0 && (
            <div className="rounded-lg border border-white/10 bg-black/20 p-2.5 text-[10.5px] text-slate-300">
              <div className="font-semibold text-slate-200">Giả định tính toán (ước tính, không phải SLA)</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          )}

          {/* R4: Alternatives when infeasible or provided */}
          {alternatives.length > 0 && (
            <div
              data-testid="proposal-alternatives"
              className="flex flex-col gap-2 rounded-lg border border-sky-400/35 bg-sky-500/10 p-2.5 text-[11px]"
            >
              <div className="font-bold text-sky-200">Phương án thay thế gợi ý</div>
              {alternatives.map((alt, idx) => (
                <div
                  key={`${alt.kind}-${alt.description}-${idx}`}
                  className="flex flex-col gap-1.5 rounded-lg border border-white/10 bg-black/25 p-2"
                >
                  <div className="font-medium text-white">{alt.description}</div>
                  <div className="flex flex-wrap gap-2 text-[10.5px] text-slate-300">
                    {alt.soc_target != null && <span>Mục tiêu: <b>{alt.soc_target}%</b></span>}
                    {alt.deadline && (
                      <span>
                        Hạn mới: <b>{formatTime(alt.deadline)} {formatDate(alt.deadline)}</b>
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleApplyAlternative(alt)}
                    className="self-start rounded bg-sky-400/25 px-2.5 py-1 text-[10.5px] font-semibold text-sky-100 hover:bg-sky-400/40 disabled:opacity-45"
                  >
                    Áp dụng để tính lại
                  </button>
                </div>
              ))}
            </div>
          )}

          {!activeProposal.feasible && alternatives.length === 0 && (
            <p className="text-[11px] text-amber-200">
              Yêu cầu hiện tại chưa kịp giờ lấy xe. Hãy bấm Sửa yêu cầu để giảm mức pin mục tiêu hoặc lùi hạn lấy xe.
            </p>
          )}

          {confirm.isError && <ErrorPanel error={confirm.error} />}
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={!activeProposal.feasible || busy}
              onClick={() => {
                if (!activeProposal.feasible || busy || !canWrite()) return;
                confirm.mutate({ request: proposal.request, key: proposal.key });
              }}
              className="flex-1 rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
            >
              {confirm.isPending ? "Đang xác nhận…" : "Xác nhận đặt lịch"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setProposal(null)}
              className="rounded-lg bg-white/10 px-3 py-2 font-semibold text-slate-200 hover:bg-white/20 disabled:opacity-45"
            >
              Sửa yêu cầu
            </button>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmitQuote} className="flex min-w-0 flex-col gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="font-semibold text-slate-300">Mẫu xe</span>
            <select
              aria-label="Mẫu xe"
              disabled={busy}
              value={selectedCar?.vehicle_id ?? ""}
              onChange={(e) => setVehicle(e.target.value)}
              className="w-full max-w-full min-w-0 truncate rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-2 text-xs text-white disabled:opacity-50"
            >
              <option value="">Chọn xe của bạn</option>
              {vehicles.data?.map((v) => (
                <option key={v.vehicle_id} value={v.vehicle_id}>
                  {v.nickname} · {v.display_name}
                </option>
              ))}
            </select>
            {vehicles.data?.length === 0 && <p className="text-amber-200">Bạn chưa có xe. Hãy thêm xe trong Hồ sơ.</p>}
            {vehicles.isError && <ErrorPanel error={vehicles.error} onRetry={() => void vehicles.refetch()} />}
          </label>

          <div className="grid grid-cols-2 gap-2">
            <div className="flex flex-col gap-1">
              <span className="font-semibold text-slate-300">Vùng sạc</span>
              <div className="grid grid-cols-2 gap-1">
                {(["AC", "DC"] as const).map((z) => (
                  <button
                    key={z}
                    type="button"
                    disabled={busy}
                    aria-pressed={zone === z}
                    onClick={() => handleZoneChange(z)}
                    className={`rounded-lg py-1.5 font-bold disabled:opacity-50 ${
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
                    disabled={busy}
                    aria-pressed={mode === m}
                    onClick={() => handleModeChange(m)}
                    className={`rounded-lg py-1.5 font-bold disabled:opacity-50 ${
                      mode === m ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200 hover:bg-white/15"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="w-full max-w-full overflow-hidden rounded-xl border border-white/15 bg-white/5 p-2 text-slate-100">
            <VerticalBatteryPair
              socNow={socNow}
              socTarget={socTarget}
              minTarget={minTarget}
              estimatedBatteryKwh={estimate.data?.battery_energy_kwh ?? null}
              theme="dark"
              onSocNowChange={(v) => {
                setSocNow(v);
                if (socTarget < Math.min(100, v + 5)) setSocTarget(Math.min(100, v + 5));
              }}
              onSocTargetChange={(v) => setSocTarget(Math.max(minTarget, v))}
            />
            {estimate.data && (
              <p className="mt-2 px-1 text-center text-[11px] font-medium text-emerald-200">
                Cần nạp: <b className="text-white">{formatKwh(estimate.data.battery_energy_kwh)}</b> vào pin (lưới:{" "}
                <b className="text-white">{formatKwh(estimate.data.grid_energy_kwh)}</b>)
              </p>
            )}
          </div>

          <div className="w-full max-w-full overflow-hidden rounded-xl border border-white/15 bg-white/5 p-2.5 text-slate-100">
            {mode === "reservation" && (
              <div className="mb-3 border-b border-white/10 pb-3">
                <AndroidTimePicker
                  label="Giờ dự kiến đến bãi"
                  value={arrivalSlot}
                  minAllowedTotal={minArrivalTotal}
                  maxAllowedTotal={maxHorizonTotal}
                  stationNowIso={clockRef}
                  tariffQuote={arrivalTariff.data}
                  theme="dark"
                  onChange={handleArrivalChange}
                />
              </div>
            )}
            <AndroidTimePicker
              label="Giờ cần lấy xe (hạn)"
              value={deadlineSlot}
              minAllowedTotal={minDeadlineTotal}
              maxAllowedTotal={maxHorizonTotal}
              stationNowIso={clockRef}
              tariffQuote={deadlineTariff.data}
              theme="dark"
              onChange={handleDeadlineChange}
            />
          </div>

          <p className="text-[11px] text-slate-200">Biểu giá điện đầu vào lưới, chưa VAT; không phải giá dịch vụ sạc.</p>

          {timeAdjustNotice && (
            <div role="status" className="rounded-lg border border-sky-400/35 bg-sky-500/15 px-2.5 py-1.5 text-[11px] text-sky-100">
              {timeAdjustNotice}
            </div>
          )}

          {timeValidationError && (
            <div
              role="alert"
              data-testid="booking-time-error"
              className="rounded-lg border border-rose-400/40 bg-rose-950/75 px-2.5 py-2 text-[11px] text-rose-100"
            >
              {timeValidationError}
            </div>
          )}

          {quote.isError && <ErrorPanel error={quote.error} />}

          <button
            type="submit"
            disabled={!selectedCar || busy || socTarget <= socNow || timeValidationError !== null}
            className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
          >
            {quote.isPending ? "Đang tính phương án…" : "Xem phương án sạc"}
          </button>
        </form>
      )}
    </div>
  );
}
