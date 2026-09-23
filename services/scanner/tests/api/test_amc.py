import pytest
from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint
from app.db.repositories import WatchlistRepo
from app.scans.types import Candle

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    FakeProvider,
    instrument_record,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    trading_dates,
)


def _bars(days, slope: float, *, breakout: bool = True) -> list[Candle]:
    bars = []
    for index, day in enumerate(days):
        close = 100 + index * slope
        bars.append(Candle(day, close - 0.3, close + 1, close - 1, close, 1_000_000))
    anchor = bars[-11].close
    for offset in range(10):
        close = anchor + (offset % 4) * 1.0
        bars[-10 + offset] = Candle(
            days[-10 + offset], close - 0.2, close + 0.5, close - 0.5, close, 700_000
        )
    if breakout:
        trigger = max(bar.high for bar in bars[-10:-1])
        close = trigger + 0.05
        bars[-1] = Candle(days[-1], close - 0.4, close + 0.4, close - 0.6, close, 2_500_000)
    return bars


def _income() -> CompanyIncome:
    return CompanyIncome(
        revenue=(
            FundamentalHistoryPoint("Jun 2026", 100, 24),
            FundamentalHistoryPoint("Mar 2026", 80, 18),
        ),
        net_profit=(
            FundamentalHistoryPoint("Jun 2026", 30, 31),
            FundamentalHistoryPoint("Mar 2026", 20, 20),
        ),
    )


@pytest.mark.parametrize(
    ("preset_slug", "watchlist_name"),
    [(None, "Custom"), ("nifty500", "Nifty 500")],
)
def test_amc_accepts_any_watchlist_and_persists_final_score(
    client, db, fake_provider: FakeProvider, preset_slug, watchlist_name
):
    symbols = [f"AMC{i}" for i in range(5)]
    records = [
        *(instrument_record(symbol, isin=f"INE0000000{i:02}") for i, symbol in enumerate(symbols)),
        BENCHMARK_RECORD,
    ]
    seed_instruments(db, records)
    seed_benchmark_state(db)
    days = trading_dates(280)
    benchmark = _bars(days, 0.08, breakout=False)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark)
    for index, symbol in enumerate(symbols):
        seed_candles(db, f"NSE_EQ|{symbol}", symbol, _bars(days, 0.22 + index * 0.02))
        fake_provider.income_statements[f"INE0000000{index:02}"] = _income()

    repo = WatchlistRepo(db)
    watchlist = repo.create(watchlist_name, preset_slug=preset_slug)
    repo.set_instruments(watchlist.id, [f"NSE_EQ|{symbol}" for symbol in symbols])
    industry = repo.create(
        "Industry: Industrials (Nifty Total Market)", preset_slug="industry-industrials"
    )
    repo.set_instruments(industry.id, [f"NSE_EQ|{symbol}" for symbol in symbols])
    db.commit()

    response = client.post(
        "/api/v1/scans",
        json={
            "watchlistId": watchlist.id,
            "strategyId": "alpha_momentum_compounder",
            "sync": False,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["matches"]
    setup = body["matches"][0]["setups"][0]
    assert setup["score"] >= 80
    assert setup["verdict"] == "HIGH_QUALITY_CANDIDATE"
    assert setup["scoreBreakdown"]["earnings"] == 20
    assert setup["industry"] == "Industrials"
    assert {kind for kind, _isin in fake_provider.fundamental_calls} == {"income"}
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]
