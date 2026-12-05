# ADR-024 — Simulation reset without service restart (R&D, PR-C1)

**Status:** Proposed (Showcase R&D, decision D-02 step 1 approved by PO 2026-12-05; agent does not set Accepted).

## Context
Before this ADR one backend process = one simulation run: the lifespan claims a PostgreSQL run (ADR-023 run isolation), builds the
runtime and workers, and closes the run (`stopped`, `graceful_shutdown`) at shutdown. A fresh run therefore needed a service restart,
which also mixes "reset the scenario" with "recover after a crash" (D-02: separate them; resume of the same run only once recovery is
proven safe — PR-C5).

## Decision
- A `RunSupervisor` task owns every run cycle of the process: claim → runtime / workers → active → close. Entering and leaving a cycle
  happen in this one task because a cycle binds context variables (run scope). The lifespan starts it, waits for the first cycle (its
  startup errors propagate as before), and stops it at shutdown (current run closed `graceful_shutdown` as before).
- `POST /api/v1/operator/simulation/resets` (operator role, run-fenced, 202) is enabled only by `SIMULATION_RESET_ENABLED=true`
  (default false ⇒ no behaviour change). It closes the CURRENT run — `active`, or `completed` once the scenario has finished —
  with `finish_reason = operator_reset` and claims a fresh run; a `failed` run still needs a restart. The reset starts only after
  the 202 response has been sent (background task), so the accepting request never races the close of its own run.
- History: the closed run's rows (bookings, events, decisions, plans, ledgers) stay in the run-scoped storage; a closed run is never
  resumed nor deleted; its still-active bookings are ended by the reset (see "Booking handling"); the new run starts with the
  scenario's fresh state. Clients holding the old run id get `STALE_RUN` (reload), as after a restart.
- Booking handling (amendment 6; PO final acceptance, PR-C1b): before the run is closed, every booking still active in it
  (confirmed / queued / charging) is ended with status `cancelled` and a `booking_cancelled` event whose detail starts with
  `simulation_reset` (records the previous status); open AI-1 negotiation proposals are `superseded` (reason `simulation_reset`);
  pending HITL approvals `expire` with `executed = false`. Energy already delivered stays recorded; nothing is reported `completed`;
  nothing is deleted. A run that already reached `completed` is read-only (final snapshot) and keeps its state as recorded at
  completion. Evidence: `tests/test_services/test_c1_simulation_reset.py::test_reset_ends_the_closed_runs_bookings_with_a_reason`.
- Restart-resume is NOT supported: a restart or a reset always starts a NEW run; the previous run is never resumed (PR-C5 deferred).
- Between the two runs the run fence answers `503 RUN_NOT_READY` (+ Retry-After) on `/api/v1/*`; a context still bound to the closed
  run is refused (`STALE_RUN`), never served the new one. A failed reset keeps refusing (no half-open run); restart required.
- Code running in the lifespan task's context keeps the first run's scope (unchanged visibility for tooling/tests).
- The loopback-only guard stays on between two runs; a shutdown requested during a reset closes the run without claiming another;
  errors while closing the run at shutdown propagate as before.

## Consequences
- No restart needed for a new run (G8.4 / G9 scenarios, demos). Restart = recovery stays a separate concern (PR-C5).
- Residents are not notified of the cancellation (no notification channel for a closed run); richer lifecycle states (no-show,
  late arrival) belong to F04 (PR-C4, DEFERRED_WITH_EVIDENCE). Evidence: `tests/test_services/test_c1_simulation_reset.py`.
