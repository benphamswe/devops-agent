"""Memory nodes — cross-session recall and persistence.

memory_load_node: runs before router; two-tier lookup:
  1. PostgresStore (long-term, tool-written)
  2. SqlAlchemyMemoryRepository (legacy keyword-based)

memory_save_node: runs after drain_queue; regex-extracts verdicts/approvals
and persists todos/files for cross-thread recall.
"""
from __future__ import annotations

import json
import logging
import re

from langchain_core.runnables import RunnableConfig

from app.infrastructure.graph.state import AgentState
from app.infrastructure.repositories.memory_repository import SqlAlchemyMemoryRepository
from app.shared.run_context import get_run_context

logger = logging.getLogger(__name__)

# Injected by graph.py after init_checkpointer() runs.
# Modules import this reference; graph.py sets it at startup.
long_term_store = None


async def memory_load_node(state: AgentState) -> dict:
    """Fetch cross-session memories relevant to the current message."""
    try:
        last_msg = state["messages"][-1].content if state["messages"] else ""
        user_id = state.get("user_id", "system")
        memories: list[str] = []

        if long_term_store is not None:
            try:
                namespace = ("memories", user_id)
                results = await long_term_store.asearch(namespace, query=last_msg, limit=5)
                for r in results:
                    content = r.value.get("content", "")
                    if content:
                        memories.append(f"[long-term] {r.key}: {content}")
            except Exception:
                logger.debug("memory_load_node: store search failed (non-fatal)", exc_info=True)

        try:
            repo = SqlAlchemyMemoryRepository()
            keywords = re.findall(
                r"(semgrep\.\S+|CVE-\d{4}-\d+|CWE-\d+|finding\s*#?\d+)",
                last_msg,
                re.IGNORECASE,
            )
            for kw in keywords[:3]:
                results = await repo.search(kw, limit=2)
                memories.extend(r["value"] for r in results)

            if not state.get("todos") and not state.get("files"):
                try:
                    todos_row = await repo.get_by_key(f"planning:todos:{user_id}", user_id)
                    if todos_row:
                        restored = json.loads(todos_row["value"])
                        if restored:
                            logger.info("memory_load_node: restored %d todos", len(restored))
                            return {"loaded_memories": memories, "todos": restored}
                except Exception:
                    logger.debug("memory_load_node: todo restore failed", exc_info=True)
        except Exception:
            logger.debug("memory_load_node: legacy search failed", exc_info=True)

        if memories:
            logger.debug("memory_load_node: loaded %d memories", len(memories))
            return {"loaded_memories": memories}
    except Exception:
        logger.debug("memory_load_node failed (non-fatal)", exc_info=True)
    return {"loaded_memories": []}


async def memory_save_node(state: AgentState, config: RunnableConfig) -> dict:
    """Persist triage verdicts, approval events, and planning state."""
    try:
        ai_msgs = [m for m in state["messages"] if hasattr(m, "type") and m.type == "ai"]
        if not ai_msgs:
            return {}
        last_reply = ai_msgs[-1].content or ""
        repo = SqlAlchemyMemoryRepository()
        ctx = get_run_context(config)
        user_id = ctx.get("user_id") or state.get("user_id", "system")
        thread_id = ctx.get("thread_id") or "unknown"

        verdict_match = re.search(
            r"finding\s*#?(\d+).*?(true_positive|false_positive|uncertain)",
            last_reply, re.IGNORECASE,
        )
        if verdict_match:
            fid, verdict = verdict_match.group(1), verdict_match.group(2)
            await repo.save(
                key=f"finding:{fid}:verdict",
                value=f"Finding #{fid} triage verdict: {verdict}. Context: {last_reply[:200]}",
                user_id=user_id,
                thread_id=thread_id,
            )

        if "approved" in last_reply.lower() or "da approve" in last_reply.lower():
            approved_match = re.search(r"finding\s*#?(\d+)", last_reply)
            if approved_match:
                fid = approved_match.group(1)
                await repo.save(
                    key=f"finding:{fid}:approved",
                    value=f"Finding #{fid} was approved. Summary: {last_reply[:200]}",
                    user_id=user_id,
                    thread_id=thread_id,
                )

        todos = state.get("todos")
        files = state.get("files")
        if todos:
            await repo.save(
                key=f"planning:todos:{user_id}",
                value=json.dumps(todos, ensure_ascii=False),
                user_id=user_id,
                thread_id="__cross_thread__",
            )
        if files:
            file_keys = list((files or {}).keys())
            if file_keys:
                await repo.save(
                    key=f"planning:files_index:{user_id}",
                    value=", ".join(file_keys[:20]),
                    user_id=user_id,
                    thread_id="__cross_thread__",
                )
    except Exception:
        logger.debug("memory_save_node failed (non-fatal)", exc_info=True)
    return {}
