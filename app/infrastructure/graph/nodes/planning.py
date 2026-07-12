"""planning_node + drain_queue_node."""
from __future__ import annotations

import asyncio
import json
import logging
import re

from langchain_core.messages import HumanMessage

from app.infrastructure.graph.nodes.specialists import _call_deep_subgraph, _call_subgraph
from app.infrastructure.graph.state import AgentState
from app.infrastructure.llm.factory import get_llm

logger = logging.getLogger(__name__)


async def planning_node(state: AgentState) -> dict:
    """Decompose complex requests into a TODO list before the specialist runs."""
    last_msg = state["messages"][-1].content if state["messages"] else ""
    plan_prompt = (
        "You are a planning assistant for a security operations agent. "
        "Read the user request below and produce a concise, ordered TODO list "
        "(3-7 items) that a specialist agent should follow to complete it. "
        "Return ONLY a JSON array of objects with keys 'content' (string) "
        "and 'status' ('pending'). No other text.\n\nRequest: " + last_msg
    )
    try:
        llm = get_llm()
        resp = await llm.ainvoke([HumanMessage(content=plan_prompt)])
        raw = getattr(resp, "content", "") or ""
        raw = re.sub(r"^```(?:json)?\s*", "", raw.strip())
        raw = re.sub(r"\s*```$", "", raw).strip()
        todos = json.loads(raw)
        if isinstance(todos, list) and todos:
            logger.info("planning_node: produced %d todos", len(todos))
            return {"todos": todos}
    except Exception:
        logger.debug("planning_node: failed to parse plan (non-fatal)", exc_info=True)
    return {}


async def drain_queue_node(state: AgentState) -> dict:
    """Pop next agent from agent_queue, or run a parallel batch from parallel_queue."""
    # Deferred to avoid circular: subgraphs imports tools which imports graph-level code
    from app.infrastructure.graph.subgraphs import (  # noqa: PLC0415
        analysis_subgraph,
        audit_subgraph,
        data_analysis_subgraph,
        pentest_subgraph,
    )

    _SUBGRAPH_MAP = {
        "analysis": analysis_subgraph,
        "audit": audit_subgraph,
        "data_analysis": data_analysis_subgraph,
        "pentest": pentest_subgraph,
    }
    _DEEP_AGENTS = {"analysis", "data_analysis"}

    p_queue = state.get("parallel_queue") or []
    seq_queue = state.get("agent_queue", [])

    if p_queue:
        batch = p_queue[0]
        remaining_p = p_queue[1:]
        logger.info("drain_queue: running parallel batch=%r", batch)

        async def run_one(name: str) -> dict:
            sg = _SUBGRAPH_MAP.get(name)
            if sg is None:
                logger.warning("drain_queue parallel: unknown agent=%s, skipping", name)
                return {}
            if name in _DEEP_AGENTS:
                return await _call_deep_subgraph(sg, state, None)
            return await _call_subgraph(sg, state, None)

        results = await asyncio.gather(*[run_one(n) for n in batch], return_exceptions=True)

        all_messages = []
        for r in results:
            if isinstance(r, Exception):
                logger.warning("drain_queue parallel: agent failed: %s", r)
            elif isinstance(r, dict):
                all_messages.extend(r.get("messages", []))

        if seq_queue:
            return {"next": seq_queue[0], "agent_queue": seq_queue[1:],
                    "parallel_queue": remaining_p, "messages": all_messages}
        return {"next": "__end__", "parallel_queue": remaining_p,
                "agent_queue": [], "messages": all_messages}

    if not seq_queue:
        return {"next": "__end__", "agent_queue": []}

    next_agent = seq_queue[0]
    remaining = seq_queue[1:]
    outputs = state.get("agent_outputs") or {}
    update: dict = {"next": next_agent, "agent_queue": remaining}
    if outputs:
        lines = []
        for agent_name, data in outputs.items():
            summary = ", ".join(f"{k}: {v}" for k, v in list(data.items())[:4]) if isinstance(data, dict) else str(data)[:200]
            lines.append(f"[{agent_name}]: {summary}")
        update["messages"] = [HumanMessage(content="[Kết quả từ các bước trước]\n" + "\n".join(lines))]
    return update
