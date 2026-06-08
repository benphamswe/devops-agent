"""use timestamptz

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-08

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for col in ("approved_at", "created_at", "updated_at"):
        op.alter_column(
            "findings", col,
            type_=sa.DateTime(timezone=True),
            postgresql_using=f"{col} AT TIME ZONE 'UTC'",
        )


def downgrade() -> None:
    for col in ("approved_at", "created_at", "updated_at"):
        op.alter_column("findings", col, type_=sa.DateTime(timezone=False))
