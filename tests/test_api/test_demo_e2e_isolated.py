"""Isolated Showcase workflows with real PostgreSQL, role JWT, Live, AI grounding and Battle.

Only the LLM decision seam is mocked for offline execution.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from starlette.websockets import WebSocketDisconnect

from src.api import routes
from src.config import get_settings
from src.llm_chat.graph import build_graph
from src.llm_chat.schemas import AgentDecision
from src.models.simulation import Incident
from src.services import repository, runtime, simulation_service
from tests.conftest import ScriptedReasoner, make_test_graph

VN = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 23, 18, 0, tzinfo=VN)


def _parse_sse_done(body_text: str) -> dict:
    events = [json.loads(line[6:]) for line in body_text.splitlines() if line.startswith("data: ")]
    assert any(ev["type"] == "status" for ev in events), events
    assert events[-1]["type"] == "done", events
    return events[-1]["data"]


async def test_e2e_dual_role_booking_battle_and_ai4_why(client, clean_db, monkeypatch):
    """Persona JWTs → HITL booking → isolated Battle → grounded AI-4 WHY."""
    from src.main import app

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_HOST", "127.0.0.1")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    get_settings.cache_clear()

    clock = SimpleNamespace(at=T0)
    monkeypatch.setattr(runtime, "_live_clock", lambda _config: lambda: clock.at)
    runtime.reset_runtime()

    try:
        async with app.router.lifespan_context(app):
            cap = await client.get("/api/v1/demo/capability")
            assert cap.status_code == 200, cap.text
            assert cap.json() == {"protocol": "chargepilot-demo-v1", "live_profile": "hybrid_9port"}
            assert cap.headers.get("cache-control") == "no-store"

            transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
            async with AsyncClient(transport=transport, base_url="http://localhost:8000") as local:
                res_login = await local.post(
                    "/api/v1/demo/session", json={"persona_id": "resident-minh", "role": "resident"}
                )
                op_login = await local.post(
                    "/api/v1/demo/session", json={"persona_id": "operator-an", "role": "operator"}
                )
            assert res_login.status_code == 200, res_login.text
            assert op_login.status_code == 200, op_login.text
            assert res_login.headers.get("cache-control") == "no-store"
            assert op_login.headers.get("cache-control") == "no-store"
            res_data = res_login.json()
            op_data = op_login.json()
            assert res_data["role"] == "resident"
            assert op_data["role"] == "operator"
            assert res_data["access_token"] != op_data["access_token"]

            res_headers = {"Authorization": f"Bearer {res_data['access_token']}"}
            op_headers = {"Authorization": f"Bearer {op_data['access_token']}"}

            # 2. Resident AI-1 Chat stream -> HITL quote -> explicit human confirm -> DB booking
            req = {
                "vehicle_model": "VF8_NEW_2026",
                "soc_now": 52,
                "soc_target": 85,
                "deadline": (T0 + timedelta(hours=12, minutes=30)).isoformat(),
                "mode": "walk_in",
                "zone": "AC",
            }
            decisions = [
                AgentDecision(thought=tool, action="tool", tool_name=tool, tool_args={"request": req})
                for tool in ("propose_charging_plan", "confirm_booking")
            ] + [AgentDecision(thought="done", action="final", enough_data=True, final_answer="Đã giữ lịch sạc")]
            monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner(decisions)))

            stream_resp = await client.post(
                "/api/v1/chat/stream",
                headers=res_headers,
                json={"message": "Đặt sạc VF8 từ 52% lên 85% đến 06:30 sáng mai", "session_id": "e2e-res"},
            )
            assert stream_resp.status_code == 200, stream_resp.text
            pending_reply = _parse_sse_done(stream_resp.text)
            assert pending_reply["status"] == "needs_confirmation"
            quote_id = pending_reply["pending"]["quote_id"]
            assert repository.list_bookings() == []

            confirmed = await client.patch(
                "/api/v1/chat/sessions/e2e-res",
                headers=res_headers,
                json={"resume": "approve", "quote_id": quote_id},
            )
            assert confirmed.status_code == 200, confirmed.text
            current_resp = await client.get("/api/v1/resident/bookings/current", headers=res_headers)
            assert current_resp.status_code == 200
            booking = current_resp.json()
            assert booking is not None
            booking_id = booking["booking_id"]

            request = {"scenario_id": "hybrid_evening", "left_policy_id": "B0", "right_policy_id": "M3a"}
            forbidden = await client.post("/api/v1/demo/battle", headers=res_headers, json=request)
            assert forbidden.status_code == 403

            live_before = runtime.get_runtime().simulator.state().model_copy(deep=True)
            bookings_before = repository.list_bookings()
            response = await client.post("/api/v1/demo/battle", headers=op_headers, json=request)
            assert response.status_code == 200, response.text
            assert response.headers.get("cache-control") == "no-store"

            bundle = response.json()
            assert bundle["sourceKind"] == "battle"
            assert bundle["left"]["provenance"]["workloadHash"] == bundle["right"]["provenance"]["workloadHash"]
            for side in ("left", "right"):
                trace = bundle[side]
                assert trace["provenance"]["profileId"] == "hybrid_9port"
                max_out = max(frame["gridOutputKw"] for frame in trace["frames"][:-1])
                assert trace["finalKpis"]["peakLoadKw"] == pytest.approx(max_out, abs=0.000501)
                assert all(
                    v["bookingId"] != booking_id and v["sourceBookingId"] is None
                    for frame in trace["frames"]
                    for v in frame["vehicles"]
                )

            assert runtime.get_runtime().simulator.state() == live_before
            assert repository.list_bookings() == bookings_before

            # 5. Operator AI-4 grounded WHY over real chat/stream + grounding gate (LLM boundary only mocked)
            planned = iter(
                [
                    {
                        "thought": "need station risk reason",
                        "action": "tool",
                        "tool_name": "copilot_why",
                        "tool_args": {"kind": "why", "subject": "station", "topic": "deadline_risk"},
                        "enough_data": False,
                    },
                    {
                        "thought": "complete",
                        "action": "final",
                        "final_answer": "Ignored ungrounded text",
                        "enough_data": True,
                    },
                ]
            )

            class _StructuredProvider:
                async def ainvoke(self, _prompt):
                    return AgentDecision.model_validate(next(planned))

            monkeypatch.setattr(routes, "agent", build_graph())
            monkeypatch.setattr(
                "src.llm_chat.nodes.reason_node.get_structured_llm",
                lambda _task, _schema: _StructuredProvider(),
            )

            ai4_resp = await client.post(
                "/api/v1/chat/stream",
                headers=op_headers,
                json={"message": "Vì sao trạm có nguy cơ trễ hạn?", "session_id": "e2e-op-ai4"},
            )
            assert ai4_resp.status_code == 200, ai4_resp.text
            ai4_done = _parse_sse_done(ai4_resp.text)
            assert ai4_done["status"] == "answer"
            assert ai4_done["advisory"] and ai4_done["advisory"][0]["result"]["evidence_refs"]
    finally:
        get_settings.cache_clear()


def test_e2e_operator_live_ws_and_incident_broadcast(clean_db, monkeypatch):
    """Operator gets Live WS messages, while a Resident persona is rejected with 4403."""
    from src.main import app

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_HOST", "127.0.0.1")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    get_settings.cache_clear()

    try:
        with TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 50000)) as tc:
            res_token = (
                tc.post(
                    "/api/v1/demo/session",
                    json={"persona_id": "resident-minh", "role": "resident"},
                )
                .raise_for_status()
                .json()["access_token"]
            )
            op_token = (
                tc.post(
                    "/api/v1/demo/session",
                    json={"persona_id": "operator-an", "role": "operator"},
                )
                .raise_for_status()
                .json()["access_token"]
            )

            # Resident token rejected with 4403 on Operator WS
            with pytest.raises(WebSocketDisconnect) as closed:
                with tc.websocket_connect("/api/v1/ws/operator") as ws:
                    ws.send_text(json.dumps({"type": "auth", "token": res_token}))
                    ws.receive_text()
            assert closed.value.code == 4403

            with tc.websocket_connect("/api/v1/ws/operator") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": op_token}))
                snapshot_msg = json.loads(ws.receive_text())
                assert snapshot_msg["type"] == "station_snapshot"
                assert len(snapshot_msg["payload"]["state"]["connectors"]) == 9

                ws.send_json({"type": "ping"})
                assert ws.receive_json()["type"] == "pong"
                tc.portal.call(
                    simulation_service.apply_live_incident,
                    runtime.get_runtime(),
                    Incident(type="power_limit_change", new_power_limit_kw=40),
                )

                received = []
                for _ in range(5):
                    msg = json.loads(ws.receive_text())
                    received.append(msg)
                    if msg["type"] == "event" and msg["payload"]["type"] == "power_limit_changed":
                        break
                assert any(
                    m["type"] == "event"
                    and m["payload"]["type"] == "power_limit_changed"
                    and m["payload"]["new_power_limit_kw"] == 40.0
                    for m in received
                ), received
    finally:
        get_settings.cache_clear()
