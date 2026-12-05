# PROVENANCE: ported verbatim from src/optimizer/dispatch/bbf.py @ f6c109d (sha256 b1f877f0b032f09bdbe863915d8002f7ad40f3a3b5a2bdd07e470332ebcc184e); PR-O2, see tests/test_optimizer/test_o2_port_provenance.py
"""LAB2-BBF AC dispatch — bound-based exact-tail over ALL waiting vehicles (controlled integration, ADR-023).

Value of head c on the port being filled:  v(c) = [c on time] + OPT_idle(W \\ {c}, F ∪ {d_c}).
Theorem (research PROOF_BBF.md):  v(c) <= U := OPT_idle(W, F ∪ {now}) for every c, and max_c v(c) = U. Candidates are
evaluated in the exact-tail tie order (departure asc, arrival asc, id desc) and the search stops at the first one with
v = U — every later candidate is eliminated by proof, so the chosen head equals the exhaustive exact-tail argmax.
Anytime: if the time budget runs out, the best evaluated head is kept for the interrupted port and the remaining empty
ports are filled in FEDF order (frozen early-stop rule "current").

Ported from the frozen research candidate (research commit d57829e):
  ALGORITHM_CANDIDATES/cycle2.py  LabBB(full=True)         SHA-256 f548e17b…  (version lab2-0.2)
  ALGORITHM_CANDIDATES/components.py  LabACDispatch helpers  SHA-256 c37eb7c7…  (_latest_start, _budget_s, __call__)
Integration adaptations (each listed and justified in docs/optimizer/bbf-integration/INTEGRATION_DIFF_MANIFEST.md):
  A1  only the frozen configuration path: exact-tail, full search, kpi_tol_kwh 0, stop rule "current", tie order.
      Research hooks NOT ported: stop_rule "fedf" / "incumbent", order "xtst2", max_evals, shortlist (full=False),
      modes "fedf" / "jit", tie_energy.
  A2  time cap x decision_deadline.compute_scale() (live scale 1.0 ⇒ identical; admission what-ifs use the larger
      computation budget, same pattern as dispatch/lookahead_rt.py, remediation D-15).
  A3  last_stats reports stopped_early / evaluations / error_fallback (read by SimulatorScheduler._count_time_dependent:
      a what-if whose answer depended on the wall-clock stop is labelled INDETERMINATE, D-15). Decisions unchanged.
  A4  module-level research instrumentation (STATS) removed: no shared mutable module state (D-QA-02, R6).
"""

from dataclasses import dataclass, field
from time import perf_counter

from src.models.scheduling import deadline as decision_deadline
from src.models.scheduling.dispatch import DispatchObservation

from .interval_tail import TimeModel, opt_idle

VERSION = "lab2-0.2"
PLUGGED = ("CHARGING", "FINISHED")


@dataclass
class BBFDispatch:
    """AC port selection of LAB2-BBF. Frozen parameters: time_cap_s 0.2, deadline_share 0.25, kpi_tol_kwh 0."""

    time_cap_s: float = 0.2
    deadline_share: float = 0.25
    kpi_tol_kwh: float = 0.0
    version: str = VERSION
    last_stats: dict = field(default_factory=dict)

    def __post_init__(self):
        self._tm = TimeModel(self.kpi_tol_kwh)

    def bind_charging_model(self, model) -> None:  # AC: linear taper premise, no DC model
        return None

    # -- helpers (components.py LabACDispatch, unchanged) ------------------------------------------------------------
    def _latest_start(self, obs, vid, share):
        row = obs.vehicles[vid]
        v = row.vehicle
        left = v.departure - obs.minute
        T = self._tm.minutes(row.soc, v.battery_kwh, v.target, v.max_kw, share, obs.efficiency, left + 1)  # noqa: N806
        return -1e18 if T is None else v.departure - T

    def _budget_s(self):
        cap = self.time_cap_s * decision_deadline.compute_scale()  # A2
        left = decision_deadline.remaining_s() * self.deadline_share
        return min(cap, left) if left == left else cap

    def __call__(self, obs: DispatchObservation) -> dict[str, str]:
        self.last_stats = {}
        if not obs.empty_ports or not obs.waiting:
            return {}
        try:
            return self._dispatch(obs)
        except (ArithmeticError, ValueError, TypeError):
            ordered = sorted(
                obs.waiting,
                key=lambda vid: (obs.vehicles[vid].vehicle.departure, obs.vehicles[vid].vehicle.arrival, vid),
            )
            self.last_stats = {"mode": "bbf", "error_fallback": 1}  # A3
            return dict(zip(obs.empty_ports, ordered))

    # -- search (cycle2.py LabBB._dispatch, frozen configuration path) -------------------------------------------------
    def _dispatch(self, obs: DispatchObservation) -> dict[str, str]:
        t0 = perf_counter()
        now = obs.minute
        zone_ports = set(obs.port_output_kw)
        empty = list(obs.empty_ports)
        share = max(obs.port_output_kw.get(p, 0.0) for p in empty)
        busy = [
            r.vehicle.departure
            for r in obs.vehicles.values()
            if r.state in PLUGGED and r.connector in zone_ports and r.vehicle.zone == obs.zone
        ]
        waiting = list(obs.waiting)
        L = {v: self._latest_start(obs, v, share) for v in waiting}  # noqa: N806
        dep = {v: obs.vehicles[v].vehicle.departure for v in waiting}
        arr = {v: obs.vehicles[v].vehicle.arrival for v in waiting}
        budget = self._budget_s()

        def fedf_key(v):
            return (0 if now <= L[v] else 1, dep[v], arr[v], v)

        pool = sorted(waiting, key=fedf_key)
        plan, stopped, evals, proved = {}, False, 0, 0
        for k, port in enumerate(empty):
            if not pool:
                break
            cand = list(pool)  # full search: every waiting vehicle of the zone
            others = [now] * (len(empty) - k - 1)
            U = opt_idle([(now, L[v], dep[v]) for v in pool], busy + [now] + others)  # noqa: N806
            # exact-tail key = (value, -dep, -arr, id) maximised ⇒ tie order: dep asc, arr asc, id desc
            order = sorted(sorted(cand, reverse=True), key=lambda v: (dep[v], arr[v]))
            best, best_key = None, None
            for c in order:
                if perf_counter() - t0 > budget and best is not None:
                    stopped = True
                    break
                rest = [(now, L[v], dep[v]) for v in pool if v != c]
                value = (1 if now <= L[c] else 0) + opt_idle(rest, busy + [dep[c]] + others)
                evals += 1
                key = (value, -dep[c], -arr[c], c)
                if best_key is None or key > best_key:
                    best, best_key = c, key
                if value == U:  # proved optimal for this candidate set; later ones cannot beat it
                    break
            proved += int(best_key[0] == U)
            plan[port] = best
            pool.remove(best)
            busy.append(dep[best])
            if stopped:  # frozen stop rule "current": keep the best evaluated head, the rest by FEDF
                for port2, v in zip(empty[k + 1 :], pool):
                    plan[port2] = v
                break
        self.last_stats = {  # A3 (observability only)
            "mode": "bbf",
            "candidates_evaluated": evals,
            "ports_proved_optimal": proved,
            "stopped_early": int(stopped),
            "dispatch_ms": (perf_counter() - t0) * 1000,
        }
        return plan
