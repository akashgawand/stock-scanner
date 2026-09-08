"""initial schema

Creates every table the scanner persists: the instrument master, daily candle
history, watchlists, scan runs and their per-instrument results, the encrypted
provider token store, OAuth state, the schedule singleton and the sync
key/value store.

Written to be replayable on PostgreSQL (production) and SQLite (tests):

* JSON columns render as ``JSONB`` on PostgreSQL and ``JSON`` elsewhere.
* ``BIGINT`` primary keys fall back to ``INTEGER`` on SQLite, because SQLite
  only auto-increments a column declared exactly ``INTEGER``.
* ``sa.Uuid`` renders a native ``UUID`` on PostgreSQL and ``CHAR(32)`` on SQLite.
* No server-side defaults, so both backends get an identical schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-08-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: ``JSONB`` on PostgreSQL, portable ``JSON`` everywhere else.
JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB, "postgresql")
#: ``BIGINT`` except on SQLite, where only ``INTEGER`` auto-increments.
BIGINT_PK = sa.BigInteger().with_variant(sa.Integer, "sqlite")
#: Timezone-aware timestamp (``timestamptz`` on PostgreSQL).
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    # --- instruments ------------------------------------------------------
    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("segment", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("isin", sa.String(length=32), nullable=True),
        sa.Column("instrument_type", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("raw_metadata", JSON_TYPE, nullable=False),
        sa.Column("refreshed_at", TZ, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_instruments"),
        sa.UniqueConstraint("instrument_key", name="uq_instruments_instrument_key"),
    )
    op.create_index("ix_instruments_isin", "instruments", ["isin"], unique=False)
    op.create_index("ix_instruments_symbol", "instruments", ["symbol"], unique=False)
    op.create_index(
        "ix_instruments_symbol_exchange_active",
        "instruments",
        ["symbol", "exchange", "active"],
        unique=False,
    )

    # --- watchlists -------------------------------------------------------
    op.create_table(
        "watchlists",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_watchlists"),
        sa.UniqueConstraint("name", name="uq_watchlists_name"),
    )

    # --- daily_candles ----------------------------------------------------
    op.create_table(
        "daily_candles",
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
            name="fk_daily_candles_instrument_key_instruments",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_daily_candles"),
        sa.UniqueConstraint(
            "instrument_key",
            "session_date",
            name="uq_daily_candles_instrument_key_session_date",
        ),
    )
    op.create_index(
        "ix_daily_candles_instrument_key", "daily_candles", ["instrument_key"], unique=False
    )
    op.create_index(
        "ix_daily_candles_instrument_key_session_date",
        "daily_candles",
        ["instrument_key", "session_date"],
        unique=False,
    )

    # --- watchlist_instruments -------------------------------------------
    op.create_table(
        "watchlist_instruments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("watchlist_id", sa.Integer(), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("added_at", TZ, nullable=False),
        sa.ForeignKeyConstraint(
            ["watchlist_id"],
            ["watchlists.id"],
            name="fk_watchlist_instruments_watchlist_id_watchlists",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_watchlist_instruments"),
        sa.UniqueConstraint(
            "watchlist_id",
            "instrument_key",
            name="uq_watchlist_instruments_watchlist_id_instrument_key",
        ),
    )
    op.create_index(
        "ix_watchlist_instruments_watchlist_id",
        "watchlist_instruments",
        ["watchlist_id"],
        unique=False,
    )

    # --- scan_runs --------------------------------------------------------
    op.create_table(
        "scan_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("started_at", TZ, nullable=True),
        sa.Column("completed_at", TZ, nullable=True),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("as_of_session", sa.Date(), nullable=True),
        sa.Column("sessions_checked", JSON_TYPE, nullable=False),
        sa.Column("lookback_sessions", sa.Integer(), nullable=False),
        sa.Column("comparison_bars", sa.Integer(), nullable=False),
        sa.Column("bb_period", sa.Integer(), nullable=False),
        sa.Column("bb_stddev", sa.Numeric(precision=6, scale=3), nullable=False),
        sa.Column("minimum_fast_lanes", sa.Integer(), nullable=False),
        sa.Column("symbols_requested", sa.Integer(), nullable=False),
        sa.Column("symbols_scanned", sa.Integer(), nullable=False),
        sa.Column("symbols_matched", sa.Integer(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("watchlist_id", sa.Integer(), nullable=True),
        sa.Column("heartbeat_at", TZ, nullable=True),
        sa.ForeignKeyConstraint(
            ["watchlist_id"],
            ["watchlists.id"],
            name="fk_scan_runs_watchlist_id_watchlists",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_scan_runs"),
    )
    op.create_index(
        "ix_scan_runs_status_created_at", "scan_runs", ["status", "created_at"], unique=False
    )
    op.create_index("ix_scan_runs_watchlist_id", "scan_runs", ["watchlist_id"], unique=False)
    op.create_index(
        "ix_scan_runs_watchlist_id_created_at",
        "scan_runs",
        ["watchlist_id", "created_at"],
        unique=False,
    )

    # --- scan_results -----------------------------------------------------
    op.create_table(
        "scan_results",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("scan_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("matched", sa.Boolean(), nullable=False),
        sa.Column("diagnostic_code", sa.String(length=64), nullable=True),
        sa.Column("diagnostic_message", sa.Text(), nullable=True),
        sa.Column("latest_data_date", sa.Date(), nullable=True),
        sa.Column("calculation_payload", JSON_TYPE, nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.ForeignKeyConstraint(
            ["scan_run_id"],
            ["scan_runs.id"],
            name="fk_scan_results_scan_run_id_scan_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_scan_results"),
        sa.UniqueConstraint(
            "scan_run_id",
            "instrument_key",
            name="uq_scan_results_scan_run_id_instrument_key",
        ),
    )
    op.create_index("ix_scan_results_scan_run_id", "scan_results", ["scan_run_id"], unique=False)
    op.create_index(
        "ix_scan_results_scan_run_id_matched",
        "scan_results",
        ["scan_run_id", "matched"],
        unique=False,
    )

    # --- upstox_tokens ----------------------------------------------------
    op.create_table(
        "upstox_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("upstox_user_id", sa.String(length=128), nullable=True),
        sa.Column("access_token_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("token_type", sa.String(length=32), nullable=True),
        sa.Column("expires_at", TZ, nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.Column("raw_metadata", JSON_TYPE, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_upstox_tokens"),
        sa.UniqueConstraint("provider", name="uq_upstox_tokens_provider"),
    )

    # --- oauth_states -----------------------------------------------------
    op.create_table(
        "oauth_states",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("expires_at", TZ, nullable=False),
        sa.Column("redirect_after", sa.String(length=512), nullable=True),
        sa.Column("consumed_at", TZ, nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_oauth_states"),
        sa.UniqueConstraint("state", name="uq_oauth_states_state"),
    )

    # --- schedule_config --------------------------------------------------
    op.create_table(
        "schedule_config",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("time_of_day", sa.String(length=5), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("watchlist_id", sa.Integer(), nullable=True),
        sa.Column("last_run_at", TZ, nullable=True),
        sa.Column("last_run_session", sa.Date(), nullable=True),
        sa.Column("last_run_status", sa.String(length=32), nullable=True),
        sa.Column("last_run_error_code", sa.String(length=64), nullable=True),
        sa.Column("updated_at", TZ, nullable=False),
        sa.ForeignKeyConstraint(
            ["watchlist_id"],
            ["watchlists.id"],
            name="fk_schedule_config_watchlist_id_watchlists",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_schedule_config"),
    )

    # --- provider_sync_state ----------------------------------------------
    op.create_table(
        "provider_sync_state",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value", JSON_TYPE, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_provider_sync_state"),
        sa.UniqueConstraint("key", name="uq_provider_sync_state_key"),
    )


def downgrade() -> None:
    op.drop_table("provider_sync_state")
    op.drop_table("schedule_config")
    op.drop_table("oauth_states")
    op.drop_table("upstox_tokens")
    op.drop_index("ix_scan_results_scan_run_id_matched", table_name="scan_results")
    op.drop_index("ix_scan_results_scan_run_id", table_name="scan_results")
    op.drop_table("scan_results")
    op.drop_index("ix_scan_runs_watchlist_id_created_at", table_name="scan_runs")
    op.drop_index("ix_scan_runs_watchlist_id", table_name="scan_runs")
    op.drop_index("ix_scan_runs_status_created_at", table_name="scan_runs")
    op.drop_table("scan_runs")
    op.drop_index("ix_watchlist_instruments_watchlist_id", table_name="watchlist_instruments")
    op.drop_table("watchlist_instruments")
    op.drop_index("ix_daily_candles_instrument_key_session_date", table_name="daily_candles")
    op.drop_index("ix_daily_candles_instrument_key", table_name="daily_candles")
    op.drop_table("daily_candles")
    op.drop_table("watchlists")
    op.drop_index("ix_instruments_symbol_exchange_active", table_name="instruments")
    op.drop_index("ix_instruments_symbol", table_name="instruments")
    op.drop_index("ix_instruments_isin", table_name="instruments")
    op.drop_table("instruments")
