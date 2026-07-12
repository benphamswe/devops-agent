from app.infrastructure.graph.tools import (
    tool_correlate_findings,
    tool_deep_research_cve,
    tool_fetch_url,
    tool_find_similar_findings,
    tool_get_finding,
    tool_get_stats,
    tool_list_findings,
    tool_save_memory,
    tool_search_memory,
    tool_search_web,
)

TOOLS = [
    tool_list_findings,
    tool_get_finding,
    tool_get_stats,
    tool_find_similar_findings,
    tool_correlate_findings,
    tool_deep_research_cve,
    tool_search_web,
    tool_fetch_url,
    tool_search_memory,
    tool_save_memory,
]
