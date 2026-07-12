"""Tests for generic inter-agent structured handoff via agent_outputs."""
import pytest
from langchain_core.messages import HumanMessage

from app.infrastructure.graph.state import agent_outputs_reducer
from app.infrastructure.graph.graph import drain_queue_node


# ---------------------------------------------------------------------------
# agent_outputs_reducer unit tests
# ---------------------------------------------------------------------------

def test_agent_outputs_reducer_merges_dicts():
    result = agent_outputs_reducer({"a": 1}, {"b": 2})
    assert result == {"a": 1, "b": 2}


def test_agent_outputs_reducer_right_wins():
    result = agent_outputs_reducer({"a": 1}, {"a": 99})
    assert result["a"] == 99


def test_agent_outputs_reducer_left_none():
    result = agent_outputs_reducer(None, {"x": 42})
    assert result == {"x": 42}


def test_agent_outputs_reducer_right_none():
    result = agent_outputs_reducer({"x": 42}, None)
    assert result == {"x": 42}


def test_agent_outputs_reducer_both_none():
    result = agent_outputs_reducer(None, None)
    assert result == {}


# ---------------------------------------------------------------------------
# drain_queue_node tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_drain_queue_injects_context_from_outputs():
    state = {
        "messages": [],
        "agent_queue": ["remediation"],
        "agent_outputs": {"triage": {"verdict": "true_positive", "finding_id": "5"}},
    }
    result = await drain_queue_node(state)
    assert result["next"] == "remediation"
    assert result["agent_queue"] == []
    messages = result.get("messages", [])
    assert messages, "Expected a context injection message"
    assert any("triage" in m.content for m in messages if isinstance(m, HumanMessage))


@pytest.mark.asyncio
async def test_drain_queue_empty_queue_returns_end():
    state = {
        "messages": [],
        "agent_queue": [],
    }
    result = await drain_queue_node(state)
    assert result["next"] == "__end__"
    assert result["agent_queue"] == []


@pytest.mark.asyncio
async def test_drain_queue_no_outputs_no_injection():
    state = {
        "messages": [],
        "agent_queue": ["audit"],
    }
    result = await drain_queue_node(state)
    assert result["next"] == "audit"
    assert "messages" not in result


@pytest.mark.asyncio
async def test_drain_queue_pops_first_agent_from_queue():
    state = {
        "messages": [],
        "agent_queue": ["triage", "remediation", "audit"],
    }
    result = await drain_queue_node(state)
    assert result["next"] == "triage"
    assert result["agent_queue"] == ["remediation", "audit"]
