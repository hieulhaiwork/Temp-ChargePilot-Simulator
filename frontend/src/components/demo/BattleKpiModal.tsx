"use client";

import type { BattleComparisonBundle } from "@/lib/demo/contract";

interface BattleKpiModalProps {
  bundle: BattleComparisonBundle;
  onClose: () => void;
}

const fmtVnd = (n: number) => `${Math.round(n).toLocaleString("vi-VN")} ₫`;
const fmtPct = (r: number) => `${(r * 100).toFixed(1)}%`;

export function BattleKpiModal({ bundle, onClose }: BattleKpiModalProps) {
  const L = bundle.left.finalKpis;
  const R = bundle.right.finalKpis;
  const lp = bundle.left.provenance;
  const rp = bundle.right.provenance;

  const costDiff = L.energyCostVnd - R.energyCostVnd;
  const costSavePct = L.energyCostVnd > 0 ? (costDiff / L.energyCostVnd) * 100 : 0;

  const rows: {
    code: string;
    label: string;
    leftVal: string;
    rightVal: string;
    highlight?: "right" | "left" | "neutral";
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
      leftVal: `${L.waitMeanMinutes.toFixed(1)}p / ${L.waitP90Minutes.toFixed(1)}p`,
      rightVal: `${R.waitMeanMinutes.toFixed(1)}p / ${R.waitP90Minutes.toFixed(1)}p`,
      highlight: R.waitMeanMinutes < L.waitMeanMinutes ? "right" : "neutral",
    },
    {
      code: "MT3",
      label: "Tổng chi phí điện năng",
      leftVal: fmtVnd(L.energyCostVnd),
      rightVal: `${fmtVnd(R.energyCostVnd)}${costDiff > 0 ? ` (-${costSavePct.toFixed(1)}%)` : ""}`,
      highlight: costDiff > 0 ? "right" : "neutral",
    },
    {
      code: "MT4",
      label: "Vi phạm trần nguồn / trần cứng kernel",
      leftVal: `${L.powerLimitViolations} phút / ${L.appliedConstraintViolations} lần`,
      rightVal: `${R.powerLimitViolations} phút / ${R.appliedConstraintViolations} lần`,
      highlight: R.powerLimitViolations === 0 && R.appliedConstraintViolations === 0 ? "right" : "neutral",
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
      leftVal: `${L.deliveredEnergyKwh.toFixed(1)} / ${L.unmetEnergyKwh.toFixed(1)} kWh`,
      rightVal: `${R.deliveredEnergyKwh.toFixed(1)} / ${R.unmetEnergyKwh.toFixed(1)} kWh`,
    },
    {
      code: "PEAK",
      label: "Công suất đỉnh toàn trạm",
      leftVal: `${L.peakLoadKw.toFixed(1)} kW`,
      rightVal: `${R.peakLoadKw.toFixed(1)} kW`,
    },
  ];

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-3xl overflow-hidden rounded-2xl border border-white/20 bg-[#0f171e] text-[#eef3f5] shadow-2xl">
        <div className="flex items-start justify-between border-b border-white/10 px-5 py-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
              <span>BẢNG ĐỐI CHIẾU KPI BATTLE MODE (MT1–MT6)</span>
              <span className="rounded bg-white/10 px-2 py-0.5 text-[10px] text-slate-200">
                Replay từ Python Simulator
              </span>
            </div>
            <h2 className="mt-1 text-lg font-bold">
              {bundle.scenarioName} — {lp.policyId} vs {rp.policyId}
            </h2>
            <p className="text-xs text-slate-400">
              Cùng workload (seed {bundle.seed}, hash <code>{lp.workloadHash}</code>), cùng cấu hình S9 (9 cổng: 3 AC + 6 DC · 260 kW) &amp; sự cố
              ({lp.incidents.applied}/{lp.incidents.planned} sự cố thực thi, skipped: {lp.incidents.skipped}).
            </p>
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
                  {lp.policyId} ({lp.policyVersion})
                </th>
                <th className="py-2 text-emerald-300">
                  {rp.policyId} ({rp.policyVersion})
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {rows.map((r) => (
                <tr key={r.code} className="hover:bg-white/5">
                  <td className="py-2.5 pr-2 font-mono font-bold text-slate-300">{r.code}</td>
                  <td className="py-2.5 pr-3 text-slate-200">{r.label}</td>
                  <td className="py-2.5 pr-3 font-mono text-slate-100">{r.leftVal}</td>
                  <td
                    className={`py-2.5 font-mono font-semibold ${
                      r.highlight === "right" ? "text-emerald-300" : "text-slate-100"
                    }`}
                  >
                    {r.rightVal}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {costDiff > 0 && (
            <div className="mt-4 rounded-xl border border-emerald-400/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
              <b>Điểm nổi bật:</b> Với cùng lượng xe và điện năng phục vụ, <b>{rp.policyId}</b> tiết kiệm{" "}
              <b>{fmtVnd(costDiff)}</b> ({costSavePct.toFixed(1)}%) so với <b>{lp.policyId}</b> và duy trì{" "}
              <b>{R.powerLimitViolations} phút vượt trần nguồn</b>.
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 bg-black/30 px-5 py-3 font-mono text-[10px] text-slate-400">
          <span>
            git:{lp.gitCommit} · {lp.policyId} run:{lp.runId} · {rp.policyId} run:{rp.runId}
          </span>
          <span>1.441 frames (step 1 phút) · strict_incidents=True</span>
        </div>
      </div>
    </div>
  );
}
