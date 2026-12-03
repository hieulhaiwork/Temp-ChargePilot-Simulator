"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import type { Role } from "@/lib/auth/session";
import { verifyDemoBackend } from "@/lib/interactive/connection";
import { loginDemoRole } from "@/lib/interactive/sessionStore";

export function RoleLoginForm({ role }: { role: Role }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const login = useRef<AbortController | null>(null);
  const isResident = role === "resident";

  useEffect(() => {
    const controller = new AbortController();
    void verifyDemoBackend(controller.signal)
      .then(() => {
        if (!controller.signal.aborted) setReady(true);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Máy chủ Live chưa sẵn sàng.");
        }
      });
    return () => {
      controller.abort();
      login.current?.abort();
    };
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy) return;
    setError(null);
    setBusy(true);
    try {
      login.current?.abort();
      const controller = new AbortController();
      login.current = controller;
      await loginDemoRole(role, email, password, controller.signal);
      setPassword("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 p-4">
      <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-[11.5px] leading-relaxed text-amber-100">
        <b>Đăng nhập {isResident ? "Cư dân (Resident)" : "Ban quản lý (Operator)"}:</b> Phiên xác thực lưu biệt lập
        trong RAM cho từng vai trò, không ghi đè phiên của vai trò còn lại.
      </div>
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Email {isResident ? "Cư dân" : "Operator"}</span>
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder={isResident ? "resident@..." : "operator@..."}
          className="rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Mật khẩu</span>
        <input
          type="password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400"
        />
      </label>
      {error && (
        <div role="alert" className="rounded-lg border border-rose-400/40 bg-rose-950/70 px-3 py-2 text-[11px] text-rose-200">
          {error}
        </div>
      )}
      <button
        type="submit"
        disabled={busy || !ready}
        className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
      >
        {busy ? "Đang xác thực…" : `Đăng nhập ${isResident ? "Cư dân" : "Operator"}`}
      </button>
    </form>
  );
}
