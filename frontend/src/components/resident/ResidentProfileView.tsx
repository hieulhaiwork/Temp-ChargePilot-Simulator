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
  const vehicles = useQuery({
    queryKey: ["catalog", "vehicles"],
    queryFn: () => unwrap(api.GET("/api/v1/vehicles")),
    staleTime: 5 * 60_000,
  });

  const [draft, setDraft] = useState<Profile>(profile);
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
            vehicle_model: next.vehicle_model,
            default_soc_target: next.default_soc_target,
            consent: next.consent,
          },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(["resident", "profile"], saved);
      setDraft(saved);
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
          <span className="font-semibold text-slate-300">Xe mặc định</span>
          <select
            value={draft.vehicle_model ?? ""}
            onChange={(e) => setDraft({ ...draft, vehicle_model: e.target.value || null })}
            className="rounded-lg border border-white/15 bg-[#16212b] px-2 py-2 text-xs text-white"
          >
            <option value="">Chưa chọn</option>
            {vehicles.data?.map((v) => (
              <option key={v.vehicle_model} value={v.vehicle_model}>
                {v.display_name}
              </option>
            ))}
          </select>
        </label>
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
  return <ProfileEditor key={profile.data.display_name} profile={profile.data} liveReady={liveReady} onSavingChange={onSavingChange} />;
}
