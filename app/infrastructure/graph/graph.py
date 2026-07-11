"""
LangGraph multi-agent graph.

Architecture:
  START → trim_context → memory_load → router → specialist(s) → drain_queue → memory_save → END

Router uses a two-stage approach:
  - Stage 1 (fast path, zero API calls): affirmations and single-keyword messages are
    handled by regex (_classify_intent). Zero matches default to analysis.
  - Stage 2 (LLM supervisor): two or more keyword categories match → SupervisorRouter
    returns an ordered agent list. The primary agent runs first; the rest are stored in
    agent_queue. drain_queue_node dispatches them one by one after each specialist.

Each specialist is a compiled ReAct subgraph (create_react_agent) with:
  - focused system prompt
  - restricted tool set

Checkpointing via AsyncPostgresSaver — each Slack thread has its own conversation memory.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage, trim_messages
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import create_react_agent
from psycopg_pool import AsyncConnectionPool
from app.infrastructure.graph.supervisor import SupervisorRouter, CONFIDENCE_THRESHOLD
from app.infrastructure.repositories.memory_repository import SqlAlchemyMemoryRepository

from app.shared.config import settings
from app.shared.run_context import get_run_context
from app.infrastructure.llm.factory import get_llm
from app.infrastructure.graph.reflection import reflection_node, reflection_should_retry
from app.infrastructure.graph.skill_loader import (
    build_agent_prompt,
    load_skill_tools,
    load_system_prompt,
    validate_agent_manifest,
)
from app.infrastructure.graph.state import AgentState
from app.infrastructure.tools.agent.context_tools import DEEP_AGENT_TOOLS
from app.infrastructure.graph.sub_agents import create_task_tool
from app.infrastructure.graph.tools import (
    tool_deep_research_cve,
    tool_search_web,
    tool_fetch_url,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# System prompts and tool sets — loaded from skills/<name>/{prompt.md,tools.py}
# ---------------------------------------------------------------------------

_ANALYSIS_PROMPT       = build_agent_prompt("analysis")
_TRIAGE_PROMPT         = build_agent_prompt("triage")
_REMEDIATION_PROMPT    = build_agent_prompt("remediation")
_AUDIT_PROMPT          = build_agent_prompt("audit")
_PENTEST_PROMPT        = build_agent_prompt("pentest")
_DATA_ANALYSIS_PROMPT  = build_agent_prompt("data_analysis")

ANALYSIS_TOOLS      = load_skill_tools("analysis")
TRIAGE_TOOLS        = load_skill_tools("triage")
REMEDIATION_TOOLS   = load_skill_tools("remediation")
AUDIT_TOOLS         = load_skill_tools("audit")
PENTEST_TOOLS       = load_skill_tools("pentest")
DATA_ANALYSIS_TOOLS = load_skill_tools("data_analysis")

# ---------------------------------------------------------------------------
# Keyword router — zero API calls, deterministic, no quota cost
# ---------------------------------------------------------------------------

_REMEDIATION_KW = re.compile(
    # Any mention of a PR / pull request, or a "fix/patch the bug" intent, routes here.
    # Verb and "pr" are decoupled so "làm PR cho #37" / "tạo cho tôi 1 PR" also match.
    r"(\bpull\s*request\b|\bpr\b|fix\s*pr|create\s*pr|patch|bump|update.*package|"
    r"vá\s*lỗi|fix.*finding|sửa.*finding|fix.*lỗi|sửa.*lỗi|tạo.*fix)",
    re.IGNORECASE | re.UNICODE,
)
_AUDIT_KW = re.compile(
    r"(approve|revoke|phê duyệt|duyệt|thu hồi|chấp thuận)",
    re.IGNORECASE | re.UNICODE,
)
_TRIAGE_KW = re.compile(
    r"(triage|phân\s*loại|thẩm\s*định|dương\s*tính\s*giả|false\s*positive|"
    r"true\s*positive|có\s*phải\s*lỗi\s*thật|gom\s*nhóm|tìm.*lỗi.*trùng|"
    r"tương\s*quan|correlat)",
    re.IGNORECASE | re.UNICODE,
)
_PENTEST_KW = re.compile(
    r"(pentest|pen\s*test|kiểm\s*thử\s*xâm\s*nhập|scan.*url|scan.*web|"
    r"deep.?eye|vulnerability\s*scan|web\s*scan|security\s*scan|"
    r"chạy\s*scan|bắt\s*đầu\s*scan|scan\s*target|scan.*http)",
    re.IGNORECASE | re.UNICODE,
)
_DATA_ANALYSIS_KW = re.compile(
    r"(biểu\s*đồ|chart|plot|vẽ|visuali|phân\s*tích\s*dữ\s*liệu|data\s*anal|"
    r"trend|xu\s*hướng|thống\s*kê\s*chi\s*tiết|breakdown|heatmap|histogram|"
    r"top.*lỗi|lỗi.*nhiều\s*nhất|tỷ\s*lệ.*xử\s*lý|theo\s*thời\s*gian)",
    re.IGNORECASE | re.UNICODE,
)
# Complexity detector — long or explicitly multi-step requests route through planning_node
_PLANNING_KW = re.compile(
    r"(từng\s*bước|step.?by.?step|phân\s*tích\s*toàn\s*bộ|full\s*analysis|"
    r"comprehensive|tổng\s*hợp|tất\s*cả.*finding|all.*finding|overview\s*of)",
    re.IGNORECASE | re.UNICODE,
)


def _needs_planning(text: str) -> bool:
    return bool(_PLANNING_KW.search(text)) or len(text) > 200


# Short affirmations — route based on conversation history instead of keyword matching
_AFFIRMATION = re.compile(
    r"^(confirm|yes|ok|được|đồng\s*ý|xác\s*nhận|ừ|oke|sure|có|tiến\s*hành|làm\s*đi|đi\s*thôi|go|proceed|tiếp tục)\s*[!.]*$",
    re.IGNORECASE | re.UNICODE,
)


def _classify_intent(text: str, history: list | None = None) -> str:
    # Short affirmation — look back through history to find the active intent
    if _AFFIRMATION.match(text.strip()) and history:
        for msg in reversed(history[:-1]):
            content = getattr(msg, "content", "") or ""
            if _REMEDIATION_KW.search(content):
                return "remediation"
            if _AUDIT_KW.search(content):
                return "audit"
            if _TRIAGE_KW.search(content):
                return "triage"
            if _PENTEST_KW.search(content):
                return "pentest"
            if _DATA_ANALYSIS_KW.search(content):
                return "data_analysis"

    if _DATA_ANALYSIS_KW.search(text):
        return "data_analysis"
    if _PENTEST_KW.search(text):
        return "pentest"
    if _REMEDIATION_KW.search(text):
        return "remediation"
    if _AUDIT_KW.search(text):
        return "audit"
    if _TRIAGE_KW.search(text):
        return "triage"
    return "analysis"


def _intent_from_recent_history(history: list) -> str | None:
    """Return the agent context inferred from the last few messages.

    Used when the current message has no keyword — e.g. the user is typing a
    reason after the audit agent asked for one. Only looks at the last 4
    messages to avoid stale context from earlier in the conversation.
    Returns None when context is unclear.
    """
    recent = history[-5:-1] if len(history) > 1 else []
    for msg in reversed(recent):
        content = getattr(msg, "content", "") or ""
        if _AUDIT_KW.search(content):
            return "audit"
        if _REMEDIATION_KW.search(content):
            return "remediation"
        if _TRIAGE_KW.search(content):
            return "triage"
        if _PENTEST_KW.search(content):
            return "pentest"
        if _DATA_ANALYSIS_KW.search(content):
            return "data_analysis"
    return None

# ---------------------------------------------------------------------------
# Specialist subgraphs (ReAct agents)
#
# Deep-agent pattern applied to three research-heavy specialists:
#   triage, analysis, data_analysis
#
# Each gets:
#   - DEEP_AGENT_TOOLS: write_todos, read_todos, ls_files, read_file, write_file
#   - state_schema=AgentState so InjectedState tools can read/write todos + files
#
# triage also gets a `task` tool that delegates CVE research to a clean sub-agent.
#
# Action-focused specialists (audit, remediation, pentest) are kept lean —
# they perform one targeted action, not multi-step research workflows.
# ---------------------------------------------------------------------------

_llm = get_llm()

# CVE research sub-agent prompt — loaded from infrastructure/prompts/system/
_CVE_RESEARCH_PROMPT = load_system_prompt("cve_researcher")

_triage_task_tool = create_task_tool(
    sub_agent_specs=[
        {
            "name": "cve-researcher",
            "description": (
                "Nghiên cứu sâu một CVE/CWE/lỗ hổng bảo mật: CVSS, phiên bản bị ảnh hưởng, "
                "patch, PoC/exploit, khuyến nghị xử lý. Chỉ giao MỘT chủ đề mỗi lần."
            ),
            "prompt": _CVE_RESEARCH_PROMPT,
            "tools": ["tool_deep_research_cve", "tool_search_web", "tool_fetch_url"],
        }
    ],
    shared_tools=[tool_deep_research_cve, tool_search_web, tool_fetch_url],
    model=_llm,
)

# Triage — deep agent: TODO tracking + filesystem + CVE research sub-agent
triage_subgraph = create_react_agent(
    model=_llm,
    tools=TRIAGE_TOOLS + DEEP_AGENT_TOOLS + [_triage_task_tool],
    prompt=_TRIAGE_PROMPT,
    state_schema=AgentState,
)

# Analysis — deep agent: TODO tracking + filesystem for large result sets
analysis_subgraph = create_react_agent(
    model=_llm,
    tools=ANALYSIS_TOOLS + DEEP_AGENT_TOOLS,
    prompt=_ANALYSIS_PROMPT,
    state_schema=AgentState,
)

# Data analysis — deep agent: TODO tracking + filesystem for intermediate results
data_analysis_subgraph = create_react_agent(
    model=_llm,
    tools=DATA_ANALYSIS_TOOLS + DEEP_AGENT_TOOLS,
    prompt=_DATA_ANALYSIS_PROMPT,
    state_schema=AgentState,
)

# Action-focused specialists — no deep agent tools needed
remediation_subgraph = create_react_agent(
    model=_llm,
    tools=REMEDIATION_TOOLS,
    prompt=_REMEDIATION_PROMPT,
)

audit_subgraph = create_react_agent(
    model=_llm,
    tools=AUDIT_TOOLS,
    prompt=_AUDIT_PROMPT,
)

pentest_subgraph = create_react_agent(
    model=_llm,
    tools=PENTEST_TOOLS,
    prompt=_PENTEST_PROMPT,
)

# ---------------------------------------------------------------------------
# Context trimming — runs before router to bound conversation history
# ---------------------------------------------------------------------------

async def trim_context_node(state: AgentState) -> dict:
    """Drop oldest messages when history exceeds agent_max_messages.

    Keeps the most recent messages, always starting on a human turn and ending
    on a human or tool turn (LangChain trim_messages semantics). A SystemMessage
    note is prepended so the agent knows context was cut.
    """
    messages = state["messages"]
    max_msgs = settings.agent_max_messages
    if len(messages) <= max_msgs:
        return {}
    trimmed = trim_messages(
        messages,
        strategy="last",
        token_counter=lambda msgs: len(msgs),
        max_tokens=max_msgs,
        start_on="human",
        end_on=("human", "tool"),
        include_system=True,
    )
    if len(trimmed) < len(messages):
        dropped = len(messages) - len(trimmed)
        note = SystemMessage(
            content=f"[Lưu ý: {dropped} tin nhắn cũ đã bị cắt bớt để giữ trong giới hạn context.]"
        )
        trimmed = [note] + [
            m for m in trimmed
            if not isinstance(m, SystemMessage) or m.content.startswith("[Lưu ý")
        ]
    return {"messages": trimmed}


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

async def router_node(state: AgentState) -> dict:
    """Route intent using a two-stage approach.

    Stage 1 (fast path, no API call):
      - Short affirmations or exactly one keyword category matched → regex result used directly.
      - Zero keyword matches → default to analysis.

    Stage 2 (LLM supervisor):
      - Two or more keyword categories match → ambiguous multi-intent message.
      - SupervisorRouter returns an ordered list; primary agent is dispatched first,
        the rest are stored in agent_queue for drain_queue_node to run afterwards.
    """
    last_msg = state["messages"][-1].content if state["messages"] else ""
    history = state.get("messages", [])

    is_affirmation = bool(_AFFIRMATION.match(last_msg.strip()))
    matches = sum([
        bool(_REMEDIATION_KW.search(last_msg)),
        bool(_AUDIT_KW.search(last_msg)),
        bool(_TRIAGE_KW.search(last_msg)),
        bool(_PENTEST_KW.search(last_msg)),
        bool(_DATA_ANALYSIS_KW.search(last_msg)),
    ])

    if is_affirmation or matches == 1:
        # Unambiguous — use fast regex path
        intent = _classify_intent(last_msg, history)
        logger.info("Router (regex): intent=%r", intent)
        return {
            "next": intent,
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": _needs_planning(last_msg),
        }

    if matches == 0:
        # No keyword in current message — look at recent history for context.
        # Handles follow-up messages like providing a reason after audit agent asked.
        context = _intent_from_recent_history(history)
        if context:
            logger.info("Router (history fallback): intent=%r", context)
            return {
                "next": context,
                "agent_queue": [],
                "reflection_retry_count": 0,
                "needs_planning": _needs_planning(last_msg),
            }
        return {
            "next": "analysis",
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": _needs_planning(last_msg),
        }

    # Multi-keyword — delegate to LLM supervisor
    supervisor = SupervisorRouter(get_llm())
    route_result = await supervisor.route(last_msg, history)

    if route_result.confidence < CONFIDENCE_THRESHOLD:
        logger.info(
            "Router (LLM): low confidence=%.2f — asking user to clarify",
            route_result.confidence,
        )
        return {
            "next": "analysis",
            "agent_queue": [],
            "reflection_retry_count": 0,
            "needs_planning": False,
            "messages": [HumanMessage(content=(
                "Yêu cầu của bạn chưa đủ rõ để xác định hành động cụ thể. "
                "Bạn có thể nói rõ hơn? Ví dụ: "
                "'triage finding #5', 'tạo PR fix cho finding #3', "
                "'approve finding #7 vì đã xác nhận là lỗi thật'."
            ))],
        }

    primary = route_result.agents[0]
    remaining = route_result.agents[1:] if len(route_result.agents) > 1 else []
    logger.info("Router (LLM): primary=%r remaining=%r confidence=%.2f",
                primary, remaining, route_result.confidence)
    # Agents that have no dependency on triage/remediation output can run concurrently.
    PARALLEL_SAFE = {"analysis", "audit", "data_analysis", "pentest"}
    if remaining and all(a in PARALLEL_SAFE for a in remaining):
        return {
            "next": primary,
            "agent_queue": [],
            "parallel_queue": [remaining],
            "reflection_retry_count": 0,
            "needs_planning": _needs_planning(last_msg),
        }
    return {
        "next": primary,
        "agent_queue": remaining,
        "parallel_queue": [],
        "reflection_retry_count": 0,
        "needs_planning": _needs_planning(last_msg),
    }


# ---------------------------------------------------------------------------
# Planning node — decomposes complex requests into a TODO list
# ---------------------------------------------------------------------------

async def planning_node(state: AgentState) -> dict:
    """Decompose complex requests into a TODO list before the specialist runs.

    Called only for long or explicitly multi-step requests. Uses the LLM
    to produce a structured plan written into state.todos so the downstream
    specialist can start with a ready task list.
    """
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
        # Strip markdown fences if present (e.g. ```json ... ```)
        raw = re.sub(r"^```(?:json)?\s*", "", raw.strip())
        raw = re.sub(r"\s*```$", "", raw).strip()
        todos = json.loads(raw)
        if isinstance(todos, list) and todos:
            logger.info("planning_node: produced %d todos", len(todos))
            return {"todos": todos}
    except Exception:
        logger.debug("planning_node: failed to parse plan (non-fatal)", exc_info=True)
    return {}


# ---------------------------------------------------------------------------
# Drain queue — runs after each specialist; dispatches next queued agent or ends
# ---------------------------------------------------------------------------

async def drain_queue_node(state: AgentState) -> dict:
    """Pop the next agent from agent_queue, or run a parallel batch from parallel_queue.

    Parallel fan-out:
      If parallel_queue is non-empty, pops the first batch and runs all agents in it
      concurrently via asyncio.gather. Messages from all results are merged. After the
      batch completes, continues with seq_queue (sequential) or the next parallel batch.

    Sequential dispatch (backward-compatible):
      When parallel_queue is empty, pops the first entry from agent_queue and routes to it.
      When prior agents left structured outputs in agent_outputs, injects a summary
      as a synthetic HumanMessage so the next specialist has context automatically.
    """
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
            next_agent = seq_queue[0]
            return {
                "next": next_agent,
                "agent_queue": seq_queue[1:],
                "parallel_queue": remaining_p,
                "messages": all_messages,
            }
        elif remaining_p:
            return {
                "next": "__end__",
                "parallel_queue": remaining_p,
                "agent_queue": [],
                "messages": all_messages,
            }
        else:
            return {
                "next": "__end__",
                "parallel_queue": [],
                "agent_queue": [],
                "messages": all_messages,
            }

    # Original sequential dispatch
    if not seq_queue:
        return {"next": "__end__", "agent_queue": []}
    next_agent = seq_queue[0]
    remaining = seq_queue[1:]

    outputs = state.get("agent_outputs") or {}
    update: dict = {"next": next_agent, "agent_queue": remaining}
    if outputs:
        lines = []
        for agent_name, data in outputs.items():
            if isinstance(data, dict):
                summary = ", ".join(f"{k}: {v}" for k, v in list(data.items())[:4])
            else:
                summary = str(data)[:200]
            lines.append(f"[{agent_name}]: {summary}")
        update["messages"] = [HumanMessage(content=f"[Kết quả từ các bước trước]\n" + "\n".join(lines))]
    return update


# ---------------------------------------------------------------------------
# Episodic memory — cross-session recall and persistence
# ---------------------------------------------------------------------------

async def memory_load_node(state: AgentState) -> dict:
    """Fetch cross-session memories relevant to the current message.

    Extracts structured identifiers (semgrep rule IDs, CVE/CWE numbers, finding
    references) from the last user message and retrieves matching memory rows.
    Stored in loaded_memories so the downstream specialist prompts can see them.
    """
    try:
        repo = SqlAlchemyMemoryRepository()
        last_msg = state["messages"][-1].content if state["messages"] else ""
        keywords = re.findall(
            r"(semgrep\.\S+|CVE-\d{4}-\d+|CWE-\d+|finding\s*#?\d+)",
            last_msg,
            re.IGNORECASE,
        )
        memories: list[str] = []
        for kw in keywords[:3]:  # limit to 3 lookups to avoid DB fan-out
            results = await repo.search(kw, limit=2)
            memories.extend(r["value"] for r in results)

        user_id_for_load = state.get("user_id", "")
        # Restore cross-thread planning state if current thread has no todos/files
        if not state.get("todos") and not state.get("files"):
            try:
                todos_row = await repo.get_by_key(
                    f"planning:todos:{user_id_for_load}", user_id_for_load
                )
                if todos_row:
                    restored = json.loads(todos_row["value"])
                    if restored:
                        logger.info(
                            "memory_load_node: restored %d todos from previous thread",
                            len(restored),
                        )
                        return {"loaded_memories": memories, "todos": restored}
            except Exception:
                logger.debug("memory_load_node: todo restore failed (non-fatal)", exc_info=True)

        if memories:
            return {"loaded_memories": memories}
    except Exception:
        logger.debug("memory_load_node failed (non-fatal)", exc_info=True)
    return {"loaded_memories": []}


async def memory_save_node(state: AgentState, config: RunnableConfig) -> dict:
    """Extract decision facts from the last AI response and persist them.

    Saves triage verdicts (true_positive / false_positive / uncertain) and
    approval events keyed by finding ID so future turns can recall them.
    """
    try:
        ai_msgs = [
            m for m in state["messages"]
            if hasattr(m, "type") and m.type == "ai"
        ]
        if not ai_msgs:
            return {}
        last_reply = ai_msgs[-1].content or ""
        repo = SqlAlchemyMemoryRepository()
        ctx = get_run_context(config)
        user_id = ctx.get("user_id") or state.get("user_id", "system")
        thread_id = ctx.get("thread_id") or "unknown"

        # Persist triage verdicts
        verdict_match = re.search(
            r"finding\s*#?(\d+).*?(true_positive|false_positive|uncertain)",
            last_reply,
            re.IGNORECASE,
        )
        if verdict_match:
            fid, verdict = verdict_match.group(1), verdict_match.group(2)
            await repo.save(
                key=f"finding:{fid}:verdict",
                value=f"Finding #{fid} triage verdict: {verdict}. Context: {last_reply[:200]}",
                user_id=user_id,
                thread_id=thread_id,
            )

        # Persist approval events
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

        # Persist planning state (todos + files) for cross-thread recall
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


# ---------------------------------------------------------------------------
# Supervisor graph
# ---------------------------------------------------------------------------

# ReAct loop budget per specialist.
# Simple action agents (audit, remediation, pentest): one targeted action, few steps.
# Deep agents (triage, analysis): multi-step research + sub-agent + todo tracking.
_SUBGRAPH_RECURSION_LIMIT      = 15
_DEEP_SUBGRAPH_RECURSION_LIMIT = 40


# Wrapper nodes
#
# _call_subgraph      — basic: passes only messages (audit, remediation, pentest)
# _call_deep_subgraph — deep:  passes todos + files, merges them back
#                       (triage, analysis, data_analysis)

async def _call_subgraph(subgraph, state: AgentState, config) -> dict:
    name = getattr(subgraph, "name", subgraph.__class__.__name__)
    logger.info("subgraph start name=%s", name)
    cfg = dict(config or {})
    cfg["recursion_limit"] = _SUBGRAPH_RECURSION_LIMIT
    result = await subgraph.ainvoke({"messages": state["messages"]}, config=cfg)
    logger.info("subgraph done name=%s", name)
    return {"messages": result["messages"]}


async def _call_deep_subgraph(subgraph, state: AgentState, config) -> dict:
    """Like _call_subgraph but passes todos/files into the specialist and merges them back.

    Used for specialists that carry DEEP_AGENT_TOOLS (triage, analysis, data_analysis).
    The subgraph's state_schema=AgentState so InjectedState tools can read/write these fields.
    """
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
    # Only propagate fields actually populated by the subgraph
    if result.get("todos") is not None:
        update["todos"] = result["todos"]
    if result.get("files") is not None:
        update["files"] = result["files"]
    return update


async def analysis_node(state: AgentState, config) -> dict:
    logger.info("node=analysis")
    return await _call_deep_subgraph(analysis_subgraph, state, config)


async def remediation_node(state: AgentState, config) -> dict:
    logger.info("node=remediation")
    handoff = (state.get("agent_outputs") or {}).get("triage")
    if handoff:
        verdict = handoff.get("verdict", "unknown")
        confidence = handoff.get("confidence", "unknown")
        finding_id = handoff.get("finding_id")
        action = handoff.get("recommended_action", "human_review")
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
    logger.info("node=audit")
    return await _call_subgraph(audit_subgraph, state, config)


async def triage_node(state: AgentState, config) -> dict:
    logger.info("node=triage")
    result = await _call_deep_subgraph(triage_subgraph, state, config)
    # Extract structured handoff from the tool_triage_finding ToolMessage result
    # so remediation_node can read verdict/confidence without parsing the thread.
    handoff = _extract_triage_handoff(result.get("messages", []))
    if handoff:
        logger.info("triage_node: handoff extracted finding_id=%s verdict=%s",
                    handoff.get("finding_id"), handoff.get("verdict"))
        existing = state.get("agent_outputs") or {}
        result["agent_outputs"] = {**existing, "triage": handoff}
    return result


def _extract_triage_handoff(messages: list) -> dict | None:
    """Scan ToolMessages for the last tool_triage_finding result and return it as a dict."""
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


async def pentest_node(state: AgentState, config) -> dict:
    logger.info("node=pentest")
    return await _call_subgraph(pentest_subgraph, state, config)


async def data_analysis_node(state: AgentState, config) -> dict:
    logger.info("node=data_analysis")
    return await _call_deep_subgraph(data_analysis_subgraph, state, config)


_checkpointer = None


async def init_checkpointer() -> None:
    global _checkpointer
    conn_string = settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    pool = AsyncConnectionPool(conninfo=conn_string, max_size=10, open=False, kwargs={"autocommit": True})
    await pool.open()
    checkpointer = AsyncPostgresSaver(pool)
    await checkpointer.setup()
    _checkpointer = checkpointer


def _build(checkpointer) -> object:
    workflow = StateGraph(AgentState)

    workflow.add_node("trim_context", trim_context_node)
    workflow.add_node("memory_load", memory_load_node)
    workflow.add_node("router", router_node)
    workflow.add_node("planning", planning_node)
    workflow.add_node("analysis", analysis_node)
    workflow.add_node("remediation", remediation_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("pentest", pentest_node)
    workflow.add_node("data_analysis", data_analysis_node)
    workflow.add_node("reflection", reflection_node)
    workflow.add_node("drain_queue", drain_queue_node)
    workflow.add_node("memory_save", memory_save_node)

    workflow.add_edge(START, "trim_context")
    workflow.add_edge("trim_context", "memory_load")
    workflow.add_edge("memory_load", "router")
    workflow.add_conditional_edges(
        "router",
        lambda state: "planning" if state.get("needs_planning") else state.get("next", "analysis"),
        {
            "planning": "planning",
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
        },
    )
    workflow.add_conditional_edges(
        "planning",
        lambda state: state.get("next", "analysis"),
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
        },
    )

    # Each specialist flows into reflection for a structural quality check before
    # drain_queue continues to the next queued agent or END.
    workflow.add_edge("analysis", "reflection")
    workflow.add_edge("remediation", "reflection")
    workflow.add_edge("audit", "reflection")
    workflow.add_edge("triage", "reflection")
    workflow.add_edge("pentest", "reflection")
    workflow.add_edge("data_analysis", "reflection")

    workflow.add_conditional_edges(
        "reflection",
        reflection_should_retry,
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
            "continue": "drain_queue",
        },
    )

    # drain_queue dispatches to the next queued specialist, or to memory_save when done.
    workflow.add_conditional_edges(
        "drain_queue",
        lambda state: state.get("next", "__end__"),
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
            "__end__": "memory_save",
        },
    )

    workflow.add_edge("memory_save", END)

    return workflow.compile(checkpointer=checkpointer)


graph = None


async def init_graph() -> None:
    global graph
    logger.info("init_graph: initializing checkpointer and building graph")
    await init_checkpointer()
    manifest_warnings = validate_agent_manifest()
    for w in manifest_warnings:
        logger.warning("agent manifest: %s", w)
    if manifest_warnings:
        logger.warning(
            "agent manifest: %d issue(s) found — check subagents.yaml vs agents/ directory",
            len(manifest_warnings),
        )
    graph = _build(_checkpointer)
    logger.info("init_graph: graph ready")
