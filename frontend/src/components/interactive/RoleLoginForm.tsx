"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import type { Role } from "@/lib/auth/session";
import { listDemoPersonas, loginDemoRole, type DemoPersona } from "@/lib/interactive/sessionStore";

export function RoleLoginForm({ role }: { role: Role }) {
  const [personas, setPersonas] = useState<DemoPersona[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const login = useRef<AbortController | null>(null);
  const label = role === "resident" ? "Cư dân" : "Operator";
  const choices = personas.filter((persona) => persona.role === role);
  const selected = choices.find((persona) => persona.persona_id === selectedId) ?? choices[0];

  useEffect(() => {
    const controller = new AbortController();
    void listDemoPersonas(role, controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return;
        setPersonas(items);
        setError(items.length ? null : "Chưa có nhân vật cho vai trò này.");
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
  }, [role]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || login.current) return;
    const controller = new AbortController();
    login.current = controller;
    setBusy(true);
    setError(null);
    try {
      await loginDemoRole(role, selected.persona_id, controller.signal);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Không thể mở phiên demo.");
    } finally {
      if (login.current === controller) login.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 p-4">
      <label className="flex flex-col gap-1">
        <span className="text-[11px] font-semibold text-slate-300">Nhân vật {label}</span>
        <select
          value={selected?.persona_id ?? ""}
          disabled={busy || !selected}
          onChange={(event) => setSelectedId(event.target.value)}
          className="rounded-lg border border-white/15 bg-[#16212b] px-3 py-2 text-xs text-white outline-none focus:border-emerald-400"
        >
          {!selected && <option value="">{error ? "Chưa tải được nhân vật" : "Đang tải nhân vật…"}</option>}
          {choices.map((persona) => (
            <option key={persona.persona_id} value={persona.persona_id}>
              {persona.vehicle_model ? `${persona.display_name} · ${persona.vehicle_model}` : persona.display_name}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <div role="alert" className="rounded-lg border border-rose-400/40 bg-rose-950/70 px-3 py-2 text-[11px] text-rose-200">
          {error}
        </div>
      )}
      <button
        type="submit"
        disabled={busy || !selected}
        className="rounded-lg bg-emerald-500 px-3 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
      >
        {busy ? "Đang mở phiên…" : `Vào vai ${label}`}
      </button>
    </form>
  );
}
