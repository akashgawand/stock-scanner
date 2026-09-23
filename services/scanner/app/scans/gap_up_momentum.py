"""Find stocks whose latest completed session opened above the previous close."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from typing import Any

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode
from app.scans.engine import validated_candles
from app.scans.types import Candle, GapUpMomentumSetup, SymbolScanResult

CONFIG: dict[str, Any] = {
    "minimumHistorySessions": 2,
    "openingGapRule": "open > previous close",
    "rankingUniverse": "selected scan universe",
}


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    _benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
) -> list[SymbolScanResult]:
    if not sessions:
        return []
    as_of = max(sessions)
    setups: dict[str, GapUpMomentumSetup] = {}
    errors: dict[str, tuple[str, str]] = {}
    latest_dates: dict[str, date] = {}

    for key, _symbol, candles in items:
        try:
            history = validated_candles([bar for bar in candles if bar.session_date <= as_of])
        except AppError as exc:
            errors[key] = (str(exc.code), exc.message)
            continue
        latest_dates[key] = history[-1].session_date
        if len(history) < 2 or history[-1].session_date != as_of:
            errors[key] = (
                str(ErrorCode.DATA_NOT_READY),
                "Need the latest two completed stock sessions.",
            )
            continue

        previous, signal = history[-2:]
        opening_gap_pct = (signal.open / previous.close - 1) * 100
        if signal.open <= previous.close:
            errors[key] = (str(ErrorCode.NO_MATCH), "Latest open did not gap above prior close.")
            continue

        setups[key] = GapUpMomentumSetup(
            date=signal.session_date,
            rank=0,
            open=signal.open,
            prior_close=previous.close,
            opening_gap_pct=opening_gap_pct,
        )

    ranked = sorted(setups, key=lambda key: (-setups[key].opening_gap_pct, key))
    for rank, key in enumerate(ranked, start=1):
        setups[key] = replace(setups[key], rank=rank)

    return [
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=key in setups,
            setups=(setups[key],) if key in setups else (),
            diagnostic_code=(
                None if key in setups else errors.get(key, (str(ErrorCode.NO_MATCH), ""))[0]
            ),
            diagnostic_message=(
                None
                if key in setups
                else errors.get(key, ("", "No gap-up open on the latest session."))[1]
            ),
            latest_data_date=latest_dates.get(key),
            payload={"rankingUniverse": CONFIG["rankingUniverse"]},
        )
        for key, symbol, _ in items
    ]
