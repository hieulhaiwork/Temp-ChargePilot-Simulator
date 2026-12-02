"use client";

import { useEffect, useLayoutEffect, useState } from "react";

export interface TourStep {
  id: string;
  target: string;
  title: string;
  description: string;
  showLedLegend?: boolean;
}

interface DemoSpotlightTourProps {
  open: boolean;
  steps: readonly TourStep[];
  onClose: () => void;
  onBeforeStep?: (step: TourStep) => void;
}

interface Rect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export function DemoSpotlightTour({ open, steps, onClose, onBeforeStep }: DemoSpotlightTourProps) {
  if (!open || steps.length === 0) return null;
  return <DemoSpotlightTourInner steps={steps} onClose={onClose} onBeforeStep={onBeforeStep} />;
}

function DemoSpotlightTourInner({
  steps,
  onClose,
  onBeforeStep,
}: Omit<DemoSpotlightTourProps, "open">) {
  const [idx, setIdx] = useState(0);
  const [rect, setRect] = useState<Rect | null>(null);
  const [viewport, setViewport] = useState({ w: 1280, h: 720 });

  const step = steps[idx] ?? null;

  useEffect(() => {
    if (!step) return;
    onBeforeStep?.(step);
  }, [step, onBeforeStep]);

  useLayoutEffect(() => {
    if (!step) return;

    const measure = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
      const el = document.querySelector(`[data-tour="${step.target}"]`);
      if (!el) {
        setRect(null);
        return;
      }
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) {
        setRect(null);
        return;
      }
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height });
    };

    measure();
    const raf = requestAnimationFrame(measure);
    const timer = window.setTimeout(measure, 120);
    window.addEventListener("resize", measure);
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(timer);
      window.removeEventListener("resize", measure);
    };
  }, [step, idx]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      } else if (e.key === "ArrowRight" || e.key === "Enter") {
        e.preventDefault();
        if (idx >= steps.length - 1) onClose();
        else setIdx((i) => i + 1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setIdx((i) => Math.max(0, i - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [idx, steps.length, onClose]);

  if (!step) return null;

  const pad = 6;
  const isLast = idx >= steps.length - 1;

  // Tính vị trí thẻ giải thích sát vùng highlight, luôn nằm gọn trong khung nhìn
  const cardW = 340;
  const estCardH = step.showLedLegend ? 250 : 185;
  let cardLeft = Math.max(16, (viewport.w - cardW) / 2);
  let cardTop = Math.max(16, (viewport.h - estCardH) / 2);

  if (rect) {
    const centerX = rect.left + rect.width / 2;
    cardLeft = Math.min(Math.max(16, centerX - cardW / 2), Math.max(16, viewport.w - cardW - 16));
    const spaceBelow = viewport.h - (rect.top + rect.height + pad);
    const spaceAbove = rect.top - pad;
    if (spaceBelow >= estCardH + 16) {
      cardTop = rect.top + rect.height + pad + 12;
    } else if (spaceAbove >= estCardH + 16) {
      cardTop = Math.max(16, rect.top - pad - estCardH - 12);
    } else {
      cardTop = Math.max(16, Math.min(viewport.h - estCardH - 16, rect.top + 12));
    }
  }

  return (
    <div className="fixed inset-0 z-50 select-none" role="dialog" aria-modal="true" aria-label={step.title}>
      {/* Lớp chặn click nền */}
      <div
        className="fixed inset-0"
        style={!rect ? { background: "rgba(6, 11, 18, 0.74)" } : undefined}
        onClick={onClose}
      />

      {/* Khung Spotlight cắt sáng đúng nút/thanh đang hướng dẫn */}
      {rect && (
        <div
          className="pointer-events-none fixed rounded-xl border-2 border-emerald-400 transition-all duration-200"
          style={{
            top: Math.max(4, rect.top - pad),
            left: Math.max(4, rect.left - pad),
            width: rect.width + pad * 2,
            height: rect.height + pad * 2,
            boxShadow: "0 0 0 9999px rgba(6, 11, 18, 0.74), 0 0 24px rgba(52, 211, 153, 0.55)",
          }}
        />
      )}

      {/* Thẻ giải thích bước hiện tại */}
      <div
        className="fixed z-10 w-[340px] max-w-[calc(100vw-32px)] rounded-2xl border border-emerald-400/40 bg-[#0f171ef5] p-4 text-xs text-[#eef3f5] shadow-2xl backdrop-blur-md transition-all duration-200"
        style={{ top: cardTop, left: cardLeft }}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="rounded-full bg-emerald-500/20 px-2.5 py-0.5 text-[10.5px] font-bold text-emerald-300">
            Bước {idx + 1} / {steps.length}
          </span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md bg-white/10 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-white/20 hover:text-white"
            aria-label="Đóng hướng dẫn"
          >
            Bỏ qua ×
          </button>
        </div>

        <h3 className="mt-2.5 text-sm font-bold text-white">{step.title}</h3>
        <p className="mt-1.5 text-[12px] leading-relaxed text-slate-200">{step.description}</p>

        {step.showLedLegend && (
          <div className="mt-2.5 grid grid-cols-2 gap-1.5 rounded-xl border border-white/10 bg-white/5 p-2 text-[10.5px]">
            <div className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#39d98a]" /> Trống
            </div>
            <div className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#3aa6ff]" /> Đang sạc
            </div>
            <div className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#f59e0b]" /> Giảm tải / Giữ cổng
            </div>
            <div className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#2dd4bf]" /> Đầy (chưa rút)
            </div>
            <div className="col-span-2 flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#ff4d4d]" /> Trụ báo lỗi (Fault)
            </div>
          </div>
        )}

        {/* Thanh tiến độ + nút điều hướng */}
        <div className="mt-4 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1">
            {steps.map((s, i) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setIdx(i)}
                className={`h-1.5 rounded-full transition-all ${
                  i === idx ? "w-4 bg-emerald-400" : "w-1.5 bg-white/25 hover:bg-white/50"
                }`}
                aria-label={`Tới bước ${i + 1}`}
              />
            ))}
          </div>

          <div className="flex items-center gap-1.5">
            {idx > 0 && (
              <button
                type="button"
                onClick={() => setIdx((i) => Math.max(0, i - 1))}
                className="rounded-lg bg-white/10 px-2.5 py-1.5 font-semibold text-slate-200 hover:bg-white/20"
              >
                ← Trước
              </button>
            )}
            <button
              type="button"
              onClick={() => (isLast ? onClose() : setIdx((i) => i + 1))}
              className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-emerald-400"
            >
              {isLast ? "Hoàn tất ✓" : "Tiếp tục →"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
