"""Node `human_review` — HITL interrupt cho hành động rủi ro (LangGraph 1.x).

Vì sao tồn tại: gap-analysis guidebook cũ có 0 nội dung về HITL. Pattern
chuẩn langgraph 1.x: node gọi `interrupt(payload)` → graph DỪNG, trả
`__interrupt__` cho client; client resume bằng `Command(resume=...)` —
node chạy lại từ đầu và `interrupt()` trả về giá trị resume. Yêu cầu
graph phải compile với checkpointer (đã có MemorySaver).

ChargePilot: với `confirm_booking`, interrupt này CHÍNH LÀ màn S3 (FR2 "xác nhận với cư dân").
Payload mang theo `proposal` (ScheduleProposal do code tính) để web hiển thị số liệu có cấu trúc,
không phải đọc từ câu chữ của LLM. Đây KHÔNG phải cơ chế phê duyệt lệnh điều khiển (FR13) —
cái đó nằm ở src/guard/approval.py và lưu trong DB.
"""

from __future__ import annotations

import logging
import time
from math import isfinite

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from src.llm_chat.nodes.act_node import TOOL_ERROR_PREFIX, _booking_tool_request
from src.llm_chat.state import AgentState
from src.llm_chat.tools import TOOL_REGISTRY
from src.llm_chat.tools.charging import CONFIRM_TOOL_NAME
from src.models.api import ErrorCode
from src.models.charging import ChargeRequest
from src.services.errors import DomainError
from src.services.experiment import canonical_sha256

logger = logging.getLogger("ai20k.human_review")

BLOCKED_BY_HUMAN = "BLOCKED_BY_HUMAN"  # output của tool khi người dùng từ chối (reject)


def check_booking_confirmation(pending: dict, config: RunnableConfig) -> ChargeRequest:
    configurable = config.get("configurable") or {}
    request = _booking_tool_request(pending.get("args") or {})
    expires = pending.get("expires_at")
    proposal = pending.get("proposal") or {}
    if (
        pending.get("tool") != CONFIRM_TOOL_NAME
        or not pending.get("quote_id")
        or not configurable.get("resident_id")
        or configurable.get("resident_id") != pending.get("resident_id")
        or configurable.get("thread_id") != pending.get("thread_id")
        or request is None
        or canonical_sha256(request.model_dump(mode="json")) != pending.get("request_hash")
        or not proposal.get("feasible")
    ):
        raise DomainError(ErrorCode.NO_PENDING_CONFIRMATION, "Thẻ xác nhận không còn hợp lệ. Hãy lấy thẻ mới.")
    if not isinstance(expires, (int, float)) or not isfinite(expires) or time.time() >= expires:
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Thẻ xác nhận đã hết hạn. Hãy lấy thẻ mới.")
    return request


async def human_review_node(state: AgentState, config: RunnableConfig) -> dict:
    """Chờ human phê duyệt pending_action; approve thì chạy tool tại đây."""
    pending = state.get("pending_action")
    if not pending:
        # Vào node này mà không có gì chờ duyệt là bug graph — raise, không im lặng.
        raise RuntimeError("human_review được gọi nhưng pending_action trống")

    booking_confirmation = pending["tool"] == CONFIRM_TOOL_NAME
    interrupt_payload = {
        "question": "Phê duyệt hành động rủi ro này của agent?",
        "tool": pending["tool"],
        "args": pending["args"],
        "proposal": pending.get("proposal"),
    }
    if booking_confirmation:
        interrupt_payload["quote_id"] = pending["quote_id"]
        interrupt_payload["request_hash"] = pending.get("request_hash")
    answer = interrupt(interrupt_payload)

    if answer not in ("approve", "reject"):
        raise ValueError(f"Giá trị resume không hợp lệ: {answer!r} (chờ 'approve' | 'reject')")

    decisions = list(state.get("human_decisions", []))
    trace = list(state.get("tool_trace", []))
    update: dict = {"pending_action": None, "pending_copilot_clarification": None, "stage": "assess"}

    if booking_confirmation:
        update.update(proposal=None, proposal_quote=None)

    if answer == "approve":
        invoke_config = config
        try:
            if booking_confirmation:
                check_booking_confirmation(pending, config)
                configurable = {
                    **(config.get("configurable") or {}),
                    "quote_id": pending["quote_id"],
                    "accepted_proposal": pending["proposal"],
                    "quote_expires_at": pending["expires_at"],
                }
                invoke_config = {**config, "configurable": configurable}
            output = await TOOL_REGISTRY[pending["tool"]].ainvoke(pending["args"], invoke_config)
        except DomainError as exc:
            if booking_confirmation:
                update["booking_error"] = {"code": exc.code.value, "detail": exc.detail}
                update["last_decision"] = {**state.get("last_decision", {}), "enough_data": True}
            output = f"{TOOL_ERROR_PREFIX}: {exc.detail}"
        except Exception as exc:  # giống act_node: lỗi tool là DỮ KIỆN, không làm sập graph
            logger.error("FAILED human_review — tool %s lỗi: %s", pending["tool"], type(exc).__name__)
            output = f"{TOOL_ERROR_PREFIX}: Không thực hiện được thao tác đã xác nhận."
        trace.append({"tool": pending["tool"], "args": pending["args"], "output": str(output)})
        decisions.append({"tool": pending["tool"], "decision": "approve"})
        logger.info("human_review APPROVE — %s đã chạy", pending["tool"])
        if booking_confirmation and not str(output).startswith(TOOL_ERROR_PREFIX):
            # Đã chốt lịch → xoá bản nháp của phiên, lượt chat sau bắt đầu yêu cầu mới.
            update["draft_request"] = {}
            update["proposal"] = None
            update["proposal_quote"] = None
    else:
        output = BLOCKED_BY_HUMAN
        trace.append({"tool": pending["tool"], "args": pending["args"], "output": output})
        decisions.append({"tool": pending["tool"], "decision": "reject"})
        logger.warning("human_review REJECT — %s bị chặn", pending["tool"])

    update["human_decisions"] = decisions
    update["tool_trace"] = trace
    return update
