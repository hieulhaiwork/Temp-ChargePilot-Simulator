"use client";

/**
 * Kho phiên RAM tách biệt tuyệt đối cho 2 vai trò trong `/demo` (Resident & Operator).
 *
 * - KHÔNG đọc / ghi `window.sessionStorage` hay `window.localStorage` (không đè phiên sản phẩm).
 * - KHÔNG chứa tài khoản / mật khẩu `NEXT_PUBLIC_*` hardcode.
 * - Mỗi vai trò có `openapi-fetch` client riêng, xử lý 401 độc lập theo generation.
 */
import createClient, { type Middleware } from "openapi-fetch";
import { useSyncExternalStore } from "react";

import type { ApiClient } from "@/lib/api/apiScope";
import { toApiError } from "@/lib/api/errors";
import type { components, paths } from "@/lib/api/schema";
import type { Role, Session } from "@/lib/auth/session";
import { demoFetch } from "@/lib/interactive/connection";
import { API_URL } from "@/lib/env";

export type DemoScopedSession = Session & { generation: number; expiresAt?: number };

let nextGeneration = 100;
const loginEpoch: Record<Role, number> = { resident: 0, operator: 0 };
const sessions: Record<Role, DemoScopedSession | null> = {
  resident: null,
  operator: null,
};

const listeners: Record<Role, Set<() => void>> = {
  resident: new Set(),
  operator: new Set(),
};

function emit(role: Role): void {
  for (const listener of listeners[role]) {
    listener();
  }
}

export function getDemoRoleSession(role: Role): DemoScopedSession | null {
  return sessions[role];
}

export function isDemoRoleSessionCurrent(role: Role, generation: number | undefined): boolean {
  const session = sessions[role];
  return session !== null && session.generation === generation &&
    (session.expiresAt === undefined || Date.now() < session.expiresAt);
}

function readTokenExpiry(token: string): number | undefined {
  const [, payload, signature] = token.split(".");
  if (!payload || !signature) return undefined;
  try {
    const { exp } = JSON.parse(atob(payload.replaceAll("-", "+").replaceAll("_", "/")));
    return typeof exp === "number" && Number.isFinite(exp) ? exp * 1000 : undefined;
  } catch {
    return undefined;
  }
}

export function setDemoRoleSession(session: Session): DemoScopedSession {
  const active: DemoScopedSession = { ...session, generation: ++nextGeneration, expiresAt: readTokenExpiry(session.token) };
  sessions[session.role] = active;
  emit(session.role);
  return active;
}

export function clearDemoRoleSession(role: Role): void {
  loginEpoch[role]++;
  if (sessions[role] === null) return;
  sessions[role] = null;
  emit(role);
}

export function clearDemoRoleIfCurrent(role: Role, generation: number | undefined): void {
  if (generation !== undefined && sessions[role]?.generation === generation) {
    clearDemoRoleSession(role);
  }
}

export function resetAllDemoSessions(): void {
  clearDemoRoleSession("resident");
  clearDemoRoleSession("operator");
}

export function useDemoRoleSession(role: Role): DemoScopedSession | null {
  return useSyncExternalStore(
    (listener) => {
      listeners[role].add(listener);
      return () => listeners[role].delete(listener);
    },
    () => sessions[role],
    () => null,
  );
}

export function createDemoRoleApiClient(
  role: Role,
  fetcher: typeof fetch = demoFetch,
  owner?: DemoScopedSession | null,
): ApiClient {
  const client = createClient<paths>({
    baseUrl: API_URL,
    fetch: fetcher,
  });
  const reqGenerations = new WeakMap<Request, number>();
  const middleware: Middleware = {
    onRequest({ request }) {
      const active = owner === undefined ? sessions[role] : owner;
      if (active) {
        request.headers.set("Authorization", `Bearer ${active.token}`);
        reqGenerations.set(request, active.generation);
      }
      return request;
    },
    onResponse({ request, response }) {
      if (response.status === 401) {
        clearDemoRoleIfCurrent(role, reqGenerations.get(request));
      }
    },
  };
  client.use(middleware);
  return client;
}

const clients: Record<Role, ApiClient> = {
  resident: createDemoRoleApiClient("resident"),
  operator: createDemoRoleApiClient("operator"),
};

export function getDemoApiClient(role: Role): ApiClient {
  return clients[role];
}

export type DemoPersona = components["schemas"]["DemoPersona"];

export async function listDemoPersonas(role: Role, signal: AbortSignal): Promise<DemoPersona[]> {
  const url = new URL("/api/v1/demo/personas", API_URL);
  url.searchParams.set("role", role);
  const res = await demoFetch(url, { signal });
  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) throw toApiError(res.status, body, res.headers.get("X-Request-ID"));
  if (!Array.isArray(body)) throw new Error("Danh sách nhân vật demo không hợp lệ.");
  return (body as DemoPersona[]).filter((persona) => persona.role === role);
}

export async function loginDemoRole(
  expectedRole: Role,
  personaId: string,
  signal?: AbortSignal,
): Promise<DemoScopedSession> {
  const attempt = ++loginEpoch[expectedRole];
  const payload: components["schemas"]["DemoSessionRequest"] = { persona_id: personaId, role: expectedRole };
  const res = await demoFetch(`${API_URL}/api/v1/demo/session`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  const body = (await res.json().catch(() => null)) as components["schemas"]["TokenResponse"] | null;
  if (signal?.aborted || attempt !== loginEpoch[expectedRole]) throw new DOMException("Đăng nhập đã bị thay thế", "AbortError");
  if (!res.ok || !body || typeof body.access_token !== "string" || !body.access_token || typeof body.user_id !== "string") {
    throw toApiError(res.status, body, res.headers.get("X-Request-ID"));
  }
  if (body.role !== expectedRole) {
    throw new Error(
      expectedRole === "resident"
        ? "Tài khoản này thuộc vai trò Ban quản lý (Operator), hãy dùng tài khoản Cư dân."
        : "Tài khoản này thuộc vai trò Cư dân (Resident), hãy dùng tài khoản Ban quản lý (Operator).",
    );
  }
  return setDemoRoleSession({
    token: body.access_token,
    role: body.role,
    userId: body.user_id,
    displayName: body.display_name,
  });
}
