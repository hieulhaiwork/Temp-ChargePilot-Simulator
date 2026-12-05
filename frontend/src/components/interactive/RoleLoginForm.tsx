"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import type { Role } from "@/lib/auth/session";
import { verifyDemoBackend } from "@/lib/interactive/connection";
import { loginLocalOperator, loginRoleCredentials, registerResident } from "@/lib/interactive/sessionStore";

export function RoleLoginForm({ role }: { role: Role }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [name, setName] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [bootstrap, setBootstrap] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const login = useRef<AbortController | null>(null);
  const label = role === "resident" ? "Cư dân" : "Operator";

  useEffect(() => {
    const controller = new AbortController();
    if (role === "operator") {
      void verifyDemoBackend(controller.signal)
        .then((capability) => {
          if (!controller.signal.aborted) setBootstrap(capability.localOperatorBootstrap);
        })
        .catch(() => { /* Credential login still verifies the backend before sending. */ });
    }
    return () => {
      controller.abort();
      login.current?.abort();
    };
  }, [role]);

  const submit = async (local: boolean) => {
    if (login.current || (!local && (!email.trim() || !password))) return;
    const controller = new AbortController();
    login.current = controller;
    setBusy(true);
    setError(null);
    try {
      if (registering && role === "resident") {
        if ([...password].length < 6 || [...password].length > 256 || password !== confirmation || !name.trim()) {
          throw new Error("Tên hiển thị và mật khẩu 6–256 ký tự phải hợp lệ; xác nhận phải trùng khớp.");
        }
        await registerResident(email.trim(), name.trim(), password, confirmation, controller.signal);
      } else if (local) await loginLocalOperator(controller.signal);
      else await loginRoleCredentials(role, email.trim(), password, controller.signal);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Không thể đăng nhập.");
    } finally {
      if (login.current === controller) login.current = null;
      if (!controller.signal.aborted) {
        setBusy(false);
        setPassword("");
        setConfirmation("");
      }
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submit(false);
  };

  const fieldClass = "rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400";
  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 p-4">
      {role === "operator" && bootstrap && (
        <button type="button" disabled={busy} onClick={() => void submit(true)}
          className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 disabled:opacity-50">
          {busy ? "Đang mở phiên…" : "Vào vận hành cục bộ"}
        </button>
      )}
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Email {label}</span>
        <input type="email" autoComplete="username" required value={email} disabled={busy}
          onChange={(event) => setEmail(event.target.value)} className={fieldClass} />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Mật khẩu</span>
        <input type="password" autoComplete={registering ? "new-password" : "current-password"} minLength={registering ? 6 : undefined} maxLength={256} required value={password} disabled={busy}
          onChange={(event) => setPassword(event.target.value)} className={fieldClass} />
      </label>
      {registering && role === "resident" && <>
        <label className="flex flex-col gap-1">
          <span className="text-[11px] font-semibold text-slate-300">Tên hiển thị</span>
          <input required maxLength={80} autoComplete="name" value={name} disabled={busy} onChange={e => setName(e.target.value)} className={fieldClass} />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[11px] font-semibold text-slate-300">Xác nhận mật khẩu (6–256 ký tự)</span>
          <input type="password" autoComplete="new-password" required minLength={6} maxLength={256} value={confirmation} disabled={busy} onChange={e => setConfirmation(e.target.value)} className={fieldClass} />
        </label>
        <p className="text-[11px] text-slate-400">Tài khoản Resident cho Showcase biệt lập. Không dùng email/mật khẩu thật cần bảo mật; chưa có xác minh email.</p>
      </>}
      {role === "operator" && <p className="text-[11px] text-slate-400">Tài khoản Operator do quản trị viên cấp qua Launcher. Đăng xuất không dừng hệ thống.</p>}
      {error && <div role="alert" className="rounded-lg border border-rose-400/40 bg-rose-950/70 px-3 py-2 text-[11px] text-rose-200">{error}</div>}
      <button type="submit" disabled={busy || !email.trim() || !password}
        className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50">
        {busy ? "Đang xử lý…" : registering ? "Tạo tài khoản Resident" : `Đăng nhập ${label}`}
      </button>
      {role === "resident" && <button type="button" disabled={busy} onClick={() => { setRegistering(v => !v); setError(null); setPassword(""); setConfirmation(""); }} className="rounded-lg border border-emerald-400/30 px-3 py-2 font-semibold text-emerald-200">
        {registering ? "Đã có tài khoản? Đăng nhập" : "Chưa có tài khoản? Đăng ký"}
      </button>}
    </form>
  );
}
