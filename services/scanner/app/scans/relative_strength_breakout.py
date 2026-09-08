"""Cross-sectional daily breakout signals and a conservative, unlevered paper replay.

Ranks use only the signal date's aligned history. Replays are independent trades,
not a portfolio backtest or evidence of executable fills / profitability.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode
from app.indicators.momentum import average_true_range
from app.scans.engine import validated_candles
from app.scans.types import Candle, RelativeStrengthBreakoutSetup, SymbolScanResult

CONFIG: dict[str, Any] = {
    "smaFast": 50,
    "smaSlow": 200,
    "relativeStrengthSessions": 126,
    "topFraction": 0.2,
    "minimumEligibleUniverse": 5,
    "minimumAverageDailyTurnoverInr": 100_000_000,
    "volumeMultiple": 1.5,
    "maximumEntryAtr": 0.5,
    "stopBufferAtr": 0.25,
    "maximumStopDistancePct": 6,
    "partialTargetR": 2,
    "trailAtr": 2,
    "maximumHoldingSessions": 20,
    "accountRiskPct": 0.5,
    "positionCapitalPct": 20,
    "portfolioRiskPct": 2,
    "rankingUniverse": "eligible members of selected watchlist; use the Nifty 500 preset",
    "turnoverSemantics": "mean(previous 20 close * volume), an estimate of traded value",
    "executionSemantics": "independent gross paper replay, not actual fills",
}


def replay_trade(
    candles: Sequence[Candle],
    signal_index: int,
    atr: Sequence[float],
    breakout_level: float,
    maximum_entry: float,
    initial_stop: float,
) -> dict[str, Any]:
    """Use completed bars only; a new evening trail becomes active next session.

    Target/stop ambiguity is resolved stop-first. Target gaps fill at the target
    (conservative); stop gaps fill at the open. Quantities are applied by the UI,
    including odd lots and the one-share full exit at 2R.
    """
    result: dict[str, Any] = {
        "status": "PENDING_OPEN",
        "entryDate": None,
        "entry": None,
        "target": None,
        "activeStop": initial_stop,
        "holdingSessions": 0,
        "events": [],
    }
    future = candles[signal_index + 1 :]
    if not future:
        return result
    entry = future[0].open
    if not (
        0 < initial_stop < entry
        and breakout_level < entry <= maximum_entry
        and (entry - initial_stop) / entry <= 0.06 + 1e-12
    ):
        result["status"] = "SKIPPED_OPEN"
        return result
    target = entry + 2 * (entry - initial_stop)
    stop, highest_close, partial = initial_stop, 0.0, False
    result.update(
        status="OPEN", entryDate=future[0].session_date.isoformat(), entry=entry, target=target
    )
    events: list[dict[str, Any]] = result["events"]
    for held, bar in enumerate(future, start=1):
        # Session 21 opens after 20 completed holding sessions.
        if held > 20:
            events.append(
                {"date": bar.session_date.isoformat(), "action": "TIME_EXIT", "price": bar.open}
            )
            result["status"] = "CLOSED"
            break
        result["holdingSessions"] = held
        if bar.low <= stop:
            events.append(
                {
                    "date": bar.session_date.isoformat(),
                    "action": "STOP_EXIT",
                    "price": min(bar.open, stop),
                }
            )
            result["status"] = "CLOSED"
            break
        if not partial and bar.high >= target:
            events.append(
                {"date": bar.session_date.isoformat(), "action": "PARTIAL_2R", "price": target}
            )
            partial = True
        highest_close = max(highest_close, bar.close)
        if partial:
            stop = max(stop, highest_close - 2 * atr[signal_index + held])
        result["activeStop"] = stop
        if held == 20:
            result["status"] = "TIME_EXIT_PENDING"
    return result


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
) -> list[SymbolScanResult]:
    if not sessions:
        return []
    as_of = max(sessions)
    histories: dict[str, list[Candle]] = {}
    errors: dict[str, tuple[str, str]] = {}
    for key, _symbol, candles in items:
        try:
            histories[key] = validated_candles([c for c in candles if c.session_date <= as_of])
        except AppError as exc:
            errors[key] = (str(exc.code), exc.message)
    try:
        benchmark = validated_candles([c for c in benchmark_candles if c.session_date <= as_of])
    except AppError:
        benchmark = []
    by_date = {bar.session_date: i for i, bar in enumerate(benchmark)}
    stock_dates = {key: {c.session_date: c for c in bars} for key, bars in histories.items()}
    setups: dict[str, list[RelativeStrengthBreakoutSetup]] = {key: [] for key, _, _ in items}
    audit: dict[str, list[dict[str, Any]]] = {key: [] for key, _, _ in items}
    for day in sorted(set(sessions), reverse=True):
        b = by_date.get(day, -1)
        if b < 199:
            for key in setups:
                errors.setdefault(
                    key, (str(ErrorCode.DATA_NOT_READY), "Need 200 aligned benchmark sessions.")
                )
            continue
        market = benchmark[: b + 1]
        benchmark_return = (market[-1].close / market[-127].close - 1) * 100
        regime = market[-1].close > sum(c.close for c in market[-200:]) / 200
        eligible: list[tuple[float, str, list[Candle], float]] = []
        for key, _symbol, _raw in items:
            dates = stock_dates.get(key, {})
            required = market[-200:]
            if any(c.session_date not in dates for c in required):
                audit[key].append({"date": day.isoformat(), "reason": "missing_aligned_history"})
                errors.setdefault(
                    key,
                    (
                        str(ErrorCode.DATA_NOT_READY),
                        "Need 200 stock bars aligned with benchmark sessions.",
                    ),
                )
                continue
            bars = [dates[c.session_date] for c in market if c.session_date in dates]
            turnover = sum(c.close * c.volume for c in bars[-21:-1]) / 20
            if turnover <= CONFIG["minimumAverageDailyTurnoverInr"]:
                audit[key].append({"date": day.isoformat(), "reason": "daily_turnover"})
                continue
            strength = (bars[-1].close / bars[-127].close - 1) * 100 - benchmark_return
            eligible.append((strength, key, bars, turnover))
        # Deterministic tie break: instrument key. Never depend on batch/input order.
        eligible.sort(key=lambda item: (-item[0], item[1]))
        cutoff = math.ceil(len(eligible) * 0.2)
        for rank, (strength, key, bars, turnover) in enumerate(eligible, start=1):
            signal = bars[-1]
            sma50 = sum(c.close for c in bars[-50:]) / 50
            sma200 = sum(c.close for c in bars[-200:]) / 200
            resistance = max(c.high for c in bars[-21:-1])
            average_volume = sum(c.volume for c in bars[-21:-1]) / 20
            checks = {
                "marketTrend": regime,
                "leadership": len(eligible) >= 5 and rank <= cutoff,
                "stockTrend": signal.close > sma50 > sma200,
                "breakout": signal.close > resistance,
                "volume": signal.volume >= 1.5 * average_volume,
            }
            audit[key].append(
                {
                    "date": day.isoformat(),
                    "rank": rank,
                    "eligibleCount": len(eligible),
                    "checks": checks,
                }
            )
            if not all(checks.values()):
                continue
            # Replay must include every following market session: no next-available-bar fills.
            future_market = benchmark[b + 1 :]
            dates = stock_dates[key]
            if any(c.session_date not in dates for c in future_market):
                errors[key] = (
                    str(ErrorCode.DATA_NOT_READY),
                    "Missing a market session needed for trade replay.",
                )
                continue
            replay_bars = bars + [dates[c.session_date] for c in future_market]
            atr = average_true_range(
                pd.Series([c.high for c in replay_bars]),
                pd.Series([c.low for c in replay_bars]),
                pd.Series([c.close for c in replay_bars]),
            ).tolist()
            signal_atr = atr[len(bars) - 1]
            stop = signal.low - 0.25 * signal_atr
            maximum_entry = min(signal.close + 0.5 * signal_atr, stop / 0.94)
            if not (
                math.isfinite(signal_atr)
                and signal_atr > 0
                and 0 < stop < maximum_entry
                and maximum_entry > resistance
            ):
                audit[key][-1]["riskRejected"] = True
                continue
            setups[key].append(
                RelativeStrengthBreakoutSetup(
                    date=day,
                    close=signal.close,
                    breakout_level=resistance,
                    maximum_entry=maximum_entry,
                    initial_stop=stop,
                    atr14=signal_atr,
                    sma50=sma50,
                    sma200=sma200,
                    relative_strength_pct=strength,
                    rank=rank,
                    eligible_count=len(eligible),
                    average_daily_turnover=turnover,
                    volume_ratio=signal.volume / average_volume,
                    replay=replay_trade(
                        replay_bars, len(bars) - 1, atr, resistance, maximum_entry, stop
                    ),
                )
            )
    return [
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=bool(setups[key]),
            setups=tuple(setups[key]),
            diagnostic_code=None
            if setups[key]
            else errors.get(key, (str(ErrorCode.NO_MATCH), ""))[0],
            diagnostic_message=None
            if setups[key]
            else errors.get(key, ("", "No qualifying relative-strength breakout."))[1],
            latest_data_date=histories[key][-1].session_date if key in histories else None,
            payload={"evaluations": audit[key], "rankingUniverse": CONFIG["rankingUniverse"]},
        )
        for key, symbol, _ in items
    ]
