"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ChangeBookingDialog } from "@/components/resident/ChangeBookingDialog";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatDate, formatKwh, formatTime, formatVnd } from "@/lib/format";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";

type BookingStatus = components["schemas"]["BookingStatus"];

const STATUS_LABEL: Record<BookingStatus, string> = {
  confirmed: "Đã xác nhận",
  queued: "Trong hàng chờ",
  charging: "Đang sạc",
  completed: "Đã hoàn thành",
  cancelled: "Đã huỷ",
};

export function ResidentPlanView({ onGoBook }: { onGoBook?: () => void }) {
  const api = useApiClient();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);

  const sessionQuery = useQuery({
    queryKey: ["resident", "session"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/session")),
  });
  const queueQuery = useQuery({
    queryKey: ["resident", "queue"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/queue")),
  });

  const cancelMutation = useMutation({
    mutationFn: (bookingId: string) =>
      unwrap(api.DELETE("/api/v1/resident/bookings/{booking_id}", { params: { path: { booking_id: bookingId } } })),
    onSuccess: () => {
      setConfirmCancel(false);
      void queryClient.invalidateQueries({ queryKey: ["resident"] });
    },
  });

  useReportInteractionBusy(cancelMutation.isPending);

  if (sessionQuery.isPending) {
    return <p role="status" className="p-4 text-xs text-slate-300">Đang tải kế hoạch sạc…</p>;
  }
  if (sessionQuery.isError) {
    return (
      <div className="p-3">
        <ErrorPanel error={sessionQuery.error} onRetry={() => void sessionQuery.refetch()} />
      </div>
    );
  }

  const booking = sessionQuery.data?.booking ?? null;
  const active = booking && !["completed", "cancelled"].includes(booking.status);

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      {booking ? (
        <div className="flex flex-col gap-2.5 rounded-xl border border-white/15 bg-white/5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-white">Lịch #{booking.booking_id}</span>
            <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
              {STATUS_LABEL[booking.status]}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-300">
            <span>Mẫu xe: <b className="text-white">{booking.request.vehicle_model}</b></span>
            <span>Đầu nối: <b className="text-white">{booking.connector_id ?? "Đang xếp"}</b></span>
            <span>Pin: <b className="text-white">{booking.request.soc_now}% → {booking.request.soc_target}%</b></span>
            <span>Vùng: <b className="text-white">{booking.request.zone}</b></span>
            <span>Khung sạc: <b className="text-white">{formatTime(booking.planned_start)}–{formatTime(booking.planned_end)}</b></span>
            <span>Hạn lấy xe: <b className="text-white">{formatTime(booking.request.deadline)} {formatDate(booking.request.deadline)}</b></span>
            <span>Điện pin: <b className="text-white">{formatKwh(booking.energy.battery_energy_kwh)}</b></span>
            <span>Chi phí ước tính: <b className="text-white">{formatVnd(booking.estimated_cost_vnd)}</b></span>
          </div>

          {active && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditing(true)}
                className="rounded-lg bg-sky-500/25 px-3 py-1.5 font-semibold text-sky-100 hover:bg-sky-500/40"
              >
                Đổi yêu cầu
              </button>
              {confirmCancel ? (
                <>
                  <button
                    type="button"
                    disabled={cancelMutation.isPending}
                    onClick={() => cancelMutation.mutate(booking.booking_id)}
                    className="rounded-lg bg-rose-500 px-3 py-1.5 font-bold text-white hover:bg-rose-400 disabled:opacity-45"
                  >
                    {cancelMutation.isPending ? "Đang huỷ…" : "Xác nhận huỷ lịch"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmCancel(false)}
                    className="rounded-lg bg-white/10 px-2.5 py-1.5 text-slate-200"
                  >
                    Giữ lại
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmCancel(true)}
                  className="rounded-lg bg-rose-500/20 px-3 py-1.5 font-semibold text-rose-200 hover:bg-rose-500/35"
                >
                  Huỷ lịch
                </button>
              )}
            </div>
          )}
          {cancelMutation.isError && <ErrorPanel error={cancelMutation.error} />}
        </div>
      ) : (
        <div className="flex flex-col gap-2 rounded-xl border border-white/15 bg-white/5 p-4 text-center">
          <div className="font-semibold text-white">Chưa có lịch sạc đang hiệu lực</div>
          <p className="text-[11px] text-slate-300">Đặt lịch qua biểu mẫu hoặc trao đổi với Trợ lý AI.</p>
          {onGoBook && (
            <button
              type="button"
              onClick={onGoBook}
              className="mx-auto mt-1 rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950"
            >
              Đặt lịch ngay
            </button>
          )}
        </div>
      )}

      {queueQuery.data?.position != null && (
        <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-[11px] text-amber-100">
          Vị trí hàng chờ: <b>{queueQuery.data.position}/{queueQuery.data.queue_length}</b> · Dự kiến bắt đầu:{" "}
          <b>{formatTime(queueQuery.data.estimated_start)}</b>
        </div>
      )}

      {editing && booking && (
        <ChangeBookingDialog
          booking={booking}
          onClose={() => setEditing(false)}
          onUpdated={() => void sessionQuery.refetch()}
        />
      )}
    </div>
  );
}
