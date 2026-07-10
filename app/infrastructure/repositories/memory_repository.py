"""SQLAlchemy implementation of the AgentMemoryStore port (adapter, layer 3).

Each method is a self-contained unit of work: it opens its own session so
callers never need to manage session lifetime. The repository follows the same
pattern as finding_repository.py.
"""
from __future__ import annotations

from sqlalchemy import select

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.domain.entities.agent_memory import AgentMemory
from app.domain.repositories.memory_repository import AgentMemoryStore


class SqlAlchemyMemoryRepository(AgentMemoryStore):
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
        """Return up to *limit* rows whose value contains *query* (ILIKE).

        Returns a list of plain dicts with keys: key, value, user_id, created_at.
        Detached from the session so callers can read them after this method returns.
        """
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
