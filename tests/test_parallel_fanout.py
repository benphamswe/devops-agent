"""Tests for parallel fan-out logic in drain_queue_node.

Full parallel execution requires live subgraph objects (compiled LangGraph ReAct
agents) which in turn need a real LLM and DB connection.  The tests here cover
the queue dispatch logic — the branching that selects parallel vs sequential
dispatch — using a lightweight fake state dict.

TODO: add an integration-level test that mocks the subgraphs (analysis_subgraph,
audit_subgraph, etc.) using unittest.mock.AsyncMock and verifies that
asyncio.gather is called with the correct coroutines when a parallel batch is
present.
"""
import os

os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("GITHUB_OWNER", "test-owner")
os.environ.setdefault("GITHUB_REPO", "test-repo")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost:5432/t")

import pytest
from unittest.mock import AsyncMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(agent_queue=None, parallel_queue=None, messages=None, agent_outputs=None):
    return {
        "messages": messages or [],
        "user_id": "u1",
        "next": "",
        "agent_queue": agent_queue or [],
        "loaded_memories": [],
        "reflection_retry_count": 0,
        "agent_outputs": agent_outputs,
        "parallel_queue": parallel_queue or [],
    }


# ---------------------------------------------------------------------------
# Sequential fallback — parallel_queue empty, agent_queue has one entry
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_sequential_fallback():
    """When parallel_queue is empty and agent_queue has one entry, returns that agent."""
    from app.infrastructure.graph.graph import drain_queue_node

    state = _make_state(agent_queue=["audit"], parallel_queue=[])
    result = await drain_queue_node(state)

    assert result["next"] == "audit"
    assert result["agent_queue"] == []


# ---------------------------------------------------------------------------
# Both queues empty — should return __end__
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_empty_returns_end():
    """When both agent_queue and parallel_queue are empty, next is __end__."""
    from app.infrastructure.graph.graph import drain_queue_node

    state = _make_state(agent_queue=[], parallel_queue=[])
    result = await drain_queue_node(state)

    assert result["next"] == "__end__"
    assert result["agent_queue"] == []


# ---------------------------------------------------------------------------
# Sequential dispatch with multiple entries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_sequential_multiple():
    """With agent_queue=['audit','analysis'] pops the first and leaves the second."""
    from app.infrastructure.graph.graph import drain_queue_node

    state = _make_state(agent_queue=["audit", "analysis"], parallel_queue=[])
    result = await drain_queue_node(state)

    assert result["next"] == "audit"
    assert result["agent_queue"] == ["analysis"]


# ---------------------------------------------------------------------------
# Parallel batch consumed; seq_queue empty afterwards → __end__
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_parallel_batch_resolves_to_end():
    """A single parallel batch with no seq_queue behind it ends with next=__end__."""
    from app.infrastructure.graph.nodes import planning as planning_module

    fake_result = {"messages": []}

    with (
        patch.object(planning_module, "_call_subgraph", new=AsyncMock(return_value=fake_result)),
        patch.object(planning_module, "_call_deep_subgraph", new=AsyncMock(return_value=fake_result)),
    ):
        from app.infrastructure.graph.graph import drain_queue_node

        state = _make_state(agent_queue=[], parallel_queue=[["audit", "pentest"]])
        result = await drain_queue_node(state)

    assert result["next"] == "__end__"
    assert result["parallel_queue"] == []
    assert result["agent_queue"] == []


# ---------------------------------------------------------------------------
# Parallel batch followed by a sequential entry
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_parallel_then_sequential():
    """After draining a parallel batch, returns the first seq_queue entry as next."""
    from app.infrastructure.graph.nodes import planning as planning_module

    fake_result = {"messages": []}

    with (
        patch.object(planning_module, "_call_subgraph", new=AsyncMock(return_value=fake_result)),
        patch.object(planning_module, "_call_deep_subgraph", new=AsyncMock(return_value=fake_result)),
    ):
        from app.infrastructure.graph.graph import drain_queue_node

        state = _make_state(
            agent_queue=["triage"],
            parallel_queue=[["audit", "pentest"]],
        )
        result = await drain_queue_node(state)

    assert result["next"] == "triage"
    assert result["agent_queue"] == []
    assert result["parallel_queue"] == []


# ---------------------------------------------------------------------------
# Unknown agent name in parallel batch is skipped gracefully
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_parallel_unknown_agent_skipped():
    """An unknown agent name in a parallel batch logs a warning and returns {}."""
    from app.infrastructure.graph.nodes import planning as planning_module

    with (
        patch.object(planning_module, "_call_subgraph", new=AsyncMock(return_value={"messages": []})),
        patch.object(planning_module, "_call_deep_subgraph", new=AsyncMock(return_value={"messages": []})),
    ):
        from app.infrastructure.graph.graph import drain_queue_node

        # "nonexistent_agent" is not in _SUBGRAPH_MAP — should be skipped silently
        state = _make_state(agent_queue=[], parallel_queue=[["nonexistent_agent", "audit"]])
        result = await drain_queue_node(state)

    # Should still complete without raising
    assert result["next"] == "__end__"
