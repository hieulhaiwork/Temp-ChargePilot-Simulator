"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";

import { ApiClientContext } from "@/lib/api/apiScope";
import type { Role } from "@/lib/auth/session";
import { SessionScopeContext } from "@/lib/auth/sessionScope";
import {
  clearDemoRoleIfCurrent,
  getDemoApiClient,
  getDemoRoleSession,
  useDemoRoleSession,
} from "@/lib/demo/demoSessionStore";

export function DemoRoleSessionProvider({ role, children }: { role: Role; children: ReactNode }) {
  const session = useDemoRoleSession(role);
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false },
          mutations: { retry: 0 },
        },
      }),
  );

  const scopeValue = useMemo(
    () => ({
      session,
      getSession: () => getDemoRoleSession(role),
      clearSessionIfCurrent: (generation: number | undefined) => clearDemoRoleIfCurrent(role, generation),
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
