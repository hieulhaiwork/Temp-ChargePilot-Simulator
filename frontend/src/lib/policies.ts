/**
 * Policy của Planning Core lấy từ registry backend (GET /api/v1/simulation/policies — Final Acceptance §4.1).
 * Không có danh sách cứng: policy mới đăng ký ở `src/optimizer/registry.py` tự hiện trong dropdown, gửi đi bằng `policy_id`.
 */
import type { components } from "@/lib/api/schema";

export type PolicyInfo = components["schemas"]["PolicyInfo"];

export type PolicyOption = { id: string; label: string };

/** Nhãn dropdown: `id · mô tả` (+ version nếu không phải "1", + "thử nghiệm" nếu không phải bản đóng băng). */
export function policyLabel(policy: PolicyInfo): string {
  const parts = [policy.policy_id];
  if (policy.description) parts.push(policy.description);
  let label = parts.join(" · ");
  if (policy.version !== "1") label += ` (v${policy.version})`;
  if (!policy.frozen) label += " — thử nghiệm";
  if (policy.primary) label += " (mặc định)";
  return label;
}

export function policyOptions(policies: PolicyInfo[] | undefined): PolicyOption[] {
  return (policies ?? []).map((p) => ({ id: p.policy_id, label: policyLabel(p) }));
}

/** Dùng lựa chọn hợp lệ của người dùng, rồi đến policy được runtime đánh dấu hoặc policy đầu tiên. */
export function selectedPolicy(policies: PolicyInfo[] | undefined, chosen: string): string {
  const ids = (policies ?? []).map((p) => p.policy_id);
  if (chosen && ids.includes(chosen)) return chosen;
  return policies?.find((policy) => policy.primary)?.policy_id ?? ids[0] ?? "";
}

/** Id policy của một run / lịch: `policy_id` (registry, có cả policy mới); `strategy` chỉ là enum cũ B0–M3b. */
export function policyOf(item: { policy_id?: string | null; strategy?: string | null }): string {
  return item.policy_id ?? item.strategy ?? "?";
}

/** Product Polish: tên hiển thị của policy (backend `display_name`), không có thì dùng id. */
export function policyDisplayName(policy: { policy_id: string; display_name?: string | null }): string {
  return policy.display_name || policyNameOf(policy.policy_id);
}

/** Bảng id → tên hiển thị cho các nơi chỉ có `policyId` (kết quả Battle); id lạ giữ nguyên. */
export function policyNameLookup(
  policies: readonly { policy_id: string; display_name?: string | null }[],
): (policyId: string) => string {
  const names = new Map(policies.map((p) => [p.policy_id, policyDisplayName(p)]));
  return (policyId) => names.get(policyId) ?? policyNameOf(policyId);
}

/**
 * Product Polish: tên hiển thị theo mã nội bộ — bản sao của backend `src/services/policy_display.py` DISPLAY_NAMES
 * (test backend kiểm tra hai bảng giống hệt). Dùng ở các màn không có catalog (thanh Live, khung 3D, thẻ xe).
 * Mã nội bộ (B0, M3a, RT3-C2, …) không hiển thị cho người dùng; chỉ dùng làm giá trị gửi API và truy vết.
 */
export const POLICY_DISPLAY_NAMES: Readonly<Record<string, string>> = {
  "B0": "FCFS + Equal Share",
  "M3a": "FIFO/LLF + Rolling LP",
  "RT3-C2": "Lookahead/LLF + LP V2",
  "LAB2-BBF": "BBF/LLF + Taper-aware LP",
  "M3a-RCL": "FIFO/LLF + Rolling LP + Reclaim",
};

/** Tên hiển thị của một mã policy; mã chưa có tên giữ nguyên (chỉ gặp khi cấu hình ngoài danh mục đã duyệt). */
export function policyNameOf(policyId: string | null | undefined): string {
  if (!policyId) return "";
  return POLICY_DISPLAY_NAMES[policyId] ?? policyId;
}
