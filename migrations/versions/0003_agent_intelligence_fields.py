"""agent intelligence fields (triage / fix verification / correlation)

Adds advisory triage, fix-PR verification, and cross-finding correlation columns to
the findings table. All columns are nullable, so the migration is additive and safe
on existing rows. See docs/adr/0002-finding-schema-extension.md.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-14

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Autonomous triage (advisory metadata)
    op.add_column("findings", sa.Column("ai_triage_verdict", sa.String(32), nullable=True))
    op.add_column("findings", sa.Column("ai_triage_reason", sa.Text(), nullable=True))
    op.add_column("findings", sa.Column("triaged_at", sa.DateTime(timezone=True), nullable=True))

    # Fix-PR verification loop
    op.add_column("findings", sa.Column("fix_pr_url", sa.String(512), nullable=True))
    op.add_column("findings", sa.Column("fix_pr_branch", sa.String(256), nullable=True))
    op.add_column("findings", sa.Column("fix_status", sa.String(32), nullable=True))
    op.add_column("findings", sa.Column("fix_verified_at", sa.DateTime(timezone=True), nullable=True))

    # Cross-finding correlation
    op.add_column("findings", sa.Column("correlation_group", sa.String(64), nullable=True))
    op.create_index("ix_findings_correlation_group", "findings", ["correlation_group"])


def downgrade() -> None:
    op.drop_index("ix_findings_correlation_group", table_name="findings")
    op.drop_column("findings", "correlation_group")
    op.drop_column("findings", "fix_verified_at")
    op.drop_column("findings", "fix_status")
    op.drop_column("findings", "fix_pr_branch")
    op.drop_column("findings", "fix_pr_url")
    op.drop_column("findings", "triaged_at")
    op.drop_column("findings", "ai_triage_reason")
    op.drop_column("findings", "ai_triage_verdict")
