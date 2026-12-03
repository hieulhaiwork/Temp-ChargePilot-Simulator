"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { NegotiationCard } from "@/components/resident/NegotiationCard";
import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatDate, formatKw, formatTime } from "@/lib/format";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";

type Approval = components["schemas"]["Approval"];

function ResidentApprovalItem({ approval }: { approval: Approval }) {
  const api = useApiClient();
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
    onSuccess: () => {
      setNote("");
      void queryClient.invalidateQueries({ queryKey: ["resident"] });
    },
  });
  useReportInteractionBusy(decide.isPending);

  const pending = approval.status === "pending";
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-[11.5px] text-amber-50">
      <div className="flex items-center justify-between gap-2">
        <span className="font-bold">Đề nghị điều chỉnh · {approval.command.connector_id}</span>
        <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px]">
          {approval.verdict.passed ? "Guard: Đạt" : "Guard: Chặn"}
        </span>
      </div>
      <p className="text-slate-200">{approval.impact_summary}</p>
      {approval.command.power_kw != null && (
        <div className="text-[11px] text-slate-300">
          Công suất đề nghị: <b>{formatKw(approval.command.power_kw)}</b> · Hạn trả lời:{" "}
          <b>{approval.expires_at ? formatTime(approval.expires_at) : "Không giới hạn"}</b>
        </div>
      )}
      {pending ? (
        <>
          <input
            type="text"
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Ghi chú (không bắt buộc)…"
            className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-1.5 text-[11px] text-white"
          />
          <div className="flex gap-2">
            <button
              type="button"
              disabled={decide.isPending}
              onClick={() => decide.mutate("approve")}
              className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
            >
              Đồng ý
            </button>
            <button
              type="button"
              disabled={decide.isPending}
              onClick={() => decide.mutate("reject")}
              className="rounded-lg bg-white/10 px-3 py-1.5 font-semibold text-white disabled:opacity-45"
            >
              Từ chối
            </button>
          </div>
          {decide.isError && <ErrorPanel error={decide.error} />}
        </>
      ) : (
        <div className="text-[11px] text-slate-300">Trạng thái: <b>{approval.status}</b></div>
      )}
    </div>
  );
}

export function ResidentNotificationsView() {
  const api = useApiClient();
  const queryClient = useQueryClient();

  const negotiations = useQuery({
    queryKey: ["resident", "negotiations", "all"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/negotiations", { params: { query: {} } })),
  });
  const approvals = useQuery({
    queryKey: ["resident", "approvals", "pending"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/approvals", { params: { query: { status: "pending" } } })),
  });
  const notifications = useQuery({
    queryKey: ["resident", "notifications"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/notifications")),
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
      {/* AI-1 Negotiation proposals */}
      <section className="flex flex-col gap-2">
        <div className="font-bold text-emerald-300">Đề xuất thương lượng lịch sạc (AI-1)</div>
        {negotiations.isError ? (
          <ErrorPanel error={negotiations.error} onRetry={() => void negotiations.refetch()} />
        ) : (negotiations.data?.length ?? 0) === 0 ? (
          <p className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px] text-slate-400">
            Chưa có đề xuất thương lượng nào.
          </p>
        ) : (
          <div className="flex flex-col gap-2 rounded-xl bg-white/95 p-2 text-slate-900">
            {negotiations.data!.map((proposal) => (
              <NegotiationCard key={proposal.proposal_id} proposal={proposal} compact />
            ))}
          </div>
        )}
      </section>

      {/* Pending resident approvals */}
      {(approvals.data?.length ?? 0) > 0 && (
        <section className="flex flex-col gap-2">
          <div className="font-bold text-amber-300">Đề nghị điều chỉnh cần xác nhận</div>
          {approvals.data!.map((approval) => (
            <ResidentApprovalItem key={approval.approval_id} approval={approval} />
          ))}
        </section>
      )}

      {/* Inbox notifications */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-slate-200">Hộp thư thông báo</span>
          {(notifications.data?.some((n) => !n.read) ?? false) && (
            <button
              type="button"
              disabled={readAll.isPending}
              onClick={() => readAll.mutate()}
              className="rounded bg-white/10 px-2 py-0.5 text-[10.5px] text-slate-200 hover:bg-white/20"
            >
              Đánh dấu đã đọc hết
            </button>
          )}
        </div>
        {notifications.isError ? (
          <ErrorPanel error={notifications.error} onRetry={() => void notifications.refetch()} />
        ) : (notifications.data?.length ?? 0) === 0 ? (
          <p className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px] text-slate-400">
            Hộp thư trống.
          </p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {notifications.data!.map((item) => (
              <li
                key={item.notification_id}
                className={`rounded-lg border p-2.5 text-[11px] ${
                  item.read ? "border-white/10 bg-white/[0.03] text-slate-300" : "border-sky-400/35 bg-sky-500/10 text-white"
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
                    onClick={() => markRead.mutate(item.notification_id)}
                    className="mt-1 text-[10.5px] font-semibold text-sky-300 hover:underline"
                  >
                    Đánh dấu đã đọc
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
