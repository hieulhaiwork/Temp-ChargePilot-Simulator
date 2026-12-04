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

export async function verifyDemoBackend(signal?: AbortSignal) {
  const connection = getDemoConnection();
  if (!connection) throw new Error("REST và WebSocket phải trỏ đến cùng máy chủ demo loopback.");
  const response = await fetch(`${connection.api}/api/v1/demo/capability`, {
    cache: "no-store", credentials: "omit", redirect: "error", signal,
  });
  const data = response.ok ? await response.json().catch(() => null) : null;
  if (data?.protocol !== "chargepilot-demo-v1" || typeof data?.live_profile !== "string" || !data.live_profile) {
    throw new Error("Máy chủ chưa xác nhận chế độ demo biệt lập.");
  }
  return { ...connection, liveProfile: data.live_profile, localOperatorBootstrap: data.local_operator_bootstrap === true };
}

export async function demoFetch(input: RequestInfo | URL, init?: RequestInit, beforeSend?: () => void) {
  const signal = init?.signal ?? (input instanceof Request ? input.signal : undefined);
  beforeSend?.();
  const connection = await verifyDemoBackend(signal ?? undefined);
  const url = new URL(input instanceof Request ? input.url : String(input));
  if (url.origin !== connection.api || !url.pathname.startsWith("/api/v1/")) {
    throw new Error("Yêu cầu không thuộc máy chủ demo đã xác minh.");
  }
  beforeSend?.();
  return fetch(input, { ...init, credentials: "omit", redirect: "error" });
}
