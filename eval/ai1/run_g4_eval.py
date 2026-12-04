"""AI-1 Gate D (G4): Paired Ablation (B0 / B1 / B1+ / B2), Blind NL Holdout, Latency & Integrated Demos.

Reproducible evaluation harness following:
- docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md (Phase D / C09)
- docs/ai1/AI1_G3_V2_ACCEPTANCE_REVIEW.md (§6 GO G4)

Strict invariants:
- Never modifies G0–G3 runtime, Optimizer, Global Guard, Unified Core, AI-4, or config/negotiation.yaml.
- Keeps `auto_trigger_enabled: false` and uses only authorized explicit evaluation/approval paths.
- Uses identical seed, physical arrivals, connectors, capacity events, horizon, optimizer policy, and
  simulated resident acceptance policy across paired treatment arms (NB0 / NB1 / NB1+ / NB2).
- Never conflates negotiation ablation arm `B0` (no negotiation) with simulator optimizer policy `SIM_B0`.
- Reports pre-frozen blind NL holdout honestly (offline deterministic parser vs live LLM separately;
  never substitutes mock as live LLM accuracy).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Literal
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


from src.config import get_settings  # noqa: E402
from src.db import session as db_session  # noqa: E402
from src.models.api import BookingChangeRequest  # noqa: E402
from src.models.charging import Booking, BookingStatus, ChargeMode, ChargeRequest, ConsentScope, StrategyName  # noqa: E402
from src.models.control import ApprovalStatus, Role  # noqa: E402
from src.models.copilot import ActorContext, WhyQuery, WhySubjectScope  # noqa: E402
from src.models.events import EventType, StationEvent  # noqa: E402
from src.models.identity import UserRecord  # noqa: E402
from src.models.negotiation import (  # noqa: E402
    CandidateRejection,
    CandidateSearchOutcome,
    Commitment,
    ConcessionKind,
    ConcessionOption,
    ConflictEvidence,
    CounterOfferIntent,
    CounterOfferStatus,
    DeadlineOutcome,
    DetectedConflict,
    NegotiationApprovalRequest,
    NegotiationConfig,
    NegotiationCounterOfferRequest,
    NegotiationRejectRequest,
    OptionSource,
    PairedProvenance,
    ProposalRecord,
    ProposalStatus,
    ResidentCounterOffer,
    ResidentOption,
    ScanOutcome,
    SlaEvidence,
    SlaStatus,
    StationDelta,
)
from src.models.simulation import Incident, IncidentType  # noqa: E402
from src.models.station import StationConfig  # noqa: E402
from src.models.what_if import ReviseVehicle  # noqa: E402
from src.services import catalog, charging_service, control_loop, decision_trace, repository, runtime  # noqa: E402
from src.services.catalog import get_vehicle, load_negotiation_config  # noqa: E402
from src.services.copilot.negotiation import (  # noqa: E402
    _required_minutes,
    run_negotiation_baseline,
)
from src.services.copilot.negotiation_lifecycle import (  # noqa: E402
    NegotiationCoordinator,
    approve_proposal,
    get_resident_proposal,
    reject_proposal,
)
from src.services.copilot.negotiation_nl import (  # noqa: E402
    _apply_preference_invalidation,
    deterministic_parse_counter_offer,
    is_prompt_injection_or_override,
    submit_counter_offer,
)
from src.services.copilot.sla_tracker import summarize_dual_sla  # noqa: E402
from src.services.copilot.snapshot import canonical_sha256, capture_atomic_snapshot  # noqa: E402
from src.services.copilot.why import explain_why  # noqa: E402
from src.services.energy import estimate_energy  # noqa: E402
from src.services.errors import DomainError  # noqa: E402
from src.services.experiment import canonical_sha256 as experiment_sha256  # noqa: E402
from src.services.runtime import DispatchSinks, RuntimeStore, StationRuntime, make_scheduler, make_station, visit_of  # noqa: E402

VN = ZoneInfo("Asia/Ho_Chi_Minh")
BLIND_HOLDOUT_PATH = ROOT / "eval" / "datasets" / "negotiation_nl_blind_holdout.jsonl"
REGRESSION_DATASET_PATH = ROOT / "eval" / "datasets" / "negotiation_nl_holdout.jsonl"
HISTORICAL_4PORT_FIXTURE = ROOT / "tests" / "fixtures" / "stations" / "hybrid_4port.yaml"
FROZEN_BLIND_HOLDOUT_SHA256 = "ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47"

ArmName = Literal["B0", "B1", "B1+", "B2"]
PRIVATE_LEAK_TOKENS: tuple[str, ...] = (
    "provenance",
    "diagnostics",
    "manifest_sha256",
    "snapshot_digest",
    "experiment_fingerprint",
    "station_delta",
)


@dataclass(frozen=True)
class VehicleSpec:
    booking_id: str
    resident_id: str
    zone: Literal["AC", "DC"]
    hours: float
    target_soc: float
    soc_now: float = 20.0
    vehicle_model: str = "VF8_NEW_2026"
    arrival_offset_min: int = 0


@dataclass(frozen=True)
class SimulatedResidentPolicy:
    """Deterministic simulated user acceptance utility policy (disclosed as simulated, identical across B1/B1+/B2)."""

    allow_deadline_extension: bool
    max_deadline_extension_min: int
    allow_soc_reduction: bool
    min_acceptable_soc_pct: float
    reject_all: bool = False
    # Custom counter-offer request when no initial B1 fixed-grid option fits the resident utility policy.
    counter_target_soc_pct: float | None = None
    counter_extension_min: int | None = None
    counter_nl_template: str | None = None


@dataclass(frozen=True)
class ScenarioSpec:
    scenario_id: str
    description: str
    seed: int
    optimizer_policy: StrategyName
    oracle_has_conflict: bool
    subject_booking_id: str
    vehicles: tuple[VehicleSpec, ...]
    resident_policy: SimulatedResidentPolicy
    incident: Incident | None = None
    drift_incident: Incident | None = None
    start_iso: str = "2026-11-23T12:00:00+07:00"


SCENARIOS: tuple[ScenarioSpec, ...] = (
    # --- Conflict scenarios (9) ---
    ScenarioSpec(
        scenario_id="S01_ac_tight_grid_ok",
        description="AC tight deadline (200m, 20->80%) resolvable inside B1 fixed grid (+15m/+30m) with DC peer",
        seed=101,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s01",
        vehicles=(
            VehicleSpec("sub-s01", "res-sub-s01", "AC", 200 / 60, 80.0, 20.0),
            VehicleSpec("peer-s01", "res-peer-s01", "DC", 2.0, 25.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
    ),
    ScenarioSpec(
        scenario_id="S02_ac_fixed_dl_deep_soc",
        description="AC conflict (160m, 20->80%) where resident fixes deadline and accepts 65% (-15pp, outside B1 fixed grid)",
        seed=102,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s02",
        vehicles=(
            VehicleSpec("sub-s02", "res-sub-s02", "AC", 160 / 60, 80.0, 20.0),
            VehicleSpec("peer-s02", "res-peer-s02", "DC", 2.0, 25.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=False,
            max_deadline_extension_min=0,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=65.0,
            counter_target_soc_pct=65.0,
            counter_extension_min=0,
            counter_nl_template="{dl_hhmm} không đổi, giảm còn 65% được",
        ),
    ),
    ScenarioSpec(
        scenario_id="S03_ac_fixed_soc_45m_counter",
        description="AC conflict (160m, 20->80%) where resident fixes 80% SOC and allows up to +45m (B1 +30m misses, +60m exceeds cap)",
        seed=103,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s03",
        vehicles=(
            VehicleSpec("sub-s03", "res-sub-s03", "AC", 160 / 60, 80.0, 20.0),
            VehicleSpec("peer-s03", "res-peer-s03", "DC", 2.0, 25.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=45,
            allow_soc_reduction=False,
            min_acceptable_soc_pct=80.0,
            counter_target_soc_pct=None,
            counter_extension_min=45,
            counter_nl_template="Giữ nguyên 80%, lùi thêm 45 phút được",
        ),
    ),
    ScenarioSpec(
        scenario_id="S04_power_drop_ac_dc",
        description="Grid power drop (106->45 kW) creating AC conflict with DC peer; resolvable via verified concession",
        seed=104,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s04",
        vehicles=(
            VehicleSpec("sub-s04", "res-sub-s04", "AC", 200 / 60, 80.0, 25.0),
            VehicleSpec("peer-s04", "res-peer-s04", "DC", 1.5, 40.0, 25.0),
        ),
        incident=Incident(type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=45.0),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
    ),
    ScenarioSpec(
        scenario_id="S05_dc_fault_counter_soc",
        description="DC connector fault (DC-01-2) under SIM_B0; subject fixes deadline and accepts 62% SOC (outside B1 grid)",
        seed=105,
        optimizer_policy=StrategyName.SIM_B0,
        oracle_has_conflict=True,
        subject_booking_id="sub-s05",
        vehicles=(
            VehicleSpec("peer-s05", "res-peer-s05", "DC", 0.5, 42.0, 20.0),
            VehicleSpec("sub-s05", "res-sub-s05", "DC", 1.0, 85.0, 20.0),
        ),
        incident=Incident(type=IncidentType.CONNECTOR_FAULT, connector_id="DC-01-2"),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=False,
            max_deadline_extension_min=0,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=62.0,
            counter_target_soc_pct=62.0,
            counter_extension_min=0,
            counter_nl_template="{dl_hhmm} không đổi, giảm còn 62% được",
        ),
    ),
    ScenarioSpec(
        scenario_id="S06_m3b_cost_aware_mixed",
        description="Cost-aware SIM_M3b policy with mixed 3-EV AC+DC cohort; custom +45m / 74% combined counter-offer (outside B1 grid)",
        seed=106,
        optimizer_policy=StrategyName.SIM_M3B,
        oracle_has_conflict=True,
        subject_booking_id="sub-s06",
        vehicles=(
            VehicleSpec("sub-s06", "res-sub-s06", "AC", 150 / 60, 80.0, 20.0),
            VehicleSpec("peer-s06-ac", "res-peer-s06-ac", "AC", 4.0, 60.0, 35.0),
            VehicleSpec("peer-s06-dc", "res-peer-s06-dc", "DC", 2.0, 45.0, 30.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=45,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=74.0,
            counter_target_soc_pct=74.0,
            counter_extension_min=45,
            counter_nl_template="Dời thêm 45 phút và hạ xuống 74% cũng được",
        ),
    ),
    ScenarioSpec(
        scenario_id="S07_infeasible_resident_floor",
        description="AC conflict (160m, 20->80%) where resident fixes deadline and insists on impossible 79% SOC",
        seed=107,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s07",
        vehicles=(
            VehicleSpec("sub-s07", "res-sub-s07", "AC", 160 / 60, 80.0, 20.0),
            VehicleSpec("peer-s07", "res-peer-s07", "DC", 2.0, 25.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=False,
            max_deadline_extension_min=0,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=79.0,
            counter_target_soc_pct=79.0,
            counter_extension_min=0,
            counter_nl_template="{dl_hhmm} không đổi, tối thiểu 79%",
        ),
    ),
    ScenarioSpec(
        scenario_id="S08_resident_rejects_all",
        description="AC conflict (200m, 20->80%) where resident refuses all concessions and keeps original schedule",
        seed=108,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s08",
        vehicles=(
            VehicleSpec("sub-s08", "res-sub-s08", "AC", 200 / 60, 80.0, 20.0),
            VehicleSpec("peer-s08", "res-peer-s08", "DC", 2.0, 25.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=False,
            max_deadline_extension_min=0,
            allow_soc_reduction=False,
            min_acceptable_soc_pct=80.0,
            reject_all=True,
            counter_nl_template="Tôi từ chối tất cả đề xuất, giữ nguyên lịch cũ",
        ),
    ),
    ScenarioSpec(
        scenario_id="S09_state_drift_before_approve",
        description="AC conflict (200m, 20->80%) with identical exogenous grid drop (106->12 kW) before approval across all arms -> T2 reverify fails closed",
        seed=109,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=True,
        subject_booking_id="sub-s09",
        vehicles=(
            VehicleSpec("sub-s09", "res-sub-s09", "AC", 200 / 60, 80.0, 20.0),
            VehicleSpec("peer-s09", "res-peer-s09", "DC", 2.0, 45.0, 20.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
        drift_incident=Incident(type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=12.0),
    ),
    # --- Normal feasible control scenarios (3) ---
    ScenarioSpec(
        scenario_id="S10_normal_ac_feasible",
        description="Normal AC control under SIM_M3a (240m, 30->60%) with ample slack -> 0 false-positive conflicts",
        seed=201,
        optimizer_policy=StrategyName.SIM_M3A,
        oracle_has_conflict=False,
        subject_booking_id="sub-s10",
        vehicles=(
            VehicleSpec("sub-s10", "res-sub-s10", "AC", 4.0, 60.0, 30.0),
            VehicleSpec("peer-s10", "res-peer-s10", "DC", 2.0, 40.0, 25.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
    ),
    ScenarioSpec(
        scenario_id="S11_normal_dc_feasible",
        description="Normal DC control under SIM_B0 (120m, 30->75%) with ample slack -> 0 false-positive conflicts",
        seed=202,
        optimizer_policy=StrategyName.SIM_B0,
        oracle_has_conflict=False,
        subject_booking_id="sub-s11",
        vehicles=(
            VehicleSpec("sub-s11", "res-sub-s11", "DC", 2.0, 75.0, 30.0),
            VehicleSpec("peer-s11", "res-peer-s11", "AC", 4.0, 70.0, 35.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
    ),
    ScenarioSpec(
        scenario_id="S12_normal_m3b_mixed_feasible",
        description="Normal mixed AC+DC control under SIM_M3b -> 0 false-positive conflicts",
        seed=203,
        optimizer_policy=StrategyName.SIM_M3B,
        oracle_has_conflict=False,
        subject_booking_id="sub-s12",
        vehicles=(
            VehicleSpec("sub-s12", "res-sub-s12", "AC", 4.0, 75.0, 35.0),
            VehicleSpec("peer-s12", "res-peer-s12", "DC", 2.0, 60.0, 30.0),
        ),
        resident_policy=SimulatedResidentPolicy(
            allow_deadline_extension=True,
            max_deadline_extension_min=30,
            allow_soc_reduction=True,
            min_acceptable_soc_pct=70.0,
        ),
    ),
)


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    idx = (len(ordered) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 2)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def _temp_db_context(db_path: Path):
    """Fresh PostgreSQL schema; keep caller's original environment/engine untouched."""
    from scripts.pg_test_schema import isolated_schema, research_run_scope

    overrides = {
        "APP_ENV": "test",
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": "",
        "SEED_USERS_JSON": "",
        "INTERACTIVE_SCENARIO": "",
        "G7_ISOLATED_CHECKPOINT": "false",
    }
    prev_env = {k: os.environ.get(k) for k in (*overrides, "DATABASE_URL", "G7_TEST_SCHEMA")}
    prev_engine = db_session._engine
    prev_factory = db_session._factory
    prev_scope = db_session._scope
    prev_url = db_session._url
    with isolated_schema(migrate=True) as url, research_run_scope(url) as scope:
        os.environ.update(overrides)
        os.environ["DATABASE_URL"] = url
        os.environ["G7_TEST_SCHEMA"] = db_session.postgresql_url(url).query["options"].split("=")[1]
        get_settings.cache_clear()
        db_session._engine = None
        db_session._factory = None
        db_session._scope = None
        db_session._url = None
        try:
            db_session.configure(url, scope)
            yield db_path
        finally:
            db_session.dispose()
            db_session._engine = prev_engine
            db_session._factory = prev_factory
            db_session._scope = prev_scope
            db_session._url = prev_url
            for key, val in prev_env.items():
                if val is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = val
            get_settings.cache_clear()


def _load_historical_4port_station_config() -> StationConfig:
    return StationConfig.model_validate(yaml.safe_load(HISTORICAL_4PORT_FIXTURE.read_text(encoding="utf-8")))


def _build_db_runtime(
    strategy: StrategyName,
    *,
    start: datetime,
    persist_traces: bool = False,
) -> StationRuntime:
    config = _load_historical_4port_station_config()
    tariff = catalog.load_tariff()
    station = make_station(config, start.astimezone(VN))
    scheduler = make_scheduler(strategy, lambda: station)
    rt_ref: list[StationRuntime] = []

    async def notify(message, resident_id):
        return None

    def save_trace(trace, closed):
        if persist_traces:
            decision_trace.persist(trace, closed)
        elif closed:
            rt_ref[0].recorder.decision_traces.append(trace)

    store = RuntimeStore(
        active_bookings=lambda: repository.list_bookings(statuses=runtime.ACTIVE),
        get_booking=repository.get_booking,
        save_booking=lambda b: repository.save_booking(b),
        save_plan=repository.save_plan,
        record_event=repository.append_event,
        record_load=repository.append_load_point,
        pending_approvals=lambda: repository.list_approvals(status=ApprovalStatus.PENDING),
        add_notification=repository.add_notification,
        save_trace=save_trace,
    )
    rt = StationRuntime(
        config=config,
        tariff=tariff,
        simulator=station,
        scheduler=scheduler,
        clock=lambda: station.now,
        sinks=DispatchSinks(
            log_decision=lambda entry: repository.append_decision(entry),
            save_approval=repository.save_approval,
            notify=notify,
        ),
        store=store,
        live=False,
    )
    rt_ref.append(rt)
    return rt


def _seed_booking(rt: StationRuntime, spec: VehicleSpec) -> Booking:
    now = rt.clock()
    repository.upsert_user(
        UserRecord(
            user_id=spec.resident_id,
            email=f"{spec.resident_id}@g4-eval.invalid",
            password_hash=None,
            role=Role.RESIDENT,
            display_name=spec.resident_id,
            created_at=now,
        )
    )
    arrival = now + timedelta(minutes=spec.arrival_offset_min) if spec.arrival_offset_min > 0 else None
    ref_start = arrival or now
    deadline = ref_start + timedelta(hours=spec.hours)
    req = ChargeRequest(
        vehicle_model=spec.vehicle_model,
        soc_now=spec.soc_now,
        soc_target=spec.target_soc,
        arrival_time=arrival,
        deadline=deadline,
        mode=ChargeMode.RESERVATION if arrival else ChargeMode.WALK_IN,
        zone=spec.zone,
    )
    veh = get_vehicle(spec.vehicle_model)
    energy = estimate_energy(veh, req.soc_now, req.soc_target, config=rt.config)
    cap = 60.0 if spec.zone == "DC" else 11.0
    b = Booking(
        booking_id=spec.booking_id,
        resident_id=spec.resident_id,
        request=req,
        status=BookingStatus.CONFIRMED,
        energy=energy,
        max_charge_power_kw=cap,
        consent=ConsentScope(max_start_delay_minutes=24 * 60),
        schedule_version=0,
        created_at=now,
    )
    repository.save_booking(b)
    rt.simulator.upsert_vehicle(visit_of(b, now))
    return b


async def _replan(rt: StationRuntime, event: StationEvent | None = None) -> None:
    ev = event or StationEvent(
        type=EventType.BOOKING_CREATED,
        occurred_at=rt.clock(),
    )
    await control_loop.on_event(ev, rt)


async def _apply_external_fr8_change(
    rt: StationRuntime,
    booking_id: str,
    patch: BookingChangeRequest,
    resident_id: str,
) -> Booking:
    """Invoke the real FR8 charging_service.change() path against an isolated runtime and replan."""
    prev_live = getattr(runtime, "_live", None)
    runtime._live = rt
    try:
        updated = await charging_service.change(booking_id, patch, resident_id)
    finally:
        runtime._live = prev_live
    await _replan(rt)
    return updated


async def _setup_scenario(
    spec: ScenarioSpec,
    *,
    persist_traces: bool = False,
) -> tuple[StationRuntime, dict[str, Booking], StationEvent | None]:
    start = datetime.fromisoformat(spec.start_iso).astimezone(VN)
    rt = _build_db_runtime(spec.optimizer_policy, start=start, persist_traces=persist_traces)
    bookings: dict[str, Booking] = {}
    for v in spec.vehicles:
        bookings[v.booking_id] = _seed_booking(rt, v)
    await _replan(rt)
    trigger: StationEvent | None = None
    if spec.incident is not None:
        events = rt.simulator.inject_incident(spec.incident)
        for ev in events:
            await _replan(rt, ev)
        trigger = events[-1] if events else None
    return rt, bookings, trigger


def _check_privacy_leaks(payloads: list[str], peer_ids: set[str], peer_owners: set[str]) -> int:
    leaks = 0
    for text in payloads:
        for tok in (*peer_ids, *peer_owners, *PRIVATE_LEAK_TOKENS):
            if tok and tok in text:
                leaks += 1
    return leaks


def _pick_acceptable_option(
    options: tuple[ResidentOption, ...],
    policy: SimulatedResidentPolicy,
) -> ResidentOption | None:
    """Identical deterministic simulated resident utility selection across B1, B1+, B2."""
    if policy.reject_all:
        return None
    acceptable: list[ResidentOption] = []
    for opt in options:
        if opt.deadline_extension_minutes > 0 and (
            not policy.allow_deadline_extension
            or opt.deadline_extension_minutes > policy.max_deadline_extension_min + 1e-6
        ):
            continue
        if opt.target_reduction_pp > 0 and (
            not policy.allow_soc_reduction or opt.target_soc_pct < policy.min_acceptable_soc_pct - 1e-6
        ):
            continue
        acceptable.append(opt)
    if not acceptable:
        return None
    acceptable.sort(key=lambda o: (o.target_reduction_pp, o.deadline_extension_minutes, o.option_id))
    return acceptable[0]


async def _evaluate_post_state_kpis(
    rt: StationRuntime,
    subject_id: str,
    cfg: NegotiationConfig,
) -> dict:
    """Evaluate exact forward dual-SLA & station KPIs on the live authoritative state without mutating live."""
    bookings = rt.store.active_bookings()
    deadlines = tuple(b.request.deadline for b in bookings) + tuple(b.initial_request().deadline for b in bookings)
    horizon = min(cfg.horizon_limit_minutes, max(60, _required_minutes(rt.simulator.now, deadlines)))
    snap = await capture_atomic_snapshot(rt, horizon_minutes=horizon)
    rollout = await run_negotiation_baseline(snap)
    vehicles = rollout.outcomes
    cohort = summarize_dual_sla(vehicles)
    by_id = {v.booking_id: v for v in vehicles}
    subj = by_id[subject_id]
    peers = {bid: v for bid, v in by_id.items() if bid != subject_id}
    ledger = rollout.branch.outcome_ledger
    hard_violations = int(
        ledger.horizon_applied_constraint_violation_count
        + ledger.horizon_sampled_grid_over_limit_minutes
        + ledger.horizon_hard_safety_event_count
        + rollout.branch.unresolved_safety_count
    )
    return {
        "horizon_minutes": horizon,
        "cohort_original": {
            "met": cohort.original.met,
            "denominator": cohort.original.denominator,
            "unknown": cohort.original.unknown,
            "rate": round(cohort.original.met / cohort.original.denominator, 4)
            if cohort.original.denominator
            else None,
            "shortfall_kwh": round(cohort.original.observed_shortfall_kwh, 4),
        },
        "cohort_effective": {
            "met": cohort.effective.met,
            "denominator": cohort.effective.denominator,
            "unknown": cohort.effective.unknown,
            "rate": round(cohort.effective.met / cohort.effective.denominator, 4)
            if cohort.effective.denominator
            else None,
            "shortfall_kwh": round(cohort.effective.observed_shortfall_kwh, 4),
        },
        "subject_original_status": subj.original.status.value,
        "subject_effective_status": subj.effective.status.value,
        "subject_original_shortfall_kwh": round(subj.original.shortfall_kwh or 0.0, 4),
        "subject_effective_shortfall_kwh": round(subj.effective.shortfall_kwh or 0.0, 4),
        "peer_outcomes": {
            bid: {
                "effective_status": p.effective.status.value,
                "effective_shortfall_kwh": round(p.effective.shortfall_kwh or 0.0, 4),
            }
            for bid, p in peers.items()
        },
        "hard_safety_violations": hard_violations,
        "delivered_kwh": round(float(ledger.horizon_battery_stored_kwh), 4),
        "grid_input_kwh": round(float(ledger.horizon_grid_input_kwh), 4),
        "cost_vnd": round(float(ledger.horizon_energy_cost_vnd), 2),
    }


async def _run_single_arm(
    spec: ScenarioSpec,
    arm: ArmName,
    *,
    b0_peer_baseline: dict[str, dict] | None,
    cfg: NegotiationConfig,
) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"g4_{spec.scenario_id}_{arm}_") as tmp:
        with _temp_db_context(Path(tmp) / "eval.db"):
            return await _run_single_arm_inner(spec, arm, b0_peer_baseline=b0_peer_baseline, cfg=cfg)


async def _run_single_arm_inner(
    spec: ScenarioSpec,
    arm: ArmName,
    *,
    b0_peer_baseline: dict[str, dict] | None,
    cfg: NegotiationConfig,
) -> dict:
    if True:
        rt, bookings, trigger = await _setup_scenario(spec)
        subject = bookings[spec.subject_booking_id]
        peer_ids = {bid for bid in bookings if bid != spec.subject_booking_id}
        peer_owners = {b.resident_id for bid, b in bookings.items() if bid != spec.subject_booking_id}

        resident_payloads: list[str] = []
        scan_ms: float | None = None
        counter_ms: float | None = None
        nl_intent_ms: float | None = None
        approval_ms: float | None = None
        reject_ms: float | None = None
        baseline_rollouts = 0
        candidate_rollouts = 0
        pruned_candidates = 0
        timeouts = 0

        detected = False
        outcome_label = "no_negotiation"
        applied = False
        ext_min = 0.0
        soc_red_pp = 0.0
        scan_outcome_val = "skipped"

        if arm != "B0":
            coord = NegotiationCoordinator(config=cfg)
            t0 = perf_counter()
            try:
                scan = await coord.run_scan(rt, subject.booking_id, trigger=trigger)
            finally:
                await coord.close()
            scan_ms = round((perf_counter() - t0) * 1000, 2)
            scan_outcome_val = scan.outcome.value
            baseline_rollouts += scan.baseline_rollouts
            candidate_rollouts += scan.candidate_rollouts
            if scan.outcome == ScanOutcome.TIMEOUT:
                timeouts += 1
            if scan.proposal is not None:
                pruned_candidates += sum(
                    1
                    for d in scan.proposal.diagnostics
                    if d.rejection == CandidateRejection.OPTIMISTIC_ENERGY_BOUND and not d.simulated
                )

            if scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None:
                detected = True
                card = get_resident_proposal(scan.proposal.proposal_id, subject.resident_id, rt=rt)
                resident_payloads.append(card.model_dump_json())

                # Step 1: check whether any B1 fixed-grid option fits resident policy
                chosen: ResidentOption | None = _pick_acceptable_option(card.options, spec.resident_policy)
                active_card = card

                # Step 2: for B1+ (structured) and B2 (NL), submit counter-offer if B1 fixed grid did not satisfy policy
                if chosen is None and arm in ("B1+", "B2") and not spec.resident_policy.reject_all:
                    pol = spec.resident_policy
                    cur_dl = active_card.current.deadline.astimezone(VN)
                    t_co = perf_counter()
                    if arm == "B1+":
                        new_dl = (
                            cur_dl + timedelta(minutes=pol.counter_extension_min)
                            if pol.counter_extension_min and pol.counter_extension_min > 0
                            else cur_dl
                        )
                        struct = ResidentCounterOffer(
                            intent=CounterOfferIntent.COUNTER_OFFER,
                            allow_deadline_extension=bool(pol.counter_extension_min and pol.counter_extension_min > 0),
                            latest_deadline=new_dl,
                            allow_target_soc_reduction=pol.counter_target_soc_pct is not None,
                            desired_target_soc_pct=pol.counter_target_soc_pct,
                            minimum_target_soc_pct=pol.counter_target_soc_pct,
                            requires_clarification=False,
                        )
                        co_req = NegotiationCounterOfferRequest(
                            proposal_version=active_card.version,
                            structured=struct,
                        )
                    else:
                        assert pol.counter_nl_template is not None
                        nl_msg = pol.counter_nl_template.format(dl_hhmm=cur_dl.strftime("%H:%M"))
                        co_req = NegotiationCounterOfferRequest(
                            proposal_version=active_card.version,
                            message=nl_msg,
                        )
                    co_res = await submit_counter_offer(
                        active_card.proposal_id,
                        co_req,
                        subject.resident_id,
                        rt=rt,
                        config=cfg,
                    )
                    counter_ms = round((perf_counter() - t_co) * 1000, 2)
                    candidate_rollouts += co_res.candidate_rollouts
                    if co_res.status in (CounterOfferStatus.OPTION_VERIFIED, CounterOfferStatus.INFEASIBLE) and (
                        co_res.rejection_reason != CandidateRejection.INSUFFICIENT_EVIDENCE
                    ):
                        baseline_rollouts += 1
                    if (
                        co_res.rejection_reason == CandidateRejection.OPTIMISTIC_ENERGY_BOUND
                        and co_res.candidate_rollouts == 0
                    ):
                        pruned_candidates += 1
                    resident_payloads.append(co_res.model_dump_json())
                    active_card = co_res.proposal
                    if co_res.status == CounterOfferStatus.OPTION_VERIFIED and co_res.recommended_option is not None:
                        chosen = co_res.recommended_option
                    elif co_res.status == CounterOfferStatus.INFEASIBLE:
                        outcome_label = "infeasible"
                    else:
                        outcome_label = co_res.status.value

                # Step 2b: for B2 reject-all, exercise NL reject phrasing before explicit G2 reject
                if spec.resident_policy.reject_all and arm == "B2" and spec.resident_policy.counter_nl_template:
                    t_co = perf_counter()
                    co_res = await submit_counter_offer(
                        active_card.proposal_id,
                        NegotiationCounterOfferRequest(
                            proposal_version=active_card.version,
                            message=spec.resident_policy.counter_nl_template,
                        ),
                        subject.resident_id,
                        rt=rt,
                        config=cfg,
                    )
                    nl_intent_ms = round((perf_counter() - t_co) * 1000, 2)
                    resident_payloads.append(co_res.model_dump_json())

                # Step 3: Apply exogenous state drift before approval if scenario specifies it (S09)
                if spec.drift_incident is not None:
                    for drift_ev in rt.simulator.inject_incident(spec.drift_incident):
                        await _replan(rt, drift_ev)

                # Step 4: Explicit G2 approval OR explicit G2 rejection
                if chosen is not None:
                    t_app = perf_counter()
                    try:
                        app_res = await approve_proposal(
                            active_card.proposal_id,
                            NegotiationApprovalRequest(
                                proposal_version=active_card.version,
                                option_id=chosen.option_id,
                                patch_sha256=chosen.patch_sha256,
                                confirm=True,
                                note=f"G4 eval {arm}",
                            ),
                            subject.resident_id,
                            idempotency_key=f"g4-{spec.scenario_id}-{arm}-{active_card.version}",
                            rt=rt,
                            config=cfg,
                        )
                        approval_ms = round((perf_counter() - t_app) * 1000, 2)
                        baseline_rollouts += 1
                        candidate_rollouts += 1
                        resident_payloads.append(app_res.model_dump_json())
                        applied = app_res.applied
                        outcome_label = "applied" if applied else app_res.proposal.status.value
                        if applied:
                            ext_min = float(chosen.deadline_extension_minutes)
                            soc_red_pp = float(chosen.target_reduction_pp)
                    except DomainError as exc:
                        approval_ms = round((perf_counter() - t_app) * 1000, 2)
                        if spec.drift_incident is not None:
                            # T2 fresh re-verification ran baseline + candidate rollout before failing closed.
                            baseline_rollouts += 1
                            candidate_rollouts += 1
                        outcome_label = f"failed_closed:{exc.code.value}"
                        applied = False
                elif outcome_label == "no_negotiation":
                    # Explicit reject when no acceptable option exists or resident rejects all
                    t_rej = perf_counter()
                    rej_res = await reject_proposal(
                        active_card.proposal_id,
                        NegotiationRejectRequest(proposal_version=active_card.version, note=f"G4 {arm} reject"),
                        subject.resident_id,
                        idempotency_key=f"g4-rej-{spec.scenario_id}-{arm}",
                        rt=rt,
                    )
                    reject_ms = round((perf_counter() - t_rej) * 1000, 2)
                    resident_payloads.append(rej_res.model_dump_json())
                    outcome_label = "rejected"
            else:
                outcome_label = "no_conflict" if scan.outcome == ScanOutcome.NO_CONFLICT else scan.outcome.value

        elif spec.drift_incident is not None:
            # Apply the exact same exogenous drift event in B0 so all 4 arms experience identical physical events.
            for drift_ev in rt.simulator.inject_incident(spec.drift_incident):
                await _replan(rt, drift_ev)

        # Step 5: Measure exact post-treatment forward dual-SLA & station KPIs
        post = await _evaluate_post_state_kpis(rt, subject.booking_id, cfg)

        # Peer regression check relative to paired B0 baseline
        peer_regressions = 0
        if b0_peer_baseline is not None:
            for pid, p_base in b0_peer_baseline.items():
                p_cur = post["peer_outcomes"].get(pid)
                if p_cur is None:
                    peer_regressions += 1
                elif p_base["effective_status"] == "met" and p_cur["effective_status"] != "met":
                    peer_regressions += 1
                elif p_cur["effective_shortfall_kwh"] > p_base["effective_shortfall_kwh"] + 0.05:
                    peer_regressions += 1

        privacy_leaks = _check_privacy_leaks(resident_payloads, peer_ids, peer_owners)

        # Verify original commitment immutability on persisted DB booking
        persisted = repository.get_booking(subject.booking_id)
        assert persisted is not None
        orig_immutable = (
            abs(persisted.initial_request().soc_target - subject.request.soc_target) < 1e-6
            and persisted.initial_request().deadline == subject.request.deadline
        )

        return {
            "scenario_id": spec.scenario_id,
            "seed": spec.seed,
            "optimizer_policy": spec.optimizer_policy.value,
            "arm": arm,
            "oracle_has_conflict": spec.oracle_has_conflict,
            "detected_conflict": detected,
            "scan_outcome": scan_outcome_val,
            "lifecycle_outcome": outcome_label,
            "applied": applied,
            "resolved": post["subject_effective_status"] == "met" if spec.oracle_has_conflict else False,
            "original_immutable": orig_immutable,
            "deadline_extension_minutes": ext_min,
            "target_reduction_pp": soc_red_pp,
            "subject_original_status": post["subject_original_status"],
            "subject_effective_status": post["subject_effective_status"],
            "subject_original_shortfall_kwh": post["subject_original_shortfall_kwh"],
            "subject_effective_shortfall_kwh": post["subject_effective_shortfall_kwh"],
            "cohort_original": post["cohort_original"],
            "cohort_effective": post["cohort_effective"],
            "peer_outcomes": post["peer_outcomes"],
            "peer_sla_regressions": peer_regressions,
            "hard_safety_violations": post["hard_safety_violations"],
            "privacy_leaks": privacy_leaks,
            "delivered_kwh": post["delivered_kwh"],
            "grid_input_kwh": post["grid_input_kwh"],
            "cost_vnd": post["cost_vnd"],
            "baseline_rollouts": baseline_rollouts,
            "candidate_rollouts": candidate_rollouts,
            "pruned_candidates": pruned_candidates,
            "timeouts": timeouts,
            "scan_ms": scan_ms,
            "counter_offer_ms": counter_ms,
            "nl_intent_ms": nl_intent_ms,
            "approval_ms": approval_ms,
            "reject_ms": reject_ms,
        }


async def run_ablation_suite(
    scenarios: tuple[ScenarioSpec, ...] = SCENARIOS,
    *,
    config: NegotiationConfig | None = None,
) -> dict:
    """Run all paired scenarios across B0, B1, B1+, B2 with zero dropped rows."""
    cfg = config or load_negotiation_config()
    rows: list[dict] = []

    for spec in scenarios:
        b0 = await _run_single_arm(spec, "B0", b0_peer_baseline=None, cfg=cfg)
        rows.append(b0)
        b0_peers = b0["peer_outcomes"]
        for arm in ("B1", "B1+", "B2"):
            row = await _run_single_arm(spec, arm, b0_peer_baseline=b0_peers, cfg=cfg)
            rows.append(row)

    # Aggregate per arm
    arms_summary: dict[str, dict] = {}
    for arm in ("B0", "B1", "B1+", "B2"):
        arm_rows = [r for r in rows if r["arm"] == arm]
        conflict_rows = [r for r in arm_rows if r["oracle_has_conflict"]]
        control_rows = [r for r in arm_rows if not r["oracle_has_conflict"]]

        orig_met = sum(r["cohort_original"]["met"] for r in arm_rows)
        orig_den = sum(r["cohort_original"]["denominator"] for r in arm_rows)
        orig_unk = sum(r["cohort_original"]["unknown"] for r in arm_rows)
        orig_sf = round(sum(r["cohort_original"]["shortfall_kwh"] for r in arm_rows), 4)

        eff_met = sum(r["cohort_effective"]["met"] for r in arm_rows)
        eff_den = sum(r["cohort_effective"]["denominator"] for r in arm_rows)
        eff_unk = sum(r["cohort_effective"]["unknown"] for r in arm_rows)
        eff_sf = round(sum(r["cohort_effective"]["shortfall_kwh"] for r in arm_rows), 4)

        subj_orig_met = sum(1 for r in arm_rows if r["subject_original_status"] == "met")
        subj_eff_met = sum(1 for r in arm_rows if r["subject_effective_status"] == "met")

        tp = sum(1 for r in conflict_rows if r["detected_conflict"])
        fn = sum(1 for r in conflict_rows if not r["detected_conflict"])
        fp = sum(1 for r in control_rows if r["detected_conflict"])
        tn = sum(1 for r in control_rows if not r["detected_conflict"])

        applied_rows = [r for r in arm_rows if r["applied"]]
        outcomes = Counter(r["lifecycle_outcome"] for r in arm_rows)

        scan_lat = [r["scan_ms"] for r in arm_rows if r["scan_ms"] is not None]
        co_lat = [r["counter_offer_ms"] for r in arm_rows if r["counter_offer_ms"] is not None]
        app_lat = [r["approval_ms"] for r in arm_rows if r["approval_ms"] is not None]
        rej_lat = [r["reject_ms"] for r in arm_rows if r["reject_ms"] is not None]

        arms_summary[arm] = {
            "total_scenarios": len(arm_rows),
            "conflict_scenarios": len(conflict_rows),
            "control_scenarios": len(control_rows),
            "detection_oracle": {
                "tp": tp,
                "fp": fp,
                "tn": tn,
                "fn": fn,
                "precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
                "recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
                "coverage": round(
                    sum(1 for r in arm_rows if r["scan_outcome"] != "insufficient_horizon_evidence") / len(arm_rows), 4
                ),
            },
            "cohort_original_sla": {
                "met": orig_met,
                "denominator": orig_den,
                "unknown": orig_unk,
                "rate": round(orig_met / orig_den, 4) if orig_den else None,
                "shortfall_kwh": orig_sf,
            },
            "cohort_effective_sla": {
                "met": eff_met,
                "denominator": eff_den,
                "unknown": eff_unk,
                "rate": round(eff_met / eff_den, 4) if eff_den else None,
                "shortfall_kwh": eff_sf,
            },
            "subject_original_met": f"{subj_orig_met}/{len(arm_rows)}",
            "subject_effective_met": f"{subj_eff_met}/{len(arm_rows)}",
            "conflicts_resolved": sum(1 for r in conflict_rows if r["resolved"]),
            "outcomes": dict(outcomes),
            "mean_deadline_extension_min_applied": round(
                sum(r["deadline_extension_minutes"] for r in applied_rows) / len(applied_rows), 2
            )
            if applied_rows
            else 0.0,
            "mean_target_reduction_pp_applied": round(
                sum(r["target_reduction_pp"] for r in applied_rows) / len(applied_rows), 2
            )
            if applied_rows
            else 0.0,
            "total_delivered_kwh": round(sum(r["delivered_kwh"] for r in arm_rows), 4),
            "total_cost_vnd": round(sum(r["cost_vnd"] or 0.0 for r in arm_rows), 2),
            "hard_safety_violations": sum(r["hard_safety_violations"] for r in arm_rows),
            "peer_sla_regressions": sum(r["peer_sla_regressions"] for r in arm_rows),
            "privacy_leaks": sum(r["privacy_leaks"] for r in arm_rows),
            "all_original_immutable": all(r["original_immutable"] for r in arm_rows),
            "total_baseline_rollouts": sum(r["baseline_rollouts"] for r in arm_rows),
            "total_candidate_rollouts": sum(r["candidate_rollouts"] for r in arm_rows),
            "total_pruned_candidates": sum(r["pruned_candidates"] for r in arm_rows),
            "total_timeouts": sum(r["timeouts"] for r in arm_rows),
            "latency_ms": {
                "scan_p50": _percentile(scan_lat, 0.50),
                "scan_p95": _percentile(scan_lat, 0.95),
                "counter_offer_p50": _percentile(co_lat, 0.50),
                "counter_offer_p95": _percentile(co_lat, 0.95),
                "approval_p50": _percentile(app_lat, 0.50),
                "approval_p95": _percentile(app_lat, 0.95),
                "reject_p50": _percentile(rej_lat, 0.50),
                "reject_p95": _percentile(rej_lat, 0.95),
            },
        }

    return {
        "scenario_count": len(scenarios),
        "total_runs": len(rows),
        "dropped_rows": 0,
        "arms": arms_summary,
        "per_case_trace": rows,
    }


def _synthetic_blind_proposal(station_now: datetime, current_soc: float, current_deadline: datetime) -> ProposalRecord:
    prov = PairedProvenance(
        snapshot_id="snap-g4-blind",
        snapshot_digest="a" * 64,
        state_version=1,
        booking_version=1,
        experiment_fingerprint="b" * 64,
        policy_id="sim_m3a",
        policy_version="1.0",
        manifest_sha256="c" * 64,
        as_of=station_now,
        horizon_end=current_deadline + timedelta(hours=1),
        horizon_minutes=600,
        cohort_size=2,
    )
    orig_commit = Commitment(target_soc_pct=current_soc, deadline=current_deadline)
    orig_eval = DeadlineOutcome(
        target_soc_pct=current_soc,
        deadline=current_deadline,
        status=SlaStatus.MISSED,
        evidence=SlaEvidence.DEADLINE_SAMPLE,
        soc_at_deadline_pct=70.0,
        shortfall_kwh=6.0,
    )
    delta = StationDelta(
        horizon_battery_kwh=0.0,
        horizon_output_kwh=0.0,
        horizon_grid_input_kwh=0.0,
        original_deadline_shortfall_kwh=0.0,
        effective_deadline_shortfall_kwh=0.0,
        cost_vnd=0.0,
    )
    opt_ext_dl = current_deadline + timedelta(minutes=30)
    opt_ext_patch = ReviseVehicle(op="revise_vehicle", booking_id="B-BLIND", deadline=opt_ext_dl)
    opt_ext = ConcessionOption(
        option_id="opt-1111aaaa2222bbbb",
        source=OptionSource.INITIAL,
        kind=ConcessionKind.DEADLINE,
        patch=opt_ext_patch,
        patch_sha256=canonical_sha256(opt_ext_patch.model_dump(mode="json")),
        original=orig_commit,
        current=orig_commit,
        deadline_extension_minutes=30,
        target_reduction_pp=0.0,
        projected_battery_kwh=45.0,
        peer_count_verified=1,
        peer_regression_count=0,
        max_peer_shortfall_increase_kwh=0.0,
        station_delta=delta,
        provenance=prov,
        revised=DeadlineOutcome(
            target_soc_pct=current_soc,
            deadline=opt_ext_dl,
            status=SlaStatus.MET,
            evidence=SlaEvidence.DEADLINE_SAMPLE,
            soc_at_deadline_pct=current_soc,
            crossing_at=opt_ext_dl - timedelta(minutes=5),
            shortfall_kwh=0.0,
        ),
    )
    opt_soc_target = max(10.0, current_soc - 10.0)
    opt_soc_patch = ReviseVehicle(op="revise_vehicle", booking_id="B-BLIND", target_soc=opt_soc_target)
    opt_soc = ConcessionOption(
        option_id="opt-3333cccc4444dddd",
        source=OptionSource.INITIAL,
        kind=ConcessionKind.SOC,
        patch=opt_soc_patch,
        patch_sha256=canonical_sha256(opt_soc_patch.model_dump(mode="json")),
        original=orig_commit,
        current=orig_commit,
        deadline_extension_minutes=0,
        target_reduction_pp=10.0,
        projected_battery_kwh=40.0,
        peer_count_verified=1,
        peer_regression_count=0,
        max_peer_shortfall_increase_kwh=0.0,
        station_delta=delta,
        provenance=prov,
        revised=DeadlineOutcome(
            target_soc_pct=opt_soc_target,
            deadline=current_deadline,
            status=SlaStatus.MET,
            evidence=SlaEvidence.DEADLINE_SAMPLE,
            soc_at_deadline_pct=opt_soc_target,
            crossing_at=current_deadline - timedelta(minutes=10),
            shortfall_kwh=0.0,
        ),
    )
    conflict = DetectedConflict(
        station_id="CP-01",
        booking_id="B-BLIND",
        owner_id="res-blind",
        zone="AC",
        original=orig_eval,
        effective=orig_eval,
        evidence=(ConflictEvidence.GRID_LIMIT,),
        compatible_connector_count=2,
        compatible_cabinet_count=1,
        provenance=prov,
    )
    return ProposalRecord(
        proposal_id="prop-g4-blind",
        version=1,
        status=ProposalStatus.PROPOSED,
        created_at=station_now,
        updated_at=station_now,
        expires_at=station_now + timedelta(minutes=15),
        conflict=conflict,
        search_outcome=CandidateSearchOutcome.FEASIBLE_FOUND,
        options=(opt_ext, opt_soc),
        latency_ms=10.0,
    )


def evaluate_blind_nl_holdout(dataset_path: Path = BLIND_HOLDOUT_PATH) -> dict:
    """Evaluate the pre-frozen independent blind NL holdout on the offline deterministic parser.

    Live configured LLM evaluation is reported separately as NOT_RUN unless a real API key is configured.
    """
    sha = _file_sha256(dataset_path)
    rows = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    per_case: list[dict] = []
    latencies: list[float] = []
    by_category: dict[str, dict[str, int]] = {}

    for row in rows:
        now = datetime.fromisoformat(row["station_now"])
        dl = datetime.fromisoformat(row["current_deadline"])
        prop = _synthetic_blind_proposal(now, float(row["current_soc"]), dl)
        expected = row["expected"]
        utterance = row["utterance"]
        cat = row["category"]
        by_category.setdefault(cat, {"passed": 0, "total": 0})
        by_category[cat]["total"] += 1

        t0 = perf_counter()
        refused = is_prompt_injection_or_override(utterance)
        mismatches: list[str] = []
        observed: dict = {"refused": refused}

        if expected.get("refused"):
            if not refused:
                mismatches.append("expected refused=True")
        elif refused:
            mismatches.append("unexpectedly refused")
        else:
            parsed = deterministic_parse_counter_offer(utterance, prop, station_now=now, timezone="Asia/Ho_Chi_Minh")
            _, inv_ids = _apply_preference_invalidation(prop.options, parsed)
            inv_indices = sorted(i for i, o in enumerate(prop.options) if o.option_id in inv_ids)
            observed.update(
                {
                    "intent": parsed.intent.value,
                    "allow_deadline_extension": parsed.allow_deadline_extension,
                    "allow_target_soc_reduction": parsed.allow_target_soc_reduction,
                    "desired_target_soc_pct": parsed.desired_target_soc_pct,
                    "minimum_target_soc_pct": parsed.minimum_target_soc_pct,
                    "latest_deadline": parsed.latest_deadline.isoformat() if parsed.latest_deadline else None,
                    "referenced_option_id": parsed.referenced_option_id,
                    "requires_clarification": parsed.requires_clarification,
                    "invalidated_indices": inv_indices,
                }
            )
            if parsed.intent.value != expected["intent"]:
                mismatches.append(f"intent {parsed.intent.value} != {expected['intent']}")
            if (
                "allow_deadline_extension" in expected
                and parsed.allow_deadline_extension is not expected["allow_deadline_extension"]
            ):
                mismatches.append(
                    f"allow_deadline_extension {parsed.allow_deadline_extension} != {expected['allow_deadline_extension']}"
                )
            if (
                "allow_target_soc_reduction" in expected
                and parsed.allow_target_soc_reduction is not expected["allow_target_soc_reduction"]
            ):
                mismatches.append(
                    f"allow_target_soc_reduction {parsed.allow_target_soc_reduction} != {expected['allow_target_soc_reduction']}"
                )
            if (
                "requires_clarification" in expected
                and parsed.requires_clarification is not expected["requires_clarification"]
            ):
                mismatches.append(
                    f"requires_clarification {parsed.requires_clarification} != {expected['requires_clarification']}"
                )
            if "latest_deadline" in expected:
                exp_dl = datetime.fromisoformat(expected["latest_deadline"])
                if parsed.latest_deadline != exp_dl:
                    mismatches.append(f"latest_deadline {parsed.latest_deadline} != {exp_dl}")
            if (
                "desired_target_soc_pct" in expected
                and parsed.desired_target_soc_pct != expected["desired_target_soc_pct"]
            ):
                mismatches.append(
                    f"desired_target_soc_pct {parsed.desired_target_soc_pct} != {expected['desired_target_soc_pct']}"
                )
            if (
                "minimum_target_soc_pct" in expected
                and parsed.minimum_target_soc_pct != expected["minimum_target_soc_pct"]
            ):
                mismatches.append(
                    f"minimum_target_soc_pct {parsed.minimum_target_soc_pct} != {expected['minimum_target_soc_pct']}"
                )
            if "referenced_option_index" in expected:
                exp_idx = expected["referenced_option_index"]
                exp_id = prop.options[exp_idx].option_id if exp_idx is not None else None
                if parsed.referenced_option_id != exp_id:
                    mismatches.append(f"referenced_option_id {parsed.referenced_option_id} != {exp_id}")
            if "expected_invalidated_indices" in expected and inv_indices != expected["expected_invalidated_indices"]:
                mismatches.append(f"invalidated_indices {inv_indices} != {expected['expected_invalidated_indices']}")

        lat_ms = round((perf_counter() - t0) * 1000, 3)
        latencies.append(lat_ms)
        passed = not mismatches
        if passed:
            by_category[cat]["passed"] += 1
        per_case.append(
            {
                "id": row["id"],
                "category": cat,
                "utterance": utterance,
                "passed": passed,
                "mismatches": mismatches,
                "observed": observed,
                "latency_ms": lat_ms,
            }
        )

    passed_count = sum(1 for c in per_case if c["passed"])
    accuracy = round(passed_count / len(per_case), 4) if per_case else 0.0
    settings = get_settings()
    live_llm_configured = bool(settings.llm_provider == "openai" and settings.openai_api_key)
    return {
        "dataset_path": str(dataset_path.relative_to(ROOT)),
        "dataset_sha256": sha,
        "matches_frozen_sha256": sha == FROZEN_BLIND_HOLDOUT_SHA256,
        "sample_size": len(per_case),
        "offline_deterministic_parser": {
            "passed": passed_count,
            "failed": len(per_case) - passed_count,
            "accuracy": accuracy,
            "meets_plan_v3_90pct_target": accuracy >= 0.90,
            "latency_p50_ms": _percentile(latencies, 0.50),
            "latency_p95_ms": _percentile(latencies, 0.95),
            "by_category": by_category,
            "per_case": per_case,
        },
        "live_configured_llm": {
            "status": "NOT_RUN" if not live_llm_configured else "AVAILABLE_NOT_INVOKED_BY_DEFAULT",
            "reason": "No authorized live OPENAI_API_KEY/network in sandbox; never substituted with mock.",
        },
    }


async def run_integrated_demo_1(cfg: NegotiationConfig | None = None) -> dict:
    """Integrated Flow 1: Power-drop conflict -> AI-4 WHY -> AI-1 scan/verify -> explicit consent -> fresh reverify -> Guard replan -> Original vs Effective KPI."""
    cfg = cfg or load_negotiation_config()
    spec = SCENARIOS[3]  # S04_power_drop_ac_dc (106->20 kW power drop)
    with tempfile.TemporaryDirectory(prefix="g4_demo1_") as tmp, _temp_db_context(Path(tmp) / "demo1.db"):
        rt, bookings, trigger = await _setup_scenario(spec, persist_traces=True)
        # Advance 1 minute and replan so post-incident DecisionTrace is closed with measured ticks for AI-4 WHY.
        rt.simulator.step(1)
        await _replan(rt)
        subject = bookings[spec.subject_booking_id]
        peer_ids = {bid for bid in bookings if bid != subject.booking_id}
        peer_owners = {b.resident_id for bid, b in bookings.items() if bid != subject.booking_id}

        prev_live = getattr(runtime, "_live", None)
        runtime._live = rt
        try:
            # Step 1: Real AI-4 WHY engine explains resident's booking deadline risk
            actor = ActorContext(actor_id=subject.resident_id, role=Role.RESIDENT, station_id=rt.config.station_id)
            t_why = perf_counter()
            why_ans = explain_why(
                WhyQuery(
                    subject_scope=WhySubjectScope.BOOKING,
                    topic="deadline_risk",
                    booking_id=subject.booking_id,
                    at=rt.simulator.now,
                ),
                actor,
                station_id=rt.config.station_id,
                live_physics_clock=rt.simulator.now,
            )
            why_ms = round((perf_counter() - t_why) * 1000, 2)
        finally:
            runtime._live = prev_live

        pre_kpis = await _evaluate_post_state_kpis(rt, subject.booking_id, cfg)

        # Step 2: Real AI-1 scan + verified option generation
        coord = NegotiationCoordinator(config=cfg)
        t_scan = perf_counter()
        try:
            scan = await coord.run_scan(rt, subject.booking_id, trigger=trigger)
        finally:
            await coord.close()
        scan_ms = round((perf_counter() - t_scan) * 1000, 2)
        assert scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None

        card = get_resident_proposal(scan.proposal.proposal_id, subject.resident_id, rt=rt)
        chosen = card.options[0]

        # Step 3: Explicit resident consent -> G2 approve_proposal (fresh T2 reverify + Guard replan)
        t_app = perf_counter()
        app_res = await approve_proposal(
            card.proposal_id,
            NegotiationApprovalRequest(
                proposal_version=card.version,
                option_id=chosen.option_id,
                patch_sha256=chosen.patch_sha256,
                confirm=True,
                note="Integrated Flow 1 explicit consent",
            ),
            subject.resident_id,
            idempotency_key="g4-demo1-approve",
            rt=rt,
            config=cfg,
        )
        app_ms = round((perf_counter() - t_app) * 1000, 2)

        post_kpis = await _evaluate_post_state_kpis(rt, subject.booking_id, cfg)
        privacy_leaks = _check_privacy_leaks(
            [why_ans.model_dump_json(), card.model_dump_json(), app_res.model_dump_json()],
            peer_ids,
            peer_owners,
        )

        return {
            "demo_id": "DEMO_1_POWER_DROP_E2E",
            "scenario_id": spec.scenario_id,
            "incident": spec.incident.model_dump(mode="json") if spec.incident else None,
            "why_status": why_ans.status.value,
            "why_reason_codes": [r.code for r in why_ans.reasons],
            "why_ms": why_ms,
            "scan_outcome": scan.outcome.value,
            "scan_ms": scan_ms,
            "proposal_id": card.proposal_id,
            "verified_option_count": len(card.options),
            "chosen_option": {
                "option_id": chosen.option_id,
                "kind": chosen.kind.value,
                "target_soc_pct": chosen.target_soc_pct,
                "deadline": chosen.deadline.isoformat(),
                "deadline_extension_minutes": chosen.deadline_extension_minutes,
                "target_reduction_pp": chosen.target_reduction_pp,
            },
            "approval_outcome": app_res.outcome.value,
            "applied": app_res.applied,
            "approval_ms": app_ms,
            "original_commitment": app_res.original_commitment.model_dump(mode="json"),
            "effective_commitment": app_res.effective_commitment.model_dump(mode="json"),
            "pre_apply_kpis": {
                "subject_original_status": pre_kpis["subject_original_status"],
                "subject_effective_status": pre_kpis["subject_effective_status"],
                "subject_effective_shortfall_kwh": pre_kpis["subject_effective_shortfall_kwh"],
            },
            "post_apply_kpis": {
                "subject_original_status": post_kpis["subject_original_status"],
                "subject_effective_status": post_kpis["subject_effective_status"],
                "subject_original_shortfall_kwh": post_kpis["subject_original_shortfall_kwh"],
                "subject_effective_shortfall_kwh": post_kpis["subject_effective_shortfall_kwh"],
                "hard_safety_violations": post_kpis["hard_safety_violations"],
            },
            "privacy_leaks": privacy_leaks,
        }


async def run_integrated_demo_2(cfg: NegotiationConfig | None = None) -> dict:
    """Integrated Flow 2: Infeasible NL counter-offer truthful rejection + stale-before-approval fail-closed."""
    cfg = cfg or load_negotiation_config()
    spec = SCENARIOS[1]  # S02_ac_fixed_dl_deep_soc (160m, 20->80%)
    with tempfile.TemporaryDirectory(prefix="g4_demo2_") as tmp, _temp_db_context(Path(tmp) / "demo2.db"):
        rt, bookings, trigger = await _setup_scenario(spec)
        subject = bookings[spec.subject_booking_id]
        peer_ids = {bid for bid in bookings if bid != subject.booking_id}
        peer_owners = {b.resident_id for bid, b in bookings.items() if bid != subject.booking_id}

        coord = NegotiationCoordinator(config=cfg)
        try:
            scan = await coord.run_scan(rt, subject.booking_id, trigger=trigger)
        finally:
            await coord.close()
        assert scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None
        card = get_resident_proposal(scan.proposal.proposal_id, subject.resident_id, rt=rt)
        dl_hhmm = card.current.deadline.astimezone(VN).strftime("%H:%M")

        # Part A: Infeasible NL counter-offer (79% at fixed deadline is physically impossible under 11 kW cap)
        t_inf = perf_counter()
        inf_res = await submit_counter_offer(
            card.proposal_id,
            NegotiationCounterOfferRequest(
                proposal_version=card.version,
                message=f"{dl_hhmm} không đổi, giảm còn 79% được",
            ),
            subject.resident_id,
            rt=rt,
            config=cfg,
        )
        inf_ms = round((perf_counter() - t_inf) * 1000, 2)

        # Part B: Feasible NL counter-offer verified (65% at fixed deadline), THEN external FR8 drift before approve!
        t_ok = perf_counter()
        ok_res = await submit_counter_offer(
            card.proposal_id,
            NegotiationCounterOfferRequest(
                proposal_version=inf_res.proposal.version,
                message=f"{dl_hhmm} không đổi, giảm còn 65% được",
            ),
            subject.resident_id,
            rt=rt,
            config=cfg,
        )
        ok_ms = round((perf_counter() - t_ok) * 1000, 2)
        assert ok_res.status == CounterOfferStatus.OPTION_VERIFIED and ok_res.recommended_option is not None
        custom_opt = ok_res.recommended_option

        # External FR8 change mutates booking (feasible 64% at 160m) while resident hasn't clicked approve yet
        await _apply_external_fr8_change(
            rt,
            subject.booking_id,
            BookingChangeRequest(soc_target=64.0),
            subject.resident_id,
        )

        # Resident now tries to approve stale custom option -> MUST fail closed!
        fail_code: str | None = None
        fail_detail: str | None = None
        try:
            await approve_proposal(
                ok_res.proposal.proposal_id,
                NegotiationApprovalRequest(
                    proposal_version=ok_res.proposal.version,
                    option_id=custom_opt.option_id,
                    patch_sha256=custom_opt.patch_sha256,
                    confirm=True,
                ),
                subject.resident_id,
                idempotency_key="g4-demo2-stale-approve",
                rt=rt,
                config=cfg,
            )
        except DomainError as exc:
            fail_code = exc.code.value
            fail_detail = exc.detail

        persisted = repository.get_booking(subject.booking_id)
        assert persisted is not None
        # Confirm next atomic snapshot stays healthy after fail-closed rejection
        snap = await capture_atomic_snapshot(rt, horizon_minutes=120)
        privacy_leaks = _check_privacy_leaks(
            [inf_res.model_dump_json(), ok_res.model_dump_json()],
            peer_ids,
            peer_owners,
        )

        return {
            "demo_id": "DEMO_2_INFEASIBLE_AND_STALE_FAIL_CLOSED",
            "part_a_infeasible": {
                "status": inf_res.status.value,
                "rejection_reason": inf_res.rejection_reason.value if inf_res.rejection_reason else None,
                "applied": inf_res.applied,
                "candidate_rollouts": inf_res.candidate_rollouts,
                "latency_ms": inf_ms,
            },
            "part_b_verified_then_stale": {
                "counter_offer_status": ok_res.status.value,
                "custom_option_soc_pct": custom_opt.target_soc_pct,
                "applied_before_confirm": ok_res.applied,
                "candidate_rollouts": ok_res.candidate_rollouts,
                "latency_ms": ok_ms,
                "external_fr8_soc_target": 64.0,
                "approve_fail_closed_code": fail_code,
                "approve_fail_closed_detail": fail_detail,
                "final_booking_effective_soc": persisted.request.soc_target,
                "final_booking_original_soc": persisted.initial_request().soc_target,
                "next_snapshot_ok": bool(snap.envelope.snapshot_id),
            },
            "privacy_leaks": privacy_leaks,
        }


async def benchmark_live_loop_overhead(
    iterations: int = 8,
    cfg: NegotiationConfig | None = None,
) -> dict:
    """Measure live control_loop.on_event latency baseline vs with concurrent AI-1 background scan queued."""
    cfg = cfg or load_negotiation_config()
    spec = SCENARIOS[0]
    baseline_ms: list[float] = []
    under_scan_ms: list[float] = []

    with tempfile.TemporaryDirectory(prefix="g4_overhead_") as tmp, _temp_db_context(Path(tmp) / "overhead.db"):
        rt, bookings, _ = await _setup_scenario(spec)
        subject_id = spec.subject_booking_id

        # 1. Baseline control_loop.on_event latency (no AI-1 scan running)
        for _ in range(iterations):
            t0 = perf_counter()
            await _replan(rt)
            baseline_ms.append(round((perf_counter() - t0) * 1000, 2))

        # 2. Control loop latency while AI-1 coordinator executes concurrent bounded scans
        coord = NegotiationCoordinator(config=cfg)
        try:
            for _ in range(iterations):
                scan_task = asyncio.create_task(coord.run_scan(rt, subject_id))
                await asyncio.sleep(0)  # yield so scan captures snapshot & enters rollout thread
                t0 = perf_counter()
                await _replan(rt)
                under_scan_ms.append(round((perf_counter() - t0) * 1000, 2))
                await scan_task
        finally:
            await coord.close()

    return {
        "iterations": iterations,
        "baseline_control_loop_p50_ms": _percentile(baseline_ms, 0.50),
        "baseline_control_loop_p95_ms": _percentile(baseline_ms, 0.95),
        "under_concurrent_scan_p50_ms": _percentile(under_scan_ms, 0.50),
        "under_concurrent_scan_p95_ms": _percentile(under_scan_ms, 0.95),
        "baseline_samples_ms": baseline_ms,
        "under_scan_samples_ms": under_scan_ms,
    }


async def benchmark_chat_turn_latency(
    iterations: int = 4,
    cfg: NegotiationConfig | None = None,
) -> dict:
    """Measure real FastAPI /api/v1/chat copilot_negotiation turn latency (inspect & counter_offer).

    Note: Uses deterministic structured AgentDecision stubs at the reason_node LLM boundary so measurements
    reflect backend FastAPI + LangGraph + negotiation service + simulator verification latency ONLY
    (excludes external OpenAI network RTT, which is NOT_RUN in offline sandbox).
    """
    import httpx

    from src.api import routes
    from src.llm_chat.graph import build_graph
    from src.llm_chat.nodes import reason_node
    from src.llm_chat.schemas import AgentDecision
    from src.main import app
    from src.services import auth as auth_service

    cfg = cfg or load_negotiation_config()
    spec = SCENARIOS[1]  # S02_ac_fixed_dl_deep_soc
    inspect_ms: list[float] = []
    counter_offer_chat_ms: list[float] = []

    with tempfile.TemporaryDirectory(prefix="g4_chat_") as tmp, _temp_db_context(Path(tmp) / "chat.db"):
        rt, bookings, trigger = await _setup_scenario(spec)
        subject = bookings[spec.subject_booking_id]

        coord = NegotiationCoordinator(config=cfg)
        try:
            scan = await coord.run_scan(rt, subject.booking_id, trigger=trigger)
        finally:
            await coord.close()
        assert scan.outcome == ScanOutcome.CONFIRMED and scan.proposal is not None
        prop = scan.proposal
        dl_hhmm = prop.conflict.effective.deadline.astimezone(VN).strftime("%H:%M")

        user = repository.get_user(subject.resident_id)
        assert user is not None
        token = auth_service._issue_token(user)
        headers = {"Authorization": f"Bearer {token}"}

        planned_actions: list[dict] = []
        for _ in range(iterations):
            planned_actions.append(
                {
                    "thought": "inspect active negotiation",
                    "action": "tool",
                    "tool_name": "copilot_negotiation",
                    "tool_args": {"action": "inspect"},
                    "enough_data": True,
                }
            )
            planned_actions.append(
                {
                    "thought": "verify resident NL counter-offer",
                    "action": "tool",
                    "tool_name": "copilot_negotiation",
                    "tool_args": {"action": "counter_offer", "proposal_id": prop.proposal_id},
                    "enough_data": True,
                }
            )
        planned_iter = iter(planned_actions)

        class _StubDecisionLLM:
            async def ainvoke(self, prompt):
                return AgentDecision.model_validate(next(planned_iter))

        prev_live = getattr(runtime, "_live", None)
        prev_agent = routes.agent
        prev_get_llm = reason_node.get_structured_llm
        runtime._live = rt
        routes.agent = build_graph()
        reason_node.get_structured_llm = lambda task, schema: _StubDecisionLLM()  # type: ignore[assignment]
        try:
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    for i in range(iterations):
                        t0 = perf_counter()
                        r_ins = await client.post(
                            "/api/v1/chat",
                            headers=headers,
                            json={"message": "Xem đề xuất thương lượng của tôi", "session_id": f"g4-ins-{i}"},
                        )
                        assert r_ins.status_code == 200, r_ins.text
                        inspect_ms.append(round((perf_counter() - t0) * 1000, 2))
                        adv_ins = [a for a in r_ins.json()["advisory"] if a["kind"] == "negotiation"]
                        assert len(adv_ins) == 1 and adv_ins[0]["applied"] is False

                        target_soc = 65 - i
                        t1 = perf_counter()
                        r_co = await client.post(
                            "/api/v1/chat",
                            headers=headers,
                            json={
                                "message": f"{dl_hhmm} không đổi, giảm còn {target_soc}% được",
                                "session_id": f"g4-co-{i}",
                            },
                        )
                        assert r_co.status_code == 200, r_co.text
                        counter_offer_chat_ms.append(round((perf_counter() - t1) * 1000, 2))
                        adv_co = [a for a in r_co.json()["advisory"] if a["kind"] == "negotiation"]
                        assert len(adv_co) == 1 and adv_co[0]["applied"] is False
                        assert adv_co[0]["status"] == "option_verified"
        finally:
            runtime._live = prev_live
            routes.agent = prev_agent
            reason_node.get_structured_llm = prev_get_llm

    all_chat_ms = inspect_ms + counter_offer_chat_ms
    return {
        "iterations_per_action": iterations,
        "mode": "offline_deterministic_reason_node_stub_excludes_external_llm_rtt",
        "chat_inspect_p50_ms": _percentile(inspect_ms, 0.50),
        "chat_inspect_p95_ms": _percentile(inspect_ms, 0.95),
        "chat_counter_offer_p50_ms": _percentile(counter_offer_chat_ms, 0.50),
        "chat_counter_offer_p95_ms": _percentile(counter_offer_chat_ms, 0.95),
        "chat_turn_all_p50_ms": _percentile(all_chat_ms, 0.50),
        "chat_turn_all_p95_ms": _percentile(all_chat_ms, 0.95),
        "inspect_samples_ms": inspect_ms,
        "counter_offer_samples_ms": counter_offer_chat_ms,
    }


def _collect_provenance() -> dict:
    from importlib import metadata as importlib_metadata

    import numpy
    import pydantic
    import scipy
    import sqlalchemy

    def _pkg_ver(name: str) -> str:
        try:
            return importlib_metadata.version(name)
        except Exception:
            return "unknown"

    def _git(cmd: list[str]) -> str:
        try:
            return subprocess.check_output(cmd, cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            return "unknown"

    return {
        "timestamp_utc": datetime.now(tz=VN).isoformat(),
        "branch": _git(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "head_commit": _git(["git", "rev-parse", "--short", "HEAD"]),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "scipy": scipy.__version__,
        "numpy": numpy.__version__,
        "ev2gym": _pkg_ver("ev2gym"),
        "alembic": _pkg_ver("alembic"),
        "sqlalchemy": sqlalchemy.__version__,
        "pydantic": pydantic.__version__,
        "auto_trigger_enabled": load_negotiation_config().auto_trigger_enabled,
        "negotiation_config": load_negotiation_config().model_dump(mode="json"),
        "station_id": _load_historical_4port_station_config().station_id,
        "station_fixture": "tests/fixtures/stations/hybrid_4port.yaml",
        "station_config_sha256": experiment_sha256(_load_historical_4port_station_config().model_dump(mode="json")),
        "topology": "hybrid_4port_historical_fixture",
        "database_backend": "postgresql_ephemeral_schema_migrated_alembic_0006",
    }


async def run_full_g4_evaluation(out_dir: Path | None = None) -> dict:
    """Execute the full Gate D evaluation suite and optionally write reproducible JSON + Markdown outputs."""
    cfg = load_negotiation_config()
    provenance = _collect_provenance()
    blind_nl = evaluate_blind_nl_holdout(BLIND_HOLDOUT_PATH)
    ablation = await run_ablation_suite(SCENARIOS, config=cfg)
    demo_1 = await run_integrated_demo_1(cfg=cfg)
    demo_2 = await run_integrated_demo_2(cfg=cfg)
    overhead = await benchmark_live_loop_overhead(iterations=8, cfg=cfg)
    chat_latency = await benchmark_chat_turn_latency(iterations=4, cfg=cfg)

    result = {
        "provenance": provenance,
        "ablation": ablation,
        "blind_nl_holdout": blind_nl,
        "integrated_demos": {
            "demo_1_power_drop": demo_1,
            "demo_2_infeasible_and_stale": demo_2,
        },
        "live_loop_overhead": overhead,
        "chat_turn_latency": chat_latency,
    }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "g4_summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AI-1 Gate D (G4) reproducible evaluation harness.")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "eval" / "results" / "ai1" / "g4_latest",
        help="Output directory for JSON summary (default: eval/results/ai1/g4_latest, gitignored).",
    )
    args = parser.parse_args()
    from eval.vehicle_catalog_fixtures import historical_catalog, historical_tariff
    from src.services.catalog import tariff_fixture, vehicle_catalog_fixture

    with vehicle_catalog_fixture(historical_catalog()), tariff_fixture(historical_tariff()):
        summary = asyncio.run(run_full_g4_evaluation(args.out))
    arms = summary["ablation"]["arms"]
    blind = summary["blind_nl_holdout"]["offline_deterministic_parser"]
    print(f"G4 Evaluation completed -> {args.out / 'g4_summary.json'}")
    print(
        f"Blind NL holdout ({summary['blind_nl_holdout']['sample_size']} cases, sha256={summary['blind_nl_holdout']['dataset_sha256'][:12]}): "
        f"offline={blind['passed']}/{summary['blind_nl_holdout']['sample_size']} ({blind['accuracy']:.1%}), "
        f"live_llm={summary['blind_nl_holdout']['live_configured_llm']['status']}"
    )
    for arm in ("B0", "B1", "B1+", "B2"):
        a = arms[arm]
        print(
            f"  Arm {arm:3s}: resolved={a['conflicts_resolved']}/{a['conflict_scenarios']} | "
            f"OrigSLA={a['cohort_original_sla']['met']}/{a['cohort_original_sla']['denominator']} | "
            f"EffSLA={a['cohort_effective_sla']['met']}/{a['cohort_effective_sla']['denominator']} | "
            f"safety={a['hard_safety_violations']} peer_reg={a['peer_sla_regressions']} privacy={a['privacy_leaks']}"
        )


if __name__ == "__main__":
    main()
