"""G8.4: local Kiosk transport, real PostgreSQL receipts and guarded co-existence."""

import asyncio
import secrets
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from src.db import mappers
from src.db.session import make_engine
from src.guard import approval
from src.main import app, lifespan
from src.models.charging import BookingSource, ChargeRequest, ConsentScope, ServiceClass
from src.models.control import ApprovalStatus, Command, CommandSource, CommandType, Role
from src.models.events import EventType, StationEvent
from src.models.identity import UserRecord
from src.models.simulation import Incident, IncidentType
from src.services import (
    admission,
    charging_service,
    control_loop,
    guest_service,
    repository,
    runtime,
    simulation_service,
    station_service,
)
from tests.test_api import test_run_fence
from tests.test_services import test_interactive_scenario

shared_checkpoint = test_run_fence.shared_checkpoint
scenario_time = test_interactive_scenario.scenario_time

KIOSK = "/api/v1/demo/guest"
ORIGIN = "http://localhost:3000"
BODY = {
    "vehicle_model": "VF3",
    "zone": "AC",
    "soc_now": 20,
    "soc_target": 85,
    "stay_minutes": 1,
    "accept_best_effort": True,
}


@pytest.fixture
def kiosk(shared_checkpoint, scenario_time, monkeypatch):
    settings, _ = shared_checkpoint
    monkeypatch.setattr(settings, "cors_origins", ORIGIN)
    monkeypatch.setattr(settings, "interaction_mode", "continuous")
    monkeypatch.setattr(settings, "live_strategy", "B0")


def browser(run_id="fence-a"):
    return AsyncClient(
        transport=ASGITransport(app=app, client=("127.0.0.1", 61800)),
        base_url="http://127.0.0.1",
        headers={"Origin": ORIGIN, "X-Expected-Run-ID": run_id},
    )


def attempt():
    return {"Idempotency-Key": secrets.token_hex(32)}


async def sign_in(http, role):
    who = {
        "operator": ("operator@example.invalid", "operator-secret"),
        "resident": ("a@example.invalid", "resident-secret-a"),
    }[role]
    response = await http.post("/api/v1/auth/login", json={"email": who[0], "password": who[1]})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


@pytest.mark.parametrize("stay", [1, None])
async def test_guest_receipt_without_account_and_actual_observation(kiosk, stay):
    async with lifespan(app), browser() as http:
        cap = await http.get("/api/v1/demo/capability")
        assert cap.json()["guest_kiosk"] is True
        key, body = attempt(), {**BODY, "stay_minutes": stay}
        received = await http.post(f"{KIOSK}/arrivals", headers=key, json=body)
        assert received.status_code == 200
        assert received.headers["X-Run-ID"] == "fence-a" and received.headers["Cache-Control"] == "no-store"
        data = received.json()
        assert data["visit"]["status"] in ("connected", "charging")
        assert "access_token" not in data and "booking_id" not in data["visit"]
        assert data["guest_ticket"] != key["Idempotency-Key"]
        assert data["visit"]["connector_id"]
        assert data["visit"]["soc"] == 20
        assert (
            data["visit"]["declared_departure_at"] is None if stay is None else data["visit"]["declared_departure_at"]
        )
        ticket = {"X-Guest-Ticket": data["guest_ticket"]}
        found = await http.get(f"{KIOSK}/status", headers=ticket)
        assert found.json() == data["visit"]
        retry = await http.post(f"{KIOSK}/arrivals", headers=key, json=body)
        assert retry.json() == data
        mismatch = await http.post(f"{KIOSK}/arrivals", headers=key, json={**body, "soc_now": 21})
        assert mismatch.status_code == 409 and mismatch.json()["code"] == "idempotency_mismatch"

        rt = runtime._live
        [saved] = repository.list_bookings()
        assert saved.source == BookingSource.KIOSK_WALK_IN and saved.service_class == ServiceClass.BEST_EFFORT
        assert saved.vehicle_pin.run_id == "fence-a" and saved.request.owned_vehicle_id is None
        assert saved.request.arrival_time == rt.simulator.now and saved.request.soc_target == body["soc_target"]
        old_row = mappers.booking_to_row(saved)
        for field in ("source", "service_class", "declared_departure_at"):
            del old_row.payload[field]
        assert mappers.row_to_booking(old_row).source == BookingSource.LEGACY
        assert mappers.row_to_booking(old_row).service_class == ServiceClass.COMMITTED
        assert saved.request.deadline == (
            rt.interactive.start + timedelta(minutes=rt.interactive.duration_minutes)
            if stay is None
            else rt.simulator.now + timedelta(minutes=stay)
        )
        own_events = [event for event in repository.list_events() if event.booking_id == saved.booking_id]
        assert sum(e.type == EventType.BOOKING_CREATED for e in own_events) == 1
        assert sum(e.type == EventType.VEHICLE_ARRIVED for e in own_events) == 1
        assert all(
            e.detail == "kiosk_walk_in"
            for e in own_events
            if e.type in (EventType.BOOKING_CREATED, EventType.VEHICLE_ARRIVED)
        )
        user = repository.get_user(saved.resident_id)
        assert user.account_kind == "background" and user.origin_run_id == "fence-a" and user.password_hash is None
        assert repository.list_owned_vehicles(user.user_id) == []
        assert repository.list_notifications(user.user_id) == []
        assert (
            await http.post("/api/v1/auth/login", json={"email": user.email, "password": "guest-attempt"})
        ).status_code == 401
        assert (
            await http.post(
                "/api/v1/auth/register",
                json={
                    "email": user.email,
                    "password": "guest-attempt",
                    "confirm_password": "guest-attempt",
                    "display_name": "Guest",
                },
            )
        ).status_code == 422
        assert (
            await http.get("/api/v1/operator/bookings", headers={"Authorization": f"Bearer {data['guest_ticket']}"})
        ).status_code == 401

        observation = await http.get("/api/v1/demo/observation")
        assert any(bay["occupied"] for bay in observation.json()["bays"])
        assert all(
            private not in observation.text
            for private in (
                saved.booking_id,
                user.email,
                user.user_id,
                data["guest_ticket"],
                saved.request.vehicle_model,
            )
        )
        op = await sign_in(http, "operator")
        operator = await http.get("/api/v1/operator/bookings", headers=op)
        assert operator.json()[0]["service_class"] == "best_effort"
        assert station_service.build_overview(rt).at_risk_booking_ids == []
        # A separate anonymous connection continues to see the same running trạm.
        assert (await http.get("/api/v1/demo/observation")).json()["scenario"]["status"] == "running"


async def test_queue_last_slot_is_atomic_and_vehicle_reaches_connector(kiosk, scenario_time, monkeypatch):
    async with lifespan(app), browser() as http:
        rt = runtime._live
        receipts = []
        for index in range(5):
            received = await http.post(
                f"{KIOSK}/arrivals",
                headers=attempt(),
                json={
                    **BODY,
                    "stay_minutes": 2 if index == 0 else 30,
                },
            )
            assert received.status_code == 200
            receipts.append(received.json())
        assert all(r["visit"]["connector_id"] for r in receipts[:3])
        assert receipts[3]["visit"]["status"] == "queued" and receipts[3]["visit"]["connector_id"] is None
        assert len(rt.simulator.state().queue) == 2
        seen = 0
        barrier = asyncio.Event()
        rollout = admission.guest_rollout

        async def collide(*args, **kwargs):
            nonlocal seen
            seen += 1
            if seen == 2:
                barrier.set()
            await asyncio.wait_for(barrier.wait(), 3)
            return await rollout(*args, **kwargs)

        monkeypatch.setattr(admission, "guest_rollout", collide)

        async def contend():
            identity = secrets.token_hex(16)
            return await guest_service.admit(
                rt,
                source=BookingSource.KIOSK_WALK_IN,
                identity=UserRecord(
                    user_id=identity,
                    email=f"{identity}@scenario.invalid",
                    role=Role.RESIDENT,
                    display_name="X",
                    created_at=rt.simulator.now,
                    account_kind="background",
                    origin_run_id="fence-a",
                ),
                receipt_key=identity,
                request_hash="test",
                vehicle_model="VF3",
                zone="AC",
                soc_now=20,
                soc_target=80,
                stay_minutes=25,
            )

        left, right = await asyncio.gather(contend(), contend(), return_exceptions=True)
        assert sum(isinstance(result, guest_service.GuestRejectedError) for result in (left, right)) == 1
        assert "đã đầy" in str(next(r for r in (left, right) if isinstance(r, Exception)))
        assert len(repository.list_bookings()) == 6 and len(rt.simulator.state().queue) == 3
        key = attempt()
        full = await http.post(f"{KIOSK}/arrivals", headers=key, json=BODY)
        assert full.json()["visit"] is None and "đã đầy" in full.json()["reason"]
        retry = await http.post(f"{KIOSK}/arrivals", headers=key, json=BODY)
        assert retry.json() == full.json()
        assert (await http.post(f"{KIOSK}/arrivals", headers=key, json={**BODY, "soc_now": 22})).status_code == 409
        assert len(rt.simulator.queue.sessions) == 6
        immediate_dc = await http.post(f"{KIOSK}/arrivals", headers=attempt(), json={**BODY, "zone": "DC"})
        assert immediate_dc.json()["visit"]["status"] in ("connected", "charging")
        assert len(rt.simulator.state().queue) == 3
        scenario_time.advance(120)
        await test_interactive_scenario._reach(rt, 2)
        ticket = {"X-Guest-Ticket": receipts[3]["guest_ticket"]}
        state = (await http.get(f"{KIOSK}/status", headers=ticket)).json()
        assert state["status"] in ("connected", "charging") and state["connector_id"]
        assert state["queue_position"] is None


@pytest.mark.parametrize("power_drop", [False, True])
async def test_reservation_baseline_protected_with_faults_and_pending_approval(kiosk, power_drop):
    async with lifespan(app), browser() as http:
        rt = runtime._live
        now = rt.simulator.now
        arrival = now + timedelta(minutes=1)
        ac = [c.connector_id for c in rt.config.connectors if c.zone == "AC"]
        for cid in ac[1:]:
            await simulation_service.apply_live_incident(
                rt,
                Incident(type=IncidentType.CONNECTOR_FAULT, connector_id=cid),
                scenario_event_id=secrets.token_hex(16),
            )
        auth = await sign_in(http, "resident")
        [owned] = (await http.get("/api/v1/resident/vehicles", headers=auth)).json()
        resident = repository.get_user_by_email("a@example.invalid")
        booking = await charging_service.book(
            ChargeRequest.model_validate(
                {
                    **{k: BODY[k] for k in ("vehicle_model", "soc_now", "zone")},
                    "soc_target": 25,
                    "owned_vehicle_id": owned["vehicle_id"],
                    "mode": "reservation",
                    "arrival_time": arrival.isoformat(),
                    "deadline": arrival + timedelta(minutes=45),
                }
            ),
            resident.user_id,
            consent=ConsentScope(max_start_delay_minutes=120),
        )
        if power_drop:
            await simulation_service.apply_live_incident(
                rt,
                Incident(type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=3.5),
                scenario_event_id=secrets.token_hex(16),
            )
        cmd = Command(
            type=CommandType.SET_POWER,
            connector_id=ac[0],
            booking_id=booking.booking_id,
            power_kw=0,
            source=CommandSource.AGENT,
            issued_by="test",
            based_on_schedule_version=rt.simulator.state().schedule_version,
            based_on_state_at=now,
            created_at=now,
        )
        from src.models.control import ApprovalKind, GuardVerdict

        pending = approval.open_approval(
            cmd,
            GuardVerdict(command_id=cmd.command_id, passed=True, checked_at=now),
            ApprovalKind.OPERATOR_REVIEW,
            booking=booking,
            ttl_minutes=4,
        )
        repository.save_approval(pending)
        baseline = runtime.fork_runtime(rt, [booking])
        prior, _ = await admission.guest_rollout(baseline, [], [booking])
        deficit = prior[booking.booking_id]
        assert (deficit > 0.05) is power_drop
        assert deficit < booking.energy.grid_energy_kwh - 0.05
        forecast = await http.post(f"{KIOSK}/arrivals", headers=attempt(), json={**BODY, "stay_minutes": 60})
        assert forecast.status_code == 200 and "cam kết" in forecast.json()["reason"]
        assert repository.list_bookings() == [booking]
        assert rt.simulator.now == now and rt.simulator.state().queue == []
        assert len(rt.simulator.queue.sessions) == 1
        assert repository.get_approval(pending.approval_id).status == ApprovalStatus.PENDING
        assert not any(d.command.command_id == cmd.command_id for d in repository.list_decisions())
        assert control_loop.site_allocation_safe(rt)


async def test_kiosk_scope_hold_owner_ttl_validation_rate_and_restart(kiosk, shared_checkpoint, scenario_time):
    settings, url = shared_checkpoint
    settings.interaction_mode = "freeze"
    engine = make_engine(url)
    key, other = attempt(), attempt()
    try:
        async with lifespan(app), browser() as http:
            rt = runtime._live
            for headers in (
                {"Origin": ""},
                {"Origin": "https://other.example"},
                {"Forwarded": "for=127.0.0.1"},
                {"X-Forwarded-For": "127.0.0.1"},
                {"Host": "other.example"},
            ):
                assert (await http.post(f"{KIOSK}/hold", headers={**key, **headers})).status_code == 403
            assert (
                await http.post(f"{KIOSK}/hold", headers={**key, "X-Expected-Run-ID": "obsolete"})
            ).status_code == 409
            for invalid in (
                {**BODY, "accept_best_effort": 1},
                {**BODY, "accept_best_effort": False},
                {**BODY, "soc_now": 99},
                {**BODY, "connector_id": "AC-01"},
                {**BODY, "resident_id": "fake"},
            ):
                bad = await http.post(f"{KIOSK}/arrivals", headers=key, json=invalid)
                assert bad.status_code == 422 and key["Idempotency-Key"] not in bad.text
            huge = await http.post(f"{KIOSK}/arrivals", headers=key, content="x" * 2049)
            assert huge.status_code == 413 and huge.headers["Cache-Control"] == "no-store"
            resident = await sign_in(http, "resident")
            vehicles_before = (await http.get("/api/v1/resident/vehicles", headers=resident)).json()
            primary = await http.post("/api/v1/demo/clock/holds", headers=resident, json={})
            assert primary.status_code == 200
            held = await http.post(f"{KIOSK}/hold", headers=key)
            assert held.json()["active_hold_count"] == 2
            assert (await http.post(f"{KIOSK}/hold", headers=other)).status_code == 403
            assert (await http.patch(f"{KIOSK}/hold", headers=other)).status_code == 403
            assert (await http.delete(f"{KIOSK}/hold", headers=other)).status_code == 403
            assert (await http.patch(f"{KIOSK}/hold", headers=key)).status_code == 200
            scenario_time.advance(26)
            assert (await http.patch(f"{KIOSK}/hold", headers=key)).status_code == 404
            assert rt.clock_status().active_hold_count == 1
            assert repository.list_bookings() == []
            assert (await http.post(f"{KIOSK}/hold", headers=key)).status_code == 200
            received = await http.post(f"{KIOSK}/arrivals", headers=key, json=BODY)
            assert received.status_code == 200 and rt.clock_status().active_hold_count == 1
            ticket = {"X-Guest-Ticket": received.json()["guest_ticket"]}
            assert (
                await http.get(f"{KIOSK}/status", headers={"X-Guest-Ticket": secrets.token_hex(32)})
            ).status_code == 404
            assert (await http.get(f"{KIOSK}/status", headers={"X-Guest-Ticket": "malformed"})).status_code == 422
            assert (await http.get(f"{KIOSK}/status?booking_id=other", headers=ticket)).status_code == 400
            for _ in range(9):
                await http.post(f"{KIOSK}/hold", headers=key)
            assert (await http.post(f"{KIOSK}/hold", headers=key)).status_code == 429
            assert (await http.delete(f"{KIOSK}/hold", headers=key)).status_code == 204
            test_run_fence.terminate_owner(engine, app.state.run_authority)
            assert (await http.get(f"{KIOSK}/status", headers=ticket)).status_code in (409, 503)
            assert (await http.post(f"{KIOSK}/arrivals", headers=key, json=BODY)).status_code in (409, 503)
        async with browser() as stopped:
            assert (await stopped.get(f"{KIOSK}/status", headers=ticket)).status_code == 403
        settings.seed_users_json = ""
        settings.interactive_run_id = "fence-b"
        settings.interaction_mode = "continuous"
        async with lifespan(app), browser("fence-b") as http:
            assert (await http.get(f"{KIOSK}/status", headers=ticket)).status_code == 404
            assert (
                await http.get(f"{KIOSK}/status", headers={**ticket, "X-Expected-Run-ID": "fence-a"})
            ).status_code == 409
            assert (await http.post(f"{KIOSK}/hold", headers=key)).status_code == 503
            assert (await http.get("/api/v1/resident/vehicles", headers=resident)).json() == vehicles_before
            assert repository.list_bookings() == []
            with engine.connect() as conn:
                payload = conn.execute(text("SELECT payload FROM bookings WHERE run_id='fence-a'")).scalar_one()
                assert payload["source"] == "kiosk_walk_in" and payload["declared_departure_at"] is not None
            app.state.run_authority.set_status("completed")
            assert (await http.get(f"{KIOSK}/status", headers=ticket)).status_code == 503
    finally:
        engine.dispose()


async def test_owner_loss_during_forecast_cannot_leave_a_booking_or_arrival(kiosk, shared_checkpoint, monkeypatch):
    def terminate_during_rollout(fork):
        assert not fork.live
        test_run_fence.terminate_owner(engine, app.state.run_authority)

    original = admission.guest_rollout

    async def lose_owner(fork, *args, **kwargs):
        result = await original(fork, *args, **kwargs)
        terminate_during_rollout(fork)
        return result

    monkeypatch.setattr(admission, "guest_rollout", lose_owner)
    engine = make_engine(shared_checkpoint[1])
    try:
        async with lifespan(app), browser() as http:
            rt = runtime._live
            response = await http.post(f"{KIOSK}/arrivals", headers=attempt(), json=BODY)
            assert response.status_code in (409, 503)
            assert rt.simulator.queue.sessions == {}
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT count(*) FROM bookings")) == 0
                assert conn.scalar(text("SELECT count(*) FROM station_events WHERE booking_id IS NOT NULL")) == 0
                assert conn.scalar(text("SELECT count(*) FROM users WHERE account_kind='background'")) == 0
    finally:
        engine.dispose()


async def test_kiosk_release_preserves_safety_hold(kiosk, shared_checkpoint):
    shared_checkpoint[0].interaction_mode = "freeze"
    async with lifespan(app), browser() as http:
        rt = runtime._live
        key = attempt()
        assert (await http.post(f"{KIOSK}/hold", headers=key)).status_code == 200
        safety = StationEvent(type=EventType.HARD_LIMIT_VIOLATED, occurred_at=rt.simulator.now)
        rt.retain_safety_events([safety])
        try:
            assert (await http.delete(f"{KIOSK}/hold", headers=key)).status_code == 204
            assert rt.clock_status().safety_hold and rt.clock_status().active_hold_count == 0
            assert (await http.post(f"{KIOSK}/hold", headers=key)).status_code == 503
            assert repository.list_bookings() == []
        finally:
            rt.acknowledge_safety([safety])


@pytest.mark.parametrize("invalidate,near_boundary", [(False, False), (True, False), (False, True)])
async def test_continuous_stale_forecast_requires_exact_projected_readback(
    kiosk, shared_checkpoint, scenario_time, monkeypatch, invalidate, near_boundary
):
    """Force a clock race at 120x with a real committed reservation and no holds."""
    settings, _ = shared_checkpoint
    monkeypatch.setattr(settings, "live_strategy", "M3b")
    monkeypatch.setattr(settings, "sim_time_scale", 120)
    monkeypatch.setattr(guest_service, "CONTINUOUS_KIOSK_ATTEMPTS", 5 if near_boundary else 2)
    async with lifespan(app), browser() as http:
        rt = runtime._live
        auth = await sign_in(http, "resident")
        [car] = (await http.get("/api/v1/resident/vehicles", headers=auth)).json()
        resident = repository.get_user_by_email("a@example.invalid")
        start = rt.simulator.now + timedelta(minutes=15)
        reservation = await charging_service.book(
            ChargeRequest(
                vehicle_model=car["vehicle_model"],
                owned_vehicle_id=car["vehicle_id"],
                zone="AC",
                soc_now=30,
                soc_target=80,
                mode="reservation",
                arrival_time=start,
                deadline=start + timedelta(hours=12),
            ),
            resident.user_id,
            consent=ConsentScope(max_start_delay_minutes=720),
        )
        if near_boundary:
            scenario_time.advance(6)  # start at minute 12, just before the reserved arrival
            await test_interactive_scenario._reach(rt, 12)
        original = admission.guest_rollout
        raced = False

        async def race(*args, **kwargs):
            nonlocal raced
            result = await original(*args, **kwargs)
            if kwargs.get("guest_id") and not raced:
                raced = True
                scenario_time.advance(0.5)  # one simulated minute
            return result

        targets = []

        async def reach(rt, at):
            targets.append(at)
            clock = rt.simulation_clock
            scenario_time.advance((at - clock.now()).total_seconds() / clock.time_scale)
            if near_boundary and at == start:
                # Run the real decision loop at the boundary, without a fake plan.
                await control_loop.advance_live(rt)
            if invalidate:
                rt.booking_version += 1
            return True

        monkeypatch.setattr(admission, "guest_rollout", race)
        monkeypatch.setattr(guest_service, "_wait_for_projection", reach)
        response = await http.post(
            f"{KIOSK}/arrivals", headers=attempt(), json={**BODY, "stay_minutes": 30, "soc_target": 40}
        )
        assert raced and (len(targets) >= 2 if near_boundary else len(targets) == 1)
        assert rt.clock_status().active_hold_count == 0
        saved_reservation = repository.get_booking(reservation.booking_id)
        assert saved_reservation.request == reservation.request
        assert saved_reservation.consent == reservation.consent
        assert saved_reservation.service_class == ServiceClass.COMMITTED
        if near_boundary:
            assert targets[0] == start
        else:
            assert saved_reservation == reservation
        guests = [b for b in repository.list_bookings() if b.source == BookingSource.KIOSK_WALK_IN]
        if invalidate:
            assert response.status_code == 409 and guests == []
        else:
            assert response.status_code == 200 and response.json()["visit"] is not None
            [guest] = guests
            assert guest.request.arrival_time == targets[-1] == rt.simulator.now
            assert guest.declared_departure_at == targets[-1] + timedelta(minutes=30)
            events = [e for e in repository.list_events() if e.booking_id == guest.booking_id]
            assert sum(e.type == EventType.VEHICLE_ARRIVED for e in events) == 1


async def test_kiosk_cache_is_scoped_to_lifespan(kiosk):
    from src.api.guest import KioskRun

    old = KioskRun("fence-a")
    app.state.guest_kiosk = old
    async with lifespan(app), browser() as http:
        assert app.state.guest_kiosk is None
        response = await http.post(f"{KIOSK}/arrivals", headers=attempt(), json=BODY)
        assert response.status_code == 200
        assert isinstance(app.state.guest_kiosk, KioskRun) and app.state.guest_kiosk is not old
    assert app.state.guest_kiosk is None
