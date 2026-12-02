"use client";

/**
 * Quản lý chuyển đổi phiên đăng nhập ngầm cho luồng `/demo` (Cư dân ↔ Ban quản lý)
 * mà vẫn bảo toàn 100% phân quyền JWT thật phía backend (ADR-006).
 *
 * - KHÔNG hardcode mật khẩu trong repo.
 * - Có thể cấu hình tự động qua biến môi trường local (`.env.local`):
 *     NEXT_PUBLIC_DEMO_RESIDENT_EMAIL / NEXT_PUBLIC_DEMO_RESIDENT_PASSWORD
 *     NEXT_PUBLIC_DEMO_OPERATOR_EMAIL / NEXT_PUBLIC_DEMO_OPERATOR_PASSWORD
 * - Hoặc người thuyết trình nhập 1 lần duy nhất trước giờ demo; sau đó chuyển qua lại giữa
 *   Phần 1 (Cư dân) và Phần 2 (Ban quản lý) tức thì mà không cần đăng xuất/đăng nhập lại.
 */

import { getSession, setSession, type Role, type Session } from "@/lib/auth/session";
import { API_PREFIX, API_URL } from "@/lib/env";

const roleSessions: Partial<Record<Role, Session>> = {};

function getEnvCreds(role: Role): { email: string; password: string } | null {
  if (role === "resident") {
    const email = process.env.NEXT_PUBLIC_DEMO_RESIDENT_EMAIL?.trim();
    const password = process.env.NEXT_PUBLIC_DEMO_RESIDENT_PASSWORD;
    return email && password ? { email, password } : null;
  }
  const email = process.env.NEXT_PUBLIC_DEMO_OPERATOR_EMAIL?.trim();
  const password = process.env.NEXT_PUBLIC_DEMO_OPERATOR_PASSWORD;
  return email && password ? { email, password } : null;
}

/** Nạp phiên hiện tại từ sessionStorage (nếu người dùng đã login từ `/login`) vào cache theo vai trò. */
export function absorbCurrentSession(): void {
  const cur = getSession();
  if (cur) {
    roleSessions[cur.role] = {
      token: cur.token,
      role: cur.role,
      userId: cur.userId,
      displayName: cur.displayName,
    };
  }
}

export function getCachedRoleSession(role: Role): Session | null {
  absorbCurrentSession();
  return roleSessions[role] ?? null;
}

export async function loginDemoAccount(email: string, password: string): Promise<Session> {
  const res = await fetch(`${API_URL}${API_PREFIX}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: email.trim(), password }),
  });
  if (!res.ok) {
    throw new Error(res.status === 401 ? "Sai email hoặc mật khẩu." : `Lỗi đăng nhập (${res.status}).`);
  }
  const data = (await res.json()) as {
    access_token: string;
    role: Role;
    user_id: string;
    display_name: string;
  };
  const session: Session = {
    token: data.access_token,
    role: data.role,
    userId: data.user_id,
    displayName: data.display_name,
  };
  roleSessions[session.role] = session;
  return session;
}

/**
 * Chuyển sang vai trò đích (`resident` hoặc `operator`) một cách liền mạch:
 *  1. Nếu đã có token trong RAM cho vai trò đó → kích hoạt ngay (`setSession`).
 *  2. Nếu có biến môi trường `NEXT_PUBLIC_DEMO_*` → tự đăng nhập ngầm.
 *  3. Trả về `Session` nếu thành công, hoặc `null` nếu cần người thuyết trình kết nối 1 lần.
 */
export async function ensureDemoRole(role: Role): Promise<Session | null> {
  absorbCurrentSession();
  const cached = roleSessions[role];
  if (cached) {
    if (getSession()?.token !== cached.token) {
      setSession(cached);
    }
    return cached;
  }

  const creds = getEnvCreds(role);
  if (!creds) return null;

  try {
    const session = await loginDemoAccount(creds.email, creds.password);
    if (session.role !== role) return null;
    setSession(session);
    return session;
  } catch {
    return null;
  }
}
