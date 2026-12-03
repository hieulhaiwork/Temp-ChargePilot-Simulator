# ChargePilot — Product Finalization G6-C.2 Technical Cleanup Report

- **Date:** 2026-12-03
- **Branch / Base HEAD:** `feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129`
- **Accepted Input Checkpoint (G6-C.1):** mirror `5e28d0a946c351d7f53053369fc7cc61edb539f6`
- **G6-C.2 v1 Independent Review Mirror:** `debd8abb0dc7b481080204f9a62f9a2260c8e6ac` (all core checks PASS; targeted remediation R1–R2 + clean-mirror docs discrepancy recorded in §11)
- **Primary Manifest:** [G6C_CLEANUP_MANIFEST.md](G6C_CLEANUP_MANIFEST.md)
- **Executor:** Gemini (G6-C.2 v2 Targeted Remediation only; G6-C.3 left to Hydrogen; no commit/push/merge)
- **Status:** `G6_C2_V2_READY_FOR_REVIEW` · `HANDOFF_READY`

---

## 1. Implemented Manifest IDs & Scope Compliance

| Manifest ID | Action Taken in G6-C.2 | Status |
|---|---|---|
| **F04** | Narrow Docker packaging correction (`.dockerignore` tightened + `Dockerfile` explicit runtime `COPY` allowlist including original unchanged frozen baseline `manifest.json`/`benchmark.json`, removing obsolete `!eval/results/benchmark.json`, excluding `.git`, `.local/`, `.simulator/`, research outputs, DBs, logs) + extended authenticated Operator `docker-smoke` check in `.github/workflows/ci.yml` + regression tests in `tests/test_docker_packaging.py` + staged image-layout runtime smoke | **Implemented & Verified (local Docker daemon `NOT_RUN`)** |
| **R08** | Relocated template byte-for-byte to `src/simulator/viewer/chargepilot-replay.html`, updated `src/simulator/run.py::VIEWER` and directly affected simulator docs (`src/simulator/README.md`, `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md`), verified real minimal-simulator CLI export in `/tmp`. Retained `frontend/public/chargepilot-replay.html` pending Human authorization to retire legacy external URL | **Relocation Prepared & Verified (public retirement deferred to Human)** |
| **R09** | Completed final repo-wide reference scan (0 active callers); removed the 5 unused default Next.js SVG assets (`frontend/public/{file,globe,next,vercel,window}.svg`) and verified frontend lint/typecheck/tests/Turbopack build | **Implemented & Verified** |
| **R11** | Updated `Makefile` (fixed stale `requirements-runtime.txt` comment, clarified generic `make run` vs Interactive Showcase loopback Quick Start, added `docs-check-product` target) and `scripts/setup.sh` (added Showcase loopback Quick Start pointer + EOF newline) | **Implemented & Verified** |
| **F01 / F02 / F03** | Preserved all 4 CI boundaries (`backend`, `simulator`, `frontend`, `docker-smoke`) and `deploy` triggers/branches/`needs`. Upgraded `eval/tests/test_eval_scripts.py` from `--help`-only to full offline `eval/run_eval.py` pipeline execution asserting valid output and byte-unchanged `eval/results/report.md`. Hardened CI `Template eval (offline stub pipeline)` step with output assertions and `git diff --exit-code -- eval/results/report.md`. Removed obsolete `Stub backlog` grep step (0 remaining stubs; only matched 2 docstrings). Preserved `eval/run_agent_eval.py --offline` | **Implemented & Verified** |
| **F06** | Implemented stricter product documentation checker (`--product` and `--all` modes in `scripts/check_docs.py`) while preserving legacy guidebook checks as default mode. Added 4 focused regression tests in `tests/test_check_docs.py`. Executed `--product` against current repo and recorded all 26 valid legacy documentation failures for Hydrogen (no weakening, no blanket exclusions) | **Implemented & Verified (CI `--all` activation deferred until G6-C.3)** |
| **T01–T06** | Audited all 4 test suites (`tests/`, `eval/tests/`, `src/simulator/tests/`, `frontend/src/test/`) and all 6 fixtures under `tests/fixtures/`. Zero dead product/simulator/frontend tests or orphan fixtures found after G1-R2A/G5/G6-A cleanups; all safety, runtime, parity, auth, clock, booking, Battle, and AI regressions preserved; +7 new focused tests added (`test_check_docs.py`, `test_docker_packaging.py`) and 1 `--help`-only eval test upgraded | **Audited & Verified** |
| **F05** | Kept unified `requirements.txt` unchanged (no PostgreSQL, no dependency upgrades). Verified `dependencies.py check simulator` PASS and confirmed `.local/phase01-backend` mismatch is strictly local venv residue (`psycopg==3.3.9`, `psycopg-binary==3.3.9`) | **Verified** |
| **E01–E09** | Verified G5 baseline, all 12/12 G6-B measurement JSON checksums, frozen baseline checksums, and `eval/results/report.md` before and after cleanup. Zero evidence deleted or regenerated. Produced concrete decision table for unresolved `REVIEW_REQUIRED` items (`E09`, `E06`, `R10`, `R08` legacy URL, Docker Battle provenance) | **Verified & Documented** |
| **R03** | Organizer AI logs, hooks, receipts, and historical reports untouched | **Preserved** |

**Protected Invariants Confirmed:**
- Zero changes to optimizer mathematics (`src/optimizer/**`), physical simulation (`src/simulator/core/**`, `src/simulator/hybrid_station.py`), Guard (`src/guard/**`), AI-1/AI-4 (`src/services/copilot/**`, `src/llm_chat/**`), authorization (`src/services/auth.py`, `src/api/**`), database/migrations (`src/db/**`, `migrations/**`), or Showcase UI/API contracts (`frontend/src/**`, `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`).
- Did not reintroduce Normal Operation, Forecast, product Replay Mode, Experiment Mode, or PostgreSQL.
- Did not start G6-C.3 product documentation rewrites.

---

## 2. Exact G6-C.2 Delta (Removed, Relocated/Created, Modified Paths)

Relative to accepted G6-C.1 checkpoint (`5e28d0a946c351d7f53053369fc7cc61edb539f6`):

### Removed (5 files — R09)
- `frontend/public/file.svg`
- `frontend/public/globe.svg`
- `frontend/public/next.svg`
- `frontend/public/vercel.svg`
- `frontend/public/window.svg`

### Created / Relocation-Prepared (4 files)
- `src/simulator/viewer/chargepilot-replay.html` (byte-identical copy of `frontend/public/chargepilot-replay.html`, SHA-256 `c55bc28347f928182cf7575ffa47a7945a53ebf260f6dd54a0cd2f8f396ade01`; original public file retained pending Human retirement authorization)
- `tests/test_check_docs.py` (4 focused regression tests for F06 + preserved guidebook checks)
- `tests/test_docker_packaging.py` (3 focused regression tests for F04 Docker packaging & isolated frozen baseline loader)
- `docs/handoff/PRODUCT_FINALIZATION_G6C2_REPORT.md` (this report)

### Modified (11 files)
- `.dockerignore` (F04)
- `Dockerfile` (F04)
- `.github/workflows/ci.yml` (F01, F02, F04)
- `Makefile` (R11, F06)
- `scripts/setup.sh` (R11)
- `scripts/check_docs.py` (F06)
- `src/simulator/run.py` (R08 caller update)
- `src/simulator/README.md` (R08 directly affected CLI doc)
- `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md` (R08 directly affected viewer path note)
- `eval/tests/test_eval_scripts.py` (F02 real offline execution test replacing `--help`-only check)
- `docs/handoff/HANDOFF.md` (checkpoint & lock release)

---

## 3. Before / After Inventory

| Category | Before G6-C.2 (Accepted G6-C.1) | After G6-C.2 | Delta |
|---|---|---|---|
| Git tracked modified/deleted (`git status --short`) | 69 | 83 | +14 (`+5` deleted SVGs, `+9` newly modified tracked files; `ci.yml` & `HANDOFF.md` already modified in working tree) |
| Untracked entries (`git status --short`) | 7 | 11 | +4 (`src/simulator/viewer/`, `tests/test_check_docs.py`, `tests/test_docker_packaging.py`, `docs/handoff/PRODUCT_FINALIZATION_G6C2_REPORT.md`) |
| `frontend/public/` top-level static files | 7 (`charge-night.webp`, `chargepilot-replay.html`, 5 default SVGs) | 2 (`charge-night.webp`, `chargepilot-replay.html` pending Human retirement) | −5 unused SVGs |
| Backend product test suite (`tests/`) | 71 test files / 1,108 passed | 73 test files / 1,115 passed | +2 test files / +7 tests (`test_check_docs.py` ×4, `test_docker_packaging.py` ×3) |
| Eval & tooling test suite (`eval/tests/`) | 3 files / 26 passed (1 `--help`-only) | 3 files / 26 passed (real offline `run_eval.py` execution) | 0 deleted; 1 upgraded from `--help` to real execution |
| Minimal simulator suite (`src/simulator/tests/`) | 180 passed | 180 passed | 0 |
| Frontend Vitest suite (`frontend/src/test/`) | 22 files / 107 passed | 22 files / 107 passed | 0 |
| Staged Docker `/app` runtime files | Included `eval/results/benchmark.json` (if present), `.local/` (765 MiB), `.simulator/` (1.2 GiB), `src/simulator/outputs/`, tests/docs; **excluded** frozen baseline | 192 files, 2,214.7 KiB total; includes exact frozen baseline `manifest.json` + `benchmark.json`; excludes `.git`, `.local/`, `.simulator/`, `eval/results/`, `src/simulator/{outputs,tests,docs,viewer,src}/`, DBs, logs | Narrow runtime allowlist |

---

## 4. Docker Packaging & Smoke Verification (F04)

### Packaging Changes
1. **`.dockerignore`**:
   - Added exclusions for `.local/`, `.simulator/`, `venv/`, `.aws/`, `.gitattributes`, `**/*.pyo`, `**/*.db`, `**/*.db-wal`, `**/*.db-shm`, `**/*.sqlite`, `**/*.sqlite3`, `**/*.log`, `src/simulator/{tests,outputs,docs,claude_rd,src,viewer}/`, `src/simulator/{AGENTS,README}.md`, `config/README.md`, `LICENSE`, `.python-version`.
   - Kept `!prompts/*.md`, `!requirements.txt`, and `!scripts/dependencies.py` (builder stage only).
   - Replaced obsolete `!eval/results/` + `!eval/results/benchmark.json` with exact inclusion of:
     - `eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json`
     - `eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json`
2. **`Dockerfile` (Stage 2 Production)**:
   - Replaced broad `COPY . .` with an explicit runtime allowlist:
     - `COPY alembic.ini ./`
     - `COPY migrations ./migrations`
     - `COPY config ./config`
     - `COPY prompts ./prompts`
     - `COPY src ./src`
     - `COPY eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json ./eval/evidence/2026-11-24-unified-core-frozen-baseline/`
   - Kept non-root `appuser`, single-worker `--workers 1`, `alembic upgrade head` CMD, and `/health` HEALTHCHECK unchanged.
3. **CI `docker-smoke` (`.github/workflows/ci.yml`)**:
   - Keeps `APP_ENV=production` without relaxing persona auth or loopback restrictions and without packaging `.git`.
   - Seeds an ephemeral CI Operator credential via `SEED_USERS_JSON` (same mechanism used by `render.yaml` / `render.test.yaml`).
   - Checks `/health` and `/ready` (HTTP 200).
   - Verifies inside `/app` that `.git`, `.local`, `.simulator`, and `eval/results/benchmark.json` do NOT exist, while frozen `manifest.json` and `benchmark.json` DO exist.
   - Verifies Operator authorization is preserved: unauthenticated `GET /api/v1/simulation/benchmark` returns **HTTP 401**.
   - Authenticates via `POST /api/v1/auth/login` as the seeded Operator, calls `GET /api/v1/simulation/benchmark` with `Authorization: Bearer <token>`, and asserts HTTP 200 with `source.kind == "versioned_baseline"`, `source.baseline_id == "backend-unified-core-frozen"`, `source.path == "eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json"`, and `len(runs) == 100`.
   - Preserves `deploy` job `needs`, branches (`main`, `develop`), and triggers unchanged.

### Smoke Results & Deferred Deployment Decision
- **Local `docker build` / `docker run`:** **`NOT_RUN`** — no Docker daemon is running on this WSL2 host (`/var/run/docker.sock` absent; `/usr/bin/docker` symlinks to unmounted Docker Desktop WSL tool).
- **Local staged image-layout runtime smoke (PASS):** Built an exact `/app` mirror in `/tmp` matching the `Dockerfile` allowlist and `.dockerignore` (192 files, 2,214.7 KiB; zero `.git`, `.local`, `.simulator`, `eval/results/benchmark.json`; SHA-256 verified on both frozen baseline files):
  - `alembic upgrade head` on fresh SQLite DB: **PASS**
  - `APP_ENV=production` `GET /health` -> **200**, `GET /ready` -> **200**
  - Unauthenticated `GET /api/v1/simulation/benchmark` -> **401** (Operator authorization preserved)
  - Authenticated Operator `POST /api/v1/auth/login` -> `GET /api/v1/simulation/benchmark` -> **200**, `backend-unified-core-frozen`, `2026-11-24-frozen`, **100 runs**
  - Automated regression tests: `tests/test_docker_packaging.py` (**3/3 PASS**)
- **Deferred Deployment Decision — Battle Provenance in Docker:**
  - Verified directly in the staged no-`.git` runtime mirror that `src/services/demo_trace_service.py::trace_revision()` invokes `git rev-parse HEAD` and fails with `CalledProcessError` (exit 128 when `.git` is absent; `FileNotFoundError` in `python:3.12-slim` where `git` is not installed), which surfaces as HTTP 503 if Battle Mode is called inside a container.
  - Per instructions, this failure is **not suppressed**, `.git` is **not** copied into the image, and revision metadata is **not** fabricated. Providing container build-time provenance (and deciding public Showcase deployment / persona auth policy) remains a **separately deferred deployment decision** for Human/Tech Lead.

---

## 5. Standalone Research Viewer (R08) & Unused Next.js SVGs (R09)

- **R08 Relocation Prepared:**
  - Copied `frontend/public/chargepilot-replay.html` -> `src/simulator/viewer/chargepilot-replay.html` (identical SHA-256 `c55bc28347f928182cf7575ffa47a7945a53ebf260f6dd54a0cd2f8f396ade01`).
  - Updated `src/simulator/run.py::VIEWER` to `ROOT / "viewer" / "chargepilot-replay.html"`.
  - Updated directly affected docs (`src/simulator/README.md`, `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md`).
  - **Public path retained:** `frontend/public/chargepilot-replay.html` was **not** deleted; retire only after Human confirms the legacy external URL (`/chargepilot-replay.html`) is no longer needed.
  - **CLI Export Verification (minimal simulator venv `.local/phase01-simulator/bin/python`):**
    - Command: `.local/phase01-simulator/bin/python -m src.simulator.run --scenario mvp1 --output-dir <tmp>`
    - Result: `evening_9cars_hybrid_v1 | EV2Gym-based hybrid/DC extension, EV2Gym 2.0.0`, `On time: 9/9 | mean wait (started only): 51.11 min | peak grid: 105.263 kW`
    - Verified all exported artifacts in temp output dir: `report.json` (9 requests), `replay.json` (`schema_version=1`, 361 frames), `viewer.html` (1,432,782 bytes with valid `id="embedded-replay"` JSON matching `replay.json` and placeholder removed), `events.json`, `power_trace.csv`, `vehicles.csv`.
- **R09 Unused Default Next.js SVGs:**
  - Final repo-wide scan confirmed zero active references to `file.svg`, `globe.svg`, `next.svg`, `vercel.svg`, `window.svg` (only historical git tree snapshots in `eval/evidence/2026-11-24-ai4-p0/raw/`).
  - Removed all 5 files from `frontend/public/`. Retained `frontend/public/charge-night.webp` and `frontend/public/chargepilot-replay.html`.
  - Verified frontend `npm run lint` (0/0), `npm run typecheck` (0 errors), `npm test` (22 files / 107 passed), and default `npm run build` (Next.js 16.4.6 Turbopack, 18/18 routes PASS).

---

## 6. Test & CI Cleanup (T01–T06, F01–F03)

### Audit Summary Across All 4 Test Boundaries
- **`tests/` (Backend product suite):** Audited all 71 existing files and all 6 files in `tests/fixtures/` (`connector_failure.yaml`, `hybrid_evening.yaml`, `hybrid_power_drop.yaml`, `interactive_boundaries.yaml`, `peak_evening.yaml`, `hybrid_4port.yaml`). Every fixture has active test/eval consumers. All `postgresql`/`psycopg` hits are negative rejection/isolation guards (`test_db/test_migrations.py`, `test_services/test_counterfactual_foundation.py`). All `forecast` hits in `test_architecture.py` are defensive import-boundary fences preventing reintroduction. **Zero tests deleted** (G1-R2A, G5, and G6-A already removed retired tests). Added **7 new tests** (`tests/test_check_docs.py` ×4, `tests/test_docker_packaging.py` ×3).
- **`eval/tests/` (Complete suite — 3 files / 26 tests):**
  - `eval/tests/test_ai1_g4_evaluation.py` (6 tests): all meaningful G4 invariants preserved.
  - `eval/tests/test_refactor_tools.py` (13 tests): all positive/negative AST and output-gate checks preserved.
  - `eval/tests/test_eval_scripts.py` (7 tests): **upgraded** 1 test (table below).
- **`src/simulator/tests/` (Minimal simulator boundary):** 180/180 passed in isolated minimal venv `.local/phase01-simulator`.
- **`frontend/src/test/` (Frontend Vitest boundary):** 22 files / 107 passed (`not-implemented.test.tsx` tests active `DataBlock`/`ErrorPanel`/`NotImplementedPanel` UI error contract and is preserved).

### Modified / Consolidated Test Report

| Original Path & Behavior | Why Obsolete / Redundant | Replacement & Remaining Coverage | Verification Result |
|---|---|---|---|
| `eval/tests/test_eval_scripts.py::test_run_eval_accepts_out_argument` — only invoked `eval/run_eval.py --help` and checked `"--out" in stdout` | Did not execute the offline template evaluation pipeline or verify that `--out <tmp>` produces valid output without mutating tracked `eval/results/report.md` | Replaced in-place with `test_run_eval_offline_executes_pipeline_without_modifying_tracked_report(tmp_path)`: runs `python eval/run_eval.py --out <tmp>/eval-report.md` with `OPENAI_API_KEY=""`, asserts exit 0, verifies `# Evaluation Report`, `OFFLINE STUB`, `## 3. Metrics`, `Pass rate`, `## 5. Feedback từng case`, and asserts `eval/results/report.md` bytes are unchanged | **PASS** (`make eval-test`: 26/26 passed in 57.40s) |

### CI Changes (`.github/workflows/ci.yml`)
- Preserved separate `backend`, `simulator`, `frontend`, `docker-smoke`, and `deploy` jobs, triggers, and branches.
- Strengthened `Template eval (offline stub pipeline)` step to run `eval/run_eval.py --out "$RUNNER_TEMP/eval-report.md"`, assert required report sections/markers, and assert `git diff --exit-code -- eval/results/report.md`.
- Removed `Stub backlog (thông tin)` grep step after confirming `grep -rn 'NotImplementedError("\[T' src/ --include=*.py` matches only 2 docstrings (`src/main.py:3`, `src/services/errors.py:8`) and 0 stubs; 501 handler and tests remain intact.
- Extended `docker-smoke` as documented in §4.

---

## 7. Stricter Product Documentation Checker (F06) & Findings for Hydrogen (G6-C.3)

- **Implementation (`scripts/check_docs.py`):**
  - Default mode (`python scripts/check_docs.py` / `make docs-check`): preserves existing guidebook checks (`docs/guide/**/*.md`, links, deprecated models, `TEMPLATE_PATHS`) -> **PASS (50 md files, 131 internal links)**.
  - Stricter product mode (`--product` / `--all` / `make docs-check-product`): validates 13 mandatory product docs, 20 mandatory runtime/setup/catalog/persona/migration/OpenAPI/frozen-baseline/viewer paths, relative markdown links with percent-encoding decoding, local & cross-file GFM heading anchors (Unicode-aware + duplicate `-1` suffixes + HTML `<a id/name>`), and concrete inline backticked repo paths on the 12 active product docs (excluding historical deletion log `HANDOFF.md` from inline backtick checks while still strictly verifying all its markdown links/anchors). External URLs, fenced blocks (` ``` ` / `~~~`), inline code link syntax, and globs/placeholders are skipped cleanly.
  - Focused regression suite (`tests/test_check_docs.py`): **4/4 PASS**.

### Exact Valid Failures Reported by `python scripts/check_docs.py --product` (Handed to Hydrogen for G6-C.3)

Running `.local/phase01-backend/bin/python scripts/check_docs.py --product` checked 13 md files, 186 internal links, 5 anchors, and 349 declared repo paths, returning **exit 1 with 26 valid legacy path failures** (zero weakened rules, zero blanket exclusions):

| File | Line | Invalid Reference | Reason / Remediation Hint for Hydrogen |
|---|---:|---|---|
| `ARCHITECTURE.md` | 190, 196, 340 | `src/simulator/base.py` | Legacy pre-Unified-Core path (removed in Unified Core) |
| `ARCHITECTURE.md` | 289 | `src/lib/api/schema.d.ts` | Missing `frontend/` prefix (`frontend/src/lib/api/schema.d.ts`) |
| `docs/PRD.md` | 9, 47, 322, 785 | `src/simulator/base.py` | Legacy pre-Unified-Core path |
| `docs/PRD.md` | 45, 164 | `config/scenarios/mvp1` | Retired scenario path (product profile is `config/stations/hybrid_9port.yaml` + `config/scenarios/hybrid_9port/`) |
| `docs/FEATURE_REGISTRY.md` | 81, 205 | `tests/test_forecast/test_forecast_contracts.py` | Retired Forecast test deleted in G6-A |
| `docs/FEATURE_REGISTRY.md` | 194, 195 | `frontend/src/test/site-map.test.tsx` | Retired frontend test deleted in G5 |
| `docs/FEATURE_REGISTRY.md` | 248 | `src/simulator/base.py` | Legacy pre-Unified-Core path |
| `docs/FEATURE_REGISTRY.md` | 350 | `scripts/check_registry.py` | Proposed governance script never created |
| `docs/adr/README.md` | 19 | `src/simulator/base.py` | Legacy pre-Unified-Core path |
| `docs/adr/README.md` | 52 | `config/station.yaml` | Retired in G1 (replaced by `config/stations/hybrid_9port.yaml`) |
| `src/simulator/README.md` | 85 | `src/scenario.py` | Legacy pre-Phase-4 path (`src/simulator/src/` deleted; now `src/models/simulation_core.py`) |
| `src/simulator/README.md` | 92 | `src/engine/hybrid.py` | Legacy pre-Phase-4 path (now `src/simulator/hybrid.py`) |
| `src/simulator/README.md` | 93 | `src/engine/queue.py` | Legacy pre-Phase-4 path (now `src/simulator/core/queue.py`) |
| `src/simulator/README.md` | 102 | `src/safety/guard.py` | Legacy pre-Phase-4 path (now `src/guard/physical/validator.py`) |
| `src/simulator/README.md` | 105 | `src/engine/ev2gym_adapter.py` | Legacy pre-Phase-4 path (now `src/simulator/core/ev2gym_adapter.py`) |
| `src/simulator/README.md` | 110 | `src/charging_models/base.py` | Legacy pre-Phase-4 path (now `src/simulator/core/charging_models/`) |
| `src/simulator/README.md` | 114 | `src/evaluation/metrics.py` | Legacy pre-Phase-4 path (now `src/simulator/evaluation/metrics.py`) |
| `src/simulator/README.md` | 174 | `src/algorithms.py` | Legacy pre-Phase-4 path (now `src/simulator/core/algorithms.py`) |

**CI Activation Handoff:** Once Hydrogen resolves all findings on a **clean checkout** (see §11.3 — clean mirror reported **40 findings across 8 documents**, vs 26 across 5 locally due to leftover gitignored/pycache paths) during G6-C.3 and `python scripts/check_docs.py --all` exits 0, switch the `Check docs` step in `.github/workflows/ci.yml` from `python scripts/check_docs.py` to `python scripts/check_docs.py --all`.

---

## 8. Evidence Checksum Verification (Before & After Cleanup)

| Evidence Artifact | Expected SHA-256 | Before G6-C.2 | After G6-C.2 |
|---|---|---|---|
| `eval/evidence/g6-a-showcase/g5-baseline.json` | `8feb12b6725c4e2ba1ec64674c74ab1ac980411ff26ae66dc66f3291170d954d` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-credential-run-01.json` | `59eb0d313cffe6f1d390143a89991e3896050c97c15ca4c4de34bd2f4089fd24` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-persona-run-01.json` | `c69dbef0ec79d8e10676ca273397ee07468e133890c30a411e467a170f4d32de` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-persona-run-02.json` | `2b6c025788d4a394b1ae5083009b6e05daaab219babbd39f2e9de5104725d1df` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-persona-run-03.json` | `45ec18d98748902396f5ea4255d3be6fcc7e427367d7d8bde5e0040eb82e27ef` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-persona-run-04.json` | `617a6b597726e56d2bdc7b03406d4b99ae764f148eb80054afb46bece013244d` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-a-persona-run-05.json` | `1839d654d5aa1c5478f1c2eadd40745918c54e0c53a99d34ed600af2fde6e0b6` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-credential-run-01.json` | `d1e03c4c8bc5448411008a47ba3a442e06b3dd0ff1aaa9d589942854b947669d` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-persona-run-01.json` | `27f93ba0e453ee4344d989bcd9360ba2b3d45d21266c0f4a2ad3285a8d5d7bc7` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-persona-run-02.json` | `06e5e4bb934185fdccb3cde8f7abbb125990ab8ed4f139cf7e76a1de8a67f845` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-persona-run-03.json` | `1475850204f75b27814d47232d80983fb3e19d27141e0ffb6143f13625d4ad3f` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-persona-run-04.json` | `ea38f8b9f0935856afc076c9c569d2f1d9e393db7baf89348b30369f5d3c4328` | MATCH | **MATCH** |
| `eval/evidence/g6-b-showcase/g6-b-persona-run-05.json` | `94a535edce405a8165a0a7f6fbb85137687bc9117720e0255038c8c719a00535` | MATCH | **MATCH** |
| `eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json` | `70b94c0cd21657554c846d1a80e626e97d58612ad7997ffe4249cc74a3d8dc07` | MATCH | **MATCH** |
| `eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json` | `fb92bba0768b85a5ae8f4c912c1dfd199e7b13fa7a6da358b6e913cc95824314` | MATCH | **MATCH** |
| `eval/results/report.md` | Tracked git blob (`git diff --exit-code`) | UNMODIFIED | **UNMODIFIED** |

---

## 9. Remaining Decisions & Unresolved `REVIEW_REQUIRED` Decision Table

| ID | Item / Path | Observed Facts / Callers | Recommended Decision | Owner & Action Needed |
|---|---|---|---|---|
| **R08 (retire public URL)** | `frontend/public/chargepilot-replay.html` | CLI caller now reads `src/simulator/viewer/chargepilot-replay.html` (byte-identical). Zero frontend source callers; static file remains served at `/chargepilot-replay.html` | **DELETE after authorization** | **Human:** confirm no external bookmark/demo/pitch link relies on `/chargepilot-replay.html`, then authorize deletion |
| **R10 (dev seam)** | `src/services/charging_demo.py`, `AGENT_DEMO_SERVICES` | Actively used by `eval/run_agent_eval.py`, `eval/run_manual_agent_evidence.py`, `eval/tests/test_eval_scripts.py`, `tests/test_llm_chat/{test_agent_modes,test_charging_tools,test_hitl}.py`, `tests/test_api/test_unified_copilot.py`; blocked in production by `src/config.py` | **KEEP as eval/dev seam** | **Human / Tech Lead:** keep while offline/mock agent eval depends on it |
| **R10 (non-FE API routes)** | 7 OpenAPI operations without Showcase UI callers: `POST /api/v1/auth/login`, `GET /ready`, `GET /api/v1/status`, `GET /api/v1/operator/connectors/{connector_id}`, `GET /api/v1/operator/negotiations`, `GET /api/v1/operator/negotiations/{proposal_id}`, `POST /api/v1/operator/schedule/replans` | `/auth/login` (credential auth, Docker smoke, `measure_showcase.py`), `/ready` & `/api/v1/status` (ops/CI probes), 4 operator routes (covered by backend API contract tests & AI-1 oversight) | **KEEP** ops/auth routes; **DEFER** retirement of the 4 operator routes unless an OpenAPI breaking-change gate is approved | **Human / Tech Lead:** decide only if shrinking public API surface is required |
| **F04 (Battle in Docker)** | `src/services/demo_trace_service.py::trace_revision()` in Docker image without `.git` | Raises `CalledProcessError` / `FileNotFoundError` when `.git` or `git` binary is absent -> HTTP 503 if Battle is invoked in Docker. Public Showcase deployment & persona auth policy also unapproved | **DEFER as separate deployment decision** | **Human / Tech Lead:** decide build-time revision metadata & public Showcase deployment design (never copy `.git` or relax loopback/auth) |
| **E09 (local AI-4 raw bundles)** | `eval/evidence/2026-11-26-ai4-g5/` (135 files, 2.4 MiB, 9 dup-hash groups) and `eval/evidence/2026-11-26-ai4-g6b/` (307 files, 60.0 MiB, 36 dup-hash groups) | Local-only/untracked historical AI-4 round logs; `docs/ai4/PHASE_4_4B_REPORT.md` cites gate hashes/logs across rounds | **DEFER deletion** — archive externally or verify every round manifest before pruning duplicates | **Human:** confirm external archival/retention rule before any local deletion |
| **E06 (refactor raw evidence)** | `eval/evidence/2026-11-{21,23,23-refactor-*}/`, `docs/refactor/raw/` | Historical Unified Core provenance referenced by refactor reports and `scripts/refactor/` | **KEEP & index in G6-C.3** — do not delete raw logs without per-file hash/manifest audit | **Hydrogen (index in G6-C.3) + Human** |
| **F05 (local venv residue)** | `.local/phase01-backend` contains `psycopg==3.3.9` and `psycopg-binary==3.3.9` | Outside unified `requirements.txt` (PostgreSQL removed in G6-A); `dependencies.py check simulator` PASS | **Recreate local backend venv** when convenient; keep `requirements.txt` unchanged | **Developer / CI (clean venv per run)** |

---

## 10. Commands Executed, Failures, and `NOT_RUN` Checks

| Check | Exact Command | Outcome |
|---|---|---|
| Baseline Git & HEAD check | `git status --short && git diff --stat && git rev-parse --abbrev-ref HEAD && git rev-parse HEAD` | **PASS** (`feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129`) |
| Evidence checksums (before & after) | Python SHA-256 check across G5 baseline, 12 G6-B runs, frozen baseline `manifest.json`/`benchmark.json`, `chargepilot-replay.html`, and `git diff --exit-code -- eval/results/report.md` | **PASS** (`12/12` G6-B, G5, frozen baseline, viewer parity, `report.md` unmodified) |
| Docker staged image-layout runtime smoke | Isolated `/tmp` `/app` mirror + `alembic upgrade head` + `APP_ENV=production` `TestClient` (`/health`, `/ready`, 401 unauth `/api/v1/simulation/benchmark`, Operator login -> 200 `backend-unified-core-frozen` 100 runs, `trace_revision()` fails truthfully without `.git`) | **PASS** (192 files, 2,214.7 KiB) |
| Real `docker build` / `docker run` | `docker info` / `/var/run/docker.sock` check | **`NOT_RUN`** (no Docker daemon on WSL2 host) |
| Minimal simulator CLI export (R08) | `.local/phase01-simulator/bin/python -m src.simulator.run --scenario mvp1 --output-dir <tmp>` + JSON/HTML validation | **PASS** (9 requests, 361 frames, `viewer.html` 1,432,782 bytes with embedded replay) |
| Ruff lint & format | `.local/phase01-backend/bin/ruff check src/ tests/ eval/tests/ scripts/check_docs.py` & `ruff format --check ...` | **PASS** (0 errors, 269 files formatted) |
| Guidebook docs check (default) | `.local/phase01-backend/bin/python scripts/check_docs.py` | **PASS** (50 md files, 131 internal links) |
| Stricter F06 product docs check | `.local/phase01-backend/bin/python scripts/check_docs.py --product` | **EXPECTED FAIL (exit 1)** — 26 valid legacy references across 5 product docs reported to Hydrogen (§7) |
| CI YAML & Makefile dry-run | `yaml.safe_load(open(".github/workflows/ci.yml"))` & `make -n docs-check docs-check-product install run eval-test` | **PASS** |
| Dependency checks | `.local/phase01-simulator/bin/python scripts/dependencies.py check simulator` / `.local/phase01-backend/bin/python scripts/dependencies.py check backend` | Simulator **PASS**; local backend venv **EXPECTED FAIL (exit 1)** strictly on residue `psycopg==3.3.9` & `psycopg-binary==3.3.9` |
| OpenAPI snapshot & offline agent eval | `scripts/export_openapi.py --check` & `OPENAI_API_KEY="" eval/run_agent_eval.py --offline --out /tmp/g6c2-agent-eval` | **PASS** (OpenAPI match; 55/55 dataset & thresholds valid) |
| Complete `eval/tests/` suite | `make eval-test PYTHON=.local/phase01-backend/bin/python` | **PASS** (`26 passed in 57.40s`, including upgraded real offline `run_eval.py` test) |
| Minimal simulator suite | `.local/phase01-simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider` | **PASS** (`180 passed in 8.62s`) |
| Full backend suite | `APP_ENV=test OPENAI_API_KEY=test-key LANGCHAIN_TRACING_V2=false .local/phase01-backend/bin/python -m pytest tests/ -q --tb=short` | **PASS** (`1115 passed, 0 failed, 0 skipped in 196.84s`) |
| Frontend lint, typecheck, unit tests | `cd frontend && npm run lint && npm run typecheck && npm test` | **PASS** (`eslint` 0/0, `tsc` 0, `22 files / 107 passed in 7.79s`) |
| Frontend default Turbopack build | `cd frontend && npm run build` | **PASS** (Next.js 16.4.6 Turbopack, `18/18` routes) |
| Diff whitespace hygiene | `git diff --check` | **PASS** (fixed 1 trailing blank line in `.dockerignore`) |
| Live LLM / Browser E2E / GitHub Actions CI | — | **`NOT_RUN`** (no live API key, no browser runner, no push/CI trigger in scope) |

---

## 11. G6-C.2 v2 Targeted Remediation (after Independent Review @ `debd8abb0dc7b481080204f9a62f9a2260c8e6ac`)

Independent verification of G6-C.2 v1 passed all core suites (`1115/1115` backend, `26/26` eval, `180/180` minimal simulator, `107/107` frontend, `18/18` default Turbopack, clean backend/simulator dependency profiles, OpenAPI/TS, Ruff, simulator CLI export, frozen baseline & `12/12` G6-B checksums, staged production runtime benchmark smoke) and requested targeted remediation for **R1**, **R2**, and a **clean-mirror docs discrepancy handoff note**.

### 11.1 R1 — Fail Offline Eval Smoke on Execution Errors & Consolidate Validation
- **Files modified:** `eval/run_eval.py`, `eval/tests/test_eval_scripts.py`, `.github/workflows/ci.yml` (0 changes to production `src/`, `frontend/`, `config/`, `migrations/`, `tests/`, or `eval/evidence/`).
- **Execution correctness vs quality threshold separation (`eval/run_eval.py`):**
  - Added `load_cases(dataset)` failing fast with exit code **`2`** on missing, empty (0 cases), or malformed JSONL datasets.
  - Added `Executed cases` and `Execution errors` (`0/{total}`) rows to `## 3. Metrics`.
  - After writing the report (preserving per-case diagnostics), `main()` now **always returns exit code `2`** whenever `error_count > 0` (any case raised an unexpected exception), regardless of `--strict`.
  - Clean execution (`error_count == 0`) preserves existing quality-threshold semantics: exit `1` when `--strict` and `pass_rate < threshold`, exit `0` with `REGRESSION:` warning when non-strict (offline stub results are never confused with execution crashes or real AI quality).
- **Consolidated validator (`eval/run_eval.py`):**
  - Added shared `validate_report(report_path, *, expected_cases, require_offline)` checking file existence/non-empty content, all 6 required headings, `OFFLINE STUB` mode marker when offline, `Executed cases > 0`, `Execution errors == 0/<total>` (`PASS`), consistent totals across metrics & per-case feedback count, and zero `EXCEPTION:` entries.
  - Added `--smoke` CLI entrypoint (`run_smoke(...)`) reused by both CI (`.github/workflows/ci.yml`: single command `python eval/run_eval.py --smoke --out "$RUNNER_TEMP/eval-report.md"`) and `eval/tests/test_eval_scripts.py`, eliminating duplicated inline shell/Python assertions.

### 11.2 R2 — Protect Default Generated Report (`eval/results/report.md`) When Present OR Absent
- `eval/results/report.md` is matched by `.gitignore` (`/eval/results/*`) and is absent in clean checkouts; relying on `git diff --exit-code` fails to detect modifications/creation of ignored or untracked files.
- Added filesystem-level `snapshot_default_report()` and `verify_default_report_unchanged()` inside `eval/run_eval.py` and invoked them automatically in `run_smoke()` (and in pytest):
  1. If `eval/results/report.md` **existed** before execution -> fails unless byte-for-byte unchanged after execution.
  2. If `eval/results/report.md` was **absent** before execution -> fails if the file is created during execution.
  3. `--smoke` also refuses (exit `2`) if `--out` resolves to the default report path itself.

### 11.3 Handoff Correction for G6-C.3 (Hydrogen)
- **Clean-mirror vs local working-tree discrepancy:** Independent execution of `scripts/check_docs.py --product` on a clean mirror checkout (`debd8ab`) reported **40 findings across 8 documents**, whereas our local working tree reported **26 findings across 5 documents**.
- **Root cause:** Leftover local gitignored/untracked directories and files on disk (e.g., `__pycache__`-only directories such as `src/agents/tools/`, `src/simulator/src/`, `src/simulator/src/{dispatch,coordination,optimizers}/`, plus gitignored `eval/results/report.md` and local artifacts) satisfied local `Path.exists()` checks even though they do not exist in a clean checkout.
- **Action for Hydrogen (G6-C.3):** Run `python scripts/check_docs.py --product` on a **clean checkout** (free of leftover `__pycache__` / gitignored files) as the authoritative baseline for resolving all 40 findings across 8 documents before enabling `scripts/check_docs.py --all` in CI. No legacy documentation was modified and no dummy files were created in this hotfix.

### 11.4 G6-C.2 v2 Targeted Verification

| Check | Exact Command | Outcome |
|---|---|---|
| Ruff lint & format (affected files) | `.local/phase01-backend/bin/ruff check eval/run_eval.py eval/tests/test_eval_scripts.py && ruff format --check ...` | **PASS** (0 errors, 2 files formatted) |
| CI workflow YAML syntax | `.local/phase01-backend/bin/python -c 'import yaml; yaml.safe_load(open(".github/workflows/ci.yml"))'` | **PASS** |
| Focused eval regression tests (R1 + R2) | `.local/phase01-backend/bin/python -m pytest eval/tests/test_eval_scripts.py -v` | **PASS** (`11 passed in 22.17s`, covering offline smoke, 10/10 injected exceptions, empty dataset & malformed reports, execution vs `--strict` quality distinction, and present+absent default report guard) |
| Revised CI eval smoke equivalent | `OPENAI_API_KEY="" LANGCHAIN_TRACING_V2=false .local/phase01-backend/bin/python eval/run_eval.py --smoke --out /tmp/g6c2v2-ci-smoke.md` | **PASS** (`10 cases executed, 0 execution errors, stub pass=10/10`) |
| Explicit negative execution-error probe | Inject `RuntimeError` in all 10/10 cases -> `run_eval.run_smoke(..., strict=False)` & `validate_report(...)` | **PASS (correctly failed)**: exit code `2` + `ValueError: Evaluation report contains execution errors: 10/10 (status=FAIL)` |
| Clean-checkout report absence probe | Copy repo to `/tmp/r2-clean-checkout-*` with `eval/results/report.md` absent -> `python eval/run_eval.py --smoke --out <tmp>/ci-out.md` | **PASS**: exit code `0`, report written to `<tmp>`, `eval/results/report.md` remained absent |
| Complete `eval/tests/` suite | `make eval-test PYTHON=.local/phase01-backend/bin/python` | **PASS** (`30 passed in 54.01s`) |
| Evidence & diff hygiene | `git diff --check`, `git diff --exit-code -- eval/results/report.md`, SHA-256 check on G5 + `12/12` G6-B + frozen baseline | **PASS** (all checksums intact, `eval/results/report.md` unchanged) |
| Real Docker build/run | — | **`NOT_RUN`** (pending G6-C.4; public Showcase deployment & Battle provenance remain deferred) |

### 11.5 Independent Acceptance of G6-C.2 v2
- **Accepted Mirror Commit:** `3a3b3ab22b6c04116fc87b45c0cb461eb9a50ddf` (Independent Review **PASS** — closed R1, R2, and clean-mirror docs discrepancy handoff; authorized progression to G6-C.3).
