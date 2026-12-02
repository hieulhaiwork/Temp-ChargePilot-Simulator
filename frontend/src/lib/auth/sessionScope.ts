"use client";

import { createContext, useContext } from "react";

import {
  clearSessionIfCurrent,
  getSession,
  useSession,
  type Session,
} from "@/lib/auth/session";

export type ScopedSession = Session & { generation: number };

export interface SessionScopeValue {
  readonly session: ScopedSession | null | undefined;
  readonly getSession: () => ScopedSession | null;
  readonly clearSessionIfCurrent: (generation: number | undefined) => void;
  readonly fetcher?: typeof fetch;
}

export const SessionScopeContext = createContext<SessionScopeValue | null>(null);

/**
 * Trả về phiên theo ngữ cảnh (RAM riêng cho /demo nếu có `DemoRoleSessionProvider`,
 * mặc định giữ nguyên 100% hành vi sessionStorage của sản phẩm).
 */
export function useSessionScope(): SessionScopeValue {
  const scoped = useContext(SessionScopeContext);
  const globalSession = useSession();
  if (scoped) return scoped;
  return {
    session: globalSession,
    getSession,
    clearSessionIfCurrent,
  };
}
