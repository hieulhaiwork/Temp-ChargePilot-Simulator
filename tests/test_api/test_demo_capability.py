from httpx import ASGITransport, AsyncClient

from src.config import get_settings
from src.main import app
from src.services import auth, repository


async def test_personas_are_disabled_on_regular_and_production_backends(client, clean_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    payload = {"persona_id": "operator-an", "role": "operator"}
    for production in (False, True):
        if production:
            monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
            monkeypatch.setattr(settings, "app_env", "production")
        assert (await client.get("/api/v1/demo/capability")).status_code == 404
        assert (await client.get("/api/v1/demo/personas", params={"role": "operator"})).status_code == 404
        assert (await client.post("/api/v1/demo/session", json=payload)).status_code == 404


async def test_personas_require_local_boundary_and_preserve_user_ownership(clean_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "cors_origins", "http://localhost:3000,https://public.example")
    auth.ensure_demo_personas()

    direct = ASGITransport(app=app, client=("127.0.0.1", 50000))
    remote = ASGITransport(app=app, client=("203.0.113.8", 50000))
    payload = {"persona_id": "operator-an", "role": "operator"}
    async with AsyncClient(transport=remote, base_url="http://localhost:8000") as client:
        assert (await client.post("/api/v1/demo/session", json=payload)).status_code == 403
    async with AsyncClient(transport=direct, base_url="http://public.example") as client:
        assert (await client.post("/api/v1/demo/session", json=payload)).status_code == 403

    async with AsyncClient(transport=direct, base_url="http://localhost:8000") as client:
        for headers in (
            {"Forwarded": "for=127.0.0.1"},
            {"X-Forwarded-For": "127.0.0.1"},
            {"Origin": "https://public.example"},
        ):
            blocked = await client.post("/api/v1/demo/session", json=payload, headers=headers)
            assert blocked.status_code == 403

        monkeypatch.setattr(settings, "app_host", "0.0.0.0")
        assert (await client.post("/api/v1/demo/session", json=payload)).status_code == 404
        monkeypatch.setattr(settings, "app_host", "127.0.0.1")

        origin = {"Origin": "http://localhost:3000"}
        catalog = await client.get("/api/v1/demo/personas", params={"role": "resident"}, headers=origin)
        assert catalog.status_code == 200
        assert catalog.headers["Cache-Control"] == "no-store"
        assert {item["role"] for item in catalog.json()} == {"resident"}
        assert set(catalog.json()[0]) == {"persona_id", "display_name", "role", "vehicle_model", "default_soc_target"}
        mismatched = await client.post("/api/v1/demo/session", json={**payload, "role": "resident"}, headers=origin)
        assert mismatched.status_code == 403
        unknown = await client.post("/api/v1/demo/session", json={**payload, "persona_id": "unknown"}, headers=origin)
        assert unknown.status_code == 404

        op = await client.post("/api/v1/demo/session", json=payload, headers=origin)
        res = await client.post(
            "/api/v1/demo/session", json={"persona_id": "resident-minh", "role": "resident"}, headers=origin
        )
        assert (op.status_code, res.status_code) == (200, 200)
        assert op.headers["Cache-Control"] == "no-store"
        resident = res.json()
        assert resident["user_id"] == "demo-resident-minh"
        stored = repository.get_user(resident["user_id"])
        assert stored is not None and stored.password_hash is None and stored.vehicle_model == "VF3"
        op_headers = {"Authorization": f"Bearer {op.json()['access_token']}"}
        res_headers = {"Authorization": f"Bearer {resident['access_token']}"}
        assert (await client.get("/api/v1/resident/profile", headers=op_headers)).status_code == 403
        assert (await client.get("/api/v1/operator/station", headers=res_headers)).status_code == 403
        updated = await client.put(
            "/api/v1/resident/profile", json={"display_name": "Minh - đã chỉnh"}, headers=res_headers
        )
        assert updated.status_code == 200
        auth.ensure_demo_personas()
        assert repository.get_user(resident["user_id"]).display_name == "Minh - đã chỉnh"
