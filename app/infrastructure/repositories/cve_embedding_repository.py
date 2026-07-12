"""CVE embedding repository — upsert and cosine-search in the cve_embeddings table."""
from __future__ import annotations

import logging

from sqlalchemy import func, select

from app.domain.entities.cve_embedding import CveEmbedding
from app.infrastructure.databases.engine import AsyncSessionLocal

logger = logging.getLogger(__name__)


class CveEmbeddingRepository:
    async def upsert(
        self,
        cve_id: str,
        description: str | None,
        severity: str | None,
        cvss_score: float | None,
        affected_products: str | None,
        embedding: list[float],
    ) -> None:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(CveEmbedding).where(CveEmbedding.cve_id == cve_id)
            )
            row = result.scalar_one_or_none()
            if row is None:
                row = CveEmbedding(cve_id=cve_id)
                db.add(row)
            row.description = description
            row.severity = severity
            row.cvss_score = cvss_score
            row.affected_products = affected_products
            row.embedding = embedding
            await db.commit()

    async def search_similar(self, query_vec: list[float], k: int = 5) -> list[dict]:
        """Return up to k CVEs closest to query_vec by cosine distance."""
        try:
            distance = CveEmbedding.embedding.cosine_distance(query_vec).label("distance")
            q = (
                select(CveEmbedding, distance)
                .where(CveEmbedding.embedding.is_not(None))
                .order_by(distance)
                .limit(max(1, k))
            )
            async with AsyncSessionLocal() as db:
                rows = (await db.execute(q)).all()
        except Exception:
            logger.exception("CVE pgvector search failed")
            return []

        results = []
        for cve, dist in rows:
            score = max(0.0, 1.0 - float(dist)) if dist is not None else 0.0
            results.append({
                "cve_id": cve.cve_id,
                "description": cve.description or "",
                "severity": cve.severity or "",
                "cvss_score": cve.cvss_score,
                "affected_products": cve.affected_products or "",
                "score": round(score, 3),
            })
        return results

    async def count(self) -> int:
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(func.count()).select_from(CveEmbedding))
            return result.scalar_one()
