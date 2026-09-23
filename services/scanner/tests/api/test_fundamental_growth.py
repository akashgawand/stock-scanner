from datetime import timedelta

from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint, KeyRatio
from app.db.repositories import FundamentalSnapshotRepo, WatchlistRepo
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


def test_fundamental_growth_scan_persists_ranked_ratios(client, db, fake_provider: FakeProvider):
    seed_instruments(db, [instrument_record("ACME", isin="INE000000001"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    day = trading_dates(1)[0]
    bar = Candle(day, 100, 101, 99, 100, 1_000_000)
    seed_candles(db, "NSE_EQ|ACME", "ACME", [bar])
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, [bar])
    fake_provider.income_statements["INE000000001"] = CompanyIncome(
        revenue=(
            FundamentalHistoryPoint("Jun 2026", 100, 24),
            FundamentalHistoryPoint("Mar 2026", 80, 18),
        ),
        net_profit=(
            FundamentalHistoryPoint("Jun 2026", 30, 31),
            FundamentalHistoryPoint("Mar 2026", 20, 20),
        ),
    )
    fake_provider.key_ratios["INE000000001"] = (
        KeyRatio("P/E", 22, 28),
        KeyRatio("P/B", 3, 4),
        KeyRatio("ROA", 12, 9),
        KeyRatio("ROE", 21, 16),
        KeyRatio("ROCE", 24, 18),
        KeyRatio("EV/EBITDA", 14, 17),
    )
    repo = WatchlistRepo(db)
    watchlist = repo.create("Fundamental universe")
    repo.set_instruments(watchlist.id, ["NSE_EQ|ACME"])
    db.commit()

    response = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist.id, "strategyId": "fundamental_growth", "sync": False},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    setup = body["matches"][0]["setups"][0]
    assert setup["score"] == 100
    assert setup["peRatio"] == 22
    assert setup["scoreBreakdown"] == {"growth": 40, "quality": 35, "valuation": 25}
    assert {kind for kind, _isin in fake_provider.fundamental_calls} == {"income", "ratios"}
    assert client.get(f"/api/v1/scans/{body['id']}").json()["matches"] == body["matches"]

    snapshots = FundamentalSnapshotRepo(db).fresh_many(["INE000000001"], max_age=timedelta(days=7))
    assert set(snapshots) == {"INE000000001"}

    fake_provider.fundamental_calls.clear()
    cached = client.post(
        "/api/v1/scans",
        json={"watchlistId": watchlist.id, "strategyId": "fundamental_growth", "sync": False},
    )

    assert cached.status_code == 200, cached.text
    assert cached.json()["matches"][0]["setups"][0] == setup
    assert fake_provider.fundamental_calls == []
