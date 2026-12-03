"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { ClockHttpError, clockRequest, type DemoClockStatus } from "@/lib/interactive/clockClient";
import { clearDemoRoleIfCurrent, getDemoRoleSession } from "@/lib/interactive/sessionStore";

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
 * Chỉ poll khi `enabled` (kết nối Live đã xác minh), với tối đa một request đang chạy và timeout hữu hạn.
 */
export function useLiveClockStatus(
  enabled: boolean,
  generation: number | undefined,
  isLiveVerified?: () => boolean,
): LiveClockView {
  const connection = useMemo(
    () => enabled && generation !== undefined ? { generation, isLiveVerified } : null,
    [enabled, generation, isLiveVerified],
  );
  const activeConnection = useRef<typeof connection>(null);
  const [snapshot, setSnapshot] = useState<{
    connection: NonNullable<typeof connection>;
    status: DemoClockStatus;
    at: number;
  } | null>(null);
  const pollRef = useRef<(() => void) | null>(null);
  const confirmations = useRef(0);
  const refresh = useCallback(() => {
    if (connection && activeConnection.current === connection) pollRef.current?.();
  }, [connection]);

  useLayoutEffect(() => {
    activeConnection.current = connection;
    return () => { activeConnection.current = null; };
  }, [connection]);

  const apply = useCallback((status: DemoClockStatus) => {
    if (!connection || activeConnection.current !== connection ||
      connection.isLiveVerified?.() === false ||
      getDemoRoleSession("operator")?.generation !== connection.generation) return;
    confirmations.current++;
    setSnapshot({ connection, status, at: performance.now() });
  }, [connection]);

  useEffect(() => {
    if (!snapshot || snapshot.connection !== connection) return;
    const timer = setTimeout(() => {
      setSnapshot((current) => current === snapshot ? null : current);
    }, Math.max(0, snapshot.at + STALE_AFTER_MS - performance.now()));
    return () => clearTimeout(timer);
  }, [connection, snapshot]);

  useEffect(() => {
    if (!connection) return;
    const session = getDemoRoleSession("operator");
    if (!session || session.generation !== connection.generation) return;
    const token = session.token;
    let cancelled = false;
    let inFlight: AbortController | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let refreshRequested = false;

    const poll = async () => {
      if (cancelled || connection.isLiveVerified?.() === false) return;
      if (inFlight) {
        refreshRequested = true;
        return;
      }
      refreshRequested = false;
      if (timer !== null) clearTimeout(timer);
      const confirmation = confirmations.current;
      const controller = new AbortController();
      inFlight = controller;
      const timeout = setTimeout(() => controller.abort(), POLL_TIMEOUT_MS);
      try {
        const status = await clockRequest<DemoClockStatus>("GET", "/api/v1/demo/clock", token, undefined, controller.signal);
        if (!cancelled && !controller.signal.aborted && confirmation === confirmations.current &&
          !refreshRequested) apply(status);
      } catch (error) {
        if (!cancelled && !controller.signal.aborted && connection.isLiveVerified?.() !== false &&
          error instanceof ClockHttpError && [401, 403].includes(error.status)) {
          clearDemoRoleIfCurrent("operator", connection.generation);
        }
        // giữ nguyên snapshot cũ; sẽ thành "chưa xác minh" khi quá STALE_AFTER_MS
      } finally {
        clearTimeout(timeout);
        inFlight = null;
        if (!cancelled) {
          if (refreshRequested) void poll();
          else timer = setTimeout(() => void poll(), POLL_MS);
        }
      }
    };
    pollRef.current = () => void poll();
    void poll();
    return () => {
      cancelled = true;
      pollRef.current = null;
      if (timer !== null) clearTimeout(timer);
      inFlight?.abort();
    };
  }, [connection, apply]);

  const status = snapshot?.connection === connection ? snapshot.status : null;
  return { status, apply, refresh };
}
