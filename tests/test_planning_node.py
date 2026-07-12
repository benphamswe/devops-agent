"""Unit tests for planning_node and _needs_planning helper.

Covers:
- planning_node returns a todos list when the LLM returns valid JSON.
- planning_node returns {} when the LLM returns unparseable output (non-fatal).
- _needs_planning detects long messages (>200 chars).
- _needs_planning detects planning keyword patterns.
- _needs_planning returns False for short, simple messages.
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import HumanMessage


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(content: str) -> dict:
    return {
        "messages": [HumanMessage(content=content)],
        "user_id": "test-user",
        "next": "analysis",
        "agent_queue": [],
        "loaded_memories": [],
        "reflection_retry_count": 0,
    }


def _fake_llm(reply: str):
    """Return a mock LLM whose ainvoke() resolves to a message with the given content."""
    mock_resp = MagicMock()
    mock_resp.content = reply
    llm = MagicMock()
    llm.ainvoke = AsyncMock(return_value=mock_resp)
    return llm


# ---------------------------------------------------------------------------
# _needs_planning
# ---------------------------------------------------------------------------

def test_needs_planning_detects_long_message():
    from app.infrastructure.graph.graph import _needs_planning

    assert _needs_planning("x" * 201) is True


def test_needs_planning_detects_keyword():
    from app.infrastructure.graph.graph import _needs_planning

    assert _needs_planning("phân tích toàn bộ các finding hiện tại") is True


def test_needs_planning_detects_step_by_step():
    from app.infrastructure.graph.graph import _needs_planning

    assert _needs_planning("please do a step-by-step analysis") is True


def test_needs_planning_false_for_short():
    from app.infrastructure.graph.graph import _needs_planning

    assert _needs_planning("triage finding 5") is False


# ---------------------------------------------------------------------------
# planning_node
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_planning_node_returns_todos_for_long_message():
    from app.infrastructure.graph.graph import planning_node

    todos_payload = json.dumps([
        {"content": "Collect all pending findings", "status": "pending"},
        {"content": "Group by severity", "status": "pending"},
        {"content": "Summarize results", "status": "pending"},
    ])
    state = _make_state("a" * 250)

    with patch("app.infrastructure.graph.nodes.planning.get_llm", return_value=_fake_llm(todos_payload)):
        result = await planning_node(state)

    assert "todos" in result
    assert isinstance(result["todos"], list)
    assert len(result["todos"]) == 3
    assert result["todos"][0]["content"] == "Collect all pending findings"


@pytest.mark.asyncio
async def test_planning_node_handles_parse_failure():
    from app.infrastructure.graph.graph import planning_node

    state = _make_state("a" * 250)

    with patch("app.infrastructure.graph.nodes.planning.get_llm", return_value=_fake_llm("invalid json {")):
        result = await planning_node(state)

    assert result == {}


@pytest.mark.asyncio
async def test_planning_node_handles_empty_list():
    from app.infrastructure.graph.graph import planning_node

    state = _make_state("a" * 250)

    with patch("app.infrastructure.graph.nodes.planning.get_llm", return_value=_fake_llm("[]")):
        result = await planning_node(state)

    # Empty list is treated as a parse failure — returns {} so no todos are set
    assert result == {}


@pytest.mark.asyncio
async def test_planning_node_strips_markdown_fences():
    from app.infrastructure.graph.graph import planning_node

    todos_payload = (
        "```json\n"
        '[{"content": "Step one", "status": "pending"}]\n'
        "```"
    )
    state = _make_state("a" * 250)

    with patch("app.infrastructure.graph.nodes.planning.get_llm", return_value=_fake_llm(todos_payload)):
        result = await planning_node(state)

    assert "todos" in result
    assert result["todos"][0]["content"] == "Step one"
