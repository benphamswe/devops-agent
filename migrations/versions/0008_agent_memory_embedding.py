"""Add pgvector embedding column to agent_memories for semantic recall

Adds a nullable vector(1536) column and an IVFFlat cosine index so
SqlAlchemyMemoryRepository.vector_search() can retrieve episodic memories
by semantic similarity instead of plain ILIKE substring match.

Requires pg_vector extension to already be enabled (done in 0004).

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-11

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "agent_memories",
        sa.Column("embedding", sa.Text(), nullable=True),
    )
    # IVFFlat index for cosine similarity — requires at least 100 rows to build.
    # Created with IF NOT EXISTS so re-running is safe.
    op.execute(
        "ALTER TABLE agent_memories "
        "ALTER COLUMN embedding TYPE vector(1536) "
        "USING embedding::vector(1536)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_memories_embedding "
        "ON agent_memories USING ivfflat (embedding vector_cosine_ops) "
        "WITH (lists = 100)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_agent_memories_embedding")
    op.drop_column("agent_memories", "embedding")
