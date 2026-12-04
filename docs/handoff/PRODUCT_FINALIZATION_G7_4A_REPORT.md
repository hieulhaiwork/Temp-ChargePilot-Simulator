# G7.4A — Run-scoped PostgreSQL storage (partial G7.4)

**Baseline:** exact mirror `06bf22b6e12b554470553461321c98f5b5b95a90`, 04/12/2026.
**Status:** `G7_4A_READY_FOR_REVIEW` only; G7.4 overall **INCOMPLETE**. This is not a request to accept full G7.4, deploy, or import historical records.

## 1. Prior checkpoint acceptance

Human-provided G7.3 local verification ended in `G7.3 LOCAL VERIFICATION PASS`: full backend 1183, eval 37, standalone simulator 183, frontend 109; 4 F1 offline/mock modes, 16 matched benchmark runs, generated API/docs and protected checksums green, no remaining test schemas. Mirror matches the previously delivered G7.3 tree. G7.3 accepted for isolated G7.4 implementation.

## 2. Implementation

- Added Alembic 0009 on top of unchanged revisions 0001–0008. All 13 operational tables require a run FK; active booking, proposal, consent idempotency and event uniqueness scoped; plans, load points and booking receipts use composite primary keys. Booking receipt is unique by (run, resident, key) per design §7.2. Accounts and catalog revisions remain global.
- Composite FKs enforce same-run and same-owner links for booking receipts, proposals, consents and applied revisions, and same-run trace links to trace. Technical booking pin cannot point at a different run. Global random entity IDs retain collision protection; booking-code generation performs a boolean global uniqueness check, not a history lookup.
- Operational transactions use a server-composed immutable RunScope (run ID, owner fence, PID of dedicated advisory lock session). ORM reads, writes and deletes filter by scope; upserts use explicit scope. Entry and final transaction checks hold a run row share lock and validate the actual advisory lock. No unscoped operational fallback. Health stays liveness; /ready checks scoped DB ownership.
- Lifecycle status guard, partial unique current owner, immutable fence/identity and read-only terminal run records. Operational database triggers reject row reassignment and writes/deletes against terminal runs; direct SQL cannot move operational records between runs. Test-only claim allows sequential runs and abandoned-active failure classification after owning the advisory lock; no attempt at physics recovery.
- Corrected the intermittent Copilot integer Retry-After header (float monotonic deadline could advertise 6s for a 5s cooldown). Use a one-ULP correction for the header only, without changing admission deadline, and deterministic regression clock.
- Test/evaluation database fixtures explicitly bind a synthetic run under the dedicated non-admin test role and generated schema; no test-only bypass in production startup. Existing legacy data oracles remain historical fixtures. Real product still uses one new run per unused local checkpoint. No changes to the simulator, optimizer, Guard, charge curves, tariffs, frontend/API contract, CI, frozen evidence or dependencies.

## 3. Migration boundary

Upgrade from fresh DB or 0008 seeded **but unused** checkpoint. Reject used/nonempty checkpoint (users included) within migration; no invented historical run ID, blind stamp, destructive cleanup, import or data loss. Product checkpoint startup remains local-only and one-run-ever. Downgrade allowed by the migration only for unused schemas; do not downgrade a used scoped DB to unscoped application. Preserve the original DB and take a verified backup before any approved migration/import. Fixture and smoke DBs only were used for implementation.

## 4. Verification

- Isolated PostgreSQL 16.2, Python 3.12.16, exact backend dependency profile; targeted PostgreSQL suite **40 PASS** (including metadata equality, downgrade, canonical catalog, tariff and scope tests). Three additional run-scope tests exercise two sequential runs with a shared user, overlapping plan versions/time points and receipt keys, historical approval/notification/event/decision/trace invisibility, old record overwrite and forged proposal rejected, immutable owner/terminal status, lost advisory lock and readiness refusal, unused-checkpoint migration refusal without mutation.
- Copilot and WHAT-IF targeted regressions **56 PASS** with corrected Retry-After calculation and deterministic clock. Initial full backend identified the intended new idempotency semantics in an old oracle; after oracle update, a second run exposed the floating-point header rounding issue. Neither test was skipped or relaxed.
- Simulator-only dependency profile **183 PASS**; frontend **109 PASS**, lint/typecheck/build (18 pages) on unchanged frontend. F1 4 x 55 offline/mock, all PRD thresholds passed. Historical/canonical + Monday/Sunday weekly benchmark: **16 matched runs PASS**, baseline KPI parity, 0 hard violations; no real LLM calls.
- Actual PostgreSQL/Uvicorn smoke: G7.3 seeded unused 0008 -> 0009, seed idempotent (3 vehicles, 26 periods), health/ready/vehicle/config/tariff HTTP 200, local isolated persona unchanged, run stopped and one scoped plan written; second launch refused (exit 3). Docker product image and public deployment NOT_RUN.
- Full backend **1186 PASS**, eval **37 PASS**, 0 remaining cp_test schemas on final production source. The final deterministic test-clock-only correction was independently rerun with the 56-test Copilot/WHAT-IF subset. Known third-party pytest deprecation warning only; no skipped failed tests.
- Ruff, format, docs, API snapshot, git diff checks PASS. Exact patch apply and protected-file verification recorded in delivery evidence. Human local verify remains pending.

## 5. Outstanding G7.4B acceptance criteria

G7.4A does **not** establish two product runs with persistent accounts in a shared DB. Test-only run switching deliberately remains restricted to generated test schemas. Do **not** enable shared product reuse yet.

- Complete durable lifecycle/provenance (non-null product tariff/model pins, completed-at-horizon, terminal reason), owner heartbeat and fail-closed clock/tasks/publication, explicit runtime-bound repository and captured scope for delayed jobs, callbacks and sandbox. The current process-level repository scope is sufficient for one-run-ever product only; do not swap a global scope under outstanding handlers.
- Real resident credential login/registration or explicitly seeded account credentials, persistent account/preferences without destructive startup upserts, owned vehicles and exact server ownership/model pins; distinguish background simulation users and restrict local operator bootstrap. No public/passwordless resident impersonation.
- Finish remaining scoped relationship FKs and tests (trace subject→actual live booking, audit/event/notification references where appropriate, proposal supersession), namespace background actors and run-specific fingerprints. Opaque hypothetical evidence IDs must not become fabricated live bookings.
- Complete stale/missing expected-run rejection in REST, WS, SSE, clock holds, AI/LLM/negotiation jobs and late responses; generation-separated FE role sessions, owned vehicle selection, stale cache reset/abort, generated OpenAPI/TS contracts.
- Full real two-run smoke against one DB, concurrent starters and lock loss during work, crash after TX1, login and account preference persistence, cross-run and cross-role tests, privacy review, then independent acceptance. No G7.5 until overall G7.4 accepted. Human historical inventory/backup approval remains separate.
