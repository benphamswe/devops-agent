"""Unit tests for cross-thread planning state persistence and restoration.

Covers:
  - memory_save_node persists todos with key starting "planning:todos:"
  - memory_load_node restores todos from a previous thread when state has none
  - memory_load_node does NOT overwrite existing todos in state

No real DB or LLM calls: repositories are replaced with fakes/mocks.
asyncio_mode = auto (set in pytest.ini).

Patch strategy: SqlAlchemyMemoryRepository is imported at the top level of
nodes/memory.py, so we patch it in that module's namespace
(app.infrastructure.graph.nodes.memory.SqlAlchemyMemoryRepository).
"""
from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

# Patch target: the name as bound in nodes/memory.py's namespace (top-level import).
_REPO_CLS = "app.infrastructure.graph.nodes.memory.SqlAlchemyMemoryRepository"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(**kwargs):
    base = {
        "messages": [
            HumanMessage(content="scan all findings"),
            AIMessage(content="done"),
        ],
        "user_id": "user_42",
        "next": "analysis",
        "agent_queue": [],
        "loaded_memories": [],
        "reflection_retry_count": 0,
    }
    base.update(kwargs)
    return base


def _make_config(user_id: str = "user_42", thread_id: str = "thread_99"):
    """Minimal RunnableConfig-like dict for memory_save_node."""
    return {
        "configurable": {
            "user_id": user_id,
            "thread_id": thread_id,
        }
    }


def _repo_patch(mock_repo: MagicMock):
    """Return a context manager that patches SqlAlchemyMemoryRepository()
    to return mock_repo regardless of how it is imported."""
    mock_cls = MagicMock(return_value=mock_repo)
    return patch(_REPO_CLS, mock_cls)


# ---------------------------------------------------------------------------
# test_memory_save_persists_todos
# ---------------------------------------------------------------------------

async def test_memory_save_persists_todos():
    """memory_save_node must call repo.save() with key starting 'planning:todos:'
    when the state contains a non-empty todos list."""
    from app.infrastructure.graph.graph import memory_save_node

    todos = [{"content": "step1", "status": "pending"}]
    state = _make_state(todos=todos)
    config = _make_config()

    mock_repo = MagicMock()
    mock_repo.save = AsyncMock()

    with _repo_patch(mock_repo):
        with patch(
            "app.infrastructure.graph.nodes.memory.get_run_context",
            return_value={"user_id": "user_42", "thread_id": "thread_99"},
        ):
            await memory_save_node(state, config)

    # At least one save call must target a planning:todos: key
    todo_calls = [
        call
        for call in mock_repo.save.call_args_list
        if (call.kwargs.get("key") or (call.args[0] if call.args else "")).startswith(
            "planning:todos:"
        )
    ]
    assert todo_calls, (
        "Expected repo.save() to be called with key starting 'planning:todos:', "
        f"but calls were: {mock_repo.save.call_args_list}"
    )

    # The saved value must round-trip correctly
    saved_value = todo_calls[0].kwargs.get("value") or todo_calls[0].args[1]
    assert json.loads(saved_value) == todos


# ---------------------------------------------------------------------------
# test_memory_save_skips_todos_when_empty
# ---------------------------------------------------------------------------

async def test_memory_save_skips_todos_when_empty():
    """memory_save_node must NOT call repo.save() with a planning:todos: key
    when todos is absent."""
    from app.infrastructure.graph.graph import memory_save_node

    state = _make_state()  # no todos key
    config = _make_config()

    mock_repo = MagicMock()
    mock_repo.save = AsyncMock()

    with _repo_patch(mock_repo):
        with patch(
            "app.infrastructure.graph.nodes.memory.get_run_context",
            return_value={"user_id": "user_42", "thread_id": "thread_99"},
        ):
            await memory_save_node(state, config)

    todo_calls = [
        call
        for call in mock_repo.save.call_args_list
        if (call.kwargs.get("key") or (call.args[0] if call.args else "")).startswith(
            "planning:todos:"
        )
    ]
    assert not todo_calls, "repo.save() must not persist planning todos when todos is absent"


# ---------------------------------------------------------------------------
# test_memory_load_restores_todos
# ---------------------------------------------------------------------------

async def test_memory_load_restores_todos():
    """memory_load_node must return {'todos': [...]} when:
      - current state has no todos / files
      - repo.get_by_key() returns a valid JSON todos row
    """
    from app.infrastructure.graph.graph import memory_load_node

    todos_data = [
        {"content": "check CVE-2021-44228", "status": "pending"},
        {"content": "triage finding #5", "status": "pending"},
    ]
    todos_row = {
        "key": "planning:todos:user_42",
        "value": json.dumps(todos_data),
        "user_id": "user_42",
        "created_at": datetime(2025, 1, 1),
    }

    state = _make_state()  # no todos, no files

    mock_repo = MagicMock()
    mock_repo.search = AsyncMock(return_value=[])
    mock_repo.get_by_key = AsyncMock(return_value=todos_row)

    with _repo_patch(mock_repo):
        result = await memory_load_node(state)

    assert "todos" in result, "Expected 'todos' key in returned state update"
    assert result["todos"] == todos_data


# ---------------------------------------------------------------------------
# test_memory_load_skips_restore_when_todos_exist
# ---------------------------------------------------------------------------

async def test_memory_load_skips_restore_when_todos_exist():
    """memory_load_node must NOT call get_by_key() when the state already contains
    a non-empty todos list (existing planning state must not be overwritten)."""
    from app.infrastructure.graph.graph import memory_load_node

    existing_todos = [{"content": "already planned", "status": "in_progress"}]
    state = _make_state(todos=existing_todos)

    mock_repo = MagicMock()
    mock_repo.search = AsyncMock(return_value=[])
    mock_repo.get_by_key = AsyncMock()

    with _repo_patch(mock_repo):
        await memory_load_node(state)

    mock_repo.get_by_key.assert_not_awaited()


# ---------------------------------------------------------------------------
# test_memory_load_skips_restore_when_files_exist
# ---------------------------------------------------------------------------

async def test_memory_load_skips_restore_when_files_exist():
    """memory_load_node must NOT call get_by_key() when state already has files,
    because an active deep-agent session is in progress."""
    from app.infrastructure.graph.graph import memory_load_node

    state = _make_state(files={"report.md": "# security report"})

    mock_repo = MagicMock()
    mock_repo.search = AsyncMock(return_value=[])
    mock_repo.get_by_key = AsyncMock()

    with _repo_patch(mock_repo):
        await memory_load_node(state)

    mock_repo.get_by_key.assert_not_awaited()


# ---------------------------------------------------------------------------
# test_memory_load_handles_missing_cross_thread_row_gracefully
# ---------------------------------------------------------------------------

async def test_memory_load_handles_missing_cross_thread_row_gracefully():
    """memory_load_node must succeed and return {'loaded_memories': []} when
    get_by_key() returns None (no prior thread saved any todos)."""
    from app.infrastructure.graph.graph import memory_load_node

    state = _make_state()

    mock_repo = MagicMock()
    mock_repo.search = AsyncMock(return_value=[])
    mock_repo.get_by_key = AsyncMock(return_value=None)

    with _repo_patch(mock_repo):
        result = await memory_load_node(state)

    assert result == {"loaded_memories": []}, (
        f"Expected empty loaded_memories, got: {result}"
    )
    assert "todos" not in result
