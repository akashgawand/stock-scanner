from app.db.repositories import WatchlistRepo
from app.scans.types import Candle

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    instrument_record,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    trading_dates,
)


def test_backtest_replays_registered_strategy_and_returns_chart_series(client, db) -> None:
    days = trading_dates(5)
    key = "NSE_EQ|GAPPER"
    benchmark = [
        Candle(day, 200 + index, 202 + index, 199 + index, 201 + index, 1_000_000)
        for index, day in enumerate(days)
    ]
    stock = [
        Candle(days[0], 100, 102, 99, 101, 1_000_000),
        Candle(days[1], 101, 103, 100, 102, 1_000_000),
        Candle(days[2], 105, 108, 104, 107, 2_000_000),
        Candle(days[3], 108, 111, 107, 110, 2_000_000),
        Candle(days[4], 110, 112, 109, 111, 2_000_000),
    ]
    seed_instruments(
        db,
        [instrument_record("GAPPER", isin="INE000000001"), BENCHMARK_RECORD],
    )
    seed_benchmark_state(db)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark)
    seed_candles(db, key, "GAPPER", stock)
    watchlist = WatchlistRepo(db).create("Backtest universe")
    WatchlistRepo(db).set_instruments(watchlist.id, [key])
    db.commit()

    response = client.post(
        "/api/v1/backtests",
        json={
            "watchlistId": watchlist.id,
            "strategyId": "gap_up_momentum",
            "startDate": days[2].isoformat(),
            "endDate": days[2].isoformat(),
            "holdingBars": 1,
            "initialCapital": 100_000,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["strategyId"] == "gap_up_momentum"
    assert body["summary"]["signals"] == 1
    assert body["summary"]["totalReturnPct"] > 0
    assert body["trades"][0]["entryDate"] == days[3].isoformat()
    assert body["equityCurve"][0]["date"] == days[3].isoformat()


def test_fundamental_growth_refuses_a_lookahead_backtest(client) -> None:
    response = client.post(
        "/api/v1/backtests",
        json={
            "watchlistId": 1,
            "strategyId": "fundamental_growth",
            "startDate": "2026-01-01",
            "endDate": "2026-02-01",
            "holdingBars": 20,
            "initialCapital": 100_000,
        },
    )

    assert response.status_code == 422
    assert "publication-dated fundamental history" in response.json()["error"]["message"]
