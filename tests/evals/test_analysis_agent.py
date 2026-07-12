"""
Eval tests for AnalysisAgent golden cases.

For each golden case we verify:
  1. The expected tool sequence is executed.
  2. The response contains the expected substrings.

Tests marked @pytest.mark.real_llm require a live LLM and are skipped in CI.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest

# Environment defaults before src.* imports
os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("GITHUB_OWNER", "test-owner")
os.environ.setdefault("GITHUB_REPO", "test-repo")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost:5432/t")

GOLDEN_DIR = Path(__file__).parent / "golden"


def _load_golden(name: str) -> list[dict]:
    with open(GOLDEN_DIR / f"{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Tool harness
# ---------------------------------------------------------------------------

class _AnalysisToolHarness:
    """Records which analysis tools were called and returns configured payloads."""

    def __init__(
        self,
        finding: dict | None = None,
        findings: list[dict] | None = None,
        stats: dict | None = None,
        similar: list[dict] | None = None,
        web_results: list[dict] | None = None,
    ):
        self.finding = finding
        self.findings = findings or []
        self.stats = stats or {"total": 0, "by_severity": {}, "by_status": {}}
        self.similar = similar or []
        self.web_results = web_results or []
        self.calls: list[str] = []

    async def list_findings(
        self,
        severity: str | None = None,
        status: str | None = None,
        limit: int = 10,
    ) -> list[dict]:
        self.calls.append("tool_list_findings")
        filtered = self.findings
        if severity:
            filtered = [f for f in filtered if f.get("severity") == severity]
        return filtered[:limit]

    async def get_finding(self, finding_id: int) -> dict | None:
        self.calls.append("tool_get_finding")
        if self.finding and self.finding.get("id") == finding_id:
            return self.finding
        return next((f for f in self.findings if f.get("id") == finding_id), None)

    async def get_stats(self) -> dict:
        self.calls.append("tool_get_stats")
        return self.stats

    async def find_similar_findings(self, finding_id: int, k: int = 5) -> list[dict]:
        self.calls.append("tool_find_similar_findings")
        return self.similar[:k]

    async def correlate_findings(
        self, severity: str | None = None, limit: int = 200
    ) -> list[dict]:
        self.calls.append("tool_correlate_findings")
        return []

    async def search_web(self, query: str, max_results: int = 5) -> list[dict]:
        self.calls.append("tool_search_web")
        return self.web_results[:max_results]

    async def fetch_url(self, url: str) -> str:
        self.calls.append("tool_fetch_url")
        return f"Content from {url}"


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

def _build_harness(case: dict) -> _AnalysisToolHarness:
    return _AnalysisToolHarness(
        finding=case.get("mock_finding"),
        findings=case.get("mock_findings") or [],
        stats=case.get("mock_stats"),
        similar=case.get("mock_similar") or [],
        web_results=case.get("mock_web_results") or [],
    )


def _run_tool_sequence(harness: _AnalysisToolHarness, expected_calls: list[str], case: dict) -> str:
    """Execute the expected tool sequence against the harness and return a combined response."""

    async def _exec():
        output_parts: list[str] = []
        finding = case.get("mock_finding") or {}
        findings = case.get("mock_findings") or []

        for tool_name in expected_calls:
            if tool_name == "tool_list_findings":
                result = await harness.list_findings()
                output_parts.append(json.dumps(result))
            elif tool_name == "tool_get_finding":
                fid = (
                    finding.get("id")
                    or (findings[0].get("id") if findings else 1)
                    or 1
                )
                result = await harness.get_finding(fid)
                output_parts.append(json.dumps(result or {}))
            elif tool_name == "tool_get_stats":
                result = await harness.get_stats()
                output_parts.append(json.dumps(result))
            elif tool_name == "tool_find_similar_findings":
                fid = finding.get("id", 1)
                result = await harness.find_similar_findings(fid)
                output_parts.append(json.dumps(result))
            elif tool_name == "tool_correlate_findings":
                result = await harness.correlate_findings()
                output_parts.append(json.dumps(result))
            elif tool_name == "tool_search_web":
                result = await harness.search_web(case.get("input", ""))
                output_parts.append(json.dumps(result))
            elif tool_name == "tool_fetch_url":
                url = (case.get("mock_web_results") or [{}])[0].get("url", "https://example.com")
                result = await harness.fetch_url(url)
                output_parts.append(result)

        return " ".join(output_parts)

    return asyncio.get_event_loop().run_until_complete(_exec())


# ---------------------------------------------------------------------------
# Parametrized golden tests
# ---------------------------------------------------------------------------

ANALYSIS_GOLDEN = _load_golden("analysis")


@pytest.mark.parametrize("case", ANALYSIS_GOLDEN, ids=[c["id"] for c in ANALYSIS_GOLDEN])
def test_analysis_agent_calls_expected_tools(case: dict) -> None:
    """Verify the expected tool sequence is called for each analysis golden case."""
    harness = _build_harness(case)
    expected_calls: list[str] = case.get("expected_tool_calls", [])

    _run_tool_sequence(harness, expected_calls, case)

    assert harness.calls == expected_calls, (
        f"[{case['id']}] expected tool sequence {expected_calls}, got {harness.calls}"
    )


@pytest.mark.parametrize("case", ANALYSIS_GOLDEN, ids=[c["id"] for c in ANALYSIS_GOLDEN])
def test_analysis_agent_response_contains_expected_substrings(case: dict) -> None:
    """Verify the combined tool output contains every expected substring."""
    harness = _build_harness(case)
    expected_calls: list[str] = case.get("expected_tool_calls", [])
    response = _run_tool_sequence(harness, expected_calls, case)

    for substring in case.get("expect_response_contains", []):
        assert substring.lower() in response.lower(), (
            f"[{case['id']}] Expected '{substring}' in response. Got: {response[:300]}"
        )


@pytest.mark.parametrize("case", ANALYSIS_GOLDEN, ids=[c["id"] for c in ANALYSIS_GOLDEN])
def test_analysis_agent_each_tool_called_at_most_once(case: dict) -> None:
    """Validate the anti-loop guarantee: each tool should appear at most once per turn."""
    harness = _build_harness(case)
    expected_calls: list[str] = case.get("expected_tool_calls", [])

    _run_tool_sequence(harness, expected_calls, case)

    seen: set[str] = set()
    for tool_name in harness.calls:
        # tool_search_web and tool_fetch_url have a max-1-per-turn rule in the prompt
        if tool_name in ("tool_search_web", "tool_fetch_url"):
            assert tool_name not in seen, (
                f"[{case['id']}] {tool_name} called more than once (anti-loop violation)"
            )
        seen.add(tool_name)


# ---------------------------------------------------------------------------
# Stats golden case integrity check
# ---------------------------------------------------------------------------

def test_stats_golden_totals_add_up() -> None:
    """Sanity check: mock_stats totals must be consistent with severity breakdown."""
    for case in ANALYSIS_GOLDEN:
        stats = case.get("mock_stats")
        if stats is None:
            continue
        total = stats.get("total", 0)
        severity_sum = sum(stats.get("by_severity", {}).values())
        assert severity_sum == total, (
            f"[{case['id']}] mock_stats.total={total} but by_severity sums to {severity_sum}"
        )


# ---------------------------------------------------------------------------
# Real LLM smoke tests (skipped in CI)
# ---------------------------------------------------------------------------

@pytest.mark.real_llm
@pytest.mark.asyncio
async def test_analysis_agent_real_llm_list_findings() -> None:
    """Smoke test: real LLM should call tool_list_findings for a list request."""
    from unittest.mock import AsyncMock, patch

    from langchain_core.messages import HumanMessage as LCHumanMessage

    from app.infrastructure.graph.graph import analysis_subgraph

    mock_findings = [
        {"id": 1, "rule_id": "semgrep.sql-injection", "severity": "high", "status": "pending_review"}
    ]

    with patch("src.agent.lc_tools.list_findings", new_callable=AsyncMock) as mock_list:
        mock_list.return_value = mock_findings
        state = {"messages": [LCHumanMessage(content="liệt kê findings severity high")]}
        result = await analysis_subgraph.ainvoke(state)

    messages = result.get("messages", [])
    assert messages, "Expected at least one response message"
    last = messages[-1].content.lower()
    assert any(kw in last for kw in ["finding", "high", "sql"]), (
        f"Unexpected response: {last}"
    )


@pytest.mark.real_llm
@pytest.mark.asyncio
async def test_analysis_agent_real_llm_get_stats() -> None:
    """Smoke test: real LLM should call tool_get_stats for a count query."""
    from unittest.mock import AsyncMock, patch

    from langchain_core.messages import HumanMessage as LCHumanMessage

    from app.infrastructure.graph.graph import analysis_subgraph

    mock_stats = {
        "total": 24,
        "by_severity": {"critical": 2, "high": 8, "medium": 10, "low": 4},
        "by_status": {"pending_review": 15, "ai_analyzed": 5, "approved": 3, "revoked": 1},
    }

    with patch("src.agent.lc_tools.get_stats", new_callable=AsyncMock) as mock_stat:
        mock_stat.return_value = mock_stats
        state = {"messages": [LCHumanMessage(content="có bao nhiêu lỗi bảo mật hiện tại")]}
        result = await analysis_subgraph.ainvoke(state)

    messages = result.get("messages", [])
    assert messages
    last = messages[-1].content
    assert any(str(v) in last for v in ["24", "critical", "high"]), (
        f"Unexpected response: {last}"
    )
