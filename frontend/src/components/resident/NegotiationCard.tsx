"use client";

/**
 * Thẻ thương lượng lịch sạc AI-1 cho cư dân (Gate C / G3).
 *
 * Quy tắc an toàn:
 * - Không bao giờ tự áp dụng từ phản hồi ngôn ngữ tự nhiên (`counter-offer` luôn chỉ kiểm chứng ứng viên).
 * - Mọi thay đổi cam kết đều đi qua nút xác nhận tường minh gọi `POST /api/v1/resident/negotiations/{id}/approve`
 *   kèm `proposal_version`, `option_id`, `patch_sha256`, `confirm: true` và header `Idempotency-Key`.
 * - Luôn tách rõ "Cam kết gốc (bất biến)" và "Cam kết hiệu lực hiện tại".
 * - Không chọn sẵn phương án sau phản hồi từ chối/mơ hồ/cần làm rõ (C02); không khoá thao tác chỉ vì lệch đồng hồ
 *   trình duyệt so với đồng hồ mô phỏng của trạm (C03).
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { ErrorPanel } from "@/components/system/ErrorPanel";
import { KeyValues, Notice, Panel, SectionHead, Tag, type Tone } from "@/components/ui/blocks";
import { Icon } from "@/components/ui/Icon";
import { useApiClient } from "@/lib/api/apiScope";
import { newIdempotencyKey, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatCountdown, formatDate, formatKwh, formatTime } from "@/lib/format";
import { useCanWrite } from "@/lib/auth/sessionScope";
import { useTrackInteraction } from "@/lib/interactive/interactionBusy";
import { resolveStructuredDeadline } from "@/lib/negotiationTime";
import { useStationClock } from "@/lib/stationClock";

type Schema = components["schemas"];
type ResidentProposal = Schema["ResidentProposal"];
type ResidentOption = Schema["ResidentOption"];
type ResidentCounterOfferResult = Schema["ResidentCounterOfferResult"];
type ProposalStatus = Schema["ProposalStatus"];
type ConcessionKind = Schema["ConcessionKind"];

const STATUS_META: Record<ProposalStatus, [string, Tone]> = {
  proposed: ["Đang chờ xác nhận", "gold"],
  approved: ["Đang áp dụng", "blue"],
  applied: ["Đã áp dụng", "good"],
  rejected: ["Đã từ chối", "neutral"],
  expired: ["Đã hết hạn", "neutral"],
  superseded: ["Đã thay thế", "neutral"],
  apply_failed: ["Áp dụng thất bại", "bad"],
};

const KIND_LABEL: Record<ConcessionKind, string> = {
  deadline: "Dời hạn lấy xe",
  soc: "Giảm mục tiêu pin",
  combined: "Kết hợp dời hạn & giảm pin",
};

const NON_SELECTING_STATUSES = new Set<ResidentCounterOfferResult["status"]>([
  "clarification_needed",
  "infeasible",
  "reject_requested",
  "refused",
  "llm_fallback",
]);

function formatCommitment(commitment: Schema["Commitment"]): string {
  return `${Math.round(commitment.target_soc_pct)}% trước ${formatTime(commitment.deadline)} (${formatDate(commitment.deadline)})`;
}

/**
 * Đếm ngược neo theo đồng hồ trạm (`server_now`) khi server cung cấp, tránh lệch giữa đồng hồ trình duyệt
 * và đồng hồ mô phỏng (`SIM_TIME_SCALE`). Tách thành subcomponent theo key để reset sạch không cần setState đồng bộ trong effect.
 */
function ExpiryCountdown({
  expiresAt,
  serverNow,
  stationNowIso,
  paused = false,
  timeScale = 1,
  onElapsed,
}: {
  expiresAt: string;
  serverNow: string | null | undefined;
  stationNowIso?: string | null;
  paused?: boolean;
  timeScale?: number;
  onElapsed: () => void;
}) {
  const [mountNow] = useState(() => Date.now());
  const [elapsedSec, setElapsedSec] = useState(0);
  const notifiedRef = useRef(false);

  useEffect(() => {
    if (paused) return;
    const startedAt = Date.now();
    const timer = setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => clearInterval(timer);
  }, [paused]);

  const expiresMs = new Date(expiresAt).getTime();
  const authoritativeNow = stationNowIso ?? serverNow;
  const baseNowMs = authoritativeNow ? new Date(authoritativeNow).getTime() : mountNow;
  const valid = !Number.isNaN(expiresMs) && !Number.isNaN(baseNowMs);
  const effectiveElapsed = paused ? 0 : elapsedSec * Math.max(0, timeScale);
  const leftSeconds = valid ? (expiresMs - baseNowMs) / 1000 - effectiveElapsed : 0;

  useEffect(() => {
    if (valid && leftSeconds <= 0 && !notifiedRef.current) {
      notifiedRef.current = true;
      onElapsed();
    }
  }, [valid, leftSeconds, onElapsed]);

  if (!valid) return null;
  if (leftSeconds <= 0) {
    return (
      <Tag tone="gold" icon="clock">
        Đang đồng bộ hạn với trạm…
      </Tag>
    );
  }
  return (
    <Tag tone={leftSeconds <= 60 ? "bad" : "gold"} icon="clock">
      Hết hạn sau {formatCountdown(leftSeconds)}
    </Tag>
  );
}

function counterOfferFeedbackMeta(
  result: ResidentCounterOfferResult,
): { title: string; tone: "neutral" | "gold" | "bad" | "good"; body: string } {
  switch (result.status) {
    case "option_verified":
      return {
        title: "Phương án đề xuất đã được mô phỏng kiểm chứng",
        tone: "good",
        body: `${result.explanation} Hệ thống chưa tự áp dụng — hãy kiểm tra và bấm "Xác nhận áp dụng phương án" bên dưới.`,
      };
    case "option_selected":
      return {
        title: "Đã chọn phương án theo yêu cầu",
        tone: "good",
        body: result.explanation,
      };
    case "reject_requested":
      return {
        title: "Chưa thay đổi lịch — chờ bạn bấm từ chối",
        tone: "neutral",
        body: result.explanation,
      };
    case "clarification_needed":
      return {
        title: "Cần làm rõ thêm thông tin",
        tone: "gold",
        body: result.clarification_question || result.explanation,
      };
    case "infeasible":
      return {
        title: "Đề xuất chưa khả thi với trạng thái trạm hiện tại",
        tone: "gold",
        body: result.explanation,
      };
    case "llm_fallback":
      return {
        title: "Tạm thời chuyển sang biểu mẫu cấu trúc",
        tone: "gold",
        body: result.explanation,
      };
    case "refused":
      return {
        title: "Yêu cầu không được hỗ trợ",
        tone: "bad",
        body: result.explanation,
      };
  }
}

export function NegotiationCard({
  proposal: initialProposal,
  initialCounterOffer,
  compact = false,
  writeEnabled = true,
  onUpdated,
}: {
  proposal: ResidentProposal;
  initialCounterOffer?: ResidentCounterOfferResult | null;
  compact?: boolean;
  writeEnabled?: boolean;
  onUpdated?: (updated: ResidentProposal) => void;
}) {
  const queryClient = useQueryClient();
  const api = useApiClient();
  const stationClock = useStationClock();
  const idPrefix = useId();
  const idempotencyKeys = useRef<Map<string, string>>(new Map());

  const [localProposal, setLocalProposal] = useState<ResidentProposal | null>(null);
  const [selectedOptionId, setSelectedOptionId] = useState<string | null>(() => {
    if (initialCounterOffer?.recommended_option) {
      return initialCounterOffer.recommended_option.option_id;
    }
    if (initialCounterOffer && NON_SELECTING_STATUSES.has(initialCounterOffer.status)) {
      return null;
    }
    return initialProposal.options[0]?.option_id ?? null;
  });
  const [counterFeedback, setCounterFeedback] = useState<ResidentCounterOfferResult | null>(
    initialCounterOffer ?? null,
  );
  const [nlMessage, setNlMessage] = useState("");
  const [showStructured, setShowStructured] = useState(initialCounterOffer?.status === "llm_fallback");
  const [structuredSoc, setStructuredSoc] = useState("");
  const [structuredDeadline, setStructuredDeadline] = useState("");
  const [allowExtend, setAllowExtend] = useState(false);
  const [allowReduce, setAllowReduce] = useState(false);
  const [structuredError, setStructuredError] = useState<string | null>(null);
  const [decisionNote, setDecisionNote] = useState<string | null>(null);

  const proposal =
    localProposal &&
    localProposal.proposal_id === initialProposal.proposal_id &&
    (localProposal.version > initialProposal.version ||
      (localProposal.version === initialProposal.version && localProposal.status !== "proposed"))
      ? localProposal
      : initialProposal;

  // C02: Never auto-fallback to options[0] when selection was explicitly cleared to null (e.g. after reject/ambiguous).
  const effectiveSelectedId =
    selectedOptionId && proposal.options.some((opt) => opt.option_id === selectedOptionId)
      ? selectedOptionId
      : null;
  const selectedOption: ResidentOption | null =
    proposal.options.find((opt) => opt.option_id === effectiveSelectedId) ?? null;

  // C03: Trust authoritative server proposal.status for actionability instead of locking out via browser wall clock.
  const actionable = proposal.status === "proposed";
  const [statusLabel, statusTone] = STATUS_META[proposal.status];

  const getKey = (scope: string): string => {
    const existing = idempotencyKeys.current.get(scope);
    if (existing) return existing;
    const fresh = newIdempotencyKey();
    idempotencyKeys.current.set(scope, fresh);
    return fresh;
  };

  const refreshProposal = () => {
    void queryClient.invalidateQueries({ queryKey: ["resident", "negotiations"] });
    void queryClient.invalidateQueries({ queryKey: ["resident", "negotiation", proposal.proposal_id] });
  };

  const invalidateResident = () => {
    refreshProposal();
    void queryClient.invalidateQueries({ queryKey: ["resident", "session"] });
    void queryClient.invalidateQueries({ queryKey: ["resident", "booking"] });
    void queryClient.invalidateQueries({ queryKey: ["resident", "notifications"] });
  };

  const approveMutation = useMutation({
    mutationFn: (option: ResidentOption) => {
      const key = getKey(`approve:${proposal.proposal_id}:v${proposal.version}:${option.option_id}`);
      return unwrap(
        api.POST("/api/v1/resident/negotiations/{proposal_id}/approve", {
          params: {
            path: { proposal_id: proposal.proposal_id },
            header: { "Idempotency-Key": key },
          },
          body: {
            proposal_version: proposal.version,
            option_id: option.option_id,
            patch_sha256: option.patch_sha256,
            confirm: true,
            note: null,
          },
        }),
      );
    },
    onSuccess: (result) => {
      setLocalProposal(result.proposal);
      setDecisionNote(result.detail);
      onUpdated?.(result.proposal);
      invalidateResident();
    },
    onError: () => {
      // Re-fetch authoritative status on stale version / expiry errors (C03).
      refreshProposal();
    },
  });

  const rejectMutation = useMutation({
    mutationFn: () => {
      const key = getKey(`reject:${proposal.proposal_id}:v${proposal.version}`);
      return unwrap(
        api.POST("/api/v1/resident/negotiations/{proposal_id}/reject", {
          params: {
            path: { proposal_id: proposal.proposal_id },
            header: { "Idempotency-Key": key },
          },
          body: {
            proposal_version: proposal.version,
            note: null,
          },
        }),
      );
    },
    onSuccess: (result) => {
      setLocalProposal(result.proposal);
      setDecisionNote(result.detail);
      setSelectedOptionId(null);
      onUpdated?.(result.proposal);
      invalidateResident();
    },
    onError: () => {
      refreshProposal();
    },
  });

  const counterMutation = useMutation({
    mutationFn: (payload: Schema["NegotiationCounterOfferRequest"]) =>
      unwrap(
        api.POST("/api/v1/resident/negotiations/{proposal_id}/counter-offer", {
          params: { path: { proposal_id: proposal.proposal_id } },
          body: payload,
        }),
      ),
    onSuccess: (result) => {
      setLocalProposal(result.proposal);
      setCounterFeedback(result);
      if (result.recommended_option) {
        setSelectedOptionId(result.recommended_option.option_id);
      } else {
        // C02: Never keep/preselect a recommendation after reject/ambiguous/clarification/infeasible/refused.
        setSelectedOptionId(null);
      }
      if (result.status === "llm_fallback") {
        setShowStructured(true);
      }
      onUpdated?.(result.proposal);
      refreshProposal();
    },
    onError: () => {
      refreshProposal();
    },
  });

  const busy = approveMutation.isPending || rejectMutation.isPending || counterMutation.isPending;
  const canWrite = useCanWrite();
  const trackDecision = useTrackInteraction();
  const canRespond = () => actionable && !busy && writeEnabled && canWrite();

  const submitNaturalLanguage = (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = nlMessage.trim();
    if (!trimmed || !canRespond()) return;
    setStructuredError(null);
    trackDecision(() => counterMutation.mutateAsync({
      proposal_version: proposal.version,
      message: trimmed,
    }));
  };

  const submitStructured = (event: React.FormEvent) => {
    event.preventDefault();
    if (!canRespond()) return;
    const minSoc = structuredSoc.trim() ? Number(structuredSoc) : null;
    if (minSoc != null && (Number.isNaN(minSoc) || minSoc < 10 || minSoc > 100)) {
      setStructuredError("Mức pin mục tiêu cần nằm trong khoảng 10–100%.");
      return;
    }
    if (minSoc != null && minSoc > proposal.current.target_soc_pct) {
      setStructuredError(
        `Mức pin tối thiểu (${minSoc}%) không thể cao hơn mục tiêu hiện tại (${Math.round(proposal.current.target_soc_pct)}%).`,
      );
      return;
    }

    let resolvedIso: string | null = null;
    let deadlineRelation: "equal" | "later" | null = null;
    if (structuredDeadline.trim()) {
      const resolved = resolveStructuredDeadline(structuredDeadline, proposal.current.deadline);
      if (!resolved.ok) {
        setStructuredError(resolved.error);
        return;
      }
      resolvedIso = resolved.iso;
      deadlineRelation = resolved.relation;
    }

    if (minSoc == null && resolvedIso == null) {
      setStructuredError("Hãy nhập ít nhất mức pin tối thiểu (%) hoặc hạn lấy xe muộn nhất.");
      return;
    }

    // C03: Equal time keeps original deadline (allow_deadline_extension = false), never forces true!
    const willExtendDeadline = deadlineRelation === "later";
    const willReduceSoc = minSoc != null && minSoc < proposal.current.target_soc_pct;
    if (!willExtendDeadline && !willReduceSoc) {
      setStructuredError(
        "Đề xuất hiện trùng với cam kết hiện tại. Hãy nhập mức pin thấp hơn hoặc hạn lấy xe muộn hơn để kiểm chứng phương án mới.",
      );
      return;
    }

    setStructuredError(null);
    trackDecision(() => counterMutation.mutateAsync({
      proposal_version: proposal.version,
      structured: {
        intent: "counter_offer",
        allow_deadline_extension:
          deadlineRelation === "later" ? true : deadlineRelation === "equal" ? false : allowExtend ? true : false,
        latest_deadline: resolvedIso,
        allow_target_soc_reduction:
          minSoc != null ? willReduceSoc : allowReduce ? true : false,
        minimum_target_soc_pct: minSoc,
        desired_target_soc_pct: minSoc,
        referenced_option_id: null,
        requires_clarification: false,
        question: null,
      },
    }));
  };

  const feedbackMeta = counterFeedback ? counterOfferFeedbackMeta(counterFeedback) : null;
  const deadlinePreview = structuredDeadline.trim()
    ? resolveStructuredDeadline(structuredDeadline, proposal.current.deadline)
    : null;
  const structuredDeadlineExtends = deadlinePreview?.ok === true && deadlinePreview.relation === "later";
  const structuredSocReduces =
    structuredSoc.trim() !== "" &&
    !Number.isNaN(Number(structuredSoc)) &&
    Number(structuredSoc) < proposal.current.target_soc_pct;

  const content = (
    <div className="stack" style={{ gap: 12 }}>
      <SectionHead
        title="Đề xuất điều chỉnh lịch sạc"
        icon="adjust"
        level={compact ? 3 : 2}
        sub={
          proposal.booking_id
            ? `Lịch ${proposal.booking_id} · Phiên bản v${proposal.version}`
            : `Phiên bản v${proposal.version}`
        }
        extra={
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <Tag tone={statusTone}>{statusLabel}</Tag>
            {actionable ? (
              <ExpiryCountdown
                key={`${proposal.proposal_id}:${proposal.version}:${proposal.expires_at}:${stationClock?.stationNowIso ?? proposal.server_now ?? ""}:${stationClock?.paused ? "paused" : "run"}`}
                expiresAt={proposal.expires_at}
                serverNow={proposal.server_now}
                stationNowIso={stationClock?.stationNowIso}
                paused={stationClock?.paused ?? false}
                timeScale={stationClock?.timeScale ?? 1}
                onElapsed={refreshProposal}
              />
            ) : null}
          </div>
        }
      />

      <p style={{ margin: 0 }}>{proposal.explanation}</p>

      <KeyValues
        rows={[
          ["Cam kết gốc (bất biến)", formatCommitment(proposal.original)],
          ["Cam kết hiệu lực hiện tại", formatCommitment(proposal.current)],
          ["Thiếu hụt dự kiến nếu giữ nguyên", formatKwh(proposal.current_predicted_shortfall_kwh)],
        ]}
      />

      {proposal.status === "applied" ? (
        <Notice title="Phương án đã được áp dụng" tone="good" icon="checkcircle" role="status">
          {decisionNote ??
            `Phương án ${proposal.chosen_option_id ?? ""} đã được áp dụng và tối ưu lại lịch sạc. Cam kết gốc vẫn được lưu nguyên để theo dõi.`}
        </Notice>
      ) : proposal.status === "rejected" ? (
        <Notice title="Bạn đã từ chối đề xuất" tone="neutral" icon="info" role="status">
          {decisionNote ?? "Lịch sạc hiện tại của bạn được giữ nguyên."}
        </Notice>
      ) : proposal.status === "expired" ? (
        <Notice title="Đề xuất đã hết hạn" tone="gold" icon="clock" role="status">
          Đề xuất không còn hiệu lực. Hệ thống không tự động áp dụng; lịch sạc hiện tại được giữ nguyên.
        </Notice>
      ) : proposal.status === "superseded" ? (
        <Notice title="Đề xuất đã được thay thế" tone="neutral" icon="info" role="status">
          Lịch sạc hoặc trạng thái trạm đã thay đổi nên đề xuất này không còn hiệu lực.
        </Notice>
      ) : proposal.status === "apply_failed" ? (
        <Notice title="Không thể áp dụng phương án" tone="bad" icon="alert" role="alert">
          Trạng thái trạm hoặc tính an toàn không còn phù hợp lúc áp dụng. Cam kết hiện tại đã được bảo toàn.
        </Notice>
      ) : proposal.status === "approved" ? (
        <Notice title="Đang hoàn tất áp dụng" tone="neutral" icon="clock" role="status">
          Hệ thống đang xác thực và cập nhật lịch sạc của bạn.
        </Notice>
      ) : null}

      {feedbackMeta ? (
        <Notice title={feedbackMeta.title} tone={feedbackMeta.tone} icon="info" role="status">
          {feedbackMeta.body}
        </Notice>
      ) : null}

      {proposal.options.length > 0 ? (
        <fieldset style={{ border: 0, margin: 0, padding: 0 }}>
          <legend style={{ fontWeight: 600, marginBottom: 8 }}>
            Các phương án đã kiểm chứng mô phỏng ({proposal.options.length})
          </legend>
          <div className="stack" style={{ gap: 8 }}>
            {proposal.options.map((opt) => {
              const checked = effectiveSelectedId === opt.option_id;
              const isChosen = proposal.chosen_option_id === opt.option_id;
              const inputId = `${idPrefix}-opt-${opt.option_id}`;
              return (
                <label
                  key={opt.option_id}
                  htmlFor={inputId}
                  className="notice"
                  style={{
                    cursor: actionable ? "pointer" : "default",
                    borderWidth: checked ? 2 : 1,
                    background: checked ? "var(--surface-tint, #f5f9f6)" : "#fff",
                    alignItems: "flex-start",
                  }}
                >
                  <input
                    id={inputId}
                    type="radio"
                    name={`${idPrefix}-option`}
                    value={opt.option_id}
                    checked={checked}
                    disabled={!actionable || busy}
                    onChange={() => setSelectedOptionId(opt.option_id)}
                    style={{ marginTop: 4 }}
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      <strong>
                        {Math.round(opt.target_soc_pct)}% trước {formatTime(opt.deadline)}
                      </strong>
                      <Tag tone="blue">{KIND_LABEL[opt.kind]}</Tag>
                      {opt.deadline_extension_minutes > 0 ? (
                        <Tag tone="gold">+{opt.deadline_extension_minutes} phút</Tag>
                      ) : null}
                      {opt.target_reduction_pp > 0 ? (
                        <Tag tone="gold">-{Math.round(opt.target_reduction_pp)}%</Tag>
                      ) : null}
                      {isChosen ? <Tag tone="good">Đã chọn</Tag> : null}
                    </div>
                    <p className="hint" style={{ margin: "4px 0 0" }}>
                      Dự kiến đạt {Math.round(opt.predicted_soc_pct)}% tại hạn {formatTime(opt.deadline)} (
                      {formatDate(opt.deadline)})
                      {opt.predicted_crossing_at ? ` · Đạt mục tiêu lúc ${formatTime(opt.predicted_crossing_at)}` : ""}.
                    </p>
                  </div>
                </label>
              );
            })}
          </div>
        </fieldset>
      ) : actionable ? (
        <Notice title="Chưa còn phương án phù hợp với ràng buộc mới" tone="gold" icon="info">
          Bạn có thể nhập đề xuất khác bên dưới để hệ thống mô phỏng kiểm chứng, hoặc bấm &ldquo;Từ chối đề xuất&rdquo; để giữ nguyên lịch cũ.
        </Notice>
      ) : null}

      {actionable ? (
        <>
          <p className="hint" style={{ margin: 0 }}>
            Chỉ áp dụng khi bạn bấm xác nhận. Nếu hết hạn mà chưa xác nhận, lịch hiện tại sẽ được giữ nguyên.
          </p>

          <div className="actions" style={{ marginTop: 4 }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!selectedOption || busy || !writeEnabled}
              onClick={() => {
                if (selectedOption && canRespond()) trackDecision(() => approveMutation.mutateAsync(selectedOption));
              }}
            >
              <Icon name="check" />
              {approveMutation.isPending ? "Đang áp dụng…" : "Xác nhận áp dụng phương án"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy || !writeEnabled}
              onClick={() => {
                if (canRespond()) trackDecision(() => rejectMutation.mutateAsync());
              }}
            >
              {rejectMutation.isPending ? "Đang xử lý…" : "Từ chối đề xuất"}
            </button>
          </div>

          <form onSubmit={submitNaturalLanguage} className="stack" style={{ gap: 8, marginTop: 6 }}>
            <div className="field">
              <label htmlFor={`${idPrefix}-nl`}>Đề xuất phương án khác (ngôn ngữ tự nhiên)</label>
              <input
                id={`${idPrefix}-nl`}
                type="text"
                maxLength={600}
                placeholder='Ví dụ: "07:00 không đổi, giảm còn 75% được" hoặc "muộn nhất 07:30"'
                value={nlMessage}
                disabled={busy}
                onChange={(e) => setNlMessage(e.target.value)}
              />
            </div>
            <div className="actions" style={{ marginTop: 0 }}>
              <button type="submit" className="btn btn-secondary small" disabled={busy || !writeEnabled || !nlMessage.trim()}>
                <Icon name="spark" />
                {counterMutation.isPending ? "Đang kiểm chứng…" : "Kiểm chứng đề xuất"}
              </button>
              <button
                type="button"
                className="textbtn"
                aria-expanded={showStructured}
                onClick={() => setShowStructured((prev) => !prev)}
              >
                {showStructured ? "Ẩn biểu mẫu cấu trúc" : "Nhập biểu mẫu cấu trúc (dự phòng)"}
              </button>
            </div>
          </form>

          {showStructured ? (
            <form
              onSubmit={submitStructured}
              className="stack"
              aria-label="Biểu mẫu đề xuất cấu trúc"
              style={{ gap: 8, paddingTop: 8, borderTop: "1px solid var(--line, #e2e8f0)" }}
            >
              <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))" }}>
                <div className="field">
                  <label htmlFor={`${idPrefix}-soc`}>Mức pin tối thiểu (%)</label>
                  <input
                    id={`${idPrefix}-soc`}
                    type="number"
                    min={10}
                    max={100}
                    step={1}
                    placeholder="Ví dụ: 75"
                    value={structuredSoc}
                    disabled={busy}
                    onChange={(e) => setStructuredSoc(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor={`${idPrefix}-deadline`}>Hạn lấy xe muộn nhất (HH:MM hoặc ISO)</label>
                  <input
                    id={`${idPrefix}-deadline`}
                    type="text"
                    placeholder="Ví dụ: 07:30"
                    value={structuredDeadline}
                    disabled={busy}
                    onChange={(e) => setStructuredDeadline(e.target.value)}
                  />
                </div>
              </div>
              <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
                <label style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={allowExtend || structuredDeadlineExtends}
                    disabled={busy || structuredDeadlineExtends}
                    onChange={(e) => setAllowExtend(e.target.checked)}
                  />
                  Cho phép dời hạn
                </label>
                <label style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={allowReduce || structuredSocReduces}
                    disabled={busy || structuredSocReduces}
                    onChange={(e) => setAllowReduce(e.target.checked)}
                  />
                  Cho phép giảm mục tiêu pin
                </label>
              </div>
              {structuredError ? (
                <p className="hint" role="alert" style={{ color: "var(--red)" }}>
                  {structuredError}
                </p>
              ) : null}
              <div className="actions" style={{ marginTop: 0 }}>
                <button type="submit" className="btn btn-secondary small" disabled={busy || !writeEnabled}>
                  Kiểm chứng theo biểu mẫu
                </button>
              </div>
            </form>
          ) : null}
        </>
      ) : null}

      {approveMutation.isError ? <ErrorPanel error={approveMutation.error} /> : null}
      {rejectMutation.isError ? <ErrorPanel error={rejectMutation.error} /> : null}
      {counterMutation.isError ? <ErrorPanel error={counterMutation.error} /> : null}
    </div>
  );

  if (compact) {
    return (
      <div className="panel" style={{ padding: 14 }}>
        {content}
      </div>
    );
  }
  return <Panel label={`Đề xuất thương lượng ${proposal.proposal_id}`}>{content}</Panel>;
}
