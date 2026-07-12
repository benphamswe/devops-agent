"""
Unit tests for deep agent tools.

Covers: write_todos, read_todos, ls_files, read_file, write_file
All tests use fake AgentState dicts — no DB, no LLM, no HTTP.

With langchain 1.x / ToolRuntime, tools no longer require the InjectedToolCallId
full-ToolCall dance. We construct a real ToolRuntime and call tool.invoke() normally.
"""
import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command

from app.infrastructure.tools.agent.context_tools import (
    ls_files,
    read_file,
    read_todos,
    write_file,
    write_todos,
)
from app.infrastructure.graph.state import AgentState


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


def _runtime(state: AgentState, tool_call_id: str = "tc-test-001") -> ToolRuntime:
    return ToolRuntime(
        state=state,
        context=None,
        config=RunnableConfig(),
        stream_writer=None,
        tool_call_id=tool_call_id,
        store=None,
    )


def _last_message(command: Command) -> ToolMessage:
    return command.update["messages"][-1]


# ---------------------------------------------------------------------------
# write_todos
# ---------------------------------------------------------------------------

def test_write_todos_golden_path():
    todos = [
        {"content": "Fetch finding", "status": "completed"},
        {"content": "Research CVE",  "status": "in_progress"},
    ]
    result = write_todos.func(todos=todos, runtime=_runtime(_state()))
    assert isinstance(result, Command)
    assert result.update["todos"] == todos
    assert "2 items" in _last_message(result).content


def test_write_todos_empty_list():
    result = write_todos.func(todos=[], runtime=_runtime(_state()))
    assert isinstance(result, Command)
    assert result.update["todos"] == []
    assert "0 items" in _last_message(result).content


# ---------------------------------------------------------------------------
# read_todos
# ---------------------------------------------------------------------------

def test_read_todos_with_existing_todos():
    state = _state(todos=[
        {"content": "Step A", "status": "completed"},
        {"content": "Step B", "status": "pending"},
    ])
    result = read_todos.func(runtime=_runtime(state))
    assert isinstance(result, Command)
    msg = _last_message(result)
    assert "Step A" in msg.content
    assert "completed" in msg.content
    assert "Step B" in msg.content


def test_read_todos_empty_state():
    result = read_todos.func(runtime=_runtime(_state()))
    assert isinstance(result, Command)
    assert "No TODO list" in _last_message(result).content


def test_read_todos_none_todos():
    result = read_todos.func(runtime=_runtime(_state(todos=None)))
    assert "No TODO list" in _last_message(result).content


# ---------------------------------------------------------------------------
# ls_files
# ---------------------------------------------------------------------------

def test_ls_files_empty():
    result = ls_files.func(runtime=_runtime(_state()))
    assert result == []


def test_ls_files_with_files():
    state = _state(files={"/research/cve.txt": "content", "/data/notes.md": "notes"})
    result = ls_files.func(runtime=_runtime(state))
    assert set(result) == {"/research/cve.txt", "/data/notes.md"}


# ---------------------------------------------------------------------------
# write_file
# ---------------------------------------------------------------------------

def test_write_file_golden_path():
    result = write_file.func(
        file_path="/research/cve.txt",
        content="CVE-2021-44228 is Log4Shell",
        runtime=_runtime(_state()),
    )
    assert isinstance(result, Command)
    assert result.update["files"]["/research/cve.txt"] == "CVE-2021-44228 is Log4Shell"
    assert "Saved" in _last_message(result).content


def test_write_file_merges_with_existing():
    state = _state(files={"/existing.txt": "old content"})
    result = write_file.func(file_path="/new.txt", content="new content", runtime=_runtime(state))
    assert "/existing.txt" in result.update["files"]
    assert "/new.txt" in result.update["files"]


def test_write_file_overwrites():
    state = _state(files={"/file.txt": "original"})
    result = write_file.func(file_path="/file.txt", content="updated", runtime=_runtime(state))
    assert result.update["files"]["/file.txt"] == "updated"


# ---------------------------------------------------------------------------
# read_file
# ---------------------------------------------------------------------------

def test_read_file_golden_path():
    state = _state(files={"/notes.txt": "line1\nline2\nline3"})
    result = read_file.func(file_path="/notes.txt", runtime=_runtime(state))
    assert "line1" in result
    assert "line2" in result
    assert "line3" in result


def test_read_file_not_found():
    state = _state(files={})
    result = read_file.func(file_path="/missing.txt", runtime=_runtime(state))
    assert "Error" in result
    assert "missing.txt" in result


def test_read_file_offset_and_limit():
    lines = [f"line{i}" for i in range(10)]
    state = _state(files={"/big.txt": "\n".join(lines)})
    result = read_file.func(file_path="/big.txt", runtime=_runtime(state), offset=2, limit=3)
    assert "line2" in result
    assert "line3" in result
    assert "line4" in result
    assert "line5" not in result


def test_read_file_offset_out_of_range():
    state = _state(files={"/file.txt": "only one line"})
    result = read_file.func(file_path="/file.txt", runtime=_runtime(state), offset=99)
    assert "Error" in result


def test_read_file_empty_content():
    state = _state(files={"/empty.txt": ""})
    result = read_file.func(file_path="/empty.txt", runtime=_runtime(state))
    assert "empty" in result


def test_read_file_no_files_in_state():
    state = _state()
    result = read_file.func(file_path="/any.txt", runtime=_runtime(state))
    assert "Error" in result
