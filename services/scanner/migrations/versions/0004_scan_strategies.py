"""persist scan strategy identity and configuration

Revision ID: 0004_scan_strategies
Revises: 0003_sync_controls
Create Date: 2026-08-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_scan_strategies"
down_revision: str | None = "0003_sync_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scan_runs",
        sa.Column(
            "strategy_id",
            sa.String(length=64),
            nullable=False,
            server_default="purple_setup",
        ),
    )
    op.add_column(
        "scan_runs",
        sa.Column("strategy_config", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("ix_scan_runs_strategy_id", "scan_runs", ["strategy_id"])
    op.add_column(
        "schedule_config",
        sa.Column(
            "strategy_id",
            sa.String(length=64),
            nullable=False,
            server_default="purple_setup",
        ),
    )


def downgrade() -> None:
    op.drop_column("schedule_config", "strategy_id")
    op.drop_index("ix_scan_runs_strategy_id", table_name="scan_runs")
    op.drop_column("scan_runs", "strategy_config")
    op.drop_column("scan_runs", "strategy_id")
