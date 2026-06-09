"""
LangChain tool wrappers — expose tool implementations to LangGraph agents.

user_id injection: tools that write audit trail receive user_id via
RunnableConfig.configurable (set when invoking the graph).
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from .tools import (
    approve_finding,
    create_fix_pr,
    get_finding,
    get_stats,
    list_findings,
    revoke_finding,
)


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


# Tool sets per specialist agent
ANALYSIS_TOOLS = [tool_list_findings, tool_get_finding, tool_get_stats]
REMEDIATION_TOOLS = [tool_get_finding, tool_create_fix_pr]
AUDIT_TOOLS = [tool_get_finding, tool_approve_finding, tool_revoke_finding]
