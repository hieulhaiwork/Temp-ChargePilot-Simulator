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
const MAX_HORIZON_HOURS = 12;
const MAX_HORIZON_NOTICE = "Chỉ hỗ trợ đặt lịch trong vòng 12 giờ kể từ hiện tại.";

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

export function ResidentBookingForm({ onBooked, runEndMs }: { onBooked?: (booking: Booking) => void; runEndMs?: number }) {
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
  const [selectedArrival, setArrivalSlot] = useState<ClockSlot | null>(null);
  const [selectedDeadline, setDeadlineSlot] = useState<ClockSlot | null>(null);
  const [timeAdjustNotice, setTimeAdjustNotice] = useState<string | null>(null);
  const [proposal, setProposal] = useState<{ request: ChargeRequest; proposal: ScheduleProposal; key: string } | null>(null);
  const [confirmed, setConfirmed] = useState<Booking | null>(null);

  const selectedCar = vehicle
    ? vehicles.data?.find((car) => car.vehicle_id === vehicle)
    : vehicles.data?.find((car) => car.is_default) ?? (vehicles.data?.length === 1 ? vehicles.data[0] : undefined);
  const model = selectedCar?.vehicle_model ?? "";
  const minTarget = Math.min(100, socNow + 5);
  // Keep G8.4's live earliest-arrival default, now at the remote picker's one-minute precision.
  const nowMs = clockRef ? Date.parse(clockRef) : Number.NaN;
  const nowTotal = clockRef ? getStationLocalParts(clockRef).totalMinutesInDay : nowRoundedMinutes();
  const minArrivalTotal = nowTotal + Number(Number.isFinite(nowMs) && nowMs % 60_000 !== 0);
  const horizonMs = Math.min(nowMs + MAX_HORIZON_HOURS * 3600_000, runEndMs ?? Infinity);
  const maxHorizonTotal = nowTotal + (Number.isFinite(horizonMs) ? Math.floor((horizonMs - nowMs) / 60_000) : MAX_HORIZON_HOURS * 60);
  const maxArrivalTotal = maxHorizonTotal - MIN_WINDOW_MINUTES;
  const arrivalSlot = selectedArrival ?? slotFromTotal(minArrivalTotal);
  const startTotal = Math.max(minArrivalTotal, slotToTotal(arrivalSlot));
  const minDeadlineTotal = startTotal + MIN_WINDOW_MINUTES;
  const deadlineSlot = selectedDeadline ?? slotFromTotal(Math.min(maxHorizonTotal, startTotal + defaultDurationForZone(zone)));
  const arrivalTariffAt = clockRef ? slotToIso(arrivalSlot, clockRef) : null;
  const deadlineTariffAt = clockRef ? slotToIso(deadlineSlot, clockRef) : null;
  const arrivalTariff = useQuery({
    queryKey: ["catalog", "tariff-at", arrivalTariffAt],
    queryFn: () => unwrap(api.GET("/api/v1/tariff/at", { params: { query: { at: arrivalTariffAt! } } })),
    enabled: !!arrivalTariffAt,
    staleTime: 60_000,
  });
  const deadlineTariff = useQuery({
    queryKey: ["catalog", "tariff-at", deadlineTariffAt],
    queryFn: () => unwrap(api.GET("/api/v1/tariff/at", { params: { query: { at: deadlineTariffAt! } } })),
    enabled: !!deadlineTariffAt,
    staleTime: 60_000,
  });

  const arrivalIso = slotToIso(arrivalSlot, clockRef);
  const deadlineIso = slotToIso(deadlineSlot, clockRef);

  // R2: Kiểm tra ràng buộc thời gian theo giờ trạm trước khi cho phép gửi quote.
  const arrivalMs = Date.parse(arrivalIso);
  const deadlineMs = Date.parse(deadlineIso);

  let timeValidationError: string | null = null;
  if (!Number.isFinite(nowMs) || !Number.isFinite(deadlineMs) || !Number.isFinite(arrivalMs)) {
    timeValidationError = "Mốc thời gian không hợp lệ.";
  } else if (Number.isFinite(nowMs) && arrivalMs < nowMs) {
    timeValidationError = "Giờ dự kiến đến bãi phải sau thời điểm hiện tại của trạm.";
  } else if (deadlineMs <= arrivalMs) {
    timeValidationError = "Giờ lấy xe (hạn) phải sau giờ dự kiến đến bãi.";
  } else if (deadlineMs - arrivalMs < MIN_WINDOW_MINUTES * 60_000) {
    timeValidationError = `Khoảng thời gian sạc tối thiểu là ${MIN_WINDOW_MINUTES} phút tính từ giờ dự kiến đến bãi.`;
  } else if (
    Number.isFinite(nowMs) &&
    (deadlineMs - nowMs > MAX_HORIZON_HOURS * 3600_000 || arrivalMs - nowMs > MAX_HORIZON_HOURS * 3600_000)
  ) {
    timeValidationError = MAX_HORIZON_NOTICE;
  } else if (runEndMs != null && deadlineMs > runEndMs) {
    timeValidationError = "Giờ lấy xe phải trước hoặc tại thời điểm run kết thúc.";
  }

  const request: ChargeRequest = {
    vehicle_model: model,
    owned_vehicle_id: selectedCar?.vehicle_id,
    soc_now: socNow,
    soc_target: socTarget,
    mode: "reservation",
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
    const clampedTotal = Math.max(minArrivalTotal, Math.min(maxArrivalTotal, slotToTotal(next)));
    const normalized = slotFromTotal(clampedTotal);
    const nextArrivalTotal = slotToTotal(normalized);
    setArrivalSlot(normalized);
    if (slotToTotal(deadlineSlot) < nextArrivalTotal + MIN_WINDOW_MINUTES) {
      const targetTotal = Math.min(maxHorizonTotal, nextArrivalTotal + Math.max(MIN_WINDOW_MINUTES, defaultDurationForZone(zone)));
      setDeadlineSlot(slotFromTotal(targetTotal));
      setTimeAdjustNotice("Đã tự động lùi giờ lấy xe sau giờ dự kiến đến bãi.");
    } else {
      setTimeAdjustNotice(null);
    }
  };

  const handleDeadlineChange = (next: ClockSlot) => {
    setTimeAdjustNotice(null);
    setDeadlineSlot(slotFromTotal(Math.min(maxHorizonTotal, slotToTotal(next))));
  };

  const handleZoneChange = (nextZone: "AC" | "DC") => {
    setZone(nextZone);
    if (slotToTotal(deadlineSlot) < minDeadlineTotal) {
      setDeadlineSlot(slotFromTotal(Math.min(maxHorizonTotal, startTotal + Math.max(MIN_WINDOW_MINUTES, defaultDurationForZone(nextZone)))));
      setTimeAdjustNotice("Đã điều chỉnh giờ lấy xe phù hợp với vùng sạc đã chọn.");
    }
  };

  const alternativeRequest = (alt: Alternative): ChargeRequest | null => {
    if (!proposal || alt.kind === "join_queue" || (!alt.request && alt.soc_target == null && !alt.deadline)) return null;
    const original = proposal.request;
    const next = alt.request ?? {
      ...original,
      soc_target: alt.soc_target ?? original.soc_target,
      deadline: alt.deadline ?? original.deadline,
    };
    // Alternatives may change time or target, never the resident's identity/vehicle ownership or booking mode.
    const body: ChargeRequest = {...next, mode: "reservation", vehicle_model: original.vehicle_model,
      owned_vehicle_id: original.owned_vehicle_id};
    const arrival = Date.parse(body.arrival_time ?? "");
    const deadline = Date.parse(body.deadline);
    if (!Number.isFinite(nowMs) || !Number.isFinite(arrival) || !Number.isFinite(deadline) ||
        arrival < nowMs || deadline - arrival < MIN_WINDOW_MINUTES * 60_000 ||
        deadline > horizonMs ||
        body.soc_target <= body.soc_now || body.soc_target > 100 ||
        (body.arrival_time === original.arrival_time && body.deadline === original.deadline &&
         body.soc_target === original.soc_target && body.zone === original.zone)) return null;
    return body;
  };

  const handleApplyAlternative = (alt: Alternative) => {
    if (busy || !canWrite()) return;
    const body = alternativeRequest(alt);
    if (!body) return;
    if (body.owned_vehicle_id) setVehicle(body.owned_vehicle_id);
    setSocNow(body.soc_now);
    setSocTarget(body.soc_target);
    setZone(body.zone);
    const altArrival = isoToClockSlot(body.arrival_time, clockRef);
    if (altArrival) setArrivalSlot(altArrival);
    const altDeadline = isoToClockSlot(body.deadline, clockRef);
    if (altDeadline) setDeadlineSlot(altDeadline);
    setTimeAdjustNotice(null);
    confirm.reset();
    // Keep the proposal visible during re-quote, but lock all confirmation while pending.
    // Only the fresh successful quote can expose a new confirmation/idempotency key.
    quote.mutate(body);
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

          {/* R4: Reasons khi không khả thi; gom gọn chi tiết kỹ thuật & giả định vào mục gập mở */}
          {!activeProposal.feasible && reasons.length > 0 && (
            <div className="rounded-lg border border-amber-400/30 bg-amber-500/10 p-2.5 text-[11px]">
              <div className="font-semibold text-amber-200">Lý do chưa kịp giờ lấy xe</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-amber-50/90">
                {reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}

          {((activeProposal.feasible && reasons.length > 0) || assumptions.length > 0) && (
            <details className="rounded-lg border border-white/10 bg-black/20 px-2.5 py-2 text-[10.5px] text-slate-300">
              <summary className="cursor-pointer font-semibold text-slate-300 hover:text-white">
                Chi tiết tính toán & giả định (tùy chọn)
              </summary>
              <div className="mt-2 flex flex-col gap-2">
                {activeProposal.feasible && reasons.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-4">
                    {reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                )}
                {assumptions.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-4 text-slate-400">
                    {assumptions.map((a) => (
                      <li key={a}>{a}</li>
                    ))}
                  </ul>
                )}
              </div>
            </details>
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
                    disabled={busy || !alternativeRequest(alt)}
                    onClick={() => handleApplyAlternative(alt)}
                    className="self-start rounded bg-sky-400/25 px-2.5 py-1 text-[10.5px] font-semibold text-sky-100 hover:bg-sky-400/40 disabled:opacity-45"
                  >
                    {alternativeRequest(alt) ? "Áp dụng để tính lại" : "Sửa yêu cầu để tiếp tục"}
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

          {quote.isPending && <p role="status" className="text-sky-200">Đang tính lại phương án đã chọn…</p>}
          {quote.isError && <ErrorPanel error={quote.error} />}
          {confirm.isError && <ErrorPanel error={confirm.error} />}
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={!activeProposal.feasible || busy || quote.isError}
              onClick={() => {
                if (!activeProposal.feasible || busy || quote.isError || !canWrite()) return;
                confirm.mutate({ request: proposal.request, key: proposal.key });
              }}
              className="flex-1 rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
            >
              {confirm.isPending ? "Đang xác nhận…" : "Xác nhận đặt lịch"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => { quote.reset(); confirm.reset(); setProposal(null); }}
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

          <div className="flex flex-col gap-1">
            <span className="font-semibold text-slate-300">Vùng sạc</span>
            <div className="grid grid-cols-2 gap-1.5">
              {([["AC", "AC · 11 kW"], ["DC", "DC · 60 kW"]] as const).map(([z, label]) => (
                <button
                  key={z}
                  type="button"
                  disabled={busy}
                  aria-pressed={zone === z}
                  onClick={() => handleZoneChange(z)}
                  className={`rounded-lg py-1.5 font-bold disabled:opacity-50 ${
                    zone === z ? "bg-emerald-500 text-slate-950" : "bg-white/10 text-slate-200 hover:bg-white/15"
                  }`}
                >
                  {label}
                </button>
              ))}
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
            <div className="mb-3 border-b border-white/10 pb-3">
              <AndroidTimePicker
                label="Giờ dự kiến đến bãi"
                value={arrivalSlot}
                minAllowedTotal={minArrivalTotal}
                maxAllowedTotal={maxArrivalTotal}
                maxLimitNotice={MAX_HORIZON_NOTICE}
                stationNowIso={clockRef}
                tariffQuote={arrivalTariff.data}
                theme="dark"
                onChange={handleArrivalChange}
              />
              <button type="button" disabled={busy} onClick={() => {
                handleArrivalChange(slotFromTotal(minArrivalTotal));
                setArrivalSlot(null);
              }} className="mt-2 text-xs font-semibold text-emerald-200 underline">
                Chọn giờ sớm nhất
              </button>
            </div>
            <AndroidTimePicker
              label="Giờ cần lấy xe (hạn)"
              value={deadlineSlot}
              minAllowedTotal={minDeadlineTotal}
              maxAllowedTotal={maxHorizonTotal}
              maxLimitNotice={MAX_HORIZON_NOTICE}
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
