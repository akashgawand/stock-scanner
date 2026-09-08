import math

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


def test_momentum_leaders_persist_ranked_evidence(client, db):
    symbols = [f"LEADER{index}" for index in range(10)]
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
    days = trading_dates(280)
    benchmark = [
        Candle(day, close, close + 1, close - 1, close, 2_000_000)
        for index, day in enumerate(days)
        for close in [200 + index * 0.08]
    ]
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark)
    for index, symbol in enumerate(symbols):
        slope = 0.10 + index * 0.015
        bars = [
            Candle(day, close - 0.2, close + 1, close - 1, close, 2_000_000)
            for position, day in enumerate(days)
            for close in [100 + position * slope + 1.5 * math.sin(position / 2)]
        ]
        seed_candles(db, f"NSE_EQ|{symbol}", symbol, bars)

    response = client.post(
        "/api/v1/scans",
        json={
            "instrumentKeys": [f"NSE_EQ|{symbol}" for symbol in symbols],
            "strategyId": "momentum_leaders",
            "sync": False,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [match["symbol"] for match in body["matches"]] == ["LEADER8", "LEADER9"]
    setup = body["matches"][1]["setups"][0]
    assert setup["rank"] == 1
    assert setup["higherHighs"] is True
    assert setup["higherLows"] is True
    assert setup["minimumHoldingSessions"] == 20
    assert setup["maximumHoldingSessions"] == 40
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]
