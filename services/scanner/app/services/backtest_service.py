"""Point-in-time strategy replay over stored candles.

Every signal is produced by the same evaluator used by the live scanner. The
replay applies one deliberately uniform outcome rule so unlike strategies can
be compared: enter at the next bar's open and exit after ``holding_bars`` at
the close. It is research evidence, not an execution simulator.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from statistics import median
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ValidationError
from app.db.repositories import CandleRepo, InstrumentRepo, WatchlistRepo
from app.scans import amc
from app.scans.strategies import get_strategy, resolve_timeframe
from app.scans.types import Candle, StrategyId
from app.services.instrument_service import require_benchmark_key, resolve_universe_entries

MAX_BACKTEST_SESSIONS = 260


def run_backtest(
    session: Session,
    *,
    watchlist_id: int,
    strategy_id: str,
    start_date: date,
    end_date: date,
    holding_bars: int,
    initial_capital: float,
    settings: Settings,
) -> dict[str, Any]:
    if start_date > end_date:
        raise ValidationError("Backtest start date must be on or before the end date.")

    strategy = get_strategy(strategy_id)
    if strategy.id is StrategyId.FUNDAMENTAL_GROWTH:
        raise ValidationError(
            "Fundamental Growth Rank cannot be backtested until publication-dated "
            "fundamental history is stored."
        )
    timeframe = resolve_timeframe(strategy, None)
    entries, missing = resolve_universe_entries(session, watchlist_id=watchlist_id)
    if not entries:
        raise ValidationError("The selected watchlist has no resolved instruments.")
    if strategy.id in (
        StrategyId.RELATIVE_STRENGTH_BREAKOUT,
        StrategyId.MOMENTUM_LEADERS,
        StrategyId.ALPHA_MOMENTUM_COMPOUNDER,
        StrategyId.GAP_UP_MOMENTUM,
    ):
        equities = {
            instrument.instrument_key
            for instrument in InstrumentRepo(session).get_many([key for key, _ in entries])
            if (
                instrument.active
                and instrument.segment == "NSE_EQ"
                and instrument.instrument_type == "EQ"
                and (instrument.isin or "").upper().startswith("INE")
            )
        }
        entries = [entry for entry in entries if entry[0] in equities]

    benchmark_key = require_benchmark_key(session, settings)
    repo = CandleRepo(session, timeframe)
    benchmark = _candles(repo.load_candles(benchmark_key))
    sessions = [
        candle.session_date for candle in benchmark if start_date <= candle.session_date <= end_date
    ]
    if not sessions:
        raise ValidationError("No stored benchmark sessions exist in the selected date range.")
    if len(sessions) > MAX_BACKTEST_SESSIONS:
        raise ValidationError(
            f"A backtest may evaluate at most {MAX_BACKTEST_SESSIONS} sessions; "
            "choose a shorter date range."
        )

    histories = {key: _candles(repo.load_candles(key)) for key, _symbol in entries}
    history_dates = {
        key: [candle.session_date for candle in candles] for key, candles in histories.items()
    }
    benchmark_dates = [candle.session_date for candle in benchmark]

    secondary_histories: dict[str, list[Candle]] = {}
    secondary_dates: dict[str, list[date]] = {}
    secondary_benchmark: list[Candle] = []
    secondary_benchmark_dates: list[date] = []
    if strategy.secondary_timeframe:
        secondary_repo = CandleRepo(session, strategy.secondary_timeframe)
        secondary_benchmark = _candles(secondary_repo.load_candles(benchmark_key))
        secondary_benchmark_dates = [candle.session_date for candle in secondary_benchmark]
        secondary_histories = {
            key: _candles(secondary_repo.load_candles(key)) for key, _symbol in entries
        }
        secondary_dates = {
            key: [candle.session_date for candle in candles]
            for key, candles in secondary_histories.items()
        }

    industries = (
        _industry_memberships(session, [key for key, _symbol in entries])
        if strategy.id is StrategyId.ALPHA_MOMENTUM_COMPOUNDER
        else {}
    )
    scanner = settings.scanner
    trades: list[dict[str, Any]] = []

    for as_of in sessions:
        benchmark_at_date = benchmark[: bisect_right(benchmark_dates, as_of)]
        items = [
            (
                key,
                symbol,
                histories[key][: bisect_right(history_dates[key], as_of)],
            )
            for key, symbol in entries
        ]

        if strategy.combined_evaluator:
            secondary_items = [
                (
                    key,
                    symbol,
                    secondary_histories[key][: bisect_right(secondary_dates[key], as_of)],
                )
                for key, symbol in entries
            ]
            secondary_index = bisect_right(secondary_benchmark_dates, as_of)
            secondary_window = (
                [secondary_benchmark[secondary_index - 1].session_date] if secondary_index else []
            )
            results = strategy.combined_evaluator(
                items, secondary_items, [as_of], secondary_window, scanner
            )
        elif strategy.id is StrategyId.ALPHA_MOMENTUM_COMPOUNDER:
            results = amc.scan_universe(items, benchmark_at_date, [as_of], scanner, industries)
        else:
            results = strategy.evaluator(items, benchmark_at_date, [as_of], scanner)

        for result in results:
            if not result.matched:
                continue
            candles = histories[result.instrument_key]
            dates = history_dates[result.instrument_key]
            entry_index = bisect_right(dates, as_of)
            exit_index = entry_index + holding_bars - 1
            if entry_index >= len(candles) or exit_index >= len(candles):
                continue
            entry = candles[entry_index]
            exit_bar = candles[exit_index]
            return_pct = (exit_bar.close / entry.open - 1) * 100
            for setup in result.setups:
                if setup.date == as_of:
                    trades.append(
                        {
                            "symbol": result.symbol,
                            "instrumentKey": result.instrument_key,
                            "signalDate": as_of,
                            "entryDate": entry.session_date,
                            "exitDate": exit_bar.session_date,
                            "entryPrice": entry.open,
                            "exitPrice": exit_bar.close,
                            "returnPct": return_pct,
                            "won": return_pct > 0,
                        }
                    )

    summary, equity_curve, drawdown_curve, monthly_returns = summarize_trades(
        trades, initial_capital
    )
    benchmark_return = _benchmark_return(benchmark, sessions[0], sessions[-1])
    limitations = [
        "Signals use stored completed candles; no slippage, fees, taxes or "
        "liquidity impact is applied.",
        f"Every signal uses the same next-{timeframe}-bar open and "
        f"{holding_bars}-bar close outcome rule.",
        "The equity line uses one fixed equal allocation per signal and realized "
        "exits; it is not a position-sized portfolio simulation.",
    ]
    if strategy.requires_fundamentals:
        limitations.append(
            "Point-in-time fundamental history is unavailable, so this is the "
            "strategy's technical proxy without its current fundamental gate."
        )
    if missing:
        limitations.append(f"{len(missing)} unresolved watchlist instrument(s) were excluded.")

    return {
        "strategyId": str(strategy.id),
        "strategyName": strategy.name,
        "watchlistId": watchlist_id,
        "timeframe": timeframe,
        "startDate": sessions[0],
        "endDate": sessions[-1],
        "holdingBars": holding_bars,
        "evaluatedSessions": len(sessions),
        "evaluatedSymbols": len(entries),
        "technicalProxy": strategy.requires_fundamentals,
        "summary": {**summary, "benchmarkReturnPct": benchmark_return},
        "equityCurve": equity_curve,
        "drawdownCurve": drawdown_curve,
        "monthlyReturns": monthly_returns,
        "trades": sorted(trades, key=lambda item: (item["signalDate"], item["symbol"])),
        "limitations": limitations,
    }


def summarize_trades(
    trades: Sequence[dict[str, Any]], initial_capital: float
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    returns = [float(trade["returnPct"]) for trade in trades]
    allocation = initial_capital / len(trades) if trades else 0.0
    pnl_by_exit: dict[date, float] = defaultdict(float)
    monthly_pnl: dict[str, float] = defaultdict(float)
    for trade in trades:
        pnl = allocation * float(trade["returnPct"]) / 100
        pnl_by_exit[trade["exitDate"]] += pnl
        monthly_pnl[trade["exitDate"].strftime("%Y-%m")] += pnl

    equity = initial_capital
    peak = equity
    max_drawdown = 0.0
    equity_curve: list[dict[str, Any]] = []
    drawdown_curve: list[dict[str, Any]] = []
    for day, pnl in sorted(pnl_by_exit.items()):
        equity += pnl
        peak = max(peak, equity)
        drawdown = (equity / peak - 1) * 100 if peak else 0.0
        max_drawdown = min(max_drawdown, drawdown)
        equity_curve.append({"date": day, "value": equity})
        drawdown_curve.append({"date": day, "value": drawdown})

    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    summary = {
        "initialCapital": initial_capital,
        "endingCapital": equity,
        "totalReturnPct": (equity / initial_capital - 1) * 100,
        "signals": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "winRatePct": len(wins) / len(trades) * 100 if trades else 0.0,
        "averageReturnPct": sum(returns) / len(returns) if returns else 0.0,
        "medianReturnPct": median(returns) if returns else 0.0,
        "bestReturnPct": max(returns) if returns else 0.0,
        "worstReturnPct": min(returns) if returns else 0.0,
        "profitFactor": gross_profit / gross_loss if gross_loss else None,
        "maxDrawdownPct": max_drawdown,
    }
    monthly_returns = [
        {"month": month, "returnPct": pnl / initial_capital * 100}
        for month, pnl in sorted(monthly_pnl.items())
    ]
    return summary, equity_curve, drawdown_curve, monthly_returns


def _benchmark_return(candles: Sequence[Candle], start: date, end: date) -> float:
    selected = [candle for candle in candles if start <= candle.session_date <= end]
    return (selected[-1].close / selected[0].open - 1) * 100 if selected else 0.0


def _candles(rows: Sequence[Any]) -> list[Candle]:
    return [
        Candle(
            session_date=row.session_date,
            open=row.open,
            high=row.high,
            low=row.low,
            close=row.close,
            volume=row.volume,
        )
        for row in rows
    ]


def _industry_memberships(session: Session, instrument_keys: Sequence[str]) -> dict[str, str]:
    wanted = set(instrument_keys)
    memberships: dict[str, str] = {}
    repo = WatchlistRepo(session)
    for watchlist in repo.list_all():
        if not (watchlist.preset_slug or "").startswith("industry-"):
            continue
        industry = watchlist.name.removeprefix("Industry: ").split(" (", 1)[0]
        for key in repo.instrument_keys(watchlist.id):
            if key in wanted:
                memberships[key] = industry
    return memberships


__all__ = ["MAX_BACKTEST_SESSIONS", "run_backtest", "summarize_trades"]
