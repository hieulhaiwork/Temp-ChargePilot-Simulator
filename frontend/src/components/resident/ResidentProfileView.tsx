"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLayoutEffect, useState, type FormEvent } from "react";

import { ErrorPanel } from "@/components/system/ErrorPanel";
import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useCanWrite } from "@/lib/auth/sessionScope";

type Profile = components["schemas"]["ResidentProfile"];

function ProfileEditor({
  profile,
  liveReady,
  onSavingChange,
}: {
  profile: Profile;
  liveReady: boolean;
  onSavingChange?: (saving: boolean) => void;
}) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const [localDraft, setDraft] = useState<Profile | null>(null);
  const draft = localDraft ?? profile;
  const consent = draft.consent ?? {
    max_start_delay_minutes: 30,
    allow_power_reduction: true,
    emergency_curtailment: true,
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(profile);

  const save = useMutation({
    mutationFn: (next: Profile) =>
      unwrap(
        api.PUT("/api/v1/resident/profile", {
          body: {
            display_name: next.display_name.trim(),
            default_soc_target: next.default_soc_target,
            consent: next.consent,
          },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(["resident", "profile"], saved);
      setDraft(null);
    },
  });
  useLayoutEffect(() => {
    onSavingChange?.(save.isPending);
  }, [onSavingChange, save.isPending]);
  useLayoutEffect(() => () => onSavingChange?.(false), [onSavingChange]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!liveReady || !canWrite(false) || save.isPending || !dirty || !draft.display_name.trim()) return;
    save.mutate(draft);
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 p-3 text-xs text-slate-100">
      <label className="flex flex-col gap-1">
        <span className="font-semibold text-slate-300">Tên hiển thị</span>
        <input
          value={draft.display_name}
          maxLength={80}
          onChange={(e) => setDraft({ ...draft, display_name: e.target.value })}
          className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-2 text-xs text-white"
        />
      </label>

      <div className="grid grid-cols-2 gap-2">
        <label className="flex flex-col gap-1">
          <span className="font-semibold text-slate-300">Mức pin mặc định (%)</span>
          <input
            type="number"
            min={1}
            max={100}
            value={draft.default_soc_target ?? ""}
            onChange={(e) =>
              setDraft({ ...draft, default_soc_target: e.target.value ? Number(e.target.value) : null })
            }
            className="rounded-lg border border-white/15 bg-[#16212b] px-2.5 py-2 text-xs text-white"
          />
        </label>
      </div>

      <div className="flex flex-col gap-2 rounded-xl border border-white/10 bg-white/5 p-3">
        <span className="font-bold text-slate-200">Phạm vi đồng ý trước</span>
        <label className="flex items-center justify-between gap-2 text-[11px]">
          <span>Lùi giờ bắt đầu tối đa</span>
          <select
            value={consent.max_start_delay_minutes}
            onChange={(e) =>
              setDraft({ ...draft, consent: { ...consent, max_start_delay_minutes: Number(e.target.value) } })
            }
            className="rounded border border-white/15 bg-[#16212b] px-2 py-1 text-white"
          >
            {[0, 15, 30, 60, 120].map((m) => (
              <option key={m} value={m}>
                {m ? `${m} phút` : "Giữ nguyên giờ"}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center justify-between gap-2 text-[11px]">
          <span>Cho phép giảm công suất nếu vẫn kịp hạn</span>
          <input
            type="checkbox"
            checked={consent.allow_power_reduction}
            onChange={(e) =>
              setDraft({ ...draft, consent: { ...consent, allow_power_reduction: e.target.checked } })
            }
          />
        </label>
        <label className="flex items-center justify-between gap-2 text-[11px]">
          <span>Bảo vệ khẩn cấp khi sụt nguồn</span>
          <input
            type="checkbox"
            checked={consent.emergency_curtailment}
            onChange={(e) =>
              setDraft({ ...draft, consent: { ...consent, emergency_curtailment: e.target.checked } })
            }
          />
        </label>
      </div>

      {save.isError && <ErrorPanel error={save.error} />}

      <div className="flex items-center justify-between gap-2">
        <span role="status" className="text-[11px] text-slate-300">
          {!liveReady
            ? "Chờ xác minh Live để lưu thay đổi."
            : save.isSuccess && !dirty ? "Đã lưu hồ sơ." : dirty ? "Có thay đổi chưa lưu." : ""}
        </span>
        <button
          type="submit"
          disabled={!liveReady || !dirty || save.isPending}
          className="rounded-lg bg-emerald-500 px-3 py-1.5 font-bold text-slate-950 disabled:opacity-45"
        >
          {save.isPending ? "Đang lưu…" : "Lưu thay đổi"}
        </button>
      </div>
    </form>
  );
}

export function ResidentProfileView({
  liveReady = false,
  onSavingChange,
}: {
  liveReady?: boolean;
  onSavingChange?: (saving: boolean) => void;
}) {
  const api = useApiClient();
  const [profileSaving, setProfileSaving] = useState(false);
  const [carSaving, setCarSaving] = useState(false);
  useLayoutEffect(() => { onSavingChange?.(profileSaving || carSaving); }, [onSavingChange, profileSaving, carSaving]);
  useLayoutEffect(() => () => onSavingChange?.(false), [onSavingChange]);
  const profile = useQuery({
    queryKey: ["resident", "profile"],
    queryFn: () => unwrap(api.GET("/api/v1/resident/profile")),
  });

  if (profile.isPending) {
    return <p role="status" className="p-4 text-xs text-slate-300">Đang tải hồ sơ cư dân…</p>;
  }
  if (profile.isError || !profile.data) {
    return (
      <div className="p-3">
        <ErrorPanel error={profile.error} onRetry={() => void profile.refetch()} />
      </div>
    );
  }
  return <>
    <ProfileEditor key={profile.data.user_id} profile={profile.data} liveReady={liveReady} onSavingChange={setProfileSaving} />
    <OwnedVehiclesEditor liveReady={liveReady} onSavingChange={setCarSaving} />
  </>;
}

function OwnedVehiclesEditor({ liveReady, onSavingChange }: { liveReady: boolean; onSavingChange: (saving: boolean) => void }) {
  const api = useApiClient();
  const canWrite = useCanWrite();
  const queryClient = useQueryClient();
  const cars = useQuery({ queryKey: ["resident", "owned-vehicles"], queryFn: () => unwrap(api.GET("/api/v1/resident/vehicles")) });
  const models = useQuery({ queryKey: ["catalog", "vehicles"], queryFn: () => unwrap(api.GET("/api/v1/vehicles")), staleTime: 300_000 });
  const [model, setModel] = useState("");
  const [nickname, setNickname] = useState("");
  const [renameId, setRenameId] = useState<string | null>(null);
  const [rename, setRename] = useState("");
  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["resident", "owned-vehicles"] }),
      queryClient.invalidateQueries({ queryKey: ["resident", "profile"] }),
      queryClient.invalidateQueries({ queryKey: ["auth", "me"] }),
    ]);
  };
  const mutation = useMutation({
    mutationFn: async (action: { kind: "add" } | { kind: "archive" | "default" | "rename"; id: string }) => {
      if (!liveReady || !canWrite(false)) throw new Error("Chờ xác minh Live.");
      if (action.kind === "add") {
        await unwrap(api.POST("/api/v1/resident/vehicles", { body: { vehicle_model: model, nickname: nickname.trim(), is_default: !cars.data?.length } }));
      } else if (action.kind === "archive") {
        await unwrap(api.DELETE("/api/v1/resident/vehicles/{vehicle_id}", { params: { path: { vehicle_id: action.id } } }));
      } else {
        await unwrap(api.PATCH("/api/v1/resident/vehicles/{vehicle_id}", {
          params: { path: { vehicle_id: action.id } },
          body: action.kind === "default" ? { is_default: true } : { nickname: rename.trim() },
        }));
      }
    },
    onSuccess: async () => { setNickname(""); setRenameId(null); await refresh(); },
  });
  useLayoutEffect(() => { onSavingChange(mutation.isPending); }, [onSavingChange, mutation.isPending]);
  useLayoutEffect(() => () => onSavingChange(false), [onSavingChange]);
  const disabled = !liveReady || mutation.isPending;
  return <section className="flex flex-col gap-2 border-t border-white/10 p-3 text-xs text-slate-100">
    <h3 className="font-bold">Xe của tôi</h3>
    {cars.isError && <ErrorPanel error={cars.error} />}
    {cars.data?.length === 0 && <p>Chưa có xe. Thêm xe để đặt lịch.</p>}
    {cars.data?.map((car) => <div key={car.vehicle_id} className="rounded border border-white/15 p-2">
      <p className="font-semibold">{car.nickname} · {car.display_name}{car.is_default ? " (mặc định)" : ""}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {!car.is_default && <button type="button" disabled={disabled} onClick={() => mutation.mutate({ kind: "default", id: car.vehicle_id })}>Đặt mặc định</button>}
        <button type="button" disabled={disabled} onClick={() => { setRenameId(car.vehicle_id); setRename(car.nickname); }}>Đổi tên</button>
        <button type="button" disabled={disabled} onClick={() => {
          if (window.confirm("Lưu trữ xe này? Lịch sử sạc được giữ lại.")) mutation.mutate({ kind: "archive", id: car.vehicle_id });
        }}>Lưu trữ</button>
      </div>
      {renameId === car.vehicle_id && <div className="mt-2 flex gap-2">
        <input aria-label="Tên xe mới" maxLength={80} value={rename} onChange={(e) => setRename(e.target.value)} className="min-w-0 flex-1 rounded bg-[#16212b] px-2 py-1" />
        <button type="button" disabled={disabled || !rename.trim()} onClick={() => mutation.mutate({ kind: "rename", id: car.vehicle_id })}>Lưu tên</button>
      </div>}
    </div>)}
    <label className="flex flex-col gap-1">Mẫu xe mới
      <select value={model} onChange={(e) => setModel(e.target.value)} className="rounded bg-[#16212b] p-2">
        <option value="">Chọn mẫu xe</option>
        {models.data?.map((v) => <option key={v.vehicle_model} value={v.vehicle_model}>{v.display_name}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1">Tên xe
      <input value={nickname} maxLength={80} onChange={(e) => setNickname(e.target.value)} className="rounded bg-[#16212b] p-2" />
    </label>
    <button type="button" disabled={disabled || !model || !nickname.trim()} onClick={() => mutation.mutate({ kind: "add" })}
      className="rounded bg-emerald-500 px-3 py-2 font-bold text-slate-950 disabled:opacity-40">Thêm xe</button>
    {mutation.isError && <ErrorPanel error={mutation.error} />}
  </section>;
}
