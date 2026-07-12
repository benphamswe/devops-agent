"""RAG retrievers for findings: lexical, pgvector (dense), and hybrid (RRF fusion).

Three concrete FindingRetriever implementations, all satisfying the port defined in
app.application.ports.ports.FindingRetriever:

  LexicalFindingRetriever  — additive field-match + Jaccard score; no vector DB.
  PgVectorFindingRetriever — cosine distance via pgvector; min_score threshold filter;
                             falls back to lexical when embeddings are unavailable.
  HybridFindingRetriever   — RRF fusion of dense + lexical; best of both worlds.

score_similarity is a pure function — unit-tested without a DB or network.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING

from sqlalchemy import or_, select

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.application.dto.findings import SimilarFindingDTO
from app.domain.entities.finding import Finding
from app.application.ports.ports import EmbeddingGateway, FindingRetriever

if TYPE_CHECKING:
    from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository

logger = logging.getLogger(__name__)

# Common SAST words carry little discriminating signal; drop them from token overlap.
_STOP_TOKENS = {
    "the", "a", "an", "of", "in", "to", "is", "are", "and", "or", "for", "on", "with",
    "this", "that", "from", "by", "at", "be", "as", "it", "may", "can", "could",
    "vulnerability", "security", "issue", "found", "detected", "potential", "possible",
}
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(message: str | None) -> set[str]:
    if not message:
        return set()
    toks = {t for t in _TOKEN_RE.findall(message.lower()) if len(t) > 2}
    return toks - _STOP_TOKENS


def _top_dir(path: str | None) -> str:
    if not path:
        return ""
    parts = path.replace("\\", "/").strip("/").split("/")
    return parts[0] if len(parts) > 1 else ""


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def score_similarity(query: Finding, candidate: Finding) -> float:
    """Higher = more similar. Pure: depends only on the two findings' fields.

    Weights (see docs/spec/retrieval.md): same rule_id +3, same cwe_id +2, same
    owasp_category +1, same top-level dir +1, message Jaccard overlap * 2.
    """
    score = 0.0
    if query.rule_id and candidate.rule_id and query.rule_id == candidate.rule_id:
        score += 3.0
    if query.cwe_id and candidate.cwe_id and query.cwe_id == candidate.cwe_id:
        score += 2.0
    if (
        query.owasp_category
        and candidate.owasp_category
        and query.owasp_category == candidate.owasp_category
    ):
        score += 1.0
    qd, cd = _top_dir(query.file_path), _top_dir(candidate.file_path)
    if qd and qd == cd:
        score += 1.0
    score += _jaccard(_tokenize(query.message), _tokenize(candidate.message)) * 2.0
    return score


def _resolution_summary(f: Finding) -> str:
    """One-line description of how a precedent finding was handled."""
    if f.status in ("approved", "revoked") and f.approval_reason:
        return f"{f.status}: {f.approval_reason}"
    if f.ai_triage_verdict:
        return f"triaged {f.ai_triage_verdict}" + (
            f" — {f.ai_triage_reason}" if f.ai_triage_reason else ""
        )
    if f.fix_status:
        return f"fix {f.fix_status}"
    return f.status


def finding_embedding_text(finding: Finding) -> str:
    """Pure: the canonical text representation of a finding for embedding.

    Combines the discriminating fields (rule, tool, severity, CWE, OWASP, location,
    message) into one string so semantically similar findings embed close together.
    """
    parts = [
        f"rule: {finding.rule_id or ''}",
        f"tool: {finding.tool or ''}",
        f"severity: {finding.severity or ''}",
        f"cwe: {finding.cwe_id or ''}",
        f"owasp: {finding.owasp_category or ''}",
        f"file: {finding.file_path or ''}",
        f"message: {finding.message or ''}",
    ]
    return "\n".join(parts)


class LexicalFindingRetriever(FindingRetriever):
    def __init__(self, repo: SqlAlchemyFindingRepository) -> None:
        self._repo = repo

    async def find_similar(self, finding: Finding, k: int = 5) -> list[SimilarFindingDTO]:
        candidates = await self._repo.list_resolved(exclude_id=finding.id)
        scored: list[tuple[float, Finding]] = []
        for c in candidates:
            s = score_similarity(finding, c)
            if s > 0:
                scored.append((s, c))
        # Highest score first; tie-break by most recent.
        scored.sort(key=lambda t: (t[0], t[1].created_at or 0), reverse=True)
        out: list[SimilarFindingDTO] = []
        for s, c in scored[: max(1, k)]:
            out.append(
                SimilarFindingDTO(
                    finding_id=c.id,
                    rule_id=c.rule_id,
                    severity=c.severity,
                    file_path=c.file_path,
                    status=c.status,
                    resolution=_resolution_summary(c),
                    score=round(s, 3),
                )
            )
        return out


# Resolution-signal predicate shared by both retrievers: a finding only counts as a
# precedent once it has been acted on (approved/revoked, triaged, or fix-tracked).
def _has_resolution_signal():
    return or_(
        Finding.status.in_(("approved", "revoked")),
        Finding.ai_triage_verdict.is_not(None),
        Finding.fix_status.is_not(None),
    )


class PgVectorFindingRetriever(FindingRetriever):
    """Embedding-based RAG retriever backed by pgvector (cosine distance).

    The query finding is embedded (its stored embedding if present, otherwise on the
    fly), then resolved candidates are ranked by cosine distance in the database.

    Results below min_score (cosine similarity) are discarded — this prevents
    semantically distant precedents from appearing in the triage context and
    misleading the LLM. The DB over-fetches by 3x so the threshold can filter
    freely without returning fewer than k results unnecessarily.

    Falls back to the injected lexical retriever when embeddings are unavailable or
    the query cannot be embedded, so retrieval always returns best-effort context.
    """

    _DEFAULT_MIN_SCORE = 0.6

    def __init__(
        self,
        embeddings: EmbeddingGateway,
        fallback: LexicalFindingRetriever,
        min_score: float = _DEFAULT_MIN_SCORE,
    ) -> None:
        self._embeddings = embeddings
        self._fallback = fallback
        self._min_score = min_score

    async def _query_vector(self, finding: Finding) -> list[float] | None:
        stored = getattr(finding, "embedding", None)
        if stored is not None and len(stored) > 0:
            return list(stored)
        if not self._embeddings.available():
            return None
        vec = await self._embeddings.embed(finding_embedding_text(finding))
        return vec or None

    async def find_similar(self, finding: Finding, k: int = 5) -> list[SimilarFindingDTO]:
        qvec = await self._query_vector(finding)
        if qvec is None:
            return await self._fallback.find_similar(finding, k=k)

        try:
            # Over-fetch so the score threshold can filter without starving the result.
            fetch_limit = max(1, k) * 3
            distance = Finding.embedding.cosine_distance(qvec).label("distance")
            q = (
                select(Finding, distance)
                .where(_has_resolution_signal())
                .where(Finding.embedding.is_not(None))
                .where(Finding.id != finding.id)
                .order_by(distance)
                .limit(fetch_limit)
            )
            async with AsyncSessionLocal() as db:
                rows = (await db.execute(q)).all()
        except Exception:
            logger.exception("pgvector query failed; falling back to lexical retriever")
            return await self._fallback.find_similar(finding, k=k)

        out: list[SimilarFindingDTO] = []
        for c, dist in rows:
            score = max(0.0, 1.0 - float(dist)) if dist is not None else 0.0
            if score < self._min_score:
                continue
            out.append(
                SimilarFindingDTO(
                    finding_id=c.id,
                    rule_id=c.rule_id,
                    severity=c.severity,
                    file_path=c.file_path,
                    status=c.status,
                    resolution=_resolution_summary(c),
                    score=round(score, 3),
                )
            )
            if len(out) >= k:
                break
        return out


# RRF constant: rank 0 is treated as position rrf_k+1 in the denominator.
# Standard value is 60 (Robertson & Zaragoza, 2009).
_RRF_K = 60


class HybridFindingRetriever(FindingRetriever):
    """Reciprocal Rank Fusion of dense (pgvector) and sparse (lexical) retrievers.

    Both retrievers run in parallel. Their ranked lists are merged via RRF so a
    finding that scores well in both signals ranks highest. This gives better
    recall than pgvector alone when vector coverage is sparse (new findings with
    no stored embedding) and better precision than lexical alone for semantically
    similar findings with different field values.
    """

    def __init__(
        self,
        dense: PgVectorFindingRetriever,
        lexical: LexicalFindingRetriever,
        rrf_k: int = _RRF_K,
    ) -> None:
        self._dense = dense
        self._lexical = lexical
        self._rrf_k = rrf_k

    async def find_similar(self, finding: Finding, k: int = 5) -> list[SimilarFindingDTO]:
        fetch_k = max(1, k) * 3
        dense_results, lexical_results = await asyncio.gather(
            self._dense.find_similar(finding, k=fetch_k),
            self._lexical.find_similar(finding, k=fetch_k),
        )

        rrf_scores: dict[int, float] = {}
        id_to_dto: dict[int, SimilarFindingDTO] = {}

        for rank, dto in enumerate(dense_results):
            rrf_scores[dto.finding_id] = rrf_scores.get(dto.finding_id, 0.0) + 1.0 / (self._rrf_k + rank + 1)
            id_to_dto[dto.finding_id] = dto

        for rank, dto in enumerate(lexical_results):
            rrf_scores[dto.finding_id] = rrf_scores.get(dto.finding_id, 0.0) + 1.0 / (self._rrf_k + rank + 1)
            id_to_dto.setdefault(dto.finding_id, dto)

        sorted_ids = sorted(rrf_scores, key=lambda fid: rrf_scores[fid], reverse=True)
        out: list[SimilarFindingDTO] = []
        for fid in sorted_ids[:k]:
            dto = id_to_dto[fid]
            out.append(
                SimilarFindingDTO(
                    finding_id=dto.finding_id,
                    rule_id=dto.rule_id,
                    severity=dto.severity,
                    file_path=dto.file_path,
                    status=dto.status,
                    resolution=dto.resolution,
                    score=round(rrf_scores[fid], 4),
                )
            )
        return out
