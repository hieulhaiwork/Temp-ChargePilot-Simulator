"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { ConnectorStatus, DemoWorldSnapshot } from "@/lib/interactive/contract";
import { bookingSourceLabel, formatStationDateTime } from "@/lib/interactive/formatters";
import { policyNameOf } from "@/lib/policies";

const POLL_MS = 3000;
const panel = "rounded-xl border border-slate-700/80 bg-[#141f29] p-4";
const statusInfo: Record<ConnectorStatus, [string, string]> = {
  idle: ["Trống", "bg-slate-500/20 text-slate-300"],
  charging: ["Đang sạc", "bg-emerald-500/15 text-emerald-300"],
  throttled: ["Giảm tải", "bg-orange-500/15 text-orange-300"],
  paused: ["Tạm dừng", "bg-yellow-500/15 text-yellow-200"],
  finished: ["Sạc xong · chưa rút", "bg-sky-500/15 text-sky-200"],
  fault: ["Sự cố", "bg-rose-500/15 text-rose-200"],
};
const eventLabels: Record<string, string> = {
  vehicle_arrived: "Xe đến trạm", vehicle_departed: "Xe rời trạm",
  booking_created: "Đã tiếp nhận", background_request_rejected: "Không tiếp nhận xe nền",
  booking_changed: "Booking thay đổi", booking_cancelled: "Hủy booking",
  connector_fault: "Đầu nối lỗi",
  connector_restored: "Đầu nối khôi phục", power_limit_changed: "Thay đổi giới hạn nguồn",
  charge_completed: "Hoàn thành sạc", replan_requested: "Yêu cầu lập lại lịch",
  hard_limit_violated: "Cảnh báo giới hạn cứng",
};
const incidentEvents = new Set(["connector_fault", "connector_restored", "power_limit_changed", "hard_limit_violated", "background_request_rejected"]);
const kw = (n: number) => n.toFixed(1);
const dateTime = (iso: string | null | undefined, tz: string) => iso ? formatStationDateTime(iso, tz) : "—";
type Booking = components["schemas"]["Booking"];
type SchedulePlan = components["schemas"]["SchedulePlan"];

function modelLabel(b: Booking) {
  return b.vehicle_pin?.display_name ?? b.request.vehicle_model.replace(/^VINFAST_/, "VinFast ").replace(/_P\d+$/, "").replaceAll("_", " ");
}

function Kpi({ label, value, caption, risk = false }: { label: string; value: string | number; caption?: string; risk?: boolean }) {
  return <div className="min-w-0 rounded-lg border border-slate-700/70 bg-[#0e1821] p-3">
    <p className="text-[11px] font-semibold text-slate-400">{label}</p>
    <p className={`mt-1 text-2xl font-semibold tabular-nums ${risk ? "text-amber-300" : "text-white"}`}>{value}</p>
    {caption && <p className="mt-1 text-[10px] text-slate-400">{caption}</p>}
  </div>;
}

export function OperatorStationView({
  snapshot, liveReady = false, view = "overview", selectedCabinet, selectedBooking, onSelectCabinet, onSelectBooking,
  onOpenAlerts, onOpenCopilot,
}: {
  snapshot: DemoWorldSnapshot | null; liveReady?: boolean; view?: "overview" | "schedule";
  selectedCabinet?: string | null; selectedBooking?: string | null;
  onSelectCabinet?: (id: string) => void; onSelectBooking?: (id: string) => void;
  onOpenAlerts?: () => void; onOpenCopilot?: () => void;
}) {
  const api = useApiClient();
  const poll = liveReady ? POLL_MS : false;
  const [zone, setZone] = useState<"all" | "AC" | "DC">("all");
  const [filter, setFilter] = useState<"all" | "incident">("all");
  const schedule = useQuery({
    queryKey: ["operator", "schedule"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/schedule")),
    enabled: view === "schedule", refetchInterval: poll,
  });
  const bookings = useQuery({
    queryKey: ["operator", "bookings", "active"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/bookings", {params: {query: {status: ["queued", "confirmed", "charging", "completed"]}}})),
    enabled: view === "schedule", refetchInterval: poll,
  });
  const events = useQuery({
    queryKey: ["operator", "events", 200],
    queryFn: () => unwrap(api.GET("/api/v1/operator/events", {params: {query: {limit: 200}}})),
    enabled: view === "overview", refetchInterval: poll,
  });
  const decisions = useQuery({
    queryKey: ["operator", "recent-decisions"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/decision-log", {params: {query: {limit: 8}}})),
    enabled: view === "overview", refetchInterval: poll,
  });
  const tz = snapshot?.timezone ?? "Asia/Ho_Chi_Minh";
  const riskIds = new Set(snapshot?.atRiskBookingIds ?? snapshot?.vehicles.filter(v => v.atRisk).map(v => v.bookingId) ?? []);
  const queue = snapshot?.queueBookingIds ?? [];
  const bayCount = snapshot?.bays.length ?? 0;
  const occupied = snapshot?.bays.filter(b => b.occupiedBookingId !== null).length ?? 0;
  const open = snapshot?.bays.filter(b => b.status === "idle" && b.occupiedBookingId === null).length ?? 0;
  const active = snapshot?.bays.filter(b => b.powerKw > 0).length ?? 0;
  const faults = snapshot?.bays.filter(b => b.status === "fault").length ?? 0;
  const power = snapshot?.gridInputKw ?? 0;
  const cap = snapshot?.gridInputLimitKw ?? 0;
  const usePct = cap > 0 ? 100 * power / cap : null;
  const recent = (events.data ?? []).filter(e => e.type !== "tick" && (filter === "all" || incidentEvents.has(e.type))).slice(0, 12);
  const effectiveZone = zone;

  const bookingRows = (bookings.data ?? []).filter(b => b.status !== "cancelled");
  const connectedIds = new Set(snapshot?.bays.flatMap(b => b.occupiedBookingId ? [b.occupiedBookingId] : []) ?? []);
  const queued = queue.flatMap(id => {
    const b = bookingRows.find(row => row.booking_id === id); return b ? [b] : [];
  });
  const connected = bookingRows.filter(b => connectedIds.has(b.booking_id));
  const reserved = bookingRows.filter(b => b.status !== "completed" && !connectedIds.has(b.booking_id) && !queue.includes(b.booking_id));

  return <div className="space-y-4 p-4 text-xs text-slate-100">
    {!liveReady && <div role="status" className="rounded-lg border border-amber-400/40 bg-amber-500/10 p-3 text-amber-200">
      {snapshot ? "Snapshot cuối đã xác minh · có thể đã cũ. Chờ kết nối lại." : "Đang chờ snapshot Operator đã xác minh."}
    </div>}
    {snapshot && <>
      <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-400">
        <span>Trạm <b className="text-white">{snapshot.stationId ?? snapshot.profileId}</b> · Optimizer <b className="text-sky-200">{policyNameOf(snapshot.policyId)}</b></span>
        <span>Snapshot lúc {dateTime(snapshot.stationNowIso, tz)}</span>
      </div>
      <section className={panel} aria-label="Tổng quan công suất">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div><h3 className="font-semibold text-slate-300">Công suất đầu vào lưới</h3><p className="mt-1 text-3xl font-semibold tabular-nums text-white">{kw(power)} <span className="text-sm font-normal text-slate-400">/ {kw(cap)} kW</span></p></div>
          <div className="text-right"><p className="text-lg font-semibold tabular-nums text-sky-200">{usePct === null ? "—" : `${kw(usePct)}%`}</p><p className="text-[11px] text-slate-400">Sử dụng giới hạn hiện hành</p></div>
        </div>
        <div className="mt-3 h-2.5 overflow-hidden rounded-full bg-slate-800" role="progressbar" aria-label="Tỷ lệ công suất lưới" aria-valuemin={0} aria-valuemax={100} aria-valuenow={usePct === null ? undefined : Math.round(Math.min(usePct,100))}>
          <div className={`h-full rounded-full ${usePct !== null && usePct > 100 ? "bg-rose-500" : "bg-sky-400"}`} style={{width: `${Math.max(0, Math.min(usePct ?? 0,100))}%`}} />
        </div>
        <p className="mt-2 text-[11px] text-slate-400">Dư địa lưới {kw(Math.max(cap-power, 0))} kW · không đồng nghĩa công suất có thể cấp cho mọi xe</p>
      </section>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3" aria-label="Chỉ số vận hành">
        <Kpi label="Đang sạc" value={active} caption="Có công suất > 0"/>
        <Kpi label="Cổng có xe" value={`${occupied}/${bayCount}`}/>
        <Kpi label="Hàng đợi" value={queue.length}/>
        <Kpi label="Cổng trống" value={open}/>
        <Kpi label="Nguy cơ trễ hạn" value={riskIds.size} caption="Ước lượng backend" risk={riskIds.size > 0}/>
        <Kpi label="Cổng lỗi" value={faults} risk={faults > 0}/>
        {snapshot.energyCostTodayVnd != null && <Kpi label="Chi phí điện hôm nay" value={new Intl.NumberFormat("vi-VN").format(snapshot.energyCostTodayVnd)} caption="VNĐ · backend"/>}
      </div>
    </>}
    {view === "overview" && <>
      {snapshot && <section className={panel}>
        <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-bold">Cần chú ý</h3><button type="button" onClick={onOpenAlerts} className="text-sky-300 hover:underline">Cảnh báo & duyệt →</button></div>
        {riskIds.size === 0 && !(snapshot.alerts?.length) ? <p className="mt-3 text-emerald-300">Không có cảnh báo nguồn/cổng hoặc nguy cơ SLA được ghi nhận trong snapshot.</p> :
          <ul className="mt-2 space-y-2">
            {(snapshot.alerts ?? []).map((alert, i) => <li className="rounded-lg bg-rose-500/10 p-2.5 text-rose-200" key={i}>{alert}</li>)}
            {riskIds.size > 0 && <li className="rounded-lg bg-amber-500/10 p-2.5 text-amber-200">{riskIds.size} yêu cầu có nguy cơ trễ · xem phiên/lịch để xác định booking.</li>}
          </ul>}
      </section>}
      {snapshot && <section className={panel} aria-label="Đầu nối">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-bold">Đầu nối sạc</h3><div className="flex gap-1">{(["all", "AC", "DC"] as const).map(z =>
          <button key={z} type="button" aria-pressed={effectiveZone === z} onClick={() => setZone(z)} className={`rounded-lg px-2 py-1 ${effectiveZone === z ? "bg-sky-500/25 text-sky-200" : "bg-slate-800 text-slate-300"}`}>{z === "all" ? "Tất cả" : z}</button>)}</div></div>
        {(["AC","DC"] as const).filter(z => effectiveZone === "all" || effectiveZone === z).map(z => <div key={z} className="mt-3">
          <h4 className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">Khu {z}</h4>
          <div className="grid gap-2 sm:grid-cols-2">
            {snapshot.bays.filter(b=>b.zone===z).map(b => {
              const v = snapshot.vehicles.find(v => v.bookingId === b.occupiedBookingId);
              const selected = selectedCabinet === b.cabinetId || (selectedBooking !== null && selectedBooking !== undefined && b.occupiedBookingId === selectedBooking);
              const [text, color] = statusInfo[b.status];
              return <button type="button" key={b.connectorId} onClick={() => onSelectCabinet?.(b.cabinetId)}
                aria-pressed={selected} className={`min-w-0 rounded-xl border p-3 text-left transition-colors ${selected ? "border-sky-400 bg-sky-500/10" : "border-slate-700 bg-[#0e1821] hover:border-sky-500/50"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2"><b>{b.connectorId}</b><span className={`rounded-full px-2 py-1 text-[10px] font-semibold ${color}`}>{text}</span></div>
                <p className="mt-2 truncate text-sm font-medium text-white">{v ? v.vehicleModelLabel ?? v.vehicleModel : "—"}</p>
                {v && <p className="mt-1 text-[11px] text-slate-400">{v.bookingId} · SOC {v.socNowPct === null ? "—" : `${v.socEvidence === "estimated" ? "≈" : ""}${v.socNowPct.toFixed(1)}%`} {v.atRisk ? " · Sát hạn" : ""}</p>}
                <p className="mt-2 tabular-nums"><b>{kw(b.powerKw)} kW</b> <span className="text-slate-400">/ {kw(b.maxPowerKw)} kW định mức</span></p>
                <div className="mt-1.5 h-1.5 rounded-full bg-slate-800"><div className="h-full rounded-full bg-sky-500" style={{width:`${Math.min(100,100*b.powerKw/b.maxPowerKw)}%`}} /></div>
              </button>;
            })}
          </div>
        </div>)}
        <p className="mt-3 text-[11px] text-slate-400">Công suất đang cấp tại đầu nối; giảm tải không mặc định là lỗi. SOC là ước lượng nếu có dấu ≈. Bấm vào trụ 3D hoặc thẻ để xem chi tiết.</p>
      </section>}
      <section className={panel}>
        <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-bold">Quyết định hệ thống gần đây</h3><button type="button" onClick={onOpenCopilot} className="text-sky-300 hover:underline">Hỏi AI Copilot →</button></div>
        {decisions.isError ? <ErrorPanel error={decisions.error} onRetry={() => void decisions.refetch()}/> : decisions.isPending ? <p className="mt-2 text-slate-400">Đang đọc nhật ký quyết định…</p> :
          (decisions.data?.items ?? []).length === 0 ? <p className="mt-2 text-slate-400">Chưa có quyết định được ghi.</p> : <div className="mt-2 space-y-2">
            {(decisions.data?.items ?? []).slice(0,4).map(d => <div key={d.entry_id} className="rounded-lg bg-[#0e1821] p-2.5">
              <p className="flex flex-wrap justify-between gap-2"><b>{d.command.connector_id} · {d.command.type === "set_power" ? "Điều phối công suất" : d.command.type === "assign_connector" ? "Phân cổng" : d.command.type === "start" ? "Bắt đầu sạc" : "Dừng sạc"}</b><span className={d.executed ? "text-emerald-300" : "text-amber-200"}>{d.executed ? "Đã thực thi" : d.verdict?.passed === false ? "Guard chặn" : "Chưa thực thi"}</span></p>
              <p className="mt-1 text-slate-400">{dateTime(d.timestamp,tz)} · {d.command.power_kw != null ? `Mức lệnh ${kw(d.command.power_kw)} kW · ` : ""}{d.command.source === "optimizer" ? "Optimizer" : d.command.source === "agent" ? "AI Agent" : d.command.source === "operator" ? "Operator" : "Hệ thống"}</p>
              {(d.command.reason || d.note) && <p className="mt-1 break-words text-slate-300">{d.command.reason || d.note}</p>}
            </div>)}
          </div>}
      </section>
      <section className={panel}>
        <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-bold">Nhật ký vận hành</h3><select aria-label="Lọc sự kiện" value={filter} onChange={e => setFilter(e.target.value as typeof filter)} className="rounded-lg bg-slate-800 p-1.5"><option value="all">Tất cả nghiệp vụ</option><option value="incident">Cảnh báo / sự cố</option></select></div>
        {events.isError ? <ErrorPanel error={events.error} onRetry={() => void events.refetch()}/> : events.isPending ? <p className="mt-2 text-slate-400">Đang tải sự kiện…</p> : !recent.length ? <p className="mt-2 text-slate-400">Chưa ghi nhận sự kiện nghiệp vụ phù hợp trong 200 sự kiện gần nhất.</p> :
          <ol className="mt-2 space-y-2">{recent.map(e => <li key={e.event_id} className="border-l-2 border-slate-600 pl-3 py-1">
            <p className="text-[11px] text-slate-400">{dateTime(e.occurred_at,tz)}</p><b className={incidentEvents.has(e.type) ? "text-amber-200" : "text-white"}>{eventLabels[e.type] ?? "Sự kiện trạm"} {e.connector_id && `· ${e.connector_id}`}</b>
            {e.new_power_limit_kw != null && <span> · {kw(e.new_power_limit_kw)} kW</span>}
            {e.detail && <p className="mt-0.5 break-words text-slate-300">{e.detail}</p>}
          </li>)}</ol>}
        <p className="mt-3 text-[10px] text-slate-500">Đã ẩn sự kiện tick kỹ thuật; không hiển thị log mô phỏng thô.</p>
      </section>
    </>}
    {view === "schedule" && <>
      <section className={panel}>
        <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-bold">Timeline · kế hoạch optimizer</h3>{schedule.data && <span className="text-slate-400">v{schedule.data.version}</span>}</div>
        {schedule.isError ? <ErrorPanel error={schedule.error} onRetry={() => void schedule.refetch()}/> : schedule.isPending ? <p className="mt-3 text-slate-400">Đang tải lịch…</p> : schedule.data && <Timeline plan={schedule.data} snapshot={snapshot} timezone={tz} onSelectBooking={onSelectBooking}/>}
      </section>
      {bookings.isError ? <ErrorPanel error={bookings.error} onRetry={() => void bookings.refetch()}/> : bookings.isPending ? <p role="status" className="text-slate-400">Đang lấy booking…</p> : <>
        <BookingTable title="Hàng đợi tại trạm" rows={queued} order={queue} risk={riskIds} snapshot={snapshot} timezone={tz} selectedBooking={selectedBooking} onSelect={onSelectBooking}/>
        <BookingTable title="Phiên đang kết nối" rows={connected} risk={riskIds} timezone={tz} snapshot={snapshot} selectedBooking={selectedBooking} onSelect={onSelectBooking}/>
        <BookingTable title="Booking chưa vào cổng / chưa tới trạm" rows={reserved} risk={riskIds} snapshot={snapshot} timezone={tz} selectedBooking={selectedBooking} onSelect={onSelectBooking}/>
        <p className="text-[11px] text-slate-400">Thứ tự hàng chờ lấy từ snapshot; thời gian kế hoạch do backend cung cấp, không phải ETA bảo đảm. Không có slot/ETA thì hiển thị —.</p>
      </>}
    </>}
  </div>;
}

function BookingTable({title, rows, order, risk, timezone, snapshot, selectedBooking, onSelect}: {
  title: string; rows: Booking[]; order?: readonly string[]; risk: Set<string>; timezone: string;
  snapshot?: DemoWorldSnapshot | null; selectedBooking?: string | null; onSelect?: (id: string) => void;
}) {
  return <section className={panel}><h3 className="text-sm font-bold">{title} <span className="text-slate-400">({rows.length})</span></h3>
    {!rows.length ? <p className="mt-3 text-slate-400">Không có yêu cầu trong nhóm.</p> : <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[570px] text-left text-[11px]"><thead className="text-slate-400"><tr>{(order ? ["#","Xe / Booking","Pin","Đến / hạn","Dự kiến","SLA"] : ["Xe / Booking","Pin","Cổng","Đến / hạn","Dự kiến","SLA"]).map(h => <th key={h} className="p-2 font-semibold">{h}</th>)}</tr></thead>
      <tbody>{rows.map(b => {
        const v = snapshot?.vehicles.find(v => v.bookingId === b.booking_id);
        const guest = b.service_class === "best_effort";
        return <tr key={b.booking_id} className={`border-t border-slate-700/70 align-top ${selectedBooking === b.booking_id ? "bg-sky-500/15" : ""}`}>
          {order && <td className="p-2 font-bold">{order.indexOf(b.booking_id)+1}</td>}
          <td className="p-2"><button type="button" onClick={() => onSelect?.(b.booking_id)} className="text-left font-semibold text-sky-200 hover:underline">{modelLabel(b)}<br/><span className="font-normal text-slate-400">{b.booking_id}</span></button><p className="text-slate-400">{bookingSourceLabel(b.source)} · {b.request.zone}</p></td>
          <td className="p-2 whitespace-nowrap">{v?.socNowPct != null ? `≈${v.socNowPct.toFixed(1)}` : b.request.soc_now}% → {b.request.soc_target}%</td>
          {!order && <td className="p-2">{v?.connectorId ?? b.connector_id ?? "—"}</td>}
          <td className="p-2 whitespace-nowrap">{dateTime(b.request.arrival_time,timezone)}<br/><span className="text-slate-300">{guest ? b.declared_departure_at ? `Rời ${dateTime(b.declared_departure_at,timezone)}` : "Không khai báo giờ rời" : `Hạn ${dateTime(b.request.deadline,timezone)}`}</span></td>
          <td className="p-2 whitespace-nowrap">{dateTime(b.planned_start,timezone)}<br/>{dateTime(b.planned_end,timezone)}</td>
          <td className="p-2">{guest ? <span className="text-violet-200">Best effort – không cam kết</span> : risk.has(b.booking_id) ? <span className="font-semibold text-amber-200">Nguy cơ</span> : <span className="text-slate-400">{snapshot ? "Chưa báo nguy cơ" : "Chưa có snapshot"}</span>}</td>
        </tr>;
      })}</tbody></table>
    </div>}</section>;
}

function Timeline({plan, snapshot, timezone, onSelectBooking}: {plan: SchedulePlan; snapshot: DemoWorldSnapshot | null; timezone: string; onSelectBooking?: (id: string) => void}) {
  const slots = (plan.sessions ?? []).flatMap(s => (s.slots ?? []).flatMap(slot => {
    const start = Date.parse(slot.start);
    const end = start + plan.step_minutes * 60_000;
    return s.connector_id && Number.isFinite(start) && Number.isFinite(end) && end > start
      ? [{...slot, end: new Date(end).toISOString(), connector: s.connector_id, booking: s.booking_id}]
      : [];
  }));
  if (!slots.length) return <p className="mt-3 text-slate-400">Optimizer chưa cung cấp slot có thời gian. Không dựng lịch giả.</p>;
  const min = Math.min(...slots.map(s => Date.parse(s.start)));
  const max = Math.max(...slots.map(s => Date.parse(s.end)));
  const ids = snapshot?.bays.map(b => b.connectorId) ?? [...new Set(slots.map(s => s.connector!))];
  return <div className="mt-3 space-y-2">
    <div className="ml-20 flex justify-between text-[10px] text-slate-400"><span>{dateTime(new Date(min).toISOString(),timezone)}</span><span>{dateTime(new Date(max).toISOString(),timezone)}</span></div>
    {ids.map(id => <div key={id} className="flex items-center gap-2"><span className="w-[72px] shrink-0 font-mono text-[10px]">{id}</span><div className="relative h-7 flex-1 rounded bg-slate-800">
      {slots.filter(s => s.connector === id).map((s,i) => <button type="button" key={`${s.booking}-${i}`} title={`${s.booking} · ${dateTime(s.start,timezone)}–${dateTime(s.end,timezone)} · ${kw(s.power_kw)} kW`} aria-label={`${id}: ${s.booking}, ${kw(s.power_kw)} kW`} onClick={() => onSelectBooking?.(s.booking)} className="absolute h-full overflow-hidden rounded border border-sky-400/50 bg-sky-500/35 text-[10px] text-white hover:bg-sky-500/70" style={{left:`${100*(Date.parse(s.start)-min)/(max-min)}%`,width:`${100*(Date.parse(s.end)-Date.parse(s.start))/(max-min)}%`}}>{kw(s.power_kw)} kW</button>)}
    </div></div>)}
    <p className="text-[11px] text-slate-400">Chỉ vẽ slot thực có trong kế hoạch phiên bản {plan.version}. Rolling optimizer có thể chỉ công bố bước hiện tại; không suy diễn lịch tương lai.</p>
  </div>;
}
