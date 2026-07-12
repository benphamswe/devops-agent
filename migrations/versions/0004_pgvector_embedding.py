"""pgvector extension + finding embedding column (RAG)

Enables the pgvector extension and adds a nullable `embedding` column to findings
for embedding-based RAG retrieval. The dimension follows settings.embedding_dim
(default 768 for Gemini text-embedding-004). Requires a Postgres image
that ships the pgvector extension (docker-compose uses pgvector/pgvector:pg17).

See docs/adr/0004-rag-with-pgvector.md.

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-14

"""
from typing import Sequence, Union

from alembic import op

from app.shared.config import settings

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(f"ALTER TABLE findings ADD COLUMN embedding vector({settings.embedding_dim})")


def downgrade() -> None:
    op.execute("ALTER TABLE findings DROP COLUMN IF EXISTS embedding")
    # The vector extension is left installed; other objects may depend on it.
