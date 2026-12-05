"""Real pinned PostgreSQL, credential auth and owner-bound booking contracts."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.config import get_settings
from src.db.session import get_engine
from src.services import auth, charging_service, repository, runtime
from src.services.errors import DomainError
from tests.factories import NOW


async def test_owned_vehicle_lifecycle_and_booking_isolation(product_vehicle_catalog, client, monkeypatch):
    claim, _ = product_vehicle_catalog
    monkeypatch.setattr(runtime, "_live_clock", lambda _config: lambda: NOW)
    runtime.reset_runtime()
    monkeypatch.setattr(
        get_settings(),
        "seed_users_json",
        json.dumps(
            [
                {"email": "a@example.invalid", "password": "secret-resident-a", "vehicle_model": "VF3"},
                {"email": "b@example.invalid", "password": "secret-resident-b", "vehicle_model": "VF3"},
            ]
        ),
    )
    try:
        assert auth.ensure_seed_users(strict=True, require_catalog=True) == 2

        async def login(email, password):
            reply = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
            assert reply.status_code == 200, reply.text
            return {"Authorization": "Bearer " + reply.json()["access_token"]}, reply.json()["user_id"]

        a, aid = await login("a@example.invalid", "secret-resident-a")
        b, bid = await login("b@example.invalid", "secret-resident-b")
        path = "/api/v1/resident/vehicles"
        car = (await client.get(path, headers=a)).json()[0]
        foreign = (await client.get(path, headers=b)).json()[0]
        assert car["vehicle_id"] != foreign["vehicle_id"]
        assert car["is_default"] and foreign["is_default"]
        assert (
            await client.patch(f"{path}/{foreign['vehicle_id']}", json={"nickname": "stolen"}, headers=a)
        ).status_code == 404
        assert (await client.delete(f"{path}/{foreign['vehicle_id']}", headers=a)).status_code == 404
        second = await client.post(
            path, headers=a, json={"vehicle_model": "VF3", "nickname": "Xe thứ hai", "is_default": True}
        )
        assert second.status_code == 201, second.text
        second_id = second.json()["vehicle_id"]
        cars = (await client.get(path, headers=a)).json()
        assert sum(c["is_default"] for c in cars) == 1
        assert (await client.get("/api/v1/auth/me", headers=a)).json()["default_vehicle_id"] == second_id
        assert (
            await client.put("/api/v1/resident/profile", headers=a, json={"vehicle_model": "VF8_NEW_2026"})
        ).status_code == 409
        req = {
            "vehicle_model": "VF3",
            "soc_now": 20,
            "soc_target": 35,
            "deadline": (NOW + timedelta(hours=4)).isoformat(),
            "mode": "walk_in",
            "zone": "AC",
        }
        quote_path = "/api/v1/resident/quotes"
        book_path = "/api/v1/resident/bookings"
        for endpoint in (quote_path, book_path):
            assert (await client.post(endpoint, headers=a, json=req)).status_code == 409
            assert (
                await client.post(endpoint, headers=a, json={**req, "owned_vehicle_id": foreign["vehicle_id"]})
            ).status_code == 404
            assert (
                await client.post(
                    endpoint, headers=a, json={**req, "owned_vehicle_id": second_id, "vehicle_model": "VF8_NEW_2026"}
                )
            ).status_code == 409
        from src.models.charging import ChargeRequest

        with pytest.raises(DomainError, match="chọn đúng một xe"):
            charging_service.resolve_owned_request(ChargeRequest.model_validate(req), aid)
        req["owned_vehicle_id"] = second_id
        quote = await client.post(quote_path, headers=a, json=req)
        assert quote.status_code == 200, quote.text
        assert quote.json()["owned_vehicle_id"] == second_id
        booking = await client.post(book_path, headers=a, json=req)
        assert booking.status_code == 201, booking.text
        book_id = booking.json()["booking_id"]
        assert booking.json()["request"]["owned_vehicle_id"] == second_id
        assert repository.get_booking(book_id).vehicle_pin == claim.snapshot.pin("VF3")
        with pytest.raises(IntegrityError) as exc, get_engine().begin() as conn:
            conn.execute(
                text("UPDATE bookings SET owned_vehicle_id=:foreign WHERE booking_id=:id"),
                {"foreign": foreign["vehicle_id"], "id": book_id},
            )
        assert exc.value.orig.sqlstate == "23503"
        assert (await client.delete(f"{path}/{second_id}", headers=a)).status_code == 409
        assert (await client.delete(f"{book_path}/{book_id}", headers=b)).status_code == 404
        assert (await client.delete(f"{book_path}/{book_id}", headers=a)).status_code == 204
        assert (await client.delete(f"{path}/{second_id}", headers=a)).status_code == 204
        assert (await client.post(quote_path, headers=a, json=req)).status_code == 404
        assert repository.get_booking(book_id).request.owned_vehicle_id == second_id
        assert (await client.get(path, headers=b)).json()[0]["vehicle_id"] == foreign["vehicle_id"]
        assert aid != bid
    finally:
        runtime.reset_runtime()


def test_seed_is_atomic_create_only_and_never_resurrects(product_vehicle_catalog, monkeypatch):
    settings = get_settings()
    record = {
        "email": "a@example.invalid",
        "password": "secret-resident-a",
        "vehicle_model": "VF3",
        "display_name": "Initial",
    }
    monkeypatch.setattr(
        settings,
        "seed_users_json",
        json.dumps([record, {**record, "email": "b@example.invalid", "vehicle_model": "nonexistent"}]),
    )
    with pytest.raises(ValueError):
        auth.ensure_seed_users(strict=True, require_catalog=True)
    assert repository.get_user_by_email(record["email"]) is None
    monkeypatch.setattr(settings, "seed_users_json", json.dumps([record]))
    auth.ensure_seed_users(strict=True, require_catalog=True)
    user = repository.get_user_by_email(record["email"])
    cars = repository.list_owned_vehicles(user.user_id)
    repository.update_profile_fields(user.user_id, {"display_name": "Changed"})
    monkeypatch.setattr(
        settings,
        "seed_users_json",
        json.dumps([{**record, "password": "changed-password", "display_name": "Overwrite"}]),
    )
    auth.ensure_seed_users(strict=True, require_catalog=True)
    updated = repository.get_user(user.user_id)
    assert updated.password_hash == user.password_hash and updated.display_name == "Changed"
    assert repository.list_owned_vehicles(user.user_id) == cars
    repository.anonymize_user(user.user_id, NOW)
    auth.ensure_seed_users(strict=True, require_catalog=True)
    assert repository.get_user(user.user_id).deleted_at is not None
    assert repository.get_user_by_email(record["email"]) is None
    assert repository.list_owned_vehicles(user.user_id) == []


@pytest.mark.parametrize("strict", [True, False])
def test_new_account_password_minimum_six(product_vehicle_catalog, monkeypatch, strict):
    settings = get_settings()
    resident = {"email": "six-resident@example.invalid", "password": "aBc123", "role": "resident"}
    operator = {"email": "six-operator@example.invalid", "password": "123456", "role": "operator"}
    monkeypatch.setattr(settings, "seed_users_json", json.dumps([resident, {**operator, "password": "12345"}]))
    if strict:
        with pytest.raises(ValueError):
            auth.ensure_seed_users(strict=strict, require_catalog=True)
    else:
        assert auth.ensure_seed_users(strict=strict, require_catalog=True) == 0
    assert repository.get_user_by_email(resident["email"]) is None
    assert repository.get_user_by_email(operator["email"]) is None

    monkeypatch.setattr(settings, "seed_users_json", json.dumps([resident, operator]))
    assert auth.ensure_seed_users(strict=strict, require_catalog=True) == 2
    assert auth.authenticate(resident["email"], resident["password"]).role.value == "resident"
    assert auth.authenticate(operator["email"], operator["password"]).role.value == "operator"
