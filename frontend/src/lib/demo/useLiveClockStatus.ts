"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { clockRequest, type DemoClockStatus } from "@/lib/demo/clockClient";
import { getDemoRoleSession } from "@/lib/demo/demoSessionStore";

const POLL_MS = 4_000;
const POLL_TIMEOUT_MS = 6_000;
// Quá ngưỡng này mà chưa xác minh lại thì coi là chưa biết (không báo "đang chạy" giả).
const STALE_AFTER_MS = 15_000;

export interface LiveClockView {
  /** Trạng thái đồng hồ TOÀN TRẠM do backend xác nhận; null = chưa xác minh. */
  status: DemoClockStatus | null;
  /** Đẩy kết quả authoritative vừa nhận từ acquire/renew (cùng nguồn backend). */
  apply: (status: DemoClockStatus) => void;
  /** Yêu cầu đọc lại ngay (vd. sau khi đóng tương tác). */
  refresh: () => void;
}

/**
 * Trạng thái đồng hồ Primary Runtime cho Workspace — thuộc Live Runtime, không thuộc drawer.
 * Chỉ poll khi `enabled` (đang Live + có phiên trình chiếu); mỗi lượt có in-flight guard + timeout; Replay không poll.
 */
export function useLiveClockStatus(enabled: boolean, generation: number | undefined): LiveClockView {
  const [snapshot, setSnapshot] = useState<{ status: DemoClockStatus; at: number } | null>(null);
  const [stale, setStale] = useState(false);
  const pollRef = useRef<(() => void) | null>(null);
  const refresh = useCallback(() => pollRef.current?.(), []);
  const apply = useCallback((status: DemoClockStatus) => {
    setSnapshot({ status, at: performance.now() });
    setStale(false);
  }, []);

  useEffect(() => {
    if (!enabled || generation === undefined) return;
    const session = getDemoRoleSession("operator");
    if (!session || session.generation !== generation) return;
    const token = session.token;
    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let staleTimer: ReturnType<typeof setTimeout> | null = null;

    const poll = async () => {
      if (cancelled || inFlight) return;
      inFlight = true;
      if (timer !== null) clearTimeout(timer);
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), POLL_TIMEOUT_MS);
      try {
        const status = await clockRequest<DemoClockStatus>("GET", "/api/v1/demo/clock", token, undefined, controller.signal);
        if (cancelled) return;
        setSnapshot({ status, at: performance.now() });
        setStale(false);
        if (staleTimer !== null) clearTimeout(staleTimer);
        staleTimer = setTimeout(() => !cancelled && setStale(true), STALE_AFTER_MS);
      } catch {
        // giữ nguyên snapshot cũ; sẽ thành "chưa xác minh" khi quá STALE_AFTER_MS
      } finally {
        clearTimeout(timeout);
        inFlight = false;
        if (!cancelled) timer = setTimeout(() => void poll(), POLL_MS);
      }
    };
    pollRef.current = () => void poll();
    void poll();
    return () => {
      cancelled = true;
      pollRef.current = null;
      if (timer !== null) clearTimeout(timer);
      if (staleTimer !== null) clearTimeout(staleTimer);
      setSnapshot(null);
      setStale(false);
    };
  }, [enabled, generation]);

  const status = enabled && snapshot && !stale ? snapshot.status : null;
  return { status, apply, refresh };
}
