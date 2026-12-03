"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useCanWrite } from "@/lib/auth/sessionScope";
import { formatKw, formatTime } from "@/lib/format";
import { useTrackInteraction } from "@/lib/interactive/interactionBusy";

type Approval = components["schemas"]["Approval"];
type Command = components["schemas"]["Command"];
type DecisionLogEntry = components["schemas"]["DecisionLogEntry"];
type DecisionLogPage = components["schemas"]["DecisionLogPage"];

export type OperatorApprovalsSubTab = "pending" | "blocked" | "log";

const LIVE_POLL_MS = 4_000;

const cmdText = (c: Command) =>
  `${c.type} ${c.connector_id}${c.power_kw != null ? ` = ${formatKw(c.power_kw)}` : ""}${c.booking_id ? ` ← ${c.booking_id}` : ""}`;

function entryKey(entry: DecisionLogEntry): string {
  return entry.entry_id ?? (entry.seq != null ? `seq-${entry.seq}` : `${entry.timestamp}-${entry.command.command_id}`);
}

function mergeEntries(firstItems: DecisionLogEntry[], extraItems: DecisionLogEntry[]): DecisionLogEntry[] {
  const seen = new Set<string>();
  const merged: DecisionLogEntry[] = [];
  for (const item of [...firstItems, ...extraItems]) {
    const key = entryKey(item);
    if (seen.has(key)) continue;
    seen.add(key);
    merged.push(item);
  }
  return merged;
}

interface ExtraPageState {
  anchorCursor: number | null;
  items: DecisionLogEntry[];
  nextCursor: number | null;
  hasMore: boolean;
}

function formatOperatorOutcome(updated: Approval): { tone: "good" | "warn" | "info"; text: string } {
  const id = updated.approval_id ?? "";
  if (updated.status === "rejected") {
    return { tone: "info", text: `Đã từ chối đề nghị ${id}.` };
  }
  if (updated.status === "expired") {
    return { tone: "warn", text: `Đề nghị ${id} đã hết hạn trước khi xử lý — không thực thi.` };
  }
  if (updated.executed === true) {
    return { tone: "good", text: `Đã duyệt và thực thi thành công đề nghị ${id}.` };
  }
  if (updated.executed === false) {
    return { tone: "warn", text: `Đã duyệt ${id} nhưng Safety Guard chặn ở lần kiểm tra thứ 2 — lệnh không được thực thi.` };
  }
  return { tone: "info", text: `Đã ghi nhận duyệt ${id}, đang chờ trạm xác nhận thực thi.` };
}

export interface OperatorApprovalsViewProps {
  liveReady?: boolean;
  subTab?: OperatorApprovalsSubTab;
  onSubTabChange?: (next: OperatorApprovalsSubTab) => void;
  freezeReady?: boolean;
  freezeError?: boolean;
  freezeMessage?: string | null;
  onRetryFreeze?: () => void;
  onNeedsFreezeChange?: (needed: boolean) => void;
}

export function OperatorApprovalsView({
  liveReady = false,
  subTab: controlledSubTab,
  onSubTabChange,
  freezeReady = true,
  freezeError = false,
  freezeMessage = null,
  onRetryFreeze,
  onNeedsFreezeChange,
}: OperatorApprovalsViewProps) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const [internalSubTab, setInternalSubTab] = useState<OperatorApprovalsSubTab>("pending");
  const subTab = controlledSubTab ?? internalSubTab;

  const [noteById, setNoteById] = useState<Record<string, string>>({});
  const [activeDecisionId, setActiveDecisionId] = useState<string | null>(null);
  const [lastOutcome, setLastOutcome] = useState<{ tone: "good" | "warn" | "info"; text: string } | null>(null);
  const requiresActivation = onNeedsFreezeChange !== undefined;
  const setActiveDecision = (id: string | null) => {
    setActiveDecisionId(id);
    onNeedsFreezeChange?.(id !== null);
  };

  // R6: Cursor-based pagination state anchored to latest first-page next_cursor.
  // Khi trang đầu làm mới và next_cursor dịch chuyển, anchorCursor không còn khớp -> tự dùng cursor mới nhất để không bỏ sót lệnh.
  const [blockedExtra, setBlockedExtra] = useState<ExtraPageState | null>(null);
  const [logExtra, setLogExtra] = useState<ExtraPageState | null>(null);

  const approvals = useQuery({
    queryKey: ["operator", "approvals"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/approvals")),
    refetchInterval: liveReady && activeDecisionId === null ? LIVE_POLL_MS : false,
    refetchIntervalInBackground: false,
  });
  const blocked = useQuery({
    queryKey: ["operator", "blocked"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/commands/blocked")),
    enabled: subTab === "blocked",
    refetchInterval: liveReady && subTab === "blocked" ? LIVE_POLL_MS : false,
    refetchIntervalInBackground: false,
  });
  const decisionLog = useQuery({
    queryKey: ["operator", "decision-log"],
    queryFn: () => unwrap(api.GET("/api/v1/operator/decision-log")),
    enabled: subTab === "log",
    refetchInterval: liveReady && subTab === "log" ? LIVE_POLL_MS : false,
    refetchIntervalInBackground: false,
  });

  const loadMoreBlocked = useMutation({
    mutationFn: ({ before }: { before: number; anchorCursor: number | null }) =>
      unwrap(api.GET("/api/v1/operator/commands/blocked", { params: { query: { before } } })),
    onSuccess: (page: DecisionLogPage, vars) => {
      setBlockedExtra((prev) => {
        const sameAnchor = prev !== null && prev.anchorCursor === vars.anchorCursor;
        return {
          anchorCursor: vars.anchorCursor,
          items: mergeEntries(sameAnchor ? prev.items : [], page.items ?? []),
          nextCursor: page.next_cursor ?? null,
          hasMore: page.has_more,
        };
      });
    },
  });

  const loadMoreLog = useMutation({
    mutationFn: ({ before }: { before: number; anchorCursor: number | null }) =>
      unwrap(api.GET("/api/v1/operator/decision-log", { params: { query: { before } } })),
    onSuccess: (page: DecisionLogPage, vars) => {
      setLogExtra((prev) => {
        const sameAnchor = prev !== null && prev.anchorCursor === vars.anchorCursor;
        return {
          anchorCursor: vars.anchorCursor,
          items: mergeEntries(sameAnchor ? prev.items : [], page.items ?? []),
          nextCursor: page.next_cursor ?? null,
          hasMore: page.has_more,
        };
      });
    },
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
      setLastOutcome(formatOperatorOutcome(updated));
      void queryClient.invalidateQueries({ queryKey: ["operator"] });
    },
    onSettled: () => {
      if (requiresActivation) setActiveDecision(null);
    },
  });

  const trackDecision = useTrackInteraction();

  const selectSubTab = (next: OperatorApprovalsSubTab) => {
    if (decide.isPending || next === subTab) return;
    if (activeDecisionId !== null) setActiveDecision(null);
    if (onSubTabChange) onSubTabChange(next);
    else setInternalSubTab(next);
  };

  const pendingItems: Approval[] = (approvals.data ?? []).filter((a) => a.status === "pending");

  // Compute merged paginated lists anchored on current first page cursor.
  const blockedFirstCursor = blocked.data?.next_cursor ?? null;
  const blockedMatchesAnchor = blockedExtra !== null && blockedExtra.anchorCursor === blockedFirstCursor;
  const blockedItems = mergeEntries(blocked.data?.items ?? [], blockedMatchesAnchor ? blockedExtra.items : []);
  const blockedNextCursor = blockedMatchesAnchor ? blockedExtra.nextCursor : blockedFirstCursor;
  const blockedHasMore = (blockedMatchesAnchor ? blockedExtra.hasMore : (blocked.data?.has_more ?? false)) && blockedNextCursor != null;

  const logFirstCursor = decisionLog.data?.next_cursor ?? null;
  const logMatchesAnchor = logExtra !== null && logExtra.anchorCursor === logFirstCursor;
  const logItems = mergeEntries(decisionLog.data?.items ?? [], logMatchesAnchor ? logExtra.items : []);
  const logNextCursor = logMatchesAnchor ? logExtra.nextCursor : logFirstCursor;
  const logHasMore = (logMatchesAnchor ? logExtra.hasMore : (decisionLog.data?.has_more ?? false)) && logNextCursor != null;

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
            disabled={decide.isPending}
            aria-pressed={subTab === k}
            onClick={() => selectSubTab(k)}
            className={`rounded py-1 font-semibold disabled:opacity-45 ${
              subTab === k ? "bg-sky-500 text-slate-950" : "text-slate-300 hover:bg-white/10"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {lastOutcome && (
        <div
          role="status"
          className={`rounded-lg border p-2.5 text-[11px] ${
            lastOutcome.tone === "good"
              ? "border-emerald-400/35 bg-emerald-500/10 text-emerald-100"
              : lastOutcome.tone === "warn"
                ? "border-amber-400/40 bg-amber-500/15 text-amber-100"
                : "border-sky-400/35 bg-sky-500/10 text-sky-100"
          }`}
        >
          {lastOutcome.text}
        </div>
      )}

      {subTab === "pending" && (
        <section className="flex flex-col gap-2">
          {activeDecisionId !== null && !freezeReady && (
            <div
              role={freezeError ? "alert" : "status"}
              className="flex items-center justify-between gap-2 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-[11px] text-amber-100"
            >
              <span>{freezeMessage ?? "Đang xác nhận đóng băng đồng hồ mô phỏng trước khi duyệt HITL…"}</span>
              {freezeError && onRetryFreeze && !decide.isPending && (
                <button
                  type="button"
                  onClick={onRetryFreeze}
                  className="shrink-0 rounded bg-white/15 px-2 py-0.5 text-[10.5px] font-bold hover:bg-white/25"
                >
                  Thử lại
                </button>
              )}
            </div>
          )}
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
              const active = activeDecisionId === id;
              const canDecide = freezeReady && !decide.isPending && (!requiresActivation || (liveReady && active));
              const submitDecision = (decision: "approve" | "reject") => {
                if (!canDecide || !canWrite()) return;
                trackDecision(() => decide.mutateAsync({ id, decision, note }));
              };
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
                  ) : requiresActivation && !active ? (
                    <button
                      type="button"
                      disabled={!liveReady || activeDecisionId !== null || decide.isPending}
                      onClick={() => {
                        if (liveReady && activeDecisionId === null && !decide.isPending && canWrite(false)) setActiveDecision(id);
                      }}
                      className="self-start rounded-lg bg-sky-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
                    >
                      Mở quyết định
                    </button>
                  ) : (
                    <>
                      <input
                        type="text"
                        maxLength={500}
                        disabled={decide.isPending}
                        aria-label={`Ghi chú duyệt ${id}`}
                        value={note}
                        onChange={(e) => setNoteById((prev) => ({ ...prev, [id]: e.target.value }))}
                        placeholder="Ghi chú quyết định (không bắt buộc)…"
                        className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-1.5 text-[11px] text-white disabled:opacity-50"
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={!canDecide}
                          onClick={() => submitDecision("approve")}
                          className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
                        >
                          Duyệt
                        </button>
                        <button
                          type="button"
                          disabled={!canDecide}
                          onClick={() => submitDecision("reject")}
                          className="rounded-lg bg-rose-500/25 px-3 py-1.5 font-semibold text-rose-100 disabled:opacity-45"
                        >
                          Từ chối
                        </button>
                        {requiresActivation && (
                          <button
                            type="button"
                            disabled={decide.isPending}
                            onClick={() => {
                              if (!decide.isPending) setActiveDecision(null);
                            }}
                            className="rounded-lg bg-white/10 px-3 py-1.5 font-semibold disabled:opacity-45"
                          >
                            Đóng quyết định
                          </button>
                        )}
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
          ) : blockedItems.length === 0 ? (
            <p className="rounded-xl border border-white/10 bg-white/5 p-3 text-[11px] text-slate-300">
              Chưa có lệnh nào bị Safety Guard chặn.
            </p>
          ) : (
            <>
              {blockedItems.map((entry) => (
                <div key={entryKey(entry)} className="rounded-lg border border-rose-400/30 bg-rose-950/35 p-2.5 text-[11px]">
                  <div className="font-mono font-bold text-rose-200">{cmdText(entry.command)}</div>
                  <div className="mt-1 text-slate-300">
                    {formatTime(entry.timestamp)} ·{" "}
                    {entry.verdict?.violations?.map((v) => `${v.rule}: ${v.detail}`).join("; ") ?? "Guard chặn"}
                  </div>
                </div>
              ))}
              {loadMoreBlocked.isError && <ErrorPanel error={loadMoreBlocked.error} />}
              {blockedHasMore && blockedNextCursor != null && (
                <button
                  type="button"
                  disabled={loadMoreBlocked.isPending}
                  onClick={() =>
                    loadMoreBlocked.mutate({ before: blockedNextCursor, anchorCursor: blockedFirstCursor })
                  }
                  className="rounded-lg border border-white/15 bg-white/10 px-3 py-1.5 font-semibold text-slate-100 hover:bg-white/20 disabled:opacity-45"
                >
                  {loadMoreBlocked.isPending ? "Đang tải thêm…" : "Tải thêm"}
                </button>
              )}
            </>
          )}
        </section>
      )}

      {subTab === "log" && (
        <section className="flex flex-col gap-2">
          {decisionLog.isPending ? (
            <p role="status" className="text-slate-400">Đang tải nhật ký quyết định…</p>
          ) : decisionLog.isError ? (
            <ErrorPanel error={decisionLog.error} onRetry={() => void decisionLog.refetch()} />
          ) : logItems.length === 0 ? (
            <p className="rounded-xl border border-white/10 bg-white/5 p-3 text-[11px] text-slate-300">
              Chưa có mục nhật ký quyết định nào.
            </p>
          ) : (
            <>
              {logItems.map((entry) => (
                <div key={entryKey(entry)} className="rounded-lg border border-white/10 bg-white/5 p-2.5 text-[11px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-white">{cmdText(entry.command)}</span>
                    <span className="text-[10px] text-slate-400">{formatTime(entry.timestamp)}</span>
                  </div>
                  <div className="mt-1 text-slate-300">
                    Guard: <b>{entry.verdict?.passed ? "Đạt" : "Chặn"}</b> · Thực thi: <b>{entry.executed ? "Có" : "Không"}</b>
                    {entry.approved_by ? ` · Duyệt: ${entry.approved_by}` : ""}
                  </div>
                </div>
              ))}
              {loadMoreLog.isError && <ErrorPanel error={loadMoreLog.error} />}
              {logHasMore && logNextCursor != null && (
                <button
                  type="button"
                  disabled={loadMoreLog.isPending}
                  onClick={() => loadMoreLog.mutate({ before: logNextCursor, anchorCursor: logFirstCursor })}
                  className="rounded-lg border border-white/15 bg-white/10 px-3 py-1.5 font-semibold text-slate-100 hover:bg-white/20 disabled:opacity-45"
                >
                  {loadMoreLog.isPending ? "Đang tải thêm…" : "Tải thêm"}
                </button>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}
