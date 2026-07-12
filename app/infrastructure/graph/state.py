from typing import Annotated, Literal
from typing_extensions import TypedDict, NotRequired
from langgraph.graph.message import add_messages
from langgraph.managed.is_last_step import RemainingSteps


class Todo(TypedDict):
    content: str
    status: Literal["pending", "in_progress", "completed"]


def agent_outputs_reducer(left: dict | None, right: dict | None) -> dict:
    """Merge agent outputs: right wins on key conflict."""
    if left is None:
        return right or {}
    if right is None:
        return left
    return {**left, **right}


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
    # Generic per-agent structured outputs: keyed by agent name, merged across turns
    agent_outputs: Annotated[NotRequired[dict], agent_outputs_reducer]
    # Set by router_node when the request is complex; triggers planning_node
    needs_planning: NotRequired[bool]
    # Parallel fan-out: list of batches; all agents in a batch run concurrently
    parallel_queue: NotRequired[list[list[str]]]
