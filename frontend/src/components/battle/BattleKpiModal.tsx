"use client";

import type { BattleKpiBundle } from "@/lib/interactive/contract";
import { policyNameOf } from "@/lib/policies";

interface BattleKpiModalProps {
  bundle: BattleKpiBundle;
  onClose: () => void;
  /** Product Polish: tên hiển thị theo mã policy; mã nội bộ không hiển thị (provenance giữ run id). */
  policyName?: (policyId: string) => string;
}

const fmtVnd = (n: number) => `${Math.round(n).toLocaleString("vi-VN")} ₫`;
const fmtPct = (r: number) => `${(r * 100).toFixed(2).replace(/\.00$/, ".0")}%`;

type KpiHighlight = "right" | "left" | "neutral";

/** Symmetric lower-is-better Pareto comparison across two paired metrics (neutral on tie or trade-off). */
function compareLowerBetterPair(leftA: number, leftB: number, rightA: number, rightB: number): KpiHighlight {
  const leftBetter = leftA <= rightA && leftB <= rightB && (leftA < rightA || leftB < rightB);
  const rightBetter = rightA <= leftA && rightB <= leftB && (rightA < leftA || rightB < leftB);
  if (leftBetter) return "left";
  if (rightBetter) return "right";
  return "neutral";
}

export function BattleKpiModal({ bundle, onClose, policyName = policyNameOf }: BattleKpiModalProps) {
  const L = bundle.left.finalKpis;
  const R = bundle.right.finalKpis;
  const lp = bundle.left.provenance;
  const rp = bundle.right.provenance;
  const tariffMeta = bundle.right.tariff;

  const costDiff = L.energyCostVnd - R.energyCostVnd;
  const costSavePct = L.energyCostVnd > 0 && costDiff !== 0 ? (costDiff / L.energyCostVnd) * 100 : null;
  const onTimeDiffPct = (R.onTimeRate - L.onTimeRate) * 100;
  const sourceLabel = bundle.right.frames[0]?.sourceLabel ?? "Replay Python";
  const commitTag = lp.workingTreeDirty
    ? `${lp.baseCommit.slice(0, 7)}+dirty(${lp.workingTreeFingerprint?.slice(0, 10) ?? "local"})`
    : lp.baseCommit.slice(0, 7);

  const mt2Highlight = compareLowerBetterPair(L.waitMeanMinutes, L.waitP90Minutes, R.waitMeanMinutes, R.waitP90Minutes);
  const mt4Highlight = compareLowerBetterPair(
    L.powerLimitViolations,
    L.appliedConstraintViolations,
    R.powerLimitViolations,
    R.appliedConstraintViolations,
  );

  const rows: {
    code: string;
    label: string;
    leftVal: string;
    rightVal: string;
    highlight?: KpiHighlight;
  }[] = [
    {
      code: "MT1",
      label: "Tỷ lệ đạt pin đúng hạn (khả thi)",
      leftVal: `${fmtPct(L.onTimeRate)} (${L.onTimeCount}/${L.totalFeasibleCount})`,
      rightVal: `${fmtPct(R.onTimeRate)} (${R.onTimeCount}/${R.totalFeasibleCount})`,
      highlight: R.onTimeRate > L.onTimeRate ? "right" : R.onTimeRate < L.onTimeRate ? "left" : "neutral",
    },
    {
      code: "MT2",
      label: "Thời gian chờ trung bình / P90",
      leftVal: `${L.waitMeanMinutes.toFixed(2)}p / ${L.waitP90Minutes.toFixed(0)}p`,
      rightVal: `${R.waitMeanMinutes.toFixed(2)}p / ${R.waitP90Minutes.toFixed(0)}p`,
      highlight: mt2Highlight,
    },
    {
      code: "MT3",
      label: "Tổng chi phí điện lưới (chưa VAT)",
      leftVal: fmtVnd(L.energyCostVnd),
      rightVal: `${fmtVnd(R.energyCostVnd)}${costSavePct !== null ? ` (${costDiff > 0 ? "-" : "+"}${Math.abs(costSavePct).toFixed(2)}%)` : ""}`,
      highlight: costDiff > 0 ? "right" : costDiff < 0 ? "left" : "neutral",
    },
    {
      code: "MT4",
      label: "Vi phạm trần nguồn / trần cứng kernel",
      leftVal: `${L.powerLimitViolations} phút / ${L.appliedConstraintViolations} lần`,
      rightVal: `${R.powerLimitViolations} phút / ${R.appliedConstraintViolations} lần`,
      highlight: mt4Highlight,
    },
    {
      code: "MT5",
      label: "Thời gian lập lịch lại (P95)",
      leftVal: L.replanP95Seconds != null ? `${(L.replanP95Seconds * 1000).toFixed(1)} ms` : "—",
      rightVal: R.replanP95Seconds != null ? `${(R.replanP95Seconds * 1000).toFixed(1)} ms` : "—",
    },
    {
      code: "MT6",
      label: "Số lệnh bị Safety Guard chặn",
      leftVal: `${L.blockedCommands}`,
      rightVal: `${R.blockedCommands}`,
    },
    {
      code: "SRV",
      label: "Tỷ lệ & số xe được phục vụ",
      leftVal: `${fmtPct(L.serviceRate)} (${L.servedCount} xe)`,
      rightVal: `${fmtPct(R.serviceRate)} (${R.servedCount} xe)`,
    },
    {
      code: "KWH",
      label: "Điện đã nạp / Chưa đáp ứng",
      leftVal: `${L.deliveredEnergyKwh.toFixed(3)} / ${L.unmetEnergyKwh.toFixed(3)} kWh`,
      rightVal: `${R.deliveredEnergyKwh.toFixed(3)} / ${R.unmetEnergyKwh.toFixed(3)} kWh`,
    },
    {
      code: "PEAK",
      label: "Công suất đỉnh đầu ra trạm (Output kW)",
      leftVal: `${L.peakLoadKw.toFixed(3)} kW`,
      rightVal: `${R.peakLoadKw.toFixed(3)} kW`,
    },
  ];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Bảng đối chiếu KPI Battle Mode"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-3xl overflow-hidden rounded-2xl border border-white/20 bg-[#0f171e] text-[#eef3f5] shadow-2xl">
        <div className="flex items-start justify-between border-b border-white/10 px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-emerald-300">
              <span>BẢNG ĐỐI CHIẾU KPI BATTLE MODE (MT1–MT6)</span>
              <span className="rounded bg-white/10 px-2 py-0.5 text-[10px] text-slate-200">{sourceLabel}</span>
              {!tariffMeta.verified && (
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] text-amber-200">
                  Biểu giá giả định mô phỏng (verified=false)
                </span>
              )}
            </div>
            <h2 className="mt-1 text-lg font-bold">
              {bundle.scenarioName} — {policyName(lp.policyId)} vs {policyName(rp.policyId)}
            </h2>
            <p className="text-xs text-slate-400">
              Profile {lp.profileId} · seed {bundle.seed} · workloadHash{" "}
              <code className="text-sky-300">{lp.workloadHash.slice(0, 16)}…</code> · sự cố{" "}
              {lp.incidents.applied}/{lp.incidents.planned} (skipped: {lp.incidents.skipped}).
            </p>
            {!tariffMeta.verified && (
              <p className="mt-1 text-[11px] text-amber-200/90">Nguồn biểu giá: {tariffMeta.source}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-white/10 px-3 py-1.5 text-sm font-semibold hover:bg-white/20"
          >
            Đóng ×
          </button>
        </div>

        <div className="max-h-[65vh] overflow-y-auto px-5 py-4">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-white/15 text-[11px] text-slate-400 uppercase">
                <th className="py-2 pr-2">Mã</th>
                <th className="py-2 pr-3">Chỉ số đánh giá</th>
                <th className="py-2 pr-3 text-amber-300">
                  {policyName(lp.policyId)}
                </th>
                <th className="py-2 text-emerald-300">
                  {policyName(rp.policyId)}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {rows.map((r) => (
                <tr key={r.code} data-kpi-code={r.code} data-highlight={r.highlight ?? "neutral"} className="hover:bg-white/5">
                  <td className="py-2.5 pr-2 font-mono font-bold text-slate-300">{r.code}</td>
                  <td className="py-2.5 pr-3 text-slate-200">{r.label}</td>
                  <td
                    className={`py-2.5 pr-3 font-mono ${
                      r.highlight === "left" ? "font-semibold text-amber-200" : "text-slate-100"
                    }`}
                  >
                    {r.leftVal}
                  </td>
                  <td
                    className={`py-2.5 font-mono ${
                      r.highlight === "right" ? "font-semibold text-emerald-300" : "text-slate-100"
                    }`}
                  >
                    {r.rightVal}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div
            className={`mt-4 rounded-xl border px-4 py-3 text-xs ${
              onTimeDiffPct < 0
                ? "border-amber-400/35 bg-amber-500/10 text-amber-100"
                : "border-white/15 bg-white/5 text-slate-100"
            }`}
          >
            <b>Nhận xét trade-off thật từ Python runner:</b>{" "}
            {costDiff > 0 ? (
              <>
                <b>{policyName(rp.policyId)}</b> tiết kiệm <b>{fmtVnd(costDiff)}</b>
                {costSavePct !== null ? ` (${costSavePct.toFixed(2)}%)` : ""} so với <b>{policyName(lp.policyId)}</b>
              </>
            ) : costDiff < 0 ? (
              <>
                <b>{policyName(rp.policyId)}</b> có chi phí cao hơn <b>{fmtVnd(-costDiff)}</b>
                {costSavePct !== null ? ` (+${Math.abs(costSavePct).toFixed(2)}%)` : ""} so với <b>{policyName(lp.policyId)}</b>
              </>
            ) : (
              <>Chi phí điện của hai policy bằng nhau ({fmtVnd(R.energyCostVnd)})</>
            )}
            {onTimeDiffPct < 0 ? (
              <>
                ; tuy nhiên MT1 đúng hạn giảm <b>{Math.abs(onTimeDiffPct).toFixed(2)} điểm %</b> ({R.onTimeCount}/
                {R.totalFeasibleCount} so với {L.onTimeCount}/{L.totalFeasibleCount}) trong khi tổng điện nạp là{" "}
                <b>{R.deliveredEnergyKwh.toFixed(2)} kWh</b> vs <b>{L.deliveredEnergyKwh.toFixed(2)} kWh</b>.
              </>
            ) : onTimeDiffPct > 0 ? (
              <>
                {" "}
                và tăng MT1 đúng hạn thêm <b>+{onTimeDiffPct.toFixed(2)} điểm %</b> ({R.onTimeCount}/
                {R.totalFeasibleCount} vs {L.onTimeCount}/{L.totalFeasibleCount}).
              </>
            ) : (
              <>
                {" "}
                và giữ nguyên MT1 đúng hạn ở <b>{fmtPct(R.onTimeRate)}</b> ({R.onTimeCount}/{R.totalFeasibleCount}),
                với <b>{R.appliedConstraintViolations}</b> vi phạm trần cứng kernel.
              </>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 bg-black/30 px-5 py-3 font-mono text-[10px] text-slate-400">
          <span>
            {commitTag} · Trái:{lp.runId} · Phải:{rp.runId}
          </span>
          <span>
            {bundle.left.frames.length} frames (step {lp.stepMinutes} phút) · strict_incidents=True
          </span>
        </div>
      </div>
    </div>
  );
}
