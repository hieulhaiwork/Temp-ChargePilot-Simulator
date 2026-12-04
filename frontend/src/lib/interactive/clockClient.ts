"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import type { components } from "@/lib/api/schema";
import type { Role } from "@/lib/auth/session";
import { demoFetch, getDemoRunId } from "@/lib/interactive/connection";
import { formatStationClock } from "@/lib/interactive/formatters";
import { getDemoRoleSession, isDemoRoleSessionCurrent } from "@/lib/interactive/sessionStore";
import { API_URL } from "@/lib/env";

export type DemoClockStatus = components["schemas"]["DemoClockStatusResponse"];
type HoldResponse = components["schemas"]["DemoClockHoldResponse"];
export type DemoClockReason = NonNullable<components["schemas"]["DemoClockHoldRequest"]["reason"]>;

export type FreezePhase = "idle" | "acquiring" | "frozen" | "error" | "released";

export interface DemoClockFreezeState {
  phase: FreezePhase;
  holdId: string | null;
  clock: DemoClockStatus | null;
  error: string | null;
  isHeld: () => boolean;
  retry: () => void;
  /** Giải phóng lease bằng ĐÚNG phiên đã acquire (có timeout hữu hạn); idempotent. */
  release: () => Promise<void>;
}

export function formatLiveClockStatus(clock: DemoClockStatus | null, timezone?: string): string {
  if (!clock) return "⏳ Đồng hồ trạm chưa xác minh";
  const time = formatStationClock(clock.station_now, timezone);
  return clock.paused
    ? `⏸ Đã tạm dừng · ${time} (${clock.active_hold_count} hold)`
    : `▶ Đang chạy ${clock.time_scale}× · ${time}`;
}

// Toàn bộ timeout kỹ thuật dùng thời gian thật (monotonic `performance.now`), không dùng giờ trạm.
const ACQUIRE_TIMEOUT_MS = 15_000;
const HEARTBEAT_TIMEOUT_MS = 10_000;
const RELEASE_TIMEOUT_MS = 4_000;
const HEARTBEAT_RETRY_MS = 5_000;
const MIN_HEARTBEAT_MS = 2_000;

export class ClockHttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Gọi API clock bằng token đã CHỐT lúc bắt đầu tương tác (không bao giờ dùng JWT của phiên mới hơn). */
export async function clockRequest<T>(
  method: "GET" | "POST" | "PATCH" | "DELETE",
  path: string,
  token: string,
  body: unknown,
  signal: AbortSignal,
  runId: string | null = getDemoRunId(),
): Promise<T> {
  const response = await demoFetch(new URL(path, API_URL).toString(), {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(runId ? { "X-Expected-Run-ID": runId } : {}),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof data?.detail === "string" ? data.detail : `HTTP ${response.status}`;
    throw new ClockHttpError(response.status, detail);
  }
  return (await response.json()) as T;
}

function withTimeout(ms: number): { signal: AbortSignal; done: () => void } {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  return { signal: controller.signal, done: () => clearTimeout(timer) };
}

async function releaseWithToken(token: string, holdId: string, runId: string | null): Promise<void> {
  const t = withTimeout(RELEASE_TIMEOUT_MS);
  try {
    await clockRequest("DELETE", `/api/v1/demo/clock/holds/${encodeURIComponent(holdId)}`, token, undefined, t.signal, runId);
  } catch {
    // Best-effort: TTL của backend là cơ chế cuối cùng để dọn lease.
  } finally {
    t.done();
  }
}

function generateHoldId(role: Role): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${role}-${crypto.randomUUID()}`;
  }
  return `${role}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

interface Resolved {
  key: string;
  phase: FreezePhase;
  holdId: string | null;
  clock: DemoClockStatus | null;
  error: string | null;
}

/**
 * Một interaction freeze lease trên Primary Runtime cho MỘT lượt kích hoạt (activation).
 * - Mỗi lượt có hold ID riêng; kết quả của lượt trước không bao giờ được dùng lại (cleanup xoá `resolved`).
 * - "frozen" chỉ đúng khi: đúng lượt + đúng phiên + đúng hold + deadline lease (tính bảo thủ từ lúc GỬI request) chưa tới.
 * - Watchdog cục bộ độc lập với response heartbeat; heartbeat tuần tự, có timeout, không chồng chéo.
 * - Cleanup luôn thử DELETE hold của chính lượt này bằng token đã chốt (kể cả sau logout / đổi role).
 */
export function useDemoClockFreeze({
  active,
  role,
  sessionGeneration,
  reason,
  onClockStatusChange,
  onClockRefresh,
}: {
  active: boolean;
  role: Role;
  sessionGeneration: number | undefined;
  reason: DemoClockReason;
  onClockStatusChange?: (status: DemoClockStatus) => void;
  onClockRefresh?: () => void;
}): DemoClockFreezeState {
  const [attempt, setAttempt] = useState(0);
  const requestKey =
    active && sessionGeneration !== undefined ? `${role}:${sessionGeneration}:${reason}:${attempt}` : null;
  const [resolved, setResolved] = useState<Resolved | null>(null);
  const releaseRef = useRef<(() => Promise<void>) | null>(null);
  const leaseRef = useRef<{ holdId: string; isHeld: () => boolean } | null>(null);
  const callbacks = useRef({ onClockStatusChange, onClockRefresh });
  useLayoutEffect(() => {
    callbacks.current = { onClockStatusChange, onClockRefresh };
  }, [onClockStatusChange, onClockRefresh]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const release = useCallback(() => releaseRef.current?.() ?? Promise.resolve(), []);
  const frozenId = requestKey && resolved?.key === requestKey && resolved.phase === "frozen" ? resolved.holdId : null;
  const isHeld = useCallback(() => {
    const lease = leaseRef.current;
    return lease !== null && lease.holdId === frozenId && lease.isHeld();
  }, [frozenId]);

  useEffect(() => {
    if (!requestKey) return;
    const session = getDemoRoleSession(role);
    const ownsSession = () => isDemoRoleSessionCurrent(role, sessionGeneration);
    if (!session || !ownsSession()) return;

    const token = session.token;
    const runId = getDemoRunId();
    const holdId = generateHoldId(role);
    const key = requestKey;
    let cancelled = false;
    let releasePromise: Promise<void> | null = null;
    let expired = false;
    let inFlight = false;
    let deadline = 0;
    let intervalMs = 30_000;
    let beatTimer: ReturnType<typeof setTimeout> | null = null;
    let watchTimer: ReturnType<typeof setTimeout> | null = null;
    leaseRef.current = {
      holdId,
      isHeld: () => !cancelled && !releasePromise && !expired && performance.now() < deadline && ownsSession(),
    };

    const stopTimers = () => {
      if (beatTimer !== null) clearTimeout(beatTimer);
      if (watchTimer !== null) clearTimeout(watchTimer);
      beatTimer = null;
      watchTimer = null;
    };
    const fail = (message: string, clock: DemoClockStatus | null = null) => {
      if (cancelled || releasePromise || expired) return;
      expired = true;
      stopTimers();
      // holdId được giữ nguyên trong closure để cleanup vẫn release được.
      setResolved({ key, phase: "error", holdId, clock, error: message });
    };
    const armWatchdog = () => {
      if (watchTimer !== null) clearTimeout(watchTimer);
      watchTimer = setTimeout(
        () => fail("Phiên tạm dừng đồng hồ đã hết hiệu lực (không xác nhận được gia hạn)."),
        Math.max(0, deadline - performance.now()),
      );
    };
    const scheduleBeat = (ms: number) => {
      if (cancelled || releasePromise || expired) return;
      if (beatTimer !== null) clearTimeout(beatTimer);
      beatTimer = setTimeout(beat, ms);
    };
    function beat() {
      if (cancelled || releasePromise || expired || inFlight || !ownsSession()) return;
      inFlight = true;
      const sent = performance.now();
      const applyClock = callbacks.current.onClockStatusChange;
      const t = withTimeout(HEARTBEAT_TIMEOUT_MS);
      void clockRequest<HoldResponse>(
        "PATCH",
        `/api/v1/demo/clock/holds/${encodeURIComponent(holdId)}`,
        token,
        {},
        t.signal,
        runId,
      )
        .then((res) => {
          if (cancelled || releasePromise || expired || !ownsSession()) return;
          if (t.signal.aborted) {
            scheduleBeat(HEARTBEAT_RETRY_MS);
            return;
          }
          if (!res.clock.paused || res.hold_id !== holdId) {
            fail("Phiên tạm dừng đồng hồ đã mất hiệu lực.", res.clock);
            return;
          }
          deadline = sent + res.ttl_seconds * 1000;
          armWatchdog();
          applyClock?.(res.clock);
          setResolved((prev) =>
            prev?.key === key && prev.phase === "frozen" && !cancelled && !releasePromise && !expired
              ? { ...prev, clock: res.clock }
              : prev,
          );
          scheduleBeat(intervalMs);
        })
        .catch((err: unknown) => {
          if (cancelled || releasePromise || expired || !ownsSession()) return;
          if (err instanceof ClockHttpError && [401, 403, 404].includes(err.status)) {
            fail(err.message || "Phiên tạm dừng đồng hồ đã mất hiệu lực.");
          } else {
            scheduleBeat(HEARTBEAT_RETRY_MS); // lỗi mạng: thử lại, watchdog vẫn đếm ngược tới deadline đã xác nhận
          }
        })
        .finally(() => {
          t.done();
          inFlight = false;
        });
    }
    const onVisible = () => {
      if (document.visibilityState !== "visible" || cancelled || releasePromise || expired || deadline === 0) return;
      if (performance.now() >= deadline) fail("Phiên tạm dừng đồng hồ đã hết hiệu lực.");
      else beat();
    };
    document.addEventListener("visibilitychange", onVisible);

    const releaseAndRefresh = () => {
      const refreshClock = callbacks.current.onClockRefresh;
      return releaseWithToken(token, holdId, runId).finally(() => {
        if (ownsSession()) refreshClock?.();
      });
    };
    const releaseNow = () => {
      if (releasePromise) return releasePromise;
      stopTimers();
      if (!cancelled) setResolved({ key, phase: "released", holdId, clock: null, error: null });
      releasePromise = releaseAndRefresh();
      return releasePromise;
    };
    releaseRef.current = releaseNow;

    const sent = performance.now();
    const applyClock = callbacks.current.onClockStatusChange;
    const acquireTimeout = withTimeout(ACQUIRE_TIMEOUT_MS);
    void clockRequest<HoldResponse>(
      "POST",
      "/api/v1/demo/clock/holds",
      token,
      { hold_id: holdId, reason },
      acquireTimeout.signal,
      runId,
    )
      .then((res) => {
        if (cancelled || releasePromise || acquireTimeout.signal.aborted || !ownsSession()) {
          // Lượt đã bị huỷ trước khi response tới: không tạo frozen giả, giải phóng đúng hold của lượt này.
          void releaseAndRefresh();
          if (acquireTimeout.signal.aborted) fail("Không thể xác nhận tạm dừng đồng hồ trạm.");
          return;
        }
        if (res.hold_id !== holdId || !res.clock.paused) {
          fail("Máy chủ chưa xác nhận trạng thái tạm dừng đồng hồ.", res.clock);
          return;
        }
        deadline = sent + res.ttl_seconds * 1000;
        intervalMs = Math.max(
          MIN_HEARTBEAT_MS,
          Math.min((res.clock.heartbeat_interval_seconds || 30) * 1000, (res.ttl_seconds * 1000) / 3),
        );
        setResolved({ key, phase: "frozen", holdId, clock: res.clock, error: null });
        applyClock?.(res.clock);
        armWatchdog();
        scheduleBeat(intervalMs);
      })
      .catch((err: unknown) => {
        if (cancelled || !ownsSession()) return;
        const message = err instanceof Error ? err.message : "Không thể xác nhận tạm dừng đồng hồ trạm.";
        fail(message);
      })
      .finally(() => acquireTimeout.done());

    return () => {
      cancelled = true;
      stopTimers();
      document.removeEventListener("visibilitychange", onVisible);
      releaseRef.current = null;
      leaseRef.current = null;
      void releaseNow();
      setResolved(null);
    };
  }, [requestKey, role, sessionGeneration, reason]);

  if (!requestKey) return { phase: "idle", holdId: null, clock: null, error: null, isHeld, retry, release };
  if (!resolved || resolved.key !== requestKey) {
    return { phase: "acquiring", holdId: null, clock: null, error: null, isHeld, retry, release };
  }
  return {
    phase: resolved.phase,
    holdId: resolved.holdId,
    clock: resolved.clock,
    error: resolved.error,
    isHeld,
    retry,
    release,
  };
}
