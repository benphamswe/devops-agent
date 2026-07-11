"""
Sub-agent delegation — create_task_tool factory.

Builds a `task` tool that delegates focused sub-tasks to named specialist
sub-agents with clean isolated context. Each sub-agent is a compiled
create_react_agent that receives only its task description (not the parent
conversation history) plus any files accumulated so far.

This is graph wiring (calls create_react_agent) and lives in infrastructure/graph/
rather than infrastructure/tools/ for that reason.

Reference: https://github.com/langchain-ai/deep-agents-from-scratch
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from langgraph.prebuilt import InjectedState, create_react_agent
from langgraph.types import Command

from app.infrastructure.graph.state import AgentState
from app.infrastructure.tools.agent.context_tools import DEEP_AGENT_TOOLS

logger = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parents[1] / "prompts"


def create_task_tool(
    sub_agent_specs: list[dict],
    shared_tools: list[BaseTool],
    model,
) -> BaseTool:
    """Return a `task` tool that delegates to named specialist sub-agents.

    Each dict in sub_agent_specs:
      name:        str            — identifier used in tool calls
      description: str            — shown to the parent LLM to choose the right agent
      prompt:      str            — system prompt for this sub-agent
      tools:       list[str]|None — names from shared_tools to give this sub-agent;
                                    omit to give it all shared_tools

    The sub-agent receives a clean isolated context (only the task description) plus
    any files accumulated so far. Its response and any new files are merged back into
    the parent state.
    """
    tools_by_name: dict[str, BaseTool] = {t.name: t for t in shared_tools}
    compiled: dict[str, object] = {}

    for spec in sub_agent_specs:
        agent_tools = (
            [tools_by_name[n] for n in spec["tools"] if n in tools_by_name]
            if "tools" in spec
            else list(shared_tools)
        )
        compiled[spec["name"]] = create_react_agent(
            model=model,
            tools=agent_tools + DEEP_AGENT_TOOLS,
            prompt=spec["prompt"],
            state_schema=AgentState,
        )
        logger.info(
            "create_task_tool: compiled sub-agent '%s' with %d tools",
            spec["name"],
            len(agent_tools) + len(DEEP_AGENT_TOOLS),
        )

    descriptions_text = "\n".join(
        f"  - {s['name']}: {s['description']}" for s in sub_agent_specs
    )
    task_description = (
        (_PROMPTS_DIR / "tools" / "task.md")
        .read_text(encoding="utf-8")
        .strip()
        .format(agent_descriptions=descriptions_text)
    )

    @tool(description=task_description)
    async def task(
        description: str,
        subagent_type: str,
        state: Annotated[AgentState, InjectedState],
        tool_call_id: Annotated[str, InjectedToolCallId],
    ) -> Command:
        if subagent_type not in compiled:
            return Command(
                update={
                    "messages": [
                        ToolMessage(
                            f"Unknown sub-agent '{subagent_type}'. Valid: {list(compiled.keys())}",
                            tool_call_id=tool_call_id,
                        )
                    ]
                }
            )

        sub_agent = compiled[subagent_type]
        logger.info("task: delegating to sub-agent '%s'", subagent_type)
        try:
            result = await sub_agent.ainvoke(
                {
                    "messages": [{"role": "user", "content": description}],
                    "files": state.get("files") or {},
                },
                config={"recursion_limit": 20},
            )
        except Exception as exc:
            logger.exception("task: sub-agent '%s' failed", subagent_type)
            return Command(
                update={
                    "messages": [
                        ToolMessage(
                            f"Sub-agent error: {exc}",
                            tool_call_id=tool_call_id,
                        )
                    ]
                }
            )

        last_ai = next(
            (
                m for m in reversed(result.get("messages", []))
                if getattr(m, "type", "") == "ai"
            ),
            None,
        )
        response = (getattr(last_ai, "content", None) or "(no response)") if last_ai else "(no response)"

        return Command(
            update={
                "files": result.get("files") or {},
                "messages": [ToolMessage(response, tool_call_id=tool_call_id)],
            }
        )

    return task
