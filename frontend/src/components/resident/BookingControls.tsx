"use client";

/**
 * Các điều khiển chọn trực quan cho màn Đặt lịch (/resident/book):
 * - BatteryBarSlider: thanh pin vuông cố định thang 0–100%, kéo mượt bằng chuột/chạm.
 * - AndroidTimePicker: đồng hồ trượt kiểu Android Clock (kéo lên/xuống trên Giờ và Phút + khung giá điện).
 */
import { useEffect, useRef, useState } from "react";

import type { components } from "@/lib/api/schema";
import { formatVnd } from "@/lib/format";
import { getStationLocalParts } from "@/lib/stationClock";

export type ClockSlot = {
  hour: number;
  minute: number;
  dayOffset: 0 | 1; // 0 = hôm nay, 1 = ngày mai
};

const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 }, (_, i) => i); // 00..59 (chính xác từng phút)
const MAX_TOTAL_MINUTES = 47 * 60 + 59; // 23:59 ngày mai

export function nowRoundedMinutes(stationNowIso?: string | null): number {
  if (stationNowIso) {
    const { totalMinutesInDay } = getStationLocalParts(stationNowIso);
    return Math.ceil(totalMinutesInDay / 5) * 5;
  }
  const now = new Date();
  const raw = now.getHours() * 60 + now.getMinutes();
  return Math.ceil(raw / 5) * 5;
}

export function slotToTotal(slot: ClockSlot): number {
  return slot.dayOffset * 24 * 60 + slot.hour * 60 + slot.minute;
}

export function slotFromTotal(total: number): ClockSlot {
  const clamped = Math.max(0, Math.min(MAX_TOTAL_MINUTES, Math.round(total)));
  const dayOffset: 0 | 1 = clamped >= 24 * 60 ? 1 : 0;
  const rem = clamped - dayOffset * 24 * 60;
  return {
    hour: Math.floor(rem / 60),
    minute: rem % 60,
    dayOffset,
  };
}

/** Chuyển ClockSlot (giờ trạm, mặc định +07:00) sang chuỗi ISO 8601 gửi backend. */
export function slotToIso(slot: ClockSlot, stationNowIso?: string | null): string {
  const { ymd, offset } = getStationLocalParts(stationNowIso, slot.dayOffset);
  const hh = String(slot.hour).padStart(2, "0");
  const mm = String(slot.minute).padStart(2, "0");
  return `${ymd}T${hh}:${mm}:00${offset}`;
}

type TariffQuote = components["schemas"]["TariffQuote"];

function tariffBadge(quote?: TariffQuote): { label: string; tone: "good" | "bad" | "neutral" } {
  if (!quote) return { label: "Chưa có biểu giá", tone: "neutral" };
  const band = quote.period === "off_peak" ? "Thấp điểm" : quote.period === "peak" ? "Cao điểm" : "Bình thường";
  const day = quote.weekday === 7 ? "CN" : `T${quote.weekday + 1}`;
  return {
    label: `${day} · ${band} · ${formatVnd(quote.price_vnd_per_kwh)}/kWh (chưa VAT)`,
    tone: quote.period === "off_peak" ? "good" : quote.period === "peak" ? "bad" : "neutral",
  };
}

/** Thanh kéo pin dạng khối vuông mô phỏng thanh pin EV (thang cố định 0–100%). */
export function BatteryBarSlider({
  label,
  value,
  minAllowed,
  maxAllowed,
  baseFillPercent,
  fillColor,
  onChange,
  presets,
}: {
  label: string;
  value: number;
  minAllowed: number;
  maxAllowed: number;
  baseFillPercent?: number;
  fillColor: string;
  onChange: (next: number) => void;
  presets?: number[];
}) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  function updateFromClientX(clientX: number) {
    const el = trackRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const rawPct = Math.round(ratio * 100);
    const clamped = Math.max(minAllowed, Math.min(maxAllowed, rawPct));
    onChange(clamped);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.88rem", fontWeight: 600 }}>{label}</span>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {presets?.map((preset) => (
            <button
              key={preset}
              type="button"
              disabled={preset < minAllowed}
              className={`btn small ${value === preset ? "btn-primary" : "btn-secondary"}`}
              style={{ padding: "1px 8px", fontSize: "0.75rem" }}
              onClick={() => onChange(preset)}
            >
              {preset}%
            </button>
          ))}
          <strong style={{ minWidth: 42, textAlign: "right", fontSize: "0.98rem" }}>{value}%</strong>
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 3 }}>
        <div
          ref={trackRef}
          role="slider"
          tabIndex={0}
          aria-label={label}
          aria-valuemin={minAllowed}
          aria-valuemax={maxAllowed}
          aria-valuenow={value}
          onPointerDown={(e) => {
            draggingRef.current = true;
            e.currentTarget.setPointerCapture(e.pointerId);
            updateFromClientX(e.clientX);
          }}
          onPointerMove={(e) => {
            if (!draggingRef.current) return;
            updateFromClientX(e.clientX);
          }}
          onPointerUp={(e) => {
            draggingRef.current = false;
            if (e.currentTarget.hasPointerCapture(e.pointerId)) {
              e.currentTarget.releasePointerCapture(e.pointerId);
            }
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight" || e.key === "ArrowUp") {
              e.preventDefault();
              onChange(Math.min(maxAllowed, value + 1));
            } else if (e.key === "ArrowLeft" || e.key === "ArrowDown") {
              e.preventDefault();
              onChange(Math.max(minAllowed, value - 1));
            }
          }}
          style={{
            position: "relative",
            flex: 1,
            height: 32,
            borderRadius: 6,
            border: "2px solid var(--ink-2, #374151)",
            background: "var(--surface, #fff)",
            overflow: "hidden",
            cursor: "ew-resize",
            touchAction: "none",
            userSelect: "none",
          }}
        >
          {baseFillPercent !== undefined && baseFillPercent > 0 ? (
            <div
              style={{
                position: "absolute",
                top: 0,
                left: 0,
                bottom: 0,
                width: `${baseFillPercent}%`,
                background: "rgba(20, 83, 45, 0.28)",
                borderRight: "2px dashed rgba(20, 83, 45, 0.65)",
                pointerEvents: "none",
              }}
            />
          ) : null}

          <div
            style={{
              position: "absolute",
              top: 0,
              left: baseFillPercent !== undefined ? `${baseFillPercent}%` : 0,
              bottom: 0,
              width: `${Math.max(0, value - (baseFillPercent ?? 0))}%`,
              background: fillColor,
              pointerEvents: "none",
            }}
          />

          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "grid",
              gridTemplateColumns: "repeat(10, 1fr)",
              pointerEvents: "none",
            }}
          >
            {Array.from({ length: 10 }, (_, i) => (
              <div key={i} style={{ borderRight: i < 9 ? "1px solid rgba(255,255,255,0.4)" : "none" }} />
            ))}
          </div>

          <div
            style={{
              position: "absolute",
              top: 2,
              bottom: 2,
              left: `calc(${value}% - 5px)`,
              width: 10,
              borderRadius: 3,
              background: "#fff",
              border: "2px solid var(--brand, #14532d)",
              boxShadow: "0 1px 3px rgba(0,0,0,0.28)",
              pointerEvents: "none",
            }}
          />
        </div>

        <div
          style={{
            width: 5,
            height: 15,
            borderRadius: "0 3px 3px 0",
            background: "var(--ink-2, #374151)",
          }}
        />
      </div>
    </div>
  );
}

/**
 * Bình pin đứng mô phỏng xe điện (tối ưu cho khung điện thoại ~340–420px):
 * - Kéo vuốt lên/xuống trực tiếp trên thân bình pin (touch/mouse).
 * - Nắp pin + vạch giới hạn 80% bảo vệ pin.
 * - Bộ nút stepper ±5% hoặc chạm vào số để nhập trực tiếp.
 */
function VerticalBatteryCylinder({
  label,
  value,
  minAllowed,
  maxAllowed,
  baseFillPercent,
  isTarget = false,
  theme = "light",
  onChange,
}: {
  label: string;
  value: number;
  minAllowed: number;
  maxAllowed: number;
  baseFillPercent?: number;
  isTarget?: boolean;
  theme?: "light" | "dark";
  onChange: (next: number) => void;
}) {
  const isDark = theme === "dark";
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [editValue, setEditValue] = useState<string | null>(null);

  // Lăn con lăn chuột trực tiếp trên bình pin để tăng/giảm % pin mượt như đồng hồ (non-passive để không cuộn trang).
  useEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const onNativeWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const step = e.shiftKey ? 5 : 1;
      const delta = e.deltaY < 0 ? step : -step;
      const next = Math.max(minAllowed, Math.min(maxAllowed, value + delta));
      if (next !== value) onChange(next);
    };
    el.addEventListener("wheel", onNativeWheel, { passive: false });
    return () => el.removeEventListener("wheel", onNativeWheel);
  }, [value, minAllowed, maxAllowed, onChange]);

  function updateFromClientY(clientY: number) {
    const el = bodyRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.height <= 0) return;
    const ratio = Math.max(0, Math.min(1, (rect.bottom - clientY) / rect.height));
    const rawPct = Math.round(ratio * 100);
    const clamped = Math.max(minAllowed, Math.min(maxAllowed, rawPct));
    onChange(clamped);
  }

  const fillColor = isTarget
    ? isDark
      ? "#10b981"
      : "#15803d"
    : value <= 20
      ? isDark
        ? "#ef4444"
        : "#dc2626"
      : value <= 45
        ? isDark
          ? "#f59e0b"
          : "#d97706"
        : isDark
          ? "#10b981"
          : "#16a34a";

  function commitEdit() {
    if (editValue !== null) {
      const parsed = Number.parseInt(editValue, 10);
      if (!Number.isNaN(parsed)) {
        onChange(Math.max(minAllowed, Math.min(maxAllowed, parsed)));
      }
    }
    setEditValue(null);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 8, minWidth: 0 }}>
      <span
        style={{
          fontSize: "0.78rem",
          fontWeight: 700,
          color: isDark ? "#f1f5f9" : "var(--deep, #163d34)",
          minHeight: 18,
          whiteSpace: "nowrap",
        }}
      >
        {label}
      </span>

      <div style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
        {/* Nắp cọc pin */}
        <div
          style={{
            width: 26,
            height: 5,
            borderRadius: "4px 4px 0 0",
            background: isDark ? "rgba(226, 232, 240, 0.55)" : "var(--deep, #163d34)",
            opacity: isDark ? 1 : 0.75,
            marginBottom: 2,
          }}
        />

        {/* Thân bình pin đứng */}
        <div
          ref={bodyRef}
          role="slider"
          tabIndex={0}
          aria-label={label}
          aria-valuemin={minAllowed}
          aria-valuemax={maxAllowed}
          aria-valuenow={value}
          aria-valuetext={`${value}%`}
          title="Kéo lên/xuống hoặc lăn chuột để chỉnh % pin"
          onPointerDown={(e) => {
            setIsDragging(true);
            try {
              e.currentTarget.setPointerCapture?.(e.pointerId);
            } catch {
              /* ignore synthetic pointer capture errors */
            }
            updateFromClientY(e.clientY);
          }}
          onPointerMove={(e) => {
            if (!isDragging) return;
            updateFromClientY(e.clientY);
          }}
          onPointerUp={(e) => {
            setIsDragging(false);
            if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
              e.currentTarget.releasePointerCapture(e.pointerId);
            }
          }}
          onPointerCancel={(e) => {
            setIsDragging(false);
            if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
              e.currentTarget.releasePointerCapture(e.pointerId);
            }
          }}
          onLostPointerCapture={() => {
            setIsDragging(false);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowUp" || e.key === "ArrowRight") {
              e.preventDefault();
              onChange(Math.min(maxAllowed, value + 1));
            } else if (e.key === "ArrowDown" || e.key === "ArrowLeft") {
              e.preventDefault();
              onChange(Math.max(minAllowed, value - 1));
            } else if (e.key === "PageUp") {
              e.preventDefault();
              onChange(Math.min(maxAllowed, value + 5));
            } else if (e.key === "PageDown") {
              e.preventDefault();
              onChange(Math.max(minAllowed, value - 5));
            }
          }}
          style={{
            position: "relative",
            width: 66,
            height: 126,
            borderRadius: 12,
            border: isDark ? "2px solid rgba(255, 255, 255, 0.22)" : "2px solid #cbd5e1",
            background: isDark ? "rgba(0, 0, 0, 0.35)" : "#ffffff",
            overflow: "hidden",
            cursor: "ns-resize",
            userSelect: "none",
            touchAction: "none",
            boxShadow: isDark ? "inset 0 2px 6px rgba(0,0,0,0.45)" : "inset 0 2px 4px rgba(0,0,0,0.06)",
          }}
        >
          {/* Mức pin cơ sở (cho bình pin mục tiêu) */}
          {baseFillPercent !== undefined && baseFillPercent > 0 ? (
            <div
              style={{
                position: "absolute",
                left: 0,
                right: 0,
                bottom: 0,
                height: `${baseFillPercent}%`,
                background: isDark ? "rgba(16, 185, 129, 0.22)" : "rgba(22, 101, 78, 0.16)",
                borderTop: isDark ? "1.5px dashed rgba(110, 231, 183, 0.8)" : "1.5px dashed #166534",
                pointerEvents: "none",
              }}
            />
          ) : null}

          {/* Phần pin nạp thêm */}
          <div
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              bottom: baseFillPercent !== undefined ? `${baseFillPercent}%` : 0,
              height: `${baseFillPercent !== undefined ? Math.max(0, value - baseFillPercent) : value}%`,
              background: fillColor,
              pointerEvents: "none",
              transition: isDragging ? "none" : "height 0.15s ease-out",
            }}
          />

          {/* Vạch mốc 80% sạc nhanh khuyến nghị */}
          {isTarget ? (
            <div
              style={{
                position: "absolute",
                left: 0,
                right: 0,
                bottom: "80%",
                borderTop: isDark ? "1.5px dashed rgba(248, 250, 252, 0.7)" : "1.5px dashed #0f172a",
                opacity: isDark ? 0.9 : 0.65,
                pointerEvents: "none",
              }}
            >
              <span
                style={{
                  position: "absolute",
                  right: 3,
                  top: -13,
                  fontSize: 9.5,
                  fontWeight: 700,
                  color: isDark ? "#f8fafc" : "#0f172a",
                  background: isDark ? "rgba(15, 23, 30, 0.9)" : "rgba(255, 255, 255, 0.9)",
                  padding: "0 3px",
                  borderRadius: 3,
                }}
              >
                80%
              </span>
            </div>
          ) : null}

          {/* Vạch chỉ thị mức pin */}
          <div
            style={{
              position: "absolute",
              left: 4,
              right: 4,
              bottom: `calc(${value}% - 3px)`,
              height: 5,
              borderRadius: 3,
              background: "#ffffff",
              border: "1.5px solid #0f172a",
              boxShadow: "0 1px 3px rgba(0,0,0,0.45)",
              pointerEvents: "none",
            }}
          />
        </div>
      </div>

      {/* Stepper điều khiển dưới bình pin (tối ưu gọn cho màn hình điện thoại) */}
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          background: isDark ? "rgba(0, 0, 0, 0.35)" : "#ffffff",
          borderRadius: 10,
          padding: 2,
          gap: 2,
          boxShadow: isDark ? "none" : "0 1px 4px rgba(15, 23, 42, 0.08)",
          border: isDark ? "1px solid rgba(255, 255, 255, 0.16)" : "1.5px solid #e2e8f0",
          maxWidth: "100%",
        }}
      >
        <button
          type="button"
          aria-label={`Giảm ${label}`}
          onClick={() => onChange(Math.max(minAllowed, value - 5))}
          disabled={value <= minAllowed}
          style={{
            width: 24,
            height: 24,
            border: 0,
            borderRadius: 6,
            background: isDark
              ? value <= minAllowed
                ? "rgba(255,255,255,0.03)"
                : "rgba(255,255,255,0.12)"
              : value <= minAllowed
                ? "#f8fafc"
                : "#f1f5f9",
            color: isDark
              ? value <= minAllowed
                ? "#475569"
                : "#f8fafc"
              : value <= minAllowed
                ? "#94a3b8"
                : "var(--deep, #163d34)",
            fontWeight: 700,
            fontSize: 14,
            lineHeight: 1,
            cursor: value <= minAllowed ? "not-allowed" : "pointer",
          }}
        >
          −
        </button>

        {editValue !== null ? (
          <input
            type="number"
            aria-label={`Nhập ${label}`}
            value={editValue}
            onChange={(e) => setEditValue(e.target.value)}
            onBlur={commitEdit}
            onKeyDown={(e) => {
              if (e.key === "Enter") commitEdit();
            }}
            autoFocus
            style={{
              width: 38,
              height: 24,
              textAlign: "center",
              border: "1.5px solid #10b981",
              borderRadius: 6,
              background: isDark ? "#0f171e" : "#ffffff",
              color: isDark ? "#ffffff" : "#0f172a",
              fontWeight: 700,
              fontSize: "0.8rem",
              outline: "none",
            }}
          />
        ) : (
          <button
            type="button"
            title="Nhấn để nhập trực tiếp"
            onClick={() => setEditValue(String(value))}
            style={{
              minWidth: 38,
              height: 24,
              border: 0,
              background: "transparent",
              color: isDark ? "#ffffff" : "#0f172a",
              fontWeight: 700,
              fontSize: "0.82rem",
              cursor: "pointer",
              padding: "0 2px",
            }}
          >
            {value}%
          </button>
        )}

        <button
          type="button"
          aria-label={`Tăng ${label}`}
          onClick={() => onChange(Math.min(maxAllowed, value + 5))}
          disabled={value >= maxAllowed}
          style={{
            width: 24,
            height: 24,
            border: 0,
            borderRadius: 6,
            background: isDark
              ? value >= maxAllowed
                ? "rgba(255,255,255,0.03)"
                : "rgba(255,255,255,0.12)"
              : value >= maxAllowed
                ? "#f8fafc"
                : "#f1f5f9",
            color: isDark
              ? value >= maxAllowed
                ? "#475569"
                : "#f8fafc"
              : value >= maxAllowed
                ? "#94a3b8"
                : "var(--deep, #163d34)",
            fontWeight: 700,
            fontSize: 14,
            lineHeight: 1,
            cursor: value >= maxAllowed ? "not-allowed" : "pointer",
          }}
        >
          +
        </button>
      </div>
    </div>
  );
}

/**
 * Cụm Cặp pin đứng hoàn chỉnh (VerticalBatteryPair) thiết kế gọn cho bảng điện thoại (~340–420px):
 * - Bình pin hiện tại (trái), huy hiệu delta %/km/kWh (giữa), bình pin mục tiêu có vạch 80% (phải).
 * - Không bao giờ tràn ngang nhờ lưới minmax(0, 1fr) auto minmax(0, 1fr) và stepper thu gọn.
 */
export function VerticalBatteryPair({
  socNow,
  socTarget,
  minTarget,
  batteryCapacityKwh,
  estimatedBatteryKwh,
  theme = "light",
  onSocNowChange,
  onSocTargetChange,
}: {
  socNow: number;
  socTarget: number;
  minTarget: number;
  batteryCapacityKwh?: number;
  estimatedBatteryKwh?: number | null;
  theme?: "light" | "dark";
  onSocNowChange: (val: number) => void;
  onSocTargetChange: (val: number) => void;
}) {
  const isDark = theme === "dark";
  const deltaPct = Math.max(0, socTarget - socNow);
  const deltaKwh =
    typeof estimatedBatteryKwh === "number" && Number.isFinite(estimatedBatteryKwh)
      ? estimatedBatteryKwh
      : batteryCapacityKwh
        ? (deltaPct / 100) * batteryCapacityKwh
        : null;
  // Ước tính tầm xe điện trung bình ~ 5.5 km/kWh
  const deltaKm = deltaKwh !== null ? Math.round(deltaKwh * 5.5) : Math.round(deltaPct * 3.2);

  return (
    <div
      data-testid="vertical-battery-pair"
      style={{
        width: "100%",
        maxWidth: "100%",
        boxSizing: "border-box",
        overflow: "hidden",
        background: isDark ? "rgba(0, 0, 0, 0.22)" : "rgba(22, 61, 52, 0.04)",
        borderRadius: 12,
        border: isDark ? "1px solid rgba(255, 255, 255, 0.08)" : "1px solid rgba(22, 61, 52, 0.12)",
        padding: "12px 8px",
      }}
    >
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) auto minmax(0, 1fr)",
          alignItems: "center",
          gap: 6,
          width: "100%",
        }}
      >
        <VerticalBatteryCylinder
          label="Pin hiện tại"
          value={socNow}
          minAllowed={0}
          maxAllowed={95}
          theme={theme}
          onChange={onSocNowChange}
        />

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 4,
            minWidth: 0,
            maxWidth: 102,
          }}
        >
          <div
            style={{
              background: isDark ? "rgba(16, 185, 129, 0.2)" : "var(--deep, #163d34)",
              border: isDark ? "1px solid rgba(52, 211, 153, 0.4)" : "none",
              color: isDark ? "#6ee7b7" : "var(--amber, #ffce70)",
              fontWeight: 700,
              fontSize: "0.74rem",
              padding: "4px 8px",
              borderRadius: 99,
              boxShadow: isDark ? "none" : "0 2px 6px rgba(22, 61, 52, 0.18)",
              whiteSpace: "nowrap",
            }}
          >
            +{deltaPct}% nạp
          </div>
          {deltaKm > 0 ? (
            <span
              style={{
                fontSize: "0.7rem",
                fontWeight: 600,
                color: isDark ? "#a7f3d0" : "#166534",
                background: isDark ? "rgba(16, 185, 129, 0.12)" : "#dcfce7",
                padding: "2px 7px",
                borderRadius: 99,
                whiteSpace: "nowrap",
              }}
            >
              +{deltaKm} km
            </span>
          ) : null}
          {deltaKwh !== null && deltaKwh > 0 ? (
            <span style={{ fontSize: "0.7rem", color: isDark ? "#cbd5e1" : "#475569", fontWeight: 600, whiteSpace: "nowrap" }}>
              ~{deltaKwh.toFixed(1)} kWh
            </span>
          ) : null}
        </div>

        <VerticalBatteryCylinder
          label="Pin mục tiêu"
          value={socTarget}
          minAllowed={minTarget}
          maxAllowed={100}
          baseFillPercent={socNow}
          isTarget
          theme={theme}
          onChange={onSocTargetChange}
        />
      </div>
    </div>
  );
}

/** Cột cuộn kiểu Android Clock: kéo chuột/ngón tay lên xuống, lăn chuột hoặc chạm để nhập số trực tiếp. */
function AndroidClockDrum({
  values,
  selected,
  onSelect,
  ariaLabel,
  theme = "light",
}: {
  values: number[];
  selected: number;
  onSelect: (val: number) => void;
  ariaLabel: string;
  theme?: "light" | "dark";
}) {
  const isDark = theme === "dark";
  const drumRef = useRef<HTMLDivElement | null>(null);
  const dragStartY = useRef<number | null>(null);
  const dragStartIdx = useRef<number>(0);
  const movedRef = useRef(false);
  const [typingValue, setTypingValue] = useState<string | null>(null);
  const stepPx = 22;

  const idx = Math.max(0, values.indexOf(selected));
  const prevVal = values[(idx - 1 + values.length) % values.length];
  const nextVal = values[(idx + 1) % values.length];

  function commitTyping() {
    if (typingValue === null) return;
    const parsed = Number.parseInt(typingValue, 10);
    if (!Number.isNaN(parsed)) {
      const minV = values[0];
      const maxV = values[values.length - 1];
      const clamped = Math.max(minV, Math.min(maxV, parsed));
      let nearest = values[0];
      let bestDist = Math.abs(values[0] - clamped);
      for (const candidate of values) {
        const dist = Math.abs(candidate - clamped);
        if (dist < bestDist) {
          bestDist = dist;
          nearest = candidate;
        }
      }
      onSelect(nearest);
    }
    setTypingValue(null);
  }

  function stepBy(delta: number) {
    const nextIdx = (idx + delta + values.length * 10) % values.length;
    onSelect(values[nextIdx]);
  }

  // Native non-passive wheel listener: React onWheel là passive nên preventDefault bị bỏ qua và cuộn cả trang.
  useEffect(() => {
    const el = drumRef.current;
    if (!el) return;
    const onNativeWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const delta = e.deltaY > 0 ? 1 : -1;
      const nextIdx = (idx + delta + values.length * 10) % values.length;
      onSelect(values[nextIdx]);
    };
    el.addEventListener("wheel", onNativeWheel, { passive: false });
    return () => el.removeEventListener("wheel", onNativeWheel);
  }, [idx, values, onSelect]);

  return (
    <div
      ref={drumRef}
      role="spinbutton"
      tabIndex={0}
      aria-label={ariaLabel}
      aria-valuenow={selected}
      onPointerDown={(e) => {
        dragStartY.current = e.clientY;
        dragStartIdx.current = idx;
        movedRef.current = false;
        try {
          e.currentTarget.setPointerCapture?.(e.pointerId);
        } catch {
          /* ignore synthetic pointer capture errors */
        }
      }}
      onPointerMove={(e) => {
        if (dragStartY.current === null) return;
        const dy = dragStartY.current - e.clientY;
        const steps = Math.trunc(dy / stepPx);
        if (steps !== 0) {
          movedRef.current = true;
          const targetIdx = (dragStartIdx.current + steps + values.length * 100) % values.length;
          if (values[targetIdx] !== selected) {
            onSelect(values[targetIdx]);
          }
        }
      }}
      onPointerUp={(e) => {
        dragStartY.current = null;
        if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      }}
      onPointerCancel={(e) => {
        dragStartY.current = null;
        if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      }}
      onLostPointerCapture={() => {
        dragStartY.current = null;
      }}
      onBlur={() => {
        dragStartY.current = null;
      }}
      onKeyDown={(e) => {
        if (e.key === "ArrowUp") {
          e.preventDefault();
          stepBy(1);
        } else if (e.key === "ArrowDown") {
          e.preventDefault();
          stepBy(-1);
        }
      }}
      style={{
        width: 58,
        borderRadius: 8,
        border: isDark ? "1px solid rgba(255, 255, 255, 0.16)" : "1px solid var(--line, #cbd5e1)",
        background: isDark ? "rgba(0, 0, 0, 0.35)" : "var(--surface, #fff)",
        overflow: "hidden",
        userSelect: "none",
        touchAction: "none",
        cursor: "ns-resize",
        display: "flex",
        flexDirection: "column",
      }}
      title="Kéo lên/xuống, lăn chuột hoặc chạm để nhập số"
    >
      <div
        onClick={() => {
          if (!movedRef.current) stepBy(-1);
        }}
        style={{
          height: 24,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: "0.8rem",
          color: isDark ? "#94a3b8" : "inherit",
          opacity: isDark ? 0.75 : 0.45,
        }}
      >
        {String(prevVal).padStart(2, "0")}
      </div>
      <div
        onClick={() => {
          if (!movedRef.current && typingValue === null) {
            setTypingValue(String(selected).padStart(2, "0"));
          }
        }}
        title="Nhấn để gõ số trực tiếp hoặc kéo lên/xuống"
        style={{
          height: 32,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: isDark ? "#10b981" : "var(--brand, #14532d)",
          color: isDark ? "#022c22" : "#fff",
          fontWeight: 700,
          fontSize: "1rem",
        }}
      >
        {typingValue !== null ? (
          <input
            type="number"
            value={typingValue}
            onChange={(e) => setTypingValue(e.target.value)}
            onBlur={commitTyping}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") commitTyping();
              if (e.key === "Escape") setTypingValue(null);
            }}
            autoFocus
            style={{
              width: "100%",
              height: "100%",
              textAlign: "center",
              border: 0,
              background: isDark ? "#059669" : "#166534",
              color: "#fff",
              fontWeight: 700,
              fontSize: "0.95rem",
              outline: "none",
            }}
          />
        ) : (
          String(selected).padStart(2, "0")
        )}
      </div>
      <div
        onClick={() => {
          if (!movedRef.current) stepBy(1);
        }}
        style={{
          height: 24,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: "0.8rem",
          color: isDark ? "#94a3b8" : "inherit",
          opacity: isDark ? 0.75 : 0.45,
        }}
      >
        {String(nextVal).padStart(2, "0")}
      </div>
    </div>
  );
}

export function AndroidTimePicker({
  label,
  value,
  minAllowedTotal,
  maxAllowedTotal,
  maxLimitNotice = "Chỉ hỗ trợ đặt trước trong vòng 24 giờ tới.",
  stationNowIso,
  onChange,
  onQuickAdd,
  tariffQuote,
  showTariff = true,
  showQuickAdd = false,
  theme = "light",
}: {
  label: string;
  value: ClockSlot;
  minAllowedTotal: number;
  maxAllowedTotal?: number;
  maxLimitNotice?: string;
  stationNowIso?: string | null;
  onChange: (next: ClockSlot) => void;
  onQuickAdd?: (deltaMinutes: number) => void;
  tariffQuote?: TariffQuote;
  showTariff?: boolean;
  showQuickAdd?: boolean;
  theme?: "light" | "dark";
}) {
  const isDark = theme === "dark";
  const tariff = tariffBadge(tariffQuote);
  const badgeColor = isDark
    ? tariff.tone === "good"
      ? "#a7f3d0"
      : tariff.tone === "bad"
        ? "#fecdd3"
        : "#e2e8f0"
    : tariff.tone === "good"
      ? "#15803d"
      : tariff.tone === "bad"
        ? "#b91c1c"
        : "var(--ink-2, #4b5563)";
  const badgeBg = isDark
    ? tariff.tone === "good"
      ? "rgba(16, 185, 129, 0.16)"
      : tariff.tone === "bad"
        ? "rgba(244, 63, 94, 0.18)"
        : "rgba(255, 255, 255, 0.1)"
    : tariff.tone === "good"
      ? "rgba(21,128,61,0.12)"
      : tariff.tone === "bad"
        ? "rgba(185,28,28,0.12)"
        : "rgba(0,0,0,0.05)";

  const [boundaryNote, setBoundaryNote] = useState<string | null>(null);
  const effectiveMaxTotal = maxAllowedTotal ?? Math.min(MAX_TOTAL_MINUTES, nowRoundedMinutes(stationNowIso) + 24 * 60);

  const todayCandidateTotal = value.hour * 60 + value.minute;
  const tomorrowCandidateTotal = 24 * 60 + value.hour * 60 + value.minute;
  const canToggleToToday = todayCandidateTotal >= minAllowedTotal && todayCandidateTotal <= effectiveMaxTotal;
  const canToggleToTomorrow = tomorrowCandidateTotal >= minAllowedTotal && tomorrowCandidateTotal <= effectiveMaxTotal;
  const canSwitchDay = value.dayOffset === 0 ? canToggleToTomorrow : canToggleToToday;

  function commitTotal(nextTotal: number, note: string | null) {
    setBoundaryNote(note);
    onChange(slotFromTotal(nextTotal));
  }

  function handleToggleDay() {
    if (value.dayOffset === 0 && canToggleToTomorrow) {
      commitTotal(tomorrowCandidateTotal, null);
    } else if (value.dayOffset === 1 && canToggleToToday) {
      commitTotal(todayCandidateTotal, null);
    }
  }

  function handleHourSelect(nextHour: number) {
    const curTotal = value.dayOffset * 24 * 60 + value.hour * 60 + value.minute;
    let deltaHours = nextHour - value.hour;
    if (value.hour === 23 && nextHour === 0) deltaHours = 1;
    else if (value.hour === 0 && nextHour === 23) deltaHours = -1;
    const candidate = curTotal + deltaHours * 60;
    if (candidate < minAllowedTotal) {
      commitTotal(minAllowedTotal, "Không thể chọn sớm hơn mốc bắt đầu.");
      return;
    }
    if (candidate > effectiveMaxTotal) {
      commitTotal(effectiveMaxTotal, maxLimitNotice);
      return;
    }
    commitTotal(candidate, null);
  }

  function handleMinuteSelect(nextMinute: number) {
    const curTotal = value.dayOffset * 24 * 60 + value.hour * 60 + value.minute;
    let delta = nextMinute - value.minute;
    if (value.minute === 59 && nextMinute === 0) delta = 1;
    else if (value.minute === 0 && nextMinute === 59) delta = -1;
    const candidate = curTotal + delta;
    if (candidate < minAllowedTotal) {
      commitTotal(minAllowedTotal, "Không thể chọn sớm hơn mốc bắt đầu.");
      return;
    }
    if (candidate > effectiveMaxTotal) {
      commitTotal(effectiveMaxTotal, maxLimitNotice);
      return;
    }
    commitTotal(candidate, null);
  }

  const { ymd } = getStationLocalParts(stationNowIso, value.dayOffset);
  const ddmm = `${ymd.slice(8, 10)}/${ymd.slice(5, 7)}`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, width: "100%", minWidth: 0 }}>
      {/* Tiêu đề cố định 2 dòng: nhãn + huy hiệu ngày (bấm để đổi Hôm nay/Ngày mai), dòng 2 là khung giá điện */}
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
          <span style={{ fontSize: "0.82rem", fontWeight: 700, color: isDark ? "#f8fafc" : "#0f172a" }}>{label}</span>
          <button
            type="button"
            onClick={handleToggleDay}
            disabled={!canSwitchDay}
            title={
              canSwitchDay
                ? `Bấm để chuyển sang ${value.dayOffset === 0 ? "Ngày mai" : "Hôm nay"}`
                : "Trong phạm vi 24 giờ hiện tại chỉ khả dụng ngày này"
            }
            style={{
              fontSize: "0.7rem",
              fontWeight: 600,
              padding: "2px 8px",
              borderRadius: 999,
              border: isDark
                ? value.dayOffset === 1
                  ? "1px solid rgba(251, 191, 36, 0.4)"
                  : "1px solid rgba(255, 255, 255, 0.18)"
                : value.dayOffset === 1
                  ? "1px solid rgba(217,119,6,0.35)"
                  : "1px solid rgba(22,61,52,0.2)",
              color: isDark
                ? value.dayOffset === 1
                  ? "#fde68a"
                  : "#e2e8f0"
                : value.dayOffset === 1
                  ? "#92400e"
                  : "var(--deep, #163d34)",
              background: isDark
                ? value.dayOffset === 1
                  ? "rgba(245, 158, 11, 0.18)"
                  : "rgba(255, 255, 255, 0.08)"
                : value.dayOffset === 1
                  ? "rgba(217,119,6,0.14)"
                  : "rgba(22,61,52,0.06)",
              cursor: canSwitchDay ? "pointer" : "default",
              opacity: canSwitchDay ? 1 : 0.78,
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              whiteSpace: "nowrap",
            }}
          >
            <span>{value.dayOffset === 1 ? `Ngày mai · ${ddmm}` : `Hôm nay · ${ddmm}`}</span>
            {canSwitchDay ? (
              <span aria-hidden="true" style={{ fontSize: "0.68rem", opacity: 0.85 }}>
                ⇄
              </span>
            ) : null}
          </button>
        </div>

        {showTariff ? (
          <span
            style={{
              alignSelf: "flex-start",
              fontSize: "0.71rem",
              fontWeight: 600,
              padding: "2px 8px",
              borderRadius: 999,
              color: badgeColor,
              background: badgeBg,
              maxWidth: "100%",
            }}
          >
            {tariff.label}
          </span>
        ) : null}
      </div>

      <div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 8 }}>
        <AndroidClockDrum
          values={HOURS}
          selected={value.hour}
          onSelect={handleHourSelect}
          ariaLabel={`${label} — giờ`}
          theme={theme}
        />
        <span style={{ fontWeight: 700, fontSize: "1.1rem", color: isDark ? "#f8fafc" : "#0f172a" }}>:</span>
        <AndroidClockDrum
          values={MINUTES}
          selected={value.minute}
          onSelect={handleMinuteSelect}
          ariaLabel={`${label} — phút`}
          theme={theme}
        />
      </div>

      {showQuickAdd && onQuickAdd ? (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", justifyContent: "center" }}>
          {[
            { label: "-1h", delta: -60 },
            { label: "-30'", delta: -30 },
            { label: "+30'", delta: 30 },
            { label: "+1h", delta: 60 },
          ].map((btn) => (
            <button
              key={btn.label}
              type="button"
              onClick={() => onQuickAdd(btn.delta)}
              style={{
                padding: "3px 10px",
                borderRadius: 999,
                border: isDark ? "1px solid rgba(255, 255, 255, 0.16)" : "1px solid #cbd5e1",
                background: isDark ? "rgba(255, 255, 255, 0.08)" : "#f8fafc",
                color: isDark ? "#f1f5f9" : "#0f172a",
                fontWeight: 600,
                fontSize: "0.72rem",
                cursor: "pointer",
              }}
            >
              {btn.label}
            </button>
          ))}
        </div>
      ) : null}

      {boundaryNote ? (
        <div
          role="status"
          data-testid="date-rollover-notice"
          style={{
            fontSize: "0.73rem",
            textAlign: "center",
            padding: "4px 8px",
            borderRadius: 8,
            background: isDark ? "rgba(245, 158, 11, 0.16)" : "rgba(217,119,6,0.12)",
            color: isDark ? "#fde68a" : "#92400e",
          }}
        >
          {boundaryNote}
        </div>
      ) : null}
    </div>
  );
}
