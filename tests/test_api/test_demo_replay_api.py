"""Tests for POST /api/v1/demo/replay auth, isolation, concurrency, and S9 validation."""

from datetime import UTC, datetime

import pytest

from src.api import demo as demo_api
from src.config import get_settings
from src.models.control import Role
from src.models.identity import UserRecord
from src.services import auth, repository, runtime


def _create_user_headers(user_id: str, email: str, role: Role) -> dict[str, str]:
    record = UserRecord(
        user_id=user_id,
        email=email,
        display_name=f"Test {role.value}",
        role=role,
        created_at=datetime.now(UTC),
    )
    repository.upsert_user(record)
    token = auth._issue_token(record)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def enable_demo(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_demo_replay_requires_opt_in_and_never_runs_in_production(client, clean_db, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "prod-test-secret-with-enough-length-32chars")
    get_settings.cache_clear()
    operator_headers = _create_user_headers("op-demo-off", "op-off@example.invalid", Role.OPERATOR)
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    get_settings.cache_clear()

    disabled = await client.post(
        "/api/v1/demo/replay", headers=operator_headers, json={"scenario_id": "hybrid_evening"}
    )
    assert disabled.status_code == 404

    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    get_settings.cache_clear()

    prod_blocked = await client.post(
        "/api/v1/demo/replay", headers=operator_headers, json={"scenario_id": "hybrid_evening"}
    )
    assert prod_blocked.status_code == 404
    get_settings.cache_clear()


async def test_demo_replay_enforces_operator_auth_and_rejects_resident(client, clean_db, enable_demo):
    unauth = await client.post("/api/v1/demo/replay", json={"scenario_id": "hybrid_evening"})
    assert unauth.status_code == 401

    resident_headers = _create_user_headers("res-demo-1", "res1@example.invalid", Role.RESIDENT)
    forbidden = await client.post(
        "/api/v1/demo/replay", headers=resident_headers, json={"scenario_id": "hybrid_evening"}
    )
    assert forbidden.status_code == 403


async def test_demo_replay_validates_s9_incidents_urgent_and_hero(client, clean_db, enable_demo):
    operator_headers = _create_user_headers("op-demo-val", "op-val@example.invalid", Role.OPERATOR)

    # Unknown connector in S9
    bad_conn = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={
            "scenario_id": "hybrid_evening",
            "incidents": [{"at_minute": 100, "type": "connector_fault", "connector_id": "DC-99-9"}],
        },
    )
    assert bad_conn.status_code == 422

    # Grid limit > S9 260 kW
    bad_limit = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={
            "scenario_id": "hybrid_evening",
            "incidents": [{"at_minute": 100, "type": "power_limit_change", "new_power_limit_kw": 300}],
        },
    )
    assert bad_limit.status_code == 422

    # Duplicate incident key
    dup_inc = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={
            "scenario_id": "hybrid_evening",
            "incidents": [
                {"at_minute": 100, "type": "connector_fault", "connector_id": "DC-01-2"},
                {"at_minute": 100, "type": "connector_restored", "connector_id": "DC-01-2"},
            ],
        },
    )
    assert dup_inc.status_code == 422

    # Duplicate or out-of-range urgent_minutes
    bad_urgent = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={"scenario_id": "hybrid_evening", "urgent_minutes": [200, 200]},
    )
    assert bad_urgent.status_code == 422

    bad_hero = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={
            "scenario_id": "hybrid_evening",
            "hero_override": {
                "display_name": "Invalid",
                "vehicle_model": "VF8_NEW_2026",
                "zone": "AC",
                "soc_now": 85,
                "soc_target": 50,
                "arrival_minute": 100,
                "deadline_minute": 200,
            },
        },
    )
    assert bad_hero.status_code == 422


async def test_demo_replay_returns_429_when_busy(client, clean_db, enable_demo):
    operator_headers = _create_user_headers("op-demo-busy", "op-busy@example.invalid", Role.OPERATOR)
    acquired = demo_api._run_slot.acquire(blocking=False)
    assert acquired
    try:
        busy = await client.post(
            "/api/v1/demo/replay",
            headers=operator_headers,
            json={"scenario_id": "hybrid_evening"},
        )
        assert busy.status_code == 429
        assert busy.headers.get("Retry-After") == "2"
    finally:
        demo_api._run_slot.release()


async def test_demo_replay_200_recomputes_battle_without_mutating_live_station_or_db(client, clean_db, enable_demo):
    operator_headers = _create_user_headers("op-demo-ok", "op-ok@example.invalid", Role.OPERATOR)
    rt = runtime.get_runtime()
    live_before = rt.simulator.state().model_copy(deep=True)
    db_bookings_before = repository.list_bookings()

    response = await client.post(
        "/api/v1/demo/replay",
        headers=operator_headers,
        json={
            "scenario_id": "hybrid_evening",
            "seed": 42,
            "revision": 3,
            "incidents": [
                {"at_minute": 420, "type": "power_limit_change", "new_power_limit_kw": 150.0},
                {"at_minute": 480, "type": "connector_fault", "connector_id": "DC-01-2"},
                {"at_minute": 540, "type": "power_limit_change", "new_power_limit_kw": 260.0},
                {"at_minute": 600, "type": "connector_restored", "connector_id": "DC-01-2"},
            ],
            "urgent_minutes": [450],
            "hero_override": {
                "display_name": "Hero Clone",
                "vehicle_model": "VF8_NEW_2026",
                "zone": "AC",
                "soc_now": 45,
                "soc_target": 85,
                "arrival_minute": 480,
                "deadline_minute": 1110,
                "source_booking_id": "CP-SRC-42",
                "consent_max_delay_minutes": 120,
                "allow_power_reduction": True,
                "emergency_curtailment": True,
            },
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers.get("Cache-Control") == "no-store"

    payload = response.json()
    assert payload["scenarioId"] == "hybrid_evening"
    assert payload["revision"] == 3
    assert payload["seed"] == 42
    assert payload["hero"]["source_booking_id"] == "CP-SRC-42"

    left = payload["left"]
    right = payload["right"]
    assert left["schemaVersion"] == right["schemaVersion"] == "2"
    assert left["provenance"]["policyId"] == "B0"
    assert right["provenance"]["policyId"] == "M3a"
    assert left["provenance"]["workloadHash"] == right["provenance"]["workloadHash"]
    assert left["provenance"]["incidents"] == {"planned": 4, "applied": 4, "skipped": 0}
    assert right["provenance"]["incidents"] == {"planned": 4, "applied": 4, "skipped": 0}
    assert len(left["frames"]) == len(right["frames"]) == 1441
    assert right["frames"][0]["sourceKind"] == "recomputed_replay"
    assert right["frames"][420]["gridInputLimitKw"] == 150.0
    assert right["frames"][-1]["cumulativeCostVnd"] == right["finalKpis"]["energyCostVnd"]

    # Live runtime và DB không bị đụng chạm bởi replay
    assert rt.simulator.state().connectors == live_before.connectors
    assert len(rt.store.active_bookings()) == 0
    assert repository.list_bookings() == db_bookings_before
