"""Adapter: CveVectorGateway backed by pgvector cve_embeddings table.

Embeds the query string on the fly, then runs a cosine-distance search.
Falls back gracefully (returns empty list) when embeddings are unavailable.
"""
from __future__ import annotations

import logging

from app.application.ports.ports import CveVectorGateway, EmbeddingGateway
from app.infrastructure.repositories.cve_embedding_repository import CveEmbeddingRepository

logger = logging.getLogger(__name__)


class PgVectorCveGateway(CveVectorGateway):
    def __init__(
        self,
        embeddings: EmbeddingGateway,
        repo: CveEmbeddingRepository | None = None,
    ) -> None:
        self._embeddings = embeddings
        self._repo = repo or CveEmbeddingRepository()

    def available(self) -> bool:
        return self._embeddings.available()

    async def search(self, query: str, k: int = 5) -> list[dict]:
        if not self.available():
            return []
        try:
            vec = await self._embeddings.embed(query)
            if not vec:
                return []
            return await self._repo.search_similar(vec, k=k)
        except Exception:
            logger.debug("PgVectorCveGateway.search failed", exc_info=True)
            return []
