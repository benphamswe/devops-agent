"""Drop stale indexes on findings (severity, status, github_run_id)

These three indexes were created in 0001 but the entity model removed
index=True on those columns (low-cardinality / not in hot query paths).
Autogenerate detects them as "removed_index" — this migration makes the
DB match the model.

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-28

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_findings_severity", table_name="findings", if_exists=True)
    op.drop_index("ix_findings_status", table_name="findings", if_exists=True)
    op.drop_index("ix_findings_github_run_id", table_name="findings", if_exists=True)


def downgrade() -> None:
    op.create_index("ix_findings_github_run_id", "findings", ["github_run_id"])
    op.create_index("ix_findings_status", "findings", ["status"])
    op.create_index("ix_findings_severity", "findings", ["severity"])
