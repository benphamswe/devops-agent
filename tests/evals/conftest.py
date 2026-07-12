"""
Fixtures for agent evaluation tests.

All external dependencies (DB, LLM, GitHub) are patched so the eval suite
runs in CI without any live services.
"""
from __future__ import annotations

import os
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_community.chat_models.fake import FakeListChatModel

# ---------------------------------------------------------------------------
# Environment defaults — must be set before any src.* import
# ---------------------------------------------------------------------------
os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("GITHUB_OWNER", "test-owner")
os.environ.setdefault("GITHUB_REPO", "test-repo")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost:5432/t")


# ---------------------------------------------------------------------------
# Finding fixture
# ---------------------------------------------------------------------------

def mock_finding(
    id: int = 1,
    rule_id: str = "semgrep.python.sql-injection",
    severity: str = "high",
    cwe_id: str | None = "CWE-89",
    message: str = "SQL injection risk",
    status: str = "pending_review",
    file_path: str = "src/api/users.py",
    line_number: int = 42,
    ai_triage_verdict: str | None = None,
    tool: str = "semgrep",
    **kwargs: Any,
) -> dict:
    """Return a dict matching the shape returned by tool_get_finding.

    Extra keyword arguments are forwarded so tests can override any field
    without having to spell out the full fixture every time.
    """
    base = {
        "id": id,
        "rule_id": rule_id,
        "severity": severity,
        "cwe_id": cwe_id,
        "message": message,
        "status": status,
        "file_path": file_path,
        "line_number": line_number,
        "ai_triage_verdict": ai_triage_verdict,
        "tool": tool,
        "package_name": None,
        "current_version": None,
        "fixed_version": None,
        "pr_url": None,
        "approved_by": None,
        "revoked_by": None,
    }
    base.update(kwargs)
    return base


@pytest.fixture
def make_finding():
    """Fixture that exposes mock_finding as a callable factory."""
    return mock_finding


# ---------------------------------------------------------------------------
# FakeListChatModel factory
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_llm():
    """Return a factory that builds a FakeListChatModel for given responses.

    Usage::

        def test_something(fake_llm):
            llm = fake_llm(["First reply", "Second reply"])
    """
    def _factory(responses: list[str]) -> FakeListChatModel:
        return FakeListChatModel(responses=responses)

    return _factory


# ---------------------------------------------------------------------------
# DB session mock — patches AsyncSessionLocal so no DB is required
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=False)
def mock_db_session():
    """Patch AsyncSessionLocal with an AsyncMock context manager.

    The patched session exposes .execute() and .scalar() as AsyncMocks that
    return empty results by default. Tests may configure them further via
    mock_db_session.return_value.__aenter__.return_value.
    """
    session_mock = AsyncMock()
    session_mock.__aenter__ = AsyncMock(return_value=session_mock)
    session_mock.__aexit__ = AsyncMock(return_value=False)
    # Default query results: empty scalar / empty execute
    session_mock.execute = AsyncMock(return_value=MagicMock(scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))))
    session_mock.scalar = AsyncMock(return_value=None)
    session_mock.add = MagicMock()
    session_mock.commit = AsyncMock()
    session_mock.refresh = AsyncMock()

    with patch("src.core.db.AsyncSessionLocal", return_value=session_mock) as patched:
        yield patched


# ---------------------------------------------------------------------------
# GitHub API mock
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=False)
def mock_github():
    """Patch httpx calls inside GitHubCodeContextGateway."""
    with patch("httpx.AsyncClient") as mock_client_cls:
        client = AsyncMock()
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"content": "", "encoding": "base64"}
        response.text = ""
        client.get = AsyncMock(return_value=response)
        yield client


# ---------------------------------------------------------------------------
# LLM factory mock — prevents real API calls during graph construction
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=False)
def mock_llm_factory(fake_llm):
    """Replace get_llm() with a FakeListChatModel so graph.py can be imported
    without a real LLM provider configured."""
    llm_instance = fake_llm(["OK"])
    with patch("src.llm.factory.get_llm", return_value=llm_instance):
        yield llm_instance
