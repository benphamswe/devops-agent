"""
DevSecAgent — public entry point for Slack events/commands.
Delegates to the LangGraph multi-agent graph.
"""
import asyncio
import logging
from typing import Any, AsyncIterator

from langchain_core.messages import HumanMessage
from langgraph.errors import GraphInterrupt, GraphRecursionError

from app.shared.guardrails import injection_guard
from app.shared.run_context import make_config
from app.infrastructure.graph import graph as _graph_module

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_DELAY = 60  # seconds — Gemini free tier asks to retry after ~57s

# Tools that run every turn and produce noisy status lines if surfaced.
_SILENT_TOOLS = frozenset({"read_todos", "ls_files"})


async def ainterleave_events(
    graph, inputs: dict, config
) -> AsyncIterator[tuple[str, Any]]:
    """Async generator that interleaves chat-model tokens and tool-call events.

    Yields:
        ("messages", str)         — incremental AI text chunk
        ("tool_calls", dict)      — {"name": str, "input": dict} when a tool starts

    Equivalent of LangChain 1.x stream_events(v3).interleave("messages","tool_calls")
    but async-safe and compatible with astream_events(v2).
    """
    async for event in graph.astream_events(inputs, config=config, version="v2"):
        etype = event.get("event", "")
        if etype == "on_chat_model_stream":
            text = _chunk_text(event.get("data", {}).get("chunk"))
            if text:
                yield ("messages", text)
        elif etype == "on_tool_start":
            name = event.get("name", "")
            tool_input = event.get("data", {}).get("input", {})
            yield ("tool_calls", {"name": name, "input": tool_input})


class DevSecAgent:
    async def run(
        self,
        user_message: str,
        user_id: str = "unknown",
        thread_id: str | None = None,
        channel_id: str = "",
        thread_ts: str | None = None,
    ) -> str:
        # Guardrail layer 4 — injection check before entering the graph
        is_safe, reason = injection_guard.check(user_message)
        if not is_safe:
            logger.warning("Injection guard blocked %s: %s", user_id, reason)
            return f"⚠️ Yêu cầu bị từ chối: {reason}"
        user_message = injection_guard.sanitize(user_message)

        # thread_id scopes conversation memory — same thread = shared context
        effective_thread = thread_id or f"dm:{user_id}"
        logger.info("run user=%s thread=%s text=%.120r", user_id, effective_thread, user_message)

        config = make_config(
            thread_id=effective_thread,
            user_id=user_id,
            channel_id=channel_id,
            thread_ts=thread_ts,
        )

        for attempt in range(_MAX_RETRIES):
            try:
                result = await _graph_module.graph.ainvoke(
                    {
                        "messages": [HumanMessage(content=user_message)],
                        "user_id": user_id,
                        "next": "",
                    },
                    config=config,
                )
                # Last AI message from the graph
                ai_messages = [
                    m for m in result.get("messages", [])
                    if hasattr(m, "type") and m.type == "ai" and getattr(m, "content", "")
                ]
                if ai_messages:
                    return ai_messages[-1].content

                # ainvoke() returned normally but produced no AI text — check whether
                # the graph is actually suspended at an interrupt() checkpoint.
                # This happens when interrupt() fires inside a subgraph: the parent
                # graph saves the checkpoint but does not re-raise GraphInterrupt.
                snapshot = await _graph_module.graph.aget_state(config)
                if snapshot.tasks:
                    for task in snapshot.tasks:
                        if task.interrupts:
                            raise GraphInterrupt(task.interrupts)
                return "_(Agent không trả về kết quả)_"

            except GraphInterrupt:
                # Re-raise so the Slack handler can catch it, forward the
                # confirmation prompt to the user, and resume the graph.
                raise
            except GraphRecursionError:
                logger.warning("Graph hit recursion limit (attempt %d)", attempt + 1)
                return (
                    "⚠️ Agent thực hiện quá nhiều bước và đã dừng lại. "
                    "Nếu bạn đang tạo PR, hãy kiểm tra GitHub — PR có thể đã được tạo. "
                    "Vui lòng thử lại với yêu cầu cụ thể hơn (vd: `tạo PR cho finding #37`)."
                )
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

    async def run_stream(
        self,
        user_message: str,
        user_id: str = "unknown",
        thread_id: str | None = None,
        channel_id: str = "",
        thread_ts: str | None = None,
    ) -> AsyncIterator[str]:
        """Stream the agent's answer as incremental text deltas.

        Yields chunks of assistant text as the graph produces them. Tool-call
        planning steps carry empty content and are skipped, so only the final
        natural-language answer is streamed. Mirrors run()'s guardrails and
        Gemini rate-limit retry (retry is only possible before the first token).
        """
        # Guardrail layer 4 — injection check before entering the graph
        is_safe, reason = injection_guard.check(user_message)
        if not is_safe:
            logger.warning("Injection guard blocked %s: %s", user_id, reason)
            yield f"⚠️ Yêu cầu bị từ chối: {reason}"
            return
        user_message = injection_guard.sanitize(user_message)

        effective_thread = thread_id or f"dm:{user_id}"
        inputs = {
            "messages": [HumanMessage(content=user_message)],
            "user_id": user_id,
            "next": "",
        }
        config = make_config(
            thread_id=effective_thread,
            user_id=user_id,
            channel_id=channel_id,
            thread_ts=thread_ts,
        )

        for attempt in range(_MAX_RETRIES):
            emitted = False
            try:
                async for kind, data in ainterleave_events(_graph_module.graph, inputs, config):
                    if kind == "messages":
                        emitted = True
                        yield data
                    elif kind == "tool_calls":
                        name = data.get("name", "")
                        if name and name not in _SILENT_TOOLS:
                            yield f"_[{name}]_\n"
                return

            except Exception as e:
                err = str(e)
                is_rate_limit = (
                    "429" in err or "ResourceExhausted" in err or "quota" in err.lower()
                )
                # Retry only if nothing has been streamed yet — can't un-send tokens
                if is_rate_limit and not emitted and attempt < _MAX_RETRIES - 1:
                    logger.warning(
                        "Gemini rate limit (attempt %d/%d) — retrying in %ds",
                        attempt + 1, _MAX_RETRIES, _RETRY_DELAY,
                    )
                    await asyncio.sleep(_RETRY_DELAY)
                    continue
                if emitted:
                    return  # partial answer already delivered; stop quietly
                if is_rate_limit:
                    yield "⏳ Gemini API đang bận (rate limit). Vui lòng thử lại sau 1 phút."
                    return
                logger.exception("Graph stream failed (attempt %d)", attempt + 1)
                yield "❌ Có lỗi xảy ra khi xử lý yêu cầu. Vui lòng thử lại."
                return


def _chunk_text(chunk) -> str:
    """Extract plain text from an AIMessageChunk.

    OpenAI/Gemini emit a string; Anthropic emits a list of content blocks.
    """
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") for b in content if isinstance(b, dict)
        )
    return ""


agent = DevSecAgent()
