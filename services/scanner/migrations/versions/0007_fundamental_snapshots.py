"""persist reusable fundamental snapshots

Revision ID: 0007_fundamental_snapshots
Revises: 0006_watchlist_preset_slug
Create Date: 2026-09-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_fundamental_snapshots"
down_revision: str | None = "0006_watchlist_preset_slug"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "fundamental_snapshots",
        sa.Column("isin", sa.String(length=32), nullable=False),
        sa.Column("income_statement", JSON_TYPE, nullable=False),
        sa.Column("key_ratios", JSON_TYPE, nullable=False),
        sa.Column("fetched_at", TZ, nullable=False),
        sa.PrimaryKeyConstraint("isin", name="pk_fundamental_snapshots"),
    )


def downgrade() -> None:
    op.drop_table("fundamental_snapshots")
