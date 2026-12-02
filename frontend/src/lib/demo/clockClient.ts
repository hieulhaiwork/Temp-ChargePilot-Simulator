"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { Role } from "@/lib/auth/session";
import { getDemoApiClient, getDemoRoleSession } from "@/lib/demo/demoSessionStore";

export type DemoClockStatus = components["schemas"]["DemoClockStatusResponse"];
export type DemoClockReason = NonNullable<components["schemas"]["DemoClockHoldRequest"]["reason"]>;

export type FreezePhase = "idle" | "acquiring" | "frozen" | "error";

export interface DemoClockFreezeState {
  phase: FreezePhase;
  holdId: string | null;
  clock: DemoClockStatus | null;
  error: string | null;
  retry: () => void;
}

function generateHoldId(role: Role): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${role}-${crypto.randomUUID()}`;
  }
  return `${role}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Manages a single authenticated interaction freeze lease on the Live Demo Primary Runtime.
 * - Acquires a hold only when `active` is true (never in Replay mode).
 * - Renews periodically via backend heartbeat interval; clears frozen state immediately if lease is lost.
 * - Releases idempotently on drawer close, unmount, role switch, logout, or exiting Live mode.
 * - Race-safe: if deactivated while acquire is in-flight, releases as soon as acquire resolves.
 */
export function useDemoClockFreeze({
  active,
  role,
  sessionGeneration,
  reason,
}: {
  active: boolean;
  role: Role;
  sessionGeneration: number | undefined;
  reason: DemoClockReason;
}): DemoClockFreezeState {
  const [attempt, setAttempt] = useState(0);
  const requestKey = active && sessionGeneration !== undefined
    ? `${role}:${sessionGeneration}:${reason}:${attempt}`
    : null;
  const [resolved, setResolved] = useState<{
    key: string;
    phase: FreezePhase;
    holdId: string | null;
    clock: DemoClockStatus | null;
    error: string | null;
  } | null>(null);

  const heartbeatRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  useEffect(() => {
    const clearHeartbeat = () => {
      if (heartbeatRef.current !== null) {
        clearInterval(heartbeatRef.current);
        heartbeatRef.current = null;
      }
    };

    if (!requestKey || !active || sessionGeneration === undefined) {
      clearHeartbeat();
      return;
    }

    let cancelled = false;
    let acquiredHoldId: string | null = null;
    const holdId = generateHoldId(role);
    const client = getDemoApiClient(role);
    const controller = new AbortController();

    const isSameSession = () => getDemoRoleSession(role)?.generation === sessionGeneration;

    const releaseBestEffort = (targetHoldId: string) => {
      if (!isSameSession()) return;
      void client
        .DELETE("/api/v1/demo/clock/holds/{hold_id}", {
          params: { path: { hold_id: targetHoldId } },
        })
        .catch(() => {
          // Best-effort teardown; backend TTL ensures no permanent freeze even if network fails.
        });
    };

    void unwrap(
      client.POST("/api/v1/demo/clock/holds", {
        body: { hold_id: holdId, reason },
        signal: controller.signal,
      }),
    )
      .then((res) => {
        if (cancelled || !isSameSession()) {
          releaseBestEffort(res.hold_id);
          return;
        }
        if (!res.clock.paused) {
          setResolved({
            key: requestKey,
            phase: "error",
            holdId: null,
            clock: res.clock,
            error: "Máy chủ chưa xác nhận trạng thái tạm dừng đồng hồ.",
          });
          return;
        }
        acquiredHoldId = res.hold_id;
        setResolved({
          key: requestKey,
          phase: "frozen",
          holdId: res.hold_id,
          clock: res.clock,
          error: null,
        });

        const intervalMs = Math.max(5_000, Math.round((res.clock.heartbeat_interval_seconds || 30) * 1000));
        heartbeatRef.current = setInterval(() => {
          if (cancelled || !acquiredHoldId || !isSameSession()) {
            clearHeartbeat();
            return;
          }
          const currentHold = acquiredHoldId;
          void unwrap(
            client.PATCH("/api/v1/demo/clock/holds/{hold_id}", {
              params: { path: { hold_id: currentHold } },
              body: {},
            }),
          )
            .then((renewed) => {
              if (cancelled || !isSameSession()) return;
              if (!renewed.clock.paused) {
                clearHeartbeat();
                acquiredHoldId = null;
                setResolved({
                  key: requestKey,
                  phase: "error",
                  holdId: null,
                  clock: renewed.clock,
                  error: "Phiên tạm dừng đồng hồ đã mất hiệu lực.",
                });
                return;
              }
              setResolved((prev) =>
                prev && prev.key === requestKey ? { ...prev, clock: renewed.clock } : prev,
              );
            })
            .catch((err: unknown) => {
              if (cancelled || !isSameSession()) return;
              clearHeartbeat();
              acquiredHoldId = null;
              setResolved({
                key: requestKey,
                phase: "error",
                holdId: null,
                clock: null,
                error: err instanceof Error ? err.message : "Mất kết nối gia hạn tạm dừng đồng hồ trạm.",
              });
            });
        }, intervalMs);
      })
      .catch((err: unknown) => {
        if (cancelled || controller.signal.aborted || !isSameSession()) return;
        setResolved({
          key: requestKey,
          phase: "error",
          holdId: null,
          clock: null,
          error: err instanceof Error ? err.message : "Không thể xác nhận tạm dừng đồng hồ trạm.",
        });
      });

    return () => {
      cancelled = true;
      clearHeartbeat();
      controller.abort();
      if (acquiredHoldId) {
        const toRelease = acquiredHoldId;
        acquiredHoldId = null;
        releaseBestEffort(toRelease);
      }
    };
  }, [requestKey, active, role, sessionGeneration, reason]);

  if (!requestKey) {
    return { phase: "idle", holdId: null, clock: null, error: null, retry };
  }
  if (!resolved || resolved.key !== requestKey) {
    return { phase: "acquiring", holdId: null, clock: null, error: null, retry };
  }
  return {
    phase: resolved.phase,
    holdId: resolved.holdId,
    clock: resolved.clock,
    error: resolved.error,
    retry,
  };
}
