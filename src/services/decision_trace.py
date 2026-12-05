"""Versioned backend DecisionTrace for deterministic evidence and replay.

The decision opens after dispatch and closes when the next decision starts. PostgreSQL holds the full
backend payload. Optional JSONL is a debug export. Simulation uses its in-memory recorder.
"""

import json
import logging
from collections.abc import Iterable, Mapping
from math import inf
from pathlib import Path

from src.guard.dispatcher import SAFETY_REDUCTION_NOTE
from src.guard.physical.validator import guard
from src.models.control import DecisionLogEntry
from src.models.decision_trace import TRACE_SCHEMA, DecisionTraceSummary
from src.models.decisions import ReasonCode
from src.models.events import EventType, StationEvent
from src.models.physical_constraints import ConstraintViolationError
from src.models.physical_limits import EffectiveLimits
from src.models.scheduling.observations import Candidate
from src.models.simulation_core import Cabinet
from src.services.experiment import try_resolve_experiment

logger = logging.getLogger(__name__)


def _plain(mapping: Mapping | None) -> dict:
    return {str(k): v for k, v in (mapping or {}).items()}


def _command_row(entry: DecisionLogEntry) -> dict:
    cmd, verdict = entry.command, entry.verdict
    return {
        "command_id": cmd.command_id,
        "recorded_at": entry.timestamp.isoformat(),
        "type": cmd.type.value,
        "source": cmd.source.value,
        "connector_id": cmd.connector_id,
        "booking_id": cmd.booking_id,
        "power_kw": cmd.power_kw,
        "guard_passed": None if verdict is None else verdict.passed,
        "violations": []
        if verdict is None
        else [{"rule": v.rule.value, "detail": v.detail} for v in verdict.violations],
        "approval_id": entry.approval_id,
        "executed": entry.executed,
        "note": entry.note,
    }


def open_trace(
    rt,
    *,
    correlation_id: str,
    event: StationEvent,
    batch: Iterable[StationEvent],
    plan,
    entries: Iterable[DecisionLogEntry],
    emergency: Iterable[DecisionLogEntry] = (),
    command_exclusions: Iterable[dict] = (),
    failsafe: Iterable[DecisionLogEntry] = (),
    safety_outcomes: Iterable[dict] = (),
) -> dict:
    """Ghi trace của quyết định vừa ra (chưa có số đo thực thi). Quyết định trước phải được `close_open` trước đó."""
    station = rt.simulator
    scheduler = rt.scheduler
    approved = getattr(scheduler, "last_approved", None)
    diagnostics = getattr(scheduler, "last_diagnostics", {}) or {}
    entries, emergency, batch = list(entries), list(emergency), tuple(batch)
    exclusions = list(command_exclusions)
    experiment = try_resolve_experiment(rt)
    safety_events = [e for e in (*batch, event) if e.type == EventType.HARD_LIMIT_VIOLATED]
    failsafe = list(failsafe)
    executed = sum(entry.executed for entry in failsafe)
    if not safety_events:
        response = "not_triggered"
    elif not failsafe:
        response = "no_commands"
    elif executed == len(failsafe):
        response = "executed"
    elif executed:
        response = "partially_executed"
    else:
        response = "blocked"
    if approved is not None:
        pre_apply = "pass"
    elif ReasonCode.REJECTED_BEFORE_APPLY in diagnostics.get("reason_codes", ()):
        pre_apply = "rejected"
    else:
        pre_apply = "not_evaluated"
    guard_inputs = station.guard_inputs(approved) if approved is not None else None
    if guard_inputs is not None:
        _mark_unbounded_grid(guard_inputs["limits"])
    proposal = approved.proposal if approved is not None else None
    time = getattr(station, "time", None)
    time_at = getattr(station, "time_at", None)
    labels = station.decision_labels() if approved is not None and hasattr(station, "decision_labels") else None
    # PR-A1 (QA-A1-01): an RT3 deadline fallback (Fallback E) applies a plan that the live components did NOT produce.
    # Record it, and label the plan with what really ran: B0 components for a B0 incumbent / rebuilt plan; a held
    # tier-1 plan re-validated on the B0 proposal is marked so no component-specific cause is inferred from it.
    deadline_fallback = _deadline_fallback(diagnostics)
    if deadline_fallback is not None and labels is not None:
        labels = _fallback_labels(scheduler, labels, deadline_fallback["kind"])
    planned = None
    if approved is not None and labels is not None and hasattr(station, "planned_decision_facts"):
        try:
            planned_candidate = station.planned_decision_facts(approved, labels=labels)
            json.dumps(planned_candidate, allow_nan=False)
            planned = planned_candidate
        except Exception as exc:
            _log_build_failure(correlation_id, "planned", exc)
    codes = list(approved.reason_codes) if approved is not None else list(diagnostics.get("reason_codes", []))
    if any(e.note.startswith(SAFETY_REDUCTION_NOTE) for e in (*entries, *emergency)):
        codes.append(ReasonCode.LOAD_REDUCTION_PRIORITY)
    interval_block = (
        None
        if proposal is None
        else {
            "start_minute": proposal.minute,
            "end_minute": proposal.interval_end,
            "planning_interval_minutes": proposal.planning_interval_minutes,
            **(
                {"start_at": time_at(proposal.minute), "end_at": time_at(proposal.interval_end)}
                if callable(time_at)
                else {}
            ),
        }
    )
    trace = {
        **({"deadline_fallback": deadline_fallback} if deadline_fallback is not None else {}),
        "trace_schema": TRACE_SCHEMA,
        "correlation_id": correlation_id,
        "station_id": rt.config.station_id,
        "decided_at": (getattr(station, "now", None) or rt.clock()).isoformat(),
        "minute": getattr(station, "minute", None),
        "trigger": {
            "type": event.type.value,
            "event_id": event.event_id,
            "booking_id": event.booking_id,
            "batched": [{"type": e.type.value, "event_id": e.event_id} for e in batch],
        },
        "policy": {
            "id": proposal.policy_id if proposal else getattr(scheduler, "policy_id", None),
            "version": proposal.policy_version if proposal else getattr(scheduler, "policy_version", None),
        },
        "state_version": proposal.state_version if proposal else None,
        "experiment": experiment.model_dump(mode="json") if experiment is not None else None,
        "schedule_version": plan.version,
        "time_config": time.as_dict() if time is not None else None,
        "interval": interval_block,
        "reason_codes": codes,
        "budgets_kw": _plain(proposal.budgets.output_kw) if proposal else {},
        "proposed_setpoints_kw": _plain(proposal.setpoints_kw) if proposal else {},
        "approved_setpoints_kw": _plain(approved.setpoints_kw) if approved is not None else {},
        "consent": None
        if approved is None
        else {"adjustments_kw": _plain(approved.adjustments_kw), "rechecked_by_physical_guard": approved.rechecked},
        "guard_inputs": guard_inputs,
        "commands": [_command_row(e) for e in entries],
        "emergency_commands": [_command_row(e) for e in emergency],
        "held_for_pending_approval": sorted(
            {row["booking_id"] for row in exclusions if "PENDING_APPROVAL" in row["reasons"] and row["booking_id"]}
        ),
        "command_exclusions": exclusions,
        "validation": {
            "pre_apply_physical": pre_apply,
            "business_guard": {
                "status": "evaluated" if entries or emergency else "not_evaluated",
                "source": "commands, emergency_commands",
            },
            "post_apply": "not_evaluated",
            "fail_safe": {
                "status": response,
                "command_ids": [e.command.command_id for e in failsafe],
                "outcomes": list(safety_outcomes),
            },
        },
        # Final Acceptance §1.4: vi phạm cứng sau khi áp đã kích hoạt fail-safe trong lần tính lại này (loại + xe), và
        # booking đang bị giữ an toàn (ngắt công suất vì lỗi charging model / acceptance, chờ vận hành)
        "safety": {
            "hard_limit_violations": [
                {
                    "event_id": e.event_id,
                    "kinds": [str(k) for k in e.violation_kinds],
                    "booking_ids": list(e.violation_booking_ids),
                    "detail": e.detail,
                }
                for e in safety_events
            ],
            "held_booking_ids": sorted(getattr(rt, "safety_hold_booking_ids", ()) or ()),
            "by_booking": {
                vid: {"safety_hold": True} for vid in sorted(getattr(rt, "safety_hold_booking_ids", ()) or ())
            },
        },
        "planned": planned,
        "decision": None,
        "applied": None,
        "closed": False,
    }
    if diagnostics.get("terminal_setpoints_kw"):
        trace["terminal_setpoints_kw"] = dict(diagnostics["terminal_setpoints_kw"])
    trace["power"] = {
        "proposed": {"unit": "kW", "source": "kernel.proposal", "by_booking_kw": trace["proposed_setpoints_kw"]},
        "approved": {"unit": "kW", "source": "kernel.approval", "by_booking_kw": trace["approved_setpoints_kw"]},
        "dispatched": {
            "unit": "kW",
            "source": "dispatcher",
            "command_ids": [e.command.command_id for e in (*emergency, *entries) if e.executed],
        },
        "effective_setpoint": None,
        "actual_output": None,
    }
    subjects = set(proposal.observation.vehicles) if proposal else set()
    if planned is not None:
        subjects.update(planned["observed"]["vehicles"])
    subjects.update(row["booking_id"] for row in trace["commands"] + trace["emergency_commands"] + exclusions)
    subjects.update(e.booking_id for e in (*batch, event))
    subjects.update(vid for e in safety_events for vid in e.violation_booking_ids)
    trace["booking_ids"] = sorted(vid for vid in subjects if vid)
    _set_evidence_refs(trace)
    rt.open_trace = {"trace": trace, "approved": approved, "labels": labels}
    rt.store.save_trace(trace, False)
    return trace


def _mark_unbounded_grid(limits: dict) -> None:
    if limits["grid_input_kw"] == inf:
        limits["grid_input_kw"] = None
        limits["grid_input_unbounded"] = True


def _set_evidence_refs(trace: dict) -> None:
    paths = [
        "/policy",
        "/experiment",
        "/state_version",
        "/schedule_version",
        "/interval",
        "/validation",
        "/safety",
        "/planned",
        "/applied",
        "/decision",
    ]
    if isinstance(trace.get("planned"), dict):
        paths.extend(
            [
                "/planned/physical_limits",
                "/planned/coordinator",
                "/planned/optimizers",
                "/planned/dispatch",
                "/planned/binding_constraints",
            ]
        )
        for vid in (trace["planned"].get("observed") or {}).get("vehicles") or {}:
            segment = vid.replace("~", "~0").replace("/", "~1")
            paths.append(f"/planned/observed/vehicles/{segment}")
    paths.extend(f"/power/{stage}" for stage in trace["power"])
    for stage in ("proposed", "approved"):
        for vid in trace["power"][stage]["by_booking_kw"]:
            segment = vid.replace("~", "~0").replace("/", "~1")
            paths.append(f"/power/{stage}/by_booking_kw/{segment}")
    for key in ("commands", "emergency_commands", "command_exclusions"):
        paths.extend(f"/{key}/{i}" for i in range(len(trace[key])))
    actual = trace["power"]["actual_output"]
    if actual is not None:
        for vid in actual["average_by_booking_kw"]:
            segment = vid.replace("~", "~0").replace("/", "~1")
            paths.append(f"/power/actual_output/average_by_booking_kw/{segment}")
    trace["evidence_refs"] = {path: f"{trace['correlation_id']}:{trace['trace_schema']}#{path}" for path in paths}


def _record_power_samples(trace, samples, applied, time_at=None):
    if not samples:
        return
    held, measured = [], []
    minutes_by_booking: dict[str, int] = {}
    for sample in samples:
        result = sample.result
        interval = {"start_minute": result.minute, "end_minute": result.end}
        if callable(time_at):
            interval["start_at"] = time_at(result.minute)
            interval["end_at"] = time_at(result.end)
        held.append({**interval, "by_booking_kw": dict(sample.held_setpoints_kw)})
        measured.append({**interval, "by_booking_kw": dict(result.actual_kw)})
        for vid in result.actual_kw:
            minutes_by_booking[vid] = minutes_by_booking.get(vid, 0) + result.end - result.minute
    trace["power"]["effective_setpoint"] = {"unit": "kW", "source": "kernel.held_setpoints", "samples": held}
    if not minutes_by_booking:
        return
    trace["power"]["actual_output"] = {
        "unit": "kW",
        "source": "physics.applied_result.actual_kw",
        "samples": measured,
        "sample_minutes_by_booking": minutes_by_booking,
        "average_by_booking_kw": {
            vid: kwh * 60 / minutes_by_booking[vid] for vid, kwh in applied["output_kwh"].items()
        },
    }


def _applied(results, conversion: float, time_at=None) -> dict:
    deviation, deadband, stale, energy, battery = {}, {}, {}, {}, {}
    completed, violations, details = [], [], []
    completed_by_booking: dict[str, dict] = {}
    for result in results:
        minutes = result.end - result.minute
        for vid, kw in result.actual_kw.items():
            energy[vid] = energy.get(vid, 0.0) + kw * minutes / 60
        for vid, kwh in result.stored_kwh.items():
            battery[vid] = battery.get(vid, 0.0) + kwh
        for target, source in ((deviation, result.budget_deviation_kw), (deadband, result.command_deadband_kw)):
            for zone, kw in source.items():
                target[zone] = max(target.get(zone, 0.0), kw)
        for vid, kw in result.stale_setpoint_kw.items():
            stale[vid] = max(stale.get(vid, 0.0), kw)
        for vid in result.completed:
            completed.append(vid)
            completed_by_booking.setdefault(
                vid,
                {
                    "minute": result.end,
                    "completed_at": time_at(result.end) if callable(time_at) else None,
                },
            )
        violations += list(result.violations)
        details += [
            {"minute": result.minute, "kind": v.kind, "vehicle_ids": list(v.vehicle_ids), "message": v.message}
            for v in getattr(result, "hard_violations", ())
        ]
    return {
        "from_minute": results[0].minute if results else None,
        "to_minute": results[-1].end if results else None,
        "minutes": sum(r.end - r.minute for r in results),
        "output_kwh": energy,
        "battery_stored_kwh": battery,
        "grid_input_kwh": {vid: kwh / conversion for vid, kwh in energy.items()},
        "completed": completed,
        "completed_by_booking": completed_by_booking,
        "hard_violations": violations,
        # Final Acceptance §1.4: loại (aggregate_power / charging_model / acceptance) + xe của từng vi phạm cứng
        "hard_violation_details": details,
        "budget_deviation_kw": deviation,
        "budget_deviation_minutes": sum(1 for r in results if r.budget_deviation_kw),
        "command_deadband_kw": deadband,
        "command_deadband_minutes": sum(1 for r in results if r.command_deadband_kw),
        "stale_setpoint_kw": stale,
    }


def close_open(rt) -> dict | None:
    """Close with recorded samples and explicit coverage, including evicted violations."""
    station = rt.simulator
    drain = getattr(station, "drain_decision_evidence", None)
    samples, dropped_minutes, dropped_violations = drain() if drain is not None else ([], 0, 0)
    results = [sample.result for sample in samples]
    holder, rt.open_trace = rt.open_trace, None
    if holder is None:
        return None
    trace, approved = holder["trace"], holder["approved"]
    conversion = approved.proposal.effective_limits.conversion if approved else rt.config.power_conversion_efficiency
    time_at = getattr(station, "time_at", None)
    applied = _applied(results, conversion, time_at=time_at)
    applied["closed_at"] = (getattr(station, "now", None) or rt.clock()).isoformat()
    if callable(time_at):
        applied["from_at"] = time_at(applied["from_minute"]) if applied["from_minute"] is not None else None
        applied["to_at"] = time_at(applied["to_minute"]) if applied["to_minute"] is not None else None
    trace["applied"] = applied
    start, end = trace["minute"], getattr(station, "minute", None)
    expected = end - start if start is not None and end is not None else None
    retained = applied["minutes"]
    contiguous = all(a.end == b.minute for a, b in zip(results, results[1:]))
    aligned = not results or expected is None or (results[0].minute == start and results[-1].end == end)
    incomplete = (
        bool(dropped_minutes) or not contiguous or not aligned or (expected is not None and expected != retained)
    )
    applied["coverage"] = {
        "status": "incomplete" if incomplete else "complete" if retained else "no_samples",
        "expected_from_minute": start,
        "expected_to_minute": end,
        **(
            {
                "expected_from_at": time_at(start) if start is not None else None,
                "expected_to_at": time_at(end) if end is not None else None,
            }
            if callable(time_at)
            else {}
        ),
        "expected_minutes": expected,
        "retained_minutes": retained,
        "dropped_minutes": dropped_minutes,
        "dropped_hard_violations": dropped_violations,
    }
    _record_power_samples(trace, samples, applied, time_at=time_at)
    violation = bool(applied["hard_violations"] or dropped_violations)
    if violation:
        status = "violation"
    elif incomplete:
        status = "incomplete"
    else:
        status = "pass" if trace["power"]["actual_output"] else "no_samples"
    trace["validation"]["post_apply"] = status
    additional_subjects = set(applied["output_kwh"]) | set(applied["completed"])
    additional_subjects.update(vid for detail in applied["hard_violation_details"] for vid in detail["vehicle_ids"])
    trace["booking_ids"] = sorted(set(trace["booking_ids"]) | additional_subjects)
    if approved is not None:
        try:
            facts = station.decision_facts(approved, results, labels=holder["labels"], post_apply=status)
            _mark_unbounded_grid(facts["physical_limits"])
            json.dumps(facts, allow_nan=False)
            trace["decision"] = facts
        except Exception as exc:
            _log_build_failure(trace["correlation_id"], "decision_facts", exc)
            trace["validation"]["decision_facts"] = "unavailable"
    codes = trace["reason_codes"]
    for flag, code in (
        (violation, ReasonCode.VIOLATION_AFTER_APPLY),
        (applied["budget_deviation_kw"], ReasonCode.BUDGET_DEVIATION),
        (applied["command_deadband_kw"], ReasonCode.COMMAND_DEADBAND),
        (applied["completed"], ReasonCode.CHARGE_COMPLETED),
    ):
        if flag and code not in codes:
            codes.append(code)
    trace["closed"] = True
    _set_evidence_refs(trace)
    rt.store.save_trace(trace, True)
    return trace


def _log_build_failure(correlation_id: str | None, stage: str, exc: Exception) -> None:
    logger.error(
        "decision_trace_build_failed correlation_id=%s stage=%s error_type=%s",
        correlation_id,
        stage,
        type(exc).__name__,
    )


def open_trace_safely(rt, **kwargs) -> None:
    try:
        open_trace(rt, **kwargs)
    except Exception as exc:
        rt.open_trace = None
        _log_build_failure(kwargs["correlation_id"], "open", exc)


def close_open_safely(rt) -> None:
    holder = rt.open_trace
    try:
        close_open(rt)
    except Exception as exc:
        rt.open_trace = None
        _log_build_failure(holder["trace"]["correlation_id"] if holder else None, "close", exc)
        drain = getattr(rt.simulator, "drain_decision_evidence", None)
        if drain is not None:
            try:
                drain()
            except Exception as drain_exc:
                _log_build_failure(None, "discard", drain_exc)


def summary(trace: dict) -> DecisionTraceSummary:
    commands = trace["commands"] + trace["emergency_commands"]
    applied = trace.get("applied") or {}
    interval = trace.get("interval") or {}
    return DecisionTraceSummary(
        correlation_id=trace["correlation_id"],
        decided_at=trace["decided_at"],
        trigger=trace["trigger"]["type"],
        policy_id=str(trace["policy"]["id"]),
        policy_version=str(trace["policy"]["version"]),
        state_version=trace["state_version"],
        schedule_version=trace["schedule_version"],
        interval_minutes=interval.get("end_minute", 0) - interval.get("start_minute", 0) if interval else 0,
        applied_minutes=applied.get("minutes", 0),
        reason_codes=list(trace["reason_codes"]),
        commands_total=len(commands),
        commands_executed=sum(1 for c in commands if c["executed"]),
        commands_blocked=sum(1 for c in commands if c["guard_passed"] is False),
        commands_pending_approval=sum(1 for c in commands if c["approval_id"] and not c["executed"]),
        load_reduction_priority=sum(1 for c in commands if c["note"].startswith(SAFETY_REDUCTION_NOTE)),
        budget_deviation_kw_max=max((applied.get("budget_deviation_kw") or {}).values(), default=0.0),
        command_deadband_kw_max=max((applied.get("command_deadband_kw") or {}).values(), default=0.0),
        hard_violations=(
            len(applied.get("hard_violations") or [])
            + (applied.get("coverage") or {}).get("dropped_hard_violations", 0)
        ),
        closed=trace["closed"],
        artifact=trace.get("artifact"),
    )


def persist(trace: dict, closed: bool) -> None:
    """Write evidence and its summary. Storage failure is observable and cannot stop the control loop."""
    from src.config import get_settings
    from src.services import repository

    try:
        if trace["closed"] is not closed:
            raise ValueError("DecisionTrace persistence stage mismatch")
        payload = json.loads(json.dumps(trace, ensure_ascii=False, allow_nan=False))
        directory = get_settings().decision_trace_dir
        if closed and directory:
            _export_debug(payload, Path(directory))
        repository.save_decision_trace(summary(payload), payload)
        if "artifact" in payload:
            trace["artifact"] = payload["artifact"]
    except Exception as exc:
        logger.error(
            "decision_trace_write_failed correlation_id=%s error_type=%s",
            trace.get("correlation_id"),
            type(exc).__name__,
        )


def _export_debug(payload: dict, directory: Path) -> None:
    try:
        name = f"decision-trace-{payload['decided_at'][:10]}.jsonl"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / name).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({**payload, "artifact": name}, ensure_ascii=False, allow_nan=False) + "\n")
        payload["artifact"] = name
    except OSError:
        logger.warning("decision_trace_export_failed correlation_id=%s", payload["correlation_id"], exc_info=True)


# ---- replay / debug từ trace (không cần trạm, không cần DB) -------------------------------


def replay_physical_guard(trace: dict, setpoints: Mapping[str, float] | None = None) -> str | None:
    """Chạy lại Physical Guard gốc trên ĐÚNG đầu vào ghi trong trace. None = qua; chuỗi = lý do bị từ chối.

    `setpoints` mặc định = setpoint đã duyệt của trace (truyền khác để hỏi WHAT-IF / tái hiện vi phạm).
    """
    inputs = trace["guard_inputs"]
    if inputs is None:
        return "no approved decision (REJECTED_BEFORE_APPLY)"
    candidates = {
        vid: Candidate(
            Cabinet(row["cabinet"], row["zone"], row["ports"], row["port_kw"], row["cabinet_kw"]), row["allowed_kw"]
        )
        for vid, row in inputs["candidates"].items()
    }
    raw = inputs["limits"]
    limits = EffectiveLimits(
        minute=raw["minute"],
        conversion=raw["conversion"],
        grid_input_kw=inf if raw["grid_input_kw"] is None else raw["grid_input_kw"],
        zone_output_kw=raw["zone_output_kw"],
        cabinet_output_kw=raw["cabinet_output_kw"],
        independent_grid_input_kw=raw["independent_grid_input_kw"],
    )
    plan = trace["approved_setpoints_kw"] if setpoints is None else setpoints
    try:
        guard(None, candidates, plan, inputs["budgets_kw"], limits=limits)
    except ConstraintViolationError as exc:
        return str(exc)
    return None


def replay_commands(trace: dict) -> list[str]:
    """Kiểm lại từ trace: mọi lệnh SET_POWER của optimizer đã thực thi ≤ setpoint đã qua Physical Guard của xe đó."""
    approved = trace["approved_setpoints_kw"]
    problems = []
    for row in trace["commands"]:
        if row["executed"] and row["type"] == "set_power" and row["booking_id"] in approved:
            if row["power_kw"] > approved[row["booking_id"]] + 1e-9:
                problems.append(f"{row['command_id']}: {row['power_kw']} > approved {approved[row['booking_id']]}")
    return problems


def _deadline_fallback(diagnostics: Mapping) -> dict | None:
    deadline = diagnostics.get("deadline")
    if not isinstance(deadline, Mapping) or not deadline.get("fallback"):
        return None
    return {
        "kind": deadline.get("fallback_kind"),
        "stage": deadline.get("fallback_stage"),
        "decision_class": deadline.get("decision_class"),
        "late": bool(deadline.get("fallback_late")),
        "service": deadline.get("service"),
        "deadline_ms": deadline.get("deadline_ms"),
        "elapsed_ms": deadline.get("elapsed_ms"),
    }


def _fallback_labels(scheduler, labels: dict, kind: str | None) -> dict:
    """Labels of the components that really produced a Fallback E plan (see services/hybrid_planner._fallback_e)."""
    b0 = scheduler.fallback_labels() if hasattr(scheduler, "fallback_labels") else None
    if kind in ("b0_incumbent", "b0_rebuilt") and b0 is not None:
        return b0
    mark = f"fallback_e_{kind or 'unknown'}"
    # QA-A1-11: a held plan re-validated on the B0 proposal takes its port assignments from B0 dispatch.
    dispatch = (b0 or {}).get("dispatch") if kind == "held_optimized" and b0 is not None else None
    return {
        "dispatch": dispatch
        if dispatch is not None
        else {zone: f"{mark}:{name}" for zone, name in (labels.get("dispatch") or {}).items()},
        "optimizers": {zone: f"{mark}:{name}" for zone, name in (labels.get("optimizers") or {}).items()},
        "coordinator": f"{mark}:{labels.get('coordinator')}",
    }
