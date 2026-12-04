"""Test HITL interrupt — tên test đọc như spec (pattern team 008 Buddy).

Risky tool send_email PHẢI dừng graph chờ human; approve mới chạy,
reject thì tool bị chặn và graph vẫn kết thúc có kiểm soát.
"""

import pytest
from langgraph.types import Command

from src.llm_chat.schemas import AgentDecision
from tests.conftest import ScriptedReasoner, make_test_graph

CONFIG = {"configurable": {"thread_id": "hitl-thread"}}


def _email_decision() -> AgentDecision:
    return AgentDecision(
        thought="gửi email xác nhận",
        action="tool",
        tool_name="send_email",
        tool_args={"to": "hocvien@example.com", "subject": "Xác nhận", "body": "OK"},
    )


def _final() -> AgentDecision:
    return AgentDecision(thought="đủ rồi", action="final", enough_data=True, final_answer="xong")


@pytest.mark.asyncio
async def test_risky_tool_interrupts_and_runs_only_after_approval():
    reasoner = ScriptedReasoner([_email_decision(), _final()])
    graph = make_test_graph(reasoner)

    result = await graph.ainvoke({"query": "Gửi email xác nhận cho học viên"}, config=CONFIG)
    assert "__interrupt__" in result, "send_email phải dừng graph chờ human review"

    resumed = await graph.ainvoke(Command(resume="approve"), config=CONFIG)
    assert resumed["human_decisions"] == [{"tool": "send_email", "decision": "approve"}]
    assert "Email sent to 'hocvien@example.com'" in resumed["tool_trace"][-1]["output"]
    assert "FAKE ANSWER" in resumed["response"]


@pytest.mark.asyncio
async def test_rejected_risky_tool_is_blocked_and_graph_still_terminates():
    reasoner = ScriptedReasoner([_email_decision(), _final()])
    graph = make_test_graph(reasoner)

    await graph.ainvoke({"query": "Gửi email gì đó"}, config=CONFIG)
    resumed = await graph.ainvoke(Command(resume="reject"), config=CONFIG)

    assert resumed["human_decisions"][0]["decision"] == "reject"
    assert resumed["tool_trace"][-1]["output"] == "BLOCKED_BY_HUMAN"
    assert "Email sent" not in resumed["tool_trace"][-1]["output"]
    assert "FAKE ANSWER" in resumed["response"]


@pytest.mark.asyncio
async def test_safe_tool_never_interrupts():
    reasoner = ScriptedReasoner(
        [
            AgentDecision(thought="calc", action="tool", tool_name="calculate", tool_args={"expression": "1+1"}),
            _final(),
        ]
    )
    graph = make_test_graph(reasoner)
    result = await graph.ainvoke({"query": "Tính 1+1"}, config=CONFIG)
    assert "__interrupt__" not in result
    assert result["tool_trace"][0]["output"] == "2"


class _BrokenTool:
    def invoke(self, args):
        raise RuntimeError("SMTP từ chối người nhận")


@pytest.mark.asyncio
async def test_approved_risky_tool_error_is_recorded_not_raised(monkeypatch):
    from src.llm_chat.nodes import human_review_node

    monkeypatch.setitem(human_review_node.TOOL_REGISTRY, "send_email", _BrokenTool())
    reasoner = ScriptedReasoner([_email_decision(), _final()])
    graph = make_test_graph(reasoner)
    config = {"configurable": {"thread_id": "hitl-broken-tool"}}

    await graph.ainvoke({"query": "Gửi email"}, config=config)
    resumed = await graph.ainvoke(Command(resume="approve"), config=config)

    assert resumed["tool_trace"][-1]["output"].startswith("TOOL_ERROR:")
    assert "FAKE ANSWER" in resumed["response"]


def _charge_req_dict(zone: str = "AC", soc_target: float = 80.0, soc_now: float = 20.0) -> dict:
    return {
        "vehicle_model": "DEMO-60",
        "soc_now": soc_now,
        "soc_target": soc_target,
        "arrival_time": "2026-12-01T13:00:00+07:00",
        "deadline": "2026-12-01T22:00:00+07:00",
        "mode": "reservation",
        "zone": zone,
    }


@pytest.mark.asyncio
async def test_confirm_booking_mismatch_forces_requote_without_interrupt(monkeypatch):
    """H3 Tier 1 (Unit): mismatched confirm_booking args (AC 80% -> DC 95% or hidden soc_now) never interrupts."""
    monkeypatch.setenv("AGENT_DEMO_SERVICES", "true")
    from src.config import get_settings

    get_settings.cache_clear()
    try:
        ac_req = _charge_req_dict(zone="AC", soc_target=80.0)
        dc_req = _charge_req_dict(zone="DC", soc_target=95.0)
        hidden_req = _charge_req_dict(zone="AC", soc_target=80.0, soc_now=50.0)

        reasoner = ScriptedReasoner(
            [
                AgentDecision(
                    thought="quote", action="tool", tool_name="propose_charging_plan", tool_args={"request": ac_req}
                ),
                AgentDecision(
                    thought="confirm dc", action="tool", tool_name="confirm_booking", tool_args={"request": dc_req}
                ),
                AgentDecision(
                    thought="confirm hidden",
                    action="tool",
                    tool_name="confirm_booking",
                    tool_args={"request": hidden_req},
                ),
                _final(),
            ]
        )
        graph = make_test_graph(reasoner)
        cfg = {"configurable": {"thread_id": "h3-mismatch", "resident_id": "res-h3"}}
        result = await graph.ainvoke({"query": "Đặt sạc AC 80% rồi đổi DC 95%"}, config=cfg)
        assert "__interrupt__" not in result
        assert any("TOOL_ERROR" in t["output"] for t in result["tool_trace"])
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_confirm_booking_hitl_uses_server_quote_and_reject_never_writes(synthetic_vehicle_catalog, monkeypatch):
    """H3 Tier 2 (Integration): interrupt carries quote_id/request_hash; reject writes nothing; approve uses server quote."""
    monkeypatch.setenv("AGENT_DEMO_SERVICES", "true")
    from src.config import get_settings

    get_settings.cache_clear()
    try:
        req = _charge_req_dict(zone="AC", soc_target=80.0)
        reasoner = ScriptedReasoner(
            [
                AgentDecision(
                    thought="quote", action="tool", tool_name="propose_charging_plan", tool_args={"request": req}
                ),
                AgentDecision(
                    thought="confirm", action="tool", tool_name="confirm_booking", tool_args={"request": req}
                ),
                _final(),
            ]
        )
        graph = make_test_graph(reasoner)
        cfg = {"configurable": {"thread_id": "h3-reject", "resident_id": "res-h3-reject"}}
        interrupted = await graph.ainvoke({"query": "Đặt sạc"}, config=cfg)
        assert "__interrupt__" in interrupted
        payload = interrupted["__interrupt__"][0].value
        assert payload.get("quote_id")
        assert payload.get("request_hash")
        assert payload["args"]["request"]["soc_now"] == 20.0
        assert payload["args"]["request"]["vehicle_model"] == "DEMO-60"

        resumed = await graph.ainvoke(Command(resume="reject"), config=cfg)
        assert resumed["tool_trace"][-1]["output"] == "BLOCKED_BY_HUMAN"
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_chat_idempotency_preserves_cancelled_receipt_conflict(monkeypatch):
    """A cancelled booking still reserves the key used to create it."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from src.models.charging import Booking, BookingStatus, ChargeRequest, EnergyEstimate
    from src.models.control import Role
    from src.services import repository
    from src.services.errors import DomainError
    from src.services.repository import UserRecord

    tz = ZoneInfo("Asia/Ho_Chi_Minh")
    now = datetime(2026, 12, 1, 10, 0, tzinfo=tz)
    repository.upsert_user(
        UserRecord(
            user_id="res-idem",
            email="idem@example.com",
            display_name="Res Idem",
            role=Role.RESIDENT,
            password_hash="hash",
            created_at=now,
        )
    )
    req1 = ChargeRequest(
        vehicle_model="DEMO-60",
        soc_now=20,
        soc_target=80,
        deadline=now + timedelta(hours=4),
        mode="walk_in",
        zone="AC",
    )
    b1 = Booking(
        booking_id="b-cancel-1",
        resident_id="res-idem",
        request=req1,
        status=BookingStatus.CANCELLED,
        energy=EnergyEstimate(
            vehicle_model="DEMO-60",
            soc_now=20,
            soc_target=80,
            battery_energy_kwh=36.0,
            grid_energy_kwh=37.0,
            efficiency=0.95,
        ),
        max_charge_power_kw=11.0,
        schedule_version=1,
        created_at=now,
    )
    repository.save_booking(b1, idempotency_key="chat:t-1:q-1", request_hash="h1")
    # Cancelled booking must never be returned as active idempotent receipt
    with pytest.raises(DomainError, match="đã được xử lý"):
        repository.find_idempotent("chat:t-1:q-1", "res-idem", "h1")
