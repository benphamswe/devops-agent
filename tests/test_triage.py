"""Unit tests for autonomous triage: verdict normalization + the execute flow."""
import pytest

from app.application.dto.code_context import CodeContextDTO
from app.application.use_cases.triage import TriageFindingUseCase
from tests.conftest import make_finding


def _uc(repo=None, code_ctx=None, llm=None, retriever=None):
    return TriageFindingUseCase(repo, code_ctx, llm, retriever)


def test_normalize_keeps_valid_true_positive_approve():
    v, c, a, r = _uc()._normalize(
        {"verdict": "likely_true_positive", "confidence": "high",
         "recommended_action": "approve", "reasoning": "Có thể khai thác."}
    )
    assert (v, c, a) == ("likely_true_positive", "high", "approve")
    assert r == "Có thể khai thác."


def test_normalize_revoke_requires_false_positive():
    # revoke is only allowed when verdict is likely_false_positive.
    _, _, action, _ = _uc()._normalize(
        {"verdict": "likely_true_positive", "recommended_action": "revoke"}
    )
    assert action == "human_review"


def test_normalize_approve_requires_true_positive():
    _, _, action, _ = _uc()._normalize(
        {"verdict": "uncertain", "recommended_action": "approve"}
    )
    assert action == "human_review"


def test_normalize_coerces_invalid_values_and_empty_reasoning():
    v, c, a, r = _uc()._normalize(
        {"verdict": "garbage", "confidence": "huge", "recommended_action": "nuke", "reasoning": ""}
    )
    assert v == "uncertain"
    assert c == "medium"
    assert a == "human_review"
    assert r  # default reasoning is filled in


# --- execute flow (async, fake ports) ----------------------------------------


class _FakeRepo:
    def __init__(self, finding):
        self._finding = finding
        self.updated = {}

    async def get(self, finding_id):
        return self._finding

    async def update_fields(self, finding_id, **fields):
        self.updated.setdefault(finding_id, {}).update(fields)

    async def find_triaged_by_fingerprint(self, rule_id, cwe_id, exclude_id=None, limit=5):
        return []


class _FakeCtx:
    async def get_context(self, file_path, line_number, radius=40):
        return CodeContextDTO(file_path=file_path or "", start_line=0, end_line=0,
                              snippet="", available=False)


class _FakeRetriever:
    async def find_similar(self, finding, k=5):
        return []


class _FakeLLM:
    def __init__(self, available=True, payload=None):
        self._available = available
        self._payload = payload or {}

    def available(self):
        return self._available

    async def generate_json(self, prompt):
        return self._payload


@pytest.mark.asyncio
async def test_execute_persists_advisory_only_never_status():
    finding = make_finding(id=7, rule_id="r", tool="semgrep", severity="high",
                           message="m", file_path="be/a.py", line_number=10, status="pending_review")
    repo = _FakeRepo(finding)
    llm = _FakeLLM(payload={
        "verdict": "likely_false_positive", "confidence": "medium",
        "recommended_action": "revoke", "reasoning": "Đây là mã test."})

    result = await _uc(repo, _FakeCtx(), llm, _FakeRetriever()).execute(7)

    assert result.verdict == "likely_false_positive"
    assert result.recommended_action == "revoke"
    persisted = repo.updated[7]
    assert persisted["ai_triage_verdict"] == "likely_false_positive"
    assert "triaged_at" in persisted
    # The advisory path must never write status / approval columns.
    assert "status" not in persisted
    assert "approved_by" not in persisted


@pytest.mark.asyncio
async def test_execute_degrades_when_llm_unavailable():
    finding = make_finding(id=8, rule_id="r", tool="semgrep", severity="low",
                           message="m", file_path=None, line_number=None)
    repo = _FakeRepo(finding)
    result = await _uc(repo, _FakeCtx(), _FakeLLM(available=False), _FakeRetriever()).execute(8)

    assert result.verdict == "uncertain"
    assert result.recommended_action == "human_review"
    # No LLM verdict was produced, so nothing is persisted.
    assert 8 not in repo.updated
