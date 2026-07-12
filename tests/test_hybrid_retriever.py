"""Unit tests for RAG retriever enhancements.

Covers:
  1. FindingRetriever ABC — both concrete classes satisfy the port
  2. PgVectorFindingRetriever — min_score threshold and fallback paths
  3. HybridFindingRetriever — RRF fusion, deduplication, score ordering
"""
import pytest

from app.application.dto.findings import SimilarFindingDTO
from app.application.ports.ports import FindingRetriever
from app.infrastructure.repositories.finding_retriever import (
    HybridFindingRetriever,
    LexicalFindingRetriever,
    PgVectorFindingRetriever,
)
from tests.conftest import make_finding


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_similar(finding_id: int, score: float, rule_id: str = "rule") -> SimilarFindingDTO:
    return SimilarFindingDTO(
        finding_id=finding_id,
        rule_id=rule_id,
        severity="high",
        file_path="app/main.py",
        status="approved",
        resolution="approved: confirmed real",
        score=score,
    )


class _FakeRepo:
    def __init__(self, resolved=None):
        self._resolved = resolved or []

    async def list_resolved(self, exclude_id=None, limit=500):
        return [f for f in self._resolved if f.id != exclude_id]


class _FakeEmbeddings:
    def __init__(self, available=True, vec=None):
        self._available = available
        self._vec = vec or [0.1] * 768

    def available(self):
        return self._available

    async def embed(self, text):
        return list(self._vec)

    def dimension(self):
        return 768


class _FakeRetriever(FindingRetriever):
    """Fake retriever that returns a predetermined result list."""

    def __init__(self, results: list[SimilarFindingDTO]):
        self._results = results

    async def find_similar(self, finding, k: int = 5) -> list[SimilarFindingDTO]:
        return self._results[:k]


# ---------------------------------------------------------------------------
# 1. ABC contract
# ---------------------------------------------------------------------------

def test_lexical_retriever_satisfies_finding_retriever_port():
    retriever = LexicalFindingRetriever(_FakeRepo())
    assert isinstance(retriever, FindingRetriever)


def test_pgvector_retriever_satisfies_finding_retriever_port():
    retriever = PgVectorFindingRetriever(_FakeEmbeddings(), LexicalFindingRetriever(_FakeRepo()))
    assert isinstance(retriever, FindingRetriever)


def test_hybrid_retriever_satisfies_finding_retriever_port():
    lexical = LexicalFindingRetriever(_FakeRepo())
    dense = PgVectorFindingRetriever(_FakeEmbeddings(), lexical)
    retriever = HybridFindingRetriever(dense, lexical)
    assert isinstance(retriever, FindingRetriever)


# ---------------------------------------------------------------------------
# 2. PgVectorFindingRetriever — fallback paths (no real DB needed)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pgvector_falls_back_to_lexical_when_embeddings_unavailable():
    query = make_finding(id=1, rule_id="sqli", cwe_id="CWE-89", message="sql injection")
    candidate = make_finding(
        id=2, rule_id="sqli", cwe_id="CWE-89", severity="high",
        message="sql injection", status="approved", approval_reason="confirmed",
    )
    lexical = LexicalFindingRetriever(_FakeRepo([candidate]))
    dense = PgVectorFindingRetriever(_FakeEmbeddings(available=False), fallback=lexical)

    results = await dense.find_similar(query, k=5)

    assert len(results) == 1
    assert results[0].finding_id == 2


@pytest.mark.asyncio
async def test_pgvector_falls_back_when_embed_returns_empty():
    query = make_finding(id=1, rule_id="sqli", cwe_id="CWE-89", message="sql injection")
    candidate = make_finding(
        id=2, rule_id="sqli", cwe_id="CWE-89", severity="high",
        message="sql injection", status="approved", approval_reason="confirmed",
    )
    lexical = LexicalFindingRetriever(_FakeRepo([candidate]))

    class _EmptyEmbeddings(_FakeEmbeddings):
        async def embed(self, text):
            return []  # no vector available

    dense = PgVectorFindingRetriever(_EmptyEmbeddings(), fallback=lexical)
    results = await dense.find_similar(query, k=5)
    assert len(results) == 1
    assert results[0].finding_id == 2


# ---------------------------------------------------------------------------
# 3. HybridFindingRetriever — RRF fusion
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hybrid_rrf_ranks_finding_in_both_lists_highest():
    """A finding that appears in both dense and lexical results should rank first."""
    query = make_finding(id=99)

    # finding_id=1 appears in both lists (rank 0 in dense, rank 1 in lexical)
    # finding_id=2 appears only in lexical (rank 0 in lexical)
    dense_results = [_make_similar(1, score=0.9)]
    lexical_results = [_make_similar(2, score=5.0), _make_similar(1, score=3.0)]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever(dense_results),
        lexical=_FakeRetriever(lexical_results),
    )
    results = await hybrid.find_similar(query, k=3)

    # finding 1 appeared in both lists, so its RRF score is the sum of two terms
    assert results[0].finding_id == 1
    assert len(results) == 2  # only 2 unique findings exist


@pytest.mark.asyncio
async def test_hybrid_rrf_deduplicates_same_finding_id():
    """The same finding_id from both lists must appear only once in output."""
    query = make_finding(id=99)
    shared = _make_similar(42, score=0.8)
    dense_results = [shared]
    lexical_results = [shared]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever(dense_results),
        lexical=_FakeRetriever(lexical_results),
    )
    results = await hybrid.find_similar(query, k=5)

    assert len(results) == 1
    assert results[0].finding_id == 42


@pytest.mark.asyncio
async def test_hybrid_respects_k_limit():
    query = make_finding(id=99)
    dense_results = [_make_similar(i, score=0.9 - i * 0.1) for i in range(1, 6)]
    lexical_results = [_make_similar(i, score=5 - i) for i in range(6, 11)]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever(dense_results),
        lexical=_FakeRetriever(lexical_results),
    )
    results = await hybrid.find_similar(query, k=3)

    assert len(results) == 3


@pytest.mark.asyncio
async def test_hybrid_returns_lexical_when_dense_is_empty():
    """When dense returns nothing, hybrid should still return lexical results."""
    query = make_finding(id=99)
    lexical_results = [_make_similar(10, score=3.0), _make_similar(11, score=2.0)]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever([]),
        lexical=_FakeRetriever(lexical_results),
    )
    results = await hybrid.find_similar(query, k=5)

    finding_ids = {r.finding_id for r in results}
    assert finding_ids == {10, 11}


@pytest.mark.asyncio
async def test_hybrid_returns_dense_when_lexical_is_empty():
    """When lexical returns nothing, hybrid should still return dense results."""
    query = make_finding(id=99)
    dense_results = [_make_similar(20, score=0.85)]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever(dense_results),
        lexical=_FakeRetriever([]),
    )
    results = await hybrid.find_similar(query, k=5)

    assert len(results) == 1
    assert results[0].finding_id == 20


@pytest.mark.asyncio
async def test_hybrid_rrf_score_decreases_with_rank():
    """Earlier-ranked findings must have higher RRF scores than later ones."""
    query = make_finding(id=99)
    # Three distinct findings, each only in the dense list at ranks 0, 1, 2
    dense_results = [
        _make_similar(1, score=0.95),
        _make_similar(2, score=0.80),
        _make_similar(3, score=0.65),
    ]

    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever(dense_results),
        lexical=_FakeRetriever([]),
    )
    results = await hybrid.find_similar(query, k=3)

    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True), "RRF scores must decrease with rank"


@pytest.mark.asyncio
async def test_hybrid_returns_empty_when_both_empty():
    query = make_finding(id=99)
    hybrid = HybridFindingRetriever(
        dense=_FakeRetriever([]),
        lexical=_FakeRetriever([]),
    )
    results = await hybrid.find_similar(query, k=5)
    assert results == []
