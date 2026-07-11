"""Router node — two-stage intent classification.

Stage 1 (fast path, zero API calls):
  - Short affirmations or exactly one keyword category matched → regex result.
  - Zero keyword matches → history fallback → default to analysis.

Stage 2 (LLM supervisor):
  - Two or more keyword categories match → SupervisorRouter returns ordered list.
  - Low confidence → inject clarification message, route to analysis.
"""
from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from app.infrastructure.graph.state import AgentState
from app.infrastructure.graph.supervisor import CONFIDENCE_THRESHOLD, SupervisorRouter
from app.infrastructure.llm.factory import get_llm

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Keyword patterns
# ---------------------------------------------------------------------------

_REMEDIATION_KW = re.compile(
    r"(\bpull\s*request\b|\bpr\b|fix\s*pr|create\s*pr|patch|bump|update.*package|"
    r"vá\s*lỗi|fix.*finding|sửa.*finding|fix.*lỗi|sửa.*lỗi|tạo.*fix)",
    re.IGNORECASE | re.UNICODE,
)
_AUDIT_KW = re.compile(
    r"(approve|revoke|phê duyệt|duyệt|thu hồi|chấp thuận)",
    re.IGNORECASE | re.UNICODE,
)
_TRIAGE_KW = re.compile(
    r"(triage|phân\s*loại|thẩm\s*định|dương\s*tính\s*giả|false\s*positive|"
    r"true\s*positive|có\s*phải\s*lỗi\s*thật|gom\s*nhóm|tìm.*lỗi.*trùng|"
    r"tương\s*quan|correlat)",
    re.IGNORECASE | re.UNICODE,
)
_PENTEST_KW = re.compile(
    r"(pentest|pen\s*test|kiểm\s*thử\s*xâm\s*nhập|scan.*url|scan.*web|"
    r"deep.?eye|vulnerability\s*scan|web\s*scan|security\s*scan|"
    r"chạy\s*scan|bắt\s*đầu\s*scan|scan\s*target|scan.*http)",
    re.IGNORECASE | re.UNICODE,
)
_DATA_ANALYSIS_KW = re.compile(
    r"(biểu\s*đồ|chart|plot|vẽ|visuali|phân\s*tích\s*dữ\s*liệu|data\s*anal|"
    r"trend|xu\s*hướng|thống\s*kê\s*chi\s*tiết|breakdown|heatmap|histogram|"
    r"top.*lỗi|lỗi.*nhiều\s*nhất|tỷ\s*lệ.*xử\s*lý|theo\s*thời\s*gian)",
    re.IGNORECASE | re.UNICODE,
)
_PLANNING_KW = re.compile(
    r"(từng\s*bước|step.?by.?step|phân\s*tích\s*toàn\s*bộ|full\s*analysis|"
    r"comprehensive|tổng\s*hợp|tất\s*cả.*finding|all.*finding|overview\s*of)",
    re.IGNORECASE | re.UNICODE,
)
_AFFIRMATION = re.compile(
    r"^(confirm|yes|ok|được|đồng\s*ý|xác\s*nhận|ừ|oke|sure|có|tiến\s*hành|làm\s*đi|đi\s*thôi|go|proceed|tiếp tục)\s*[!.]*$",
    re.IGNORECASE | re.UNICODE,
)


def needs_planning(text: str) -> bool:
    return bool(_PLANNING_KW.search(text)) or len(text) > 200


def classify_intent(text: str, history: list | None = None) -> str:
    if _AFFIRMATION.match(text.strip()) and history:
        for msg in reversed(history[:-1]):
            content = getattr(msg, "content", "") or ""
            if _REMEDIATION_KW.search(content):
                return "remediation"
            if _AUDIT_KW.search(content):
                return "audit"
            if _TRIAGE_KW.search(content):
                return "triage"
            if _PENTEST_KW.search(content):
                return "pentest"
            if _DATA_ANALYSIS_KW.search(content):
                return "data_analysis"

    if _DATA_ANALYSIS_KW.search(text):
        return "data_analysis"
    if _PENTEST_KW.search(text):
        return "pentest"
    if _REMEDIATION_KW.search(text):
        return "remediation"
    if _AUDIT_KW.search(text):
        return "audit"
    if _TRIAGE_KW.search(text):
        return "triage"
    return "analysis"


def intent_from_recent_history(history: list) -> str | None:
    recent = history[-5:-1] if len(history) > 1 else []
    for msg in reversed(recent):
        content = getattr(msg, "content", "") or ""
        if _AUDIT_KW.search(content):
            return "audit"
        if _REMEDIATION_KW.search(content):
            return "remediation"
        if _TRIAGE_KW.search(content):
            return "triage"
        if _PENTEST_KW.search(content):
            return "pentest"
        if _DATA_ANALYSIS_KW.search(content):
            return "data_analysis"
    return None


# ---------------------------------------------------------------------------
# Router node
# ---------------------------------------------------------------------------

PARALLEL_SAFE = {"analysis", "audit", "data_analysis", "pentest"}


async def router_node(state: AgentState, config: RunnableConfig) -> dict:
    last_msg = state["messages"][-1].content if state["messages"] else ""
    history = state.get("messages", [])

    is_affirmation = bool(_AFFIRMATION.match(last_msg.strip()))
    matches = sum([
        bool(_REMEDIATION_KW.search(last_msg)),
        bool(_AUDIT_KW.search(last_msg)),
        bool(_TRIAGE_KW.search(last_msg)),
        bool(_PENTEST_KW.search(last_msg)),
        bool(_DATA_ANALYSIS_KW.search(last_msg)),
    ])

    if is_affirmation or matches == 1:
        intent = classify_intent(last_msg, history)
        logger.info("Router (regex): intent=%r", intent)
        return {
            "next": intent,
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": needs_planning(last_msg),
        }

    if matches == 0:
        context = intent_from_recent_history(history)
        if context:
            logger.info("Router (history fallback): intent=%r", context)
            return {
                "next": context,
                "agent_queue": [],
                "reflection_retry_count": 0,
                "needs_planning": needs_planning(last_msg),
            }
        return {
            "next": "analysis",
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": needs_planning(last_msg),
        }

    supervisor = SupervisorRouter(get_llm())
    route_result = await supervisor.route(last_msg, history)

    if route_result.confidence < CONFIDENCE_THRESHOLD:
        logger.info("Router (LLM): low confidence=%.2f — asking user to clarify", route_result.confidence)
        return {
            "next": "analysis",
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": False,
            "messages": [HumanMessage(content=(
                "Yêu cầu của bạn chưa đủ rõ để xác định hành động cụ thể. "
                "Bạn có thể nói rõ hơn? Ví dụ: "
                "'triage finding #5', 'tạo PR fix cho finding #3', "
                "'approve finding #7 vì đã xác nhận là lỗi thật'."
            ))],
        }

    primary = route_result.agents[0]
    remaining = route_result.agents[1:] if len(route_result.agents) > 1 else []
    logger.info("Router (LLM): primary=%r remaining=%r confidence=%.2f",
                primary, remaining, route_result.confidence)

    if remaining and all(a in PARALLEL_SAFE for a in remaining):
        return {
            "next": primary,
            "agent_queue": [],
            "parallel_queue": [remaining],
            "reflection_retry_count": 0,
            "needs_planning": needs_planning(last_msg),
        }
    return {
        "next": primary,
        "agent_queue": remaining,
        "parallel_queue": [],
        "reflection_retry_count": 0,
        "needs_planning": needs_planning(last_msg),
    }
