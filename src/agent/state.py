import operator
from typing import Annotated
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    user_id: str
    next: str  # routing decision set by router node: analysis | remediation | audit | triage
    agent_queue: Annotated[list[str], operator.add]
    pending_interrupt: dict | None
    loaded_memories: list[str]
    reflection_retry_count: int
