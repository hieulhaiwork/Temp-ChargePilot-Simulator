"use client";

import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

type Reporter = (id: string, busy: boolean) => void;

const InteractionBusyContext = createContext<Reporter | null>(null);

/**
 * Gom trạng thái "đang xử lý thay đổi nghiệp vụ" (xác nhận booking, áp dụng/từ chối thương lượng) của mọi component con.
 * Drawer dùng để KHÔNG release lease / đóng tương tác giữa lúc server còn đang xử lý (abort fetch ≠ server đã hủy).
 */
export function InteractionBusyProvider({
  children,
  onBusyChange,
}: {
  children: ReactNode;
  onBusyChange: (busy: boolean) => void;
}) {
  const pending = useRef(new Set<string>());
  const [busy, setBusy] = useState(false);
  const report = useCallback<Reporter>((id, isBusy) => {
    if (isBusy) pending.current.add(id);
    else pending.current.delete(id);
    setBusy(pending.current.size > 0);
  }, []);
  useEffect(() => {
    onBusyChange(busy);
  }, [busy, onBusyChange]);
  useEffect(() => () => onBusyChange(false), [onBusyChange]);
  return <InteractionBusyContext.Provider value={report}>{children}</InteractionBusyContext.Provider>;
}

/** Không có provider (trang độc lập) ⇒ no-op. */
export function useReportInteractionBusy(busy: boolean): void {
  const report = useContext(InteractionBusyContext);
  const id = useId();
  useEffect(() => {
    if (!report) return;
    report(id, busy);
    return () => report(id, false);
  }, [report, id, busy]);
}

/** A submitted mutation keeps its busy entry until settlement, even if its view unmounts. */
export function useTrackInteraction(): (mutate: () => Promise<unknown>) => void {
  const report = useContext(InteractionBusyContext);
  const id = useId();
  const pending = useRef(false);
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return async (mutate) => {
    if (!mounted.current || pending.current) return;
    pending.current = true;
    report?.(id, true);
    try {
      await mutate();
    } catch {
      // The mutation's error state handles feedback.
    } finally {
      pending.current = false;
      report?.(id, false);
    }
  };
}
