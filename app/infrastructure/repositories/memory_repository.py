"""SQLAlchemy implementation of the AgentMemoryStore port (adapter, layer 3).

Each method is a self-contained unit of work: it opens its own session so
callers never need to manage session lifetime. The repository follows the same
pattern as finding_repository.py.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy import text as _text

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.domain.entities.agent_memory import AgentMemory


class SqlAlchemyMemoryRepository:
    async def save(self, key: str, value: str, user_id: str, thread_id: str) -> None:
        """Insert a new episodic memory row."""
        async with AsyncSessionLocal() as db:
            entry = AgentMemory(
                key=key,
                value=value,
                user_id=user_id,
                thread_id=thread_id,
            )
            db.add(entry)
            await db.commit()

    async def search(self, query: str, limit: int = 5) -> list[dict]:
        """Return up to limit rows matching query.

        Uses cosine similarity via pgvector when an embedding provider is
        configured and available; otherwise falls back to ILIKE substring match.
        """
        try:
            # Deferred import: kept inside the method to avoid a heavy import at
            # module load time; this is the accepted pattern for optional deps.
            from app.infrastructure.embeddings.embedding_gateway import (
                OpenAICompatEmbeddingGateway,
            )
            gw = OpenAICompatEmbeddingGateway()
            if gw.available():
                return await self.vector_search(query, limit=limit)
        except Exception:
            pass
        return await self._ilike_search(query, limit=limit)

    async def _ilike_search(self, query: str, limit: int = 5) -> list[dict]:
        """Substring match on the value column (ILIKE fallback)."""
        async with AsyncSessionLocal() as db:
            q = (
                select(AgentMemory)
                .where(AgentMemory.value.ilike(f"%{query}%"))
                .order_by(AgentMemory.created_at.desc())
                .limit(limit)
            )
            rows = list((await db.execute(q)).scalars().all())
            return [
                {
                    "key": r.key,
                    "value": r.value,
                    "user_id": r.user_id,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    async def get_by_key(self, key: str, user_id: str) -> dict | None:
        """Return the most recent memory row for an exact key+user_id, or None."""
        async with AsyncSessionLocal() as db:
            q = (
                select(AgentMemory)
                .where(AgentMemory.key == key, AgentMemory.user_id == user_id)
                .order_by(AgentMemory.created_at.desc())
                .limit(1)
            )
            row = (await db.execute(q)).scalars().first()
            if row is None:
                return None
            return {
                "key": row.key,
                "value": row.value,
                "user_id": row.user_id,
                "created_at": row.created_at,
            }

    async def vector_search(
        self, query: str, limit: int = 5, min_score: float = 0.6
    ) -> list[dict]:
        """Cosine similarity search over stored memory embeddings.

        Embeds query on the fly, queries agent_memories via pgvector, and
        filters results below min_score (cosine similarity). Falls back to an
        empty list if embedding fails rather than raising.
        """
        from app.infrastructure.embeddings.embedding_gateway import (
            OpenAICompatEmbeddingGateway,
        )
        gw = OpenAICompatEmbeddingGateway()
        vecs = await gw.embed(query)
        if not vecs:
            return []
        q_vec = vecs if isinstance(vecs[0], float) else vecs[0]
        async with AsyncSessionLocal() as db:
            # cosine distance: 1 - cosine_similarity; lower distance = more similar
            rows = (
                await db.execute(
                    _text(
                        "SELECT key, value, user_id, created_at, "
                        "1 - (embedding <=> cast(:vec AS vector)) AS score "
                        "FROM agent_memories "
                        "WHERE embedding IS NOT NULL "
                        "ORDER BY embedding <=> cast(:vec AS vector) "
                        "LIMIT :limit"
                    ),
                    {"vec": str(list(q_vec)), "limit": limit},
                )
            ).fetchall()
            return [
                {
                    "key": r.key,
                    "value": r.value,
                    "user_id": r.user_id,
                    "created_at": r.created_at,
                }
                for r in rows
                if r.score >= min_score
            ]
