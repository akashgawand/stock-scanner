"""sync throttling and cancellation state

Revision ID: 0003_sync_controls
Revises: 0002_sync_runs
Create Date: 2026-08-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_sync_controls"
down_revision: str | None = "0002_sync_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sync_runs", sa.Column("rate_limited_until", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("sync_runs", "rate_limited_until")
