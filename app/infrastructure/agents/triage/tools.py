from app.infrastructure.graph.tools import (
    tool_correlate_findings,
    tool_deep_research_cve,
    tool_find_similar_findings,
    tool_get_code_context,
    tool_get_finding,
    tool_triage_finding,
)

TOOLS = [
    tool_get_finding,
    tool_get_code_context,
    tool_find_similar_findings,
    tool_triage_finding,
    tool_correlate_findings,
    tool_deep_research_cve,
]
