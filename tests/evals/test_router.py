"""
Table-driven tests for _classify_intent() keyword router.

Tests cover:
- Vietnamese remediation phrases
- Vietnamese audit phrases
- Vietnamese triage phrases
- English equivalents
- Affirmation routing (history-dependent)
- Ambiguous / default-to-analysis cases
"""
from __future__ import annotations

import os

# Environment must be set before src.* imports
os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("GITHUB_OWNER", "test-owner")
os.environ.setdefault("GITHUB_REPO", "test-repo")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost:5432/t")

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.infrastructure.graph.graph import _classify_intent


# ---------------------------------------------------------------------------
# Remediation cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    # Vietnamese
    ("tạo PR fix finding 5", "remediation"),
    ("tạo pull request cho finding 7", "remediation"),
    ("fix finding 3", "remediation"),
    ("sửa finding 10", "remediation"),
    ("fix lỗi SQL injection trong finding 3", "remediation"),
    ("sửa lỗi XSS trong finding 8", "remediation"),
    ("vá lỗi finding 8", "remediation"),
    ("tạo fix cho finding 2", "remediation"),
    ("bump package lodash lên version mới", "remediation"),
    ("update package requests", "remediation"),
    # English
    ("create fix pr for finding 5", "remediation"),
    ("create pull request", "remediation"),
    ("patch the vulnerability", "remediation"),
    ("fix finding 3 sql injection", "remediation"),
    ("bump lodash to 4.17.21", "remediation"),
])
def test_remediation_routing(text: str, expected: str) -> None:
    assert _classify_intent(text) == expected


# ---------------------------------------------------------------------------
# Audit cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    # Vietnamese
    ("approve finding 3", "audit"),
    ("duyệt finding 7", "audit"),
    ("phê duyệt finding 5", "audit"),
    ("thu hồi finding 2", "audit"),
    ("chấp thuận finding 9", "audit"),
    # English
    ("revoke finding 2", "audit"),
    ("approve this finding", "audit"),
    ("revoke the approval", "audit"),
])
def test_audit_routing(text: str, expected: str) -> None:
    assert _classify_intent(text) == expected


# ---------------------------------------------------------------------------
# Triage cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    # Vietnamese
    ("phân loại finding 1", "triage"),
    ("thẩm định finding 5", "triage"),
    ("finding #2 có phải lỗi thật không", "triage"),
    ("gom nhóm findings critical", "triage"),
    ("tìm lỗi trùng nhau", "triage"),
    ("tương quan các findings", "triage"),
    ("dương tính giả không finding 6", "triage"),
    # English
    ("triage finding 3", "triage"),
    ("false positive finding 2", "triage"),
    ("true positive check", "triage"),
    ("correlate findings", "triage"),
])
def test_triage_routing(text: str, expected: str) -> None:
    assert _classify_intent(text) == expected


# ---------------------------------------------------------------------------
# Default analysis cases (no keyword match)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("liệt kê findings", "analysis"),
    ("có bao nhiêu lỗi", "analysis"),
    ("cho tôi xem finding 7", "analysis"),
    ("thống kê bảo mật", "analysis"),
    ("CVE-2024-1234 là gì", "analysis"),
    ("hello", "analysis"),
    ("", "analysis"),
    ("tìm findings tương tự finding 3", "analysis"),
])
def test_analysis_default_routing(text: str, expected: str) -> None:
    assert _classify_intent(text) == expected


# ---------------------------------------------------------------------------
# Affirmation routing — must look at history
# ---------------------------------------------------------------------------

def _history(content: str) -> list:
    """Build a 3-message history where the AI response carrying intent keywords
    appears before the final affirmation, so history[:-1] includes it.

    The router iterates reversed(history[:-1]), so the last message (the
    affirmation being classified) must already be stripped out by the caller.
    We include the affirmation here as the last entry so the slice works.
    """
    return [
        HumanMessage(content="show me a fix"),
        AIMessage(content=content),
        HumanMessage(content="yes"),  # the affirmation — stripped by [:-1]
    ]


@pytest.mark.parametrize("affirmation,history_content,expected", [
    # Confirmed after a remediation suggestion
    ("yes", "I will create a fix PR for finding 5", "remediation"),
    ("ok", "tạo PR để vá lỗi cho finding 3", "remediation"),
    ("được", "fix finding 10 bằng cách bump package", "remediation"),
    ("đồng ý", "tôi sẽ tạo pull request cho bạn", "remediation"),
    ("tiến hành", "sửa finding 7 ngay bây giờ", "remediation"),
    # Confirmed after an audit suggestion
    ("confirm", "approve finding 3 với lý do đã cung cấp", "audit"),
    ("ừ", "duyệt finding 9 cho bạn nhé", "audit"),
    ("sure", "revoke the finding as requested", "audit"),
    # Confirmed after a triage suggestion
    ("ok", "phân loại finding 5 là true positive", "triage"),
    ("yes", "triage finding 2 — likely false positive", "triage"),
    # No history match — falls through to analysis default
    ("ok", "here are your findings: 3 high severity items", "analysis"),
])
def test_affirmation_routing(affirmation: str, history_content: str, expected: str) -> None:
    history = _history(history_content)
    result = _classify_intent(affirmation, history=history)
    assert result == expected


# ---------------------------------------------------------------------------
# Affirmation without history — should not raise, should return analysis
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("affirmation", [
    "yes", "ok", "confirm", "được", "đồng ý", "sure", "go", "proceed",
])
def test_affirmation_without_history_defaults_to_analysis(affirmation: str) -> None:
    # No history provided
    result = _classify_intent(affirmation, history=None)
    assert result == "analysis"

    # Empty history
    result = _classify_intent(affirmation, history=[])
    assert result == "analysis"
