"""Read-only walk-forward report for gap-up opens.

Run from ``services/scanner`` with the repository virtualenv.  The command
uses the currently installed Nifty 500 preset and stored daily candles; it
does not sync, tune thresholds, or write database rows.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from typing import Any

from app.core.config import ScannerSettings
from app.db.repositories import CandleRepo, WatchlistRepo
from app.db.session import session_scope
from app.scans.gap_up_momentum import scan_universe
from app.scans.types import Candle, GapUpMomentumSetup
from app.services.instrument_service import require_benchmark_key


def _candles(rows: list[Any]) -> list[Candle]:
    return [
        Candle(
            session_date=row.session_date,
            open=float(row.open),
            high=float(row.high),
            low=float(row.low),
            close=float(row.close),
            volume=float(row.volume or 0),
        )
        for row in rows
    ]


def _average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def evaluate(
    items: list[tuple[str, str, list[Candle]]],
    benchmark: list[Candle],
    *,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
    by_key = {key: {bar.session_date: bar for bar in bars} for key, _symbol, bars in items}
    market_dates = [bar.session_date for bar in benchmark]
    observations: list[dict[str, Any]] = []

    for position, signal_date in enumerate(market_dates[1:-5], start=1):
        if start and signal_date < start:
            continue
        if end and signal_date > end:
            continue
        results = scan_universe(items, benchmark, [signal_date], ScannerSettings())
        for result in results:
            if not result.matched:
                continue
            setup = result.setups[0]
            if not isinstance(setup, GapUpMomentumSetup):
                continue
            future_dates = market_dates[position + 1 : position + 6]
            future = [by_key[result.instrument_key].get(day) for day in future_dates]
            if any(bar is None for bar in future):
                continue
            complete = [bar for bar in future if bar is not None]
            reference = setup.open
            row: dict[str, Any] = {"openingGapPct": setup.opening_gap_pct}
            for sessions in (3, 5):
                window = complete[:sessions]
                row[f"mfe{sessions}"] = (max(bar.high for bar in window) / reference - 1) * 100
                row[f"mae{sessions}"] = (min(bar.low for bar in window) / reference - 1) * 100
            observations.append(row)

    count = len(observations)
    return {
        "signals": count,
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "averageOpeningGapPct": _average([row["openingGapPct"] for row in observations]),
        "averageMfe3Pct": _average([row["mfe3"] for row in observations]),
        "averageMae3Pct": _average([row["mae3"] for row in observations]),
        "averageMfe5Pct": _average([row["mfe5"] for row in observations]),
        "averageMae5Pct": _average([row["mae5"] for row in observations]),
        "target8Touch3Pct": (
            100 * sum(row["mfe3"] >= 8 for row in observations) / count if count else None
        ),
        "target8Touch5Pct": (
            100 * sum(row["mfe5"] >= 8 for row in observations) / count if count else None
        ),
        "target10Touch3Pct": (
            100 * sum(row["mfe3"] >= 10 for row in observations) / count if count else None
        ),
        "target10Touch5Pct": (
            100 * sum(row["mfe5"] >= 10 for row in observations) / count if count else None
        ),
        "limitations": [
            "Current Nifty 500 membership introduces survivorship bias.",
            "Movement is measured from the signal open; daily bars cannot prove that fill.",
            "Daily bars cannot establish intraday ordering or tradable liquidity.",
        ],
    }


def _date(value: str) -> date:
    return date.fromisoformat(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=_date, help="First signal date (YYYY-MM-DD).")
    parser.add_argument("--end", type=_date, help="Last signal date (YYYY-MM-DD).")
    args = parser.parse_args()
    with session_scope() as session:
        watchlist = WatchlistRepo(session).get_by_preset_slug("nifty500")
        if watchlist is None:
            parser.error("The seeded Nifty 500 watchlist is not installed.")
        repository = CandleRepo(session)
        benchmark = _candles(repository.load_candles(require_benchmark_key(session)))
        instruments = WatchlistRepo(session).instruments(watchlist.id)
        items = [
            (
                instrument.instrument_key,
                instrument.symbol,
                _candles(repository.load_candles(instrument.instrument_key)),
            )
            for instrument in instruments
        ]
        report = evaluate(items, benchmark, start=args.start, end=args.end)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
