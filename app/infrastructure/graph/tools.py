"""
LangChain tool wrappers — expose tool implementations to LangGraph agents.

user_id injection: tools that write audit trail receive user_id via
RunnableConfig.configurable (set when invoking the graph).
"""
from typing import Annotated

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt.tool_node import InjectedStore
from langgraph.store.base import BaseStore
from app.infrastructure.tools.analysis.e2b_sandbox import run_analysis_in_sandbox

from app.shared.config import settings
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
from app.infrastructure.repositories.finding_retriever import (
    HybridFindingRetriever,
    LexicalFindingRetriever,
    PgVectorFindingRetriever,
)
from app.infrastructure.integrations.code_context import GitHubCodeContextGateway
from app.infrastructure.embeddings.embedding_gateway import OpenAICompatEmbeddingGateway
from app.infrastructure.llm.gateway import LangChainLLMGateway
from app.infrastructure.tools.research.web_research import LangChainWebResearchGateway
from app.infrastructure.tools.research.deep_research import DeepResearchAdapter
from app.infrastructure.repositories.cve_vector_gateway import PgVectorCveGateway
from app.application.use_cases.correlation import CorrelateFindingsUseCase
from app.application.use_cases.pentest import (
    ComparePentestScansUseCase,
    GetPentestReportUseCase,
    GetPentestStatusUseCase,
    ListPentestScansUseCase,
    StartPentestScanUseCase,
    _running_tasks,
)
from app.application.use_cases.research import DeepCVEResearchUseCase, FetchUrlUseCase, SearchWebUseCase
from app.application.use_cases.retrieval import FindSimilarFindingsUseCase
from app.application.use_cases.triage import TriageFindingUseCase
from app.application.use_cases.verification import VerifyFixUseCase
from app.infrastructure.graph.tools_impl import (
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

# Shared adapters (embeddings before deep-research so _cve_vector_gateway can reference it)
_llm_gateway = LangChainLLMGateway()
_embeddings = OpenAICompatEmbeddingGateway()

# Deep Research adapter — local pgvector CVE lookup first, then web search.
_cve_vector_gateway = PgVectorCveGateway(_embeddings)
_deep_research_gateway = DeepResearchAdapter(_web_gateway, _llm_gateway, _cve_vector_gateway)
_deep_cve_research = DeepCVEResearchUseCase(_deep_research_gateway)

# Wire the agent-intelligence use cases over their adapters (one instance each).
# Use cases depend only on ports; these are the concrete adapters injected here.
_finding_repo = SqlAlchemyFindingRepository()
_code_ctx = GitHubCodeContextGateway()

# RAG backend: hybrid RRF (pgvector + lexical) when configured and embeddings are
# available; otherwise falls back to lexical-only. PgVectorFindingRetriever itself
# also falls back to lexical on any vector query failure, so there are two layers
# of degradation before the system ever returns an empty result.
_lexical_retriever = LexicalFindingRetriever(_finding_repo)
if settings.rag_backend.lower() == "pgvector" and _embeddings.available():
    _dense_retriever = PgVectorFindingRetriever(_embeddings, fallback=_lexical_retriever)
    _retriever = HybridFindingRetriever(_dense_retriever, _lexical_retriever)
else:
    _retriever = _lexical_retriever
_triage = TriageFindingUseCase(
    _finding_repo, _code_ctx, _llm_gateway, _retriever, _deep_research_gateway
)
_verify_fix = VerifyFixUseCase(_finding_repo, _code_ctx)
_find_similar = FindSimilarFindingsUseCase(_finding_repo, _retriever)
_correlate = CorrelateFindingsUseCase(_finding_repo, _llm_gateway)
_start_pentest = StartPentestScanUseCase()
_get_pentest_status = GetPentestStatusUseCase()
_list_pentest_scans = ListPentestScansUseCase()
_compare_pentest_scans = ComparePentestScansUseCase()
_get_pentest_report = GetPentestReportUseCase()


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
    """Approve a security finding. reason must be at least 20 characters — this
    serves as both confirmation and the stored audit trail."""
    user_id = (config.get("configurable") or {}).get("user_id", "unknown")
    return await approve_finding(finding_id, reason, approved_by=user_id)


@tool
async def tool_revoke_finding(
    finding_id: int,
    reason: str,
    config: RunnableConfig,
) -> dict:
    """Revoke a previously approved finding. reason must be at least 20 characters —
    this serves as both confirmation and the stored audit trail."""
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
async def tool_deep_research_cve(query: str) -> dict:
    """Conduct multi-step web research on a CVE, CWE, or vulnerability topic.

    Unlike tool_search_web (single search), this tool:
      1. Decomposes the query into focused sub-queries (NVD, vendor advisories, PoC repos).
      2. Searches and fetches each source in parallel.
      3. Synthesizes findings into a structured report.

    Use this when you need: patch availability, affected versions, fix version,
    CVSS score, or PoC/exploit availability for a specific vulnerability.

    Returns {query, summary, patch_available, poc_available, affected_versions,
    fix_version, cvss_score, citations}."""
    return (await _deep_cve_research.execute(query)).model_dump()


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


@tool
async def tool_start_pentest(
    target_url: str,
    scan_mode: str = "quick",
    config: RunnableConfig = None,
) -> dict:
    """Start a penetration test against target_url.

    scan_mode: 'quick' (fast surface scan), 'standard' (default depth 2), 'full' (all checks).

    Returns {scan_id, status, message}. The scan runs in the background — call
    tool_get_pentest_status(scan_id) to check progress and tool_list_findings() with
    tool='pentest' to see results once completed.

    IMPORTANT: Only call for authorized targets. The tool validates the target against
    the configured PENTEST_ALLOWED_SCOPES before starting any scan."""
    user_id = (config.get("configurable") or {}).get("user_id", "agent") if config else "agent"
    result = await _start_pentest.execute(target_url, requested_by=user_id, scan_mode=scan_mode)
    return result.model_dump()


@tool
async def tool_list_pentest_scans(target_url: str | None = None, limit: int = 5) -> list[dict]:
    """List recent pentest scans, optionally filtered by target_url.

    Returns a list of {scan_id, target_url, status, scan_mode, total_findings,
    started_at, completed_at} sorted newest first.

    Use this before tool_compare_pentest_scans to find the scan_ids to compare."""
    results = await _list_pentest_scans.execute(target_url=target_url, limit=limit)
    return [r.model_dump(mode="json") for r in results]


@tool
async def tool_get_pentest_report(scan_id: str) -> dict:
    """Get the full pentest report for a completed scan.

    Returns the scan metadata AND all vulnerability findings for that target
    (cross-scan dedup-aware — shows all known issues for the target URL, not
    just what the latest scan found). Findings are sorted critical → high → medium → low.

    Use this instead of tool_list_findings when you need pentest-specific context
    (OWASP categories, target URL, severity breakdown, report path)."""
    scan_dto, findings = await _get_pentest_report.execute(scan_id)
    if scan_dto is None:
        return {"error": f"Scan '{scan_id}' not found"}
    return {
        "scan": scan_dto.model_dump(mode="json"),
        "findings": findings,
        "total": len(findings),
        "severity_breakdown": {
            sev: sum(1 for f in findings if f["severity"] == sev)
            for sev in ("critical", "high", "medium", "low", "info")
        },
    }


@tool
async def tool_compare_pentest_scans(baseline_scan_id: str, current_scan_id: str) -> dict:
    """Compare two pentest scans and show what changed.

    Returns a diff with:
    - summary: {new, fixed, unchanged, severity_changed, net_delta}
    - new: vulnerabilities found in current but not baseline (top 20 by severity)
    - fixed: vulnerabilities in baseline that are gone in current (top 20)
    - severity_changed: same vuln type+URL but severity escalated or de-escalated

    Use tool_list_pentest_scans first to get the baseline and current scan_ids."""
    return await _compare_pentest_scans.execute(baseline_scan_id, current_scan_id)


@tool
async def tool_cancel_pentest(scan_id: str) -> dict:
    """Cancel a running pentest scan.

    Use only when a scan is taking too long or was started by mistake.
    If the scan has already completed or failed, this is a no-op."""
    task = _running_tasks.get(scan_id)
    if task is None:
        return {"scan_id": scan_id, "result": "not_running", "message": "Scan is not currently running (may have already completed or failed)."}
    task.cancel()
    return {"scan_id": scan_id, "result": "cancelled", "message": f"Cancel signal sent to scan '{scan_id}'."}


@tool
async def tool_get_pentest_status(scan_id: str) -> dict:
    """Get the current status of a pentest scan by its scan_id.

    Returns {scan_id, target_url, status, scan_mode, total_findings, started_at,
    completed_at, error_message, requested_by}.
    status is one of: pending | running | completed | failed."""
    result = await _get_pentest_status.execute(scan_id)
    if result is None:
        return {"error": f"Scan '{scan_id}' not found"}
    return result.model_dump()


@tool
async def tool_save_memory(
    content: str,
    key: str,
    config: RunnableConfig,
    store: Annotated[BaseStore, InjectedStore],
) -> str:
    """Save an important fact or decision to long-term memory so it can be recalled
    in future Slack threads.

    Use this when you observe something worth remembering across sessions:
    - A triage pattern ("CVE-2021-44228 findings in this project are always true positives")
    - A user preference ("user tends to revoke semgrep findings from test files")
    - An organisational policy ("project X never approves findings with CVSS < 4.0")

    key: a short slug describing the memory topic (e.g. "cve-log4shell-policy",
    "user-triage-preference", "project-risk-appetite").
    content: the fact to remember, in full natural language (Vietnamese is fine).

    Returns a confirmation string."""
    cfg = config.get("configurable") or {}
    user_id = cfg.get("user_id", "system")
    namespace = ("memories", user_id)
    await store.aput(namespace, key, {"content": content, "user_id": user_id})
    return f"Da luu memory: [{key}] {content[:80]}..."


@tool
async def tool_search_memory(
    query: str,
    config: RunnableConfig,
    store: Annotated[BaseStore, InjectedStore],
) -> list[dict]:
    """Search long-term memory for facts relevant to query.

    Use this at the start of a session to recall:
    - Past triage decisions for the same CVE or rule
    - User or project-level policies noted in previous threads
    - Any important context saved via tool_save_memory

    Returns a list of {key, content, user_id} dicts, most relevant first."""
    cfg = config.get("configurable") or {}
    user_id = cfg.get("user_id", "system")
    namespace = ("memories", user_id)
    results = await store.asearch(namespace, query=query, limit=5)
    return [
        {"key": r.key, "content": r.value.get("content", ""), "user_id": r.value.get("user_id", "")}
        for r in results
    ]


@tool
async def tool_run_data_analysis(code: str, config: RunnableConfig) -> dict:
    """Execute Python data analysis code in an E2B sandbox.

    Security findings are pre-loaded at /data/findings.csv with columns:
      id, rule_id, tool, severity, file_path, status, owasp_category, created_at

    Save charts as .png files to /charts/ — they will be uploaded to Slack automatically.
    pandas, matplotlib, and seaborn are available.

    Example code:
      import pandas as pd
      import matplotlib.pyplot as plt
      df = pd.read_csv('/data/findings.csv')
      df['severity'].value_counts().plot(kind='bar')
      plt.tight_layout()
      plt.savefig('/charts/severity_breakdown.png')

    Returns {output: str, charts_uploaded: int, error: str|None}."""
    cfg = config.get("configurable") or {}
    channel_id = cfg.get("channel_id", "")
    thread_ts = cfg.get("thread_ts")
    return await run_analysis_in_sandbox(code, channel_id, thread_ts)

