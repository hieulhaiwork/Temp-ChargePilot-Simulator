"use client";

import { useQuery } from "@tanstack/react-query";

import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import { formatKw, formatTime } from "@/lib/format";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import { describeStationSituation, formatStationClock } from "@/lib/interactive/formatters";

const LIVE_POLL_MS = 4_000;

export function OperatorStationView({
  snapshot,
  liveReady = false,
}: {
  snapshot: DemoWorldSnapshot | null;
  liveReady?: boolean;
}) {
  const api = useApiClient();
  const pollInterval = liveReady ? LIVE_POLL_MS : false;

  const schedule = useQuery({
    queryKey: ["operator", "schedule"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/schedule")),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });
  const bookings = useQuery({
    queryKey: ["operator", "bookings", "active"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/operator/bookings", {
          params: { query: { status: ["queued", "confirmed", "charging"] } },
        }),
      ),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });
  const events = useQuery({
    queryKey: ["operator", "events", 15],
    queryFn: () => unwrap(api.GET("/api/v1/operator/events", { params: { query: { limit: 15 } } })),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });

  const activeCharging = snapshot?.vehicles.filter((v) => v.connectorId !== null && v.powerKw > 0).length ?? 0;
  const connectedCount = snapshot?.vehicles.filter((v) => v.connectorId !== null).length ?? 0;
  const queueCount = snapshot?.queueBookingIds.length ?? 0;
  const faultCount = snapshot?.bays.filter((b) => b.status === "fault").length ?? 0;

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      {!liveReady && (
        <div role="status" className="rounded-lg border border-amber-400/35 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-100">
          {snapshot
            ? "Dữ liệu hiển thị có thể đã cũ — đang chờ xác minh lại kết nối Live WebSocket."
            : "Đang chờ xác minh snapshot đầu tiên từ Primary Live Runtime…"}
        </div>
      )}

      {/* Operational KPIs from verified Live snapshot */}
      {snapshot && (
        <section className="rounded-xl border border-white/15 bg-white/5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-white">Giám sát trạm LIVE</span>
            <span className="font-mono text-[10.5px] text-emerald-300">
              {snapshot.policyId} · {formatStationClock(snapshot.stationNowIso, snapshot.timezone)}
            </span>
          </div>
          <div className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
            <div className="rounded-lg bg-black/25 p-2">
              <div className="text-[10px] text-slate-400">Công suất lưới</div>
              <div className="font-mono font-bold text-white">
                {snapshot.gridInputKw.toFixed(1)} / {snapshot.gridInputLimitKw} kW
              </div>
            </div>
            <div className="rounded-lg bg-black/25 p-2">
              <div className="text-[10px] text-slate-400">Xe đang sạc / cắm / chờ</div>
              <div className="font-mono font-bold text-white">
                {activeCharging} / {connectedCount} / {queueCount}
              </div>
            </div>
          </div>
          <p className="mt-2 text-[11px] text-slate-300">
            {describeStationSituation(snapshot)}
            {faultCount > 0 ? ` · ${faultCount} đầu nối lỗi` : ""}
          </p>
        </section>
      )}

      {/* Connectors */}
      {snapshot && (
        <section className="rounded-xl border border-white/15 bg-white/5 p-3">
          <div className="mb-2 font-bold text-slate-200">Đầu nối ({snapshot.bays.length})</div>
          <div className="grid grid-cols-2 gap-1.5 text-[10.5px]">
            {snapshot.bays.map((bay) => (
              <div key={bay.connectorId} className="flex items-center justify-between rounded bg-black/25 px-2 py-1">
                <span className="font-mono font-semibold text-white">{bay.connectorId}</span>
                <span className="font-mono text-slate-300">
                  {bay.status} · {bay.powerKw.toFixed(1)}/{bay.maxPowerKw}kW
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Queue & active schedule */}
      <section className="rounded-xl border border-white/15 bg-white/5 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-slate-200">Hàng đợi & Lịch sạc</span>
          {schedule.isPending ? (
            <span className="text-[10px] text-slate-400">Đang tải lịch…</span>
          ) : schedule.data ? (
            <span className="font-mono text-[10px] text-slate-400">
              Lịch v{schedule.data.version} · {schedule.data.sessions?.length ?? 0} phiên
            </span>
          ) : null}
        </div>
        {bookings.isPending ? (
          <p role="status" className="mt-2 text-[11px] text-slate-400">Đang tải danh sách booking hoạt động…</p>
        ) : bookings.isError ? (
          <div className="mt-2">
            <ErrorPanel error={bookings.error} onRetry={() => void bookings.refetch()} />
          </div>
        ) : (bookings.data?.length ?? 0) === 0 ? (
          <p className="mt-2 text-[11px] text-slate-400">Chưa có booking hoạt động trong hàng đợi hoặc đang sạc.</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-1.5 text-[11px]">
            {bookings.data!.slice(0, 10).map((b) => (
              <li key={b.booking_id} className="flex items-center justify-between gap-2 rounded bg-black/25 px-2 py-1.5">
                <div className="min-w-0 truncate">
                  <span className="font-mono font-semibold text-white">{b.booking_id}</span>
                  <span className="ml-1.5 text-slate-300">
                    {b.request.vehicle_model} · {b.request.soc_now}%→{b.request.soc_target}%
                  </span>
                </div>
                <span className="shrink-0 font-mono text-[10px] text-emerald-300">
                  {b.connector_id ?? b.status} · hạn {formatTime(b.request.deadline)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Recent station events */}
      <section className="rounded-xl border border-white/15 bg-white/5 p-3">
        <div className="mb-2 font-bold text-slate-200">Sự kiện trạm gần nhất</div>
        {events.isPending ? (
          <p role="status" className="text-[11px] text-slate-400">Đang tải sự kiện trạm…</p>
        ) : events.isError ? (
          <ErrorPanel error={events.error} onRetry={() => void events.refetch()} />
        ) : (events.data?.length ?? 0) === 0 ? (
          <p className="text-[11px] text-slate-400">Chưa có sự kiện nào.</p>
        ) : (
          <ul className="flex flex-col gap-1 text-[10.5px] text-slate-300">
            {events.data!.slice(0, 8).map((ev) => (
              <li key={ev.event_id ?? `${ev.type}-${ev.occurred_at}`} className="rounded bg-black/25 px-2 py-1">
                <span className="font-mono text-sky-300">{formatTime(ev.occurred_at)}</span>{" "}
                <b className="text-white">{ev.type}</b>
                {ev.connector_id ? ` · ${ev.connector_id}` : ""}
                {ev.new_power_limit_kw != null ? ` · ${formatKw(ev.new_power_limit_kw)}` : ""}
                {ev.detail ? ` — ${ev.detail}` : ""}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
