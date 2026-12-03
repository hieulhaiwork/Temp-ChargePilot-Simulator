# ChargePilot — Product Finalization G6-C.3 Documentation Cleanup & Rationalization Report

- **Date:** 2026-12-03
- **Branch / Base HEAD:** `feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129`
- **Accepted Input Checkpoint (G6-C.2 v2):** mirror `3a3b3ab22b6c04116fc87b45c0cb461eb9a50ddf`
- **Executor:** Gemini (G6-C.3 Documentation Cleanup & Repository Rationalization only; G6-C.4 not started; no commit/push/merge)
- **Status:** `G6_C3_READY_FOR_REVIEW` · `HANDOFF_READY`

---

## 1. Files Rewritten / Updated

- **Agent governance & handoff (C.3.1):**
  - `AGENTS.md` — canonical shared agent instruction file consolidating all governance, takeover, HACP, AI-logging, external library, and protected invariants.
  - `CLAUDE.md` — concise adapter pointing to `AGENTS.md`.
  - `PROJECT_CONTEXT.md` — compact quick-rehydrate document (Interactive Showcase architecture, invariants, canonical doc links; removed duplicate checkpoint ledger).
  - `frontend/AGENTS.md` — preserved exact `<!-- BEGIN:nextjs-agent-rules -->` block verbatim + Interactive Showcase frontend rules.
  - `src/simulator/AGENTS.md` — updated for all agents, Unified Core `StationKernel`, minimal simulator boundary, and `src/simulator/viewer/chargepilot-replay.html`.
  - `docs/handoff/HANDOFF.md` — rationalized to concise current checkpoint (~115 lines) with link to byte-identical archive.
  - `docs/handoff/PRODUCT_FINALIZATION_G6C2_REPORT.md` — recorded independent acceptance of G6-C.2 v2 (`3a3b3ab`) and removed trailing blank line at EOF.
- **Current product documentation (C.3.2):**
  - `README.md` — single authoritative Quick Start (isolated SQLite run DB, `make migrate`, loopback `APP_HOST=127.0.0.1`, `--workers 1`, local personas, frontend URLs), accurate tech stack, demo walkthrough, testing, benchmark summary with limitations, and verified team table.
  - `ARCHITECTURE.md` — current Single Primary Live Runtime, Unified Core, SQLite/Alembic, Guard chokepoint, AI-1/AI-4, Operator Battle isolation, standalone CLI boundary, and 4 distinct benchmark/evidence layers.
  - `docs/architecture_diagram.md` — updated Mermaid diagrams (system overview, Live/Guard flow, AI-1/AI-4 flow, Battle/Standalone flow, 4-layer model); explicitly notes browser rendering was not re-verified in this doc gate.
  - `docs/PRD.md`, `docs/FEATURE_REGISTRY.md`, `docs/business-overview.md` — preserved original FR traceability while reconciling Interactive Showcase scope, removing stale paths (`src/simulator/base.py`, `src/forecast/`, `config/scenarios/mvp1`, `tests/test_forecast/`, `site-map.test.tsx`, `scripts/check_registry.py`), and separating implemented vs removed/deferred/unverified features.
  - `config/README.md` — deduplicated Quick Start (linked to `README.md` §4), distinguished product catalog vs 4-port research fixtures.
  - `frontend/README.md`, `eval/README.md`, `src/simulator/README.md`, `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md` — updated to current Unified Core paths, Interactive Showcase frontend on `/`, `eval/run_eval.py --smoke`, and `src/simulator/viewer/chargepilot-replay.html`.
- **ADRs, plans, logs & validation (C.3.3–C.3.5):**
  - `docs/adr/README.md` — classified all ADR-001 … ADR-022 (`Current` / `Partially superseded` / `Superseded` / `Historical`), fixed stale `base.py` / `config/station.yaml` refs.
  - `docs/adr/ADR-005-persistence-sqlalchemy-alembic.md`, `ADR-006-danh-tinh-jwt-resident-id-server-side.md`, `ADR-015-pham-vi-mvp4-va-quy-tac-bang-chung.md` — added concise 2026-12-03 status notes while preserving original text.
  - `docs/plan/56-deploy-render-image.md` — marked explicitly as historical 2026-11-22 test deployment context.
  - `JOURNAL.md`, `WORKLOG.md`, `presentation/README.md` — appended only verified accepted milestone facts and honest missing-artifact status (no invented feedback, URLs, videos, or contributions).
  - `scripts/check_docs.py`, `tests/test_check_docs.py` — expanded `PRODUCT_REQUIRED_DOCS` to 25 canonical docs and added explicit `DOCUMENTED_GENERATED_PATHS = {"eval/results/report.md"}` with focused regression test.
  - `.github/workflows/ci.yml` — activated `python scripts/check_docs.py --all` in `backend` job after clean-tree validation passed.

---

## 2. Files Created

- `GEMINI.md` — adapter pointing to `AGENTS.md`.
- `docs/handoff/HANDOFF_HISTORY_2026-12-03.md` — byte-for-byte archive of `HANDOFF.md` before G6-C.3 rewrite (SHA-256 `06b405ce704897abf3e50c1babb85041a01e848ad54d3663cd24ed16139f13c6`).
- `docs/README.md` — primary documentation index organized into 6 clear categories.
- `docs/DELIVERABLES.md` — honest assessment of all 10 organizer deliverables.
- `docs/adr/ADR-021-interactive-showcase-runtime.md` — records implemented Interactive Showcase runtime, clock hold leases, and isolated Operator Battle Mode (`Proposed`, no mentor approval claimed).
- `docs/adr/ADR-022-sqlite-local-persona.md` — records implemented SQLite-only persistence and loopback-restricted local personas (`Proposed`, no mentor approval claimed).
- `eval/evidence/README.md` — complete evidence index and future evidence standard.
- `docs/handoff/PRODUCT_FINALIZATION_G6C3_REPORT.md` — this report.

---

## 3. Files Removed or Moved

### Moved (1 file)
- `README_boilerplate.md` → `docs/guide/templates/README_boilerplate.md` (contents preserved byte-for-byte).

### Removed (64 tracked files — 0 local-only files deleted)
- **Legacy UI mockups (`docs/mockups/`, 60 tracked files):** HTML/CSS/JS/SVG prototypes of the retired multi-page dashboards.
- **Obsolete task prompts (4 tracked files):**
  - `docs/ui-demo-integration/CODEX_DEMO_FINALIZATION_PROMPT.md`
  - `docs/ui-demo-integration/CODEX_DEMO_PORT_PROMPT_V2.md`
  - `docs/ui-demo-integration/GEMINI_DEMO_FIX2_RESUME_PROMPT.md`
  - `docs/handoff/CHARGEPILOT_CODEX_HOTFIX_V2_PROMPT.md`

---

## 4. Reasons for Deletions & Historical Recovery References

- **`docs/mockups/` (60 files):** Verified via repo-wide scan and `git ls-files --others docs/mockups/` (`0` untracked files): zero runtime imports, zero build dependencies, zero test dependencies, zero unique submission evidence. Only 4 informational doc comments in `frontend/src/` mention the old design origin (left untouched to avoid modifying frontend code). Fully recoverable from Git commit `bc1bae14bd1a80bc818d234ee42d9c1a37872129` (and documented in `docs/README.md` §5).
- **4 obsolete task prompts:** One-off agent assignment prompts superseded by completed gate reports (`PRODUCT_FINALIZATION_G1..G6_REPORT.md`, `HOTFIX_V2_IMPLEMENTATION_REPORT.md`); contain no unique evidence. All 4 are tracked in Git and fully recoverable from commit `bc1bae14bd1a80bc818d234ee42d9c1a37872129`.

---

## 5. Remaining Historical Documents & Why Preserved

- `docs/guide/` & `docs/communication/` — organizer Technical Guidebook and HACP communication protocol (kept intact).
- `docs/plan/55-ci-runner.md` — active self-hosted CI runner operations guide.
- `docs/plan/56-deploy-render-image.md` & earlier `docs/plan/`, `docs/design/` — preserved as historical design/deployment context (marked historical; not presented as current product instructions).
- `docs/ai1/`, `docs/ai4/`, `docs/refactor/`, `docs/ui-demo-integration/` (reports/reviews), `docs/handoff/` (gate reports, reviews, `HANDOFF_HISTORY_2026-12-03.md`), `docs/research/RESEARCH-SC-16.pdf`, `src/simulator/docs/` — preserved for research traceability, acceptance audit trail, and reproduction references.

---

## 6. Before / After Documentation Inventory

| Metric | Before G6-C.3 (Accepted G6-C.2 v2) | After G6-C.3 |
|---|---|---|
| `docs/handoff/HANDOFF.md` lines | 1,090 lines | ~116 lines (original preserved byte-for-byte in `HANDOFF_HISTORY_2026-12-03.md`) |
| Root agent instruction files | `AGENTS.md` + `CLAUDE.md` (duplicate rules) | `AGENTS.md` (canonical) + `CLAUDE.md` & `GEMINI.md` (adapters) |
| Legacy `docs/mockups/` files | 60 tracked files | 0 (removed; recoverable from `bc1bae1`) |
| Obsolete task prompts | 4 tracked files | 0 (removed; recoverable from `bc1bae1`) |
| `README_boilerplate.md` | Repo root | `docs/guide/templates/README_boilerplate.md` |
| ADRs in `docs/adr/` | ADR-001 … ADR-020 | ADR-001 … ADR-022 (all classified in `docs/adr/README.md`) |
| `scripts/check_docs.py --product` scope | 13 docs (38/40 errors on clean tree) | 25 canonical docs (**0 errors** on both local & clean projected tree) |

---

## 7. Documentation Checker Results (Normal & Clean Projected Tree)

- `python scripts/check_docs.py` (guidebook): **PASS** (`51 md files, 131 internal links`).
- `python scripts/check_docs.py --product` (local tree): **PASS** (`25 md files`, 0 errors).
- `python scripts/check_docs.py --all` (local tree): **PASS** (0 errors).
- `python scripts/check_docs.py --all` (**clean projected tree** in `/tmp` excluding deleted files, gitignored `eval/results/report.md`, caches, and stale local directories): **PASS** (0 errors).
- `pytest tests/test_check_docs.py -v`: **5 passed** (includes new test verifying `DOCUMENTED_GENERATED_PATHS` does not hide retired paths like `src/forecast/train.py`).
- `ruff check` & `ruff format --check` on `scripts/check_docs.py` and `tests/test_check_docs.py`: **PASS**.
- `.github/workflows/ci.yml` YAML validation & `git diff --check`: **PASS**.

*Not run in this documentation gate (per §7 — deferred to G6-C.4):* full backend/simulator/frontend product test suites, real Docker build/run, browser E2E, Mermaid visual rendering.

---

## 8. CI Documentation Gate Activation

- Updated `.github/workflows/ci.yml` (`backend` job, `Check docs` step) from `python scripts/check_docs.py` to `python scripts/check_docs.py --all` after clean-tree validation passed with 0 errors.
- All other CI jobs, tests, deploy triggers, branch conditions, and dependencies remain 100% unchanged.

---

## 9. Evidence Integrity Results

- G5 baseline `eval/evidence/g6-a-showcase/g5-baseline.json` (`8feb12b6...`): **MATCH**.
- All **12/12** G6-B measurement JSONs in `eval/evidence/g6-b-showcase/`: **MATCH** `manifest.json`.
- Frozen baseline `eval/evidence/2026-11-24-unified-core-frozen-baseline/{manifest,benchmark}.json`: **MATCH**.
- Local-only AI-4 bundles (`eval/evidence/2026-11-26-ai4-g{5,6b}/`): **UNTOUCHED**.
- Zero production source files (`src/{optimizer,guard,db,api,models,llm_chat,services,simulator/core,simulator/hybrid_station.py}`), migrations, frontend code, OpenAPI/TS schemas, or `requirements.txt` modified.

---

## 10. Updated Deliverable Statuses (Summary of `docs/DELIVERABLES.md`)

- `COMPLETE` (local verified): **#1 Source Code** (pending G6-C.4 & commit/push), **#3 Architecture Diagram** (Mermaid syntax verified; visual render pending).
- `INCOMPLETE`: **#2 README** (Student IDs `[cần điền]`), **#7 Pitch Deck** (missing `pitch_deck.pptx`), **#8 Weekly Journal** (week 1 05–15/11), **#9 Worklog** (05–15/11 & individual breakdown), **#10 Evaluation Evidence** (no live LLM / verified user feedback).
- `NOT_VERIFIED`: **#4 AI Logs** (portal submission receipt), **#5 Live URL / Deploy** (public Showcase deployment deferred), **#6 Video Demo** (missing `video_demo.mp4` / URL).

---

## 11. Remaining Blockers & Decisions

1. **G6-C.4:** Real `docker build` / `docker-smoke` on a Docker-enabled host + full cross-layer final verification.
2. **Deferred deployment decisions:** Public Showcase deployment architecture and Battle provenance in Docker without `.git`.
3. **Human decisions:** Retirement of legacy public URL `frontend/public/chargepilot-replay.html` (R08), retention policy for local-only AI-4 raw bundles (`eval/evidence/2026-11-26-ai4-g{5,6b}/`), Student IDs & remaining submission deliverables (`pitch_deck.pptx`, `video_demo.mp4`, live LLM eval / user feedback).

---

## 12. G6-C.3 v2 — Targeted Documentation Remediation (R1–R4)

### A. Implementation Status

- **Status:** `G6_C3_V2_READY_FOR_REVIEW` · `HANDOFF_READY`
- **Branch / Local HEAD:** `feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129`
- **Inputs preserved:** G6-C.2 v2 accepted mirror (`3a3b3ab22b6c04116fc87b45c0cb461eb9a50ddf`) and all accepted G6-C.3 v1 work reviewed at mirror `2bf614b6d43143c3af4705b7b465c25cac1c608e` (`CHANGES_REQUIRED` on R1–R4).
- **Scope discipline:** Documentation remediation and comment-only cleanup for R1–R4 only. G6-C.4 was **not** started; no commits, pushes, merges, resets, or deploys were executed.

### B. R1–R4 Remediation Matrix

| Item | Priority | Finding from Review `2bf614b` | Fix Applied in G6-C.3 v2 | Verification |
|---|---|---|---|---|
| **R1** | P0 (Blocking) | `python scripts/check_docs.py --all` failed on clean checkout (`REPOPATH missing [docs/README.md:51] -> docs/research/RESEARCH-SC-16.pdf`) because the PDF is gitignored (`/docs/research/RESEARCH-SC-16.pdf`) and absent in a clean checkout. | Updated `docs/README.md` line 51 to preserve the research reference to `RESEARCH-SC-16.pdf` as a local/external research reference not tracked in Git, without backticking a missing repo path, modifying `.gitignore`, adding dummy files, or weakening `check_docs.py`. | **PASS** on both local repo and strict clean projected tree (with `docs/research/RESEARCH-SC-16.pdf` explicitly absent). |
| **R2** | P1 | `docs/FEATURE_REGISTRY.md` retained contradictory historical statuses in §§0–7 (F7 marked `ĐANG HOÃN`/`Planned`, MT7/MT8/AC5–10 marked `KHÔNG CODE`, §4 claiming AI-4/AI-1 do not read `DecisionTrace`, §0/F6/FR16 claiming SQLite is temporary / PostgreSQL `PENDING` / missing `proposals` & `consents`, F5 citing 66 tests and deferred `NegotiationCard`, F12/F13/FR9 citing remaining forecast stubs/skipped tests, §7 G2 saying `check_docs.py` only scans `docs/guide/`). | Reconciled §§0–7 against actual code, `src/db/tables.py`, migrations, and previously accepted G6-C.2 v2 evidence (`3a3b3ab`, explicitly labeled as historical accepted evidence, not re-run in v2). Updated F4/F5/F6/F7/F8/F10/F12/F13, T1.3/T2.3/T3.6, MT4–MT9, FR1/FR9/FR15/FR16 (citing actual verified SQLite tables `decision_log`, `decision_traces`, `decision_trace_bookings`, `negotiation_proposals`, `negotiation_consents`, `vehicle_revisions` without overclaiming full FR16 completion), FR17–FR27, AC1–AC17, §4, §5–§6 (preserving 2026-11-25 Human decisions & `R-1..R-6` backlog with original dates/labels as historical governance records), and §7 G2. Retained all 5 current unverified limitations explicitly. | **PASS** (`check_docs.py --all` + strict clean projected tree + G1 test-name grep verification). |
| **R3** | P2 | `README.md` minimal simulator commands omitted isolated `.simulator` venv creation/invocation; AI log hook note implied unqualified optionality without distinguishing project contributors. | Replaced bare simulator install/pytest commands in `README.md` §7 with the exact supported `.simulator` venv pattern matching `src/simulator/README.md` (`python3.12 -m venv .simulator`, `.simulator/bin/python scripts/dependencies.py install simulator`, `.simulator/bin/python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider`). Clarified `README.md` §4 that `scripts/setup_hooks.sh` is optional for ordinary local users while AI-assisted contributors must follow `AGENTS.md`. | **PASS** (`check_docs.py --all` + `git diff --check`). |
| **R4** | P2 | Stale `docs/mockups/...` references remained in comments of 4 frontend source files; introductory historical notes in `docs/PRD.md`, `docs/business-overview.md`, and `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md` needed unambiguous separation from current Interactive Showcase instructions. | Applied strictly **comment-only** cleanup in `frontend/src/app/globals.css`, `frontend/src/components/ui/Icon.tsx`, `frontend/src/components/ui/blocks.tsx`, and `frontend/src/components/station/status.tsx` (zero CSS rules, tokens, JSX, or runtime behavior modified). Clarified historical framing in introductory sections of `docs/PRD.md` (line 15), `docs/business-overview.md` (line 33), and `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md` (moved 03/12/2026 Unified Core current-scope banner above historical 21–22/11 notes). | **PASS** (`grep -rn "docs/mockups" frontend/src/` = 0 hits; `git diff` confirms comment-only changes; `check_docs.py --all` PASS). |

### C. Files Changed in G6-C.3 v2 and Reasons

| File | Change Type | Reason |
|---|---|---|
| `docs/README.md` | Documentation | **R1:** Describe `RESEARCH-SC-16.pdf` as a local/external research reference (not a tracked repo file). |
| `docs/FEATURE_REGISTRY.md` | Documentation | **R2:** Reconcile §§0–7 statuses, SQLite-only DB, AI-1 G0–G4, AI-4/DecisionTrace, Interactive Showcase frontend, removed Forecast stubs, historical 2026-11-25 governance framing, and §7 G2. |
| `README.md` | Documentation | **R3:** Align isolated `.simulator` venv commands with `src/simulator/README.md` and distinguish ordinary local users vs AI-assisted project contributors for AI log hooks. |
| `frontend/src/app/globals.css` | **Comment-only** | **R4:** Remove stale `docs/mockups/...` references from CSS comments (0 rule/token changes). |
| `frontend/src/components/ui/Icon.tsx` | **Comment-only** | **R4:** Remove stale `docs/mockups/cu-dan/assets/kit.js` reference from header comment. |
| `frontend/src/components/ui/blocks.tsx` | **Comment-only** | **R4:** Remove stale `docs/mockups/cu-dan/assets/kit.js` reference from header comment. |
| `frontend/src/components/station/status.tsx` | **Comment-only** | **R4:** Remove stale `docs/mockups/...` reference from header comment. |
| `docs/PRD.md` | Documentation | **R4:** Label historical v0.4 (21/11/2026) source list explicitly as historical traceability. |
| `docs/business-overview.md` | Documentation | **R4:** Label 26/11/2026 RC bullet list explicitly as historical target list pointing to `docs/FEATURE_REGISTRY.md`. |
| `src/simulator/docs/SIMULATOR_INTEGRATION_CONTRACT.md` | Documentation | **R4:** Place 03/12/2026 Unified Core current-scope banner above 21–22/11 historical integration notes. |
| `docs/handoff/PRODUCT_FINALIZATION_G6C3_REPORT.md` | Handoff report | Record G6-C.3 v2 remediation matrix, verification evidence, and clean-tree method. |
| `docs/handoff/HANDOFF.md` | Handoff checkpoint | Update status to `G6_C3_V2_READY_FOR_REVIEW` / `HANDOFF_READY` and release editing lock. |

### D. Actual Verification Results (G6-C.3 v2)

| Check | Exact Command | Result |
|---|---|---|
| Guidebook docs check (local) | `.local/phase01-backend/bin/python scripts/check_docs.py` | **PASS** — `51 md files, 131 internal links` (exit 0) |
| Product docs check (local) | `.local/phase01-backend/bin/python scripts/check_docs.py --product` | **PASS** — `25 md files, 171 internal links, 4 anchors, 619 declared repo paths` (exit 0) |
| Full docs check (local) | `.local/phase01-backend/bin/python scripts/check_docs.py --all` | **PASS** — 0 errors (exit 0) |
| Docs checker unit tests | `.local/phase01-backend/bin/python -m pytest tests/test_check_docs.py -q` | **PASS** — `5 passed` (exit 0) |
| Strict clean projected tree (`guidebook`, `--product`, `--all`) | Temp directory projection excluding all `.gitignore` matches (`git check-ignore --no-index --stdin`) and deleted files, then `scripts/check_docs.py [--product|--all] --root <tmp>` | **PASS** — `822` projected clean files, `275` gitignored files excluded (including `docs/research/RESEARCH-SC-16.pdf`), `86` deleted files excluded; `51` guidebook docs / `25` product docs / `171` links / `4` anchors / `619` declared repo paths all exit 0 |
| Frontend stale comment check | `grep -rn "docs/mockups" frontend/src/` | **PASS** — 0 matches |
| Diff whitespace & newline check | `git diff --check` | **PASS** — exit 0, no output |
| Full backend / frontend / simulator suites | *(Not executed in G6-C.3 v2 per scope)* | **NOT_RUN in G6-C.3 v2** — latest accepted execution remains G6-C.2 v2 @ `3a3b3ab` (`1115/1115` backend, `30/30` eval, `180/180` simulator, `107/107` Vitest, `18/18` Turbopack) |

### E. Clean Projected Tree Verification Method

Why G6-C.3 v1 missed R1: `docs/research/RESEARCH-SC-16.pdf` is listed in `.gitignore` (line 97) yet remained force-tracked locally in `git ls-files`, so a projection copying all `git ls-files` entries inadvertently kept the PDF.

Corrected G6-C.3 v2 clean-tree method:
1. Enumerate candidate paths from `git ls-files` union `git ls-files --others --exclude-standard` (`1183` candidates).
2. Pipe **all** candidates through `git check-ignore --no-index --stdin` and exclude every matched path (`275` paths excluded, including `docs/research/RESEARCH-SC-16.pdf` and all local-only/gitignored reports).
3. Exclude all locally deleted paths (`86` paths excluded, including `docs/mockups/` and removed root `README_boilerplate.md`).
4. Copy the remaining `822` clean files into a fresh `/tmp/p019-clean-tree-*` directory.
5. Explicitly assert absence of 10 paths in the projected tree: `docs/research/RESEARCH-SC-16.pdf`, `eval/results/report.md`, `eval/evidence/2026-11-26-ai4-g5`, `eval/evidence/2026-11-26-ai4-g6b`, `.local`, `.simulator`, `.venv`, `frontend/node_modules`, `docs/mockups`, `README_boilerplate.md`.
6. Execute `scripts/check_docs.py`, `--product`, and `--all` with `--root <tmp>` against the projected tree and verify exit code `0` for all three.

### F. Protected Scope Verification

- **Frontend edits (`R4`):** Verified via `git diff -- frontend/src/app/globals.css frontend/src/components/ui/Icon.tsx frontend/src/components/ui/blocks.tsx frontend/src/components/station/status.tsx` — 100% comment-only (`+7/-9` comment lines across 4 files; zero CSS rules, tokens, TSX, or logic changed).
- **Legacy public viewer (`R08`):** `frontend/public/chargepilot-replay.html` remains present and unmodified (`15462` bytes).
- **Immutable archive & organizer docs:** `docs/handoff/HANDOFF_HISTORY_2026-12-03.md` SHA-256 unchanged (`06b405ce704897abf3e50c1babb85041a01e848ad54d3663cd24ed16139f13c6`); organizer guidebook files under `docs/guide/` (excluding moved `templates/README_boilerplate.md`) untouched.
- **Protected evidence checksums unchanged:**
  - `eval/evidence/g6-a-showcase/g5-baseline.json`: `8feb12b6725c4e2ba1ec64674c74ab1ac980411ff26ae66dc66f3291170d954d`
  - `eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json`: `70b94c0cd21657554c846d1a80e626e97d58612ad7997ffe4249cc74a3d8dc07`
  - `eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json`: `fb92bba0768b85a5ae8f4c912c1dfd199e7b13fa7a6da358b6e913cc95824314`
  - `eval/evidence/g6-b-showcase/`: untouched in G6-C.3 v2.
- **Zero prohibited modifications in G6-C.3 v2:** No changes to backend runtime, simulator kernel/physics, optimizer/policies, Guard, AI-1/AI-4 implementation, API contracts, OpenAPI/TS snapshots, DB schema/migrations, dependencies, Docker, deployment config, or CI workflow behavior.
- **Git state:** `feature/demo-showcase` @ `bc1bae14bd1a80bc818d234ee42d9c1a37872129`, `173` tracked modified/deleted entries + `20` untracked entries (exactly `+4` tracked entries over G6-C.3 v1 from the 4 comment-only frontend files).

### G. Remaining Limitations (Unchanged, Explicitly Preserved)

1. Live LLM evaluation is **not verified** (`NOT_RUN`).
2. Public Showcase deployment is **not verified** (deferred deployment design).
3. Browser E2E testing is **not verified** (`NOT_RUN`).
4. Battle provenance in Docker without `.git` remains a **separately deferred deployment decision**.
5. Real `docker build` / `docker-smoke` on a Docker-enabled host is **pending G6-C.4**.
6. Human / team submission decisions remain open: retiring `frontend/public/chargepilot-replay.html` (R08), disposition of local-only AI-4 raw bundles (`eval/evidence/2026-11-26-ai4-g{5,6b}/`), Student IDs, `pitch_deck.pptx`, `video_demo.mp4`, and AI logs portal receipt (`docs/DELIVERABLES.md`).

### H. Next Action

1. **Independent Reviewer:** Re-verify G6-C.3 v2 (R1–R4) on a clean checkout (`python scripts/check_docs.py --all`) and accept G6-C.3.
2. **After G6-C.3 acceptance only:** Proceed to **G6-C.4** (real Docker verification on a Docker-enabled host + final cross-layer verification). Do **not** start G6-C.4 prior to review acceptance.
