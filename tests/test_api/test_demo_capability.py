from src.config import get_settings
from src.models.control import Role
from src.services import runtime
from tests.test_api.test_demo_replay_api import _create_user_headers
from tests.test_api.test_demo_replay_api import enable_demo as enable_demo


async def test_demo_capability_and_incident_are_disabled_on_regular_or_production_backend(
    client, clean_db, monkeypatch
):
    monkeypatch.setenv("JWT_SECRET", "isolated-capability-test-key-at-least-32")
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    get_settings.cache_clear()
    operator = _create_user_headers("op-capability", "op-capability@example.invalid", Role.OPERATOR)
    station = runtime.get_runtime().simulator
    body = {"type": "power_limit_change", "new_power_limit_kw": 40}
    try:
        for production in (False, True):
            if production:
                monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
                monkeypatch.setenv("APP_ENV", "production")
                monkeypatch.setenv("LLM_PROVIDER", "local")
                get_settings.cache_clear()
            assert (await client.get("/api/v1/demo/capability")).status_code == 404
            assert (await client.post("/api/v1/demo/incidents", headers=operator, json=body)).status_code == 404
            assert (
                await client.post(
                    "/api/v1/demo/login", json={"email": "op@example.invalid", "password": "not-a-secret"}
                )
            ).status_code == 404
            assert station.state().available_power_kw == 260
    finally:
        get_settings.cache_clear()


async def test_only_operator_on_enabled_backend_can_mutate_demo_live_station(client, clean_db, request):
    request.getfixturevalue("enable_demo")
    resident = _create_user_headers("res-inc", "res-inc@example.invalid", Role.RESIDENT)
    operator = _create_user_headers("op-inc", "op-inc@example.invalid", Role.OPERATOR)
    capability = await client.get("/api/v1/demo/capability")
    assert capability.json() == {"protocol": "chargepilot-demo-v1", "live_profile": "hybrid_9port"}
    assert capability.headers["Cache-Control"] == "no-store"
    body = {"type": "power_limit_change", "new_power_limit_kw": 40}
    assert (await client.post("/api/v1/demo/incidents", json=body)).status_code == 401
    assert (await client.post("/api/v1/demo/incidents", headers=resident, json=body)).status_code == 403
    assert (
        await client.post("/api/v1/demo/incidents", headers=operator, json={**body, "new_power_limit_kw": 261})
    ).status_code == 422
    assert runtime.get_runtime().simulator.state().available_power_kw == 260
    assert (await client.post("/api/v1/demo/incidents", headers=operator, json=body)).status_code == 202
    assert runtime.get_runtime().simulator.state().available_power_kw == 40
