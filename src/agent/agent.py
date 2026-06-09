"""
DevSecAgent — public entry point for Slack events/commands.
Delegates to the LangGraph multi-agent graph.
"""
import asyncio
import logging

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from ..core.guardrails import injection_guard
from .graph import graph

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_DELAY = 60  # seconds — Gemini free tier asks to retry after ~57s


class DevSecAgent:
    async def run(self, user_message: str, user_id: str = "unknown") -> str:
        # Guardrail layer 4 — injection check before entering the graph
        is_safe, reason = injection_guard.check(user_message)
        if not is_safe:
            logger.warning("Injection guard blocked %s: %s", user_id, reason)
            return f"⚠️ Yêu cầu bị từ chối: {reason}"
        user_message = injection_guard.sanitize(user_message)

        for attempt in range(_MAX_RETRIES):
            try:
                result = await graph.ainvoke(
                    {
                        "messages": [HumanMessage(content=user_message)],
                        "user_id": user_id,
                        "next": "",
                    },
                    config=RunnableConfig(configurable={"user_id": user_id}),
                )
                # Last AI message from the graph
                ai_messages = [
                    m for m in result.get("messages", [])
                    if hasattr(m, "type") and m.type == "ai" and getattr(m, "content", "")
                ]
                return ai_messages[-1].content if ai_messages else "_(Agent không trả về kết quả)_"

            except Exception as e:
                err = str(e)
                if "429" in err or "ResourceExhausted" in err or "quota" in err.lower():
                    if attempt < _MAX_RETRIES - 1:
                        logger.warning(
                            "Gemini rate limit (attempt %d/%d) — retrying in %ds",
                            attempt + 1, _MAX_RETRIES, _RETRY_DELAY,
                        )
                        await asyncio.sleep(_RETRY_DELAY)
                        continue
                    return "⏳ Gemini API đang bận (rate limit). Vui lòng thử lại sau 1 phút."
                logger.exception("Graph invocation failed (attempt %d)", attempt + 1)
                return "❌ Có lỗi xảy ra khi xử lý yêu cầu. Vui lòng thử lại."

        return "❌ Không thể xử lý sau nhiều lần thử."


agent = DevSecAgent()
