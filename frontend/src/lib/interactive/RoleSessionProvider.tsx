"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { ApiClientContext } from "@/lib/api/apiScope";
import type { Role } from "@/lib/auth/session";
import { SessionScopeContext } from "@/lib/auth/sessionScope";
import { demoFetch } from "@/lib/interactive/connection";
import {
  clearDemoRoleIfCurrent,
  getDemoApiClient,
  getDemoRoleSession,
  useDemoRoleSession,
} from "@/lib/interactive/sessionStore";

export function RoleSessionProvider({ role, children }: { role: Role; children: ReactNode }) {
  const session = useDemoRoleSession(role);
  return <RoleScope key={`${role}:${session?.generation ?? "anonymous"}`} role={role} session={session}>{children}</RoleScope>;
}

export const DemoRoleSessionProvider = RoleSessionProvider;

function RoleScope({ role, session, children }: { role: Role; session: ReturnType<typeof useDemoRoleSession>; children: ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false },
          mutations: { retry: 0 },
        },
      }),
  );
  useEffect(() => () => {
    void queryClient.cancelQueries();
    queryClient.clear();
  }, [queryClient]);

  const scopeValue = useMemo(
    () => ({
      session,
      getSession: () => getDemoRoleSession(role),
      clearSessionIfCurrent: (generation: number | undefined) => clearDemoRoleIfCurrent(role, generation),
      fetcher: demoFetch,
    }),
    [role, session],
  );

  const client = useMemo(() => getDemoApiClient(role), [role]);

  return (
    <QueryClientProvider client={queryClient}>
      <SessionScopeContext.Provider value={scopeValue}>
        <ApiClientContext.Provider value={client}>{children}</ApiClientContext.Provider>
      </SessionScopeContext.Provider>
    </QueryClientProvider>
  );
}
