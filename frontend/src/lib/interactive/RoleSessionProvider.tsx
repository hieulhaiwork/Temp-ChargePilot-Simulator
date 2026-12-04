"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";

import { ReconnectingSocket } from "@/lib/ws/client";
import { ApiClientContext } from "@/lib/api/apiScope";
import type { Role } from "@/lib/auth/session";
import { SessionScopeContext, type SessionScopeValue } from "@/lib/auth/sessionScope";
import { demoFetch, verifyDemoBackend } from "@/lib/interactive/connection";
import {
  clearDemoRoleIfCurrent,
  createDemoRoleApiClient,
  getDemoRoleSession,
  isDemoRoleSessionCurrent,
  useDemoRoleSession,
  updateDemoDisplayName,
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

  // Resident feeds are independent of the operator feed. Only the current
  // account receives account_changed; shared occupancy contains no PII.
  useEffect(() => {
    if (role !== "resident" || !session) return;
    const controller = new AbortController();
    let socket: ReconnectingSocket | undefined;
    const stillCurrent = () => !controller.signal.aborted && isDemoRoleSessionCurrent(role, session.generation);
    const refresh = () => { if (stillCurrent()) void queryClient.invalidateQueries({ queryKey: ["resident"] }); };
    void verifyDemoBackend(controller.signal).then((connection) => {
      if (!stillCurrent() || !connection.runId || connection.runStatus !== "active") return;
      socket = new ReconnectingSocket({
        url: `${connection.ws}/api/v1/ws/resident`,
        expectedRunId: connection.runId,
        getToken: () => stillCurrent() ? session.token : null,
        onReconnect: refresh,
        onMessage: (message) => {
          if (!stillCurrent()) return;
          if (message.type === "site_occupancy") {
            // Occupancy changes can also mean our own booking progressed.
            refresh();
          } else if (message.type !== "pong") {
            refresh();
            if (message.type === "account_changed") {
              void queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
              const accountClient = createDemoRoleApiClient(role, demoFetch, session);
              void accountClient.GET("/api/v1/auth/me", { signal: controller.signal }).then(({ data }) => {
                if (data && stillCurrent()) updateDemoDisplayName(role, session.generation, data.display_name);
              }).catch(() => {});
            }
          }
        },
        onStatus: (status) => {
          if (!stillCurrent()) return;
          if (status === "unauthorized" || status === "forbidden") clearDemoRoleIfCurrent(role, session.generation);
          if (status === "stale_run") void verifyDemoBackend(controller.signal).catch(() => {});
        },
      });
      socket.start();
    }).catch(() => {});
    return () => { controller.abort(); socket?.stop(); };
  }, [queryClient, role, session]);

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
