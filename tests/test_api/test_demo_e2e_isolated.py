"""Isolated full-stack backend E2E tests for Demo 3D Integration (G4 + G5).

Runs against temporary SQLite (`tests/__init__.py` + `clean_db`), real JWT auth
(`/api/v1/auth/login`), real HybridStation/M3a/Guard runtime, real S9 replay
engine (`/api/v1/demo/replay`), real AI-4 grounding engine, and real Operator
WebSocket (`/api/v1/ws/operator`) + incident broadcast.

Only the LLM decision seam is mocked (`ScriptedReasoner` / `StructuredProvider`)
so offline E2E runs without external API keys.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.api import routes
from src.config import get_settings
from src.llm_chat.graph import build_graph
from src.llm_chat.schemas import AgentDecision
from src.models.charging import ConsentScope
from src.models.control import Role
from src.models.identity import UserRecord
from src.services import auth, repository, runtime
from tests.conftest import ScriptedReasoner, make_test_graph

VN = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 23, 18, 0, tzinfo=VN)
DEMO_PASSWORD = "isolated-demo-pass-123"


def _seed_user(user_id: str, email: str, role: Role, consent: ConsentScope | None = None) -> None:
    repository.upsert_user(
        UserRecord(
            user_id=user_id,
            email=email,
            password_hash=auth.hash_password(DEMO_PASSWORD),
            role=role,
            display_name=f"E2E {role.value}",
            vehicle_model="VF8_NEW_2026" if role == Role.RESIDENT else None,
            consent=consent or ConsentScope(),
            created_at=T0,
        )
    )


def _parse_sse_done(body_text: str) -> dict:
    events = [json.loads(line[6:]) for line in body_text.splitlines() if line.startswith("data: ")]
    assert any(ev["type"] == "status" for ev in events), events
    assert events[-1]["type"] == "done", events
    return events[-1]["data"]


async def test_e2e_dual_role_ai1_booking_clone_replay_and_ai4_why(client, clean_db, monkeypatch):
    """Dual-role auth → AI-1 HITL booking → clone into isolated S9 replay → AI-4 grounded WHY."""
    from src.main import app

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    get_settings.cache_clear()

    clock = SimpleNamespace(at=T0)
    monkeypatch.setattr(runtime, "_live_clock", lambda _config: lambda: clock.at)
    runtime.reset_runtime()

    try:
        async with app.router.lifespan_context(app):
            _seed_user("res-e2e-1", "resident-e2e@chargepilot.local", Role.RESIDENT, ConsentScope())
            _seed_user("op-e2e-1", "operator-e2e@chargepilot.local", Role.OPERATOR)

            # 1. Demo capability check + Simultaneous Resident/Operator demo login
            cap = await client.get("/api/v1/demo/capability")
            assert cap.status_code == 200, cap.text
            assert cap.json() == {"protocol": "chargepilot-demo-v1", "live_profile": "hybrid_9port"}
            assert cap.headers.get("cache-control") == "no-store"

            res_login = await client.post(
                "/api/v1/demo/login",
                json={"email": "resident-e2e@chargepilot.local", "password": DEMO_PASSWORD},
            )
            op_login = await client.post(
                "/api/v1/demo/login",
                json={"email": "operator-e2e@chargepilot.local", "password": DEMO_PASSWORD},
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

            # 3. Resident is forbidden from /api/v1/demo/replay (role boundary)
            forbidden = await client.post(
                "/api/v1/demo/replay",
                headers=res_headers,
                json={"scenario_id": "hybrid_evening"},
            )
            assert forbidden.status_code == 403

            # 4. Operator runs S9 recomputed replay cloning the Resident booking + urgent EV + incident
            live_before = runtime.get_runtime().simulator.state().model_copy(deep=True)
            bookings_before = repository.list_bookings()

            replay_resp = await client.post(
                "/api/v1/demo/replay",
                headers=op_headers,
                json={
                    "scenario_id": "hybrid_evening",
                    "seed": 42,
                    "revision": 5,
                    "incidents": [
                        {"at_minute": 420, "type": "power_limit_change", "new_power_limit_kw": 150.0},
                        {"at_minute": 540, "type": "power_limit_change", "new_power_limit_kw": 260.0},
                    ],
                    "urgent_minutes": [450],
                    "hero_override": {
                        "display_name": "Resident E2E Clone",
                        "vehicle_model": "VF8_NEW_2026",
                        "zone": "AC",
                        "mode": "walk_in",
                        "soc_now": 52,
                        "soc_target": 85,
                        "arrival_minute": 480,
                        "deadline_minute": 1110,
                        "source_booking_id": booking_id,
                        "consent_max_delay_minutes": booking["consent"]["max_start_delay_minutes"],
                        "allow_power_reduction": booking["consent"]["allow_power_reduction"],
                        "emergency_curtailment": booking["consent"]["emergency_curtailment"],
                    },
                },
            )
            assert replay_resp.status_code == 200, replay_resp.text
            assert replay_resp.headers.get("cache-control") == "no-store"
            bundle = replay_resp.json()
            assert bundle["urgentMinutes"] == [450]
            assert bundle["hero"]["mode"] == "walk_in"
            assert bundle["hero"]["source_booking_id"] == booking_id
            for side in ("left", "right"):
                prov = bundle[side]["provenance"]
                assert prov["profileId"] == "S9"
                assert prov["incidents"] == {"planned": 2, "applied": 2, "skipped": 0}
                max_out = max(f["gridOutputKw"] for f in bundle[side]["frames"][:-1])
                assert bundle[side]["finalKpis"]["peakLoadKw"] == pytest.approx(max_out, abs=0.000501)
                frame_500 = bundle[side]["frames"][500]
                assert frame_500["sourceLabel"] == "Replay tính lại"
                hero_matches = [v for v in frame_500["vehicles"] if v["isHero"]]
                assert len(hero_matches) == 1
                assert hero_matches[0]["sourceBookingId"] == booking_id
                assert hero_matches[0]["deadlineIso"].endswith("06:30:00+07:00")
                assert any(v["bookingId"] == "demo-urgent-450" for v in frame_500["vehicles"])

            # Zero mutation on live station or DB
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
    """Real Operator WS /api/v1/ws/operator: 4403 for Resident, /demo/login & /demo/incidents -> WS event."""
    from src.main import app

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("CHARGEPILOT_DEMO_ENABLED", "1")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    get_settings.cache_clear()

    try:
        _seed_user("res-ws-e2e", "res-ws-e2e@chargepilot.local", Role.RESIDENT)
        _seed_user("op-ws-e2e", "op-ws-e2e@chargepilot.local", Role.OPERATOR)
        with TestClient(app) as tc:
            res_token = tc.post(
                "/api/v1/demo/login",
                json={"email": "res-ws-e2e@chargepilot.local", "password": DEMO_PASSWORD},
            ).json()["access_token"]
            op_token = tc.post(
                "/api/v1/demo/login",
                json={"email": "op-ws-e2e@chargepilot.local", "password": DEMO_PASSWORD},
            ).json()["access_token"]

            # Resident token rejected with 4403 on Operator WS
            with pytest.raises(WebSocketDisconnect) as closed:
                with tc.websocket_connect("/api/v1/ws/operator") as ws:
                    ws.send_text(json.dumps({"type": "auth", "token": res_token}))
                    ws.receive_text()
            assert closed.value.code == 4403

            # Resident forbidden and requests above the S9 grid limit are rejected.
            assert (
                tc.post(
                    "/api/v1/demo/incidents",
                    headers={"Authorization": f"Bearer {res_token}"},
                    json={"type": "power_limit_change", "new_power_limit_kw": 40.0},
                ).status_code
                == 403
            )
            assert (
                tc.post(
                    "/api/v1/demo/incidents",
                    headers={"Authorization": f"Bearer {op_token}"},
                    json={"type": "power_limit_change", "new_power_limit_kw": 261.0},
                ).status_code
                == 422
            )

            # Operator connects, receives station_snapshot, triggers incident via /demo/incidents, receives WS event
            with tc.websocket_connect("/api/v1/ws/operator") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": op_token}))
                snapshot_msg = json.loads(ws.receive_text())
                assert snapshot_msg["type"] == "station_snapshot"
                assert len(snapshot_msg["payload"]["state"]["connectors"]) == 9

                inc_resp = tc.post(
                    "/api/v1/demo/incidents",
                    headers={"Authorization": f"Bearer {op_token}"},
                    json={"type": "power_limit_change", "new_power_limit_kw": 40.0},
                )
                assert inc_resp.status_code == 202, inc_resp.text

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
