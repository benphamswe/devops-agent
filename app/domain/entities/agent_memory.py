from __future__ import annotations

from typing import Optional

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.domain.base import Base

try:
    from pgvector.sqlalchemy import Vector as _Vector
    _PGVECTOR_AVAILABLE = True
except ImportError:
    _Vector = None
    _PGVECTOR_AVAILABLE = False


class AgentMemory(Base):
    """Cross-session episodic memory for the agent.

    Stores decisions and triage verdicts keyed by rule/finding identifiers so
    the agent can recall them in future Slack threads.
    """
    __tablename__ = "agent_memories"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    # e.g. "rule:semgrep.sql-injection" or "finding:42:verdict"
    value: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[str] = mapped_column(DateTime(timezone=True), server_default=func.now())

    if _PGVECTOR_AVAILABLE:
        embedding: Mapped[Optional[list[float]]] = mapped_column(
            _Vector(1536), nullable=True
        )
