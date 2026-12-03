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
