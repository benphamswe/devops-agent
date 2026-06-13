"""
LangChain tool wrappers — expose tool implementations to LangGraph agents.

user_id injection: tools that write audit trail receive user_id via
RunnableConfig.configurable (set when invoking the graph).
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from ..services.web_research import LangChainWebResearchGateway
from ..usecases.research import FetchUrlUseCase, SearchWebUseCase
from .tools import (
    approve_finding,
    create_fix_pr,
    get_finding,
    get_stats,
    list_findings,
    revoke_finding,
)

# Wire web-research use cases over the LangChain built-in tool adapter (one instance).
_web_gateway = LangChainWebResearchGateway()
_search_web = SearchWebUseCase(_web_gateway)
_fetch_url = FetchUrlUseCase(_web_gateway)


@tool
async def tool_list_findings(
    severity: str | None = None,
    status: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """List security findings. Filter by severity (critical/high/medium/low/info)
    and/or status (pending_review/ai_analyzed/approved/revoked)."""
    return await list_findings(severity, status, limit)


@tool
async def tool_get_finding(finding_id: int) -> dict | None:
    """Get full detail of a single finding by its numeric ID."""
    return await get_finding(finding_id)


@tool
async def tool_get_stats() -> dict:
    """Return aggregate security stats: total, breakdown by severity and status."""
    return await get_stats()


@tool
async def tool_approve_finding(
    finding_id: int,
    reason: str,
    config: RunnableConfig,
) -> dict:
    """Approve a security finding after explicit user confirmation.
    reason must be at least 20 characters."""
    user_id = (config.get("configurable") or {}).get("user_id", "unknown")
    return await approve_finding(finding_id, reason, approved_by=user_id)


@tool
async def tool_revoke_finding(
    finding_id: int,
    reason: str,
    config: RunnableConfig,
) -> dict:
    """Revoke a previously approved finding after explicit user confirmation."""
    user_id = (config.get("configurable") or {}).get("user_id", "unknown")
    return await revoke_finding(finding_id, reason, revoked_by=user_id)


@tool
async def tool_create_fix_pr(finding_id: int, config: RunnableConfig) -> dict:
    """Create a GitHub Pull Request to automatically fix a security finding.
    For dependency CVEs: bumps package version in package.json.
    For code findings: generates a patch via AI.
    MUST ask for user confirmation before calling this tool."""
    user_id = (config.get("configurable") or {}).get("user_id", "unknown")
    return await create_fix_pr(finding_id, requested_by=user_id)


@tool
async def tool_search_web(query: str, max_results: int = 5) -> list[dict]:
    """Search the web for security knowledge not in the local DB: CVE details,
    vendor advisories, fixed/patched versions, exploit or PoC info, remediation
    guidance. Returns a list of {title, url, snippet}."""
    results = await _search_web.execute(query, max_results)
    return [r.model_dump() for r in results]


@tool
async def tool_fetch_url(url: str) -> str:
    """Fetch the text content of a security page by URL (e.g. NVD, GitHub Security
    Advisory, vendor bulletin) to read details. Only public http/https URLs are
    allowed; internal/private addresses are rejected."""
    try:
        return await _fetch_url.execute(url)
    except ValueError as e:
        return f"Không thể tải URL: {e}"


# Tool sets per specialist agent
ANALYSIS_TOOLS = [
    tool_list_findings,
    tool_get_finding,
    tool_get_stats,
    tool_search_web,
    tool_fetch_url,
]
REMEDIATION_TOOLS = [tool_get_finding, tool_search_web, tool_create_fix_pr]
AUDIT_TOOLS = [tool_get_finding, tool_approve_finding, tool_revoke_finding]
