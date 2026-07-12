"""RAG retrieval use case for findings history.

`FindSimilarFindingsUseCase` is thin orchestration over the `FindingRetriever`
port: given a finding id, it loads the finding and asks the retriever for the most
similar previously resolved findings. The point is to ground triage and
explanation in the team's own resolved precedents instead of judging each finding
from scratch (see docs/spec/retrieval.md).

This use case owns no scoring logic. The actual similarity scoring and candidate
selection live in the retriever adapter (the default being LexicalFindingRetriever),
so an embedding/pgvector retriever can be swapped in with no change here.
"""
from __future__ import annotations

from app.application.dto.findings import SimilarFindingDTO
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
from app.application.ports.ports import FindingRetriever


class FindSimilarFindingsUseCase:
    """Return resolved findings similar to a given finding, for RAG grounding."""

    def __init__(self, repo: SqlAlchemyFindingRepository, retriever: FindingRetriever) -> None:
        self._repo = repo
        self._retriever = retriever

    async def execute(self, finding_id: int, k: int = 5) -> list[SimilarFindingDTO]:
        """Find up to k resolved precedents similar to finding_id.

        Returns an empty list if the finding does not exist or on any unexpected
        error, so callers (agent tools, other use cases) can always treat the
        result as "best-effort context".
        """
        try:
            finding = await self._repo.get(finding_id)
            if finding is None:
                return []
            # Clamp k to a sane range so callers cannot ask for 0 or a huge page.
            k = max(1, min(k, 20))
            return await self._retriever.find_similar(finding, k=k)
        except Exception:
            return []
