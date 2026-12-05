"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { ChangeBookingDialog } from "@/components/resident/ChangeBookingDialog";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatDate, formatKwh, formatTime, formatVnd } from "@/lib/format";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";
import { useCanWrite } from "@/lib/auth/sessionScope";

type BookingStatus = components["schemas"]["BookingStatus"];

const STATUS_LABEL: Record<BookingStatus, string> = {
  confirmed: "Đã xác nhận",
  queued: "Trong hàng chờ",
  charging: "Đang sạc",
  completed: "Đã hoàn thành",
  cancelled: "Đã huỷ",
};

const LIVE_POLL_MS = 4_000;

export interface ResidentPlanViewProps {
  liveReady?: boolean;
  freezeReady?: boolean;
  freezeError?: string | null;
  onRetryFreeze?: () => void;
  onNeedsFreezeChange?: (needed: boolean) => void;
  onGoBook?: () => void;
  onActiveBookingChange?: (hero: { bookingId: string; connectorId: string | null } | null) => void;
}

export function ResidentPlanView({
  liveReady = false,
  freezeReady = true,
  freezeError = null,
  onRetryFreeze,
  onNeedsFreezeChange,
  onGoBook,
  onActiveBookingChange,
}: ResidentPlanViewProps) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);

  const interactiveOpen = editing || confirmCancel;
  const pollInterval = liveReady && !interactiveOpen ? LIVE_POLL_MS : false;

  useEffect(() => {
    return () => {
      onNeedsFreezeChange?.(false);
    };
  }, [onNeedsFreezeChange]);

  const setEditingState = (next: boolean) => {
    setEditing(next);
    onNeedsFreezeChange?.(next || confirmCancel);
  };

  const setConfirmCancelState = (next: boolean) => {
    setConfirmCancel(next);
    onNeedsFreezeChange?.(editing || next);
  };

  const sessionQuery = useQuery({
    queryKey: ["resident", "session"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/session")),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });
  const queueQuery = useQuery({
    queryKey: ["resident", "queue"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/queue")),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });

  const cancelMutation = useMutation({
    mutationFn: (bookingId: string) =>
      unwrap(api.DELETE("/api/v1/resident/bookings/{booking_id}", { params: { path: { booking_id: bookingId } } })),
    onSuccess: () => {
      setConfirmCancelState(false);
      void queryClient.invalidateQueries({ queryKey: ["resident"] });
    },
  });

  useReportInteractionBusy(cancelMutation.isPending);

  const sessionBooking = sessionQuery.data?.booking ?? null;
  const sessionProgress = sessionQuery.data?.progress ?? null;
  const activeHeroBookingId =
    sessionBooking && !["completed", "cancelled"].includes(sessionBooking.status) ? sessionBooking.booking_id : null;
  const activeHeroConnectorId = activeHeroBookingId
    ? (sessionProgress?.connector_id ?? sessionBooking?.connector_id ?? null)
    : null;

  useEffect(() => {
    if (!onActiveBookingChange || sessionQuery.isPending || sessionQuery.isError) return;
    onActiveBookingChange(
      activeHeroBookingId ? { bookingId: activeHeroBookingId, connectorId: activeHeroConnectorId } : null,
    );
  }, [onActiveBookingChange, sessionQuery.isPending, sessionQuery.isError, activeHeroBookingId, activeHeroConnectorId]);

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
  const progress = sessionQuery.data?.progress ?? null;
  const socEstimate = sessionQuery.data?.soc_estimate ?? null;
  const active = booking && !["completed", "cancelled"].includes(booking.status);
  const effectiveConnector = progress?.connector_id ?? booking?.connector_id ?? null;

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      {!liveReady && sessionQuery.data && (
        <div role="status" className="rounded-lg border border-amber-400/35 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-100">
          Chưa xác minh kết nối Live — dữ liệu kế hoạch có thể chưa cập nhật mới nhất.
        </div>
      )}

      {booking ? (
        <div className="flex flex-col gap-2.5 rounded-xl border border-white/15 bg-white/5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-white">Lịch #{booking.booking_id}</span>
            <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
              {STATUS_LABEL[booking.status]}
            </span>
          </div>

          {/* R5: Tiến độ sạc thực tế tách bạch SOC đăng ký / SOC ước tính hiện tại / SOC mục tiêu & điện lưới vs điện pin */}
          <div
            data-testid="resident-charging-progress"
            className="flex flex-col gap-1.5 rounded-lg border border-emerald-400/25 bg-black/25 p-2.5 text-[11px]"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-emerald-200">Tiến độ sạc thực tế</span>
              <span className="font-mono text-[10.5px] text-slate-300">
                SOC hiện tại ước tính:{" "}
                <b className="text-white" data-testid="resident-soc-estimate">
                  {socEstimate != null ? `${socEstimate.toFixed(1)}%` : "Chưa có dữ liệu"}
                </b>
              </span>
            </div>
            {socEstimate != null && (
              <div className="h-2 w-full overflow-hidden rounded-full bg-white/10" aria-hidden="true">
                <div
                  className="h-full rounded-full bg-emerald-400 transition-all"
                  style={{ width: `${Math.max(0, Math.min(100, socEstimate))}%` }}
                />
              </div>
            )}
            <div className="grid grid-cols-2 gap-1.5 text-[10.5px] text-slate-300">
              <span>SOC lúc đăng ký: <b className="text-white">{booking.request.soc_now}%</b></span>
              <span>SOC mục tiêu: <b className="text-white">{booking.request.soc_target}%</b></span>
              <span data-testid="resident-delivered-grid">
                Điện đã lấy từ lưới:{" "}
                <b className="text-white">
                  {progress != null ? formatKwh(progress.delivered_grid_kwh) : "Chưa có dữ liệu"}
                </b>
              </span>
              <span>
                Điện dự kiến vào pin: <b className="text-white">{formatKwh(booking.energy.battery_energy_kwh)}</b>
              </span>
              {progress?.plugged_in_at && (
                <span>Cắm sạc lúc: <b className="text-white">{formatTime(progress.plugged_in_at)}</b></span>
              )}
              <span>Dự kiến hoàn thành: <b className="text-white">{formatTime(booking.planned_end)}</b></span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-300">
            <span>Mẫu xe: <b className="text-white">{booking.vehicle_pin?.display_name ?? booking.request.vehicle_model}</b></span>
            <span>
              Đầu nối:{" "}
              <b className="text-white">
                {effectiveConnector ??
                  (queueQuery.data?.position != null ? `Hàng chờ #${queueQuery.data.position}` : "Đang xếp")}
              </b>
            </span>
            <span>Vùng: <b className="text-white">{booking.request.zone}</b></span>
            <span>Khung sạc: <b className="text-white">{formatTime(booking.planned_start)}–{formatTime(booking.planned_end)}</b></span>
            <span>Hạn lấy xe: <b className="text-white">{formatTime(booking.request.deadline)} {formatDate(booking.request.deadline)}</b></span>
            <span>Chi phí điện đầu vào ước tính (chưa VAT): <b className="text-white">{formatVnd(booking.estimated_cost_vnd)}</b></span>
          </div>

          {active && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                disabled={cancelMutation.isPending}
                onClick={() => setEditingState(true)}
                className="rounded-lg bg-sky-500/25 px-3 py-1.5 font-semibold text-sky-100 hover:bg-sky-500/40 disabled:opacity-45"
              >
                Đổi yêu cầu
              </button>
              {confirmCancel ? (
                <>
                  {!freezeReady && (
                    <span role="status" className="w-full text-[10.5px] text-amber-200">
                      {freezeError ?? "⏳ Đang tạm dừng đồng hồ trạm trước khi huỷ lịch…"}
                      {freezeError && onRetryFreeze && (
                        <button
                          type="button"
                          onClick={onRetryFreeze}
                          className="ml-2 rounded bg-white/15 px-1.5 py-0.5 font-semibold text-white"
                        >
                          Thử lại
                        </button>
                      )}
                    </span>
                  )}
                  <button
                    type="button"
                    disabled={cancelMutation.isPending || !freezeReady || !liveReady}
                    onClick={() => {
                      if (cancelMutation.isPending || !freezeReady || !liveReady || !canWrite()) return;
                      cancelMutation.mutate(booking.booking_id);
                    }}
                    className="rounded-lg bg-rose-500 px-3 py-1.5 font-bold text-white hover:bg-rose-400 disabled:opacity-45"
                  >
                    {cancelMutation.isPending ? "Đang huỷ…" : "Xác nhận huỷ lịch"}
                  </button>
                  <button
                    type="button"
                    disabled={cancelMutation.isPending}
                    onClick={() => {
                      if (!cancelMutation.isPending) setConfirmCancelState(false);
                    }}
                    className="rounded-lg bg-white/10 px-2.5 py-1.5 text-slate-200 disabled:opacity-45"
                  >
                    Giữ lại
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={cancelMutation.isPending}
                  onClick={() => setConfirmCancelState(true)}
                  className="rounded-lg bg-rose-500/20 px-3 py-1.5 font-semibold text-rose-200 hover:bg-rose-500/35 disabled:opacity-45"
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

      {queueQuery.isError ? (
        <ErrorPanel error={queueQuery.error} onRetry={() => void queueQuery.refetch()} />
      ) : (
        queueQuery.data?.position != null && (
          <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-[11px] text-amber-100">
            Vị trí hàng chờ: <b>{queueQuery.data.position}/{queueQuery.data.queue_length}</b> · Dự kiến bắt đầu:{" "}
            <b>{formatTime(queueQuery.data.estimated_start)}</b>
          </div>
        )
      )}

      {editing && booking && (
        <ChangeBookingDialog
          booking={booking}
          freezeReady={freezeReady}
          freezeError={freezeError}
          onRetryFreeze={onRetryFreeze}
          onClose={() => setEditingState(false)}
          onUpdated={() => void sessionQuery.refetch()}
        />
      )}
    </div>
  );
}
