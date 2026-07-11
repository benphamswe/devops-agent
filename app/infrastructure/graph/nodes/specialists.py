"""Specialist wrapper nodes + subgraph call helpers.

Each node delegates to the corresponding compiled subgraph from subgraphs.py.

_call_subgraph      — basic: passes only messages (audit, remediation, pentest)
_call_deep_subgraph — deep: passes todos + files, merges them back
                      (triage, analysis, data_analysis)
"""
from __future__ import annotations

import json
import logging

from langchain_core.messages import HumanMessage

from app.infrastructure.graph.state import AgentState

logger = logging.getLogger(__name__)

_SUBGRAPH_RECURSION_LIMIT      = 15
_DEEP_SUBGRAPH_RECURSION_LIMIT = 40


async def _call_subgraph(subgraph, state: AgentState, config) -> dict:
    name = getattr(subgraph, "name", subgraph.__class__.__name__)
    logger.info("subgraph start name=%s", name)
    cfg = dict(config or {})
    cfg["recursion_limit"] = _SUBGRAPH_RECURSION_LIMIT
    result = await subgraph.ainvoke({"messages": state["messages"]}, config=cfg)
    logger.info("subgraph done name=%s", name)
    return {"messages": result["messages"]}


async def _call_deep_subgraph(subgraph, state: AgentState, config) -> dict:
    name = getattr(subgraph, "name", subgraph.__class__.__name__)
    logger.info("subgraph start name=%s (deep)", name)
    cfg = dict(config or {})
    cfg["recursion_limit"] = _DEEP_SUBGRAPH_RECURSION_LIMIT
    result = await subgraph.ainvoke(
        {
            "messages": state["messages"],
            "todos": state.get("todos"),
            "files": state.get("files"),
        },
        config=cfg,
    )
    logger.info("subgraph done name=%s (deep)", name)
    update: dict = {"messages": result["messages"]}
    if result.get("todos") is not None:
        update["todos"] = result["todos"]
    if result.get("files") is not None:
        update["files"] = result["files"]
    return update


def _extract_triage_handoff(messages: list) -> dict | None:
    for msg in reversed(messages):
        if getattr(msg, "type", "") != "tool":
            continue
        content = getattr(msg, "content", "") or ""
        try:
            data = json.loads(content)
            if isinstance(data, dict) and "verdict" in data and "finding_id" in data:
                return data
        except (ValueError, TypeError):
            continue
    return None


# ---------------------------------------------------------------------------
# Specialist nodes
# ---------------------------------------------------------------------------

async def analysis_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import analysis_subgraph  # noqa: PLC0415
    logger.info("node=analysis")
    return await _call_deep_subgraph(analysis_subgraph, state, config)


async def triage_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import triage_subgraph  # noqa: PLC0415
    logger.info("node=triage")
    result = await _call_deep_subgraph(triage_subgraph, state, config)
    handoff = _extract_triage_handoff(result.get("messages", []))
    if handoff:
        logger.info("triage_node: handoff extracted finding_id=%s verdict=%s",
                    handoff.get("finding_id"), handoff.get("verdict"))
        existing = state.get("agent_outputs") or {}
        result["agent_outputs"] = {**existing, "triage": handoff}
    return result


async def remediation_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import remediation_subgraph  # noqa: PLC0415
    logger.info("node=remediation")
    handoff = (state.get("agent_outputs") or {}).get("triage")
    if handoff:
        verdict   = handoff.get("verdict", "unknown")
        confidence = handoff.get("confidence", "unknown")
        finding_id = handoff.get("finding_id")
        action    = handoff.get("recommended_action", "human_review")
        reasoning = handoff.get("reasoning", "")
        context_msg = HumanMessage(content=(
            f"[Kết quả triage từ bước trước]\n"
            f"Finding ID: {finding_id} | Verdict: {verdict} | "
            f"Confidence: {confidence} | Recommended action: {action}\n"
            f"Reasoning: {reasoning}"
        ))
        patched = dict(state)
        patched["messages"] = list(state.get("messages", [])) + [context_msg]
        return await _call_subgraph(remediation_subgraph, patched, config)
    return await _call_subgraph(remediation_subgraph, state, config)


async def audit_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import audit_subgraph  # noqa: PLC0415
    logger.info("node=audit")
    return await _call_subgraph(audit_subgraph, state, config)


async def pentest_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import pentest_subgraph  # noqa: PLC0415
    logger.info("node=pentest")
    return await _call_subgraph(pentest_subgraph, state, config)


async def data_analysis_node(state: AgentState, config) -> dict:
    from app.infrastructure.graph.subgraphs import data_analysis_subgraph  # noqa: PLC0415
    logger.info("node=data_analysis")
    return await _call_deep_subgraph(data_analysis_subgraph, state, config)
