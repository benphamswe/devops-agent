"""
LangChain tool wrappers — expose tool implementations to LangGraph agents.

user_id injection: tools that write audit trail receive user_id via
RunnableConfig.configurable (set when invoking the graph).
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from ..core.config import settings
from ..repositories.finding_repository import SqlAlchemyFindingRepository
from ..repositories.finding_retriever import (
    LexicalFindingRetriever,
    PgVectorFindingRetriever,
)
from ..services.code_context import GitHubCodeContextGateway
from ..services.embedding_gateway import OpenAICompatEmbeddingGateway
from ..services.llm_gateway import LangChainLLMGateway
from ..services.web_research import LangChainWebResearchGateway
from ..usecases.correlation import CorrelateFindingsUseCase
from ..usecases.research import FetchUrlUseCase, SearchWebUseCase
from ..usecases.retrieval import FindSimilarFindingsUseCase
from ..usecases.triage import TriageFindingUseCase
from ..usecases.verification import VerifyFixUseCase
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

# Wire the agent-intelligence use cases over their adapters (one instance each).
# Use cases depend only on ports; these are the concrete adapters injected here.
_finding_repo = SqlAlchemyFindingRepository()
_code_ctx = GitHubCodeContextGateway()
_llm_gateway = LangChainLLMGateway()
_embeddings = OpenAICompatEmbeddingGateway()

# RAG backend: pgvector when configured and an embedding provider is available,
# otherwise the lexical retriever (which is also pgvector's runtime fallback).
_lexical_retriever = LexicalFindingRetriever(_finding_repo)
if settings.rag_backend.lower() == "pgvector" and _embeddings.available():
    _retriever = PgVectorFindingRetriever(_embeddings, fallback=_lexical_retriever)
else:
    _retriever = _lexical_retriever
_triage = TriageFindingUseCase(_finding_repo, _code_ctx, _llm_gateway, _retriever)
_verify_fix = VerifyFixUseCase(_finding_repo, _code_ctx)
_find_similar = FindSimilarFindingsUseCase(_finding_repo, _retriever)
_correlate = CorrelateFindingsUseCase(_finding_repo, _llm_gateway)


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
    from .hitl import request_confirmation
    request_confirmation("approve_finding", f"Approve finding #{finding_id}: {reason[:80]}")
    user_id = (config.get("configurable") or {}).get("user_id", "unknown")
    return await approve_finding(finding_id, reason, approved_by=user_id)


@tool
async def tool_revoke_finding(
    finding_id: int,
    reason: str,
    config: RunnableConfig,
) -> dict:
    """Revoke a previously approved finding after explicit user confirmation."""
    from .hitl import request_confirmation
    request_confirmation("revoke_finding", f"Revoke finding #{finding_id}: {reason[:80]}")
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


@tool
async def tool_get_code_context(finding_id: int) -> dict:
    """Fetch the source code around a finding's file_path:line_number from the repo.
    Use this to reason about whether the flagged code is actually reachable or
    exploitable. Returns {file_path, start_line, end_line, snippet, available}."""
    finding = await _finding_repo.get(finding_id)
    if finding is None:
        return {"available": False, "snippet": "", "file_path": ""}
    ctx = await _code_ctx.get_context(finding.file_path, finding.line_number)
    return ctx.model_dump()


@tool
async def tool_find_similar_findings(finding_id: int, k: int = 5) -> list[dict]:
    """Retrieve up to k previously RESOLVED findings similar to this one, with how
    each was handled (approved/revoked + reason, triage verdict, or fix outcome).
    Use this to stay consistent with past decisions before judging a new finding."""
    results = await _find_similar.execute(finding_id, k)
    return [r.model_dump() for r in results]


@tool
async def tool_triage_finding(finding_id: int) -> dict:
    """Autonomously triage a finding: read its code context, recall similar past
    findings, and judge whether it is a likely true positive or false positive.
    Returns an ADVISORY verdict + reasoning + recommended_action; it does NOT change
    the finding's status. A human still confirms any approve/revoke."""
    return (await _triage.execute(finding_id)).model_dump()


@tool
async def tool_verify_fix(finding_id: int) -> dict:
    """Verify that the fix PR opened for a finding actually addresses it (dependency
    bump reached the fixed version, or the flagged code region changed). Uses GitHub
    only, runs no scan. Returns {fix_status, detail, pr_url, method}."""
    return (await _verify_fix.execute(finding_id)).model_dump()


@tool
async def tool_correlate_findings(severity: str | None = None, limit: int = 200) -> list[dict]:
    """Group related findings that share a root cause (same CWE in the same module,
    same rule family) into single logical issues, to cut duplicate noise. Returns a
    list of groups, each with {group_id, root_cause, finding_ids, count, max_severity}."""
    groups = await _correlate.execute(severity=severity, limit=limit)
    return [g.model_dump() for g in groups]


# Tool sets per specialist agent
ANALYSIS_TOOLS = [
    tool_list_findings,
    tool_get_finding,
    tool_get_stats,
    tool_find_similar_findings,
    tool_correlate_findings,
    tool_search_web,
    tool_fetch_url,
]

REMEDIATION_TOOLS = [
    tool_get_finding,
    tool_search_web,
    tool_create_fix_pr,
    tool_verify_fix,
]

AUDIT_TOOLS = [
    tool_get_finding,
    tool_approve_finding,
    tool_revoke_finding,
]

# Triage specialist: read-only / non-destructive. It proposes a verdict; the Audit
# agent (human-confirmed) remains the only writer of status.
TRIAGE_TOOLS = [
    tool_get_finding,
    tool_get_code_context,
    tool_find_similar_findings,
    tool_triage_finding,
    tool_correlate_findings,
]
