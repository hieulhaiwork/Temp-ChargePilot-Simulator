"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatKw, formatTime } from "@/lib/format";
import { useReportInteractionBusy } from "@/lib/interactive/interactionBusy";

type Approval = components["schemas"]["Approval"];
type Command = components["schemas"]["Command"];
type SubTab = "pending" | "blocked" | "log";

const cmdText = (c: Command) =>
  `${c.type} ${c.connector_id}${c.power_kw != null ? ` = ${formatKw(c.power_kw)}` : ""}${c.booking_id ? ` ← ${c.booking_id}` : ""}`;

export function OperatorApprovalsView() {
  const api = useApiClient();
  const queryClient = useQueryClient();
  const [subTab, setSubTab] = useState<SubTab>("pending");
  const [noteById, setNoteById] = useState<Record<string, string>>({});
  const [lastOutcome, setLastOutcome] = useState<string | null>(null);

  const approvals = useQuery({
    queryKey: ["operator", "approvals"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/approvals")),
  });
  const blocked = useQuery({
    queryKey: ["operator", "blocked"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/commands/blocked")),
    enabled: subTab === "blocked",
  });
  const decisionLog = useQuery({
    queryKey: ["operator", "decision-log"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/decision-log")),
    enabled: subTab === "log",
  });

  const decide = useMutation({
    mutationFn: ({ id, decision, note }: { id: string; decision: "approve" | "reject"; note: string }) =>
      unwrap(
        api.PATCH("/api/v1/operator/approvals/{approval_id}", {
          params: { path: { approval_id: id } },
          body: { decision, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => {
      setLastOutcome(
        updated.status === "rejected"
          ? `Đã từ chối đề nghị ${updated.approval_id}.`
          : updated.executed
            ? `Đã duyệt và thực thi thành công đề nghị ${updated.approval_id}.`
            : `Đã duyệt ${updated.approval_id} nhưng Guard chặn ở lần kiểm tra thứ 2.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["operator"] });
    },
  });

  useReportInteractionBusy(decide.isPending);

  const pendingItems: Approval[] = (approvals.data ?? []).filter((a) => a.status === "pending");

  return (
    <div className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      <div className="grid grid-cols-3 gap-1 rounded-lg bg-black/30 p-1 text-[10.5px]">
        {(
          [
            ["pending", `Chờ duyệt (${pendingItems.length})`],
            ["blocked", "Guard chặn"],
            ["log", "Nhật ký"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={subTab === k}
            onClick={() => setSubTab(k)}
            className={`rounded py-1 font-semibold ${
              subTab === k ? "bg-sky-500 text-slate-950" : "text-slate-300 hover:bg-white/10"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {lastOutcome && (
        <div role="status" className="rounded-lg border border-emerald-400/35 bg-emerald-500/10 p-2.5 text-[11px] text-emerald-100">
          {lastOutcome}
        </div>
      )}

      {subTab === "pending" && (
        <section className="flex flex-col gap-2">
          {approvals.isPending ? (
            <p role="status" className="text-slate-400">Đang tải danh sách phê duyệt…</p>
          ) : approvals.isError ? (
            <ErrorPanel error={approvals.error} onRetry={() => void approvals.refetch()} />
          ) : pendingItems.length === 0 ? (
            <p className="rounded-xl border border-white/10 bg-white/5 p-3 text-[11px] text-slate-300">
              Không có đề xuất HITL nào đang chờ Ban quản lý duyệt.
            </p>
          ) : (
            pendingItems.map((item) => {
              const id = item.approval_id ?? "";
              const isResidentOnly = item.kind === "resident_consent";
              const note = noteById[id] ?? "";
              return (
                <div key={id} className="flex flex-col gap-2 rounded-xl border border-white/15 bg-white/5 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-white">{cmdText(item.command)}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        item.verdict.passed ? "bg-emerald-500/20 text-emerald-200" : "bg-rose-500/20 text-rose-200"
                      }`}
                    >
                      {item.verdict.passed ? "Guard: Đạt" : "Guard: Chặn"}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-300">{item.impact_summary}</p>
                  <div className="text-[10.5px] text-slate-400">
                    Loại: <b className="text-slate-200">{isResidentOnly ? "Cư dân đồng ý" : "Ban quản lý duyệt"}</b> · Lịch v
                    {item.command.based_on_schedule_version} · Hạn {item.expires_at ? formatTime(item.expires_at) : "—"}
                  </div>
                  {isResidentOnly ? (
                    <p className="text-[10.5px] text-amber-200">Chỉ cư dân được trả lời đề nghị này (Vận hành chỉ theo dõi).</p>
                  ) : (
                    <>
                      <input
                        type="text"
                        maxLength={500}
                        aria-label={`Ghi chú duyệt ${id}`}
                        value={note}
                        onChange={(e) => setNoteById((prev) => ({ ...prev, [id]: e.target.value }))}
                        placeholder="Ghi chú quyết định (không bắt buộc)…"
                        className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-1.5 text-[11px] text-white"
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={decide.isPending}
                          onClick={() => decide.mutate({ id, decision: "approve", note })}
                          className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
                        >
                          Duyệt
                        </button>
                        <button
                          type="button"
                          disabled={decide.isPending}
                          onClick={() => decide.mutate({ id, decision: "reject", note })}
                          className="rounded-lg bg-rose-500/25 px-3 py-1.5 font-semibold text-rose-100 disabled:opacity-45"
                        >
                          Từ chối
                        </button>
                      </div>
                    </>
                  )}
                </div>
              );
            })
          )}
          {decide.isError && <ErrorPanel error={decide.error} />}
        </section>
      )}

      {subTab === "blocked" && (
        <section className="flex flex-col gap-2">
          {blocked.isPending ? (
            <p role="status" className="text-slate-400">Đang tải lệnh bị Guard chặn…</p>
          ) : blocked.isError ? (
            <ErrorPanel error={blocked.error} onRetry={() => void blocked.refetch()} />
          ) : (blocked.data?.items?.length ?? 0) === 0 ? (
            <p className="rounded-xl border border-white/10 bg-white/5 p-3 text-[11px] text-slate-300">
              Chưa có lệnh nào bị Safety Guard chặn.
            </p>
          ) : (
            blocked.data!.items.slice(0, 15).map((entry) => (
              <div key={entry.entry_id ?? entry.timestamp} className="rounded-lg border border-rose-400/30 bg-rose-950/35 p-2.5 text-[11px]">
                <div className="font-mono font-bold text-rose-200">{cmdText(entry.command)}</div>
                <div className="mt-1 text-slate-300">
                  {formatTime(entry.timestamp)} · {entry.verdict?.violations?.map((v) => `${v.rule}: ${v.detail}`).join("; ") ?? "Guard chặn"}
                </div>
              </div>
            ))
          )}
        </section>
      )}

      {subTab === "log" && (
        <section className="flex flex-col gap-2">
          {decisionLog.isPending ? (
            <p role="status" className="text-slate-400">Đang tải nhật ký quyết định…</p>
          ) : decisionLog.isError ? (
            <ErrorPanel error={decisionLog.error} onRetry={() => void decisionLog.refetch()} />
          ) : (decisionLog.data?.items?.length ?? 0) === 0 ? (
            <p className="rounded-xl border border-white/10 bg-white/5 p-3 text-[11px] text-slate-300">
              Chưa có mục nhật ký quyết định nào.
            </p>
          ) : (
            decisionLog.data!.items.slice(0, 15).map((entry) => (
              <div key={entry.entry_id ?? entry.timestamp} className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-white">{cmdText(entry.command)}</span>
                  <span className="text-[10px] text-slate-400">{formatTime(entry.timestamp)}</span>
                </div>
                <div className="mt-1 text-slate-300">
                  Guard: <b>{entry.verdict?.passed ? "Đạt" : "Chặn"}</b> · Thực thi: <b>{entry.executed ? "Có" : "Không"}</b>
                </div>
              </div>
            ))
          )}
        </section>
      )}
    </div>
  );
}
