import { indexSnapshot, resolveSceneLayout, type SceneLayout } from "@/components/station/engine/sceneLayout";
import { unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { BattleRunBundle, DemoTraceBundle } from "@/lib/interactive/contract";
import { getDemoApiClient } from "@/lib/interactive/sessionStore";

export type BattleScenarioItem = components["schemas"]["Scenario"];
export type BattlePolicyItem = components["schemas"]["PolicyInfo"];
export type BattleRequestBody = components["schemas"]["BattleRequest"];
export type BattleRunResponseDto = components["schemas"]["BattleRunResponse"];

export interface BattleCatalogData {
  scenarios: readonly BattleScenarioItem[];
  policies: readonly BattlePolicyItem[];
}

export interface ValidatedBattleResult {
  bundle: BattleRunBundle;
  layout: SceneLayout;
}

export async function fetchBattleCatalog(signal?: AbortSignal): Promise<BattleCatalogData> {
  const client = getDemoApiClient("operator");
  const [scenarios, policies] = await Promise.all([
    unwrap(client.GET("/api/v1/simulation/scenarios", { signal })),
    unwrap(client.GET("/api/v1/simulation/policies", { signal })),
  ]);
  return {
    scenarios,
    policies,
  };
}

export function chooseDefaultBattlePolicies(
  policies: readonly BattlePolicyItem[],
): { leftPolicyId: string; rightPolicyId: string } {
  if (policies.length === 0) return { leftPolicyId: "", rightPolicyId: "" };
  const primary = policies.find((p) => p.primary);
  const b0 = policies.find((p) => p.policy_id === "B0");
  if (b0 && primary && b0.policy_id !== primary.policy_id) {
    return { leftPolicyId: b0.policy_id, rightPolicyId: primary.policy_id };
  }
  if (policies.length === 1) {
    return { leftPolicyId: policies[0].policy_id, rightPolicyId: "" };
  }
  const first = policies[0].policy_id;
  const second = primary && primary.policy_id !== first ? primary.policy_id : policies[1].policy_id;
  return { leftPolicyId: first, rightPolicyId: second };
}

function validateSideTrace(
  side: DemoTraceBundle,
  expectedPolicyId: string,
  expectedScenarioId: string,
  expectedHorizonMinutes: number,
  layout: SceneLayout,
): void {
  if (side.provenance.policyId !== expectedPolicyId) {
    throw new Error(`Policy trả về (${side.provenance.policyId}) không khớp yêu cầu (${expectedPolicyId}).`);
  }
  if (side.provenance.scenarioId !== expectedScenarioId) {
    throw new Error(`Kịch bản trả về (${side.provenance.scenarioId}) không khớp yêu cầu (${expectedScenarioId}).`);
  }
  if (side.provenance.horizonMinutes !== expectedHorizonMinutes) {
    throw new Error("Thời lượng trace không khớp horizon của Battle response.");
  }
  if (side.frames.length !== expectedHorizonMinutes + 1) {
    throw new Error(`Số khung hình (${side.frames.length}) không khớp horizon (${expectedHorizonMinutes + 1}).`);
  }
  for (let i = 0; i < side.frames.length; i += 1) {
    const frame = side.frames[i];
    if (frame.minuteIndex !== i) {
      throw new Error(`Khung hình lệch mốc phút: kỳ vọng ${i}, nhận ${frame.minuteIndex}.`);
    }
    if (frame.sourceKind !== "battle") {
      throw new Error(`Nguồn khung hình không phải battle: ${frame.sourceKind}.`);
    }
    if (frame.policyId !== expectedPolicyId) {
      throw new Error(`Policy trên khung hình ${i} không khớp (${frame.policyId}).`);
    }
  }
  indexSnapshot(side.frames[0], layout);
  indexSnapshot(side.frames[side.frames.length - 1], layout);
}

export function validateBattleResponse(
  raw: BattleRunResponseDto,
  expected: BattleRequestBody,
): ValidatedBattleResult {
  if (raw.sourceKind !== "battle") {
    throw new Error("Phản hồi Battle thiếu sourceKind='battle'.");
  }
  if (raw.scenarioId !== expected.scenario_id) {
    throw new Error(`Kịch bản phản hồi (${raw.scenarioId}) không khớp yêu cầu (${expected.scenario_id}).`);
  }
  if (!Number.isInteger(raw.horizonMinutes) || raw.horizonMinutes <= 0) {
    throw new Error("Horizon của Battle không hợp lệ.");
  }
  const left = raw.left as unknown as DemoTraceBundle;
  const right = raw.right as unknown as DemoTraceBundle;
  if (!left?.frames?.length || !right?.frames?.length) {
    throw new Error("Kết quả Battle thiếu dữ liệu khung hình.");
  }
  const lp = left.provenance;
  const rp = right.provenance;
  if (lp.policyId === rp.policyId) {
    throw new Error("Hai lượt Battle phải dùng hai policy khác nhau.");
  }
  const sharedKeys = [
    "profileId",
    "scenarioId",
    "seed",
    "scenarioHash",
    "workloadHash",
    "physicalWorkloadHash",
    "catalogContentHash",
    "catalogManifestHash",
    "dcProvider",
    "stationConfigHash",
    "tariffHash",
    "horizonMinutes",
  ] as const;
  for (const key of sharedKeys) {
    if (lp[key] !== rp[key]) {
      throw new Error(`Hai lượt Battle không cùng ${key} — không đảm bảo đối chứng công bằng.`);
    }
  }
  const layout = resolveSceneLayout(left.frames[0].bays);
  validateSideTrace(left, expected.left_policy_id, expected.scenario_id, raw.horizonMinutes, layout);
  validateSideTrace(right, expected.right_policy_id, expected.scenario_id, raw.horizonMinutes, layout);

  return {
    bundle: {
      sourceKind: "battle",
      stationProfileId: raw.stationProfileId,
      scenarioId: raw.scenarioId,
      scenarioName: raw.scenarioName,
      scenarioDescription: raw.scenarioDescription,
      scenarioStartIso: raw.scenarioStartIso,
      seed: raw.seed,
      horizonMinutes: raw.horizonMinutes,
      incidents: raw.incidents,
      left,
      right,
    },
    layout,
  };
}

export async function executeBattleRun(
  body: BattleRequestBody,
  signal?: AbortSignal,
): Promise<ValidatedBattleResult> {
  const client = getDemoApiClient("operator");
  const raw = await unwrap(client.POST("/api/v1/demo/battle", { body, signal }));
  return validateBattleResponse(raw, body);
}
