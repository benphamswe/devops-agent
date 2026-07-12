"""Add cve_embeddings table for pgvector CVE semantic search.

Revision ID: 0007
Revises: 781cab4dac4c
Create Date: 2026-07-11
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from app.shared.config import settings

revision = "0007"
down_revision = "781cab4dac4c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "cve_embeddings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cve_id", sa.String(64), nullable=False, unique=True, index=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(32), nullable=True),
        sa.Column("cvss_score", sa.Float(), nullable=True),
        sa.Column("affected_products", sa.Text(), nullable=True),
        sa.Column("embedding", Vector(settings.embedding_dim), nullable=True),
    )
    op.create_index(
        "ix_cve_embeddings_embedding",
        "cve_embeddings",
        ["embedding"],
        postgresql_using="ivfflat",
        postgresql_with={"lists": 50},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_cve_embeddings_embedding", table_name="cve_embeddings")
    op.drop_table("cve_embeddings")
