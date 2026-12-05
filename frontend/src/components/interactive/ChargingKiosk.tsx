"use client";

import { useEffect, useEffectEvent, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import createClient from "openapi-fetch";

import { unwrap } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { components, paths } from "@/lib/api/schema";
import { API_URL } from "@/lib/env";
import { demoFetch, type InteractionMode } from "@/lib/interactive/connection";
import { formatStationDateTime } from "@/lib/interactive/formatters";

const api = createClient<paths>({
  baseUrl: API_URL,
  fetch: (request) => demoFetch(request, { cache: "no-store" }),
});
type Arrival = components["schemas"]["GuestArrival"];
type Visit = components["schemas"]["GuestVisit"];
type Clock = components["schemas"]["DemoClockStatusResponse"];
type Receipt = { visit: Visit; ticket: string };

const statusLabel: Record<Visit["status"], string> = {
  accepted: "Đã tiếp nhận",
  queued: "Đang chờ",
  connected: "Đã vào cổng",
  charging: "Đang sạc",
  finished: "Sạc xong",
  departed: "Đã rời trạm",
};
const inputClass = "w-full rounded-lg border border-white/15 bg-[#17202a] px-2.5 py-2 text-slate-100 disabled:opacity-60";
const buttonClass = "rounded-lg bg-violet-400 px-3 py-2 font-bold text-slate-950 hover:bg-violet-300 disabled:opacity-45";

export const newKioskAttempt = () => Array.from(crypto.getRandomValues(new Uint8Array(32)), (value) =>
  value.toString(16).padStart(2, "0")).join("");

function message(cause: unknown) {
  return cause instanceof Error ? cause.message : "Chưa xác minh được phản hồi của trạm.";
}

export function ChargingKiosk({
  initialAttempt, open, onClose, available, runId, mode, clock, timezone, remainingMinutes, onClock, onRefresh, onBusy,
}: {
  initialAttempt: string;
  open: boolean;
  onClose: () => void;
  available: boolean;
  runId: string | null;
  mode: InteractionMode;
  clock: Clock | null;
  timezone?: string;
  remainingMinutes?: number;
  onClock: (status: Clock) => void;
  onRefresh: () => void;
  onBusy: (busy: boolean) => void;
}) {
  const [attempt, setAttempt] = useState(initialAttempt);
  const [model, setModel] = useState("");
  const [zone, setZone] = useState<Arrival["zone"] | "">("");
  const [current, setCurrent] = useState("30");
  const [target, setTarget] = useState("80");
  const [stay, setStay] = useState("");
  const [consent, setConsent] = useState(false);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [rejection, setRejection] = useState<string | null>(null);
  const [pending, setPending] = useState<Arrival | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [holdError, setHoldError] = useState<string | null>(null);
  const [holdReady, setHoldReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const leaseRequest = useRef(Promise.resolve());
  const publishClock = useEffectEvent((status: Clock) => onClock(status));
  const formVisible = open && available && !receipt && !rejection;
  const runHeaders = runId ? { "X-Expected-Run-ID": runId } : undefined;
  const vehicles = useQuery({
    queryKey: ["guest", runId, "catalog"],
    queryFn: () => unwrap(api.GET("/api/v1/vehicles", { headers: runHeaders })),
    enabled: formVisible,
  });
  const station = useQuery({
    queryKey: ["guest", runId, "config"],
    queryFn: () => unwrap(api.GET("/api/v1/station/config", { headers: runHeaders })),
    enabled: formVisible,
  });
  const selectedModel = vehicles.data?.find((vehicle) => vehicle.vehicle_model === model);
  const zones = Array.from(new Set(station.data?.connectors.map((connector) => connector.zone)))
    .filter((item) => item === "AC" || Boolean(selectedModel?.max_dc_kw));
  const selectedZone = zone && zones.includes(zone) ? zone : zones[0] ?? "";
  const maxStay = Math.min(1440, remainingMinutes ?? 1440);
  const valid = Boolean(selectedModel && selectedZone && consent && current.trim() && target.trim()
    && Number(current) >= 0 && Number(target) <= 100 && Number(target) > Number(current)
    && (!stay || (Number.isInteger(Number(stay)) && Number(stay) >= 1 && Number(stay) <= maxStay)));

  useEffect(() => {
    if (!formVisible || mode !== "freeze" || !runId || !attempt) return;
    const params = { header: { "Idempotency-Key": attempt } };
    const headers = { "X-Expected-Run-ID": runId };
    let active = true;
    let requested = false;
    let timer: ReturnType<typeof setTimeout>;
    const heartbeat = (acquire: boolean) => {
      leaseRequest.current = leaseRequest.current.then(async () => {
        if (!active) return;
        requested = true;
        const options = { params, headers, signal: AbortSignal.timeout(5000) };
        try {
          const result = await unwrap(acquire
            ? api.POST("/api/v1/demo/guest/hold", options)
            : api.PATCH("/api/v1/demo/guest/hold", options));
          if (!active) return;
          setHoldReady(true);
          setHoldError(null);
          publishClock(result);
          timer = setTimeout(() => heartbeat(false), 7500);
        } catch (cause) {
          if (!active) return;
          setHoldReady(false);
          setHoldError(message(cause));
          timer = setTimeout(() => heartbeat(true), 6000);
        }
      });
    };
    heartbeat(true);
    return () => {
      active = false;
      clearTimeout(timer);
      // A late acquire must finish before release or a new acquire for this form.
      leaseRequest.current = leaseRequest.current.then(async () => {
        if (requested) {
          await api.DELETE("/api/v1/demo/guest/hold", { params, headers, signal: AbortSignal.timeout(5000) }).catch(() => {});
        }
      });
    };
  }, [attempt, formVisible, mode, runId]);

  const ticket = receipt?.ticket;
  useEffect(() => {
    if (!open || !runId || !ticket || !available) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function poll() {
      try {
        const visit = await unwrap(api.GET("/api/v1/demo/guest/status", {
          params: { header: { "X-Guest-Ticket": ticket! } }, headers: { "X-Expected-Run-ID": runId! },
          signal: controller.signal,
        }));
        if (!active) return;
        setReceipt({ visit, ticket: ticket! });
        setStatusError(null);
        if (visit.status === "departed") return;
      } catch (cause) {
        if (!active) return;
        setStatusError(message(cause));
        if (cause instanceof ApiError && [403, 404, 422].includes(cause.status)) return;
      }
      timer = setTimeout(() => void poll(), 1700);
    }
    void poll();
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [available, open, runId, ticket]);

  function start() {
    setAttempt(newKioskAttempt());
    setHoldReady(false);
    setHoldError(null);
    setReceipt(null);
    setRejection(null);
    setPending(null);
    setError(null);
    setStatusError(null);
    setConsent(false);
  }

  // Each open form has its own lease credential. Closing an unused form releases it.
  function close() {
    if (submitting.current) return;
    if (!pending) {
      setAttempt(newKioskAttempt());
      setHoldReady(false);
      setHoldError(null);
    }
    onClose();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!runId || !available || !attempt || submitting.current || (!pending && (!valid || mode === "freeze" && !holdReady))) return;
    const body: Arrival = pending ?? {
      vehicle_model: model, zone: selectedZone || "AC", soc_now: Number(current), soc_target: Number(target),
      stay_minutes: stay ? Number(stay) : null, accept_best_effort: true,
    };
    const params = { header: { "Idempotency-Key": attempt } };
    const headers = { "X-Expected-Run-ID": runId };
    submitting.current = true;
    onBusy(true);
    setBusy(true);
    setError(null);
    setPending(body);
    try {
      const result = await unwrap(api.POST("/api/v1/demo/guest/arrivals", { params, headers, body }));
      if (result.visit && result.guest_ticket) {
        setReceipt({ visit: result.visit, ticket: result.guest_ticket });
      } else if (result.status === "rejected" && result.reason) {
        setRejection(result.reason);
      } else {
        throw new Error("Chưa nhận được biên nhận của trạm.");
      }
      setPending(null);
    } catch (cause) {
      setError(message(cause));
    } finally {
      submitting.current = false;
      onBusy(false);
      setBusy(false);
      onRefresh();
    }
  }

  if (!open) return null;
  const visit = receipt?.visit;
  return (
    <aside aria-label="Charging Kiosk" className="pointer-events-auto flex max-h-full w-[352px] max-w-full flex-col overflow-hidden rounded-2xl border border-violet-400/45 bg-[#121923f5] text-sm text-slate-100 shadow-2xl backdrop-blur-md">
      <div className="flex items-start justify-between border-b border-white/10 px-4 py-3">
        <div>
          <h2 className="text-base font-bold text-violet-200">Charging Kiosk</h2>
          <p className="text-xs text-slate-300">Xe không dùng ứng dụng</p>
        </div>
        <button type="button" aria-label="Đóng Charging Kiosk" disabled={busy} onClick={close} className="rounded-lg bg-white/10 px-2 py-1 disabled:opacity-45">×</button>
      </div>
      <div className="min-h-0 space-y-3 overflow-y-auto overscroll-contain px-4 py-3">
        <p className="text-xs text-slate-300">{available ? "Run đang chạy" : "Run chưa sẵn sàng"} · {formatStationDateTime(clock?.station_now ?? visit?.station_now ?? null, timezone)}</p>
        {!available && <p role="status">Kiosk cần một lượt Presentation cục bộ đang hoạt động.</p>}
        {visit ? (
          <div className="space-y-2">
            <p role="status" className="font-bold text-violet-200">{statusLabel[visit.status]} · {visit.display_code}</p>
            <p>{vehicles.data?.find((vehicle) => vehicle.vehicle_model === visit.vehicle_model)?.display_name ?? visit.vehicle_model} · Khu {visit.zone}</p>
            <p>{visit.declared_departure_at ? `Giờ rời ${formatStationDateTime(visit.declared_departure_at, timezone)}` : "Không khai báo giờ rời"}</p>
            <p className="text-xs text-slate-300">
              {visit.connector_id && <span>Cổng {visit.connector_id} · </span>}
              {visit.queue_position != null && <span>Vị trí chờ trong khu {visit.queue_position} · </span>}
              {visit.soc != null && <span>Pin {visit.soc}% · </span>}
              {visit.power_kw != null && <span>{visit.power_kw.toFixed(1)} kW</span>}
            </p>
            {statusError && <p role="alert" className="text-amber-200">Trạng thái chưa cập nhật. {statusError}</p>}
            {available && <button type="button" className={buttonClass} onClick={start}>Tạo lượt thử mới</button>}
          </div>
        ) : rejection ? (
          <div className="space-y-2">
            <p role="status" className="font-bold text-amber-200">Không tiếp nhận</p>
            <p>{rejection}</p>
            {available && <button type="button" className={buttonClass} onClick={start}>Tạo lượt thử mới</button>}
          </div>
        ) : available && (
          <form className="space-y-3" onSubmit={submit}>
            <p className="rounded-lg bg-violet-400/10 p-2 text-xs text-violet-100">Sạc theo khả năng trạm, không cam kết SOC trước giờ rời. Xe có thể chờ, giảm công suất hoặc tạm dừng.</p>
                <fieldset disabled={busy || pending !== null} className="space-y-2">
                  <label className="block text-xs">Mẫu xe
                    <select required aria-label="Mẫu xe" value={model} onChange={(event) => setModel(event.target.value)} className={inputClass}>
                      <option value="">Chọn mẫu xe</option>
                      {vehicles.data?.map((vehicle) => <option key={vehicle.vehicle_model} value={vehicle.vehicle_model}>{vehicle.display_name}</option>)}
                    </select>
                  </label>
                  <label className="block text-xs">Vùng sạc
                    <select required aria-label="Vùng sạc" value={selectedZone} onChange={(event) => setZone(event.target.value as Arrival["zone"])} className={inputClass}>
                      {!zones.length && <option value="">Chưa có vùng phù hợp</option>}
                      {zones.map((item) => <option key={item}>{item}</option>)}
                    </select>
                  </label>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="text-xs">SOC hiện tại (%)
                      <input required type="number" min="0" max="99.9" step="0.1" value={current} onChange={(event) => setCurrent(event.target.value)} className={inputClass} />
                    </label>
                    <label className="text-xs">SOC mục tiêu (%)
                      <input required type="number" min="0.1" max="100" step="0.1" value={target} onChange={(event) => setTarget(event.target.value)} className={inputClass} />
                    </label>
                  </div>
                  {Number(target) <= Number(current) && <p className="text-xs text-amber-200">SOC mục tiêu phải cao hơn SOC hiện tại.</p>}
                  <label className="block text-xs">Dự kiến rời sau (phút, tùy chọn)
                    <input type="number" min="1" max={maxStay} placeholder="Không khai báo" value={stay} onChange={(event) => setStay(event.target.value)} className={inputClass} />
                  </label>
                  {stay && Number(stay) > maxStay && <p className="text-xs text-amber-200">Giờ rời phải nằm trong lượt mô phỏng.</p>}
                  <label className="flex items-start gap-2 text-xs">
                    <input required type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
                    Tôi đồng ý sạc best effort và chờ nếu cần.
                  </label>
                </fieldset>
                {(vehicles.isError || station.isError) && <p role="alert" className="text-xs text-amber-200">Chưa tải được danh mục hoặc cấu hình trạm.</p>}
                {mode === "freeze" && !holdReady && !holdError && <p className="text-xs">Đang giữ đồng hồ để nhập xe…</p>}
                {holdError && <p role="alert" className="text-xs text-amber-200">{holdError} Đang thử giữ đồng hồ lại.</p>}
                {error && <p role="alert" className="text-xs text-amber-200">{error}</p>}
                <button type="submit" className={buttonClass} disabled={busy || (!pending && (!valid || mode === "freeze" && !holdReady))}>
                  {busy ? "Đang kiểm tra trạm…" : pending ? "Thử gửi lại" : "Đưa xe vào trạm"}
                </button>
          </form>
        )}
      </div>
    </aside>
  );
}
