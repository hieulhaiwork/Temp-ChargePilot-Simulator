import json

from httpx import ASGITransport, AsyncClient

from src.config import get_settings
from src.main import app
from src.services import auth, repository

PATH = "/api/v1/demo/operator/session"
ORIGIN = {"Origin": "http://localhost:3000"}


async def test_local_operator_disabled_on_regular_and_production_backends(client, clean_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "local_operator_bootstrap", True)
    monkeypatch.delenv("CHARGEPILOT_DEMO_ENABLED", raising=False)
    for production in (False, True):
        if production:
            monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
            monkeypatch.setattr(settings, "app_env", "production")
        assert (await client.get("/api/v1/demo/capability")).status_code == 404
        assert (await client.post(PATH, json={}, headers=ORIGIN)).status_code == 404


async def test_local_operator_requires_trusted_origin_and_resident_real_credentials(clean_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "app_host", "127.0.0.1")
    monkeypatch.setattr(settings, "local_operator_bootstrap", True)
    monkeypatch.setattr(settings, "cors_origins", "http://localhost:3000,https://public.example")
    monkeypatch.setattr(
        settings,
        "seed_users_json",
        json.dumps([{"email": "resident@example.invalid", "password": "test-secret-resident", "display_name": "Minh"}]),
    )
    auth.ensure_seed_users()
    auth.ensure_local_operator()
    direct = ASGITransport(app=app, client=("127.0.0.1", 50000))
    remote = ASGITransport(app=app, client=("203.0.113.8", 50000))
    async with AsyncClient(transport=remote, base_url="http://localhost:8000") as client:
        assert (await client.post(PATH, json={}, headers=ORIGIN)).status_code == 403
    async with AsyncClient(transport=direct, base_url="http://public.example") as client:
        assert (await client.post(PATH, json={}, headers=ORIGIN)).status_code == 403

    async with AsyncClient(transport=direct, base_url="http://localhost:8000") as client:
        for headers in (
            {},
            {**ORIGIN, "Forwarded": "for=127.0.0.1"},
            {**ORIGIN, "X-Forwarded-For": "127.0.0.1"},
            {"Origin": "https://public.example"},
        ):
            assert (await client.post(PATH, json={}, headers=headers)).status_code == 403
        monkeypatch.setattr(settings, "app_host", "0.0.0.0")
        assert (await client.post(PATH, json={}, headers=ORIGIN)).status_code == 404
        monkeypatch.setattr(settings, "app_host", "127.0.0.1")
        assert (
            await client.get("/api/v1/demo/personas", params={"role": "resident"}, headers=ORIGIN)
        ).status_code == 404
        assert (
            await client.post(
                "/api/v1/demo/session", json={"persona_id": "resident-minh", "role": "resident"}, headers=ORIGIN
            )
        ).status_code == 404
        assert (await client.post(PATH, json={"role": "resident"}, headers=ORIGIN)).status_code == 422
        op = await client.post(PATH, json={}, headers=ORIGIN)
        res = await client.post(
            "/api/v1/auth/login", json={"email": "resident@example.invalid", "password": "test-secret-resident"}
        )
        assert (op.status_code, res.status_code) == (200, 200)
        assert op.headers["Cache-Control"] == "no-store"
        resident = res.json()
        stored = repository.get_user(resident["user_id"])
        assert stored is not None and stored.password_hash is not None
        op_headers = {**ORIGIN, "Authorization": f"Bearer {op.json()['access_token']}"}
        res_headers = {"Authorization": f"Bearer {resident['access_token']}"}
        assert (
            await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {op.json()['access_token']}"})
        ).status_code == 401
        assert (await client.get("/api/v1/resident/profile", headers=op_headers)).status_code == 403
        assert (await client.get("/api/v1/operator/station", headers=res_headers)).status_code == 403
        updated = await client.put(
            "/api/v1/resident/profile", json={"display_name": "Minh - đã chỉnh"}, headers=res_headers
        )
        assert updated.status_code == 200
        auth.ensure_seed_users()
        after = repository.get_user(resident["user_id"])
        assert after.display_name == "Minh - đã chỉnh" and after.password_hash == stored.password_hash
