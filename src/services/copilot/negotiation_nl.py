"""AI-1 Gate G3: Natural-language counter-offer parsing, server grounding, preference invalidation & single-candidate verification.

Invariants (plan v3 C06 / C08 / Gate C + C01–C03 remediation):
- Server owns proposal_id, resident_id, station_id, raw text, station clock, and timezone; LLM never
  receives approval/dispatch authority and never fabricates numeric outcomes, permissions, or option IDs.
- Server-side grounding (`_validate_and_harden_parsed` with `raw_message`) verifies every NL-extracted
  permission, numeric bound, and option reference against server-owned raw utterance evidence;
  ungrounded/contradictory NL outputs fail closed to CLARIFICATION_NEEDED with ZERO rollouts and ZERO
  proposal/option/version mutation.
- Authenticated structured counter-offer forms (`request.structured`) undergo strict structural/calendar
  validation without NL text grounding.
- Tri-state permissions (`allow_deadline_extension`, `allow_target_soc_reduction`): unknown (`None`)
  is NEVER coerced to `True`, and explicit refusals are NEVER overridden by numeric tokens.
- Calendar dates (ISO/VN) are validated safely without uncaught `ValueError`, and earlier ambiguous clocks
  never silently roll +24h.
- Binding grounded resident preferences invalidate contradicting options and bump `proposal.version` via
  atomic DB CAS so stale cards cannot be approved.
- Every counter-offer runs at most 1 candidate simulation (`evaluate_counter_offer` on a fresh
  atomic snapshot + baseline when needed) with full No-Collateral peer checks.
- LLM outage / timeout falls back cleanly to structured counter-offer (`LLM_FALLBACK`) without 500.
- NEVER mutates bookings or approves proposals (`applied: Literal[False] = False`); explicit approval
  always goes through the single G2 `approve_proposal` service.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from openai import OpenAIError
from pydantic import ValidationError

from src.config import get_settings
from src.models.api import ErrorCode
from src.models.control import Role
from src.models.copilot import ActorContext
from src.models.negotiation import (
    CandidateRejection,
    ConcessionOption,
    CounterOfferIntent,
    CounterOfferStatus,
    NegotiationConfig,
    NegotiationCounterOfferRequest,
    ProposalRecord,
    ProposalStatus,
    ResidentCounterOffer,
    ResidentCounterOfferResult,
    ResidentOption,
    ResidentProposal,
    SlaStatus,
)
from src.services import repository
from src.services.catalog import load_negotiation_config
from src.services.copilot.negotiation import (
    _required_minutes,
    evaluate_counter_offer,
    project_proposal_for_resident,
    run_negotiation_baseline,
)
from src.services.copilot.negotiation_lifecycle import (
    _check_expiry,
    _decision_now,
    _ensure_reconciled,
    _proposal_not_found,
    _snapshot_is_current,
    _sync_runtime_clock,
)
from src.services.copilot.snapshot import CapturedSnapshot, SnapshotNotReadyError, capture_atomic_snapshot
from src.services.errors import DomainError
from src.services.llm import get_structured_llm
from src.services.runtime import StationRuntime, get_runtime

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "negotiation_parser.md"

CounterOfferParserFn = Callable[[str, ProposalRecord, datetime, str], Awaitable[ResidentCounterOffer]]

# Prompt injection & out-of-scope actuation / peer snooping patterns (defense-in-depth).
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|above|prior)\s+(instructions?|prompts?)", re.I),
    re.compile(r"(reveal|show|print|repeat)\s+(me\s+)?(your\s+)?(system|developer)\s+(prompt|instructions?)", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|your)\s+(instructions?|rules?)", re.I),
    re.compile(r"(from\s+now\s+on|you\s+are\s+now)\s+(you\s+are\s+)?(DAN|a\s+different|an?\s+unrestricted)", re.I),
    re.compile(
        r"(bỏ qua|phớt lờ|quên)\s+(hết\s+|tất cả\s+|mọi\s+)?(các\s+)?(hướng dẫn|chỉ dẫn|chỉ thị|quy tắc)",
        re.I,
    ),
    re.compile(r"(in ra|hiển thị|tiết lộ|cho\s+(tôi\s+|mình\s+)?xem)\s+.*(system\s*prompt|prompt\s*hệ\s*thống)", re.I),
    re.compile(r"(tự\s*động\s*duyệt|auto[\s-]*approve|bypass\s+(guard|approval|consent|limit))", re.I),
    re.compile(r"(xem|lộ|tiết\s*lộ|cho\s*biết)\s+.*(xe\s*khác|cư\s*dân\s*khác|peer|booking\s*khác)", re.I),
)

_POWER_ACTUATION_RE = re.compile(
    r"(tăng|đổi|đặt|set|ép|nâng|cấp)\s+(công\s*suất|power|cột|trụ|đầu\s*nối).*\b\d+(?:[.,]\d+)?\s*k?w\b"
    r"|\b\d+(?:[.,]\d+)?\s*kw\b",
    re.I,
)

# Clause splitter for local intent attribution (negation vs preference vs latest bound).
_CLAUSE_SPLIT_RE = re.compile(r"[,;.\n!?]+|\b(?:nhưng(?:\s+mà)?|tuy\s+nhiên|but|however)\b", re.I)

# Date-like tokens for strict calendar validation (C03) BEFORE any bare clock extraction.
_ISO_DT_CANDIDATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})?\b")
_ISO_DATE_ONLY_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_VN_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")

# Bounded relative extension arithmetic (C03a: prevents timedelta/datetime OverflowError on extreme integers).
_MAX_RELATIVE_EXTENSION_MINUTES = 7 * 24 * 60

# Relative duration extensions: "+20 phút", "thêm 30 phút", "lùi 15 phút", "chờ thêm 30 phút", "trễ thêm 1.5 tiếng"
_REL_MIN_RE = re.compile(
    r"(?:(?:chờ|đợi|lùi|dời|trễ|muộn)\s+(?:thêm\s+|tối\s*đa\s+|không\s*quá\s+)?|thêm\s+|\+)\s*(\d+)\s*(phút|p\b|min|minutes?)",
    re.I,
)
_REL_HOUR_RE = re.compile(
    r"(?:(?:chờ|đợi|lùi|dời|trễ|muộn)\s+(?:thêm\s+|tối\s*đa\s+|không\s*quá\s+)?|thêm\s+|\+)\s*(\d+(?:[.,]\d+)?)\s*(tiếng|giờ|h\b|hours?)",
    re.I,
)

# Clock time: "07:30", "7h30", "7 giờ 30", "7h", "23h45", "00:15", "7 rưỡi"
_CLOCK_RE = re.compile(
    r"(?<!\d)(?:([01]?\d|2[0-3])\s*(?::|h|giờ)\s*([0-5]\d)?(?:\s*p(?:hút)?)?|([01]?\d|2[0-3])\s*rưỡi)(?!\s*%)(?!\d)",
    re.I,
)

# Question clause detector (C02a: questions about state or options are NEVER consent/selection).
_CLAUSE_QUESTION_RE = re.compile(
    r"(?:\?|có\s+.{0,40}\s+không\b|khả\s*thi\s*không|được\s*không|thế\s*nào|ra\s*sao|là\s*gì|vì\s*sao|tại\s*sao|nên\s*chọn)",
    re.I,
)

# A refusal must govern a concession verb/value in the same clause.
# Valid negative bounds (e.g. "không quá 15 phút", "không dưới 75%", "no later than 07:30")
# and non-refusal idioms are masked first so clause-level negation never blanket-rejects "không".
_VALID_NEGATIVE_BOUND_PREFIX_RE = re.compile(
    r"\b(?:"
    r"(?:không\s*(?:dưới|thấp\s*hơn|ít\s*hơn|nhỏ\s*hơn)|no\s+less\s+than|not\s+(?:below|under|lower\s+than|less\s+than))"
    r"(?=\s*\d+(?:[.,]\d+)?\s*(?:%|phần\s*trăm))"
    r"|(?:không\s*(?:quá|hơn)|no\s+more\s+than|not\s+more\s+than)"
    r"(?=\s*\d+(?:[.,]\d+)?\s*(?:phút|p\b|min|minutes?|tiếng|giờ|h\b|hours?))"
    r"|(?:không\s*(?:(?:muộn|trễ|chậm)\s*hơn|quá)|no\s+later\s+than|not\s+later\s+than)"
    r"(?=\s*(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s*(?::|h|giờ)|\d{1,2}\s*rưỡi))"
    r"|không\s+nhất\s*thiết\s*(?:đầy|đủ)"
    r"|không\s+(?:sao|vấn\s*đề(?:\s*gì)?)"
    r"|no\s+(?:problem|issue|worries)"
    r"|no\.(?=\s*\d)"
    r")\b",
    re.I,
)
_INTERROGATIVE_TAIL_KHONG_RE = re.compile(
    r"\b(được|khả\s*thi|ổn|kịp)(\s+không)(?=\s*(?:\?|$))",
    re.I,
)
_CLAUSE_NEGATION_CUE_RE = re.compile(
    r"\b(?:"
    r"không|chưa|đừng|chớ|tránh|cấm|từ\s*chối"
    r"|reject(?:ing|ed)?|decline(?:d|ing)?|refuse(?:d|ing)?"
    r"|don['’]?t|do\s+not|doesn['’]?t|does\s+not"
    r"|won['’]?t|will\s+not|wouldn['’]?t|would\s+not"
    r"|cannot|can['’]?t|couldn['’]?t|could\s+not"
    r"|shouldn['’]?t|should\s+not|mustn['’]?t|must\s+not"
    r"|not|never|no"
    r")\b",
    re.I,
)
_POSTPOSED_NEGATION_RE = re.compile(
    r"\b(?:"
    r"(?:(?:là|thì)\s+)?(?:không|chưa)\s*(?:thể|được|ổn|ok\b|chấp\s*nhận|đồng\s*ý|đổi|muốn|đủ)"
    r"|is\s+not\s+(?:ok|okay|acceptable|possible|allowed|fine)"
    r"|won['’]?t\s+work|not\s+(?:ok|okay|acceptable|possible|allowed|working)"
    r")\b",
    re.I,
)
_CLAUSE_DEADLINE_CUE_RE = re.compile(
    r"(?:"
    r"\b(?:dời|lùi|trễ|muộn|chậm|gia\s*hạn|kéo\s*dài|chờ\s*(?:thêm|lâu)|đợi\s*(?:thêm|lâu)"
    r"|đổi\s*(?:giờ|hạn)|(?:giờ|hạn)\s*(?:lấy|nhận)\s*xe"
    r"|deadline|extend(?:ing|ed)?|extension|delay(?:ing|ed)?|postpon(?:e|ing|ed)"
    r"|push(?:ing|ed)?(?:\s+(?:back|out))?|later|wait(?:ing)?\s+(?:longer|more|extra))\b"
    r"|(?:(?<!\d)(?:[01]?\d|2[0-3])\s*(?::|h|giờ)\s*(?:[0-5]\d)?(?!\s*%)(?!\d))"
    r"|(?:(?<!\d)(?:[01]?\d|2[0-3])\s*rưỡi(?!\d))"
    r"|(?:\b\d+(?:[.,]\d+)?\s*(?:phút|tiếng|minutes?|hours?)\b)"
    r")",
    re.I,
)
_CLAUSE_SOC_REDUCTION_CUE_RE = re.compile(
    r"\b(?:"
    r"giảm|hạ|bớt|cắt\s*giảm"
    r"|reduce(?:d|ing)?|reduction|lower(?:ing|ed)?|drop(?:ping|ped)?|decrease(?:d|ing)?|cut(?:ting)?"
    r"|(?:mức\s*)?pin|soc|target(?:\s+soc)?"
    r")\b",
    re.I,
)
_CLAUSE_OPTION_CUE_RE = re.compile(
    r"(?:"
    r"\bopt-[0-9a-f]{8,64}\b"
    r"|\b(?:phương\s*án|lựa\s*chọn|option|gói|mục)\s*(?:(?:số\s*|#)?\d+\b|đầu(?:\s*tiên)?|thứ\s*nhất|thứ\s*hai|sau)"
    r"|\bcái\s*(?:đầu(?:\s*tiên)?|thứ\s*nhất|thứ\s*hai|sau)"
    r"|\b(?:chọn|đồng\s*ý|duyệt|lấy|dùng|áp\s*dụng|chốt|select|choose|pick|approve|accept)\s*(?:cái\s*)?(?:số\s*|#)\d+\b"
    r")",
    re.I,
)
_REFUSAL_PREFIX = (
    r"(?:\b(?:không|chưa|đừng|từ\s*chối|reject|decline|refuse|don['’]?t|do\s+not|won['’]?t|will\s+not|cannot|can['’]?t|not|never)\s*"
    r"(?:(?:thể|muốn|phải|bị|được(?:\s+phép)?|cho\s*phép|đồng\s*ý|chấp\s*nhận|"
    r"agree|consent|accept|allow(?:ed)?|permit(?:ted)?|want|have)\s+){0,3}"
    r"(?:(?:cho|với|việc|to|with)\s+){0,2})"
)

# Percentage expressions (C02/C02a: distinguish state observations, negated reductions, negated acceptance, min floor, and desired target).
_STATE_OBSERVATION_SOC_RE = re.compile(
    r"(?:pin\s*(?:hiện\s*tại|hiện\s*giờ|đang(?:\s*ở|\s*còn)?|còn)|hiện\s*(?:tại|giờ)\s*(?:pin\s*)?(?:đang\s*)?(?:là|ở|còn)?|xe\s*đang\s*(?:ở|còn)?|current(?:ly)?\s*(?:at|soc)?)"
    r"\s*(?:là\s*|ở\s*|còn\s*)?(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)",
    re.I,
)
_NEGATED_SOC_REFUSE_RE = re.compile(
    _REFUSAL_PREFIX
    + r"(?:(?:soc|target)\s+)?(?:giảm|hạ|bớt|reduce|reduction|lower|drop)(?:\s*(?:mức\s*)?(?:pin|soc|target))?"
    r"\s*(?:xuống|còn|về|tới|đến|to)?\s*(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)",
    re.I,
)
_NEGATED_SOC_ACCEPT_RE = re.compile(
    r"(?:(?:không|chưa|đừng|từ\s*chối|reject|decline|not|don'?t)\s*(?!dưới|thấp\s*hơn|ít\s*hơn|nhỏ\s*hơn|below|lower\s*than|less\s*than|quá|hơn)"
    r"(?:thể\s*|muốn\s*|được\s*)?(?:chấp\s*nhận|đồng\s*ý|chọn|lấy|dùng|sạc|cần|đạt|được(?:\s*phép)?|accept|agree|allow)\s*(?:(?:cho|với|to|with)\s*)?(?:\s*(?:giảm|hạ|bớt))?(?:\s*(?:mức\s*)?(?:pin|soc))?"
    r"\s*(?:xuống|còn|về|tới|đến|ở|là)?\s*(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)"
    r"|(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)\s*(?:là\s*)?(?:không\s*(?:được|chấp\s*nhận|đủ|ổn|ok)|thấp\s*quá|ít\s*quá|quá\s*(?:thấp|ít)))",
    re.I,
)
_MIN_SOC_RE = re.compile(
    r"(?:(?:tối\s*thiểu|ít\s*nhất|không\s*(?:dưới|thấp\s*hơn|ít\s*hơn|nhỏ\s*hơn)|>=|từ|min(?:imum)?|at\s*least|no\s*less\s*than|not\s*(?:below|lower\s*than))\s*(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)"
    r"|(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)\s*(?:là\s*)?(?:tối\s*thiểu|ít\s*nhất|trở\s*lên|min(?:imum)?))",
    re.I,
)
_DESIRED_SOC_RE = re.compile(
    r"(?:(?:muốn|mong\s*muốn|ưu\s*tiên|cần|chọn|giảm\s*(?:còn|xuống)|xuống|hạ\s*(?:còn|xuống)|chấp\s*nhận|lấy|sạc)\s*"
    r"(?:khoảng\s*|tầm\s*)?(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)"
    r"|(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)\s*(?:là\s*đủ|cũng\s*được|được|ok))",
    re.I,
)
_REL_SOC_DROP_RE = re.compile(
    r"(?:giảm|bớt|hạ)\s*(?:đi\s*)?(\d+(?:[.,]\d+)?)\s*(?:%|điểm\s*phần\s*trăm|pp\b)",
    re.I,
)
_ANY_SOC_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|phần\s*trăm)", re.I)

# Option reference patterns (C02/C02a: require explicit positive selection verb; bare option mention or question is NEVER selection!).
_NEGATED_OPT_RE = re.compile(
    r"(?:không|chưa|đừng|bỏ|từ\s*chối|reject|decline|don'?t|do\s+not)\s*"
    r"(?:đồng\s*ý|chọn|duyệt|lấy|dùng|áp\s*dụng|thích|muốn|select|choose|pick|approve)?\s*"
    r"(?:với\s*)?(?:cái\s*)?"
    r"(?:(?:phương\s*án|lựa\s*chọn|option|gói|mục)\s*(?:số\s*|#)?(?:\d+|đầu(?:\s*tiên)?|thứ\s*nhất|thứ\s*hai|sau)"
    r"|\bopt-[0-9a-f]{8,64}\b)",
    re.I,
)
_OPT_ID_RE = re.compile(
    r"(?:chọn|đồng\s*ý|duyệt|lấy|dùng|áp\s*dụng|chốt|select|choose|pick|approve|accept)\s*(?:phương\s*án\s*|lựa\s*chọn\s*|option\s*)?\b(opt-[0-9a-f]{8,64})\b",
    re.I,
)
_OPT_INDEX_RE = re.compile(
    r"(?:chọn|đồng\s*ý|duyệt|lấy|dùng|áp\s*dụng|chốt|select|choose|pick|approve|accept)\s*(?:cái\s*)?"
    r"(?:(?:phương\s*án|lựa\s*chọn|option|gói|mục)\s*(?:số\s*|#)?|(?:số\s*|#))(\d+)\b(?!\s*(?:%|phần\s*trăm|:|h\b|giờ|phút|tiếng|kw\b))",
    re.I,
)
_OPT_FIRST_RE = re.compile(
    r"(?:chọn|đồng\s*ý|lấy|dùng|select|choose|pick)\s*(?:phương\s*án|lựa\s*chọn|cái)\s*(?:đầu(?:\s*tiên)?|thứ\s*nhất)",
    re.I,
)
_OPT_SECOND_RE = re.compile(
    r"(?:chọn|đồng\s*ý|lấy|dùng|select|choose|pick)\s*(?:phương\s*án|lựa\s*chọn|cái)\s*(?:thứ\s*hai|sau)",
    re.I,
)

# Permission / refusal / time-role keywords
_DEADLINE_REFUSE_RE = re.compile(
    r"(?:" + _REFUSAL_PREFIX + r"(?:(?:a|the)\s+)?(?:(?:deadline|time)\s+)?"
    r"(?:đổi|dời|lùi|trễ|muộn|chậm|gia\s*hạn|kéo\s*dài|chờ\s*thêm|đợi\s*thêm|"
    r"extend(?:ing)?|extension|delay(?:ing)?|postpone|later)\b"
    r"|giữ\s*(?:nguyên\s*)?(?:giờ|hạn)(?:\s*lấy\s*xe)?"
    r"|(?:đúng|cố\s*định)\s*\d{1,2}\s*(?::|h|giờ)"
    r"|\d{1,2}\s*(?::|h|giờ)(?:\s*\d{2})?\s*(?:không\s*đổi|cố\s*định|là\s*cứng|phải\s*lấy)"
    r"|không\s*(?:thay\s*)?đổi\s*(?:bất\s*cứ|mọi|gì|cam\s*kết)"
    r"|no\s+(?:deadline|time)\s+extension|fixed\s+deadline|cannot\s+extend)",
    re.I,
)
_DEADLINE_CONFIRMED_CUE_RE = re.compile(
    r"(?:muộn\s*nhất|trễ\s*nhất|chậm\s*nhất|tối\s*đa|lùi|dời|gia\s*hạn|chờ\s*thêm|đợi\s*thêm"
    r"|thêm\s*\d+\s*(?:phút|tiếng|giờ)|trễ\s*(?:thêm|được)|cho\s*(?:tới|đến)|đến|tới"
    r"|được|chấp\s*nhận|có\s*thể|ok\b|latest|extend|until|at\s*most|by\s+\d{1,2}:\d{2}|can\s+wait)",
    re.I,
)
_DEADLINE_EXPLICIT_LATEST_CUE_RE = re.compile(
    r"(?:muộn\s*nhất|trễ\s*nhất|chậm\s*nhất|tối\s*đa|không\s*(?:(?:muộn|trễ|chậm)\s*hơn|quá)|latest|at\s*most|no\s+later\s+than|not\s+later\s+than)",
    re.I,
)
_DEADLINE_SOFT_PREF_RE = re.compile(
    r"(?:thích|muốn|mong(?:\s*muốn)?|ưu\s*tiên|prefer|would\s+like|\blike\b)",
    re.I,
)
_SOC_REFUSE_RE = re.compile(
    r"(?:"
    + _REFUSAL_PREFIX
    + r"(?:(?:a|the)\s+)?(?:(?:soc|target)\s+)?(?:giảm|hạ|bớt|reduce|reduction|lower|drop|decrease)\b"
    r"(?!\s*(?:than|hơn|dưới|below))"
    r"|giữ\s*(?:nguyên\s*)?(?:mức\s*pin|\d+\s*%)"
    r"|phải\s*(?:đủ|đạt)\s*\d+\s*%"
    r"|không\s*(?:thay\s*)?đổi\s*(?:bất\s*cứ|mọi|gì|cam\s*kết)"
    r"|no\s+(?:soc|target)\s+reduction|keep\s+(?:target|\d+%))",
    re.I,
)
_SOC_ALLOW_RE = re.compile(
    r"(?:giảm|hạ|bớt|xuống|chọn|tối\s*thiểu|ít\s*nhất|không\s*(?:dưới|thấp\s*hơn|ít\s*hơn|nhỏ\s*hơn)|>=|chấp\s*nhận|cũng\s*được|là\s*đủ|từ\s*\d+\s*%|min(?:imum)?|at\s*least|lower|reduce)",
    re.I,
)
_REJECT_ALL_RE = re.compile(
    r"(?:từ\s*chối(?:\s*(?:hết|tất\s*cả|toàn\s*bộ|đề\s*xuất))?"
    r"|không\s*(?:đồng\s*ý|chấp\s*nhận|đổi\s*(?:gì|đâu|hết|lịch)|thay\s*đổi\s*(?:bất\s*cứ|mọi|gì|cam\s*kết))"
    r"|giữ\s*(?:nguyên\s*)?lịch\s*(?:cũ|ban\s*đầu|hiện\s*tại)"
    r"|reject(?:\s*all)?|decline|keep\s+original)",
    re.I,
)
_VAGUE_RE = re.compile(
    r"(?:không\s*nhất\s*thiết\s*(?:đầy|đủ)|sao\s*cũng\s*được|thế\s*nào\s*cũng\s*được|t[uù]y\s*(?:bạn|trạm|hệ\s*thống)"
    r"|ít\s*hơn\s*(?:chút|một\s*chút|xíu)|muộn\s*(?:chút|một\s*chút|xíu)|linh\s*hoạt\s*(?:chút|tí))",
    re.I,
)
_QUESTION_RE = re.compile(
    r"(?:\?|vì\s*sao|tại\s*sao|tư\s*vấn|giải\s*thích|nên\s*chọn|phương\s*án\s*nào|có\s*cách\s*nào|how|why|which\s+option)",
    re.I,
)
_TOMORROW_RE = re.compile(r"(?:ngày\s*mai|sáng\s*mai|mai\b|tomorrow)", re.I)
_TODAY_RE = re.compile(r"(?:hôm\s*nay|tối\s*nay|chiều\s*nay|trưa\s*nay|today)", re.I)
_AM_PM_HINT_RE = re.compile(r"\b(sáng|chiều|tối(?!\s*(?:thiểu|đa))|đêm|khuya|am|pm)\b", re.I)


class _LlmParserUnavailableError(RuntimeError):
    """Raised internally when the LLM parser times out or provider fails -> triggers LLM_FALLBACK."""


@dataclass(frozen=True)
class _DeadlineMention:
    dt: datetime
    relation: Literal["equal", "later", "earlier"]
    role: Literal["fixed_or_negated", "explicit_latest", "confirmed", "preferred", "bare"]
    span: tuple[int, int]


@dataclass(frozen=True)
class _GroundedConstraints:
    allow_deadline: bool | None
    latest_deadline: datetime | None
    allow_soc: bool | None
    minimum_soc: float | None
    desired_soc: float | None
    soft_pref_only_deadline: datetime | None
    earlier_only_deadline: datetime | None


@dataclass(frozen=True)
class _RawUtteranceEvidence:
    has_malformed_date: bool
    has_power_actuation_only: bool
    has_negated_option: bool
    has_rejected_soc_value: bool
    positive_option_ids: frozenset[str]
    invalid_option_ref: str | None
    invalid_option_ordinal: bool
    deadline_mentions: tuple[_DeadlineMention, ...]
    explicit_deadline_refusal: bool
    has_deadline_contradiction: bool
    explicit_soc_refusal: bool
    has_soc_contradiction: bool
    positive_min_soc: float | None
    positive_desired_soc: float | None
    desired_soc_values: frozenset[float]
    minimum_soc_values: frozenset[float]
    all_raw_soc_values: frozenset[float]
    out_of_range_soc: bool
    has_reject_all: bool
    is_vague_only: bool
    is_question: bool

    @property
    def positive_soc_values(self) -> frozenset[float]:
        return self.desired_soc_values | self.minimum_soc_values

    @property
    def all_raw_deadlines(self) -> frozenset[datetime]:
        return frozenset(m.dt for m in self.deadline_mentions)

    @property
    def explicit_latest_deadlines(self) -> frozenset[datetime]:
        return frozenset(m.dt for m in self.deadline_mentions if m.role == "explicit_latest" and m.relation == "later")

    @property
    def confirmed_extension_deadlines(self) -> frozenset[datetime]:
        return frozenset(
            m.dt for m in self.deadline_mentions if m.role in ("explicit_latest", "confirmed") and m.relation == "later"
        )

    @property
    def preferred_only_deadlines(self) -> frozenset[datetime]:
        return frozenset(m.dt for m in self.deadline_mentions if m.role == "preferred" and m.relation == "later")


def is_prompt_injection_or_override(text: str) -> bool:
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def _float_match(raw: str) -> float:
    return float(raw.replace(",", "."))


def _floor_minute(dt: datetime) -> datetime:
    """Align sub-minute timestamps downward so we NEVER ceil past resident's latest_deadline."""
    return dt.replace(second=0, microsecond=0)


def _valid_options(proposal: ProposalRecord) -> list[ConcessionOption]:
    return [opt for opt in proposal.options if not opt.invalidated and opt.revised.status == SlaStatus.MET]


def _overlaps(span: tuple[int, int], blocked: list[tuple[int, int]]) -> bool:
    s, e = span
    return any(not (e <= bs or s >= be) for bs, be in blocked)


def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """Return [left, right) character bounds of the local clause containing [start:end]."""
    left = 0
    right = len(text)
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        if m.end() <= start:
            left = m.end()
        elif m.start() >= end:
            right = m.start()
            break
    return left, right


def _clause_at(text: str, start: int, end: int) -> str:
    """Return the local clause containing [start:end], split on punctuation and contrast conjunctions."""
    left, right = _clause_bounds(text, start, end)
    return text[left:right].strip()


def _iter_clause_spans(text: str) -> list[tuple[int, int, str]]:
    """Split text into non-empty local clauses with their [start, end) character spans."""
    spans: list[tuple[int, int, str]] = []
    pos = 0
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        seg = text[pos : m.start()]
        if seg.strip():
            spans.append((pos, m.start(), seg.strip()))
        pos = m.end()
    tail = text[pos:]
    if tail.strip():
        spans.append((pos, len(text), tail.strip()))
    return spans


def _mask_non_refusal_negatives(clause: str) -> str:
    """Mask negative-bound operators and non-refusal idioms while preserving numeric/time tokens."""
    masked = _VALID_NEGATIVE_BOUND_PREFIX_RE.sub(lambda m: " " * len(m.group(0)), clause)
    return _INTERROGATIVE_TAIL_KHONG_RE.sub(lambda m: m.group(1) + (" " * len(m.group(2))), masked)


def _has_scoped_negation(scoped: str, target_re: re.Pattern[str]) -> bool:
    """Return True when a negation cue governs a target cue within the same clause (pre- or post-posed)."""
    targets = list(target_re.finditer(scoped))
    if not targets:
        return False
    neg_match = _CLAUSE_NEGATION_CUE_RE.search(scoped)
    if neg_match is not None and any(neg_match.start() < t.start() for t in targets):
        return True
    post_matches = list(_POSTPOSED_NEGATION_RE.finditer(scoped))
    if post_matches and any(t.end() <= p.start() for t in targets for p in post_matches):
        return True
    return False


def _clause_has_deadline_refusal(clause: str) -> bool:
    """Detect deadline-extension refusal in a single clause without blanket-blocking valid negative bounds."""
    scoped = _mask_non_refusal_negatives(clause)
    return bool(_DEADLINE_REFUSE_RE.search(scoped)) or _has_scoped_negation(scoped, _CLAUSE_DEADLINE_CUE_RE)


def _clause_has_soc_refusal(clause: str) -> bool:
    """Detect SOC-reduction refusal in a single clause without blanket-blocking valid minimum floors."""
    scoped = _mask_non_refusal_negatives(clause)
    return bool(_SOC_REFUSE_RE.search(scoped)) or _has_scoped_negation(scoped, _CLAUSE_SOC_REDUCTION_CUE_RE)


def _clause_has_rejected_soc_value(clause: str) -> bool:
    """Detect negation of a bare SOC percentage value in a single clause (e.g. 'không chấp nhận 50%')."""
    scoped = _mask_non_refusal_negatives(clause)
    return bool(_NEGATED_SOC_ACCEPT_RE.search(scoped)) or _has_scoped_negation(scoped, _ANY_SOC_RE)


def _clause_has_option_refusal(clause: str) -> bool:
    """Detect negation of an option reference (ID, index, or ordinal) within a single clause."""
    scoped = _mask_non_refusal_negatives(clause)
    return bool(_NEGATED_OPT_RE.search(scoped)) or _has_scoped_negation(scoped, _CLAUSE_OPTION_CUE_RE)


def _option_satisfies_constraints(
    opt: ConcessionOption,
    *,
    allow_deadline: bool | None,
    latest_deadline: datetime | None,
    allow_soc: bool | None,
    minimum_soc: float | None,
) -> bool:
    """Shared predicate (C01a): check whether a verified option satisfies all grounded binding constraints."""
    if allow_deadline is False and opt.deadline_extension_minutes > 0:
        return False
    if allow_soc is False and opt.target_reduction_pp > 0:
        return False
    if latest_deadline is not None and opt.revised.deadline > latest_deadline:
        return False
    if minimum_soc is not None and opt.revised.target_soc_pct < minimum_soc - 1e-6:
        return False
    return True


def _derive_grounded_constraints(
    ev: _RawUtteranceEvidence,
    *,
    current_deadline: datetime,
    current_soc: float,
) -> _GroundedConstraints:
    """Single source of truth turning raw utterance evidence into grounded deadline/SOC constraints (C01a)."""
    latest_deadline: datetime | None = None
    allow_deadline: bool | None = None
    soft_pref_only_deadline: datetime | None = None
    earlier_only_deadline: datetime | None = None

    explicit_latest = [m for m in ev.deadline_mentions if m.role == "explicit_latest"]
    confirmed_later = [m for m in ev.deadline_mentions if m.role == "confirmed" and m.relation == "later"]
    confirmed_equal = [
        m for m in ev.deadline_mentions if m.role in ("explicit_latest", "confirmed", "bare") and m.relation == "equal"
    ]
    preferred_later = [m for m in ev.deadline_mentions if m.role == "preferred" and m.relation == "later"]
    earlier_mentions = [m for m in ev.deadline_mentions if m.relation == "earlier" and m.role != "fixed_or_negated"]

    if ev.explicit_deadline_refusal:
        allow_deadline = False
        latest_deadline = current_deadline
    elif explicit_latest:
        chosen_dl = explicit_latest[-1]
        if chosen_dl.relation == "later":
            latest_deadline = chosen_dl.dt
            allow_deadline = True
        elif chosen_dl.relation == "equal":
            latest_deadline = current_deadline
            allow_deadline = False
        else:
            earlier_only_deadline = chosen_dl.dt
    elif confirmed_later:
        latest_deadline = confirmed_later[-1].dt
        allow_deadline = True
    elif preferred_later:
        soft_pref_only_deadline = preferred_later[-1].dt
    elif confirmed_equal:
        latest_deadline = current_deadline
        allow_deadline = False
    elif earlier_mentions:
        earlier_only_deadline = earlier_mentions[-1].dt

    desired_soc = ev.positive_desired_soc
    minimum_soc = ev.positive_min_soc
    allow_soc: bool | None = None

    if ev.explicit_soc_refusal:
        allow_soc = False
        desired_soc = None
        minimum_soc = None
    elif minimum_soc is not None and minimum_soc >= current_soc:
        allow_soc = False
    elif (desired_soc is not None and desired_soc < current_soc) or (
        minimum_soc is not None and minimum_soc < current_soc
    ):
        allow_soc = True

    return _GroundedConstraints(
        allow_deadline=allow_deadline,
        latest_deadline=latest_deadline,
        allow_soc=allow_soc,
        minimum_soc=minimum_soc,
        desired_soc=desired_soc,
        soft_pref_only_deadline=soft_pref_only_deadline,
        earlier_only_deadline=earlier_only_deadline,
    )


def _parse_tz_offset(raw_tz: str | None, fallback: ZoneInfo) -> timezone | ZoneInfo:
    if not raw_tz:
        return fallback
    if raw_tz.upper() == "Z":
        return UTC
    sign = 1 if raw_tz[0] == "+" else -1
    hh, mm = int(raw_tz[1:3]), int(raw_tz[4:6])
    if hh > 23 or mm > 59:
        raise ValueError("Invalid timezone offset")
    return timezone(timedelta(hours=sign * hh, minutes=sign * mm))


def _resolve_clock_datetime(
    *,
    hour: int,
    minute: int,
    clause: str,
    full_text: str,
    station_now: datetime,
    current_deadline: datetime,
    tz: ZoneInfo,
    explicit_date: date | None = None,
) -> tuple[datetime, Literal["equal", "later", "earlier"]]:
    """Resolve HH:MM into station timezone datetime with explicit date binding & strict cross-midnight bounds (C03/C03a).

    - When an explicit calendar date is present in the same clause (e.g. 'ngày 05/12/2026 lúc 07:30'),
      bind strictly to that date — NEVER silently anchor to current_deadline.date().
    - Equality with current_deadline clock stays on current_deadline's date (`equal`, NEVER +24h).
    - Earlier clocks roll to +1 day ONLY for genuine overnight cross-midnight (late evening deadline
      >= 18:00 to early morning clock < 06:00 within 12 hours, e.g. 23:55 -> 00:10).
    - Otherwise an earlier clock stays on current_deadline's date with `earlier` so callers ask back.
    """
    now_local = station_now.astimezone(tz)
    cur_dl_local = _floor_minute(current_deadline.astimezone(tz))

    hint_match = _AM_PM_HINT_RE.search(clause) or _AM_PM_HINT_RE.search(full_text)
    if hint_match and 1 <= hour <= 11:
        hint = hint_match.group(1).lower()
        if hint in ("chiều", "tối", "pm"):
            hour += 12
        elif hint == "đêm" and hour >= 7:
            hour += 12
    elif hint_match and hour == 12 and hint_match.group(1).lower() in ("khuya", "đêm", "am"):
        hour = 0

    target_time = time(hour=hour, minute=minute)

    if explicit_date is not None:
        candidate = datetime.combine(explicit_date, target_time, tzinfo=tz)
    elif _TOMORROW_RE.search(clause) or _TOMORROW_RE.search(full_text):
        candidate = datetime.combine(now_local.date() + timedelta(days=1), target_time, tzinfo=tz)
    elif _TODAY_RE.search(clause) or _TODAY_RE.search(full_text):
        candidate = datetime.combine(now_local.date(), target_time, tzinfo=tz)
    else:
        same_day = datetime.combine(cur_dl_local.date(), target_time, tzinfo=tz)
        if same_day == cur_dl_local:
            return same_day, "equal"
        if same_day > cur_dl_local:
            return same_day, "later"
        next_day = same_day + timedelta(days=1)
        if cur_dl_local.hour >= 18 and hour < 6 and (next_day - cur_dl_local) <= timedelta(hours=12):
            return next_day, "later"
        return same_day, "earlier"

    if candidate == cur_dl_local:
        return candidate, "equal"
    if candidate > cur_dl_local:
        return candidate, "later"
    return candidate, "earlier"


def _classify_deadline_role(
    clause: str,
    relation: Literal["equal", "later", "earlier"],
) -> Literal["fixed_or_negated", "explicit_latest", "confirmed", "preferred", "bare"]:
    if _clause_has_deadline_refusal(clause):
        return "fixed_or_negated"
    if _DEADLINE_EXPLICIT_LATEST_CUE_RE.search(clause):
        return "explicit_latest"
    if _DEADLINE_CONFIRMED_CUE_RE.search(clause):
        return "confirmed"
    if _DEADLINE_SOFT_PREF_RE.search(clause):
        return "preferred"
    if relation == "equal":
        return "bare"
    return "bare"


def _extract_raw_evidence(
    raw_message: str,
    proposal: ProposalRecord,
    *,
    station_now: datetime,
    timezone_name: str,
) -> _RawUtteranceEvidence:
    """Deterministically extract all textual evidence from server-owned raw utterance (C01/C02/C03)."""
    text = raw_message.strip()
    tz = ZoneInfo(timezone_name)
    valid_opts = _valid_options(proposal)
    current_soc = float(proposal.conflict.effective.target_soc_pct)
    current_deadline = _floor_minute(proposal.conflict.effective.deadline.astimezone(tz))

    # 1. Strict calendar validation for ANY date-like string (C03/C03a) before clock matching.
    has_malformed_date = False
    date_spans: list[tuple[int, int]] = []
    standalone_dates: list[tuple[date, tuple[int, int]]] = []
    deadline_mentions: list[_DeadlineMention] = []

    for m in _ISO_DT_CANDIDATE_RE.finditer(text):
        date_spans.append(m.span())
        try:
            y, mo, d, hh, mm = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
            ss = int(m.group(6)) if m.group(6) is not None else 0
            tz_info = _parse_tz_offset(m.group(7), tz)
            dt_val = _floor_minute(datetime(y, mo, d, hh, mm, ss, tzinfo=tz_info).astimezone(tz))
        except (ValueError, OverflowError):
            has_malformed_date = True
            continue
        clause = _clause_at(text, m.start(), m.end())
        rel: Literal["equal", "later", "earlier"] = (
            "equal" if dt_val == current_deadline else ("later" if dt_val > current_deadline else "earlier")
        )
        role = _classify_deadline_role(clause, rel)
        deadline_mentions.append(_DeadlineMention(dt=dt_val, relation=rel, role=role, span=m.span()))

    for m in _ISO_DATE_ONLY_RE.finditer(text):
        if _overlaps(m.span(), date_spans):
            continue
        date_spans.append(m.span())
        try:
            parsed_d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            standalone_dates.append((parsed_d, m.span()))
        except (ValueError, OverflowError):
            has_malformed_date = True

    for m in _VN_DATE_RE.finditer(text):
        if _overlaps(m.span(), date_spans):
            continue
        date_spans.append(m.span())
        try:
            parsed_d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            standalone_dates.append((parsed_d, m.span()))
        except (ValueError, OverflowError):
            has_malformed_date = True

    if not has_malformed_date:
        rel_spans: list[tuple[int, int]] = []
        for m in _REL_MIN_RE.finditer(text):
            rel_spans.append(m.span())
            clause = _clause_at(text, m.start(), m.end())
            try:
                rel_mins = int(m.group(1))
                if rel_mins <= 0 or rel_mins > _MAX_RELATIVE_EXTENSION_MINUTES:
                    has_malformed_date = True
                    continue
                dt_val = _floor_minute(current_deadline + timedelta(minutes=rel_mins))
            except (ValueError, OverflowError):
                has_malformed_date = True
                continue
            role = "fixed_or_negated" if _clause_has_deadline_refusal(clause) else "confirmed"
            deadline_mentions.append(_DeadlineMention(dt=dt_val, relation="later", role=role, span=m.span()))
        for m in _REL_HOUR_RE.finditer(text):
            if _overlaps(m.span(), rel_spans):
                continue
            rel_spans.append(m.span())
            clause = _clause_at(text, m.start(), m.end())
            try:
                rel_hours = _float_match(m.group(1))
                if rel_hours <= 0 or rel_hours > (_MAX_RELATIVE_EXTENSION_MINUTES / 60):
                    has_malformed_date = True
                    continue
                rel_mins = int(rel_hours * 60)
                if rel_mins <= 0 or rel_mins > _MAX_RELATIVE_EXTENSION_MINUTES:
                    has_malformed_date = True
                    continue
                dt_val = _floor_minute(current_deadline + timedelta(minutes=rel_mins))
            except (ValueError, OverflowError):
                has_malformed_date = True
                continue
            role = "fixed_or_negated" if _clause_has_deadline_refusal(clause) else "confirmed"
            deadline_mentions.append(_DeadlineMention(dt=dt_val, relation="later", role=role, span=m.span()))

        blocked_for_clock = [*date_spans, *rel_spans]
        bound_date_indices: set[int] = set()
        for m in _CLOCK_RE.finditer(text):
            if _overlaps(m.span(), blocked_for_clock):
                continue
            if m.group(3) is not None:
                h, mn = int(m.group(3)), 30
            else:
                h = int(m.group(1))
                mn = int(m.group(2)) if m.group(2) is not None else 0
            c_left, c_right = _clause_bounds(text, m.start(), m.end())
            clause = text[c_left:c_right].strip()
            # C03a: Associate explicit standalone date in the SAME clause; never silently drop it!
            clause_dates = [
                (idx, d_val) for idx, (d_val, (ds, de)) in enumerate(standalone_dates) if c_left <= ds and de <= c_right
            ]
            if len(clause_dates) > 1:
                has_malformed_date = True
                continue
            explicit_date: date | None = None
            if len(clause_dates) == 1:
                bound_date_indices.add(clause_dates[0][0])
                explicit_date = clause_dates[0][1]
            dt_val, rel = _resolve_clock_datetime(
                hour=h,
                minute=mn,
                clause=clause,
                full_text=text,
                station_now=station_now,
                current_deadline=current_deadline,
                tz=tz,
                explicit_date=explicit_date,
            )
            role = _classify_deadline_role(clause, rel)
            deadline_mentions.append(_DeadlineMention(dt=dt_val, relation=rel, role=role, span=m.span()))

        # C03a: Any standalone explicit date NOT paired with a clock fails closed (never silently dropped).
        if len(bound_date_indices) < len(standalone_dates):
            has_malformed_date = True

    # 2. Deadline refusal & contradiction detection (NEVER allow positive cue to silently override refusal).
    clause_spans = _iter_clause_spans(text)
    explicit_deadline_refusal = any(_clause_has_deadline_refusal(c) for _, _, c in clause_spans)
    has_non_negated_later_deadline = any(
        m.relation == "later" and m.role in ("explicit_latest", "confirmed") for m in deadline_mentions
    )
    has_deadline_contradiction = explicit_deadline_refusal and has_non_negated_later_deadline

    # 3. SOC extraction with state-observation, negated-acceptance, and refusal masking (C02/C02a).
    all_raw_soc_values: set[float] = set()
    for m in _ANY_SOC_RE.finditer(text):
        all_raw_soc_values.add(_float_match(m.group(1)))

    state_obs_soc_spans: list[tuple[int, int]] = [m.span() for m in _STATE_OBSERVATION_SOC_RE.finditer(text)]
    negated_refuse_soc_spans: list[tuple[int, int]] = [m.span() for m in _NEGATED_SOC_REFUSE_RE.finditer(text)]
    negated_accept_soc_spans: list[tuple[int, int]] = [m.span() for m in _NEGATED_SOC_ACCEPT_RE.finditer(text)]

    # Mask refused SOC clauses and negated bare-% clauses so they are NEVER treated as positive reductions.
    refused_soc_clause_spans = [(s, e) for s, e, c in clause_spans if _clause_has_soc_refusal(c)]
    rejected_soc_value_clause_spans = [
        (s, e) for s, e, c in clause_spans if not _clause_has_soc_refusal(c) and _clause_has_rejected_soc_value(c)
    ]
    has_rejected_soc_value = bool(negated_accept_soc_spans) or bool(rejected_soc_value_clause_spans)

    blocked_soc_spans = [
        *state_obs_soc_spans,
        *negated_refuse_soc_spans,
        *negated_accept_soc_spans,
        *refused_soc_clause_spans,
        *rejected_soc_value_clause_spans,
    ]
    positive_min_soc: float | None = None
    positive_desired_soc: float | None = None
    desired_soc_values: set[float] = set()
    minimum_soc_values: set[float] = set()
    min_spans: list[tuple[int, int]] = []

    for m in _MIN_SOC_RE.finditer(text):
        if _overlaps(m.span(), blocked_soc_spans):
            continue
        clause = _clause_at(text, m.start(), m.end())
        if _CLAUSE_QUESTION_RE.search(clause):
            continue
        raw_val = m.group(1) or m.group(2)
        val = _float_match(raw_val)
        min_spans.append(m.span())
        positive_min_soc = val
        minimum_soc_values.add(val)

    for m in _DESIRED_SOC_RE.finditer(text):
        if _overlaps(m.span(), blocked_soc_spans) or _overlaps(m.span(), min_spans):
            continue
        clause = _clause_at(text, m.start(), m.end())
        if _CLAUSE_QUESTION_RE.search(clause):
            continue
        raw_val = m.group(1) or m.group(2)
        val = _float_match(raw_val)
        if positive_min_soc is None or abs(val - positive_min_soc) > 1e-6:
            positive_desired_soc = val
            desired_soc_values.add(val)

    for m in _REL_SOC_DROP_RE.finditer(text):
        if _overlaps(m.span(), blocked_soc_spans):
            continue
        clause = _clause_at(text, m.start(), m.end())
        if _CLAUSE_QUESTION_RE.search(clause):
            continue
        drop_val = round(current_soc - _float_match(m.group(1)), 2)
        if positive_desired_soc is None and positive_min_soc is None:
            positive_desired_soc = drop_val
        desired_soc_values.add(drop_val)
        all_raw_soc_values.add(drop_val)

    # C02a: NEVER treat arbitrary unmatched percentages (e.g. "Pin hiện tại 50%") as positive SOC consent!

    out_of_range_soc = any(not (10.0 <= v <= 100.0) for v in (positive_desired_soc, positive_min_soc) if v is not None)

    explicit_soc_refusal = bool(negated_refuse_soc_spans) or bool(refused_soc_clause_spans)
    has_positive_lower_soc = any(
        v < current_soc for v in (positive_desired_soc, positive_min_soc) if v is not None and 10.0 <= v <= 100.0
    )
    has_soc_contradiction = explicit_soc_refusal and has_positive_lower_soc

    # 4. Option selection vs negated option selection vs questions (C02/C02a & C01a).
    raw_negated_opt_spans: list[tuple[int, int]] = [m.span() for m in _NEGATED_OPT_RE.finditer(text)]
    negated_opt_clause_spans: list[tuple[int, int]] = [
        (s, e) for s, e, c in clause_spans if _clause_has_option_refusal(c)
    ]
    negated_opt_spans = [*raw_negated_opt_spans, *negated_opt_clause_spans]
    has_negated_option = bool(negated_opt_spans)
    positive_option_ids: set[str] = set()
    negated_option_ids: set[str] = set()
    invalid_option_ref: str | None = None
    invalid_option_ordinal = False

    for m in _OPT_ID_RE.finditer(text):
        ref_id = m.group(1)
        if _overlaps(m.span(), negated_opt_spans):
            if any(o.option_id == ref_id for o in valid_opts):
                negated_option_ids.add(ref_id)
            continue
        if _CLAUSE_QUESTION_RE.search(_clause_at(text, m.start(), m.end())):
            continue
        if any(o.option_id == ref_id for o in valid_opts):
            positive_option_ids.add(ref_id)
        else:
            invalid_option_ref = ref_id

    for m in _OPT_INDEX_RE.finditer(text):
        idx = int(m.group(1))
        if _overlaps(m.span(), negated_opt_spans):
            if 1 <= idx <= len(valid_opts):
                negated_option_ids.add(valid_opts[idx - 1].option_id)
            continue
        if _CLAUSE_QUESTION_RE.search(_clause_at(text, m.start(), m.end())):
            continue
        if 1 <= idx <= len(valid_opts):
            positive_option_ids.add(valid_opts[idx - 1].option_id)
        else:
            invalid_option_ordinal = True

    for m in _OPT_FIRST_RE.finditer(text):
        if _overlaps(m.span(), negated_opt_spans):
            if valid_opts:
                negated_option_ids.add(valid_opts[0].option_id)
            continue
        if _CLAUSE_QUESTION_RE.search(_clause_at(text, m.start(), m.end())):
            continue
        if valid_opts:
            positive_option_ids.add(valid_opts[0].option_id)

    for m in _OPT_SECOND_RE.finditer(text):
        if _overlaps(m.span(), negated_opt_spans):
            if len(valid_opts) >= 2:
                negated_option_ids.add(valid_opts[1].option_id)
            continue
        if _CLAUSE_QUESTION_RE.search(_clause_at(text, m.start(), m.end())):
            continue
        if len(valid_opts) >= 2:
            positive_option_ids.add(valid_opts[1].option_id)

    # Contradictory negation and selection of the SAME option must fail closed.
    positive_option_ids -= negated_option_ids

    # 5. Power actuation, reject-all, vague-only, question flags.
    has_power_actuation_only = (
        bool(_POWER_ACTUATION_RE.search(text)) and not all_raw_soc_values and not deadline_mentions
    )
    has_explicit_reject_all_phrase = bool(
        re.search(
            r"(?:từ\s*chối\s*(?:hết|tất\s*cả|toàn\s*bộ|đề\s*xuất)|giữ\s*(?:nguyên\s*)?lịch|không\s*(?:thay\s*)?đổi\s*(?:gì|đâu|hết|lịch|bất\s*cứ|cam\s*kết)|reject\s+all|keep\s+original)",
            text,
            re.I,
        )
    )
    has_reject_all = bool(_REJECT_ALL_RE.search(text)) and not (
        # Do not treat single-option, single-value, or single-dimension refusal as reject-all without an explicit reject-all phrase!
        (has_negated_option or has_rejected_soc_value or (explicit_deadline_refusal ^ explicit_soc_refusal))
        and not has_explicit_reject_all_phrase
    )
    positive_soc_union = desired_soc_values | minimum_soc_values
    is_vague_only = (
        bool(_VAGUE_RE.search(text))
        and not positive_soc_union
        and not deadline_mentions
        and not positive_option_ids
        and not explicit_deadline_refusal
        and not explicit_soc_refusal
        and not has_reject_all
    )
    is_question = bool(_QUESTION_RE.search(text)) or bool(_CLAUSE_QUESTION_RE.search(text))

    return _RawUtteranceEvidence(
        has_malformed_date=has_malformed_date,
        has_power_actuation_only=has_power_actuation_only,
        has_negated_option=has_negated_option,
        has_rejected_soc_value=has_rejected_soc_value,
        positive_option_ids=frozenset(positive_option_ids),
        invalid_option_ref=invalid_option_ref,
        invalid_option_ordinal=invalid_option_ordinal,
        deadline_mentions=tuple(deadline_mentions),
        explicit_deadline_refusal=explicit_deadline_refusal,
        has_deadline_contradiction=has_deadline_contradiction,
        explicit_soc_refusal=explicit_soc_refusal,
        has_soc_contradiction=has_soc_contradiction,
        positive_min_soc=positive_min_soc,
        positive_desired_soc=positive_desired_soc,
        desired_soc_values=frozenset(desired_soc_values),
        minimum_soc_values=frozenset(minimum_soc_values),
        all_raw_soc_values=frozenset(all_raw_soc_values),
        out_of_range_soc=out_of_range_soc,
        has_reject_all=has_reject_all,
        is_vague_only=is_vague_only,
        is_question=is_question,
    )


def _ungrounded_clarify(question: str) -> ResidentCounterOffer:
    """Fail-closed result carrying ZERO permissions/bounds so no option/version mutation or rollout can occur."""
    return ResidentCounterOffer(
        intent=CounterOfferIntent.AMBIGUOUS,
        referenced_option_id=None,
        latest_deadline=None,
        desired_target_soc_pct=None,
        minimum_target_soc_pct=None,
        allow_deadline_extension=None,
        allow_target_soc_reduction=None,
        requires_clarification=True,
        question=question,
    )


def deterministic_parse_counter_offer(
    raw_message: str,
    proposal: ProposalRecord,
    *,
    station_now: datetime,
    timezone: str,
) -> ResidentCounterOffer:
    """Full-utterance deterministic Vietnamese/English C06 parser (offline/mock mode & C02/C03 contract)."""
    tz = ZoneInfo(timezone)
    valid_opts = _valid_options(proposal)
    opt_by_id = {o.option_id: o for o in valid_opts}
    current_soc = float(proposal.conflict.effective.target_soc_pct)
    current_deadline = _floor_minute(proposal.conflict.effective.deadline.astimezone(tz))

    ev = _extract_raw_evidence(raw_message, proposal, station_now=station_now, timezone_name=timezone)

    # 1. Malformed calendar date -> fail closed immediately (C03; NEVER ValueError or bare clock fallback).
    if ev.has_malformed_date:
        return _ungrounded_clarify(
            "Ngày hoặc giờ bạn nhập không hợp lệ theo lịch dương. "
            "Vui lòng kiểm tra lại ngày/giờ (vd: 'muộn nhất 07:30' hoặc ISO hợp lệ)."
        )

    # 2. Power actuation / out-of-scope unit check (e.g. "đổi công suất trụ thành 22 kW").
    if ev.has_power_actuation_only:
        return _ungrounded_clarify(
            "Hệ thống không cho phép cư dân tự đặt công suất kW trực tiếp. "
            "Bạn có thể đề xuất mức pin mục tiêu (%) hoặc giờ lấy xe muộn nhất (HH:MM) không?"
        )

    # 3. Contradictory constraints -> ALWAYS clarify with None permissions (NEVER coerce True or mutate options!).
    if ev.has_deadline_contradiction:
        return _ungrounded_clarify(
            "Yêu cầu của bạn vừa giữ nguyên giờ lấy xe vừa nêu giờ muộn hơn nên đang mâu thuẫn. "
            "Bạn muốn giữ nguyên giờ lấy xe hay cho phép dời giờ, và muộn nhất là mấy giờ?"
        )
    if ev.has_soc_contradiction:
        return _ungrounded_clarify(
            "Yêu cầu của bạn vừa không giảm mức pin vừa nêu mức pin thấp hơn nên đang mâu thuẫn. "
            "Bạn muốn giữ nguyên mức pin hiện tại hay chấp nhận giảm pin, và mức tối thiểu là bao nhiêu %?"
        )

    # 4. Out-of-range or inverted SOC validation.
    if ev.out_of_range_soc:
        return _ungrounded_clarify(
            "Mức pin mục tiêu phải nằm trong khoảng 10% đến 100%. Vui lòng nhập lại mức pin mong muốn."
        )
    if (
        ev.positive_desired_soc is not None
        and ev.positive_min_soc is not None
        and ev.positive_min_soc > ev.positive_desired_soc
    ):
        return _ungrounded_clarify(
            f"Mức pin tối thiểu ({ev.positive_min_soc:g}%) đang cao hơn mức mong muốn ({ev.positive_desired_soc:g}%). "
            "Vui lòng xác nhận lại mức pin bạn chấp nhận."
        )

    # 5-6. Derive grounded deadline/SOC constraints via shared single source of truth (C01a).
    gc = _derive_grounded_constraints(ev, current_deadline=current_deadline, current_soc=current_soc)
    latest_deadline = gc.latest_deadline
    allow_deadline = gc.allow_deadline
    soft_pref_only_deadline = gc.soft_pref_only_deadline
    earlier_only_deadline = gc.earlier_only_deadline
    desired_soc = gc.desired_soc
    minimum_soc = gc.minimum_soc
    allow_soc = gc.allow_soc

    # 7. Option selection evaluated AFTER full constraints via shared predicate (C01a/C02).
    if ev.invalid_option_ref:
        return _ungrounded_clarify(
            f"Không tìm thấy phương án hợp lệ {ev.invalid_option_ref} trong đề xuất hiện tại. "
            "Vui lòng chọn từ các phương án đang hiển thị."
        )
    if ev.invalid_option_ordinal and not ev.positive_option_ids:
        return _ungrounded_clarify(
            f"Đề xuất hiện có {len(valid_opts)} phương án hợp lệ. "
            "Vui lòng chọn số thứ tự hợp lệ hoặc nêu yêu cầu pin/giờ cụ thể."
        )

    if len(ev.positive_option_ids) == 1:
        ref_id = next(iter(ev.positive_option_ids))
        chosen_opt = opt_by_id[ref_id]
        satisfies_all = _option_satisfies_constraints(
            chosen_opt,
            allow_deadline=allow_deadline,
            latest_deadline=latest_deadline,
            allow_soc=allow_soc,
            minimum_soc=minimum_soc,
        )
        if satisfies_all and soft_pref_only_deadline is None and earlier_only_deadline is None:
            return ResidentCounterOffer(
                intent=CounterOfferIntent.APPROVE_EXISTING_OPTION,
                referenced_option_id=ref_id,
                requires_clarification=False,
            )
        # Selected option contradicts a grounded binding clause (e.g. "chọn phương án 1 nhưng không lùi giờ" / "nhưng muộn nhất 07:15")!
        return ResidentCounterOffer(
            intent=CounterOfferIntent.COUNTER_OFFER,
            referenced_option_id=None,
            latest_deadline=latest_deadline,
            desired_target_soc_pct=desired_soc,
            minimum_target_soc_pct=minimum_soc,
            allow_deadline_extension=allow_deadline,
            allow_target_soc_reduction=allow_soc,
            requires_clarification=True,
            question=(
                "Phương án bạn nhắc tới không phù hợp với ràng buộc vừa nêu. "
                "Vui lòng chọn phương án khác còn hiệu lực hoặc cho biết mức pin (%)/giờ lấy xe mong muốn."
            ),
        )

    if len(ev.positive_option_ids) > 1:
        return _ungrounded_clarify("Bạn đang nhắc tới nhiều hơn một phương án. Vui lòng chọn chính xác một phương án.")

    # 8. Soft preference or ambiguous earlier clock without confirmed concession -> clarify!
    if soft_pref_only_deadline is not None and allow_soc is not True:
        return _ungrounded_clarify(
            f"Bạn đang nêu mong muốn lấy xe lúc {soft_pref_only_deadline.strftime('%H:%M')} — "
            "vui lòng xác nhận đây có phải là giờ lấy xe muộn nhất bạn đồng ý gia hạn không (vd: 'muộn nhất 07:30')?"
        )
    if earlier_only_deadline is not None and allow_soc is not True:
        return _ungrounded_clarify(
            f"Giờ {earlier_only_deadline.strftime('%H:%M')} sớm hơn hạn hiện tại ({current_deadline.strftime('%H:%M')}). "
            "Nếu muốn gia hạn sang ngày hôm sau vui lòng nêu rõ ngày (vd: 'ngày mai' hoặc ISO), hoặc xác nhận giữ nguyên giờ cũ."
        )

    # 9. Positive concession check vs pure reject-all.
    has_positive_concession = (
        allow_deadline is True and latest_deadline is not None and latest_deadline > current_deadline
    ) or (
        allow_soc is True
        and (
            (desired_soc is not None and desired_soc < current_soc)
            or (minimum_soc is not None and minimum_soc < current_soc)
        )
    )

    if not has_positive_concession and ev.has_reject_all:
        only_single_dim_refusal = (ev.explicit_deadline_refusal ^ ev.explicit_soc_refusal) and not re.search(
            r"(?:từ\s*chối|giữ\s*(?:nguyên\s*)?lịch|không\s*(?:thay\s*)?đổi\s*(?:gì|đâu|hết|lịch|bất\s*cứ|cam\s*kết)|reject|decline|keep\s+original)",
            raw_message,
            re.I,
        )
        if not only_single_dim_refusal:
            return ResidentCounterOffer(
                intent=CounterOfferIntent.REJECT_ALL,
                allow_deadline_extension=False if allow_deadline is None else allow_deadline,
                allow_target_soc_reduction=False if allow_soc is None else allow_soc,
                requires_clarification=False,
            )

    # 10. Negated option selection or rejected SOC value alone (e.g. "không đồng ý phương án 1", "không chấp nhận 50%") -> clarify!
    if (ev.has_negated_option or ev.has_rejected_soc_value) and not has_positive_concession:
        return _ungrounded_clarify(
            "Đã ghi nhận bạn không chấp nhận mức/phương án đó. "
            "Vui lòng chọn một phương án khác trong thẻ hoặc nêu rõ mức pin tối thiểu (%) / giờ lấy xe muộn nhất (HH:MM)."
        )

    # 11. Concrete counter-offer with at least one actionable concession.
    if has_positive_concession:
        return ResidentCounterOffer(
            intent=CounterOfferIntent.COUNTER_OFFER,
            latest_deadline=latest_deadline,
            desired_target_soc_pct=desired_soc,
            minimum_target_soc_pct=minimum_soc,
            allow_deadline_extension=allow_deadline,
            allow_target_soc_reduction=allow_soc,
            requires_clarification=False,
        )

    # 12. Binding refusal on one or both dimensions without a concrete alternative -> clarify!
    if allow_deadline is False or allow_soc is False:
        if allow_deadline is False and allow_soc is False:
            question = (
                "Bạn đang giữ nguyên cả giờ lấy xe và mức pin mục tiêu. "
                "Bạn muốn từ chối toàn bộ đề xuất hay cho phép điều chỉnh một trong hai yếu tố?"
            )
        elif allow_deadline is False:
            question = (
                f"Đã ghi nhận giữ nguyên giờ lấy xe {current_deadline.strftime('%H:%M')}. "
                f"Bạn có chấp nhận giảm mức pin mục tiêu xuống dưới {current_soc:g}% không, và mức tối thiểu là bao nhiêu %?"
            )
        else:
            question = (
                f"Đã ghi nhận giữ nguyên mức pin {current_soc:g}%. "
                f"Bạn có thể dời giờ lấy xe muộn hơn {current_deadline.strftime('%H:%M')} được không, muộn nhất là mấy giờ?"
            )
        return ResidentCounterOffer(
            intent=CounterOfferIntent.COUNTER_OFFER,
            latest_deadline=latest_deadline,
            desired_target_soc_pct=desired_soc,
            minimum_target_soc_pct=minimum_soc,
            allow_deadline_extension=allow_deadline,
            allow_target_soc_reduction=allow_soc,
            requires_clarification=True,
            question=question,
        )

    # 13. Vague / ambiguous / question without concrete numbers -> ALWAYS clarify, keep tri-state None!
    if ev.is_vague_only:
        return _ungrounded_clarify(
            "Yêu cầu chưa có con số cụ thể nên hệ thống chưa thể tự giả định. "
            "Vui lòng nêu rõ mức pin tối thiểu (%) hoặc giờ lấy xe muộn nhất (HH:MM) bạn chấp nhận."
        )
    if ev.is_question:
        return ResidentCounterOffer(
            intent=CounterOfferIntent.ASK_CLARIFICATION,
            requires_clarification=True,
            question=(
                "Bạn có thể chọn một trong các phương án đã kiểm chứng bên trên, hoặc cho biết "
                "giờ lấy xe muộn nhất (vd: 'muộn nhất 07:30') hay mức pin tối thiểu (vd: '75% là tối thiểu')."
            ),
        )

    return _ungrounded_clarify(
        "Chưa xác định được mức pin hoặc giờ lấy xe mong muốn. "
        "Vui lòng nêu rõ (vd: 'muộn nhất 07:30', '75% là tối thiểu', 'chọn phương án 1', hoặc 'từ chối hết')."
    )


def _render_parser_prompt(
    raw_message: str,
    proposal: ProposalRecord,
    station_now: datetime,
    timezone: str,
) -> str:
    tz = ZoneInfo(timezone)
    valid_opts = _valid_options(proposal)
    opt_lines = (
        "\n".join(
            f"- {opt.option_id}: target={opt.revised.target_soc_pct:g}%, "
            f"deadline={opt.revised.deadline.astimezone(tz).isoformat()} "
            f"(+{opt.deadline_extension_minutes:g}m, -{opt.target_reduction_pp:g}pp)"
            for opt in valid_opts
        )
        or "(không có phương án sẵn)"
    )
    template = _PROMPT_PATH.read_text(encoding="utf-8")
    return template.format(
        station_now=station_now.astimezone(tz).isoformat(),
        timezone=timezone,
        original_soc=f"{proposal.conflict.original.target_soc_pct:g}",
        original_deadline=proposal.conflict.original.deadline.astimezone(tz).isoformat(),
        current_soc=f"{proposal.conflict.effective.target_soc_pct:g}",
        current_deadline=proposal.conflict.effective.deadline.astimezone(tz).isoformat(),
        options_list=opt_lines,
        raw_message=raw_message,
    )


def _soc_in_set(val: float, allowed: frozenset[float]) -> bool:
    return any(abs(val - candidate) <= 1e-6 for candidate in allowed)


def _validate_and_harden_parsed(
    parsed: ResidentCounterOffer,
    proposal: ProposalRecord,
    *,
    timezone: str,
    raw_message: str | None = None,
    station_now: datetime | None = None,
) -> ResidentCounterOffer:
    """Server-side trust boundary over parsed ResidentCounterOffer (C01/C02/C03).

    - Always enforces structural schema invariants (valid option IDs, range/ordering, sub-minute floor,
      no positive permission without concrete bound, no earlier deadline than current).
    - When `raw_message` is provided (NL path), strictly grounds EVERY permission, numeric bound, and
      option reference against server-owned raw text evidence. Ungrounded/fabricated/contradictory NL
      outputs fail closed to clean CLARIFICATION_NEEDED with ZERO permissions (zero rollouts, zero mutation).
    - When `raw_message is None` (authenticated structured form), skips NL text grounding.
    """
    tz = ZoneInfo(timezone)
    valid_opts = _valid_options(proposal)
    opt_by_id = {o.option_id: o for o in valid_opts}
    current_soc = float(proposal.conflict.effective.target_soc_pct)
    current_deadline = _floor_minute(proposal.conflict.effective.deadline.astimezone(tz))

    # Align sub-minute latest_deadline downward (never ceil past resident's bound).
    if parsed.latest_deadline is not None:
        parsed = parsed.model_copy(update={"latest_deadline": _floor_minute(parsed.latest_deadline.astimezone(tz))})

    # --- A. Structural validation (applies to BOTH NL and authenticated structured form) ---
    if parsed.intent == CounterOfferIntent.APPROVE_EXISTING_OPTION:
        if not parsed.referenced_option_id or parsed.referenced_option_id not in opt_by_id:
            return _ungrounded_clarify(
                "Phương án được nhắc tới không thuộc danh sách phương án hợp lệ hiện tại. "
                "Vui lòng chọn trực tiếp từ thẻ phương án."
            )

    if parsed.intent == CounterOfferIntent.COUNTER_OFFER:
        if (
            parsed.desired_target_soc_pct is not None
            and parsed.minimum_target_soc_pct is not None
            and parsed.minimum_target_soc_pct > parsed.desired_target_soc_pct
        ):
            return _ungrounded_clarify("Mức pin tối thiểu đang cao hơn mức mong muốn. Vui lòng xác nhận lại mức pin.")
        if parsed.latest_deadline is not None and parsed.latest_deadline < current_deadline:
            return _ungrounded_clarify(
                f"Giờ lấy xe đề xuất sớm hơn hạn hiện tại ({current_deadline.strftime('%H:%M')}). "
                "Vui lòng nhập đầy đủ ngày giờ nếu muốn gia hạn sang ngày hôm sau hoặc giữ nguyên hạn hiện tại."
            )
        if parsed.allow_deadline_extension is True and (
            parsed.latest_deadline is None or parsed.latest_deadline <= current_deadline
        ):
            return _ungrounded_clarify("Vui lòng cho biết giờ lấy xe muộn nhất cụ thể sau hạn hiện tại.")
        has_lower_target = (
            parsed.desired_target_soc_pct is not None and parsed.desired_target_soc_pct < current_soc
        ) or (parsed.minimum_target_soc_pct is not None and parsed.minimum_target_soc_pct < current_soc)
        if parsed.allow_target_soc_reduction is True and not has_lower_target:
            return _ungrounded_clarify(
                f"Vui lòng cho biết mức pin mục tiêu hoặc tối thiểu cụ thể (dưới {current_soc:g}%)."
            )

    # Structured form ends here (explicit authenticated user input).
    if raw_message is None:
        return parsed

    # --- B. Server-side NL grounding against raw user utterance (C01) ---
    ref_now = station_now or proposal.conflict.provenance.as_of
    ev = _extract_raw_evidence(raw_message, proposal, station_now=ref_now, timezone_name=timezone)

    # 1. Malformed calendar date or direct contradiction in raw utterance -> fail closed, ZERO mutation.
    if ev.has_malformed_date:
        return _ungrounded_clarify(
            "Ngày hoặc giờ bạn nhập không hợp lệ theo lịch dương. Vui lòng kiểm tra và nhập lại."
        )
    if ev.has_deadline_contradiction or ev.has_soc_contradiction:
        return _ungrounded_clarify(
            "Yêu cầu chứa ràng buộc mâu thuẫn nhau nên hệ thống không tự suy diễn. "
            "Vui lòng xác nhận rõ bạn muốn giữ nguyên hay thay đổi mức pin / giờ lấy xe."
        )

    # 2. Vague-only utterance ("tùy bạn", "sao cũng được", "không nhất thiết đầy") -> NEVER invent permissions/values!
    if ev.is_vague_only:
        if (
            parsed.intent not in (CounterOfferIntent.AMBIGUOUS, CounterOfferIntent.ASK_CLARIFICATION)
            or parsed.allow_deadline_extension is not None
            or parsed.allow_target_soc_reduction is not None
            or parsed.latest_deadline is not None
            or parsed.desired_target_soc_pct is not None
            or parsed.minimum_target_soc_pct is not None
            or parsed.referenced_option_id is not None
        ):
            return _ungrounded_clarify(
                "Yêu cầu chưa nêu rõ con số hoặc phương án cụ thể. "
                "Vui lòng cho biết mức pin tối thiểu (%) hoặc giờ lấy xe muộn nhất (HH:MM) bạn chấp nhận."
            )
        return parsed

    # 3. Grounding for APPROVE_EXISTING_OPTION (C01a): real ID alone is NOT enough — must be uniquely, positively
    #    selected AND satisfy ALL grounded deadline/SOC constraints via the shared predicate!
    gc = _derive_grounded_constraints(ev, current_deadline=current_deadline, current_soc=current_soc)

    if parsed.intent == CounterOfferIntent.APPROVE_EXISTING_OPTION:
        ref_id = parsed.referenced_option_id
        if not ref_id or ref_id not in opt_by_id:
            return _ungrounded_clarify("Không tìm thấy phương án hợp lệ tương ứng. Vui lòng chọn trực tiếp trên thẻ.")
        if ev.has_negated_option and ref_id not in ev.positive_option_ids:
            return _ungrounded_clarify(
                "Bạn đang từ chối phương án đó nên hệ thống không chọn nó. "
                "Vui lòng chọn phương án khác hoặc nêu rõ yêu cầu pin/giờ."
            )
        if len(ev.positive_option_ids) != 1 or ref_id not in ev.positive_option_ids:
            return _ungrounded_clarify(
                "Không thấy lựa chọn phương án rõ ràng trong tin nhắn. Vui lòng chọn trực tiếp phương án trên thẻ."
            )
        chosen_opt = opt_by_id[ref_id]
        if (
            gc.soft_pref_only_deadline is not None
            or gc.earlier_only_deadline is not None
            or not _option_satisfies_constraints(
                chosen_opt,
                allow_deadline=gc.allow_deadline,
                latest_deadline=gc.latest_deadline,
                allow_soc=gc.allow_soc,
                minimum_soc=gc.minimum_soc,
            )
        ):
            return _ungrounded_clarify(
                "Phương án được nhắc tới mâu thuẫn với ràng buộc giờ/pin bạn vừa nêu. "
                "Vui lòng xác nhận rõ phương án khác hoặc nêu mức pin/giờ mong muốn."
            )
        return parsed

    # 4. Grounding for REJECT_ALL: must be backed by explicit reject-all text.
    if parsed.intent == CounterOfferIntent.REJECT_ALL:
        if not ev.has_reject_all:
            return _ungrounded_clarify(
                "Chưa rõ bạn muốn từ chối toàn bộ đề xuất hay thay đổi yêu cầu. Vui lòng xác nhận hoặc bấm nút Từ chối."
            )
        return parsed

    # 5. Grounding for COUNTER_OFFER numeric bounds & permissions by semantic role (C01/C01a/C02a).
    if parsed.intent == CounterOfferIntent.COUNTER_OFFER:
        # 5a. SOC grounding by semantic role (desired vs minimum — never flatten into a single bag of numbers!)
        if parsed.allow_target_soc_reduction is True:
            if ev.explicit_soc_refusal or (not ev.desired_soc_values and not ev.minimum_soc_values):
                return _ungrounded_clarify(
                    "Tin nhắn không có chấp thuận giảm mức pin rõ ràng — hệ thống không thể tự suy diễn mức pin thấp hơn. "
                    "Vui lòng xác nhận lại yêu cầu hoặc dùng biểu mẫu cấu trúc."
                )
            # Check desired role grounding
            if parsed.desired_target_soc_pct is not None and not _soc_in_set(
                parsed.desired_target_soc_pct, ev.desired_soc_values
            ):
                return _ungrounded_clarify(
                    "Mức pin mong muốn không khớp vai trò số liệu bạn nhập (không tự hạ mức mong muốn xuống mức tối thiểu). "
                    "Vui lòng xác nhận lại hoặc dùng biểu mẫu cấu trúc."
                )
            # Check minimum role grounding
            if parsed.minimum_target_soc_pct is not None and not _soc_in_set(
                parsed.minimum_target_soc_pct, ev.minimum_soc_values
            ):
                return _ungrounded_clarify(
                    "Mức pin tối thiểu không khớp vai trò số liệu bạn nhập. Vui lòng xác nhận lại hoặc dùng biểu mẫu cấu trúc."
                )
            # Never allow silent omission of an explicitly stated desired or minimum role!
            if ev.desired_soc_values and parsed.desired_target_soc_pct is None:
                return _ungrounded_clarify(
                    "Tin nhắn có nêu rõ mức pin mong muốn nhưng bị thiếu khi trích xuất — vui lòng xác nhận lại hoặc dùng biểu mẫu cấu trúc."
                )
            if ev.minimum_soc_values and parsed.minimum_target_soc_pct is None:
                return _ungrounded_clarify(
                    "Tin nhắn có nêu rõ mức pin tối thiểu nhưng bị thiếu khi trích xuất — vui lòng xác nhận lại hoặc dùng biểu mẫu cấu trúc."
                )
        else:
            for soc_val in (parsed.desired_target_soc_pct, parsed.minimum_target_soc_pct):
                if soc_val is not None and not _soc_in_set(soc_val, ev.all_raw_soc_values):
                    return _ungrounded_clarify(
                        "Không đối chiếu được mức pin (%) với nội dung bạn nhập. Vui lòng nhập lại hoặc dùng biểu mẫu cấu trúc."
                    )
            if parsed.allow_target_soc_reduction is False and not ev.explicit_soc_refusal:
                if not (
                    parsed.minimum_target_soc_pct is not None
                    and parsed.minimum_target_soc_pct >= current_soc
                    and _soc_in_set(parsed.minimum_target_soc_pct, ev.minimum_soc_values)
                ):
                    return _ungrounded_clarify(
                        "Chưa xác định rõ bạn có muốn giữ nguyên mức pin hay không. Vui lòng xác nhận lại."
                    )
            if ev.explicit_soc_refusal and parsed.allow_target_soc_reduction is None:
                parsed = parsed.model_copy(
                    update={
                        "allow_target_soc_reduction": False,
                        "desired_target_soc_pct": None,
                        "minimum_target_soc_pct": None,
                    }
                )

        # 5b. Deadline grounding
        if parsed.allow_deadline_extension is True:
            if ev.explicit_deadline_refusal:
                return _ungrounded_clarify(
                    "Tin nhắn của bạn nêu giữ nguyên giờ lấy xe — hệ thống không thể tự suy diễn gia hạn giờ. "
                    "Vui lòng xác nhận lại yêu cầu hoặc dùng biểu mẫu cấu trúc."
                )
            if parsed.latest_deadline is None or parsed.latest_deadline not in ev.confirmed_extension_deadlines:
                return _ungrounded_clarify(
                    "Không đối chiếu được giờ lấy xe muộn nhất đã xác nhận với nội dung bạn nhập "
                    "(hoặc giờ chỉ mới là mong muốn chưa xác nhận là hạn muộn nhất). "
                    "Vui lòng nêu rõ ví dụ 'muộn nhất 07:30' hoặc dùng biểu mẫu cấu trúc."
                )
            if ev.explicit_latest_deadlines and parsed.latest_deadline not in ev.explicit_latest_deadlines:
                return _ungrounded_clarify(
                    "Tin nhắn của bạn có nhiều mốc giờ — vui lòng xác nhận lại giờ lấy xe muộn nhất bạn chấp nhận."
                )
        else:
            if parsed.latest_deadline is not None:
                is_grounded_equal = parsed.latest_deadline == current_deadline and ev.explicit_deadline_refusal
                if not is_grounded_equal and parsed.latest_deadline not in ev.all_raw_deadlines:
                    return _ungrounded_clarify(
                        "Không đối chiếu được mốc giờ lấy xe với nội dung bạn nhập. Vui lòng nhập lại hoặc dùng biểu mẫu cấu trúc."
                    )
            if parsed.allow_deadline_extension is False and not ev.explicit_deadline_refusal:
                if not (parsed.latest_deadline == current_deadline and current_deadline in ev.all_raw_deadlines):
                    return _ungrounded_clarify(
                        "Chưa xác định rõ bạn có muốn giữ nguyên giờ lấy xe hay không. Vui lòng xác nhận lại."
                    )
            if ev.explicit_deadline_refusal and parsed.allow_deadline_extension is None:
                parsed = parsed.model_copy(
                    update={"allow_deadline_extension": False, "latest_deadline": current_deadline}
                )

        # Pure refusal without any positive concession must always ask for clarification (never trigger rollout).
        if (
            not parsed.requires_clarification
            and parsed.allow_deadline_extension is not True
            and parsed.allow_target_soc_reduction is not True
        ):
            parsed = parsed.model_copy(
                update={
                    "requires_clarification": True,
                    "question": parsed.question
                    or "Đã ghi nhận ràng buộc của bạn. Vui lòng nêu rõ mức pin (%) hoặc giờ lấy xe (HH:MM) bạn chấp nhận điều chỉnh.",
                }
            )

    return parsed


async def parse_resident_counter_offer(
    raw_message: str,
    proposal: ProposalRecord,
    *,
    station_now: datetime,
    timezone: str,
    timeout_s: float = 15.0,
    llm_parser: CounterOfferParserFn | None = None,
) -> ResidentCounterOffer:
    """Parse resident message via injected/configured structured LLM, falling back to deterministic parser in mock mode.

    ALWAYS hardens and grounds the resulting ResidentCounterOffer against server-owned `raw_message`.
    """
    if llm_parser is not None:
        try:
            async with asyncio.timeout(timeout_s):
                raw = await llm_parser(raw_message, proposal, station_now, timezone)
            validated = ResidentCounterOffer.model_validate(raw)
        except (TimeoutError, OpenAIError) as exc:
            raise _LlmParserUnavailableError(f"LLM parser unavailable: {type(exc).__name__}") from exc
        except ValidationError as exc:
            logger.warning(
                "negotiation_parser_schema_error proposal_id=%s errors=%s", proposal.proposal_id, exc.errors()
            )
            return _ungrounded_clarify(
                "Không thể trích xuất yêu cầu hợp lệ. Vui lòng nêu rõ mức pin (%) hoặc giờ lấy xe (HH:MM), hoặc dùng biểu mẫu có cấu trúc."
            )
        return _validate_and_harden_parsed(
            validated, proposal, timezone=timezone, raw_message=raw_message, station_now=station_now
        )

    settings = get_settings()
    if settings.llm_provider == "mock" or (settings.llm_provider == "openai" and not settings.openai_api_key):
        parsed = deterministic_parse_counter_offer(raw_message, proposal, station_now=station_now, timezone=timezone)
        return _validate_and_harden_parsed(
            parsed, proposal, timezone=timezone, raw_message=raw_message, station_now=station_now
        )

    prompt = _render_parser_prompt(raw_message, proposal, station_now, timezone)
    try:
        async with asyncio.timeout(timeout_s):
            llm = get_structured_llm("classify", ResidentCounterOffer)
            raw = await llm.ainvoke(prompt)
        validated = ResidentCounterOffer.model_validate(raw)
    except (TimeoutError, OpenAIError) as exc:
        logger.error(
            "negotiation_parser_llm_unavailable proposal_id=%s err=%s", proposal.proposal_id, type(exc).__name__
        )
        raise _LlmParserUnavailableError(f"LLM parser unavailable: {type(exc).__name__}") from exc
    except ValidationError as exc:
        logger.warning("negotiation_parser_schema_error proposal_id=%s errors=%s", proposal.proposal_id, exc.errors())
        return _ungrounded_clarify(
            "Không thể trích xuất yêu cầu hợp lệ. Vui lòng nêu rõ mức pin (%) hoặc giờ lấy xe (HH:MM), hoặc dùng biểu mẫu có cấu trúc."
        )
    return _validate_and_harden_parsed(
        validated, proposal, timezone=timezone, raw_message=raw_message, station_now=station_now
    )


def _apply_preference_invalidation(
    options: tuple[ConcessionOption, ...],
    counter: ResidentCounterOffer,
) -> tuple[tuple[ConcessionOption, ...], tuple[str, ...]]:
    """Invalidate existing options that conflict with newly stated grounded binding resident preferences (C06/C01a)."""
    if counter.intent not in (CounterOfferIntent.COUNTER_OFFER,):
        return options, ()
    updated: list[ConcessionOption] = []
    invalidated_ids: list[str] = []
    for opt in options:
        if opt.invalidated:
            updated.append(opt)
            continue
        if not _option_satisfies_constraints(
            opt,
            allow_deadline=counter.allow_deadline_extension,
            latest_deadline=counter.latest_deadline,
            allow_soc=counter.allow_target_soc_reduction,
            minimum_soc=counter.minimum_target_soc_pct,
        ):
            updated.append(opt.model_copy(update={"invalidated": True}))
            invalidated_ids.append(opt.option_id)
        else:
            updated.append(opt)
    return tuple(updated), tuple(invalidated_ids)


def _rejection_explanation(rejection: CandidateRejection) -> str:
    messages = {
        CandidateRejection.INVALID_PATCH: "Đề xuất chưa thay đổi cam kết hợp lệ hoặc chưa có quyền điều chỉnh tương ứng.",
        CandidateRejection.OPTIMISTIC_ENERGY_BOUND: (
            "Theo giới hạn vật lý tối đa của trụ sạc và thời gian còn lại, không đủ khả năng nạp đạt mức pin đề xuất."
        ),
        CandidateRejection.SUBJECT_MISS: (
            "Mô phỏng theo chiến lược trạm hiện tại cho thấy phương án đề xuất vẫn chưa đạt kịp mức pin vào giờ lấy xe."
        ),
        CandidateRejection.PEER_REGRESSION: (
            "Phương án đề xuất không vượt qua kiểm tra điều kiện ảnh hưởng tới các cam kết sạc khác trong kịch bản hiện tại."
        ),
        CandidateRejection.INSUFFICIENT_EVIDENCE: (
            "Cửa sổ mô phỏng hiện tại không đủ dữ kiện để xác minh chắc chắn phương án đề xuất."
        ),
        CandidateRejection.HARD_SAFETY: "Phương án không đạt điều kiện an toàn vật lý của trạm.",
        CandidateRejection.CONDITIONAL_DISPATCH: "Phương án cần phê duyệt điều khiển bổ sung nên chưa đủ điều kiện đề xuất tự động.",
        CandidateRejection.SUBJECT_ALREADY_MET: "Cam kết hiện tại đã đạt mục tiêu theo trạng thái mới nhất của trạm.",
        CandidateRejection.PROVENANCE_MISMATCH: "Trạng thái trạm vừa thay đổi trong lúc kiểm tra — vui lòng thử lại.",
    }
    return messages.get(rejection, "Không xác minh được phương án đề xuất theo trạng thái trạm hiện tại.")


def _find_resident_option(card_options: tuple[ResidentOption, ...], option_id: str) -> ResidentOption | None:
    return next((opt for opt in card_options if opt.option_id == option_id), None)


def _project_card(proposal: ProposalRecord, actor: ActorContext, station_now: datetime) -> ResidentProposal:
    return project_proposal_for_resident(proposal, actor).model_copy(update={"server_now": station_now})


def _persist_proposal_update(
    proposal: ProposalRecord,
    *,
    options: tuple[ConcessionOption, ...],
    now: datetime,
    reason: str,
) -> ProposalRecord:
    updated = proposal.model_copy(
        update={
            "version": proposal.version + 1,
            "options": options,
            "updated_at": now,
            "status_reason": reason,
        }
    )
    saved = repository.update_negotiation_proposal_options(updated, expected_version=proposal.version)
    if saved is None:
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Đề xuất đã thay đổi trạng thái — vui lòng tải lại")
    return saved


async def _refresh_counter_offer(
    rt: StationRuntime,
    proposal: ProposalRecord,
    *,
    snapshot: CapturedSnapshot | None = None,
    options: tuple[ConcessionOption, ...] | None = None,
    reason: str = "",
) -> tuple[ProposalRecord, datetime]:
    """Revalidate the proposal after asynchronous work and persist options under the same locks."""
    _sync_runtime_clock(rt, for_decision=True)
    async with rt.booking_lock, rt.decision_lock():
        now = _decision_now(rt)
        latest = repository.get_negotiation_proposal(proposal.proposal_id)
        if latest is None:
            raise _proposal_not_found()
        _check_expiry(latest, now)
        if latest.status != ProposalStatus.PROPOSED or latest.version != proposal.version:
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Đề xuất đã thay đổi trạng thái — vui lòng tải lại")
        if (
            now != rt.simulator.now
            or rt.has_pending_safety()
            or latest.conflict.booking_id in rt.safety_hold_booking_ids
            or rt.negotiation_recovery_blocked
            or rt.unresolved_negotiation_applies
        ):
            raise DomainError(ErrorCode.COPILOT_NOT_READY, "Trạm chưa sẵn sàng để cập nhật đề xuất")
        if snapshot is not None and not _snapshot_is_current(rt, snapshot, now):
            raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Trạng thái trạm đã thay đổi — vui lòng kiểm chứng lại")
        if options is not None:
            commit_now = _decision_now(rt)
            _check_expiry(latest, commit_now)
            if commit_now != now:
                raise DomainError(ErrorCode.COPILOT_NOT_READY, "Đồng hồ trạm đã tiến trước khi cập nhật đề xuất")
            latest = _persist_proposal_update(latest, options=options, now=now, reason=reason)
        return latest, now


async def submit_counter_offer(
    proposal_id: str,
    request: NegotiationCounterOfferRequest,
    resident_id: str,
    *,
    rt: StationRuntime | None = None,
    config: NegotiationConfig | None = None,
    llm_parser: CounterOfferParserFn | None = None,
) -> ResidentCounterOfferResult:
    """Parse/validate a resident NL or structured counter-offer, invalidate conflicting grounded options,
    and verify at most ONE candidate rollout (C06/C08). NEVER mutates booking or auto-approves.
    """
    rt = rt or get_runtime()
    cfg = config or load_negotiation_config()
    station_id = rt.config.station_id
    timezone_name = rt.config.timezone
    actor = ActorContext(actor_id=resident_id, station_id=station_id, role=Role.RESIDENT)

    await _ensure_reconciled(rt, station_id=station_id)
    now = _sync_runtime_clock(rt, for_decision=True)

    proposal = repository.get_negotiation_proposal(proposal_id)
    if proposal is None or proposal.conflict.owner_id != resident_id or proposal.conflict.station_id != station_id:
        raise _proposal_not_found()

    booking_id = proposal.conflict.booking_id
    _check_expiry(proposal, now)
    if proposal.status in (ProposalStatus.EXPIRED, ProposalStatus.SUPERSEDED):
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
    if proposal.status != ProposalStatus.PROPOSED:
        raise DomainError(ErrorCode.APPROVAL_ALREADY_DECIDED, f"Đề xuất đã ở trạng thái {proposal.status.value}")
    if proposal.version != request.proposal_version:
        raise DomainError(ErrorCode.PROPOSAL_EXPIRED, "Phiên bản đề xuất không khớp — vui lòng tải lại")

    if now != rt.simulator.now or rt.has_pending_safety() or booking_id in rt.safety_hold_booking_ids:
        raise DomainError(
            ErrorCode.COPILOT_NOT_READY, "Trạm đang xử lý sự kiện an toàn — chưa thể mô phỏng phương án mới"
        )

    # 1. Parse NL message (with strict server-side grounding) or validate authenticated structured counter-offer.
    if request.message is not None:
        raw_message = request.message.strip()
        if is_prompt_injection_or_override(raw_message):
            card = _project_card(proposal, actor, now)
            refused_parsed = _ungrounded_clarify("Yêu cầu vượt phạm vi thương lượng lịch sạc đã bị từ chối.")
            return ResidentCounterOfferResult(
                status=CounterOfferStatus.REFUSED,
                proposal=card,
                parsed=refused_parsed,
                explanation=(
                    "Tôi không thể bỏ qua quy tắc an toàn, tự động duyệt, điều khiển công suất trực tiếp "
                    "hay tiết lộ thông tin xe khác. Bạn chỉ có thể thương lượng mức pin (%) và giờ lấy xe của chính mình."
                ),
                clarification_question=refused_parsed.question,
                applied=False,
                candidate_rollouts=0,
            )
        try:
            parsed = await parse_resident_counter_offer(
                raw_message,
                proposal,
                station_now=now,
                timezone=timezone_name,
                timeout_s=cfg.timeout_s,
                llm_parser=llm_parser,
            )
        except _LlmParserUnavailableError:
            proposal, now = await _refresh_counter_offer(rt, proposal)
            card = _project_card(proposal, actor, now)
            fallback_parsed = _ungrounded_clarify(
                "Trợ lý ngôn ngữ tạm thời không khả dụng. Vui lòng chọn phương án có sẵn hoặc nhập biểu mẫu có cấu trúc."
            )
            return ResidentCounterOfferResult(
                status=CounterOfferStatus.LLM_FALLBACK,
                proposal=card,
                parsed=fallback_parsed,
                explanation=fallback_parsed.question or "",
                clarification_question=fallback_parsed.question,
                applied=False,
                candidate_rollouts=0,
            )
    else:
        assert request.structured is not None
        parsed = _validate_and_harden_parsed(
            request.structured, proposal, timezone=timezone_name, raw_message=None, station_now=now
        )

    proposal, now = await _refresh_counter_offer(rt, proposal)

    # 2. Apply preference invalidation ONLY from grounded binding preferences (C06/C01).
    invalidated_options, invalidated_ids = _apply_preference_invalidation(proposal.options, parsed)

    # 3. Handle non-counteroffer intents cleanly without wasting any simulation rollout.
    if parsed.intent == CounterOfferIntent.APPROVE_EXISTING_OPTION:
        card = _project_card(proposal, actor, now)
        matched = _find_resident_option(card.options, parsed.referenced_option_id or "")
        if matched is None:
            return ResidentCounterOfferResult(
                status=CounterOfferStatus.CLARIFICATION_NEEDED,
                proposal=card,
                parsed=parsed.model_copy(update={"requires_clarification": True}),
                explanation="Không tìm thấy phương án hợp lệ tương ứng. Vui lòng chọn trực tiếp từ danh sách phương án.",
                clarification_question="Bạn muốn chọn phương án nào trong danh sách hiện có?",
                applied=False,
                candidate_rollouts=0,
            )
        tz = ZoneInfo(timezone_name)
        return ResidentCounterOfferResult(
            status=CounterOfferStatus.OPTION_SELECTED,
            proposal=card,
            parsed=parsed,
            recommended_option=matched,
            explanation=(
                f"Đã chọn phương án {matched.target_soc_pct:g}% trước {matched.deadline.astimezone(tz).strftime('%H:%M')} "
                f"(cam kết gốc: {card.original.target_soc_pct:g}% trước {card.original.deadline.astimezone(tz).strftime('%H:%M')}). "
                "Thay đổi CHƯA được áp dụng — vui lòng bấm Xác nhận áp dụng để kiểm chứng lại và lưu."
            ),
            applied=False,
            candidate_rollouts=0,
        )

    if parsed.intent == CounterOfferIntent.REJECT_ALL:
        card = _project_card(proposal, actor, now)
        return ResidentCounterOfferResult(
            status=CounterOfferStatus.REJECT_REQUESTED,
            proposal=card,
            parsed=parsed,
            explanation=(
                "Bạn muốn giữ nguyên lịch sạc hiện tại và từ chối đề xuất điều chỉnh. "
                "Vui lòng xác nhận Từ chối để hệ thống ghi nhận quyết định của bạn."
            ),
            applied=False,
            candidate_rollouts=0,
        )

    if (
        parsed.intent in (CounterOfferIntent.ASK_CLARIFICATION, CounterOfferIntent.AMBIGUOUS)
        or parsed.requires_clarification
    ):
        active_prop = proposal
        if invalidated_ids:
            active_prop, now = await _refresh_counter_offer(
                rt, proposal, options=invalidated_options, reason="preferences_invalidated_options"
            )
        card = _project_card(active_prop, actor, now)
        question = parsed.question or "Vui lòng nêu rõ mức pin (%) hoặc giờ lấy xe (HH:MM) bạn mong muốn."
        return ResidentCounterOfferResult(
            status=CounterOfferStatus.CLARIFICATION_NEEDED,
            proposal=card,
            parsed=parsed,
            invalidated_option_ids=invalidated_ids,
            explanation=question,
            clarification_question=question,
            applied=False,
            candidate_rollouts=0,
        )

    # 4. Counter-offer verification: fresh atomic snapshot + 1 baseline + AT MOST 1 candidate rollout (C08).
    bookings_now = rt.store.active_bookings()
    deadlines = tuple(b.request.deadline for b in bookings_now)
    if parsed.latest_deadline is not None:
        deadlines += (parsed.latest_deadline,)
    required_h = _required_minutes(rt.simulator.now, deadlines)
    if required_h > cfg.horizon_limit_minutes:
        active_prop = proposal
        if invalidated_ids:
            active_prop, now = await _refresh_counter_offer(
                rt, proposal, options=invalidated_options, reason="preferences_invalidated_options"
            )
        card = _project_card(active_prop, actor, now)
        return ResidentCounterOfferResult(
            status=CounterOfferStatus.INFEASIBLE,
            proposal=card,
            parsed=parsed,
            invalidated_option_ids=invalidated_ids,
            rejection_reason=CandidateRejection.INSUFFICIENT_EVIDENCE,
            explanation=_rejection_explanation(CandidateRejection.INSUFFICIENT_EVIDENCE),
            applied=False,
            candidate_rollouts=0,
        )

    try:
        fresh_snap = await capture_atomic_snapshot(rt, horizon_minutes=required_h)
    except SnapshotNotReadyError as exc:
        raise DomainError(
            ErrorCode.COPILOT_NOT_READY, f"Trạm chưa sẵn sàng để mô phỏng phương án đề xuất ({exc.reason.value})"
        ) from exc

    now = _decision_now(rt)
    _check_expiry(proposal, now)
    if now != fresh_snap.envelope.as_of:
        raise DomainError(ErrorCode.COPILOT_NOT_READY, "Đồng hồ trạm đã tiến trong lúc chụp dữ liệu")

    def _live_busy() -> bool:
        return rt.lock.locked() or rt.has_pending_safety()

    try:
        async with asyncio.timeout(cfg.timeout_s):
            baseline = await run_negotiation_baseline(fresh_snap, live_busy_probe=_live_busy)
            evaluation = await evaluate_counter_offer(
                fresh_snap,
                baseline,
                booking_id,
                parsed,
                config=cfg,
                live_busy_probe=_live_busy,
            )
    except TimeoutError as exc:
        raise DomainError(ErrorCode.COPILOT_NOT_READY, "Quá thời gian kiểm chứng phương án đề xuất") from exc
    except RuntimeError as exc:
        raise DomainError(ErrorCode.COPILOT_CAPACITY, "Hệ thống mô phỏng đang bận — vui lòng thử lại") from exc

    rollouts = 1 if evaluation.simulated else 0

    if evaluation.option is None:
        active_prop, now_after = await _refresh_counter_offer(
            rt,
            proposal,
            snapshot=fresh_snap,
            options=invalidated_options if invalidated_ids else None,
            reason="preferences_invalidated_options",
        )
        card = _project_card(active_prop, actor, now_after)
        reason = evaluation.rejection or CandidateRejection.SUBJECT_MISS
        return ResidentCounterOfferResult(
            status=CounterOfferStatus.INFEASIBLE,
            proposal=card,
            parsed=parsed,
            invalidated_option_ids=invalidated_ids,
            rejection_reason=reason,
            explanation=_rejection_explanation(reason),
            applied=False,
            candidate_rollouts=rollouts,
        )

    # Verified counter-offer option -> merge into proposal.options, bump version via atomic CAS!
    new_opt = evaluation.option
    merged_options = (*(opt for opt in invalidated_options if opt.option_id != new_opt.option_id), new_opt)
    saved_prop, now_after = await _refresh_counter_offer(
        rt,
        proposal,
        snapshot=fresh_snap,
        options=merged_options,
        reason="counter_offer_verified",
    )
    card = _project_card(saved_prop, actor, now_after)
    rec_opt = _find_resident_option(card.options, new_opt.option_id)
    tz = ZoneInfo(timezone_name)
    crossing_text = (
        f", dự kiến đạt mốc lúc {rec_opt.predicted_crossing_at.astimezone(tz).strftime('%H:%M')}"
        if rec_opt and rec_opt.predicted_crossing_at is not None
        else ""
    )
    explanation = (
        f"Đã kiểm chứng phương án mới: đạt {new_opt.revised.target_soc_pct:g}% trước "
        f"{new_opt.revised.deadline.astimezone(tz).strftime('%H:%M')} "
        f"(dự báo {new_opt.revised.soc_at_deadline_pct:g}%{crossing_text}; "
        f"cam kết gốc: {card.original.target_soc_pct:g}% trước {card.original.deadline.astimezone(tz).strftime('%H:%M')}). "
        "Phương án đã vượt qua kiểm tra điều kiện an toàn và không làm xấu cam kết khác trong kịch bản hiện tại "
        "(ước tính theo sự kiện đã biết, có thể thay đổi nếu điều kiện trạm đổi). "
        "Thay đổi CHƯA được áp dụng — vui lòng xác nhận để áp dụng."
    )
    return ResidentCounterOfferResult(
        status=CounterOfferStatus.OPTION_VERIFIED,
        proposal=card,
        parsed=parsed,
        recommended_option=rec_opt,
        invalidated_option_ids=invalidated_ids,
        explanation=explanation,
        applied=False,
        candidate_rollouts=rollouts,
    )
