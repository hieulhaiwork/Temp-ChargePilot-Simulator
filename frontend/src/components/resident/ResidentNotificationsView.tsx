"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { NegotiationCard } from "@/components/resident/NegotiationCard";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useCanWrite } from "@/lib/auth/sessionScope";
import { formatDate, formatKw, formatTime } from "@/lib/format";
import { useTrackInteraction } from "@/lib/interactive/interactionBusy";

type Approval = components["schemas"]["Approval"];

const LIVE_POLL_MS = 4_000;

interface ResidentHitlOutcome {
  tone: "good" | "warn" | "info";
  text: string;
}

function formatResidentApprovalOutcome(updated: Approval): ResidentHitlOutcome {
  if (updated.status === "rejected") {
    return {
      tone: "info",
      text: "Đã từ chối đề nghị điều chỉnh — giữ nguyên kế hoạch sạc hiện tại.",
    };
  }
  if (updated.status === "expired") {
    return {
      tone: "warn",
      text: "Đề nghị điều chỉnh đã hết hạn trước khi xử lý — không có thay đổi nào được áp dụng.",
    };
  }
  if (updated.executed === true) {
    return {
      tone: "good",
      text: "Đã đồng ý và thực thi thành công đề nghị điều chỉnh.",
    };
  }
  if (updated.executed === false) {
    return {
      tone: "warn",
      text: "Đã đồng ý nhưng Safety Guard chặn ở bước kiểm tra an toàn lần 2 — lệnh không được áp dụng.",
    };
  }
  return {
    tone: "info",
    text: "Đã ghi nhận đồng ý, đang chờ trạm xác nhận thực thi.",
  };
}

function ResidentApprovalItem({
  approval,
  liveReady,
  requiresActivation,
  activeResponse,
  freezeReady,
  freezeError,
  onRetryFreeze,
  onStartResponse,
  onCancelResponse,
  onOutcome,
}: {
  approval: Approval;
  liveReady: boolean;
  requiresActivation: boolean;
  activeResponse: boolean;
  freezeReady: boolean;
  freezeError: string | null;
  onRetryFreeze?: () => void;
  onStartResponse: () => void;
  onCancelResponse: () => void;
  onOutcome: (outcome: ResidentHitlOutcome) => void;
}) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: (decision: "approve" | "reject") =>
      unwrap(
        api.PATCH("/api/v1/resident/approvals/{approval_id}", {
          params: { path: { approval_id: approval.approval_id ?? "" } },
          body: { decision, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => {
      setNote("");
      onOutcome(formatResidentApprovalOutcome(updated));
      onCancelResponse();
      void queryClient.invalidateQueries({ queryKey: ["resident"] });
    },
  });
  const trackDecision = useTrackInteraction();

  const pending = approval.status === "pending";
  const showControls = !requiresActivation || activeResponse;
  const canDecide = liveReady && (!requiresActivation || freezeReady) && !decide.isPending;

  return (
    <div className="flex flex-col gap-2 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-[11.5px] text-amber-50">
      <div className="flex items-center justify-between gap-2">
        <span className="font-bold">Đề nghị điều chỉnh · {approval.command.connector_id}</span>
        <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px]">
          {approval.verdict.passed ? "Guard: Đạt" : "Guard: Chặn"}
        </span>
      </div>
      <p className="text-slate-200">{approval.impact_summary}</p>
      <div className="flex flex-col gap-0.5 text-[11px] text-slate-300">
        {approval.current_power_kw != null && approval.command.power_kw != null ? (
          <span>
            Công suất: <b>{formatKw(approval.current_power_kw)}</b> → <b>{formatKw(approval.command.power_kw)}</b>
          </span>
        ) : approval.command.power_kw != null ? (
          <span>Công suất đề nghị: <b>{formatKw(approval.command.power_kw)}</b></span>
        ) : null}
        {(approval.effective_from || approval.effective_until) && (
          <span>
            Khung hiệu lực:{" "}
            <b>
              {approval.effective_from ? formatTime(approval.effective_from) : "—"}–
              {approval.effective_until ? formatTime(approval.effective_until) : "—"}
            </b>
          </span>
        )}
        {approval.command.reason && (
          <span>Lý do: <b className="text-slate-200">{approval.command.reason}</b></span>
        )}
        <span>
          Hạn trả lời: <b>{approval.expires_at ? formatTime(approval.expires_at) : "Không giới hạn"}</b>
        </span>
      </div>

      {pending ? (
        showControls ? (
          <>
            {requiresActivation && !freezeReady && (
              <div role={freezeError ? "alert" : "status"} className="rounded bg-black/25 px-2 py-1 text-[10.5px] text-amber-200">
                {freezeError ?? "⏳ Đang tạm dừng đồng hồ trạm trước khi gửi quyết định…"}
                {freezeError && onRetryFreeze && (
                  <button
                    type="button"
                    onClick={onRetryFreeze}
                    className="ml-2 rounded bg-white/15 px-1.5 py-0.5 font-semibold text-white"
                  >
                    Thử lại
                  </button>
                )}
              </div>
            )}
            <input
              type="text"
              maxLength={500}
              disabled={decide.isPending}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Ghi chú (không bắt buộc)…"
              className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-1.5 text-[11px] text-white disabled:opacity-50"
            />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!canDecide}
                onClick={() => {
                  if (!canDecide || !canWrite()) return;
                  trackDecision(() => decide.mutateAsync("approve"));
                }}
                className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
              >
                Đồng ý
              </button>
              <button
                type="button"
                disabled={!canDecide}
                onClick={() => {
                  if (!canDecide || !canWrite()) return;
                  trackDecision(() => decide.mutateAsync("reject"));
                }}
                className="rounded-lg bg-white/10 px-3 py-1.5 font-semibold text-white disabled:opacity-45"
              >
                Từ chối
              </button>
              {requiresActivation && (
                <button
                  type="button"
                  disabled={decide.isPending}
                  onClick={() => {
                    if (!decide.isPending) onCancelResponse();
                  }}
                  className="rounded-lg bg-white/5 px-2.5 py-1.5 text-[10.5px] text-slate-300 hover:bg-white/15 disabled:opacity-45"
                >
                  Đóng phản hồi
                </button>
              )}
            </div>
            {decide.isError && <ErrorPanel error={decide.error} />}
          </>
        ) : (
          <button
            type="button"
            disabled={!liveReady}
            onClick={onStartResponse}
            className="self-start rounded-lg bg-amber-400 px-3 py-1.5 font-bold text-slate-950 hover:bg-amber-300"
          >
            Phản hồi đề nghị
          </button>
        )
      ) : (
        <div className="text-[11px] text-slate-300">
          Trạng thái: <b>{approval.status}</b>
        </div>
      )}
    </div>
  );
}

export interface ResidentNotificationsViewProps {
  liveReady?: boolean;
  freezeReady?: boolean;
  freezeError?: string | null;
  onRetryFreeze?: () => void;
  onNeedsFreezeChange?: (needed: boolean) => void;
  interactionBusy?: boolean;
}

export function ResidentNotificationsView({
  liveReady = false,
  freezeReady = true,
  freezeError = null,
  onRetryFreeze,
  onNeedsFreezeChange,
  interactionBusy = false,
}: ResidentNotificationsViewProps) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const [activeResponseId, setActiveResponseId] = useState<string | null>(null);
  const [lastOutcome, setLastOutcome] = useState<ResidentHitlOutcome | null>(null);

  const requiresActivation = onNeedsFreezeChange !== undefined;
  const responding = activeResponseId !== null;
  const pollInterval = liveReady && !responding && !interactionBusy ? LIVE_POLL_MS : false;

  useEffect(() => {
    return () => {
      onNeedsFreezeChange?.(false);
    };
  }, [onNeedsFreezeChange]);

  const setActiveResponse = (id: string | null) => {
    if (id !== null && (interactionBusy || !liveReady || !canWrite(false))) return;
    setActiveResponseId(id);
    onNeedsFreezeChange?.(id !== null);
  };

  const negotiations = useQuery({
    queryKey: ["resident", "negotiations", "all"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/negotiations", { params: { query: {} } })),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });
  const approvals = useQuery({
    queryKey: ["resident", "approvals", "pending"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/approvals", { params: { query: { status: "pending" } } })),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });
  const notifications = useQuery({
    queryKey: ["resident", "notifications"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/notifications")),
    refetchInterval: pollInterval,
    refetchIntervalInBackground: false,
  });

  const markRead = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.PATCH("/api/v1/resident/notifications/{notification_id}", {
          params: { path: { notification_id: id } },
          body: { read: true },
        }),
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["resident", "notifications"] }),
  });

  const readAll = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/v1/resident/notifications", { body: { read: true } })),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["resident", "notifications"] }),
  });

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      {!liveReady && (notifications.data || approvals.data || negotiations.data) && (
        <div role="status" className="rounded-lg border border-amber-400/35 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-100">
          Chưa xác minh kết nối Live — thông báo có thể chưa cập nhật mới nhất.
        </div>
      )}

      {lastOutcome && (
        <div
          role="status"
          data-testid="resident-hitl-outcome"
          className={`flex items-start justify-between gap-2 rounded-lg border p-2.5 text-[11px] ${
            lastOutcome.tone === "good"
              ? "border-emerald-400/40 bg-emerald-500/15 text-emerald-100"
              : lastOutcome.tone === "warn"
                ? "border-amber-400/45 bg-amber-500/15 text-amber-100"
                : "border-sky-400/35 bg-sky-500/10 text-sky-100"
          }`}
        >
          <span>{lastOutcome.text}</span>
          <button
            type="button"
            aria-label="Đóng thông báo kết quả"
            onClick={() => setLastOutcome(null)}
            className="shrink-0 rounded bg-white/10 px-1.5 py-0.5 text-[10px] hover:bg-white/20"
          >
            ✕
          </button>
        </div>
      )}

      {/* AI-1 Negotiation proposals */}
      <section className="flex flex-col gap-2">
        <div className="font-bold text-emerald-300">Đề xuất thương lượng lịch sạc (AI-1)</div>
        {negotiations.isPending ? (
          <p role="status" className="text-[11px] text-slate-400">Đang tải đề xuất thương lượng…</p>
        ) : negotiations.isError ? (
          <ErrorPanel error={negotiations.error} onRetry={() => void negotiations.refetch()} />
        ) : (negotiations.data?.length ?? 0) === 0 ? (
          <p className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px] text-slate-400">
            Chưa có đề xuất thương lượng nào.
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {negotiations.data!.map((proposal) => {
              const negKey = `neg:${proposal.proposal_id}`;
              const isActionable = proposal.status === "proposed";
              const isOpen = !requiresActivation || !isActionable || activeResponseId === negKey;
              if (!isOpen) {
                return (
                  <div
                    key={proposal.proposal_id}
                    className="flex flex-col gap-2 rounded-xl border border-emerald-400/35 bg-emerald-500/10 p-3 text-[11px]"
                  >
                    <div className="font-semibold text-white">{proposal.explanation}</div>
                    <button
                      type="button"
                      disabled={!liveReady || interactionBusy}
                      onClick={() => setActiveResponse(negKey)}
                      className="self-start rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-emerald-400"
                    >
                      Phản hồi thương lượng
                    </button>
                  </div>
                );
              }
              return (
                <div key={proposal.proposal_id} className="flex flex-col gap-2 rounded-xl bg-white/95 p-2 text-slate-900">
                  {requiresActivation && isActionable && !freezeReady ? (
                    <div role={freezeError ? "alert" : "status"} className="rounded-lg bg-amber-100 p-2 text-[11px] text-amber-950">
                      {freezeError ?? "⏳ Đang tạm dừng đồng hồ trạm trước khi phản hồi thương lượng…"}
                      {freezeError && onRetryFreeze && (
                        <button type="button" onClick={onRetryFreeze} className="ml-2 underline">
                          Thử lại
                        </button>
                      )}
                    </div>
                  ) : (
                    <NegotiationCard
                      proposal={proposal}
                      compact
                      writeEnabled={liveReady && !interactionBusy}
                      onUpdated={(updated) => {
                        if (activeResponseId === negKey && updated.status !== "proposed") setActiveResponse(null);
                      }}
                    />
                  )}
                  {requiresActivation && activeResponseId === negKey && (
                    <button
                      type="button"
                      onClick={() => setActiveResponse(null)}
                      className="self-end rounded bg-slate-200 px-2 py-1 text-[10.5px] font-semibold text-slate-700 hover:bg-slate-300"
                    >
                      Đóng phản hồi
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Pending resident approvals */}
      {approvals.isError ? (
        <ErrorPanel error={approvals.error} onRetry={() => void approvals.refetch()} />
      ) : (
        (approvals.data?.length ?? 0) > 0 && (
          <section className="flex flex-col gap-2">
            <div className="font-bold text-amber-300">Đề nghị điều chỉnh cần xác nhận</div>
            {approvals.data!.map((approval) => {
              const key = `ap:${approval.approval_id ?? ""}`;
              return (
                <ResidentApprovalItem
                  key={approval.approval_id}
                  approval={approval}
                  liveReady={liveReady}
                  requiresActivation={requiresActivation}
                  activeResponse={activeResponseId === key}
                  freezeReady={freezeReady}
                  freezeError={freezeError}
                  onRetryFreeze={onRetryFreeze}
                  onStartResponse={() => setActiveResponse(key)}
                  onCancelResponse={() => setActiveResponse(null)}
                  onOutcome={setLastOutcome}
                />
              );
            })}
          </section>
        )
      )}

      {/* Inbox notifications */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-slate-200">Hộp thư thông báo</span>
          {(notifications.data?.some((n) => !n.read) ?? false) && (
            <button
              type="button"
              disabled={!liveReady || readAll.isPending}
              onClick={() => {
                if (liveReady && canWrite(false) && !readAll.isPending) readAll.mutate();
              }}
              className="rounded bg-white/10 px-2 py-0.5 text-[10.5px] text-slate-200 hover:bg-white/20 disabled:opacity-45"
            >
              Đánh dấu đã đọc hết
            </button>
          )}
        </div>
        {markRead.isError && <ErrorPanel error={markRead.error} />}
        {readAll.isError && <ErrorPanel error={readAll.error} />}
        {notifications.isPending ? (
          <p role="status" className="text-[11px] text-slate-400">Đang tải hộp thư thông báo…</p>
        ) : notifications.isError ? (
          <ErrorPanel error={notifications.error} onRetry={() => void notifications.refetch()} />
        ) : (notifications.data?.length ?? 0) === 0 ? (
          <p className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px] text-slate-400">
            Hộp thư trống.
          </p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {notifications.data!.map((item) => {
              const isAlert = item.kind === "emergency_curtailment";
              return (
                <li
                  key={item.notification_id}
                  className={`rounded-lg border p-2.5 text-[11px] ${
                    item.read
                      ? "border-white/10 bg-white/[0.03] text-slate-300"
                      : isAlert
                        ? "border-rose-400/40 bg-rose-500/15 text-rose-50"
                        : "border-emerald-400/35 bg-emerald-500/10 text-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <b>{item.title}</b>
                    <span className="text-[10px] text-slate-400">
                      {formatTime(item.created_at)} {formatDate(item.created_at)}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-300">{item.body}</p>
                  {!item.read && (
                    <button
                      type="button"
                      disabled={!liveReady || markRead.isPending}
                      onClick={() => {
                        if (liveReady && canWrite(false) && !markRead.isPending) markRead.mutate(item.notification_id);
                      }}
                      className={`mt-1 text-[10.5px] font-semibold hover:underline disabled:opacity-45 ${
                        isAlert ? "text-rose-200" : "text-emerald-300"
                      }`}
                    >
                      Đánh dấu đã đọc
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
