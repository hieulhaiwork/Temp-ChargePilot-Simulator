"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";

import { ApiClientContext } from "@/lib/api/apiScope";
import type { Role } from "@/lib/auth/session";
import { SessionScopeContext, type SessionScopeValue } from "@/lib/auth/sessionScope";
import { demoFetch } from "@/lib/interactive/connection";
import {
  clearDemoRoleIfCurrent,
  createDemoRoleApiClient,
  getDemoRoleSession,
  isDemoRoleSessionCurrent,
  useDemoRoleSession,
} from "@/lib/interactive/sessionStore";

interface RoleSessionProviderProps {
  role: Role;
  children: ReactNode;
  canWrite?: SessionScopeValue["canWrite"];
}

export function RoleSessionProvider({ role, children, canWrite }: RoleSessionProviderProps) {
  const session = useDemoRoleSession(role);
  return <RoleScope key={`${role}:${session?.generation ?? "anonymous"}`} role={role} session={session} canWrite={canWrite}>{children}</RoleScope>;
}

export const DemoRoleSessionProvider = RoleSessionProvider;

function RoleScope({ role, session, children, canWrite }: RoleSessionProviderProps & { session: ReturnType<typeof useDemoRoleSession> }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false },
          mutations: { retry: 0, networkMode: "always" },
        },
      }),
  );
  useEffect(() => () => {
    void queryClient.cancelQueries();
    queryClient.clear();
  }, [queryClient]);

  const [permission] = useState(() => {
    let active: SessionScopeValue["canWrite"];
    return {
      set: (next: SessionScopeValue["canWrite"]) => { active = next; },
      isCurrent: (candidate: SessionScopeValue["canWrite"]) => candidate === active,
    };
  });
  useLayoutEffect(() => {
    permission.set(canWrite);
    return () => permission.set(undefined);
  }, [canWrite, permission]);

  const allowWrite = useCallback((requiresHold = true) => {
    if (!canWrite || !permission.isCurrent(canWrite) || !session) return false;
    if (!isDemoRoleSessionCurrent(role, session.generation)) {
      clearDemoRoleIfCurrent(role, session.generation);
      return false;
    }
    return canWrite(requiresHold);
  }, [canWrite, permission, role, session]);

  const fetcher = useCallback<typeof fetch>((input, init) => {
    const method = init?.method ?? (input instanceof Request ? input.method : "GET");
    if (!canWrite || method === "GET" || method === "HEAD") return demoFetch(input, init);
    const path = new URL(input instanceof Request ? input.url : String(input)).pathname;
    const requiresHold = role !== "resident" || !(
      path === "/api/v1/resident/profile" ||
      path === "/api/v1/resident/notifications" ||
      path.startsWith("/api/v1/resident/notifications/")
    );
    return demoFetch(input, init, () => {
      if (!allowWrite(requiresHold)) throw new Error("Chưa xác minh Live hoặc phiên tạm dừng đã hết hiệu lực.");
    });
  }, [allowWrite, canWrite, role]);

  const scopeValue = useMemo<SessionScopeValue>(() => ({
    session,
    getSession: () => getDemoRoleSession(role),
    clearSessionIfCurrent: (generation: number | undefined) => clearDemoRoleIfCurrent(role, generation),
    fetcher,
    canWrite: canWrite ? allowWrite : undefined,
  }), [allowWrite, canWrite, fetcher, role, session]);
  const client = useMemo(() => createDemoRoleApiClient(role, fetcher, session), [fetcher, role, session]);

  return (
    <QueryClientProvider client={queryClient}>
      <SessionScopeContext.Provider value={scopeValue}>
        <ApiClientContext.Provider value={client}>{children}</ApiClientContext.Provider>
      </SessionScopeContext.Provider>
    </QueryClientProvider>
  );
}
