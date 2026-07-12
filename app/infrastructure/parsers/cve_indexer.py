"""CVE indexing service — reads SQLite CVE DB, embeds descriptions, writes to pgvector.

Run once (or on a schedule) to populate the cve_embeddings table. Designed to be
called from a CLI script or a startup task, never from the hot path.

Usage:
    python -c "
    import asyncio
    from app.infrastructure.parsers.cve_indexer import CveIndexingService
    asyncio.run(CveIndexingService().run())
    "
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from app.application.ports.ports import EmbeddingGateway
from app.infrastructure.embeddings.embedding_gateway import OpenAICompatEmbeddingGateway
from app.infrastructure.repositories.cve_embedding_repository import CveEmbeddingRepository

logger = logging.getLogger(__name__)

_DEFAULT_DB = Path("data/cve_intelligence.db")
_BATCH_SIZE = 50


class CveIndexingService:
    def __init__(
        self,
        embeddings: EmbeddingGateway | None = None,
        repo: CveEmbeddingRepository | None = None,
        db_path: Path = _DEFAULT_DB,
    ) -> None:
        if embeddings is None:
            embeddings = OpenAICompatEmbeddingGateway()
        if repo is None:
            repo = CveEmbeddingRepository()
        self._embeddings = embeddings
        self._repo = repo
        self._db_path = db_path

    async def run(self, limit: int | None = None) -> int:
        """Index CVEs from SQLite into pgvector. Returns count of rows indexed."""
        if not self._embeddings.available():
            logger.warning("CveIndexingService: embedding provider unavailable; skipping")
            return 0
        if not self._db_path.exists():
            logger.warning("CveIndexingService: CVE DB not found at %s; skipping", self._db_path)
            return 0

        rows = self._load_rows(limit)
        if not rows:
            logger.info("CveIndexingService: CVE table empty or missing")
            return 0

        indexed = 0
        for i in range(0, len(rows), _BATCH_SIZE):
            batch = rows[i : i + _BATCH_SIZE]
            for row in batch:
                cve_id, description, severity, cvss_score, affected_products = row
                text = _embedding_text(cve_id, description, affected_products)
                try:
                    vec = await self._embeddings.embed(text)
                    if not vec:
                        continue
                    await self._repo.upsert(
                        cve_id=cve_id,
                        description=description,
                        severity=severity,
                        cvss_score=cvss_score,
                        affected_products=affected_products,
                        embedding=vec,
                    )
                    indexed += 1
                except Exception:
                    logger.debug("Failed to index CVE %s", cve_id, exc_info=True)
            logger.info("CveIndexingService: indexed %d/%d", indexed, len(rows))

        logger.info("CveIndexingService: complete — %d CVEs indexed", indexed)
        return indexed

    def _load_rows(self, limit: int | None) -> list[tuple]:
        try:
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='cve_entries'"
            )
            if cursor.fetchone() is None:
                conn.close()
                return []
            q = """
                SELECT c.cve_id, c.description, c.severity, c.cvss_score,
                       GROUP_CONCAT(t.technology, ', ')
                FROM cve_entries c
                LEFT JOIN cve_technologies t ON c.cve_id = t.cve_id
                GROUP BY c.cve_id
            """
            if limit:
                q += f" LIMIT {int(limit)}"
            cursor.execute(q)
            rows = cursor.fetchall()
            conn.close()
            return rows
        except Exception:
            logger.exception("CveIndexingService: failed to load SQLite rows")
            return []


def _embedding_text(cve_id: str, description: str | None, affected: str | None) -> str:
    parts = [f"CVE: {cve_id}"]
    if description:
        parts.append(description)
    if affected:
        parts.append(f"Affected: {affected}")
    return "\n".join(parts)
