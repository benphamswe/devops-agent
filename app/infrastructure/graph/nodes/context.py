"""trim_context_node — drops oldest messages to stay within agent_max_messages."""
from __future__ import annotations

from langchain_core.messages import SystemMessage, trim_messages

from app.infrastructure.graph.state import AgentState
from app.shared.config import settings


async def trim_context_node(state: AgentState) -> dict:
    messages = state["messages"]
    max_msgs = settings.agent_max_messages
    if len(messages) <= max_msgs:
        return {}
    trimmed = trim_messages(
        messages,
        strategy="last",
        token_counter=lambda msgs: len(msgs),
        max_tokens=max_msgs,
        start_on="human",
        end_on=("human", "tool"),
        include_system=True,
    )
    if len(trimmed) < len(messages):
        dropped = len(messages) - len(trimmed)
        note = SystemMessage(
            content=f"[Lưu ý: {dropped} tin nhắn cũ đã bị cắt bớt để giữ trong giới hạn context.]"
        )
        trimmed = [note] + [
            m for m in trimmed
            if not isinstance(m, SystemMessage) or m.content.startswith("[Lưu ý")
        ]
    return {"messages": trimmed}
