"""
Deep agent context tools — TODO list and virtual filesystem.

Two context-engineering patterns layered on top of create_react_agent specialists:

  TODO list  — tracks multi-step plan to resist context rot over long tool-call chains.
  Virtual FS — offloads large text (code, CVE research, finding dumps) out of messages.

Uses ToolRuntime (langchain 1.x) so state and tool_call_id are accessed via a single
`runtime` param instead of separate InjectedState / InjectedToolCallId annotations.

Reference: https://github.com/langchain-ai/deep-agents-from-scratch
"""
from __future__ import annotations

import logging

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command

from app.infrastructure.graph.state import Todo
from app.shared.run_context import get_run_context

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# TODO list tools
# ---------------------------------------------------------------------------

@tool
def write_todos(todos: list[Todo], runtime: ToolRuntime) -> Command:
    """Create or update your TODO list to track progress through multi-step workflows.

    Call at the START of a complex task to plan all steps, then UPDATE status after
    each step completes. Recalling your plan at the end of the context window prevents
    attention drift over long tool-call chains.

    Status values: "pending" | "in_progress" | "completed"

    Example:
      [
        {"content": "Fetch finding #42 details",            "status": "completed"},
        {"content": "Research CVE-2021-44228 patch status", "status": "in_progress"},
        {"content": "Write verdict and recommendation",     "status": "pending"},
      ]
    """
    ctx = get_run_context(runtime.config)
    logger.debug("write_todos: user=%s", ctx.get("user_id", "?"))
    return Command(
        update={
            "todos": todos,
            "messages": [
                ToolMessage(
                    f"TODO list updated ({len(todos)} items)",
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


@tool
def read_todos(runtime: ToolRuntime) -> Command:
    """Read your current TODO list to recall your plan and check what is still pending."""
    ctx = get_run_context(runtime.config)
    logger.debug("read_todos: user=%s", ctx.get("user_id", "?"))
    todos = (runtime.state or {}).get("todos") or []
    if not todos:
        text = "No TODO list yet."
    else:
        lines = [f"{i}. [{t['status']}] {t['content']}" for i, t in enumerate(todos, 1)]
        text = "Current TODOs:\n" + "\n".join(lines)
    return Command(
        update={"messages": [ToolMessage(text, tool_call_id=runtime.tool_call_id)]}
    )


# ---------------------------------------------------------------------------
# Virtual filesystem tools
# ---------------------------------------------------------------------------

_MAX_LINES = 200


@tool
def ls_files(runtime: ToolRuntime) -> list[str]:
    """List all files stored in the virtual filesystem.

    Files persist across tool calls within the current Slack thread. Use the filesystem
    to store large text (code snippets, CVE research, finding lists) instead of keeping
    raw content in the message history — this prevents context bloat.
    """
    ctx = get_run_context(runtime.config)
    logger.debug("ls_files: user=%s", ctx.get("user_id", "?"))
    return list(((runtime.state or {}).get("files") or {}).keys())


@tool
def read_file(file_path: str, runtime: ToolRuntime, offset: int = 0, limit: int = _MAX_LINES) -> str:
    """Read a file from the virtual filesystem with an optional line window.

    Args:
        file_path: Exact path returned by ls_files.
        offset:    First line to read (0-indexed). Default 0.
        limit:     Maximum number of lines to return. Default 200.
    """
    ctx = get_run_context(runtime.config)
    logger.debug("read_file: user=%s path=%s", ctx.get("user_id", "?"), file_path)
    files = ((runtime.state or {}).get("files") or {})
    if file_path not in files:
        return f"Error: '{file_path}' not found. Available files: {list(files.keys())}"
    content = files[file_path]
    if not content:
        return "(empty file)"
    lines = content.splitlines()
    end = min(offset + limit, len(lines))
    if offset >= len(lines):
        return f"Error: offset {offset} >= file length {len(lines)}"
    numbered = "\n".join(f"{i+1:4d}  {lines[i]}" for i in range(offset, end))
    return f"[{file_path}  lines {offset+1}–{end} of {len(lines)}]\n{numbered}"


@tool
def write_file(file_path: str, content: str, runtime: ToolRuntime) -> Command:
    """Write text to the virtual filesystem.

    Use this to save large content (code context, CVE research notes, finding exports)
    so it can be retrieved later via read_file without re-fetching from external sources.
    Files are scoped to the current Slack thread.

    Args:
        file_path: Storage path, e.g. /research/CVE-2021-44228.txt
        content:   Full text to write. Overwrites the file if it already exists.
    """
    ctx = get_run_context(runtime.config)
    logger.debug("write_file: user=%s path=%s", ctx.get("user_id", "?"), file_path)
    files = dict(((runtime.state or {}).get("files") or {}))
    files[file_path] = content
    return Command(
        update={
            "files": files,
            "messages": [
                ToolMessage(
                    f"Saved {len(content)} chars to {file_path}",
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


# ---------------------------------------------------------------------------
# Bundle — imported by graph.py and sub_agents.py
# ---------------------------------------------------------------------------

DEEP_AGENT_TOOLS: list[BaseTool] = [
    write_todos,
    read_todos,
    ls_files,
    read_file,
    write_file,
]
