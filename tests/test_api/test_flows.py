"""Luồng đầu–cuối theo tiêu chí nghiệm thu của PRD §9 (sequence diagram: docs/plan/10-backend.md §6).

Chạy trên runtime live THẬT (HybridStation + Planning Core M3a + Guard + repository trên DB test). Đồng hồ trạm được
cố định bằng fixture `station_clock` để kết quả không phụ thuộc giờ chạy test (giá điện theo giờ).
"""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.config import get_settings
from src.guard import dispatcher
from src.models.charging import ConsentScope
from src.models.control import ApprovalStatus, Command, CommandSource, CommandType, Role
from src.models.events import EventType, WsMessage, WsMessageType
from src.models.identity import UserRecord
from src.models.station import ChargerZone
from src.services import auth, control_loop, realtime, repository, runtime

VN = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 23, 18, 0, tzinfo=VN)


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at

    def advance(self, **kw) -> None:
        self.at += timedelta(**kw)


@pytest.fixture
def station_clock(monkeypatch, clean_db) -> Clock:
    clock = Clock(T0)
    monkeypatch.setattr(runtime, "_live_clock", lambda config: clock)
    runtime.reset_runtime()
    return clock


@pytest.fixture
def resident(as_role):
    """Tạo cư dân thật trong DB (booking có khoá ngoại tới users) và đăng nhập bằng override."""

    def make(user_id: str = "res-a", consent: ConsentScope | None = None):
        repository.upsert_user(
            UserRecord(
                user_id=user_id,
                email=f"{user_id}@example.invalid",
                role=Role.RESIDENT,
                display_name=user_id,
                vehicle_model="VF8_NEW_2026",
                consent=consent or ConsentScope(),
                created_at=T0,
            )
        )
        return as_role(Role.RESIDENT, user_id=user_id)

    return make


def _ac_request(hours: float = 12, soc_now: float = 30, soc_target: float = 80, **kw) -> dict:
    return {
        "vehicle_model": "VF8_NEW_2026",
        "soc_now": soc_now,
        "soc_target": soc_target,
        "deadline": (T0 + timedelta(hours=hours)).isoformat(),
        "mode": "walk_in",
        "zone": "AC",
    } | kw


def _dc_request(hours: float = 2, soc_now: float = 20) -> dict:
    return {
        "vehicle_model": "VF8_NEW_2026",
        "soc_now": soc_now,
        "soc_target": 80,
        "deadline": (T0 + timedelta(hours=hours)).isoformat(),
        "mode": "walk_in",
        "zone": "DC",
    }


# ---- NFR khả dụng, AC1 (FR3), Q6, idempotency ----------------------------------------------


async def test_form_booking_works_without_llm(client, station_clock, resident):
    """NFR. Đặt lịch bằng form (quote → bookings) không cần LLM; kWh đúng công thức FR3; xe được cắm ngay."""
    resident("res-a")
    quote = await client.post("/api/v1/resident/quotes", json=_ac_request())
    assert quote.status_code == 200, quote.text
    proposal = quote.json()
    assert proposal["feasible"] is True
    assert proposal["energy"]["battery_energy_kwh"] == pytest.approx(60.13 * 0.5)
    assert proposal["connector_id"].startswith("AC-")
    created = await client.post("/api/v1/resident/bookings", json=_ac_request())
    assert created.status_code == 201, created.text
    booking = created.json()
    assert created.headers["location"] == f"/api/v1/resident/bookings/{booking['booking_id']}"
    current = (await client.get("/api/v1/resident/bookings/current")).json()
    assert current["booking_id"] == booking["booking_id"]
    assert current["status"] == "charging"  # control loop đã gán cổng ngay trong request (ADR-007)
    assert current["connector_id"] == proposal["connector_id"]


async def test_second_active_booking_is_conflict(client, station_clock, resident):
    resident("res-a")
    assert (await client.post("/api/v1/resident/bookings", json=_ac_request())).status_code == 201
    again = await client.post("/api/v1/resident/bookings", json=_ac_request(hours=11))
    assert again.status_code == 409
    assert again.json()["code"] == "booking_conflict"


async def test_double_confirm_creates_one_booking(client, station_clock, resident):
    resident("res-a")
    headers = {"Idempotency-Key": "key-123456"}
    first = await client.post("/api/v1/resident/bookings", json=_ac_request(), headers=headers)
    second = await client.post("/api/v1/resident/bookings", json=_ac_request(), headers=headers)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["booking_id"] == second.json()["booking_id"]
    other = await client.post("/api/v1/resident/bookings", json=_ac_request(hours=10), headers=headers)
    assert other.status_code == 409
    assert other.json()["code"] == "idempotency_mismatch"


async def test_infeasible_quote_has_alternatives(client, station_clock, resident):
    """FR4. 54 kWh trong 1 giờ ở cổng AC 11 kW là bất khả thi → feasible=False, có phương án thay thế."""
    resident("res-a")
    proposal = (
        await client.post("/api/v1/resident/quotes", json=_ac_request(hours=1, soc_now=10, soc_target=100))
    ).json()
    assert proposal["feasible"] is False
    kinds = {a["kind"] for a in proposal["alternatives"]}
    assert "other_time" in kinds and "lower_target" in kinds
    assert any("Thiếu" in r for r in proposal["reasons"])
    # Quote không giữ chỗ (FR4 what-if).
    assert repository.list_bookings() == []


# ---- AC2: hàng đợi walk-in -----------------------------------------------------------------


async def test_walk_in_when_full_gets_queue_position(client, station_clock, resident):
    """AC2. Toàn bộ cổng AC đã có xe (giữ tới giờ rời — F14) → xe AC kế tiếp vào hàng đợi, có vị trí + ETA."""
    n_ac = sum(c.zone == ChargerZone.AC for c in runtime.primary_station_config().connectors)
    for idx in range(n_ac):
        resident(f"res-ac-{idx}")
        r = await client.post("/api/v1/resident/bookings", json=_ac_request(hours=3 + idx, soc_now=70, soc_target=80))
        assert r.status_code == 201, r.text
    resident("res-c")
    r = await client.post("/api/v1/resident/bookings", json=_ac_request(hours=10, soc_now=70, soc_target=80))
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "queued"
    queue = (await client.get("/api/v1/resident/queue")).json()
    assert queue["position"] == 1
    # Có cổng sau ~3 h (21:00, xe đầu tiên rời); LP dời lúc BẮT ĐẦU SẠC sang thấp điểm 22:00 vì vẫn kịp hạn.
    assert 180 <= queue["estimated_wait_minutes"] <= 240
    assert queue["estimated_start"] is not None


# ---- FR8: đổi yêu cầu, huỷ -----------------------------------------------------------------


async def test_change_booking_triggers_replan(client, station_clock, resident):
    resident("res-a")
    booking = (await client.post("/api/v1/resident/bookings", json=_ac_request())).json()
    version_before = runtime.get_runtime().plan.version
    changed = await client.patch(f"/api/v1/resident/bookings/{booking['booking_id']}", json={"soc_target": 60})
    assert changed.status_code == 200, changed.text
    assert changed.json()["energy"]["battery_energy_kwh"] == pytest.approx(60.13 * 0.3)
    assert runtime.get_runtime().plan.version > version_before
    # Không còn khả thi → 409 kèm phương án, booking cũ giữ nguyên.
    too_soon = await client.patch(
        f"/api/v1/resident/bookings/{booking['booking_id']}",
        json={"soc_target": 100, "deadline": (T0 + timedelta(hours=1)).isoformat()},
    )
    assert too_soon.status_code == 409
    assert "Lấy xe lúc" in too_soon.json()["detail"]
    assert repository.get_booking(booking["booking_id"]).request.soc_target == 60


async def test_cancel_frees_connector(client, station_clock, resident):
    resident("res-a")
    booking = (await client.post("/api/v1/resident/bookings", json=_ac_request())).json()
    cancelled = await client.delete(f"/api/v1/resident/bookings/{booking['booking_id']}")
    assert cancelled.status_code == 204
    assert cancelled.content == b""
    assert repository.get_booking(booking["booking_id"]).status.value == "cancelled"
    state = runtime.get_runtime().simulator.state()
    assert all(c.booking_id is None for c in state.connectors)
    assert (await client.get("/api/v1/resident/bookings/current")).json() is None


# ---- AC4: phê duyệt điều chỉnh vượt phạm vi đồng ý -----------------------------------------


async def _pending_power_cut(client, resident) -> tuple[str, str]:
    """Xe DC của cư dân KHÔNG cho giảm công suất đang sạc; một lệnh tối ưu hạ công suất → phải chờ cư dân."""
    resident("res-a", consent=ConsentScope(allow_power_reduction=False))
    booking = (await client.post("/api/v1/resident/bookings", json=_dc_request())).json()
    rt = runtime.get_runtime()
    state = rt.simulator.state()
    conn = next(c for c in state.connectors if c.booking_id == booking["booking_id"])
    assert conn.power_kw > 30
    cut = Command(
        type=CommandType.SET_POWER,
        connector_id=conn.connector_id,
        power_kw=30,
        booking_id=booking["booking_id"],
        source=CommandSource.OPTIMIZER,
        issued_by="optimizer",
        based_on_schedule_version=state.schedule_version,
        based_on_state_at=state.timestamp,
        created_at=state.timestamp,
        reason="Chia công suất cho xe mới",
    )
    entries = await dispatcher.submit([cut], control_loop.build_guard_context(rt, None), rt.simulator, rt.sinks)
    assert entries[0].approval_id and entries[0].executed is False
    return entries[0].approval_id, conn.connector_id


async def test_adjustment_outside_consent_waits_for_resident(client, station_clock, resident):
    approval_id, connector_id = await _pending_power_cut(client, resident)
    rt = runtime.get_runtime()
    # Chưa ai trả lời → simulator KHÔNG nhận lệnh; có Approval PENDING + Notification cho cư dân.
    assert next(c for c in rt.simulator.state().connectors if c.connector_id == connector_id).power_kw > 30
    assert repository.get_approval(approval_id).status == ApprovalStatus.PENDING
    notes = (await client.get("/api/v1/resident/notifications")).json()
    assert notes[0]["approval_id"] == approval_id
    detail = (await client.get(f"/api/v1/resident/approvals/{approval_id}")).json()
    assert detail["requested_from"] == "res-a"
    decided = await client.patch(f"/api/v1/resident/approvals/{approval_id}", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved"
    log = [d for d in repository.list_decisions(limit=50) if d.approval_id == approval_id]
    executed = [d for d in log if d.executed]
    assert executed and executed[0].approved_by == "res-a" and executed[0].verdict.passed
    again = await client.patch(f"/api/v1/resident/approvals/{approval_id}", json={"decision": "reject"})
    assert again.status_code == 409


async def test_other_resident_cannot_see_or_decide(client, station_clock, resident):
    approval_id, _ = await _pending_power_cut(client, resident)
    resident("res-intruder")
    assert (await client.get(f"/api/v1/resident/approvals/{approval_id}")).status_code == 404
    assert (
        await client.patch(f"/api/v1/resident/approvals/{approval_id}", json={"decision": "approve"})
    ).status_code == 404


async def test_expired_approval_is_never_applied(client, station_clock, resident):
    """AC4 (PRD thắng wireframe "tự áp dụng sau 04:12"): quá hạn → EXPIRED, không tới simulator."""
    approval_id, connector_id = await _pending_power_cut(client, resident)
    rt = runtime.get_runtime()
    station_clock.advance(minutes=rt.config.guard.approval_ttl_minutes + 1)
    expired = control_loop.expire_overdue_approvals(rt)
    assert [a.approval_id for a in expired] == [approval_id]
    assert repository.get_approval(approval_id).status == ApprovalStatus.EXPIRED
    log = [d for d in repository.list_decisions(limit=50) if d.approval_id == approval_id]
    assert not any(d.executed for d in log)
    late = await client.patch(f"/api/v1/resident/approvals/{approval_id}", json={"decision": "approve"})
    assert late.status_code == 409


# ---- AC5: bảo vệ khẩn cấp ------------------------------------------------------------------


async def test_power_drop_is_curtailed_before_replan(client, station_clock, resident, as_role):
    for uid in ("res-a", "res-b"):
        resident(uid)
        assert (await client.post("/api/v1/resident/bookings", json=_dc_request())).status_code == 201
    rt = runtime.get_runtime()
    assert rt.simulator.state().total_power_kw > 70
    from src.models.simulation import Incident
    from src.services.simulation_service import apply_live_incident

    await apply_live_incident(rt, Incident(type="power_limit_change", new_power_limit_kw=40))
    state = rt.simulator.state()
    assert state.available_power_kw == 40
    assert state.total_power_kw / rt.config.power_conversion_efficiency <= 40 + 1e-6
    emergency = [d for d in repository.list_decisions(limit=50) if d.command.source == CommandSource.EMERGENCY]
    assert emergency and all(d.executed for d in emergency)
    resident("res-a")
    kinds = {n["kind"] for n in (await client.get("/api/v1/resident/notifications")).json()}
    assert "emergency_curtailment" in kinds
    as_role(Role.OPERATOR, user_id="op-1")
    overview = (await client.get("/api/v1/operator/station")).json()
    assert any("Nguồn đang giảm" in a for a in overview["alerts"])


# ---- AC6: lệnh sai bị chặn -----------------------------------------------------------------


async def test_blocked_commands_show_up_for_operator(client, station_clock, as_role):
    rt = runtime.get_runtime()
    state = rt.simulator.state()

    def cmd(**kw) -> Command:
        base = {
            "type": CommandType.SET_POWER,
            "connector_id": "AC-01-1",
            "power_kw": 5,
            "source": CommandSource.OPTIMIZER,
            "issued_by": "optimizer",
            "based_on_schedule_version": state.schedule_version,
            "based_on_state_at": state.timestamp,
            "created_at": state.timestamp,
        }
        return Command(**(base | kw))

    bad = [
        cmd(power_kw=50),  # vượt cổng
        cmd(connector_id="DC-01-1", power_kw=200),  # vượt cổng + lưới
        cmd(based_on_schedule_version=state.schedule_version + 9),  # lịch cũ
        cmd(based_on_state_at=state.timestamp - timedelta(minutes=5)),  # dữ liệu cũ
    ]
    entries = await dispatcher.submit(bad, control_loop.build_guard_context(rt, None), rt.simulator, rt.sinks)
    resident_cmd = cmd(connector_id="AC-02-1")
    entries += await dispatcher.submit(
        [resident_cmd], control_loop.build_guard_context(rt, Role.RESIDENT), rt.simulator, rt.sinks
    )
    assert not any(e.executed for e in entries)
    assert rt.simulator.state().total_power_kw == 0
    as_role(Role.OPERATOR, user_id="op-1")
    blocked_page = (await client.get("/api/v1/operator/commands/blocked")).json()
    blocked = blocked_page["items"]
    assert len(blocked) == 5
    assert blocked_page["has_more"] is False and blocked_page["next_cursor"] is None
    rules = {v["rule"] for b in blocked for v in b["verdict"]["violations"]}
    assert {"connector_power_limit", "schedule_version", "stale_state", "permission"} <= rules


# ---- S5/S6: vận hành -----------------------------------------------------------------------


async def test_operator_views_and_manual_assign(client, station_clock, resident, as_role):
    n_ac = sum(c.zone == ChargerZone.AC for c in runtime.primary_station_config().connectors)
    for idx in range(n_ac):
        resident(f"res-ac-{idx}")
        await client.post("/api/v1/resident/bookings", json=_ac_request(hours=3 + idx, soc_now=70, soc_target=80))
    resident("res-c")
    await client.post("/api/v1/resident/bookings", json=_ac_request(hours=10, soc_now=70, soc_target=80))
    as_role(Role.OPERATOR, user_id="op-1")
    overview = (await client.get("/api/v1/operator/station")).json()
    # 18:00 là giờ cao điểm: LP dời việc sạc sang 22:00 (vẫn kịp hạn) nên xe đã cắm nhưng chưa cấp điện.
    assert overview["queue_length"] == 1
    assert sum(1 for c in overview["state"]["connectors"] if c["booking_id"]) == n_ac
    plan = (await client.get("/api/v1/operator/schedule")).json()
    assert plan["queue"] and len(plan["sessions"]) == n_ac + 1
    queued = (await client.get("/api/v1/operator/bookings", params={"status": "queued"})).json()
    assert len(queued) == 1
    detail = (await client.get("/api/v1/operator/connectors/AC-01-1")).json()
    assert detail["booking"] is not None and detail["recent_decisions"]
    events = (await client.get("/api/v1/operator/events")).json()
    assert any(e["type"] == "booking_created" for e in events)
    assert (await client.get("/api/v1/operator/load", params={"hours": 1})).json()
    # Xếp tay vào cổng ĐANG BẬN → Guard chặn; vào cổng DC (sai vùng) → Guard chặn.
    busy = await client.post(
        f"/api/v1/operator/bookings/{queued[0]['booking_id']}/assignments", json={"connector_id": "AC-01-1"}
    )
    assert busy.json()["executed"] is False
    wrong_zone = await client.post(
        f"/api/v1/operator/bookings/{queued[0]['booking_id']}/assignments", json={"connector_id": "DC-01-1"}
    )
    assert wrong_zone.json()["executed"] is False
    replanned = await client.post("/api/v1/operator/schedule/replans")
    assert replanned.status_code == 200 and replanned.json()["version"] > plan["version"]


# ---- FR16: WebSocket -----------------------------------------------------------------------


def _token(user_id: str, role: Role) -> str:
    repository.upsert_user(
        UserRecord(
            user_id=user_id,
            email=f"{user_id}@example.invalid",
            password_hash=auth.hash_password("pw-123456"),
            role=role,
            display_name=user_id,
            created_at=T0,
        )
    )
    return auth.authenticate(f"{user_id}@example.invalid", "pw-123456").access_token


def test_ws_requires_auth_message(clean_db):
    """ADR-006: sai vai trò → 4403; token đúng → nhận ngay station_snapshot; ping → pong."""
    from src.main import app

    resident_token = _token("res-ws", Role.RESIDENT)
    operator_token = _token("op-ws", Role.OPERATOR)
    with TestClient(app) as tc:
        with pytest.raises(WebSocketDisconnect) as closed:
            with tc.websocket_connect("/api/v1/ws/operator") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": resident_token}))
                ws.receive_text()
        assert closed.value.code == 4403
        with tc.websocket_connect("/api/v1/ws/operator") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": operator_token}))
            first = json.loads(ws.receive_text())
            assert first["type"] == "station_snapshot"
            ws.send_text(json.dumps({"type": "ping"}))
            assert json.loads(ws.receive_text())["type"] == "pong"
        with tc.websocket_connect("/api/v1/ws/resident") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": resident_token}))
            assert json.loads(ws.receive_text())["type"] == "schedule_changed"


async def test_resident_stream_never_leaks_other_residents():
    """Bản tin gửi cho cư dân A chỉ tới A (và vận hành), không tới cư dân B."""
    received: dict[str, list] = {"A": [], "B": [], "op": []}

    def sink(name):
        async def send(msg):
            received[name].append(msg.type)

        return send

    ids = [
        realtime.register(sink("A"), Role.RESIDENT, "res-A"),
        realtime.register(sink("B"), Role.RESIDENT, "res-B"),
        realtime.register(sink("op"), Role.OPERATOR, "op-1"),
    ]
    try:
        msg = WsMessage(type=WsMessageType.SCHEDULE_CHANGED, payload={}, sent_at=T0)
        await realtime.broadcast(msg, user_id="res-A")
        await realtime.broadcast(msg, role=Role.OPERATOR)
        assert received == {"A": ["schedule_changed"], "B": [], "op": ["schedule_changed", "schedule_changed"]}
    finally:
        for cid in ids:
            realtime.unregister(cid)


# ---- AC1 / FR2: chat với Agent (LLM giả, dịch vụ THẬT) -------------------------------------


@pytest.fixture
def mock_llm_real_services(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("AGENT_DEMO_SERVICES", "false")
    # LLM giả hiểu "7h sáng mai" theo đồng hồ của nó — khoá về cùng mốc với đồng hồ trạm.
    monkeypatch.setattr("src.llm_chat.mock_llm._now_local", lambda state: T0)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_chat_booking_kwh_matches_fr3(
    synthetic_vehicle_catalog, client, station_clock, resident, mock_llm_real_services
):
    """AC1 + FR2: hỏi lại chỗ thiếu → proposal (kWh do code) → HITL xác nhận → booking thật trong DB."""
    resident("res-chat")
    sid = "chat-ac1"
    t1 = (
        await client.post(
            "/api/v1/chat", json={"message": "Xe DEMO-60 cần 80% pin trước 7h sáng mai", "session_id": sid}
        )
    ).json()
    assert t1["status"] == "answer" and t1["analysis"] == ""
    t2 = (await client.post("/api/v1/chat", json={"message": "Mình đang ở bãi, pin còn 32%", "session_id": sid})).json()
    assert t2["analysis"] == "propose_charging_plan"
    t3 = (await client.post("/api/v1/chat", json={"message": "Chốt lịch này nhé", "session_id": sid})).json()
    assert t3["status"] == "needs_confirmation"
    assert t3["proposal"]["feasible"] is True
    kwh = t3["proposal"]["energy"]["battery_energy_kwh"]
    t4 = (
        await client.patch(
            f"/api/v1/chat/sessions/{sid}", json={"resume": "approve", "quote_id": t3["pending"]["quote_id"]}
        )
    ).json()
    assert t4["status"] == "answer" and t4["analysis"] == "confirm_booking"
    current = (await client.get("/api/v1/resident/bookings/current")).json()
    assert current is not None
    assert current["energy"]["battery_energy_kwh"] == pytest.approx(kwh)
    explanation = (await client.get("/api/v1/resident/explanation")).json()
    assert any(current["booking_id"] in line for line in explanation)


# ---- Nghiệm thu E2E Phase 4 (ADR-019): booking → planning → Guard/HITL → vật lý → trace → KPI --------------------


async def test_e2e_unified_core_acceptance(client, station_clock, resident, as_role):
    """Một luồng xuyên suốt trên runtime thật (HybridStation + Planning Core M3a + Guard + DB test):

    quote có điều kiện → booking → control loop lập lịch → lệnh qua dispatcher (Guard) → vật lý kernel từng phút →
    sự kiện CHARGE_COMPLETED → mọi lệnh truy được về DecisionTrace theo correlation ID → không vi phạm vật lý →
    `/simulation/benchmark` chỉ còn policy của registry, có nguồn / version.
    """
    from src.models.events import EventType

    resident("res-a")
    request = _dc_request(hours=3, soc_now=60)
    quote = (await client.post("/api/v1/resident/quotes", json=request)).json()
    assert quote["feasible"] is True
    assert quote["certainty"] in ("estimate", "conditional") and quote["assumptions"], "quote không được là SLA"
    assert (await client.post("/api/v1/resident/bookings", json=request)).status_code == 201

    rt = runtime.get_runtime()
    seen: list = []
    for _ in range(240):
        station_clock.advance(minutes=1)
        async with rt.lock:
            events = rt.sync_clock()
        seen += events
        await control_loop.on_minute(rt, events)
        if any(e.type == EventType.CHARGE_COMPLETED for e in seen):
            break
    assert any(e.type == EventType.CHARGE_COMPLETED for e in seen), "kernel / backend phải phát CHARGE_COMPLETED"
    assert getattr(rt.simulator, "applied_constraint_violation_count", 0) == 0

    decisions = repository.list_decisions(limit=500)
    executed = [d for d in decisions if d.executed]
    assert executed, "lệnh phải tới trạm qua dispatcher"
    for entry in executed:
        cid = entry.command.correlation_id
        assert cid, f"lệnh {entry.command.command_id} thiếu correlation_id"
        trace = repository.get_decision_trace(cid)
        if entry.command.source != CommandSource.EMERGENCY:
            assert trace is not None and trace.policy_id == "M3a", cid

    as_role(Role.OPERATOR, user_id="op-1")
    kinds = {e["type"] for e in (await client.get("/api/v1/operator/events?limit=200")).json()}
    assert EventType.CHARGE_COMPLETED.value in kinds
    bench = await client.get("/api/v1/simulation/benchmark")
    assert bench.status_code == 200, bench.text
    report = bench.json()
    assert report["source"], "benchmark phải ghi nguồn + version"
    assert {run["strategy"] for run in report["runs"]} <= {"B0", "M2b", "M3a", "M3b"}


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_chat_old_card_cannot_act_on_new_quote(client, station_clock, resident, monkeypatch, decision):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner, make_test_graph

    def tool(name, request):
        return AgentDecision(thought=name, action="tool", tool_name=name, tool_args={"request": request})

    final = AgentDecision(thought="done", action="final", enough_data=True, final_answer="done")
    ac, dc = _ac_request(), _ac_request(zone="DC", soc_target=95)
    graph = make_test_graph(
        ScriptedReasoner(
            [
                tool("propose_charging_plan", ac),
                tool("confirm_booking", ac),
                final,
                tool("propose_charging_plan", dc),
                tool("confirm_booking", dc),
                final,
            ]
        )
    )
    monkeypatch.setattr(routes, "agent", graph)
    resident("res-card")
    session = "card-session"
    path = f"/api/v1/chat/sessions/{session}"

    first = (await client.post("/api/v1/chat", json={"message": "AC 80", "session_id": session})).json()
    assert first["status"] == "needs_confirmation"
    old_id = first["pending"].get("quote_id", "0" * 32)
    assert (await client.patch(path, json={"resume": "reject", "quote_id": old_id})).status_code == 200
    assert repository.list_bookings() == []

    sse = await client.post("/api/v1/chat/stream", json={"message": "DC 95", "session_id": session})
    events = [json.loads(line[6:]) for line in sse.text.splitlines() if line.startswith("data: ")]
    second = next(evt["data"] for evt in events if evt["type"] == "done")
    assert second["status"] == "needs_confirmation"
    stale = await client.patch(path, json={"resume": decision, "quote_id": old_id})
    assert stale.status_code == 409
    assert stale.json()["code"] == "no_pending_confirmation"
    assert repository.list_bookings() == []

    assert (await client.patch(path, json={"resume": "approve"})).status_code == 409
    quote_id = second["pending"]["quote_id"]
    resident("res-other-card")
    assert (await client.patch(path, json={"resume": "approve", "quote_id": quote_id})).status_code == 409
    resident("res-card")
    assert (await client.patch(path + "-other", json={"resume": "approve", "quote_id": quote_id})).status_code == 409
    approved = await client.patch(path, json={"resume": "approve", "quote_id": quote_id})
    assert approved.status_code == 200, approved.text
    assert (await client.patch(path, json={"resume": "approve", "quote_id": quote_id})).status_code == 409
    [booking] = repository.list_bookings()
    assert booking.request.zone == "DC" and booking.request.soc_target == 95
    assert approved.json()["booking"]["booking_id"] == booking.booking_id


async def test_form_cancelled_booking_key_is_not_reexecuted(client, station_clock, resident):
    resident("res-form")
    path = "/api/v1/resident/bookings"
    key = {"Idempotency-Key": "old-key-form"}
    first = await client.post(path, json=_ac_request(), headers=key)
    assert first.status_code == 201
    assert (await client.delete(first.headers["location"])).status_code == 204

    events_before_replay = {
        event.event_id for event in repository.list_events() if event.type == EventType.BOOKING_CREATED
    }
    replay = await client.post(path, json=_ac_request(), headers=key)
    assert replay.status_code == 409
    assert replay.json()["code"] == "booking_conflict"
    mismatch = await client.post(path, json=_ac_request(soc_target=90), headers=key)
    assert mismatch.status_code == 409 and mismatch.json()["code"] == "idempotency_mismatch"
    assert len(repository.list_bookings()) == 1
    assert {
        event.event_id for event in repository.list_events() if event.type == EventType.BOOKING_CREATED
    } == events_before_replay
    fresh = await client.post(path, json=_ac_request(), headers={"Idempotency-Key": "new-key-form"})
    assert fresh.status_code == 201
    assert fresh.json()["booking_id"] != first.json()["booking_id"]


@pytest.mark.parametrize("case", ["ttl", "connector", "window", "cost", "minor_estimate"])
async def test_chat_quote_rechecked_before_booking(client, station_clock, resident, monkeypatch, case):
    from src.api import routes
    from src.llm_chat.nodes import act_node
    from src.llm_chat.schemas import AgentDecision
    from src.services import charging_service
    from tests.conftest import ScriptedReasoner, make_test_graph

    resident("res-drift")
    req = _ac_request()
    decisions = [
        AgentDecision(thought=name, action="tool", tool_name=name, tool_args={"request": req})
        for name in ("propose_charging_plan", "confirm_booking")
    ] + [AgentDecision(thought="done", action="final", enough_data=True, final_answer="done")]
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner(decisions)))
    s3 = (await client.post("/api/v1/chat", json={"message": "Chốt lịch", "session_id": "drift"})).json()
    assert s3["status"] == "needs_confirmation"
    if case == "ttl":
        # Move the confirmation clock, keeping the authoritative station clock fixed.
        from types import SimpleNamespace

        from src.llm_chat.nodes import human_review_node

        monkeypatch.setattr(human_review_node, "time", SimpleNamespace(time=lambda: act_node.time.time() + 901))
    else:
        original = charging_service._what_if

        async def admission_with_drift(*args, **kwargs):
            plan = await original(*args, **kwargs)
            changes = {
                "connector": {"connector_id": "AC-01-99"},
                "window": {"planned_end": plan.planned_end + timedelta(minutes=6)},
                "cost": {"estimated_cost_vnd": plan.estimated_cost_vnd + 100_000},
                "minor_estimate": {"planned_end": plan.planned_end + timedelta(minutes=1)},
            }
            return plan.model_copy(update=changes[case])

        monkeypatch.setattr(charging_service, "_what_if", admission_with_drift)
    approved = await client.patch(
        "/api/v1/chat/sessions/drift", json={"resume": "approve", "quote_id": s3["pending"]["quote_id"]}
    )
    if case == "minor_estimate":
        assert approved.status_code == 200, approved.text
        assert len(repository.list_bookings()) == 1
    else:
        assert approved.status_code == 409, approved.text
        assert approved.json()["code"] == "proposal_expired"
        assert repository.list_bookings() == []


async def test_chat_parallel_confirm_and_cancelled_key_replay(client, station_clock, resident, monkeypatch):
    import asyncio

    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from src.models.charging import ChargeRequest
    from src.services import charging_service
    from tests.conftest import ScriptedReasoner, make_test_graph

    user = resident("res-parallel")
    request = _ac_request()
    final = AgentDecision(thought="done", action="final", enough_data=True, final_answer="done")
    decisions = [
        AgentDecision(thought=name, action="tool", tool_name=name, tool_args={"request": request})
        for name in ("propose_charging_plan", "confirm_booking")
    ] + [final]
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner(decisions * 2)))
    session = "parallel"
    path = f"/api/v1/chat/sessions/{session}"
    reply = (await client.post("/api/v1/chat", json={"message": "Chốt lịch", "session_id": session})).json()
    quote_id = reply["pending"]["quote_id"]
    start, release = asyncio.Event(), asyncio.Event()
    book = charging_service.book
    key_used = None

    async def held_book(*args, **kwargs):
        nonlocal key_used
        key_used = kwargs["idempotency_key"]
        start.set()
        await release.wait()
        return await book(*args, **kwargs)

    monkeypatch.setattr(charging_service, "book", held_book)
    body = {"resume": "approve", "quote_id": quote_id}
    first = asyncio.create_task(client.patch(path, json=body))
    try:
        await asyncio.wait_for(start.wait(), timeout=5)
        duplicate = await client.patch(path, json=body)
        assert duplicate.status_code == 409
        assert repository.list_bookings() == []
    finally:
        release.set()
    approved = await first
    assert approved.status_code == 200, approved.text
    assert key_used is not None
    [booking] = repository.list_bookings()
    assert booking.request == ChargeRequest.model_validate(request)
    assert (await client.delete(f"/api/v1/resident/bookings/{booking.booking_id}")).status_code == 204
    replay = await client.post("/api/v1/resident/bookings", json=request, headers={"Idempotency-Key": key_used})
    assert replay.status_code == 409 and len(repository.list_bookings()) == 1
    second = (await client.post("/api/v1/chat", json={"message": "Đặt lại lịch", "session_id": session})).json()
    assert second["pending"]["quote_id"] != quote_id
    rebooked = await client.patch(path, json={"resume": "approve", "quote_id": second["pending"]["quote_id"]})
    assert rebooked.status_code == 200, rebooked.text
    assert len(repository.list_bookings(user.user_id)) == 2


@pytest.mark.parametrize("case", ["zone", "soc_now", "vehicle", "hidden", "invalid_quote", "infeasible", "parse"])
async def test_chat_refuses_unapproved_or_unusable_quote(client, station_clock, resident, monkeypatch, case):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from src.llm_chat.tools import TOOL_REGISTRY
    from tests.conftest import ScriptedReasoner, make_test_graph

    resident("res-unusable")
    request = _ac_request()

    def tool(name, req):
        return AgentDecision(thought=name, action="tool", tool_name=name, tool_args={"request": req})

    quote, confirm = "propose_charging_plan", "confirm_booking"
    decisions = [tool(quote, request)]
    if case == "parse":
        original = TOOL_REGISTRY[quote]

        class InvalidSecondResult:
            called = False

            async def ainvoke(self, args, config):
                if self.called:
                    return "not JSON"
                self.called = True
                return await original.ainvoke(args, config)

        monkeypatch.setitem(TOOL_REGISTRY, quote, InvalidSecondResult())
        decisions.append(tool(quote, request))
    elif case in ("infeasible", "invalid_quote"):
        decisions.append(tool(quote, _ac_request(hours=1) if case == "infeasible" else {**request, "mode": "invalid"}))
    confirm_changes = {
        "zone": {"zone": "DC", "soc_target": 95},
        "soc_now": {"soc_now": 50},
        "vehicle": {"vehicle_model": "DEMO-60"},
        "hidden": {"resident_id": "somebody-else"},
    }
    decisions += [
        tool(confirm, request | confirm_changes.get(case, {})),
        AgentDecision(thought="done", action="final", enough_data=True, final_answer="done"),
    ]
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner(decisions)))
    reply = await client.post("/api/v1/chat", json={"message": "Chốt lịch", "session_id": "invalid-quote"})
    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "answer"
    assert reply.json()["pending"] is None
    assert repository.list_bookings() == []


async def test_chat_returns_committed_receipt_if_finalizer_fails(client, station_clock, resident, monkeypatch):
    from src.api import routes
    from src.llm_chat.graph import build_graph
    from src.llm_chat.guardrails import GuardrailViolation
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner

    resident("res-receipt")
    request = _ac_request()
    decisions = [
        AgentDecision(thought=name, action="tool", tool_name=name, tool_args={"request": request}, enough_data=done)
        for name, done in (("propose_charging_plan", False), ("confirm_booking", True))
    ]

    async def broken_finalizer(*args, **kwargs):
        assert len(repository.list_bookings()) == 1
        raise GuardrailViolation("unsafe_output", "private-finalizer-text")

    monkeypatch.setattr(
        routes, "agent", build_graph(reason_fn=ScriptedReasoner(decisions), generate_fn=broken_finalizer)
    )
    reply = (await client.post("/api/v1/chat", json={"message": "Chốt lịch", "session_id": "receipt"})).json()
    assert reply["status"] == "needs_confirmation"
    body = {"resume": "approve", "quote_id": reply["pending"]["quote_id"]}
    confirmed = await client.patch("/api/v1/chat/sessions/receipt", json=body)
    assert confirmed.status_code == 200, confirmed.text
    [booking] = repository.list_bookings()
    assert confirmed.json()["booking"]["booking_id"] == booking.booking_id
    assert "private-finalizer-text" not in confirmed.text
    assert (await client.patch("/api/v1/chat/sessions/receipt", json=body)).status_code == 409
    assert len(repository.list_bookings()) == 1
