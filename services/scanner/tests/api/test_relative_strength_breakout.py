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


def test_strategy_persists_ranked_plan_and_accepts_history_lookback(client, db):
    symbols = [f"LEADER{i}" for i in range(5)]
    seed_instruments(
        db,
        [
            *(instrument_record(s, isin=f"INE00000000{i}") for i, s in enumerate(symbols)),
            instrument_record("FUND", isin="INF000000001"),
            BENCHMARK_RECORD,
        ],
    )
    seed_benchmark_state(db)
    days = trading_dates(240)
    for j, symbol in enumerate([*symbols, "FUND", BENCHMARK_SYMBOL]):
        closes = [100 + i * (0.1 + j * 0.03) for i in range(len(days))]
        bars = [
            Candle(day, c, c + 0.3, c - 0.3, c, 3_000_000)
            for day, c in zip(days, closes, strict=True)
        ]
        p = bars[-2].high + 1
        bars[-1] = Candle(days[-1], p - 0.2, p + 0.2, p - 0.8, p, 4_500_000)
        key = BENCHMARK_KEY if symbol == BENCHMARK_SYMBOL else f"NSE_EQ|{symbol}"
        seed_candles(db, key, symbol, bars)
    response = client.post(
        "/api/v1/scans",
        json={
            "instrumentKeys": [f"NSE_EQ|{s}" for s in [*symbols, "FUND"]],
            "strategyId": "relative_strength_breakout",
            "sync": False,
            "lookbackSessions": 30,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert len(body["sessionsChecked"]) == 30
    assert [m["symbol"] for m in body["matches"]] == ["LEADER4"]
    setup = body["matches"][0]["setups"][0]
    assert setup["rank"] == 1
    assert setup["eligibleCount"] == 5  # Fund must not enter the ranking denominator.
    assert setup["replay"]["entry"] is None
    assert setup["replay"]["status"] == "PENDING_OPEN"
    reread = client.get(f"/api/v1/scans/{body['id']}").json()
    assert reread["matches"] == body["matches"]


def test_strategy_requires_instrument_classification_not_csv(client):
    response = client.post(
        "/api/v1/scans/csv",
        data={"strategyId": "relative_strength_breakout", "benchmarkSymbol": "NIFTY 50"},
        files={"file": ("candles.csv", b"ignored", "text/csv")},
    )
    assert response.status_code == 422
    assert "stored instrument data" in response.json()["error"]["message"]
