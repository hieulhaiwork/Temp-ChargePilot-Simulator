# Product Finalization G7.4B2 — shared local runs, lifecycle and fencing

**04/12/2026 · ChatGPT implementation · READY_FOR_HUMAN_VERIFICATION** (no public deployment).

## Baseline and G7.4B1 acceptance

- Human-provided verification log: dedicated PostgreSQL 16.16 non-admin role, 85 focused, 1188 backend, 37 eval, 183 minimal simulator, 109 frontend tests, 18/18 page build, four 55-case F1 evaluations and 16 benchmark runs PASS, zero remaining test schemas. The expected guardrail rejection in the injection test is not a failing test.
- Mirror `910e1fa056d06397a76cda7405394368f9e443c7` matched 856/856 paths and bytes of the preceding patch output. G7.4B1 accepted; incremental patch against that exact mirror; no commit/push.
- Human D7-02 approval: one shared station, persist accounts/owned vehicles across sequential runs, same-account users share **saved** state, separate per-login chat/draft/clock holds; retain historical operational data, no automatic recovery or purge, horizon read-only.

## Implementation

| Area | Implementation and acceptance boundary |
|---|---|
| PostgreSQL lifecycle | Migration `0011` adds start, heartbeat, terminal reason, immutable resolved run input JSON. Existing 0001–0010 unchanged. Unused 0010 may migrate; older used checkpoint/import refused. Head 0011 upgrade on a stopped used database is no-op. New local startup generates UUID even if old run label is supplied; only test fixtures accept explicit IDs. |
| Exclusive ownership | Dedicated original session advisory lock; partial unique active slot and terminal protection remain, no transparent reacquisition. After lock acquisition, old created/active rows marked failed (interrupted owner) before new row. Fresh simulator/config/catalog/tariff, no old plan/booking replay. Heartbeat interval 2s, bounded probe 5s; missing lock/network/timeout invalidates local authority; authoritatively reject writes, stop clock/dispatch/publication/workers. |
| Repository | Explicit immutable `RunScope` + captured local validator at REST/WS/background/runtime-store boundaries, context propagation to worker threads; actual product operational DB calls refuse an unbound scope. Check original PG holder and owner fence before/after transaction; no in-process switch to latest run. Global account transactions admitted by a live request are fenced too without incorrectly scoping global ID collision checks. Booking ID checked again under booking lock; preserve human-readable code and old history. |
| Access | Live REST expected header `X-Expected-Run-ID`; response `X-Run-ID`; 409 `stale_run`, 503 `run_not_ready`. Auth/login/me and capability are global account/current-run handshake, not history selectors. Existing role and ownership checks remain. |
| WebSocket | Authenticate token + expected run, tagged envelopes, run/role/recipient registry, snapshot-first registration serialized by send lock, token/current authority revalidated at send and every 2s while idle. Close 4409 on stale/terminal; 4401/4403 auth semantics retained. Public occupancy has no other resident booking/SOC/identity. Private account invalidation empty payload only to same account. |
| Chat, SSE, jobs and holds | Chat namespace incorporates credential, role, owner, run and client session. Cancel active SSE even when generator waiting, guard late chunks, clean graph namespace at shutdown; run-bound worker composition and cancellation on lost authority/horizon. Clock hold owner also binds credential digest; separate login cannot renew/release another login's hold. Old run cannot use hold ID on new run. |
| Frontend | Capability/expected run + tagged successful REST and WS; reject stale capability/late response/stream and WS frames, retire role generations while keeping valid tokens, remount run workspace and clear query/draft/chat/hold/Battle state; no readiness inferred from REST. Scoped resident feed invalidates resident queries and account display name; unedited profile follows committed changes, local draft stays local. |
| Horizon | Cap physics at scenario end, settle all due events/safety, close known trace and terminalize as completed. Authenticated operator final-station bundle and public-only resident final-site-map; no new actions, no automatic restart. Final snapshot is process-local, not a historical replay API. |
| Guard/physics | No modifications to simulator, optimizer, Guard, EV curves, legacy fixtures, frozen benchmark inputs, CI or Docker. Battle remains sandbox. |

## Verification

| Check | Evidence |
|---|---|
| G7.4B2 focused live tests | 4 tests real PostgreSQL: two JWT same account, privacy, independent holds, old expected-run/WS refusal, new-run idempotency and old booking retained; terminate owner and recover with fresh claim; SSE cancellation while idle; completed horizon and final access. PASS. |
| Focused architecture + run/DB/scope | 70 PASS on final repository composition. |
| Backend full | 1192 PASS (full regression on final backend source) |
| Eval suite | 37 PASS |
| Minimal simulator | 183 PASS |
| Frontend | 111 PASS; lint/typecheck/build 18/18 PASS; new tests for late REST/mutation and stale WS frames. |
| F1 and benchmarks | 4 × 55 legacy/canonical offline/mock F1 PASS; 16 benchmarks PASS, unchanged historical parity, zero hard violations and Sunday cost less than Monday. |
| Actual product startup | Local PG16.2/Uvicorn development one-worker: three unique server UUIDs; concurrent process refused; retained profile and car + previous booking; stale header rejected; old booking absent from new run; SIGKILL marks interrupted row failed on new claim; upgrade head no-op. PASS. |
| Static/protected | Ruff lint/format, generated OpenAPI, docs, patch apply check and byte comparison PASS; 255 protected paths unchanged; zero remaining cp_test schemas. |

## Operational caveats / next gate

- Apply only to verified G7.4B1 tree; keep historical databases/backups. If the previous 0010 checkpoint was already used, provision new local 0011 DB for this gate (no destructive reset; real migration/import separate D7-01). Once 0011 has been provisioned, seed catalog/accounts once before first run then reuse DB on restart without reseeding.
- No self-service registration, public demo account sharing mode, cloud deployment, reverse proxy, multiple workers, migration of existing user data or historical run explorer implemented. Public release remains subject to D7-07 and G7.6. Same-account committed profile/vehicles/booking/notification sync is intentional; user drafts may overwrite a concurrent edit if explicitly re-saved (last successful save), no conflict-resolution UI.
- Runtime admission uses 2s heartbeat, 5s fail-closed timeout and additional DB validations at boundary, not per pure physics step. G7.6 must measure multi-client performance on deployed hardware. Actual Docker image/CI not run here. Python 3.12 test environment warnings do not indicate failing tests.
- Graceful early stop preserves terminal operational records and whatever trace evidence is already durable; no fabricated close for interrupted work. On process death final in-memory snapshot is unavailable by design; historical DB evidence remains.
- Human local verification + independent review pending. Do not move to G7.5 until G7.4B2 accepted. Use verification script on dedicated test DB; no actual product DB involved.
