"""weekly candles and sync timeframe

Revision ID: 0005_weekly_candles
Revises: 0004_scan_strategies
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_weekly_candles"
down_revision: str | None = "0004_scan_strategies"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BIGINT_PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "weekly_candles",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("timestamp", TZ, nullable=False),
        sa.Column("open", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("high", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("low", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("close", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("volume", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("open_interest", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("fetched_at", TZ, nullable=False),
        sa.ForeignKeyConstraint(
            ["instrument_key"],
            ["instruments.instrument_key"],
            name="fk_weekly_candles_instrument_key_instruments",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_weekly_candles"),
        sa.UniqueConstraint(
            "instrument_key",
            "session_date",
            name="uq_weekly_candles_instrument_key_session_date",
        ),
    )
    op.create_index(
        "ix_weekly_candles_instrument_key",
        "weekly_candles",
        ["instrument_key"],
    )
    op.create_index(
        "ix_weekly_candles_instrument_key_session_date",
        "weekly_candles",
        ["instrument_key", "session_date"],
    )
    op.add_column(
        "sync_runs",
        sa.Column("timeframe", sa.String(length=8), nullable=False, server_default="day"),
    )


def downgrade() -> None:
    op.drop_column("sync_runs", "timeframe")
    op.drop_index("ix_weekly_candles_instrument_key_session_date", table_name="weekly_candles")
    op.drop_index("ix_weekly_candles_instrument_key", table_name="weekly_candles")
    op.drop_table("weekly_candles")
