"""API and auth tests for /api/v1/demo/clock* and authoritative station time in chat turn_context (G2-E/F)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from src.api.routes import _turn_context
from src.config import get_settings
from src.llm_chat.tools.copilot import ChatContext
from src.models.api import UserProfile
from src.models.control import Role
from src.services import runtime
from src.services.simulation_clock import SimulationClock

VN = ZoneInfo("Asia/Ho_Chi_Minh")


async def test_demo_clock_requires_demo_enabled_and_auth(client, monkeypatch, clean_db, as_role):
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    as_role(Role.RESIDENT, user_id="res-1")
    assert (await client.get("/api/v1/demo/clock")).status_code == 404
    assert (await client.post("/api/v1/demo/clock/holds", json={"reason": "resident_interaction"})).status_code == 404

    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert (await client.get("/api/v1/demo/clock")).status_code == 404


async def test_demo_clock_hold_lifecycle_ownership_and_no_private_leak(client, monkeypatch, clean_db, as_role):
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")

    # Resident acquires hold -> 200, paused, no-store, no private user IDs in status.
    as_role(Role.RESIDENT, user_id="res-secret-uid")
    res = await client.post("/api/v1/demo/clock/holds", json={"reason": "resident_interaction"})
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    body = res.json()
    res_hold_id = body["hold_id"]
    assert body["clock"]["paused"] is True
    assert body["clock"]["state"] == "paused"
    assert body["clock"]["pause_reason"] == "interaction_freeze"
    assert body["clock"]["active_hold_count"] == 1
    assert "res-secret-uid" not in res.text

    # Spoofed user_id / role in request body is rejected (422).
    spoof = await client.post(
        "/api/v1/demo/clock/holds",
        json={"reason": "resident_interaction", "user_id": "other", "role": "operator"},
    )
    assert spoof.status_code == 422

    # GET /demo/clock returns public-safe status without private user IDs.
    status_res = await client.get("/api/v1/demo/clock")
    assert status_res.status_code == 200
    assert status_res.headers.get("cache-control") == "no-store"
    assert "res-secret-uid" not in status_res.text
    assert status_res.json()["active_hold_count"] == 1

    # Operator acquires second hold -> active_hold_count == 2; cannot renew or release Resident's hold (403).
    as_role(Role.OPERATOR, user_id="op-1")
    op_res = await client.post("/api/v1/demo/clock/holds", json={"reason": "operator_copilot"})
    assert op_res.status_code == 200
    op_hold_id = op_res.json()["hold_id"]
    assert op_res.json()["clock"]["active_hold_count"] == 2

    assert (await client.patch(f"/api/v1/demo/clock/holds/{res_hold_id}", json={})).status_code == 403
    assert (await client.delete(f"/api/v1/demo/clock/holds/{res_hold_id}")).status_code == 403

    # Resident renews and releases own hold -> still paused because Operator hold remains active.
    as_role(Role.RESIDENT, user_id="res-secret-uid")
    renew = await client.patch(f"/api/v1/demo/clock/holds/{res_hold_id}", json={})
    assert renew.status_code == 200 and renew.json()["hold_id"] == res_hold_id
    rel1 = await client.delete(f"/api/v1/demo/clock/holds/{res_hold_id}")
    assert rel1.status_code == 200
    assert rel1.json()["released"] is True
    assert rel1.json()["clock"]["paused"] is True
    assert rel1.json()["clock"]["active_hold_count"] == 1

    # Repeated DELETE is idempotent (released=False, 200); PATCH on missing hold returns 404.
    rel1_again = await client.delete(f"/api/v1/demo/clock/holds/{res_hold_id}")
    assert rel1_again.status_code == 200 and rel1_again.json()["released"] is False
    assert (await client.patch(f"/api/v1/demo/clock/holds/{res_hold_id}", json={})).status_code == 404

    # Operator releases final hold -> clock resumes.
    as_role(Role.OPERATOR, user_id="op-1")
    rel2 = await client.delete(f"/api/v1/demo/clock/holds/{op_hold_id}")
    assert rel2.status_code == 200
    assert rel2.json()["released"] is True
    assert rel2.json()["clock"]["paused"] is False
    assert rel2.json()["clock"]["state"] == "running"
    assert rel2.json()["clock"]["active_hold_count"] == 0


def test_turn_context_uses_authoritative_station_clock(clean_db):
    rt = runtime.get_runtime()
    frozen_time = datetime(2026, 12, 2, 18, 30, tzinfo=VN)
    t = [50.0]
    sim_clock = SimulationClock(origin_station_time=frozen_time, time_scale=60.0, monotonic=lambda: t[0])
    rt.simulation_clock = sim_clock
    rt.clock = sim_clock.now
    hold = sim_clock.acquire_hold(owner_user_id="res-1", owner_role="resident", ttl_seconds=300.0)
    t[0] += 180.0  # 3 real minutes elapsed while frozen (within TTL)

    ctx = ChatContext(
        user=UserProfile(user_id="res-1", role=Role.RESIDENT, display_name="Minh", vehicle_model="VF8_NEW_2026"),
        session="s-clock",
        copilot=None,
    )
    turn = _turn_context(ctx)
    assert turn["now"] == frozen_time.isoformat()
    assert turn["station_now"] == frozen_time.isoformat()
    sim_clock.release_hold(hold.hold_id, owner_user_id="res-1", owner_role="resident")
    t[0] += 1.0  # +1 real sec * 60x = +1 sim min
    assert _turn_context(ctx)["now"] == (frozen_time + timedelta(minutes=1)).isoformat()


async def test_continuous_capability_and_hold_rejected(client, monkeypatch, clean_db, as_role):
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    rt = runtime.get_runtime()
    monkeypatch.setattr(rt, "interaction_mode", "continuous")
    cap = await client.get("/api/v1/demo/capability")
    assert cap.json()["interaction_mode"] == "continuous"
    for role in (Role.RESIDENT, Role.OPERATOR):
        as_role(role, user_id="fixture")
        response = await client.post("/api/v1/demo/clock/holds", json={"reason": "interaction"})
        assert response.status_code == 503
        status = (await client.get("/api/v1/demo/clock")).json()
        assert status["active_hold_count"] == 0
        assert status["paused"] is False
