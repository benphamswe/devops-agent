"""Unit tests for the lexical RAG retriever scoring + ranking."""
import pytest

from app.infrastructure.repositories.finding_retriever import (
    LexicalFindingRetriever,
    _jaccard,
    _tokenize,
    _top_dir,
    finding_embedding_text,
    score_similarity,
)
from tests.conftest import make_finding


def test_finding_embedding_text_includes_discriminating_fields():
    f = make_finding(
        rule_id="sqli.rule", tool="semgrep", severity="high", cwe_id="CWE-89",
        owasp_category="A03", file_path="be/dao/user.py", message="sql injection in query",
    )
    text = finding_embedding_text(f)
    for token in ("sqli.rule", "semgrep", "high", "CWE-89", "A03", "be/dao/user.py", "sql injection"):
        assert token in text


def test_finding_embedding_text_tolerates_missing_fields():
    f = make_finding(rule_id="r", tool=None, severity=None, message=None)
    text = finding_embedding_text(f)
    assert "rule: r" in text  # no crash on None fields


def test_tokenize_drops_stopwords_and_short_tokens():
    toks = _tokenize("The SQL injection vulnerability in login")
    assert "injection" in toks and "login" in toks
    assert "the" not in toks            # stop token
    assert "vulnerability" not in toks  # domain stop token
    assert "in" not in toks             # too short


def test_top_dir_and_jaccard():
    assert _top_dir("be/dao/user.py") == "be"
    assert _jaccard({"a", "b"}, {"a", "b"}) == 1.0
    assert _jaccard({"a"}, {"b"}) == 0.0
    assert _jaccard(set(), {"a"}) == 0.0


def test_rule_match_outranks_cwe_match_outranks_message_only():
    query = make_finding(
        id=1, rule_id="sqli.rule", cwe_id="CWE-89",
        owasp_category="A03", file_path="be/dao/user.py",
        message="sql injection in user dao query",
    )
    same_rule = make_finding(id=2, rule_id="sqli.rule", cwe_id="CWE-1", message="unrelated")
    same_cwe = make_finding(id=3, rule_id="other", cwe_id="CWE-89", message="unrelated")
    msg_only = make_finding(id=4, rule_id="other", cwe_id="CWE-1", message="sql injection query dao")

    s_rule = score_similarity(query, same_rule)
    s_cwe = score_similarity(query, same_cwe)
    s_msg = score_similarity(query, msg_only)

    assert s_rule > s_cwe > s_msg > 0


class _FakeRepo:
    def __init__(self, resolved):
        self._resolved = resolved

    async def list_resolved(self, exclude_id=None, limit=500):
        return [f for f in self._resolved if f.id != exclude_id]


@pytest.mark.asyncio
async def test_find_similar_ranks_and_summarizes_resolution():
    query = make_finding(id=1, rule_id="sqli.rule", cwe_id="CWE-89", message="sql injection")
    candidates = [
        make_finding(
            id=2, rule_id="sqli.rule", cwe_id="CWE-89", severity="high",
            message="sql injection", status="revoked", approval_reason="test fixture only",
        ),
        make_finding(
            id=3, rule_id="other", cwe_id="CWE-89", severity="low",
            message="different concern", status="approved", ai_triage_verdict="likely_true_positive",
        ),
    ]
    retriever = LexicalFindingRetriever(_FakeRepo(candidates))

    results = await retriever.find_similar(query, k=5)

    assert [r.finding_id for r in results] == [2, 3]     # best match first, weaker second
    assert results[0].score > results[1].score
    assert "test fixture only" in results[0].resolution  # approval reason surfaced
    assert "likely_true_positive" in results[1].resolution  # triage verdict surfaced
    assert all(r.finding_id != 1 for r in results)       # never the query itself
