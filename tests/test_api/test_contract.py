"""Hợp đồng API cho frontend (TV4): đường dẫn đã mở, phân quyền, 501 cho phần chưa làm."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.main import app
from src.models.control import Role

PLANNED_PATHS = {
    "/api/v1/auth/login",
    "/api/v1/vehicles",
    "/api/v1/energy-estimates",
    "/api/v1/station/config",
    "/api/v1/resident/quotes",
    "/api/v1/resident/bookings",
    "/api/v1/resident/bookings/{booking_id}/quotes",
    "/api/v1/resident/queue",
    "/api/v1/resident/approvals/{approval_id}",
    "/api/v1/operator/station",
    "/api/v1/operator/schedule",
    "/api/v1/operator/approvals",
    "/api/v1/operator/commands/blocked",
    "/api/v1/operator/decision-log",
    "/api/v1/simulation/scenarios",
    "/api/v1/demo/battle",
    "/api/v1/demo/operator/session",
    "/api/v1/resident/vehicles",
    "/api/v1/resident/vehicles/{vehicle_id}",
    "/api/v1/simulation/benchmark",
    # Bổ sung ở Pha B (docs/plan/10-backend.md §3)
    "/api/v1/auth/me",
    "/api/v1/tariff",
    "/api/v1/chat",
    "/api/v1/chat/sessions/{session_id}",
    "/api/v1/resident/bookings/current",
    "/api/v1/resident/bookings/{booking_id}",
    "/api/v1/resident/session",
    "/api/v1/resident/explanation",
    "/api/v1/resident/notifications",
    "/api/v1/resident/notifications/{notification_id}",
    "/api/v1/resident/profile",
    "/api/v1/operator/load",
    "/api/v1/operator/connectors/{connector_id}",
    "/api/v1/operator/events",
    "/api/v1/operator/bookings",
    "/api/v1/operator/schedule/replans",
    "/api/v1/operator/bookings/{booking_id}/assignments",
    "/api/v1/operator/approvals/{approval_id}",
    "/health",
    "/ready",
}


def test_openapi_exposes_planned_contract():
    paths = set(app.openapi()["paths"])
    assert PLANNED_PATHS <= paths, f"Thiếu: {sorted(PLANNED_PATHS - paths)}"


async def test_vehicle_catalog_is_public(client, product_vehicle_catalog):
    response = await client.get("/api/v1/vehicles")
    assert response.status_code == 200
    assert [(v["vehicle_model"], v["display_name"], v["visual_asset_key"]) for v in response.json()] == [
        ("VINFAST_VF3_P001", "VinFast VF 3", "VF3"),
        ("VINFAST_VF8_P001", "VinFast VF 8", "VF8"),
        ("VINFAST_VF9_P001", "VinFast VF 9", "VF9"),
    ]
    assert all(v["revision_no"] == 1 and v["curve_version"] == "0.1.0" for v in response.json())
    claim, _ = product_vehicle_catalog
    for alias, canonical, capacity in (
        ("VF3", "VINFAST_VF3_P001", 18.64),
        ("VF8_NEW_2026", "VINFAST_VF8_P001", 60.13),
        ("VF9_123", "VINFAST_VF9_P001", 123),
    ):
        pin = claim.snapshot.pin(canonical)
        assert pin and pin.vehicle_model == canonical and pin.curve_version == "0.1.0"
        for code in (alias, canonical):
            result = await client.get(
                "/api/v1/energy-estimates", params={"vehicle_model": code, "soc_now": 20, "soc_target": 80}
            )
            assert result.status_code == 200
            data = result.json()
            assert data["vehicle_model"] == canonical
            assert data["battery_energy_kwh"] == pytest.approx(capacity * 0.6)
            assert data["efficiency"] == 0.98
            assert data["grid_energy_kwh"] == pytest.approx(capacity * 0.6 / 0.98)
    for code in ("DEMO-60", "unknown"):
        rejected = await client.get(
            "/api/v1/energy-estimates", params={"vehicle_model": code, "soc_now": 20, "soc_target": 80}
        )
        assert rejected.status_code == 404


async def test_energy_estimate_uses_fr3_formula(synthetic_vehicle_catalog, client):
    params = {"vehicle_model": "DEMO-60", "soc_now": 32, "soc_target": 80}
    resp = await client.get("/api/v1/energy-estimates", params=params)
    assert resp.status_code == 200
    data = resp.json()
    assert data["battery_energy_kwh"] == pytest.approx(28.8)
    assert data["grid_energy_kwh"] == pytest.approx(28.8 / data["efficiency"])


async def test_energy_estimate_rejects_bad_input(client):
    unknown = await client.get("/api/v1/energy-estimates", params={"vehicle_model": "X", "soc_now": 1, "soc_target": 2})
    reversed_soc = await client.get(
        "/api/v1/energy-estimates", params={"vehicle_model": "VF3", "soc_now": 80, "soc_target": 20}
    )
    assert unknown.status_code == 404
    assert reversed_soc.status_code == 422


async def test_station_config_endpoint(client):
    data = (await client.get("/api/v1/station/config")).json()
    assert data["station_id"] == "CP-01"
    assert len(data["connectors"]) == 9 and data["power_limit_kw"] == pytest.approx(248.21052631578948)
    assert data["grid_input_limit_kw"] == pytest.approx(248.21052631578948)
    assert data["zone_budgets_kw"] == {"AC": 19.8, "DC": 216.0}
    assert data["layout"] is None


async def test_resident_endpoint_requires_token(client):
    assert (await client.get("/api/v1/resident/queue")).status_code == 401


async def test_operator_endpoint_rejects_resident(client, as_role):
    as_role(Role.RESIDENT)
    assert (await client.get("/api/v1/operator/station")).status_code == 403


async def test_unimplemented_logic_returns_501_with_task_id(client, as_role, monkeypatch):
    """ADR-004: stub `[Txx]` còn lại (vd F6 hoãn) vẫn phải ra 501 kèm task — giả lập bằng một service stub."""
    from src.services import charging_service

    def stub(resident_id):
        raise NotImplementedError("[T2.3] chưa làm")

    monkeypatch.setattr(charging_service, "queue_status", stub)
    as_role(Role.RESIDENT)
    response = await client.get("/api/v1/resident/queue")
    assert response.status_code == 501
    assert response.json()["detail"].startswith("[T")


async def test_scenarios_listed_for_operator(client, as_role):
    as_role(Role.OPERATOR)
    response = await client.get("/api/v1/simulation/scenarios")
    assert response.status_code == 200
    assert {s["scenario_id"] for s in response.json()} == {"hybrid_evening", "hybrid_power_drop"}


@pytest.mark.parametrize(
    "path", ["/demo/replay", "/demo/incidents", "/demo/login", "/simulation/runs", "/simulation/incidents"]
)
async def test_retired_product_routes_are_gone(client, as_role, monkeypatch, path):
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    as_role(Role.OPERATOR)
    assert f"/api/v1{path}" not in app.openapi()["paths"]
    assert (await client.post(f"/api/v1{path}", json={})).status_code == 404


async def test_benchmark_returns_versioned_baseline_without_removed_strategies(client, as_role):
    """Phase 4 quyết định 8: S8 đọc baseline có version (không phải bảng A–D cũ), response ghi nguồn + version."""
    as_role(Role.OPERATOR)
    response = await client.get("/api/v1/simulation/benchmark")
    assert response.status_code == 200
    data = response.json()
    assert len(data["runs"]) == 100
    assert {r["strategy"] for r in data["runs"]} == {"B0", "M2b", "M3a", "M3b"}
    source = data["source"]
    assert source["kind"] == "versioned_baseline"
    assert (source["baseline_id"], source["version"]) == ("backend-unified-core-frozen", "2026-11-24-frozen")
    assert source["path"] == "eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json"
    assert source["seeds"] == [1, 2, 3, 4, 5]
    assert source["time_config"]["physics_step_minutes"] == 1
    assert source["time_config"]["decision_interval_minutes"] == 15
    assert data["notes"][0].startswith("Nguồn: baseline backend-unified-core-frozen version 2026-11-24-frozen")


def test_websocket_without_auth_message_is_closed_4401():
    """ADR-006: bản tin đầu phải là {"type": "auth", "token": …}; không có → đóng 4401."""
    with TestClient(app) as tc, pytest.raises(WebSocketDisconnect) as closed:
        with tc.websocket_connect("/api/v1/ws/operator") as ws:
            ws.send_text('{"type": "hello"}')
            ws.receive_text()
    assert closed.value.code == 4401


def _ensure_residents(*user_ids: str) -> None:
    from datetime import UTC, datetime

    from src.models.identity import UserRecord
    from src.services import repository

    for user_id in user_ids:
        repository.upsert_user(
            UserRecord(
                user_id=user_id,
                email=f"{user_id}@example.test",
                role=Role.RESIDENT,
                display_name=user_id,
                created_at=datetime.now(UTC),
            )
        )


async def test_resident_site_map_privacy_and_g24_shape(client, as_role):
    as_role(Role.RESIDENT, user_id="res-map-1")
    res = await client.get("/api/v1/resident/site-map")
    assert res.status_code == 200
    body = res.json()
    assert len(body["bays"]) == 9
    for bay in body["bays"]:
        assert bay["public_status"] in {"busy", "idle", "fault"}
        assert "status" not in bay
        assert "vehicle_model" not in bay
        assert "soc_now" not in bay
    assert set(body["queues"]) == {"AC", "DC"}
    for zone in ("AC", "DC"):
        assert set(body["queues"][zone]) == {"length", "my_position"}


async def test_resident_approvals_and_read_all_notifications(client, as_role, clean_db):
    from datetime import UTC, datetime

    from src.models.api import Notification, NotificationKind
    from src.models.control import (
        Approval,
        ApprovalKind,
        ApprovalStatus,
        Command,
        CommandSource,
        CommandType,
        GuardVerdict,
    )
    from src.services import repository

    _ensure_residents("res-1", "res-other")
    as_role(Role.RESIDENT, user_id="res-1")
    now = datetime.now(UTC)
    cmd = Command(
        command_id="cmd-res-1",
        type=CommandType.SET_POWER,
        connector_id="AC-01-1",
        power_kw=7.0,
        source=CommandSource.OPTIMIZER,
        issued_by="optimizer",
        based_on_schedule_version=1,
        based_on_state_at=now,
        created_at=now,
    )
    verdict = GuardVerdict(command_id="cmd-res-1", passed=True, checked_at=now)
    ap_mine = Approval(
        approval_id="ap-res-1",
        kind=ApprovalKind.RESIDENT_CONSENT,
        status=ApprovalStatus.PENDING,
        command=cmd,
        verdict=verdict,
        requested_from="res-1",
        impact_summary="Giảm công suất 7 kW",
        created_at=now,
    )
    ap_other = ap_mine.model_copy(update={"approval_id": "ap-res-2", "requested_from": "res-other"})
    repository.save_approval(ap_mine)
    repository.save_approval(ap_other)

    res = await client.get("/api/v1/resident/approvals")
    assert res.status_code == 200
    assert [a["approval_id"] for a in res.json()] == ["ap-res-1"]

    for nid, title in (("n1", "Test 1"), ("n2", "Test 2")):
        repository.add_notification(
            "res-1",
            Notification(
                notification_id=nid,
                kind=NotificationKind.INFO,
                title=title,
                body=f"Body {nid}",
                created_at=now,
                read=False,
            ),
        )
    res_one = await client.patch("/api/v1/resident/notifications/n1", json={"read": True})
    assert res_one.status_code == 200 and res_one.json()["read"] is True
    res_read = await client.patch("/api/v1/resident/notifications", json={"read": True})
    assert res_read.status_code == 200 and res_read.json()["updated"] == 1
    assert all(n["read"] is True for n in (await client.get("/api/v1/resident/notifications")).json())


async def test_operator_bookings_multi_status_and_decision_log_seq(client, as_role, clean_db):
    from datetime import UTC, datetime, timedelta

    from src.models.charging import BookingStatus
    from src.models.control import Command, CommandSource, CommandType, DecisionLogEntry, GuardVerdict
    from src.services import repository
    from tests.factories import booking as make_booking

    _ensure_residents("res-bk-q", "res-bk-c", "res-bk-d")
    as_role(Role.OPERATOR)
    now = datetime.now(UTC)
    repository.save_booking(make_booking("bk-q", status=BookingStatus.QUEUED, hours=4))
    repository.save_booking(make_booking("bk-c", status=BookingStatus.CHARGING, hours=4))
    repository.save_booking(make_booking("bk-d", status=BookingStatus.COMPLETED, hours=4))

    res = await client.get("/api/v1/operator/bookings", params=[("status", "queued"), ("status", "charging")])
    assert res.status_code == 200
    assert {b["booking_id"] for b in res.json()} == {"bk-q", "bk-c"}

    for idx in range(3):
        cmd = Command(
            command_id=f"cmd-seq-{idx}",
            type=CommandType.SET_POWER,
            connector_id="AC-01-1",
            power_kw=7.0,
            source=CommandSource.OPTIMIZER,
            issued_by="optimizer",
            based_on_schedule_version=1,
            based_on_state_at=now,
            created_at=now,
        )
        repository.append_decision(
            DecisionLogEntry(
                entry_id=f"entry-seq-{idx}",
                timestamp=now + timedelta(seconds=idx),
                command=cmd,
                verdict=GuardVerdict(command_id=f"cmd-seq-{idx}", passed=True, checked_at=now),
                executed=True,
            )
        )

    page1 = (await client.get("/api/v1/operator/decision-log", params={"limit": 2})).json()
    assert len(page1["items"]) == 2
    assert page1["has_more"] is True
    assert page1["next_cursor"] == page1["items"][1]["seq"]
    assert page1["items"][0]["seq"] > page1["items"][1]["seq"]

    page2 = (
        await client.get("/api/v1/operator/decision-log", params={"limit": 2, "before": page1["next_cursor"]})
    ).json()
    assert len(page2["items"]) >= 1
    assert page2["items"][0]["seq"] < page1["items"][1]["seq"]


async def test_chat_resume_without_interrupt_returns_409(client, as_role):
    as_role(Role.RESIDENT)
    res = await client.patch("/api/v1/chat/sessions/nonexistent-session", json={"resume": "approve"})
    assert res.status_code == 409
    assert res.json()["code"] == "no_pending_confirmation"
