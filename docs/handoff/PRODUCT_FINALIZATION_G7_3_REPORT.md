# G7.3 — Versioned weekly tariff · Implementation report

**Status:** `G7_3_READY_FOR_REVIEW` · `HANDOFF_READY` — 04/12/2026.
Human approved G7.3 following the G7.2 v3 local verification. The mirror remained at
`3c89e8e2865f5b44b1df05e66fd8fa2684e79e62`; the exact previously delivered completion
patch is the G7.2 baseline for this incremental patch. No commit, push, production data,
deployment, CI change or independent self-acceptance. [G7 Design](PRODUCT_FINALIZATION_G7_DESIGN.md)
and [ADR-023](../adr/ADR-023-postgresql-data-foundation.md) remain the authority (ADR Proposed).

## 1. Implemented contract

- Human-supplied EVN input: Decision 2892/QĐ-BCT, source date 2026-10-31, effective
  2026-11-01, low voltage, VND, Asia/Ho_Chi_Minh. **Not independently verified**:
  `source_verification=human_supplied`, `verified=false`. Grid procurement cost,
  not resident retail price; no VAT. No automatic source fetching.
- Mon–Sat: [00:00,06:00) 1620; [06:00,17:30) 2700; [17:30,22:30) 4212;
  [22:30,24:00) 2700. Sunday: [00:00,06:00) 1620; [06:00,24:00) 2700.
  26 rows, half-open intervals, integer minute boundaries, finite positive decimal prices.
- Migration 0008 adds `tariff_versions`, `tariff_periods` and immutable run FK/digest/manifest.
  DB triggers reject invalid coverage and mutation of published records. Publisher locks
  tables in a consistent order, serializes concurrent publications, rejects overlaps,
  and idempotently confirms same identity/content. Exactly one eligible version is selected
  at simulation reference date and committed atomically with G7.2 vehicle pins.
- A run keeps its immutable snapshot even when simulated time crosses another effective
  date. Product fails closed without a published/pinned version; no implicit historical YAML.
  Unused, dedicated local 0007 checkpoint can upgrade; a used checkpoint must not be reset.
  New version publication on an already-used checkpoint is test-only until G7.4.
- Date-aware projection to Planning Core includes weekday, midnight, and deadline beyond
  48h; no changes to optimizer formulas, Guard, core physics, curves or legacy tariff oracle.
  Weekly admission estimate uses grid input energy (output divided by station efficiency),
  aligned with KPI/AI4 ledger. Legacy historical admission oracle is preserved.
- Battle pins same tariff and relative workload date across both policies; experiment and
  snapshot fingerprints include tariff version/hash for weekly inputs. Historical fingerprints
  retain original serialization. API exposes versioned weekly schedule and aware
  `GET /api/v1/tariff/at`; frontend uses server quote for selected slot/date and labels
  procurement/VAT correctly. Chat uses shared lookup rather than hardcoded prices.
- Explicit research fixture `--tariff historical` remains default for benchmarks; weekly
  runs require explicit date and new output directory. Canonical F1 eval uses weekly fixture,
  legacy F1 historical. No live LLM invocation.

## 2. Verification

| Check | Outcome |
|---|---|
| Backend full real PostgreSQL | 1183 PASS (see backend log) |
| Targeted corrected fixtures / product AI4 quote / trace | 37 PASS |
| Eval full | 37 PASS |
| Minimal standalone simulator | 183 PASS |
| F1 legacy & canonical offline/mock | 4 × 55; all thresholds PASS |
| Frontend lint, typecheck, unit, build | PASS; 109 tests; 18/18 pages |
| Ruff project lint and src/tests format, docs and OpenAPI | PASS |
| PostgreSQL 16.2 smoke via real Uvicorn | PASS: seeded 0007 → 0008, vehicle inserts 0; tariff inserts 1 then 0, 26 periods; HTTP health/ready and quotes correct; 3 vehicle pins, tariff pin, stopped, reuse refused exit 3 |
| Docker build / Compose end-to-end / CI provisioning | NOT_RUN (not available in review environment; local script uses only dedicated postgres-test) |
| Live LLM / external EVN verification | NOT_RUN; human-supplied provenance retained |
| Human local final verification | PENDING |

New weekly tests cover all 10,080 minutes in a week, UTC conversion, malformed
intervals/prices, long projection, mock/tool, grid cost, concurrent PG conflicts,
immutability, pin across version boundary, Sunday Battle and API agreement, actual AI4
sandbox and admission quote parity. Full suite initially identified two module-scoped
historical fixture omissions and one new-test attribute error; those were fixed and
rerun. Smoke found migration guard needed 0007 compatibility; amended only the
guard, not old migration revisions, then smoke passed.

Tariff ID `fd1be8b16b3054999d1705be5ca808f1`, SHA-256
`923a15126283bb072d42bb2d0534d2abf949f4d18ac597e9d278fb67394709a4`.

## 3. Benchmark evidence

Station hybrid_9port, Battle scenarios hybrid_evening and hybrid_power_drop,
B0/M3a, seed 42, strict incidents. Historical and canonical-legacy benchmark
matches respective G7.2 non-timing KPIs exactly. Weekly Monday (2026-11-23) matches
canonical-legacy all non-timing KPIs. Sunday (2026-11-29) only changes date/rates
and may change planning decisions; measured delivered/unmet/SLA are unchanged
for these cases. All 16 runs: zero sampled, applied and rejected allocation violations.

| Scenario / policy | Monday cost (VND) | Sunday cost (VND) |
|---|---:|---:|
| hybrid_evening B0 | 1,645,582 | 1,165,389 |
| hybrid_evening M3a | 1,537,221 | 1,092,119 |
| hybrid_power_drop B0 | 1,606,086 | 1,140,071 |
| hybrid_power_drop M3a | 1,537,264 | 1,092,142 |

SLA 66.67% in these deliberately loaded scenarios; no optimizer quality improvement
claimed. Workload hash includes absolute dates; Sunday is a matched relative workload,
not the same absolute timestamp hash. Canonical Monday provider remains
`vinfast_profiles_v0_1`; historical benchmark remains `synthetic_taper_v1`.

## 4. Handoff

Incremental patch against exact G7.2 v3 baseline, plus standalone verification script
and evidence bundle. `git apply --check` before applying locally; no G7.2 reapplication
if already present. Use the clean G7.2 backend venv, not the previously mixed simulator
environment. Local script uses generated PG test schemas and checks protected SHA-256
inputs, OpenAPI regeneration and 16 benchmark runs. Never connect the verification
suite to the Showcase database. G7.4 (shared run scope, owned vehicles & resident auth)
is not part of this gate. Independent/Human acceptance required before that gate.
