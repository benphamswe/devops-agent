from typing import Annotated, Literal
from typing_extensions import TypedDict, NotRequired
from langgraph.graph.message import add_messages
from langgraph.managed.is_last_step import RemainingSteps


class Todo(TypedDict):
    content: str
    status: Literal["pending", "in_progress", "completed"]


def file_reducer(left: dict | None, right: dict | None) -> dict:
    """Merge two file dicts: right-side keys win; left-side keys not in right are kept."""
    if left is None:
        return right or {}
    if right is None:
        return left
    return {**left, **right}


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    user_id: str
    next: str  # routing decision set by router node
    agent_queue: list[str]
    loaded_memories: list[str]
    reflection_retry_count: int
    # Deep-agent extensions — populated only by specialists that use deep agent tools
    todos: NotRequired[list[Todo]]
    files: Annotated[NotRequired[dict[str, str]], file_reducer]
    # Required by create_react_agent to limit runaway tool-call loops
    remaining_steps: NotRequired[RemainingSteps]
    # Structured triage result written by triage_node, read by remediation_node
    triage_handoff: NotRequired[dict]
