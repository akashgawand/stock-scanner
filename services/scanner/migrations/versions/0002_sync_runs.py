"""background data sync runs

Revision ID: 0002_sync_runs
Revises: 0001_initial
Create Date: 2026-08-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_sync_runs"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("watchlist_id", sa.Integer(), nullable=True),
        sa.Column("instrument_keys", JSON_TYPE, nullable=False),
        sa.Column("full", sa.Boolean(), nullable=False),
        sa.Column("symbols_requested", sa.Integer(), nullable=False),
        sa.Column("symbols_synced", sa.Integer(), nullable=False),
        sa.Column("symbols_failed", sa.Integer(), nullable=False),
        sa.Column("candles_upserted", sa.Integer(), nullable=False),
        sa.Column("failures", JSON_TYPE, nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("started_at", TZ, nullable=True),
        sa.Column("completed_at", TZ, nullable=True),
        sa.Column("heartbeat_at", TZ, nullable=True),
        sa.ForeignKeyConstraint(
            ["watchlist_id"],
            ["watchlists.id"],
            name="fk_sync_runs_watchlist_id_watchlists",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sync_runs"),
    )
    op.create_index("ix_sync_runs_watchlist_id", "sync_runs", ["watchlist_id"], unique=False)
    op.create_index(
        "ix_sync_runs_status_created_at", "sync_runs", ["status", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_sync_runs_status_created_at", table_name="sync_runs")
    op.drop_index("ix_sync_runs_watchlist_id", table_name="sync_runs")
    op.drop_table("sync_runs")
