import { useSyncExternalStore } from "react";
import { API_URL, WS_URL } from "@/lib/env";

const loopback = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function getDemoConnection(rest = API_URL, socket = WS_URL) {
  try {
    const api = new URL(rest);
    const ws = new URL(socket);
    if (
      !loopback.has(api.hostname) || !["http:", "https:"].includes(api.protocol) ||
      ws.protocol !== (api.protocol === "http:" ? "ws:" : "wss:") || ws.host !== api.host ||
      [api, ws].some((url) => url.pathname !== "/" || url.search || url.hash || url.username || url.password)
    ) return null;
    return { api: api.origin, ws: ws.origin };
  } catch {
    return null;
  }
}

type RunStatus = "created" | "active" | "completed" | "stopped" | "failed";

export type InteractionMode = NonNullable<import("@/lib/api/schema").components["schemas"]["DemoCapability"]["interaction_mode"]>;
let interactionMode: InteractionMode = "freeze";
export const getDemoInteractionMode = () => interactionMode;

let currentRun: string | null = null;
let currentStatus: RunStatus | null = null;
let guestKiosk = false;
let simulationResetEnabled = false;
let epoch = 0;
const retiredRuns = new Set<string>();
const listeners = new Set<() => void>();
const runChangeListeners = new Set<() => void>();
let verificationSequence = 0;
let appliedSequence = 0;

export const getDemoRunId = () => currentRun;
export const getDemoRunEpoch = () => epoch;
export const getDemoRunStatus = () => currentStatus;
export const getDemoSimulationResetEnabled = () => simulationResetEnabled;
export const getDemoGuestKiosk = () => currentStatus === "active" && guestKiosk;
export function subscribeDemoRunChange(listener: () => void) {
  runChangeListeners.add(listener);
  return () => { runChangeListeners.delete(listener); };
}
export function useDemoRunEpoch() {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    getDemoRunEpoch, () => 0,
  );
}

function adoptRun(runId: string | null, status: RunStatus | null, sequence: number, mode: InteractionMode) {
  if (!runId) {
    if (currentRun) throw new Error("Máy chủ không cung cấp run hiện hành.");
    interactionMode = mode;
    return;
  }
  if (retiredRuns.has(runId) || (sequence < appliedSequence && runId !== currentRun)) {
    throw new Error("Phản hồi capability đã cũ.");
  }
  if (currentRun === runId && mode !== interactionMode) throw new Error("Mode tương tác của run đã thay đổi.");
  interactionMode = mode;
  appliedSequence = Math.max(sequence, appliedSequence);
  if (currentRun !== null && runId !== currentRun) {
    retiredRuns.add(currentRun);
    currentRun = runId;
    currentStatus = status;
    epoch++;
    for (const listener of runChangeListeners) listener();
    for (const listener of listeners) listener();
  } else {
    currentRun = runId;
    // A delayed active capability must not reopen a terminal run.
    if (currentStatus !== "completed" && currentStatus !== "failed" && currentStatus !== "stopped") {
      currentStatus = status;
    }
  }
}

export async function verifyDemoBackend(signal?: AbortSignal) {
  const connection = getDemoConnection();
  if (!connection) throw new Error("REST và WebSocket phải trỏ đến cùng máy chủ demo loopback.");
  const sequence = ++verificationSequence;
  const response = await fetch(`${connection.api}/api/v1/demo/capability`, {
    cache: "no-store", credentials: "omit", redirect: "error", signal,
  });
  const data = response.ok ? await response.json().catch(() => null) : null;
  if (data?.protocol !== "chargepilot-demo-v1" || typeof data?.live_profile !== "string" || !data.live_profile) {
    throw new Error("Máy chủ chưa xác nhận chế độ demo biệt lập.");
  }
  const runId = typeof data.run_id === "string" && data.run_id ? data.run_id : null;
  const runStatus = ["created", "active", "completed", "stopped", "failed"].includes(data.run_status)
    ? data.run_status as RunStatus : null;
  if (runId && !runStatus) throw new Error("Trạng thái run không hợp lệ.");
  if (signal?.aborted) throw new DOMException("Đã hủy", "AbortError");
  const mode = data.interaction_mode ?? "freeze";
  if (mode !== "freeze" && mode !== "continuous") throw new Error("Mode tương tác không hợp lệ.");
  adoptRun(runId, runStatus, sequence, mode);
  if (sequence >= appliedSequence) {
    guestKiosk = data.guest_kiosk === true;
    simulationResetEnabled = data.simulation_reset_enabled === true;
  }
  return { ...connection, liveProfile: data.live_profile, localOperatorBootstrap: data.local_operator_bootstrap === true,
    runId, runStatus: currentStatus };
}

export async function demoFetch(input: RequestInfo | URL, init?: RequestInit, beforeSend?: () => void) {
  const signal = init?.signal ?? (input instanceof Request ? input.signal : undefined);
  const requestedEpoch = epoch;
  const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
  const requestedRun = headers.get("X-Expected-Run-ID") ?? currentRun;
  beforeSend?.();
  const connection = await verifyDemoBackend(signal ?? undefined);
  const url = new URL(input instanceof Request ? input.url : String(input));
  if (url.origin !== connection.api || !url.pathname.startsWith("/api/v1/")) {
    throw new Error("Yêu cầu không thuộc máy chủ demo đã xác minh.");
  }
  if (requestedEpoch !== epoch || (requestedRun && requestedRun !== connection.runId)) {
    throw new Error("Run đã thay đổi; thao tác cũ đã bị hủy.");
  }
  beforeSend?.();
  if (!connection.runId) return fetch(input, { ...init, credentials: "omit", redirect: "error" });
  headers.set("X-Expected-Run-ID", connection.runId);
  const response = await fetch(input, { ...init, headers, credentials: "omit", redirect: "error" });
  if (requestedEpoch !== epoch || currentRun !== connection.runId) {
    await response.body?.cancel().catch(() => {});
    throw new Error("Phản hồi thuộc run cũ.");
  }
  const responseRun = response.headers.get("X-Run-ID");
  const accountHandshake = ["/api/v1/auth/login", "/api/v1/auth/me", "/api/v1/demo/operator/session", "/api/v1/demo/capability"].includes(url.pathname);
  if ((responseRun && responseRun !== connection.runId) ||
      (response.ok && !accountHandshake && responseRun !== connection.runId)) {
    await response.body?.cancel().catch(() => {});
    throw new Error("Phản hồi thuộc run khác.");
  }
  // Scope a streaming body too, not only the initial fetch promise.
  if (response.body && response.headers.get("content-type")?.includes("text/event-stream")) {
    const reader = response.body.getReader();
    let unsubscribe: (() => void) | undefined;
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        unsubscribe = subscribeDemoRunChange(() => {
          void reader.cancel().catch(() => {});
          controller.error(new Error("Run đã thay đổi; đã hủy luồng AI."));
          unsubscribe?.();
        });
      },
      async pull(controller) {
        try {
          const { value, done } = await reader.read();
          if (requestedEpoch !== epoch) return;
          if (done) { unsubscribe?.(); controller.close(); }
          else controller.enqueue(value);
        } catch (error) {
          unsubscribe?.();
          if (requestedEpoch === epoch) controller.error(error);
        }
      },
      async cancel(reason) { unsubscribe?.(); await reader.cancel(reason); },
    });
    return new Response(stream, { status: response.status, headers: response.headers });
  }
  return response;
}
