"""Focused integration & contract tests for Product Finalization G4 Battle Mode (POST /api/v1/demo/battle)."""

from dataclasses import replace
from datetime import datetime, timedelta
from shutil import copytree
from zoneinfo import ZoneInfo

import yaml

from src.api import demo as demo_api
from src.config import get_settings
from src.models.charging import ChargeRequest
from src.models.control import Role
from src.optimizer import registry
from src.services import battle_service, catalog, charging_service, realtime, repository, runtime

VN = ZoneInfo("Asia/Ho_Chi_Minh")


def _write_short_battle_scenario(
    config_root, scenario_id: str = "short_power_drop", *, duration_hours: int = 2
) -> None:
    payload = {
        "scenario_id": scenario_id,
        "station_profile": "hybrid_9port",
        "purpose": "battle",
        "name": "Kịch bản Battle ngắn 2 giờ",
        "description": "4 xe nền, sụt nguồn ở phút 30 để kiểm chứng Battle thật.",
        "start_time": "18:00:00",
        "duration_hours": duration_hours,
        "power_limit_kw": catalog.load_station_config("hybrid_9port").grid_input_limit_kw,
        "n_vehicles": 4,
        "seed": 77,
        "session_source": "synthetic",
        "incidents": [
            {"at_minute": 30, "type": "power_limit_change", "new_power_limit_kw": 150.0},
        ],
    }
    path = config_root / "scenarios" / "hybrid_9port" / "battle" / f"{scenario_id}.yaml"
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")


async def test_battle_auth_demo_gate_catalog_and_policy_validation(client, monkeypatch, clean_db, as_role, tmp_path):
    # Demo gate off -> 404
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    as_role(Role.OPERATOR, user_id="op-1")
    req = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}
    assert (await client.post("/api/v1/demo/battle", json=req)).status_code == 404

    # Production env -> 404 even with demo flag
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert (await client.post("/api/v1/demo/battle", json=req)).status_code == 404
    monkeypatch.setattr(get_settings(), "app_env", "test")

    # Resident role -> 403 (Operator-only)
    as_role(Role.RESIDENT, user_id="res-1")
    assert (await client.post("/api/v1/demo/battle", json=req)).status_code == 403

    # Operator validation errors
    as_role(Role.OPERATOR, user_id="op-1")
    # Same policy -> 422
    assert (
        await client.post(
            "/api/v1/demo/battle",
            json={"scenario_id": "hybrid_evening", "left_policy_id": "M3a", "right_policy_id": "M3a"},
        )
    ).status_code == 422
    # Forbidden extra override fields -> 422
    assert (
        await client.post(
            "/api/v1/demo/battle",
            json={**req, "seed": 999, "hero_override": None},
        )
    ).status_code == 422
    # Unknown policy -> 422
    assert (
        await client.post(
            "/api/v1/demo/battle",
            json={"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "UNKNOWN_POLICY"},
        )
    ).status_code == 422
    # Unknown scenario -> 404
    assert (
        await client.post(
            "/api/v1/demo/battle",
            json={"scenario_id": "missing_scenario", "left_policy_id": "B0", "right_policy_id": "M3a"},
        )
    ).status_code == 404
    # Interactive scenario (typical_day) is rejected as a Battle scenario -> 404
    assert (
        await client.post(
            "/api/v1/demo/battle",
            json={"scenario_id": "typical_day", "left_policy_id": "B0", "right_policy_id": "M3a"},
        )
    ).status_code == 404

    # Dynamic catalog discovery: adding a new valid Battle YAML makes it visible on GET /simulation/scenarios
    root = copytree(catalog.CONFIG_DIR, tmp_path / "config")
    _write_short_battle_scenario(root, "custom_battle_2h")
    monkeypatch.setattr(catalog, "CONFIG_DIR", root)
    sc_res = await client.get("/api/v1/simulation/scenarios")
    assert sc_res.status_code == 200
    scenario_ids = [item["scenario_id"] for item in sc_res.json()]
    assert "custom_battle_2h" in scenario_ids
    assert "typical_day" not in scenario_ids


async def test_battle_real_computation_dynamic_policies_fair_hashes_incidents_and_live_isolation(
    client, monkeypatch, clean_db, as_role, tmp_path
):
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    root = copytree(catalog.CONFIG_DIR, tmp_path / "config")
    _write_short_battle_scenario(root, "short_power_drop", duration_hours=2)
    monkeypatch.setattr(catalog, "CONFIG_DIR", root)

    # Seed a Live resident booking and verify Battle does NOT touch Live DB, Live WS, Live clock, or Live policy.
    rt = runtime.get_runtime()
    live_now = rt.simulator.now
    repository.upsert_user(
        repository.UserRecord(
            user_id="res-live-1",
            email="res-live-1@test.local",
            password_hash="x",
            role=Role.RESIDENT,
            display_name="Resident Live",
            vehicle_model="VF8_NEW_2026",
            created_at=live_now,
        )
    )
    live_booking = await charging_service.book(
        ChargeRequest(
            mode="walk_in",
            vehicle_model="VF8_NEW_2026",
            zone="AC",
            soc_now=35,
            soc_target=80,
            deadline=live_now + timedelta(hours=5),
        ),
        resident_id="res-live-1",
    )
    live_policy_before = runtime.primary_policy_id()
    bookings_before = [b.booking_id for b in repository.list_bookings()]
    events_before = len(repository.list_events())
    decisions_before = len(repository.list_decisions())
    approvals_before = len(repository.list_approvals())
    clock_before = rt.clock_status()

    ws_broadcasts: list[object] = []

    async def spy_broadcast(*args, **kwargs):
        ws_broadcasts.append((args, kwargs))

    monkeypatch.setattr(realtime, "broadcast", spy_broadcast)

    # Register a dynamic policy in registry (non-B0/M3a pair: M2b vs custom-battle-policy)
    custom_policy = replace(registry.policy_spec("M3b"), id="custom-battle-policy", version="test-v2")
    registry.register_policy(custom_policy)
    try:
        as_role(Role.OPERATOR, user_id="op-battle")
        # Verify policies endpoint dynamically exposes custom policy
        pol_res = await client.get("/api/v1/simulation/policies")
        assert pol_res.status_code == 200
        assert any(p["policy_id"] == "custom-battle-policy" and p["version"] == "test-v2" for p in pol_res.json())

        # Execute real Battle (no runner mocking)
        res = await client.post(
            "/api/v1/demo/battle",
            json={
                "scenario_id": "short_power_drop",
                "left_policy_id": "M2b",
                "right_policy_id": "custom-battle-policy",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("cache-control") == "no-store"
        body = res.json()

        assert body["sourceKind"] == "battle"
        assert body["stationProfileId"] == "hybrid_9port"
        assert body["scenarioId"] == "short_power_drop"
        assert body["seed"] == 77
        assert body["horizonMinutes"] == 120

        left, right = body["left"], body["right"]
        lp, rp = left["provenance"], right["provenance"]
        assert lp["policyId"] == "M2b" and rp["policyId"] == "custom-battle-policy"
        assert rp["policyVersion"] == "test-v2"
        assert lp["runId"] != rp["runId"]

        # AC04: Fair comparison — identical shared inputs and hashes
        for key in (
            "profileId",
            "scenarioId",
            "seed",
            "scenarioHash",
            "workloadHash",
            "stationConfigHash",
            "tariffHash",
            "horizonMinutes",
        ):
            assert lp[key] == rp[key], f"Mismatch on {key}"
        assert lp["incidents"] == rp["incidents"] == {"planned": 1, "applied": 1, "skipped": 0}

        # AC06 & AC07: Real 121-frame traces with scheduled incident at minute 30 on both sides
        assert len(left["frames"]) == 121 and len(right["frames"]) == 121
        assert left["frames"][0]["sourceKind"] == "battle" and right["frames"][0]["sourceKind"] == "battle"
        assert left["frames"][30]["gridInputLimitKw"] == 150.0
        assert right["frames"][30]["gridInputLimitKw"] == 150.0
        assert any(ev["type"] == "power_limit_changed" for ev in left["frames"][30]["events"])
        assert any(ev["type"] == "power_limit_changed" for ev in right["frames"][30]["events"])
        # No hero or Live resident booking leaked into Battle workload
        left_booking_ids = {v["bookingId"] for f in left["frames"] for v in f["vehicles"]}
        assert live_booking.booking_id not in left_booking_ids
        assert "demo-hero" not in left_booking_ids
        assert left["heroBookingId"] is None and right["heroBookingId"] is None

        # AC05: Complete Primary Live Runtime isolation
        assert [b.booking_id for b in repository.list_bookings()] == bookings_before
        assert len(repository.list_events()) == events_before
        assert len(repository.list_decisions()) == decisions_before
        assert len(repository.list_approvals()) == approvals_before
        assert runtime.primary_policy_id() == live_policy_before
        assert ws_broadcasts == []
        clock_after = rt.clock_status()
        assert clock_after.active_hold_count == clock_before.active_hold_count == 0
        assert clock_after.paused is False
    finally:
        registry.unregister_policy(custom_policy.id)


async def test_battle_concurrent_slot_returns_429_and_recovers_after_failure(client, monkeypatch, clean_db, as_role):
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    as_role(Role.OPERATOR, user_id="op-1")
    req = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}

    # Busy compute slot -> 429 with Retry-After
    assert demo_api._run_slot.acquire(blocking=False)
    try:
        busy_res = await client.post("/api/v1/demo/battle", json=req)
        assert busy_res.status_code == 429
        assert busy_res.headers.get("retry-after") == "2"
    finally:
        demo_api._run_slot.release()

    # Failure during execution releases compute slot cleanly
    def boom(*_args, **_kwargs):
        raise ValueError("injected battle failure")

    monkeypatch.setattr(battle_service, "run_battle", boom)
    monkeypatch.setattr(demo_api, "run_battle", boom)
    err_res = await client.post("/api/v1/demo/battle", json=req)
    assert err_res.status_code == 422
    assert demo_api._run_slot.acquire(blocking=False) is True
    demo_api._run_slot.release()
    assert datetime(2026, 12, 3, tzinfo=VN)  # sanity tz import
