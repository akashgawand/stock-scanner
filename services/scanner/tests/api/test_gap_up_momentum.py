import pytest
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


def _bars(days, slope: float, gap_pct: float) -> list[Candle]:
    bars = [
        Candle(day, close - 0.2, close + 1.5, close - 1.5, close, 2_000_000)
        for index, day in enumerate(days)
        for close in [100 + index * slope]
    ]
    previous_close = bars[-2].close - 2
    previous = Candle(
        days[-2],
        previous_close + 1,
        previous_close + 1.4,
        previous_close - 0.8,
        previous_close,
        2_000_000,
    )
    signal_open = previous_close * (1 + gap_pct / 100)
    signal_low = max(previous.high + 0.2, signal_open - 0.2)
    signal_high = signal_open + 3
    signal_close = signal_low + (signal_high - signal_low) * 0.95
    bars[-2] = previous
    bars[-1] = Candle(days[-1], signal_open, signal_high, signal_low, signal_close, 6_000_000)
    return bars


@pytest.mark.parametrize(
    ("preset_slug", "watchlist_name"),
    [(None, "Custom"), ("nifty200", "Nifty 200"), ("nifty500", "Nifty 500")],
)
def test_gap_up_momentum_accepts_any_watchlist_and_persists_rank_order(
    client, db, preset_slug, watchlist_name
):
    symbols = ["GAP4", "GAP5"]
    seed_instruments(
        db,
        [
            *(
                instrument_record(symbol, isin=f"INE0000000{index:02}")
                for index, symbol in enumerate(symbols)
            ),
            BENCHMARK_RECORD,
        ],
    )
    seed_benchmark_state(db)
    days = trading_dates(220)
    benchmark = [
        Candle(day, close - 0.2, close + 0.8, close - 0.8, close, 2_000_000)
        for index, day in enumerate(days)
        for close in [200 + index * 0.04]
    ]
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark)
    seed_candles(db, "NSE_EQ|GAP4", "GAP4", _bars(days, 0.15, 4))
    seed_candles(db, "NSE_EQ|GAP5", "GAP5", _bars(days, 0.15, 5))
    repo = WatchlistRepo(db)
    nifty = repo.create(watchlist_name, preset_slug=preset_slug)
    repo.set_instruments(nifty.id, ["NSE_EQ|GAP4", "NSE_EQ|GAP5"])
    db.commit()

    response = client.post(
        "/api/v1/scans",
        json={"watchlistId": nifty.id, "strategyId": "gap_up_momentum", "sync": False},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [match["symbol"] for match in body["matches"]] == ["GAP5", "GAP4"]
    assert [match["setups"][0]["rank"] for match in body["matches"]] == [1, 2]
    assert body["matches"][0]["setups"][0]["openingGapPct"] == pytest.approx(5)
    assert set(body["matches"][0]["setups"][0]) == {
        "date",
        "rank",
        "open",
        "priorClose",
        "openingGapPct",
    }
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]
