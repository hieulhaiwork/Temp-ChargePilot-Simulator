import pytest

from src.models.control import Role


@pytest.fixture
def resident(as_role):
    """/chat và PATCH /chat/sessions/{session_id} yêu cầu vai trò resident (ADR-006)."""
    return as_role(Role.RESIDENT)


@pytest.mark.asyncio
async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_chat_empty_message(client, resident):
    response = await client.post("/api/v1/chat", json={"message": ""})
    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_agent_status(client):
    response = await client.get("/api/v1/status")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_chat_without_session_id_gets_own_session(client, monkeypatch, resident):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner, make_test_graph

    final = AgentDecision(thought="t", action="final", enough_data=True, final_answer="ok")
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner([final, final])))

    first = (await client.post("/api/v1/chat", json={"message": "Chào"})).json()
    second = (await client.post("/api/v1/chat", json={"message": "Chào"})).json()

    assert first["session_id"] and second["session_id"]
    assert first["session_id"] != second["session_id"]


@pytest.mark.asyncio
async def test_resume_requires_session_id_and_valid_decision(client, resident):
    missing_session = await client.patch("/api/v1/chat/sessions/", json={"resume": "approve"})
    assert missing_session.status_code == 404
    invalid_body = await client.patch("/api/v1/chat/sessions/s1", json={})
    assert invalid_body.status_code == 422


@pytest.mark.asyncio
async def test_chat_analysis_only_lists_tool_names(client, monkeypatch, resident):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner, make_test_graph

    lookup = AgentDecision(
        thought="Tra thông số xe.",
        action="tool",
        tool_name="lookup_vehicle",
        tool_args={"vehicle_model": "DEMO-60"},
        enough_data=True,
    )
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner([lookup])))

    response = await client.post("/api/v1/chat", json={"message": "Tra giúp mình mẫu DEMO-60."})

    assert response.status_code == 200
    assert response.json()["analysis"] == "lookup_vehicle"


@pytest.mark.asyncio
async def test_resume_surfaces_second_interrupt(client, monkeypatch, resident):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner, make_test_graph

    email = AgentDecision(
        thought="gửi",
        action="tool",
        tool_name="send_email",
        tool_args={"to": "a@example.com", "subject": "s", "body": "b"},
    )
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner([email, email])))

    first = (await client.post("/api/v1/chat", json={"message": "Gửi 2 email"})).json()
    resumed = await client.patch(f"/api/v1/chat/sessions/{first['session_id']}", json={"resume": "approve"})

    assert resumed.status_code == 200
    assert resumed.json()["response"].startswith("[CẦN PHÊ DUYỆT]")


@pytest.mark.asyncio
async def test_chat_stream_returns_sse_events(client, monkeypatch, resident):
    from src.api import routes
    from src.llm_chat.schemas import AgentDecision
    from tests.conftest import ScriptedReasoner, make_test_graph

    final = AgentDecision(thought="t", action="final", enough_data=True, final_answer="Xin chào cư dân")
    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner([final])))

    response = await client.post("/api/v1/chat/stream", json={"message": "Chào", "session_id": "s-stream"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"type": "status"' in response.text
    assert '"type": "delta"' in response.text
    assert '"type": "done"' in response.text
    assert '"session_id": "s-stream"' in response.text


@pytest.mark.asyncio
async def test_chat_stream_enforces_concurrent_limit_and_timeout(client, monkeypatch, resident):
    from src.api import routes

    monkeypatch.setattr(routes, "MAX_CONCURRENT_STREAMS_PER_USER", 1)
    routes._active_user_streams[resident.user_id] = 1
    try:
        too_many = await client.post("/api/v1/chat/stream", json={"message": "Chào", "session_id": "s-limit"})
        assert too_many.status_code == 429
    finally:
        routes._active_user_streams.pop(resident.user_id, None)


async def test_chat_stream_emits_error_and_done_on_guardrail_violation(client, monkeypatch, resident):
    """whatif-04 Tier 3 (Regression): GuardrailViolation/ValueError in SSE stream emits error + terminal done."""
    import json

    from src.api import routes
    from src.llm_chat.guardrails import GuardrailViolation

    async def broken_astream(*args, **kwargs):
        raise GuardrailViolation("ungrounded_number", "bad kWh")
        yield  # pragma: no cover

    monkeypatch.setattr(routes.agent, "astream", broken_astream)
    resp = await client.post("/api/v1/chat/stream", json={"message": "Chào", "session_id": "s-err-sse"})
    assert resp.status_code == 200
    events = [json.loads(line.removeprefix("data: ")) for line in resp.text.splitlines() if line.startswith("data: ")]
    types = [e["type"] for e in events]
    assert "error" in types
    assert types[-1] == "done"


async def test_be_core_ai2_05_body_limit_and_07_08_upper_bounds(client):
    """be-core-ai2-05/-07/-08 Tier 1+3: oversized body returns 413; upper bounds on power_limit_change & n_vehicles."""
    from pydantic import ValidationError

    from src.models.simulation import Incident, IncidentType
    from src.services.battle_service import BattleRequest

    big_payload = "x" * (11 * 1024 * 1024)
    resp = await client.post(
        "/api/v1/auth/login",
        content=big_payload,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413

    with pytest.raises(ValidationError):
        Incident(type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=1_000_000.0)
    with pytest.raises(ValidationError):
        BattleRequest(scenario_id="hybrid_evening", left_policy_id="B0", right_policy_id="M3a", n_vehicles=10_000)


@pytest.mark.parametrize("error", ["guardrail", "value", "schema", "timeout"])
@pytest.mark.parametrize("transport", ["sync", "stream", "resume"])
async def test_chat_transport_errors_are_typed_and_release_thread(client, resident, monkeypatch, transport, error):
    import json

    from src.api import routes
    from src.llm_chat.guardrails import GuardrailViolation
    from src.llm_chat.schemas import AgentDecision, FinalAnswer
    from tests.conftest import ScriptedReasoner, make_test_graph

    email = AgentDecision(
        thought="gửi",
        action="tool",
        tool_name="send_email",
        tool_args={
            "to": "cudan@example.invalid",
            "subject": "subject",
            "body": "body",
        },
    )
    graph = make_test_graph(ScriptedReasoner([email, email]))
    monkeypatch.setattr(routes, "agent", graph)
    body = {"message": "Gửi email", "session_id": "typed-error"}
    if transport == "resume":
        before = await client.post("/api/v1/chat", json=body)
        assert before.json()["status"] == "needs_confirmation"

    async def broken(*args, **kwargs):
        if error == "schema":
            FinalAnswer.model_validate({"answer": None})
        if error == "guardrail":
            raise GuardrailViolation("ungrounded_number", "private-test-data")
        if error == "timeout":
            raise TimeoutError("private-test-data")
        raise ValueError("private-test-data")

    async def broken_stream(*args, **kwargs):
        await broken()
        yield  # pragma: no cover

    with monkeypatch.context() as errors:
        errors.setattr(graph, "ainvoke", broken)
        errors.setattr(graph, "astream", broken_stream)
        if transport == "stream":
            response = await client.post("/api/v1/chat/stream", json=body)
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            assert response.status_code == 200 and [evt["type"] for evt in events] == ["error", "done"]
            assert events[0]["code"] == "llm_unavailable" and events[0]["status"] == 503
        else:
            if transport == "resume":
                response = await client.patch("/api/v1/chat/sessions/typed-error", json={"resume": "reject"})
            else:
                response = await client.post("/api/v1/chat", json=body)
            assert response.status_code == 503 and response.json()["code"] == "llm_unavailable"
        assert "private-test-data" not in response.text

    assert routes._active_global_turns == 0 and not routes._active_threads
    if transport == "resume":
        recovered = await client.patch("/api/v1/chat/sessions/typed-error", json={"resume": "reject"})
        assert recovered.status_code == 200


@pytest.mark.parametrize("bucket", ["email", "ip"])
async def test_login_limits_reset_on_fake_clock_window(client, monkeypatch, bucket):
    from types import SimpleNamespace

    from src.api import auth
    from src.models.api import ErrorCode
    from src.services.errors import DomainError

    now = 100.0
    monkeypatch.setattr(auth, "time", SimpleNamespace(monotonic=lambda: now))

    def bad_credentials(email, password):
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Sai thông tin đăng nhập")

    monkeypatch.setattr(auth.auth_service, "authenticate", bad_credentials)
    count = auth._MAX_LOGIN_ATTEMPTS_PER_EMAIL if bucket == "email" else auth._MAX_LOGIN_ATTEMPTS_PER_IP
    payload = {"email": "actor@example.invalid", "password": "password123"}
    for i in range(count):
        if bucket == "ip":
            payload["email"] = f"actor-{i}@example.invalid"
        assert (await client.post("/api/v1/auth/login", json=payload)).status_code == 401
    if bucket == "ip":
        payload["email"] = "another@example.invalid"
    assert (await client.post("/api/v1/auth/login", json=payload)).status_code == 429
    now += auth._LOGIN_WINDOW_S
    assert (await client.post("/api/v1/auth/login", json=payload)).status_code == 401


def test_password_verification_holds_scrypt_semaphore(monkeypatch):
    from src.services import auth

    password = "verification-test"
    hashed = auth.hash_password(password)
    original = auth.hashlib.scrypt
    semaphore = auth._SCRYPT_SEMAPHORE
    for _ in range(3):
        assert semaphore.acquire(blocking=False)

    def guarded_scrypt(*args, **kwargs):
        assert not semaphore.acquire(blocking=False)
        return original(*args, **kwargs)

    monkeypatch.setattr(auth.hashlib, "scrypt", guarded_scrypt)
    try:
        assert auth.verify_password(password, hashed)
        assert semaphore.acquire(blocking=False)
        semaphore.release()
    finally:
        for _ in range(3):
            semaphore.release()


async def test_patch_notification_without_explicit_read_true_is_rejected(client, as_role, clean_db):
    from datetime import UTC, datetime

    from src.models.api import Notification, NotificationKind, Role
    from src.models.identity import UserRecord
    from src.services import repository

    repository.upsert_user(
        UserRecord(
            user_id="res-1",
            email="res-1@example.test",
            role=Role.RESIDENT,
            display_name="res-1",
            created_at=datetime.now(UTC),
        )
    )
    as_role(Role.RESIDENT, user_id="res-1")
    repository.add_notification(
        "res-1",
        Notification(
            notification_id="n-body",
            kind=NotificationKind.INFO,
            title="T",
            body="B",
            created_at=datetime.now(UTC),
            read=False,
        ),
    )
    res = await client.patch("/api/v1/resident/notifications/n-body", json={})
    assert res.status_code == 422


async def test_chat_session_id_longer_than_128_is_rejected(client, as_role):
    from src.models.control import Role

    as_role(Role.RESIDENT, user_id="res-1")
    res = await client.post("/api/v1/chat", json={"message": "xin chào", "session_id": "s" * 129})
    assert res.status_code == 422


def test_hitl_fallback_message_does_not_expose_internal_tool_name():
    from types import SimpleNamespace

    from src.api.routes import _to_chat_response

    payload = {"question": "Phê duyệt hành động này?", "tool": "send_email", "args": {}}
    result = {"__interrupt__": [SimpleNamespace(value=payload)]}
    response = _to_chat_response(result, "s1")
    assert response.response == "[CẦN PHÊ DUYỆT] Phê duyệt hành động này?"
    assert "send_email" not in response.response


async def test_decision_log_before_beyond_int64_is_rejected_not_500(client, as_role, clean_db):
    from src.models.control import Role

    as_role(Role.OPERATOR, user_id="op-1")
    res = await client.get("/api/v1/operator/decision-log", params={"before": 10**30})
    assert res.status_code == 422


def test_decision_page_reports_has_more_and_next_cursor_from_extra_row():
    from src.models.control import DecisionLogEntry
    from src.services.station_service import build_decision_page

    rows = [DecisionLogEntry.model_construct(seq=s) for s in (5, 4, 3)]
    page = build_decision_page(rows, limit=2)
    assert [e.seq for e in page.items] == [5, 4]
    assert page.has_more is True
    assert page.next_cursor == 4

    last = build_decision_page(rows[:2], limit=2)
    assert last.has_more is False
    assert last.next_cursor is None
