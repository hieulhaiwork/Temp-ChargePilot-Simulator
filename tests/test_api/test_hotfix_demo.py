"""Hotfix V2 showcase through the real app lifespan, incident hook and resident API."""

import asyncio
from datetime import datetime

import pytest
from pydantic import ValidationError

from eval.ai1.run_g4_eval import SCENARIOS, _evaluate_post_state_kpis, _seed_booking
from src import main
from src.config import Settings, get_settings
from src.models.control import Role
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.services import auth, catalog, control_loop, repository, runtime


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
    spec = SCENARIOS[3]
    start = datetime.fromisoformat(spec.start_iso)
    monkeypatch.setattr(runtime, "_live_clock", lambda _: lambda: start)
    rt = runtime.get_runtime()
    subject, peer = [_seed_booking(rt, vehicle) for vehicle in spec.vehicles]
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
        dropped = await client.post(
            "/api/v1/simulation/incidents", headers=operator_headers, json=spec.incident.model_dump(mode="json")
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
        before = await _evaluate_post_state_kpis(rt, subject.booking_id, cfg)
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

        after = await _evaluate_post_state_kpis(rt, subject.booking_id, cfg)
        assert before["subject_original_status"] == after["subject_original_status"] == "missed"
        assert after["subject_effective_status"] == "met"
        assert before["peer_outcomes"] == after["peer_outcomes"]
        assert after["hard_safety_violations"] == 0 and not rt.has_pending_safety()
        for reply in (why, listed, inspected, applied):
            assert all(key not in reply.text for key in (peer.booking_id, peer.resident_id))
