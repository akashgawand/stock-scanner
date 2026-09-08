"""Scan routes end to end: the real engine, over a real database."""

from __future__ import annotations

import math
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from app.core.errors import ErrorCode, ProviderError
from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    ShareHolding,
)
from app.db.repositories import CandleRepo, InstrumentRepo, ScanRepo
from app.scans.types import Candle
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    FakeProvider,
    benchmark_series,
    instrument_record,
    matching_stock,
    quiet_stock,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    to_normalized,
    trading_dates,
)

ACME_KEY = "NSE_EQ|ACME"
BETA_KEY = "NSE_EQ|BETA"

#: Enough bars for EMA 800 plus the 248-bar comparison window.
FULL_HISTORY = 1100

#: Just over the EMA 800 requirement - used where many symbols are needed and
#: the comparison window is shortened with an override.
SHORT_HISTORY = 810


def _seed_scannable_universe(db: Session) -> list[date]:
    """ACME (a qualifying setup on the newest session), BETA (nothing), Nifty."""
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    dates = trading_dates(FULL_HISTORY)
    seed_candles(db, ACME_KEY, "ACME", matching_stock(dates))
    seed_candles(db, BETA_KEY, "BETA", quiet_stock(dates))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    return dates


def _watchlist(client: TestClient, symbols: list[str], name: str = "Core") -> int:
    return int(
        client.post("/api/v1/watchlists", json={"name": name, "symbols": symbols}).json()["id"]
    )


# --------------------------------------------------------------------------- #
# happy path
# --------------------------------------------------------------------------- #
def test_scan_finds_the_expected_match_and_can_be_read_back(
    client: TestClient, db: Session
) -> None:
    dates = _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME", "BETA"])

    response = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert body["source"] == "UPSTOX"
    assert body["strategyId"] == "purple_setup"
    assert body["asOfSession"] == dates[-1].isoformat()
    assert body["sessionsChecked"] == [day.isoformat() for day in reversed(dates[-3:])]
    assert body["summary"] == {"requested": 2, "scanned": 2, "matched": 1, "invalid": 0}
    assert [match["symbol"] for match in body["matches"]] == ["ACME"]
    assert body["watchlistName"] == "Core"
    assert body["errorSummary"] is None

    setup = body["matches"][0]["setups"][0]
    assert setup["date"] == dates[-1].isoformat()
    assert setup["bearish"] is True
    assert setup["fastCount"] >= 2
    assert setup["ema200Distance"] > 0
    assert setup["ema800Distance"] > 0
    assert setup["alpha"] > 0
    assert setup["stockReturn"] > setup["niftyReturn"]
    assert len(setup["lanes"]) == 3
    assert all(lane["outside"] for lane in setup["outsideLanes"])

    # Reading the stored scan reproduces it exactly.
    reread = client.get(f"/api/v1/scans/{body['id']}").json()
    assert reread["matches"] == body["matches"]
    assert reread["status"] == "COMPLETED"

    latest = client.get("/api/v1/scans/latest").json()
    assert latest["id"] == body["id"]

    history = client.get("/api/v1/scans").json()["scans"]
    assert len(history) == 1
    assert history[0]["symbolsMatched"] == 1
    assert history[0]["watchlistName"] == "Core"
    assert history[0]["strategyId"] == "purple_setup"


def test_golden_cross_strategy_is_persisted_and_returned(client: TestClient, db: Session) -> None:
    dates = trading_dates(213)
    closes = [200 - index * 0.5 for index in range(200)] + [300.0] * 13
    candles = [
        Candle(
            session_date=session_date,
            open=close,
            high=close + 1,
            low=close - 1,
            close=close,
            volume=1000,
        )
        for session_date, close in zip(dates, closes, strict=True)
    ]
    seed_instruments(db, [instrument_record("CROSS"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|CROSS", "CROSS", candles)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["CROSS"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_golden_cross",
            "sync": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["strategyId"] == "ema_golden_cross"
    assert body["strategyName"] == "SMA golden cross"
    assert body["settings"]["averageType"] == "SMA"
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["previousFastEmaValue"] <= setup["previousSlowEmaValue"]
    assert setup["fastEmaValue"] > setup["slowEmaValue"]

    reread = client.get(f"/api/v1/scans/{body['id']}").json()
    assert reread["matches"] == body["matches"]
    history_item = client.get("/api/v1/scans").json()["scans"][0]
    assert history_item["strategyId"] == "ema_golden_cross"


def test_golden_cross_accepts_and_persists_custom_sma_periods(
    client: TestClient, db: Session
) -> None:
    dates = trading_dates(80)
    closes = [200 - index for index in range(30)] + [300.0] * 50
    candles = [
        Candle(
            session_date=session_date,
            open=close,
            high=close + 1,
            low=close - 1,
            close=close,
            volume=1000,
        )
        for session_date, close in zip(dates, closes, strict=True)
    ]
    seed_instruments(db, [instrument_record("CUSTOM"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|CUSTOM", "CUSTOM", candles)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["CUSTOM"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_golden_cross",
            "fastEma": 10,
            "slowEma": 30,
            "lookbackSessions": 30,
            "sync": False,
        },
    ).json()

    assert body["settings"]["fastEma"] == 10
    assert body["settings"]["slowEma"] == 30
    stored = ScanRepo(db).get_run(UUID(body["id"]))
    assert stored is not None
    assert stored.strategy_config["fastEma"] == 10
    assert stored.strategy_config["slowEma"] == 30
    assert stored.strategy_config["averageType"] == "SMA"


def test_golden_cross_rejects_fast_ema_that_is_not_lower(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    watchlist_id = _watchlist(client, ["ACME"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_golden_cross",
            "fastEma": 200,
            "slowEma": 50,
            "sync": False,
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"] == {"fastEma": 200, "slowEma": 50}


#: Bars of flat price after the trend reverses. Short enough that the crossover
#: it produces lands inside the lookback window the tests ask for.
_REVERSAL_TAIL = 20


def _crossover_candles(dates: list[date], *, rising: bool = False) -> list[Candle]:
    """A trend that reverses ``_REVERSAL_TAIL`` bars from the end.

    ``rising=False`` falls and then jumps, so the fast EMA cuts *up* through
    the slow one; ``rising=True`` is the mirror image for a downward cross.
    """
    trend = len(dates) - _REVERSAL_TAIL
    if rising:
        closes = [100.0 + index for index in range(trend)] + [20.0] * _REVERSAL_TAIL
    else:
        closes = [200.0 - index for index in range(trend)] + [300.0] * _REVERSAL_TAIL
    return [
        Candle(
            session_date=session_date,
            open=close,
            high=close + 1,
            low=close - 1,
            close=close,
            volume=1000,
        )
        for session_date, close in zip(dates, closes, strict=True)
    ]


def test_ema_crossover_runs_on_daily_candles_with_any_ema_lengths(
    client: TestClient, db: Session
) -> None:
    dates = trading_dates(80)
    seed_instruments(db, [instrument_record("CROSS"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|CROSS", "CROSS", _crossover_candles(dates))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["CROSS"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_crossover",
            "fastEma": 7,
            "slowEma": 21,
            "lookbackSessions": 30,
            "sync": False,
        },
    ).json()

    assert body["strategyId"] == "ema_crossover"
    assert body["strategyName"] == "EMA crossover"
    assert body["timeframe"] == "day"
    assert body["settings"]["averageType"] == "EMA"
    assert body["settings"]["crossDirection"] == "above"
    assert body["settings"]["fastEma"] == 7
    assert body["settings"]["slowEma"] == 21
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["fastLength"] == 7
    assert setup["slowLength"] == 21
    assert setup["direction"] == "above"
    assert setup["previousFastValue"] <= setup["previousSlowValue"]
    assert setup["fastValue"] > setup["slowValue"]
    assert setup["separationPct"] > 0

    stored = ScanRepo(db).get_run(UUID(body["id"]))
    assert stored is not None
    assert stored.strategy_config["timeframe"] == "day"
    assert stored.strategy_config["crossDirection"] == "above"
    # A re-read must reproduce the run exactly, from the persisted payload.
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]


def test_ema_crossover_reads_weekly_rows_when_the_weekly_timeframe_is_asked_for(
    client: TestClient, db: Session
) -> None:
    end = date.today() - timedelta(days=date.today().weekday() + 14)
    weeks = [end - timedelta(weeks=59 - position) for position in range(60)]
    candles = _crossover_candles(weeks)

    seed_instruments(db, [instrument_record("WCROSS"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    CandleRepo(db, "week").upsert_many(to_normalized("NSE_EQ|WCROSS", "WCROSS", candles))
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, candles))
    db.commit()
    watchlist_id = _watchlist(client, ["WCROSS"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_crossover",
            "timeframe": "week",
            "fastEma": 5,
            "slowEma": 20,
            "lookbackSessions": 25,
            "sync": False,
        },
    ).json()

    assert body["timeframe"] == "week"
    # Only weekly candles were seeded, so a match proves the weekly table was read.
    assert body["summary"]["matched"] == 1
    assert body["sessionsChecked"][0] == weeks[-1].isoformat()
    stored = ScanRepo(db).get_run(UUID(body["id"]))
    assert stored is not None
    assert stored.strategy_config["timeframe"] == "week"


def test_ema_crossover_below_direction_finds_the_downward_cross(
    client: TestClient, db: Session
) -> None:
    dates = trading_dates(80)
    candles = _crossover_candles(dates, rising=True)
    seed_instruments(db, [instrument_record("FALL"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|FALL", "FALL", candles)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["FALL"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "ema_crossover",
            "crossDirection": "below",
            "fastEma": 7,
            "slowEma": 21,
            "lookbackSessions": 30,
            "sync": False,
        },
    ).json()

    assert body["settings"]["crossDirection"] == "below"
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["direction"] == "below"
    assert setup["fastValue"] < setup["slowValue"]
    assert setup["separationPct"] < 0


def test_a_single_timeframe_strategy_refuses_a_timeframe_it_is_not_defined_on(
    client: TestClient, db: Session
) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    watchlist_id = _watchlist(client, ["ACME"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "purple_setup",
            "timeframe": "week",
            "sync": False,
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["strategyId"] == "purple_setup"


def test_daily_ema_pullback_returns_entry_and_risk_levels(client: TestClient, db: Session) -> None:
    dates = trading_dates(221)
    closes = [100.0 + index * 0.2 for index in range(200)] + [140.0] * 20
    candles = [
        Candle(
            session_date=session_date,
            open=close,
            high=close + 1.0,
            low=close - 1.0,
            close=close,
            volume=1000,
        )
        for session_date, close in zip(dates[:-1], closes, strict=True)
    ]
    signal = candles[-1]
    candles[-1] = Candle(
        session_date=signal.session_date,
        open=139.0,
        high=141.0,
        low=130.0,
        close=140.0,
        volume=1000,
    )
    candles.append(
        Candle(
            session_date=dates[-1],
            open=142.0,
            high=144.0,
            low=141.0,
            close=143.0,
            volume=1000,
        )
    )
    seed_instruments(db, [instrument_record("PULLBACK"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|PULLBACK", "PULLBACK", candles)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["PULLBACK"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "daily_ema_pullback",
            "sync": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["strategyName"] == "Daily EMA pullback"
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["date"] == dates[-2].isoformat()
    assert setup["entryDate"] == dates[-1].isoformat()
    assert setup["entry"] == 142.0
    assert setup["stopLoss"] == pytest.approx(142.0 - setup["atr14"])
    assert setup["takeProfit"] == pytest.approx(142.0 + 2 * setup["atr14"])


def test_breakout_confirmed_returns_volume_evidence_and_next_open(
    client: TestClient, db: Session
) -> None:
    dates = trading_dates(221)
    closes = [100.0 + i * 0.12 + (-1) ** i * 0.8 for i in range(200)]
    closes += [124.0 + i * 0.05 + (-1) ** i * 0.1 for i in range(19)] + [125.6]
    candles = [
        Candle(
            session_date=session_date,
            open=close,
            high=close + (2.0 if i < 200 else 0.4),
            low=close - (2.0 if i < 200 else 0.4),
            close=close,
            volume=1600.0 if i == len(closes) - 1 else 1000.0,
        )
        for i, (session_date, close) in enumerate(zip(dates[:-1], closes, strict=True))
    ]
    candles.append(
        Candle(
            session_date=dates[-1],
            open=126.0,
            high=127.0,
            low=125.0,
            close=126.5,
            volume=1000.0,
        )
    )
    seed_instruments(db, [instrument_record("BREAKOUT"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|BREAKOUT", "BREAKOUT", candles)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, ["BREAKOUT"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "breakout_confirmed",
            "sync": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["strategyName"] == "Breakout Confirmed"
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["close"] > setup["resistance20"]
    assert setup["volumeRatio"] == pytest.approx(1.6)
    assert setup["entry"] == 126.0
    assert setup["stopLoss"] == pytest.approx(setup["low"] - setup["atr14"])
    risk = setup["entry"] - setup["stopLoss"]
    assert setup["takeProfit"] == pytest.approx(setup["entry"] + 2 * risk)


def test_weekly_trendline_breakout_reads_weekly_rows_and_returns_line_evidence(
    client: TestClient, db: Session
) -> None:
    end = date.today() - timedelta(days=date.today().weekday() + 14)
    dates = [end - timedelta(weeks=35 - position) for position in range(36)]
    candles: list[Candle] = []
    for position, session_date in enumerate(dates):
        line = 150.0 - position
        high = line if position in {5, 15, 25} else line - 5.0
        close = line - 10.0
        candles.append(Candle(session_date, close - 1.0, high, close - 2.0, close, 1000.0))
    candles[-1] = Candle(dates[-1], 112.0, 120.0, 110.0, 118.0, 1500.0)

    seed_instruments(db, [instrument_record("WEEKLY"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    CandleRepo(db, "week").upsert_many(to_normalized("NSE_EQ|WEEKLY", "WEEKLY", candles))
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, candles))
    db.commit()
    watchlist_id = _watchlist(client, ["WEEKLY"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "weekly_trendline_breakout",
            "sync": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["timeframe"] == "week"
    assert body["sessionsChecked"] == [day.isoformat() for day in reversed(dates[-3:])]
    setup = body["matches"][0]["setups"][0]
    assert setup["touchCount"] == 3
    assert setup["trendlineValue"] == pytest.approx(115.0)
    assert setup["slopePerWeek"] == pytest.approx(-1.0)
    assert setup["entry"] is None
    assert setup["stopLoss"] == 110.0


def test_swing_confluence_reads_both_candle_tables_and_round_trips_contract(
    client: TestClient, db: Session
) -> None:
    daily_dates = trading_dates(260)
    daily = []
    for index, session_date in enumerate(daily_dates):
        close = 100.0 + index * 0.2 + (0.3 if index % 2 else -0.3)
        daily.append(Candle(session_date, close - 0.1, close + 0.4, close - 0.4, close, 200_000))
    resistance = max(candle.high for candle in daily[-21:-1])
    daily[-1] = Candle(
        daily_dates[-1],
        resistance - 0.4,
        resistance + 0.31,
        resistance - 0.99,
        resistance + 0.01,
        400_000,
    )
    weekly_dates = [date(2020, 1, 6) + timedelta(weeks=index) for index in range(60)]
    weekly = [
        Candle(day, 99.9 + index, 100.4 + index, 99.6 + index, 100.0 + index, 200_000)
        for index, day in enumerate(weekly_dates)
    ]

    seed_instruments(
        db,
        [instrument_record("CONFLUENCE"), instrument_record("NOWEEK"), BENCHMARK_RECORD],
    )
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|CONFLUENCE", "CONFLUENCE", daily)
    seed_candles(db, "NSE_EQ|NOWEEK", "NOWEEK", daily)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(daily_dates))
    CandleRepo(db, "week").upsert_many(to_normalized("NSE_EQ|CONFLUENCE", "CONFLUENCE", weekly))
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, weekly))
    db.commit()
    watchlist_id = _watchlist(client, ["CONFLUENCE", "NOWEEK"])

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "swing_confluence",
            "sync": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["strategyId"] == "swing_confluence"
    assert len(body["sessionsChecked"]) == 2
    assert body["summary"]["matched"] == 1
    assert any(
        item["symbol"] == "NOWEEK" and item["code"] == "NO_WEEKLY_DATA"
        for item in body["diagnostics"]
    )
    setup = body["matches"][0]["setups"][0]
    assert setup["setupType"] == "BREAKOUT"
    assert setup["entrySemantics"] == "planned_at_latest_completed_close"
    assert setup["riskReward"] >= 1.8
    assert 0 <= setup["score"] <= 100
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]


def test_champion_fundamental_strategies_filter_and_persist_evidence(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    daily_dates = trading_dates(260)
    daily = []
    for index, session_date in enumerate(daily_dates):
        close = 100.0 + index * 0.2 + (0.3 if index % 2 else -0.3)
        daily.append(Candle(session_date, close - 0.1, close + 0.4, close - 0.4, close, 200_000))
    resistance = max(candle.high for candle in daily[-21:-1])
    daily[-1] = Candle(
        daily_dates[-1],
        resistance - 0.4,
        resistance + 0.31,
        resistance - 0.99,
        resistance + 0.01,
        400_000,
    )
    weekly_dates = [date(2020, 1, 6) + timedelta(weeks=index) for index in range(60)]
    weekly = [
        Candle(day, 99.9 + index, 100.4 + index, 99.6 + index, 100.0 + index, 200_000)
        for index, day in enumerate(weekly_dates)
    ]
    # VCP requires drying volume before the breakout, not just positive money flow.
    for i in range(len(daily) - 6, len(daily) - 1):
        c = daily[i]
        daily[i] = Candle(c.session_date, c.open, c.high, c.low, c.close, 150_000)
    isin = "INE001A01001"
    seed_instruments(db, [instrument_record("CHAMPION", isin=isin), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, "NSE_EQ|CHAMPION", "CHAMPION", daily)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(daily_dates))
    CandleRepo(db, "week").upsert_many(to_normalized("NSE_EQ|CHAMPION", "CHAMPION", weekly))
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, weekly))
    db.commit()
    watchlist_id = _watchlist(client, ["CHAMPION"])

    fake_provider.income_statements[isin] = CompanyIncome(
        revenue=(FundamentalHistoryPoint("Jun 2026", 120, 10),),
        net_profit=(FundamentalHistoryPoint("Jun 2026", 20, 8),),
    )
    fake_provider.share_holdings[isin] = tuple(
        ShareHolding(
            category,
            (
                FundamentalHistoryPoint("Jun 2026", 10),
                FundamentalHistoryPoint("Mar 2026", 9),
            ),
        )
        for category in ("fii", "other_dii", "mutual_funds")
    )
    fake_provider.key_ratios[isin] = (
        KeyRatio("ROE", 18, 16),
        KeyRatio("ROCE", 12, 14),
    )

    minervini = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist_id, "strategyId": "minervini_vcp", "sync": False},
    ).json()
    law = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist_id, "strategyId": "j_law_confluence", "sync": False},
    ).json()
    fake_provider.fundamental_failure = ProviderError(
        "Reconnect Upstox.",
        code=ErrorCode.UPSTOX_AUTH_EXPIRED,
        status_code=401,
    )
    expired = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist_id, "strategyId": "minervini_vcp", "sync": False},
    )
    fake_provider.fundamental_failure = None
    instrument = InstrumentRepo(db).get("NSE_EQ|CHAMPION")
    assert instrument is not None
    instrument.isin = None
    db.commit()
    unavailable = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist_id, "strategyId": "minervini_vcp", "sync": False},
    ).json()

    assert minervini["summary"]["matched"] == 1
    assert minervini["matches"][0]["fundamentals"]["playbookId"] == "minervini"
    assert all(check["passed"] for check in minervini["matches"][0]["fundamentals"]["checks"])
    assert law["summary"]["matched"] == 0
    assert any(
        item["code"] == "NO_MATCH" and "ROCE" in item["message"] for item in law["diagnostics"]
    )
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "UPSTOX_AUTH_EXPIRED"
    assert unavailable["status"] == "FAILED"
    assert unavailable["diagnostics"][0]["code"] == "FUNDAMENTALS_UNAVAILABLE"
    stored = client.get(f"/api/v1/scans/{minervini['id']}").json()
    assert stored["matches"][0]["fundamentals"] == minervini["matches"][0]["fundamentals"]


def test_a_match_persists_the_values_it_was_decided_on(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME"])

    scan_id = client.post(
        "/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False}
    ).json()["id"]

    rows = {row.symbol: row for row in ScanRepo(db).results_for(UUID(scan_id))}
    payload = rows["ACME"].calculation_payload
    assert rows["ACME"].matched is True
    assert payload["setups"], "every matched setup must be persisted"
    setup = payload["setups"][0]
    assert {lane["ema"] for lane in setup["lanes"]} == {10, 20, 50}
    for lane in setup["lanes"]:
        assert {"distance", "basis", "upperBand", "lowerBand", "outside"} <= set(lane)
    assert setup["stockAnchorClose"] > 0
    assert setup["niftyAnchorClose"] > 0
    assert payload["sessions"], "every evaluated session must be persisted"
    assert payload["comparisonBars"] == 248


def test_scan_overrides_are_recorded_and_used(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "sync": False,
            "lookbackSessions": 1,
            "bbPeriod": 200,
            "bbStdDev": 2.5,
            "minimumFastLanes": 3,
        },
    ).json()

    assert body["settings"]["lookbackSessions"] == 1
    assert body["settings"]["bbPeriod"] == 200
    assert body["settings"]["bbStdDev"] == 2.5
    assert body["settings"]["minimumFastLanes"] == 3
    assert len(body["sessionsChecked"]) == 1


# --------------------------------------------------------------------------- #
# partial results
# --------------------------------------------------------------------------- #
def test_a_failed_provider_fetch_makes_the_scan_partial(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME", "BETA"])
    fake_provider.failures = {
        BETA_KEY: ProviderError(
            "Upstox was unavailable and retries were exhausted.",
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            retryable=True,
        )
    }

    body = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": True}).json()

    assert body["status"] == "PARTIAL"
    assert [match["symbol"] for match in body["matches"]] == ["ACME"]
    assert body["summary"]["scanned"] == 1
    assert body["summary"]["invalid"] == 1
    codes = {(item["symbol"], item["code"]) for item in body["diagnostics"]}
    assert ("BETA", "PROVIDER_UNAVAILABLE") in codes
    assert body["errorSummary"]
    assert "PROVIDER_UNAVAILABLE" in body["errorSummary"]


def test_an_unknown_instrument_key_becomes_a_diagnostic(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)

    body = client.post(
        "/api/v1/scans",
        json={"instrumentKeys": [ACME_KEY, "NSE_EQ|GHOST"], "sync": False},
    ).json()

    assert body["status"] == "PARTIAL"
    assert [match["symbol"] for match in body["matches"]] == ["ACME"]
    assert any(
        item["code"] == "INSTRUMENT_NOT_FOUND" and item["symbol"] == "NSE_EQ|GHOST"
        for item in body["diagnostics"]
    )


def test_a_symbol_without_history_is_a_diagnostic_not_a_silent_omission(
    client: TestClient, db: Session
) -> None:
    _seed_scannable_universe(db)
    seed_instruments(db, [instrument_record("NEWCO")])
    watchlist_id = _watchlist(client, ["ACME", "NEWCO"])

    body = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False}).json()

    assert body["status"] == "PARTIAL"
    diagnostics = {item["symbol"]: item["code"] for item in body["diagnostics"]}
    assert diagnostics["NEWCO"] == "NO_DATA"


# --------------------------------------------------------------------------- #
# concurrency
# --------------------------------------------------------------------------- #
def test_a_second_scan_for_the_same_watchlist_is_refused(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME"])
    ScanRepo(db).create_run(
        source="UPSTOX", watchlist_id=watchlist_id, settings_snapshot={"symbols_requested": 1}
    )
    db.commit()

    response = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False})

    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "SCAN_ALREADY_RUNNING"
    assert body["error"]["details"]["watchlistId"] == watchlist_id


def test_a_stale_run_is_reaped_so_it_cannot_block_forever(client: TestClient, db: Session) -> None:
    from datetime import UTC, datetime, timedelta

    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, ["ACME"])
    run = ScanRepo(db).create_run(source="UPSTOX", watchlist_id=watchlist_id, settings_snapshot={})
    run.created_at = datetime.now(UTC) - timedelta(hours=6)
    run.heartbeat_at = datetime.now(UTC) - timedelta(hours=6)
    db.commit()

    reaped = ScanRepo(db).reap_stale_runs(60)
    db.commit()
    response = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False})

    assert reaped == 1
    assert response.status_code == 200


# --------------------------------------------------------------------------- #
# large universes
# --------------------------------------------------------------------------- #
def test_a_large_universe_is_accepted_and_polled_to_completion(
    client: TestClient, db: Session
) -> None:
    symbols = [f"SYM{n:02d}" for n in range(26)]
    seed_instruments(db, [instrument_record(symbol) for symbol in symbols] + [BENCHMARK_RECORD])
    seed_benchmark_state(db)
    dates = trading_dates(SHORT_HISTORY)
    series = quiet_stock(dates)
    for symbol in symbols:
        seed_candles(db, f"NSE_EQ|{symbol}", symbol, series)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist_id = _watchlist(client, symbols, name="Wide")

    accepted = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist_id, "sync": False, "comparisonBars": 10},
    )

    assert accepted.status_code == 202
    body = accepted.json()
    assert body["status"] in {"PENDING", "RUNNING"}
    assert body["pollUrl"] == f"/api/v1/scans/{body['id']}"

    polled = client.get(body["pollUrl"]).json()
    assert polled["status"] == "COMPLETED"
    assert polled["summary"]["requested"] == 26
    assert polled["summary"]["scanned"] == 26
    assert polled["matches"] == []


# --------------------------------------------------------------------------- #
# failure modes
# --------------------------------------------------------------------------- #
def test_scanning_an_empty_watchlist_is_rejected(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)
    watchlist_id = _watchlist(client, [], name="Empty")

    response = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_scanning_an_unknown_watchlist_is_a_404(client: TestClient, db: Session) -> None:
    _seed_scannable_universe(db)

    response = client.post("/api/v1/scans", json={"watchlistId": 999, "sync": False})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_scanning_without_benchmark_data_fails_loudly(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, ACME_KEY, "ACME", matching_stock(trading_dates(FULL_HISTORY)))
    watchlist_id = _watchlist(client, ["ACME"])

    body = client.post("/api/v1/scans", json={"watchlistId": watchlist_id, "sync": False}).json()

    assert body["status"] == "FAILED"
    assert body["errorSummary"]
    assert body["matches"] == []


def test_reading_an_unknown_scan_is_a_404_envelope(client: TestClient) -> None:
    response = client.get(f"/api/v1/scans/{uuid4()}")

    assert response.status_code == 404
    assert set(response.json()["error"]) == {"code", "message", "details"}
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_latest_scan_without_any_history_is_a_404(client: TestClient) -> None:
    response = client.get("/api/v1/scans/latest")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_a_malformed_scan_id_is_a_validation_error(client: TestClient) -> None:
    response = client.get("/api/v1/scans/not-a-uuid")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["details"]["fields"]


def _rally_candles(weeks: list[date]) -> list[Candle]:
    """A prior advance, a 27-week quiet base, then a volume-backed breakout.

    The base has to *oscillate*: a monotonic ramp pegs weekly RSI near 100 and
    trips the momentum gate, which is not the thing this test is about.
    """
    peak = 62
    candles: list[Candle] = []
    for position, session_date in enumerate(weeks):
        if position < peak:
            close, span, volume = 200.0 + 4.35 * position, 20.0, 1_200_000.0
        elif position == peak:
            close, span, volume = 470.0, 50.0, 1_600_000.0
        else:
            offset = position - peak
            close = 441.0 + 1.6 * offset + 9.0 * math.sin(offset * 1.1)
            span = 22.0 - 0.55 * offset
            volume = 1_100_000.0 - 22_000.0 * offset
        candles.append(
            Candle(session_date, close - 1.0, close + span / 2, close - span / 2, close, volume)
        )
    breakout = candles[-1]
    candles[-1] = Candle(breakout.session_date, 490.0, 506.0, 488.0, 503.0, 2_400_000.0)
    return candles


def test_weekly_rally_setup_reports_a_scored_breakout_from_weekly_rows(
    client: TestClient, db: Session
) -> None:
    end = date.today() - timedelta(days=date.today().weekday() + 14)
    weeks = [end - timedelta(weeks=89 - position) for position in range(90)]
    candles = _rally_candles(weeks)
    # A benchmark that barely moves, so the stock is genuinely outperforming.
    benchmark = [
        Candle(session_date, 100.0, 101.0, 99.0, 100.0 + position * 0.15, 0.0)
        for position, session_date in enumerate(weeks)
    ]

    seed_instruments(db, [instrument_record("RALLY"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    CandleRepo(db, "week").upsert_many(to_normalized("NSE_EQ|RALLY", "RALLY", candles))
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark))
    db.commit()
    watchlist_id = _watchlist(client, ["RALLY"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "weekly_rally_setup",
            "sync": False,
        },
    ).json()

    assert body["timeframe"] == "week"
    assert body["summary"]["matched"] == 1
    setup = body["matches"][0]["setups"][0]
    assert setup["verdict"] == "RALLY_BREAKOUT_CONFIRMED"
    assert setup["band"] == "STRONG_RALLY_CANDIDATE"
    assert setup["score"] == 84
    assert sum(setup["scoreBreakdown"].values()) == setup["score"]
    assert setup["baseWeeks"] == 27
    assert setup["volumeRatio"] > 1.8
    assert setup["extensionAtr"] <= 1.5
    assert setup["higherLows"] is True
    # The plan is carried in full, including the trailing rule.
    assert setup["entrySemantics"] == "planned_at_latest_completed_close"
    assert setup["trailSemantics"] == "trail_remainder_below_weekly_ema10"
    assert setup["partialTarget"] > setup["entry"] > setup["stopLoss"]
    assert body["settings"]["rallyMinimumScore"] == 65
    assert body["settings"]["rallyStage"] == "any"


def test_weekly_rally_setup_honours_the_minimum_score(client: TestClient, db: Session) -> None:
    end = date.today() - timedelta(days=date.today().weekday() + 14)
    weeks = [end - timedelta(weeks=89 - position) for position in range(90)]
    benchmark = [
        Candle(session_date, 100.0, 101.0, 99.0, 100.0 + position * 0.15, 0.0)
        for position, session_date in enumerate(weeks)
    ]

    seed_instruments(db, [instrument_record("RALLY"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    CandleRepo(db, "week").upsert_many(
        to_normalized("NSE_EQ|RALLY", "RALLY", _rally_candles(weeks))
    )
    CandleRepo(db, "week").upsert_many(to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark))
    db.commit()
    watchlist_id = _watchlist(client, ["RALLY"])

    body = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist_id,
            "strategyId": "weekly_rally_setup",
            "rallyMinimumScore": 95,
            "sync": False,
        },
    ).json()

    # Scoring 85 against a floor of 95 is a non-match, not an error.
    assert body["summary"]["matched"] == 0
    assert body["settings"]["rallyMinimumScore"] == 95
