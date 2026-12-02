"""Hotfix V2 showcase through the real app lifespan, incident hook and resident API."""

import asyncio
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from src import main
from src.config import Settings, get_settings
from src.models.charging import Booking, BookingStatus, ChargeMode, ChargeRequest, ConsentScope
from src.models.control import Role
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.services import auth, catalog, control_loop, repository, runtime
from src.services.copilot.negotiation import run_negotiation_baseline
from src.services.copilot.sla_tracker import summarize_dual_sla
from src.services.copilot.snapshot import capture_atomic_snapshot
from src.services.energy import estimate_energy


def _seed_vehicle(
    rt: runtime.StationRuntime,
    *,
    booking_id: str,
    resident_id: str,
    zone: str,
    hours: float,
    target_soc: float,
    soc_now: float,
) -> Booking:
    now = rt.clock()
    repository.upsert_user(
        UserRecord(
            user_id=resident_id,
            email=f"{resident_id}@demo-test.invalid",
            password_hash=None,
            role=Role.RESIDENT,
            display_name=resident_id,
            created_at=now,
        )
    )
    req = ChargeRequest(
        vehicle_model="VF8_NEW_2026",
        soc_now=soc_now,
        soc_target=target_soc,
        arrival_time=None,
        deadline=now + timedelta(hours=hours),
        mode=ChargeMode.WALK_IN,
        zone=zone,
    )
    energy = estimate_energy(catalog.get_vehicle("VF8_NEW_2026"), req.soc_now, req.soc_target, config=rt.config)
    b = Booking(
        booking_id=booking_id,
        resident_id=resident_id,
        request=req,
        status=BookingStatus.CONFIRMED,
        energy=energy,
        max_charge_power_kw=60.0 if zone == "DC" else 11.0,
        consent=ConsentScope(max_start_delay_minutes=24 * 60),
        schedule_version=0,
        created_at=now,
    )
    repository.save_booking(b)
    rt.simulator.upsert_vehicle(runtime.visit_of(b, now))
    return b


async def _evaluate_dual_sla(rt: runtime.StationRuntime, subject_id: str, horizon_limit_minutes: int) -> dict:
    bookings = rt.store.active_bookings()
    deadlines = tuple(b.request.deadline for b in bookings) + tuple(b.initial_request().deadline for b in bookings)
    needed_min = max(1, int((max(deadlines) - rt.simulator.now).total_seconds() // 60) + 1)
    horizon = min(horizon_limit_minutes, max(60, needed_min))
    snap = await capture_atomic_snapshot(rt, horizon_minutes=horizon)
    rollout = await run_negotiation_baseline(snap)
    summarize_dual_sla(rollout.outcomes)
    by_id = {v.booking_id: v for v in rollout.outcomes}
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
        "subject_original_status": subj.original.status.value,
        "subject_effective_status": subj.effective.status.value,
        "peer_outcomes": {
            bid: (p.effective.status.value, round(p.effective.shortfall_kwh or 0.0, 4)) for bid, p in peers.items()
        },
        "hard_safety_violations": hard_violations,
    }


@pytest.fixture
def demo_settings(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SEED_USERS_JSON", "")
    monkeypatch.setenv("CONTROL_LOOP_ENABLED", "true")
    monkeypatch.setenv("SIM_TIME_SCALE", "1")
    monkeypatch.setenv("NEGOTIATION_PROFILE", "demo")
    monkeypatch.setenv("LIVE_STRATEGY", "M3a")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_negotiation_demo_profile_is_validated_and_cache_is_profile_scoped(demo_settings, monkeypatch):
    assert catalog.load_negotiation_config().auto_trigger_enabled
    monkeypatch.delenv("NEGOTIATION_PROFILE")
    get_settings.cache_clear()
    assert not catalog.load_negotiation_config().auto_trigger_enabled
    with pytest.raises(ValidationError, match="negotiation_profile"):
        Settings(negotiation_profile="../negotiation")
    with pytest.raises(ValidationError, match="NEGOTIATION_PROFILE=demo"):
        Settings(app_env="production", negotiation_profile="demo", jwt_secret="x" * 32, llm_provider="local")


@pytest.mark.parametrize("case", ["default", "loop_off", "recovery_failed"])
async def test_startup_leaves_negotiation_hook_off_without_ready_demo(clean_db, demo_settings, monkeypatch, case):
    if case == "default":
        monkeypatch.setenv("NEGOTIATION_PROFILE", "default")
    elif case == "loop_off":
        monkeypatch.setenv("CONTROL_LOOP_ENABLED", "false")
    else:

        async def unavailable(*args, **kwargs):
            raise RuntimeError("test recovery outage")

        monkeypatch.setattr(main, "reconcile_pending_negotiations", unavailable)
    get_settings.cache_clear()
    rt = runtime.get_runtime()
    async with main.lifespan(main.app):
        assert rt.negotiation_hook is None
        if case == "recovery_failed":
            assert rt.negotiation_recovery_blocked


async def test_power_drop_demo_uses_startup_hook_and_explicit_resident_approval(
    client,
    clean_db,
    demo_settings,
    monkeypatch,
):
    start = datetime.fromisoformat("2026-11-23T12:00:00+07:00")
    monkeypatch.setattr(runtime, "_live_clock", lambda _: lambda: start)
    rt = runtime.get_runtime()
    subject = _seed_vehicle(
        rt,
        booking_id="sub-s04",
        resident_id="res-sub-s04",
        zone="AC",
        hours=3.3333333333333335,
        target_soc=80.0,
        soc_now=25.0,
    )
    peer = _seed_vehicle(
        rt,
        booking_id="peer-s04",
        resident_id="res-peer-s04",
        zone="DC",
        hours=1.5,
        target_soc=40.0,
        soc_now=25.0,
    )
    operator = UserRecord(
        user_id="demo-operator",
        email="demo-operator@example.invalid",
        display_name="Demo operator",
        role=Role.OPERATOR,
        created_at=start,
    )
    repository.upsert_user(operator)
    resident = repository.get_user(subject.resident_id)
    assert resident is not None
    resident_headers = {"Authorization": f"Bearer {auth._issue_token(resident)}"}
    operator_headers = {"Authorization": f"Bearer {auth._issue_token(operator)}"}

    await control_loop.on_event(StationEvent(type=EventType.TICK, occurred_at=start), rt)
    async with main.lifespan(main.app):
        assert rt.negotiation_hook is not None and not rt.negotiation_recovery_blocked
        coord = main.app.state.negotiation
        submit = coord.submit_scan
        incident_futures = []

        def observe_submission(*args, **kwargs):
            future, coalesced = submit(*args, **kwargs)
            trigger = kwargs.get("trigger")
            if trigger is not None and trigger.type == EventType.POWER_LIMIT_CHANGED:
                incident_futures.append(future)
            return future, coalesced

        monkeypatch.setattr(coord, "submit_scan", observe_submission)
        ac_share = rt.config.zone_budgets_kw["AC"] / sum(rt.config.zone_budgets_kw.values())
        s9_drop_kw = round(9.405 / ac_share / rt.config.power_conversion_efficiency, 1)
        dropped = await client.post(
            "/api/v1/simulation/incidents",
            headers=operator_headers,
            json={"type": "power_limit_change", "new_power_limit_kw": s9_drop_kw},
        )
        assert dropped.status_code == 202, dropped.text
        assert incident_futures
        await asyncio.wait_for(asyncio.gather(*incident_futures), timeout=60)

        why = await client.post(
            "/api/v1/copilot/why",
            headers=resident_headers,
            json={
                "subject_scope": "booking",
                "topic": "deadline_risk",
                "booking_id": subject.booking_id,
                "at": start.isoformat(),
            },
        )
        assert why.status_code == 200, why.text
        assert why.json()["result"]["reasons"], why.text

        path = "/api/v1/resident/negotiations"
        listed = await client.get(path, headers=resident_headers)
        assert listed.status_code == 200 and len(listed.json()) == 1, listed.text
        observed = listed.json()[0]
        assert observed["status"] == "proposed" and not observed["applied"] and observed["options"]
        assert repository.get_booking(subject.booking_id).request == subject.request

        path = f"{path}/{observed['proposal_id']}"
        inspected = await client.get(path, headers=resident_headers)
        assert inspected.status_code == 200 and inspected.json()["version"] == observed["version"]
        cfg = catalog.load_negotiation_config()
        before = await _evaluate_dual_sla(rt, subject.booking_id, cfg.horizon_limit_minutes)
        chosen = inspected.json()["options"][0]
        applied = await client.post(
            f"{path}/approve",
            headers=resident_headers,
            json={
                "proposal_version": observed["version"],
                "option_id": chosen["option_id"],
                "patch_sha256": chosen["patch_sha256"],
                "confirm": True,
            },
        )
        assert applied.status_code == 200 and applied.json()["applied"], applied.text
        assert applied.json()["original_commitment"] != applied.json()["effective_commitment"]
        saved = repository.get_negotiation_proposal(observed["proposal_id"])
        assert saved is not None and saved.reverification_provenance is not None

        after = await _evaluate_dual_sla(rt, subject.booking_id, cfg.horizon_limit_minutes)
        assert before["subject_original_status"] == after["subject_original_status"] == "missed"
        assert after["subject_effective_status"] == "met"
        assert before["peer_outcomes"] == after["peer_outcomes"]
        assert after["hard_safety_violations"] == 0 and not rt.has_pending_safety()
        for reply in (why, listed, inspected, applied):
            assert all(key not in reply.text for key in (peer.booking_id, peer.resident_id))
