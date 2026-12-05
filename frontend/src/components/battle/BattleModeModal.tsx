"use client";

import { useEffect, useRef, useState } from "react";

import { BattleKpiModal } from "@/components/battle/BattleKpiModal";
import { StationSceneViewport } from "@/components/station/StationSceneViewport";
import { ApiError } from "@/lib/api/errors";
import {
  chooseDefaultBattlePolicies,
  executeBattleRun,
  fetchBattleCatalog,
  type BattlePolicyItem,
  type BattleScenarioItem,
  type ValidatedBattleResult,
} from "@/lib/interactive/battleClient";
import type { DemoWorldSnapshot } from "@/lib/interactive/contract";
import {
  clearDemoRoleIfCurrent,
  getDemoRoleSession,
  useDemoRoleSession,
} from "@/lib/interactive/sessionStore";
import { formatStationClock, formatTariffBand } from "@/lib/interactive/formatters";
import { policyDisplayName, policyNameLookup } from "@/lib/policies";

/** Product Polish: thành phần của policy đang chọn — giá trị nguyên văn từ registry (GET /simulation/policies). */
const POLICY_COMPONENT_ROWS = [
  ["AC Dispatch", "dispatch_ac"],
  ["DC Dispatch", "dispatch_dc"],
  ["AC Power Allocation", "optimizer_ac"],
  ["DC Power Allocation", "optimizer_dc"],
  ["AC/DC Power Coordinator", "coordinator"],
] as const;

function PolicyComponents({ policy, testId }: { policy: BattlePolicyItem | undefined; testId: string }) {
  if (!policy) return null;
  return (
    <dl
      data-testid={testId}
      className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-[11px]"
    >
      {POLICY_COMPONENT_ROWS.map(([label, key]) => (
        <div key={key} className="contents">
          <dt className="text-slate-400">{label}</dt>
          <dd className="font-mono text-slate-100">{policy[key] ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export interface BattleModeModalProps {
  stationProfileId: string;
  sessionGeneration?: number;
  onClose: () => void;
}

const SPEED_OPTIONS = [1, 4, 15, 60] as const;
const PLAYBACK_TICK_MS = 50;

const fmtVnd = (amount: number) => `${Math.round(amount).toLocaleString("vi-VN")} ₫`;
const fmtFrameCost = (amount: number | null | undefined) => (amount != null ? fmtVnd(amount) : "—");

function countActiveCharging(frame: DemoWorldSnapshot): number {
  return frame.vehicles.filter((v) => v.connectorId !== null && v.powerKw > 0).length;
}

function countConnected(frame: DemoWorldSnapshot): number {
  return frame.vehicles.filter((v) => v.connectorId !== null).length;
}

export function BattleModeModal({ stationProfileId, sessionGeneration, onClose }: BattleModeModalProps) {
  const operatorSession = useDemoRoleSession("operator");
  const operatorGeneration = operatorSession?.generation;
  const [ownerGeneration] = useState<number | undefined>(
    () => sessionGeneration ?? getDemoRoleSession("operator")?.generation,
  );
  const sessionValid = ownerGeneration !== undefined && operatorGeneration === ownerGeneration;

  const [scenarios, setScenarios] = useState<readonly BattleScenarioItem[]>([]);
  const [policies, setPolicies] = useState<readonly BattlePolicyItem[]>([]);
  const nameOf = policyNameLookup(policies);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [scenarioId, setScenarioId] = useState("");
  const [leftPolicyId, setLeftPolicyId] = useState("");
  const [rightPolicyId, setRightPolicyId] = useState("");

  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [result, setResult] = useState<ValidatedBattleResult | null>(null);

  const [minuteIndex, setMinuteIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEED_OPTIONS)[number]>(15);
  const [showKpiModal, setShowKpiModal] = useState(false);

  const catalogAbortRef = useRef<AbortController | null>(null);
  const catalogEpochRef = useRef(0);
  const runAbortRef = useRef<AbortController | null>(null);
  const runningRef = useRef(false);
  const mountedRef = useRef(true);
  const runEpochRef = useRef(0);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      catalogEpochRef.current += 1;
      catalogAbortRef.current?.abort();
      runEpochRef.current += 1;
      runAbortRef.current?.abort();
      runningRef.current = false;
    };
  }, []);

  // End Battle lifecycle immediately when Operator session is cleared or superseded by a newer generation.
  useEffect(() => {
    if (sessionValid) return;
    catalogEpochRef.current += 1;
    catalogAbortRef.current?.abort();
    runEpochRef.current += 1;
    runAbortRef.current?.abort();
    runningRef.current = false;
    onCloseRef.current();
  }, [sessionValid]);

  // Load Battle scenarios and registry policies on open (catalog metadata ONLY — never executes Battle).
  useEffect(() => {
    if (!sessionValid || ownerGeneration === undefined) return;
    const requestGeneration = ownerGeneration;
    const epoch = ++catalogEpochRef.current;
    catalogAbortRef.current?.abort();
    const controller = new AbortController();
    catalogAbortRef.current = controller;
    let active = true;

    const isCatalogOwned = () =>
      active &&
      mountedRef.current &&
      !controller.signal.aborted &&
      catalogEpochRef.current === epoch &&
      getDemoRoleSession("operator")?.generation === requestGeneration;

    void fetchBattleCatalog(controller.signal)
      .then((data) => {
        if (!isCatalogOwned()) return;
        setScenarios(data.scenarios);
        setPolicies(data.policies);
        setCatalogError(null);
        setScenarioId((prev) =>
          prev && data.scenarios.some((s) => s.scenario_id === prev) ? prev : (data.scenarios[0]?.scenario_id ?? ""),
        );
        const defaults = chooseDefaultBattlePolicies(data.policies);
        setLeftPolicyId((prev) =>
          prev && data.policies.some((p) => p.policy_id === prev) ? prev : defaults.leftPolicyId,
        );
        setRightPolicyId((prev) =>
          prev && data.policies.some((p) => p.policy_id === prev) ? prev : defaults.rightPolicyId,
        );
      })
      .catch((err: unknown) => {
        if (!isCatalogOwned()) return;
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          clearDemoRoleIfCurrent("operator", requestGeneration);
          onCloseRef.current();
          return;
        }
        setCatalogError(err instanceof Error ? err.message : "Không tải được danh mục kịch bản và policy Battle.");
      })
      .finally(() => {
        if (isCatalogOwned()) setCatalogLoading(false);
      });
    return () => {
      active = false;
      catalogEpochRef.current += 1;
      controller.abort();
    };
  }, [sessionValid, ownerGeneration]);

  // Synchronized Battle timeline playback using elapsed real time (1x = 1 simulation minute / real second).
  const maxMinute = result ? result.bundle.horizonMinutes : 0;
  useEffect(() => {
    if (!playing || !result || !sessionValid) return;
    let lastNow = Date.now();
    let fracMinutes = 0;
    const timer = setInterval(() => {
      const now = Date.now();
      const elapsedMs = Math.max(0, now - lastNow);
      lastNow = now;
      fracMinutes += (elapsedMs / 1000) * speed;
      const wholeMinutes = Math.floor(fracMinutes);
      if (wholeMinutes <= 0) return;
      fracMinutes -= wholeMinutes;
      setMinuteIndex((prev) => {
        const next = Math.min(maxMinute, prev + wholeMinutes);
        if (next >= maxMinute) {
          setPlaying(false);
        }
        return next;
      });
    }, PLAYBACK_TICK_MS);
    return () => clearInterval(timer);
  }, [playing, result, sessionValid, speed, maxMinute]);

  const selectedScenario = scenarios.find((s) => s.scenario_id === scenarioId) ?? null;
  const samePolicies = Boolean(leftPolicyId && rightPolicyId && leftPolicyId === rightPolicyId);
  const canRun =
    sessionValid &&
    !catalogLoading &&
    !catalogError &&
    !running &&
    Boolean(scenarioId) &&
    Boolean(leftPolicyId) &&
    Boolean(rightPolicyId) &&
    !samePolicies;

  const handleStartBattle = async () => {
    if (!canRun || runningRef.current || ownerGeneration === undefined) return;
    const requestGeneration = ownerGeneration;
    if (getDemoRoleSession("operator")?.generation !== requestGeneration) {
      onCloseRef.current();
      return;
    }
    runningRef.current = true;
    const epoch = ++runEpochRef.current;
    runAbortRef.current?.abort();
    const controller = new AbortController();
    runAbortRef.current = controller;

    const isRunOwned = () =>
      mountedRef.current &&
      !controller.signal.aborted &&
      runEpochRef.current === epoch &&
      getDemoRoleSession("operator")?.generation === requestGeneration;

    setRunning(true);
    setRunError(null);
    setResult(null);
    setPlaying(false);
    setMinuteIndex(0);
    setShowKpiModal(false);

    try {
      const validated = await executeBattleRun(
        {
          scenario_id: scenarioId,
          left_policy_id: leftPolicyId,
          right_policy_id: rightPolicyId,
        },
        controller.signal,
      );
      if (!isRunOwned()) return;
      setResult(validated);
      setMinuteIndex(0);
      setPlaying(false);
    } catch (err: unknown) {
      if (!isRunOwned()) return;
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        clearDemoRoleIfCurrent("operator", requestGeneration);
        onCloseRef.current();
        return;
      }
      setRunError(err instanceof Error ? err.message : "Thực thi Battle thất bại.");
    } finally {
      if (runEpochRef.current === epoch) {
        runningRef.current = false;
        if (mountedRef.current && getDemoRoleSession("operator")?.generation === requestGeneration) {
          setRunning(false);
        }
      }
    }
  };

  const handleClose = () => {
    catalogEpochRef.current += 1;
    catalogAbortRef.current?.abort();
    runEpochRef.current += 1;
    runAbortRef.current?.abort();
    runningRef.current = false;
    setPlaying(false);
    setShowKpiModal(false);
    setResult(null);
    setMinuteIndex(0);
    onClose();
  };

  const handleBackToConfig = () => {
    setPlaying(false);
    setShowKpiModal(false);
    setResult(null);
    setMinuteIndex(0);
    setRunError(null);
  };

  const leftFrame = result ? result.bundle.left.frames[Math.min(minuteIndex, maxMinute)] : null;
  const rightFrame = result ? result.bundle.right.frames[Math.min(minuteIndex, maxMinute)] : null;
  const tariffBand = leftFrame?.tariffBand ? formatTariffBand(leftFrame.tariffBand) : null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Battle Mode — Đối chứng thuật toán độc lập"
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm"
    >
      <div className="flex h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-white/20 bg-[#0d151c] text-[#eef3f5] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-white/10 px-5 py-3">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-[11px] font-bold tracking-wider uppercase">
              <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-200">Battle mô phỏng độc lập</span>
              <span className="rounded bg-white/10 px-2 py-0.5 font-mono text-slate-200">
                Profile {result?.bundle.stationProfileId ?? stationProfileId}
              </span>
              {result && (
                <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-200">
                  {nameOf(result.bundle.left.provenance.policyId)} vs {nameOf(result.bundle.right.provenance.policyId)}
                </span>
              )}
            </div>
            <h2 className="mt-0.5 text-base font-bold text-white">
              {result
                ? `${result.bundle.scenarioName} — ${nameOf(result.bundle.left.provenance.policyId)} vs ${nameOf(result.bundle.right.provenance.policyId)}`
                : "Battle Mode — Chọn kịch bản & 2 Policy đối chứng"}
            </h2>
          </div>
          <div className="flex items-center gap-2">
            {result && (
              <button
                type="button"
                onClick={handleBackToConfig}
                className="rounded-lg bg-white/10 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-white/20"
              >
                ↻ Chọn lại
              </button>
            )}
            <button
              type="button"
              onClick={handleClose}
              className="rounded-lg bg-white/10 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/20"
            >
              Đóng ×
            </button>
          </div>
        </div>

        {/* Body */}
        {!sessionValid ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <div role="alert" className="max-w-md rounded-xl border border-rose-400/40 bg-rose-950/70 p-4 text-sm text-rose-100">
              Phiên Ban quản lý (Operator) không còn hiệu lực hoặc đã được thay thế. Hãy đóng popup và mở lại Battle Mode từ phiên Live đã xác minh.
            </div>
          </div>
        ) : !result ? (
          /* Configuration & Execution Stage */
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <div className="rounded-xl border border-sky-400/30 bg-sky-500/10 p-3 text-xs text-sky-100">
              Battle chạy hai simulator mới, tách biệt hoàn toàn khỏi Primary Live Runtime (không ảnh hưởng DB Live, booking cư dân, WebSocket hay đồng hồ Live). Không có AI chatbot, AI-1, AI-4 hay thao tác sửa tải thủ công.
            </div>

            {catalogError && (
              <div role="alert" className="rounded-xl border border-rose-400/40 bg-rose-950/70 p-3 text-xs text-rose-100">
                Lỗi nạp danh mục Battle: {catalogError}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <label className="flex flex-col gap-1.5 text-xs">
                <span className="font-semibold text-slate-300">Kịch bản Battle (Catalog)</span>
                <select
                  aria-label="Kịch bản Battle"
                  disabled={catalogLoading || running || scenarios.length === 0}
                  value={scenarioId}
                  onChange={(e) => setScenarioId(e.target.value)}
                  className="rounded-lg border border-white/20 bg-[#14202a] px-3 py-2 text-xs text-white disabled:opacity-50"
                >
                  {scenarios.length === 0 ? (
                    <option value="">{catalogLoading ? "Đang tải kịch bản…" : "Không có kịch bản Battle"}</option>
                  ) : (
                    scenarios.map((sc) => (
                      <option key={sc.scenario_id} value={sc.scenario_id}>
                        {sc.name} ({sc.scenario_id})
                      </option>
                    ))
                  )}
                </select>
              </label>

              <label className="flex flex-col gap-1.5 text-xs">
                <span className="font-semibold text-amber-300">Policy bên trái (A)</span>
                <select
                  aria-label="Policy bên trái"
                  disabled={catalogLoading || running || policies.length === 0}
                  value={leftPolicyId}
                  onChange={(e) => setLeftPolicyId(e.target.value)}
                  className="rounded-lg border border-white/20 bg-[#14202a] px-3 py-2 text-xs text-white disabled:opacity-50"
                >
                  {policies.map((p) => (
                    <option key={p.policy_id} value={p.policy_id}>
                      {policyDisplayName(p)}{p.primary ? " · Live" : ""}
                    </option>
                  ))}
                </select>
                <PolicyComponents policy={policies.find((p) => p.policy_id === leftPolicyId)} testId="battle-left-components" />
              </label>

              <label className="flex flex-col gap-1.5 text-xs">
                <span className="font-semibold text-emerald-300">Policy bên phải (B)</span>
                <select
                  aria-label="Policy bên phải"
                  disabled={catalogLoading || running || policies.length === 0}
                  value={rightPolicyId}
                  onChange={(e) => setRightPolicyId(e.target.value)}
                  className="rounded-lg border border-white/20 bg-[#14202a] px-3 py-2 text-xs text-white disabled:opacity-50"
                >
                  {policies.map((p) => (
                    <option key={p.policy_id} value={p.policy_id}>
                      {policyDisplayName(p)}{p.primary ? " · Live" : ""}
                    </option>
                  ))}
                </select>
                <PolicyComponents policy={policies.find((p) => p.policy_id === rightPolicyId)} testId="battle-right-components" />
              </label>
            </div>

            {samePolicies && (
              <div role="alert" className="rounded-lg border border-amber-400/40 bg-amber-500/15 px-3 py-2 text-xs text-amber-100">
                Hãy chọn hai policy khác nhau để đối chứng.
              </div>
            )}

            {selectedScenario && (
              <div className="rounded-xl border border-white/15 bg-white/5 p-4 text-xs">
                <div className="font-bold text-white">{selectedScenario.name}</div>
                {selectedScenario.description && <p className="mt-1 text-slate-300">{selectedScenario.description}</p>}
                <div className="mt-2 flex flex-wrap gap-3 font-mono text-[11px] text-slate-300">
                  <span>Thời lượng: {selectedScenario.duration_hours}h</span>
                  <span>Số xe nền: {selectedScenario.n_vehicles}</span>
                  <span>Trần nguồn: {selectedScenario.power_limit_kw} kW</span>
                  <span>Seed: {selectedScenario.seed}</span>
                  <span>Sự cố định sẵn: {selectedScenario.incidents?.length ?? 0}</span>
                </div>
              </div>
            )}

            {running && (
              <div role="status" className="rounded-xl border border-emerald-400/35 bg-emerald-500/10 p-4 text-xs text-emerald-100">
                ⏳ Đang thực thi hai lượt mô phỏng mới ({nameOf(leftPolicyId)} vs {nameOf(rightPolicyId)}) trên cùng kịch bản và workload… Bạn có thể đóng popup nếu không muốn chờ (lưu ý: tác vụ backend đã nhận vẫn sẽ tự hoàn tất an toàn mà không làm thay đổi Primary Live).
              </div>
            )}

            {runError && (
              <div role="alert" className="rounded-xl border border-rose-400/40 bg-rose-950/70 p-4 text-xs text-rose-100">
                Không thể thực thi Battle: {runError}
              </div>
            )}

            <div className="mt-auto flex items-center justify-end gap-2 border-t border-white/10 pt-4">
              <button
                type="button"
                onClick={handleClose}
                className="rounded-lg bg-white/10 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-white/20"
              >
                Đóng
              </button>
              <button
                type="button"
                disabled={!canRun}
                onClick={() => void handleStartBattle()}
                className="rounded-lg bg-emerald-500 px-5 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-45"
              >
                {running ? "Đang tính Battle…" : "⚔️ Bắt đầu Battle"}
              </button>
            </div>
          </div>
        ) : (
          /* Synchronized Dual-3D Result Stage */
          <div className="flex min-h-0 flex-1 flex-col">
            {/* Side-by-side policy headers & live frame metrics */}
            <div className="grid grid-cols-2 gap-3 border-b border-white/10 bg-white/[0.03] px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-400/30 bg-amber-500/10 px-3 py-1.5">
                <div>
                  <span className="font-bold text-amber-300">
                    Trái: {nameOf(result.bundle.left.provenance.policyId)}
                  </span>
                </div>
                {leftFrame && (
                  <div data-testid="battle-left-metrics" className="flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[11px] text-slate-100">
                    <span>
                      {leftFrame.gridInputKw.toFixed(1)}/{leftFrame.gridInputLimitKw} kW
                    </span>
                    <span>· Đang sạc: {countActiveCharging(leftFrame)}</span>
                    <span>· Đang cắm: {countConnected(leftFrame)}</span>
                    <span>· Đang chờ: {leftFrame.queueBookingIds.length}</span>
                    <span>· Chi phí tích lũy: {fmtFrameCost(leftFrame.cumulativeCostVnd)}</span>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-400/30 bg-emerald-500/10 px-3 py-1.5">
                <div>
                  <span className="font-bold text-emerald-300">
                    Phải: {nameOf(result.bundle.right.provenance.policyId)}
                  </span>
                </div>
                {rightFrame && (
                  <div data-testid="battle-right-metrics" className="flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[11px] text-slate-100">
                    <span>
                      {rightFrame.gridInputKw.toFixed(1)}/{rightFrame.gridInputLimitKw} kW
                    </span>
                    <span>· Đang sạc: {countActiveCharging(rightFrame)}</span>
                    <span>· Đang cắm: {countConnected(rightFrame)}</span>
                    <span>· Đang chờ: {rightFrame.queueBookingIds.length}</span>
                    <span>· Chi phí tích lũy: {fmtFrameCost(rightFrame.cumulativeCostVnd)}</span>
                  </div>
                )}
              </div>
            </div>

            {/* Dual 3D Viewport */}
            <div className="relative min-h-[280px] flex-1 bg-[#0a1015]">
              {leftFrame && rightFrame && (
                <StationSceneViewport
                  layout={result.layout}
                  left={leftFrame}
                  right={rightFrame}
                  mode="battle"
                  showControls={false}
                />
              )}
            </div>

            {/* Synchronized Playback Controls & KPI Summary */}
            <div className="flex flex-col gap-2 border-t border-white/10 bg-[#101820] px-4 py-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      if (minuteIndex >= maxMinute) setMinuteIndex(0);
                      setPlaying((p) => !p);
                    }}
                    className="rounded-lg bg-emerald-500 px-3 py-1 font-bold text-slate-950 hover:bg-emerald-400"
                  >
                    {playing ? "⏸ Tạm dừng" : "▶ Phát"}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setPlaying(false);
                      setMinuteIndex(0);
                    }}
                    className="rounded-lg bg-white/10 px-2.5 py-1 font-semibold hover:bg-white/20"
                  >
                    ⏮ Đầu
                  </button>
                  <label className="flex items-center gap-1 text-[11px] text-slate-300" title="1x = 1 phút mô phỏng mỗi giây thực">
                    Tốc độ (phút/giây):
                    <select
                      aria-label="Tốc độ phát Battle"
                      value={speed}
                      onChange={(e) => setSpeed(Number(e.target.value) as (typeof SPEED_OPTIONS)[number])}
                      className="rounded bg-[#1a2632] px-2 py-1 text-white"
                    >
                      {SPEED_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}x ({opt}p/s)
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-3 font-mono text-[11px]">
                  <span data-testid="battle-clock-readout" className="font-bold text-white">
                    {leftFrame ? formatStationClock(leftFrame.stationNowIso, leftFrame.timezone) : "--:--"} (phút{" "}
                    {minuteIndex}/{maxMinute})
                  </span>
                  {tariffBand && (
                    <span className="rounded bg-white/10 px-2 py-0.5 font-sans text-slate-200">{tariffBand.label}</span>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowKpiModal(true)}
                    className="rounded-lg bg-sky-500/25 px-3 py-1 font-sans font-bold text-sky-100 hover:bg-sky-500/40"
                  >
                    📊 Bảng KPI MT1–MT6
                  </button>
                </div>
              </div>

              <input
                type="range"
                aria-label="Thanh tua thời gian Battle"
                min={0}
                max={maxMinute}
                value={minuteIndex}
                onChange={(e) => {
                  setPlaying(false);
                  setMinuteIndex(Number(e.target.value));
                }}
                className="w-full accent-emerald-400"
              />

              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-300">
                <span>
                  Provenance chung: seed <b>{result.bundle.seed}</b> · workloadHash{" "}
                  <code className="text-sky-300">{result.bundle.left.provenance.workloadHash.slice(0, 12)}…</code> · sự
                  cố {result.bundle.left.provenance.incidents.applied}/{result.bundle.left.provenance.incidents.planned}
                </span>
                <span className="font-mono">
                  Cuối lượt — MT1: {(result.bundle.left.finalKpis.onTimeRate * 100).toFixed(1)}% vs{" "}
                  {(result.bundle.right.finalKpis.onTimeRate * 100).toFixed(1)}% · Chi phí cuối lượt (MT3):{" "}
                  {fmtVnd(result.bundle.left.finalKpis.energyCostVnd)} vs{" "}
                  {fmtVnd(result.bundle.right.finalKpis.energyCostVnd)} · Vi phạm:{" "}
                  {result.bundle.left.finalKpis.powerLimitViolations} vs{" "}
                  {result.bundle.right.finalKpis.powerLimitViolations}
                </span>
              </div>
            </div>
          </div>
        )}
      </div>

      {showKpiModal && result && sessionValid && (
        <BattleKpiModal bundle={result.bundle} policyName={nameOf} onClose={() => setShowKpiModal(false)} />
      )}
    </div>
  );
}
