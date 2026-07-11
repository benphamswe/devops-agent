"""Specialist ReAct subgraphs — one per agent role.

Each subgraph is a compiled create_react_agent with a focused system prompt
and a restricted tool set loaded from infrastructure/agents/<name>/tools.py.

Deep agents (triage, analysis, data_analysis) carry DEEP_AGENT_TOOLS and
state_schema=AgentState so InjectedState tools can read/write todos + files.

Action-focused agents (audit, remediation, pentest) are kept lean.
"""
from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from app.infrastructure.graph.skill_loader import (
    build_agent_prompt,
    load_skill_tools,
    load_system_prompt,
)
from app.infrastructure.graph.state import AgentState
from app.infrastructure.graph.sub_agents import create_task_tool
from app.infrastructure.graph.tools import (
    tool_deep_research_cve,
    tool_fetch_url,
    tool_search_web,
)
from app.infrastructure.llm.factory import get_llm
from app.infrastructure.tools.agent.context_tools import DEEP_AGENT_TOOLS

_llm = get_llm()

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

ANALYSIS_PROMPT      = build_agent_prompt("analysis")
TRIAGE_PROMPT        = build_agent_prompt("triage")
REMEDIATION_PROMPT   = build_agent_prompt("remediation")
AUDIT_PROMPT         = build_agent_prompt("audit")
PENTEST_PROMPT       = build_agent_prompt("pentest")
DATA_ANALYSIS_PROMPT = build_agent_prompt("data_analysis")

# ---------------------------------------------------------------------------
# Tool sets
# ---------------------------------------------------------------------------

ANALYSIS_TOOLS      = load_skill_tools("analysis")
TRIAGE_TOOLS        = load_skill_tools("triage")
REMEDIATION_TOOLS   = load_skill_tools("remediation")
AUDIT_TOOLS         = load_skill_tools("audit")
PENTEST_TOOLS       = load_skill_tools("pentest")
DATA_ANALYSIS_TOOLS = load_skill_tools("data_analysis")

# ---------------------------------------------------------------------------
# Triage task tool — CVE research sub-agent
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# Subgraphs
# ---------------------------------------------------------------------------

triage_subgraph = create_react_agent(
    model=_llm,
    tools=TRIAGE_TOOLS + DEEP_AGENT_TOOLS + [_triage_task_tool],
    prompt=TRIAGE_PROMPT,
    state_schema=AgentState,
)

analysis_subgraph = create_react_agent(
    model=_llm,
    tools=ANALYSIS_TOOLS + DEEP_AGENT_TOOLS,
    prompt=ANALYSIS_PROMPT,
    state_schema=AgentState,
)

data_analysis_subgraph = create_react_agent(
    model=_llm,
    tools=DATA_ANALYSIS_TOOLS + DEEP_AGENT_TOOLS,
    prompt=DATA_ANALYSIS_PROMPT,
    state_schema=AgentState,
)

remediation_subgraph = create_react_agent(
    model=_llm,
    tools=REMEDIATION_TOOLS,
    prompt=REMEDIATION_PROMPT,
)

audit_subgraph = create_react_agent(
    model=_llm,
    tools=AUDIT_TOOLS,
    prompt=AUDIT_PROMPT,
)

pentest_subgraph = create_react_agent(
    model=_llm,
    tools=PENTEST_TOOLS,
    prompt=PENTEST_PROMPT,
)
