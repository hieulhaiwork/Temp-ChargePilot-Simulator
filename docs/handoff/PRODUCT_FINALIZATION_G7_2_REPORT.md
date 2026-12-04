# PRODUCT FINALIZATION — G7.2 v2 remediation

- Status: `G7_2_V2_PARTIAL_R1`
- Date: 2026-12-04
- Agent: Copilot Coding Agent (takeover G7.2 v2)
- Predecessor: G7.1 v2 accepted local; G7.2 v1 review at mirror `dea744d9af736a71538d63b9b4ddf7ed865c95be`
- Human decision: activate `vinfast_profiles_v0_1` explicitly for VF3, VF8, and VF9

## R0 — takeover baseline

| Requirement | Status | Evidence |
|---|---|---|
| AGENTS/HANDOFF/PROJECT_CONTEXT read | PASS | Repository takeover protocol |
| Actual Git state | PASS | Branch `feature/demo-showcase`, HEAD `b05054f53b039434cfefcf46fb4a89ad882a4430`; 51 tracked dirty files and 9 untracked files recorded in the checkpoint |
| Protected hashes | PASS | tariff, vehicles, charging requests, and thresholds match the R0 SHA-256 values |
| Baseline profile suite | PASS | `27 passed` for `src/simulator/tests/test_vehicle_profiles.py` under `.simulator` Python 3.12.3 |
| Report created | PASS | This file |

## R1–R4 checkpoint table

| Checkpoint | Status | Evidence / remaining work |
|---|---|---|
| R1 explicit provider/provenance | PARTIAL | Product station now sets explicit `planning.dc_charging_model=vinfast_profiles_v0_1`; runtime no longer upgrades provider from `snapshot.versioned`; benchmark has explicit `--dc-provider` modes. PG composition tests and full R1 parity matrix are NOT_RUN because Docker/PostgreSQL test is unavailable |
| R2 PG product integration | PENDING | Real PG product fixture and PG1–PG10 matrix not yet completed |
| R3 KPI before/after | PENDING | 8 matched runs and exact G7.1 baseline evidence not yet recorded |
| R4 full verification/handoff | PENDING | Full backend, eval, minimal simulator, frontend, and runtime smoke not yet run |

## Protected inventory

- `config/tariff.yaml`: SHA-256 `5112863f7100a893eb7374f1986e9395260d88316e863cddf568c582fb1e0111`
- `config/vehicles.yaml`: SHA-256 `68d16a96f47ed495d652e74018d49d4fe4a80cec4c07d384eec85bfb6347b2b2`
- `eval/datasets/charging_requests.jsonl`: SHA-256 `a1b2cec5071c73ded22c0558ec039119dc84e746030029e401a3592b9f0ad092`
- `eval/thresholds.yaml`: SHA-256 `00adf51bee2fdd9020d1f5d06850a150d098b67a1c09292470ddba3d6e6611b6`

No frozen evidence or migration 0001–0006 has been regenerated or changed.

## R1 smoke evidence

- Standalone simulator profile suite: `183 passed` for `src/simulator/tests`.
- Standalone vehicle profile suite: `27 passed`.
- Historical benchmark smoke: `synthetic_taper_v1`, workload SHA-256 `1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2`, raw bundle `/tmp/g72-benchmark-smoke`.
- Product-profile benchmark smoke: `vinfast_profiles_v0_1`, same workload SHA-256 `1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2`, raw bundle `/tmp/g72-benchmark-profile`.
- Matched single-run B0 smoke: historical delivered 395.463 kWh / unmet 294.027 kWh / cost 1,670,258 VND; profile delivered 390.954 kWh / unmet 298.535 kWh / cost 1,645,562 VND. This is a smoke, not the required 8-run R3 evidence.
- Historical/profile smoke both reported zero `power_limit_violations`; this is not a full safety regression gate.
- Docker: unavailable from this WSL shell (`docker info` failed; Docker Desktop npipe API was unreachable), so isolated PostgreSQL backend tests and runtime smoke were NOT_RUN.

## G7.2 v3 takeover — V3-0

- Status: `IN_PROGRESS`
- Agent: Copilot Coding Agent
- Independent review state: `CHANGES_REQUIRED` at mirror `e0b0f68c1be22864067d33a65315e1810e1dd593`
- Local branch/HEAD: `feature/demo-showcase` / `b05054f53b039434cfefcf46fb4a89ad882a4430`
- Scope: reproduce and close the four v2 failures, complete PG/product coverage, benchmark provenance, matched evidence, and final handoff.
