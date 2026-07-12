"""
LangGraph multi-agent graph.

Architecture:
  START → trim_context → memory_load → router → specialist(s) → drain_queue → memory_save → END

Router uses a two-stage approach:
  - Stage 1 (fast path, zero API calls): affirmations and single-keyword messages are
    handled by regex. Zero matches default to analysis.
  - Stage 2 (LLM supervisor): two or more keyword categories match → SupervisorRouter
    returns an ordered agent list. The primary agent runs first; the rest are stored in
    agent_queue. drain_queue_node dispatches them one by one after each specialist.

Each specialist is a compiled ReAct subgraph (create_react_agent) with:
  - focused system prompt
  - restricted tool set

Checkpointing via AsyncPostgresSaver — each Slack thread has its own conversation memory.
Long-term memory via AsyncPostgresStore — written/read by tool_save_memory / tool_search_memory.
"""
from __future__ import annotations

import logging

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg_pool import AsyncConnectionPool

from app.infrastructure.graph import nodes
from app.infrastructure.graph.nodes.context import trim_context_node
from app.infrastructure.graph.nodes.memory import memory_load_node, memory_save_node
from app.infrastructure.graph.nodes.planning import drain_queue_node, planning_node
from app.infrastructure.graph.nodes.routing import (
    classify_intent as _classify_intent,
    needs_planning as _needs_planning,
    router_node,
)
from app.infrastructure.graph.nodes.specialists import (
    _call_deep_subgraph,
    _call_subgraph,
    analysis_node,
    audit_node,
    data_analysis_node,
    pentest_node,
    remediation_node,
    triage_node,
)
from app.infrastructure.graph.reflection import reflection_node, reflection_should_retry
from app.infrastructure.graph.skill_loader import validate_agent_manifest
from app.infrastructure.graph.state import AgentState
from app.shared.config import settings

logger = logging.getLogger(__name__)

_checkpointer = None
_store: AsyncPostgresStore | None = None
# Kept at module level so shutdown() can close them.
_checkpointer_pool: AsyncConnectionPool | None = None
_store_pool: AsyncConnectionPool | None = None


async def init_checkpointer() -> None:
    global _checkpointer, _store, _checkpointer_pool, _store_pool
    conn_string = settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    pool = AsyncConnectionPool(
        conninfo=conn_string,
        min_size=2,
        max_size=10,
        open=False,
        timeout=30,
        kwargs={"autocommit": True},
    )
    await pool.open()
    checkpointer = AsyncPostgresSaver(pool)
    await checkpointer.setup()
    _checkpointer = checkpointer
    _checkpointer_pool = pool

    store_pool = AsyncConnectionPool(
        conninfo=conn_string,
        min_size=1,
        max_size=5,
        open=False,
        timeout=30,
        kwargs={"autocommit": True},
    )
    await store_pool.open()
    store = AsyncPostgresStore(store_pool)
    await store.setup()
    _store = store
    _store_pool = store_pool

    # Share the store reference with memory nodes so they can query it.
    nodes.memory.long_term_store = store

    logger.info("init_checkpointer: checkpointer + PostgresStore ready")


async def close_checkpointer() -> None:
    """Close both connection pools. Call from the FastAPI shutdown handler."""
    global _checkpointer_pool, _store_pool
    if _checkpointer_pool is not None:
        await _checkpointer_pool.close()
        _checkpointer_pool = None
    if _store_pool is not None:
        await _store_pool.close()
        _store_pool = None
    logger.info("close_checkpointer: pools closed")


def _build(checkpointer) -> object:
    workflow = StateGraph(AgentState)

    workflow.add_node("trim_context",  trim_context_node)
    workflow.add_node("memory_load",   memory_load_node)
    workflow.add_node("router",        router_node)
    workflow.add_node("planning",      planning_node)
    workflow.add_node("analysis",      analysis_node)
    workflow.add_node("remediation",   remediation_node)
    workflow.add_node("audit",         audit_node)
    workflow.add_node("triage",        triage_node)
    workflow.add_node("pentest",       pentest_node)
    workflow.add_node("data_analysis", data_analysis_node)
    workflow.add_node("reflection",    reflection_node)
    workflow.add_node("drain_queue",   drain_queue_node)
    workflow.add_node("memory_save",   memory_save_node)

    workflow.add_edge(START, "trim_context")
    workflow.add_edge("trim_context", "memory_load")
    workflow.add_edge("memory_load", "router")

    _SPECIALISTS = {"planning", "analysis", "remediation", "audit", "triage", "pentest", "data_analysis"}

    workflow.add_conditional_edges(
        "router",
        lambda state: "planning" if state.get("needs_planning") else state.get("next", "analysis"),
        {s: s for s in _SPECIALISTS},
    )
    workflow.add_conditional_edges(
        "planning",
        lambda state: state.get("next", "analysis"),
        {s: s for s in _SPECIALISTS - {"planning"}},
    )

    for specialist in ("analysis", "remediation", "audit", "triage", "pentest", "data_analysis"):
        workflow.add_edge(specialist, "reflection")

    workflow.add_conditional_edges(
        "reflection",
        reflection_should_retry,
        {**{s: s for s in _SPECIALISTS - {"planning"}}, "continue": "drain_queue"},
    )

    workflow.add_conditional_edges(
        "drain_queue",
        lambda state: state.get("next", "__end__"),
        {**{s: s for s in _SPECIALISTS - {"planning"}}, "__end__": "memory_save"},
    )

    workflow.add_edge("memory_save", END)

    return workflow.compile(checkpointer=checkpointer, store=_store)


graph = None


async def init_graph() -> None:
    global graph
    logger.info("init_graph: initializing")
    await init_checkpointer()
    manifest_warnings = validate_agent_manifest()
    for w in manifest_warnings:
        logger.warning("agent manifest: %s", w)
    if manifest_warnings:
        logger.warning("agent manifest: %d issue(s) found", len(manifest_warnings))
    graph = _build(_checkpointer)
    logger.info("init_graph: ready")
