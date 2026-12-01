"""Typed adapters for the application-owned Copilot service."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from src.models.api import UserProfile
from src.models.control import Role
from src.models.copilot_integration import (
    CopilotModel,
    CopilotNotice,
    HowToRequest,
    JobReply,
    WhatIfIntent,
    WhyIntent,
    WhyReply,
)
from src.models.negotiation import (
    CounterOfferStatus,
    NegotiationCounterOfferRequest,
    NegotiationIntent,
    NegotiationReply,
    ProposalStatus,
)
from src.services.copilot import negotiation_lifecycle, negotiation_nl
from src.services.copilot.integration import CopilotIntegration
from src.services.runtime import get_runtime


@dataclass(frozen=True)
class ChatContext:
    user: UserProfile
    session: str
    copilot: CopilotIntegration | None


class JobLookup(CopilotModel):
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    operation: Literal["status", "cancel"] = "status"


COPILOT_TOOLS = {
    "copilot_why": (WhyIntent, "Giải thích quyết định có dấu vết, theo đúng vai trò và thời điểm."),
    "copilot_what_if": (WhatIfIntent, "Mô phỏng một thay đổi đã xác định. Trả trạng thái tác vụ."),
    "copilot_how_to": (
        HowToRequest,
        "Kiểm chứng các phương án trong mục tiêu, giới hạn và quyền đánh đổi đã xác nhận.",
    ),
    "copilot_job": (JobLookup, "Xem trạng thái/kết quả hoặc huỷ tác vụ trong phiên chat này."),
    "copilot_negotiation": (
        NegotiationIntent,
        "Xem đề xuất thương lượng xung đột của cư dân (inspect) hoặc kiểm chứng và lưu phương án phản đề xuất "
        "(counter_offer, tăng version, không tự áp dụng/duyệt).",
    ),
}
SIMULATION_TOOLS = frozenset({"copilot_what_if", "copilot_how_to", "copilot_negotiation"})
RESIDENT_ONLY_COPILOT_TOOLS = frozenset({"copilot_negotiation"})
MAX_COPILOT_TOOL_CALLS = 4
MAX_SIMULATIONS_PER_TURN = 1


def tool_schema(name: str, role: Role) -> dict:
    model = COPILOT_TOOLS[name][0]
    schema = model.model_json_schema()
    if name == "copilot_what_if":
        change = schema["properties"]["change"]
        allowed = {"revise_vehicle"} if role == Role.RESIDENT else {"site_limit", "outage"}
        mapping = change["discriminator"]["mapping"]
        change["discriminator"]["mapping"] = {op: ref for op, ref in mapping.items() if op in allowed}
        change["oneOf"] = [{"$ref": ref} for ref in change["discriminator"]["mapping"].values()]
    elif name == "copilot_how_to":
        goal = schema["properties"]["goal"]
        mapping = goal["discriminator"]["mapping"]
        goal["discriminator"]["mapping"] = {
            key: ref
            for key, ref in mapping.items()
            if (key == "min_tested_site_limit_for_sla") == (role == Role.OPERATOR)
        }
        goal["oneOf"] = [{"$ref": ref} for ref in goal["discriminator"]["mapping"].values()]
    elif name == "copilot_why":
        schema["properties"]["subject"]["enum"] = (
            ["own_booking", "booking"] if role == Role.RESIDENT else ["station", "booking"]
        )
    if "$defs" in schema:
        # Only advertise variant contracts that can be reached from this role's arguments.
        definitions = schema.pop("$defs")
        referenced = json.dumps(schema)
        included = {}
        while unused := {
            key: definition
            for key, definition in definitions.items()
            if key not in included and f'"#/$defs/{key}"' in referenced
        }:
            included.update(unused)
            referenced = json.dumps(unused)
        schema["$defs"] = included
    return schema


async def invoke_copilot_tool(
    name: str,
    args: dict,
    context: ChatContext,
    *,
    message: str,
    prior_user_messages: Sequence[str] = (),
    pending_clarify_field: str | None = None,
) -> WhyReply | JobReply | CopilotNotice | NegotiationReply:
    service = context.copilot
    if service is None and name != "copilot_negotiation":
        return CopilotNotice(code="structured_fallback", message="Trợ lý phân tích chưa sẵn sàng.")
    model = COPILOT_TOOLS[name][0]
    value = model.model_validate(args)
    match value:
        case NegotiationIntent():
            if context.user.role != Role.RESIDENT:
                return CopilotNotice(
                    code="unsupported",
                    message="Công cụ thương lượng lịch sạc chỉ dành cho cư dân sở hữu lịch sạc.",
                )
            server_now = get_runtime().simulator.now
            active_proposals = [
                p if p.server_now is not None else p.model_copy(update={"server_now": server_now})
                for p in negotiation_lifecycle.list_resident_proposals(
                    context.user.user_id, status=ProposalStatus.PROPOSED
                )
            ]
            selected = (
                next((p for p in active_proposals if p.proposal_id == value.proposal_id), None)
                if value.proposal_id
                else (active_proposals[0] if active_proposals else None)
            )
            if value.action == "inspect":
                if value.proposal_id and selected is None:
                    return NegotiationReply(
                        action="inspect",
                        status="not_found",
                        summary=f"Không tìm thấy đề xuất thương lượng {value.proposal_id} đang mở.",
                        applied=False,
                    )
                if not active_proposals:
                    return NegotiationReply(
                        action="inspect",
                        status="none_active",
                        summary="Hiện tại bạn không có đề xuất thương lượng xung đột nào đang chờ phản hồi.",
                        applied=False,
                    )
                chosen = selected or active_proposals[0]
                return NegotiationReply(
                    action="inspect",
                    status="listed",
                    proposal=chosen,
                    proposals=tuple(active_proposals),
                    summary=(
                        f"Bạn đang có {len(active_proposals)} đề xuất thương lượng cần phản hồi "
                        f"({len(chosen.options)} phương án đã kiểm chứng). Vui lòng xem thẻ phương án để xác nhận hoặc phản đề xuất."
                    ),
                    applied=False,
                )
            if value.action == "counter_offer" and not value.proposal_id and len(active_proposals) > 1:
                return NegotiationReply(
                    action="counter_offer",
                    status=CounterOfferStatus.CLARIFICATION_NEEDED,
                    proposals=tuple(active_proposals),
                    summary=(
                        f"Bạn đang có {len(active_proposals)} đề xuất thương lượng đang mở. "
                        "Vui lòng chọn đúng thẻ đề xuất bên dưới để gửi phản đề xuất."
                    ),
                    applied=False,
                )
            if selected is None:
                return NegotiationReply(
                    action="counter_offer",
                    status="none_active",
                    summary="Hiện không có đề xuất thương lượng nào đang mở để tiếp nhận phản đề xuất.",
                    applied=False,
                )
            res = await negotiation_nl.submit_counter_offer(
                selected.proposal_id,
                NegotiationCounterOfferRequest(proposal_version=selected.version, message=message),
                context.user.user_id,
            )
            return NegotiationReply(
                action="counter_offer",
                status=res.status,
                proposal=res.proposal,
                proposals=(res.proposal,),
                counter_offer=res,
                summary=res.explanation,
                applied=False,
            )
        case WhyIntent():
            return await service.agent_why(
                context.user,
                value,
                message=message,
                prior_user_messages=prior_user_messages,
                pending_clarify_field=pending_clarify_field,
            )
        case WhatIfIntent():
            return await service.agent_what_if(
                context.user,
                value,
                context.session,
                message=message,
                prior_user_messages=prior_user_messages,
                pending_clarify_field=pending_clarify_field,
            )
        case HowToRequest():
            return await service.agent_how_to(
                context.user,
                value,
                context.session,
                message=message,
                prior_user_messages=prior_user_messages,
                pending_clarify_field=pending_clarify_field,
            )
        case JobLookup():
            return service.job(context.user, value.job_id, session=context.session, cancel=value.operation == "cancel")
    raise ValueError("Unknown Copilot tool")
