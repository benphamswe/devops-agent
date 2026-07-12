"""
Unit tests: user_id and thread_id accessible via runtime.config in context tools.

Covers:
  - write_file receives runtime.config with user_id and does not raise.
  - get_run_context extracts user_id and thread_id correctly from a RunnableConfig.
"""
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import ToolRuntime

from app.infrastructure.graph.state import AgentState
from app.infrastructure.tools.agent.context_tools import write_file
from app.shared.run_context import get_run_context


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _state(**kwargs) -> AgentState:
    base: AgentState = {
        "messages": [],
        "user_id": "test",
        "next": "",
        "agent_queue": [],
        "loaded_memories": [],
        "reflection_retry_count": 0,
    }
    base.update(kwargs)
    return base


def _runtime_with_config(
    state: AgentState,
    config: RunnableConfig,
    tool_call_id: str = "tc-identity-001",
) -> ToolRuntime:
    return ToolRuntime(
        state=state,
        context=None,
        config=config,
        stream_writer=None,
        tool_call_id=tool_call_id,
        store=None,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_write_file_logs_user_id():
    """write_file must complete without exception when runtime.config carries user_id."""
    config = RunnableConfig(configurable={"user_id": "u42", "thread_id": "t99"})
    state = _state(files={})
    runtime = _runtime_with_config(state, config)

    result = write_file.func(
        file_path="/research/test.txt",
        content="hello",
        runtime=runtime,
    )

    # Command.update must contain the expected keys — no exception raised
    assert "files" in result.update
    assert result.update["files"]["/research/test.txt"] == "hello"


def test_get_run_context_from_toolruntime_config():
    """get_run_context must extract user_id and thread_id from a RunnableConfig."""
    config = RunnableConfig(
        configurable={"user_id": "u1", "thread_id": "t1", "channel_id": "C123"}
    )

    ctx = get_run_context(config)

    assert ctx["user_id"] == "u1"
    assert ctx["thread_id"] == "t1"
    assert ctx["channel_id"] == "C123"


def test_get_run_context_defaults_on_empty_config():
    """get_run_context must return empty strings when config has no configurable."""
    ctx = get_run_context(RunnableConfig())

    assert ctx["user_id"] == ""
    assert ctx["thread_id"] == ""
