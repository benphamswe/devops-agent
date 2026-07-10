from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage

logger = logging.getLogger(__name__)

# Required keywords in the AI response per agent type.
# If any required keyword is missing, trigger a self-correction pass.
REQUIRED_SIGNALS: dict[str, list[str]] = {
    "remediation": [],  # PR URL check done separately — tool result is structured
    "audit":       [],  # approval confirmation is structured
    "triage":      ["verdict", "confidence", "recommended_action"],
    "analysis":    [],  # free-form, no structural requirements
}

# Minimum characters in the final AI response before it is considered "too short"
MIN_RESPONSE_CHARS = 30


async def reflection_node(state) -> dict:
    """Structural quality check on the last specialist response.

    Runs after each specialist node. Checks:
    1. Minimum response length (MIN_RESPONSE_CHARS).
    2. Required signal keywords per agent type (REQUIRED_SIGNALS).

    If a check fails and retry_count < 1, injects a correction HumanMessage
    and increments reflection_retry_count so the conditional edge re-routes
    back to the same specialist for one self-correction pass.

    Returns an empty dict on pass (no state mutation needed).
    """
    ai_msgs = [
        m for m in state["messages"]
        if hasattr(m, "type") and m.type == "ai" and m.content
    ]
    if not ai_msgs:
        return {}

    last_reply: str = ai_msgs[-1].content or ""
    agent_type: str = state.get("next", "analysis")
    retry_count: int = state.get("reflection_retry_count", 0)

    # Do not retry more than once to avoid runaway loops
    if retry_count >= 1:
        return {}

    # Check minimum length
    if len(last_reply.strip()) < MIN_RESPONSE_CHARS:
        logger.warning(
            "Reflection: response too short (%d chars), triggering retry for %s",
            len(last_reply.strip()),
            agent_type,
        )
        return {
            "messages": [
                HumanMessage(
                    content="Câu trả lời quá ngắn. Vui lòng cung cấp thông tin đầy đủ hơn."
                )
            ],
            "reflection_retry_count": retry_count + 1,
            "next": agent_type,
        }

    # Check required signal keywords
    required = REQUIRED_SIGNALS.get(agent_type, [])
    missing = [kw for kw in required if kw.lower() not in last_reply.lower()]
    if missing:
        logger.warning(
            "Reflection: missing required fields %s in %s response",
            missing,
            agent_type,
        )
        correction = (
            f"Câu trả lời thiếu thông tin bắt buộc: {missing}. Bổ sung đầy đủ."
        )
        return {
            "messages": [HumanMessage(content=correction)],
            "reflection_retry_count": retry_count + 1,
            "next": agent_type,
        }

    # Pass — no issues detected
    return {}


def reflection_should_retry(state) -> str:
    """Conditional edge: retry the specialist or continue to drain_queue.

    Returns the specialist name when reflection injected a correction message
    (retry_count > 0 and the last message is a HumanMessage). Otherwise returns
    "continue" to proceed to drain_queue.
    """
    retry_count = state.get("reflection_retry_count", 0)
    msgs = state.get("messages", [])
    if (
        retry_count > 0
        and msgs
        and hasattr(msgs[-1], "type")
        and msgs[-1].type == "human"
    ):
        return state.get("next", "analysis")
    return "continue"
