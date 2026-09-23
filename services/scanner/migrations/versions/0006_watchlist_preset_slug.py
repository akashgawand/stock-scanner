"""stable preset identity

Revision ID: 0006_watchlist_preset_slug
Revises: 0005_weekly_candles
Create Date: 2026-09-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_watchlist_preset_slug"
down_revision: str | None = "0005_weekly_candles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("watchlists", sa.Column("preset_slug", sa.String(length=160), nullable=True))
    op.create_unique_constraint("uq_watchlists_preset_slug", "watchlists", ["preset_slug"])
    legacy = {
        "Nifty 100": "nifty100",
        "Nifty 500": "nifty500",
        "NSE 2000": "nse2000",
        "NSE 5000": "nse5000",
    }
    table = sa.table(
        "watchlists",
        sa.column("name", sa.String()),
        sa.column("preset_slug", sa.String()),
    )
    for name, slug in legacy.items():
        op.execute(table.update().where(table.c.name == name).values(preset_slug=slug))


def downgrade() -> None:
    op.drop_constraint("uq_watchlists_preset_slug", "watchlists", type_="unique")
    op.drop_column("watchlists", "preset_slug")
