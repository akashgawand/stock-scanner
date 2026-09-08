"""The single-symbol swing analyser, end to end over a real database.

Nothing is mocked below the network boundary: the route resolves against the
real instrument master, loads real stored candles and runs the real analyser.
Only Upstox is faked, through the same ``get_provider_factory`` seam production
uses.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from app.core.errors import ProviderError
from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    ShareHolding,
)
from app.db.repositories import CandleRepo
from app.scans.types import Candle
from app.services.analysis_service import DAILY_HISTORY_LIMIT
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    FakeProvider,
    instrument_record,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    to_normalized,
)

ACME_KEY = "NSE_EQ|ACME"
BETA_KEY = "NSE_EQ|BETA"
ACME_ISIN = "INE000A01001"

ENDPOINT = "/api/v1/analysis/swing"

#: Enough for EMA 200, the 248-bar alpha window and the 252-bar percentiles.
HISTORY_BARS = 700


def _sessions(count: int, end: date = date(2025, 6, 30)) -> list[date]:
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor -= timedelta(days=1)
    return sorted(days)


def _series(
    days: list[date],
    *,
    start: float = 100.0,
    drift: float = 0.0018,
    wave: float = 0.01,
    volume: float = 1_000_000.0,
) -> list[Candle]:
    rows: list[Candle] = []
    for index, day in enumerate(days):
        close = start * (1 + drift * index) * (1 + wave * math.sin(2 * math.pi * index / 11))
        opening = close * 0.995
        rows.append(
            Candle(
                session_date=day,
                open=opening,
                high=max(opening, close) * 1.004,
                low=min(opening, close) * 0.996,
                close=close,
                volume=volume * (1 + 0.2 * math.sin(index / 7)),
            )
        )
    return rows


def _weekly_from(daily: list[Candle]) -> list[Candle]:
    weeks: list[Candle] = []
    for start in range(0, len(daily) - 4, 5):
        chunk = daily[start : start + 5]
        weeks.append(
            Candle(
                session_date=chunk[0].session_date,
                open=chunk[0].open,
                high=max(candle.high for candle in chunk),
                low=min(candle.low for candle in chunk),
                close=chunk[-1].close,
                volume=sum(candle.volume for candle in chunk),
            )
        )
    return weeks


def _seed_weekly(session: Session, instrument_key: str, symbol: str, weekly: list[Candle]) -> None:
    """Weekly candles live in their own table, so they need their own repo."""
    CandleRepo(session, "week").upsert_many(to_normalized(instrument_key, symbol, weekly))
    session.commit()


def _seed_universe(db: Session, *, acme_isin: str | None = None) -> list[date]:
    """ACME (a strong uptrend), BETA (a thin downtrend), and Nifty 50."""
    seed_instruments(
        db,
        [
            instrument_record("ACME", isin=acme_isin),
            instrument_record("BETA"),
            BENCHMARK_RECORD,
        ],
    )
    seed_benchmark_state(db)
    days = _sessions(HISTORY_BARS)

    acme = _series(days, drift=0.0018)
    beta = _series(days, start=300.0, drift=-0.0012, wave=0.02, volume=40_000)
    nifty = _series(days, drift=0.0004, wave=0.004)

    for key, symbol, daily in (
        (ACME_KEY, "ACME", acme),
        (BETA_KEY, "BETA", beta),
        (BENCHMARK_KEY, BENCHMARK_SYMBOL, nifty),
    ):
        seed_candles(db, key, symbol, daily)
        _seed_weekly(db, key, symbol, _weekly_from(daily))
    return days


def _fundamentals(provider: FakeProvider, isin: str) -> None:
    provider.income_statements[isin] = CompanyIncome(
        revenue=(FundamentalHistoryPoint("Q1FY26", 1200.0, 18.0),),
        net_profit=(FundamentalHistoryPoint("Q1FY26", 240.0, 25.0),),
    )
    provider.share_holdings[isin] = (
        ShareHolding(
            "fii", (FundamentalHistoryPoint("Jun", 22.0), FundamentalHistoryPoint("Mar", 21.0))
        ),
        ShareHolding(
            "other_dii",
            (FundamentalHistoryPoint("Jun", 11.0), FundamentalHistoryPoint("Mar", 11.0)),
        ),
        ShareHolding(
            "mutual_funds",
            (FundamentalHistoryPoint("Jun", 8.0), FundamentalHistoryPoint("Mar", 7.5)),
        ),
    )
    provider.key_ratios[isin] = (
        KeyRatio("ROE", 21.0, 15.0),
        KeyRatio("ROCE", 24.0, 18.0),
    )


# --------------------------------------------------------------------------- #
# happy path
# --------------------------------------------------------------------------- #
def test_a_typed_symbol_comes_back_fully_scored(client: TestClient, db: Session) -> None:
    _seed_universe(db)

    response = client.post(
        ENDPOINT, json={"symbols": ["ACME"], "sync": False, "includeFundamentals": False}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["requested"] == 1
    assert body["analyzed"] == 1
    assert body["synced"] is False
    assert body["benchmarkInstrumentKey"] == BENCHMARK_KEY
    assert body["unresolved"] == []

    report = body["reports"][0]
    assert report["symbol"] == "ACME"
    assert report["instrumentKey"] == ACME_KEY
    assert 0 <= report["score"] <= 100
    assert report["verdict"] in {
        "HIGH_CONVICTION",
        "CONSTRUCTIVE",
        "NEUTRAL",
        "WEAK",
        "AVOID",
    }
    assert report["headline"] and report["summary"]
    assert [pillar["key"] for pillar in report["pillars"]] == [
        "TREND",
        "MOMENTUM",
        "RELATIVE_STRENGTH",
        "VOLUME",
        "VOLATILITY",
        "FUNDAMENTALS",
    ]
    assert report["keyStats"]["close"] is not None
    assert report["keyStats"]["alpha248Pct"] is not None
    # This uptrend has resistance too close for the required 1.8R.
    assert report["tradePlan"]["riskReward"] < 1.8
    assert report["tradePlan"]["viable"] is False
    # The service caps how much history one report pulls into memory, so the
    # 700 stored bars arrive as the newest 600.
    assert report["dataQuality"]["dailyBars"] == DAILY_HISTORY_LIMIT
    assert report["dataQuality"]["weeklyBars"] > 100


def test_a_strong_symbol_outranks_a_weak_one_and_reports_come_back_sorted(
    client: TestClient, db: Session
) -> None:
    _seed_universe(db)

    response = client.post(
        ENDPOINT,
        json={"symbols": ["BETA", "ACME"], "sync": False, "includeFundamentals": False},
    )

    assert response.status_code == 200
    reports = response.json()["reports"]
    assert [report["symbol"] for report in reports] == ["ACME", "BETA"]
    assert reports[0]["score"] > reports[1]["score"]
    # The weak one is still fully reported rather than filtered out.
    assert reports[1]["pillars"]
    assert "below_ema200" in {flag["code"] for flag in reports[1]["flags"]}


def test_instrument_keys_are_accepted_so_scan_results_can_be_carried_across(
    client: TestClient, db: Session
) -> None:
    _seed_universe(db)

    response = client.post(
        ENDPOINT,
        json={"instrumentKeys": [ACME_KEY], "sync": False, "includeFundamentals": False},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["analyzed"] == 1
    assert body["reports"][0]["instrumentKey"] == ACME_KEY


# --------------------------------------------------------------------------- #
# fundamentals
# --------------------------------------------------------------------------- #
def test_fundamentals_are_fetched_by_isin_and_scored(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_universe(db, acme_isin=ACME_ISIN)
    _fundamentals(fake_provider, ACME_ISIN)

    response = client.post(
        ENDPOINT, json={"symbols": ["ACME"], "sync": False, "includeFundamentals": True}
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert report["dataQuality"]["fundamentalsAvailable"] is True
    assert report["availablePoints"] == 100.0

    fundamentals = next(pillar for pillar in report["pillars"] if pillar["key"] == "FUNDAMENTALS")
    by_key = {factor["key"]: factor for factor in fundamentals["factors"]}
    assert by_key["revenue_growth"]["value"] == 18.0
    assert by_key["net_profit_growth"]["value"] == 25.0
    assert by_key["roe"]["value"] == 6.0
    assert by_key["institutional_holding"]["available"] is True
    assert {("income", ACME_ISIN), ("holdings", ACME_ISIN), ("ratios", ACME_ISIN)} <= set(
        fake_provider.fundamental_calls
    )


def test_a_fundamentals_failure_costs_one_pillar_not_the_report(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_universe(db, acme_isin=ACME_ISIN)
    fake_provider.fundamental_failure = ProviderError("Upstox says no.")

    response = client.post(
        ENDPOINT, json={"symbols": ["ACME"], "sync": False, "includeFundamentals": True}
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert report["score"] > 0
    assert report["dataQuality"]["fundamentalsAvailable"] is False
    assert report["availablePoints"] == 85.0
    assert "fundamentals_unavailable" in {flag["code"] for flag in report["flags"]}


def test_an_instrument_without_an_isin_says_so(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_universe(db)  # ACME has no ISIN in the master

    response = client.post(
        ENDPOINT, json={"symbols": ["ACME"], "sync": False, "includeFundamentals": True}
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert "ISIN" in report["dataQuality"]["fundamentalsNote"]
    assert fake_provider.fundamental_calls == []


# --------------------------------------------------------------------------- #
# resolution and validation
# --------------------------------------------------------------------------- #
def test_an_unknown_symbol_is_reported_rather_than_guessed(client: TestClient, db: Session) -> None:
    _seed_universe(db)

    response = client.post(
        ENDPOINT,
        json={"symbols": ["ACME", "NOSUCHCO"], "sync": False, "includeFundamentals": False},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["requested"] == 2
    assert body["analyzed"] == 1
    assert [entry["input"] for entry in body["unresolved"]] == ["NOSUCHCO"]
    assert body["unresolved"][0]["status"] == "NOT_FOUND"


def test_an_unknown_instrument_key_is_reported_too(client: TestClient, db: Session) -> None:
    _seed_universe(db)

    response = client.post(
        ENDPOINT,
        json={"instrumentKeys": ["NSE_EQ|GHOST"], "sync": False, "includeFundamentals": False},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["analyzed"] == 0
    assert [entry["input"] for entry in body["unresolved"]] == ["NSE_EQ|GHOST"]


def test_an_empty_request_is_rejected(client: TestClient, db: Session) -> None:
    _seed_universe(db)

    response = client.post(ENDPOINT, json={"symbols": [], "sync": False})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_too_many_symbols_are_rejected_before_any_work_happens(
    client: TestClient, db: Session
) -> None:
    """Both caps bite: the per-list one in the schema, and the combined one in
    the route, which is the only place that can see symbols *plus* keys."""
    _seed_universe(db)

    per_list = client.post(
        ENDPOINT, json={"symbols": [f"SYM{index}" for index in range(26)], "sync": False}
    )
    assert per_list.status_code == 422

    combined = client.post(
        ENDPOINT,
        json={
            "symbols": [f"SYM{index}" for index in range(13)],
            "instrumentKeys": [f"NSE_EQ|SYM{index}" for index in range(13)],
            "sync": False,
        },
    )
    assert combined.status_code == 422
    body = combined.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"]["maximum"] == 25
    assert body["details"]["requested"] == 26


def test_a_symbol_with_no_stored_candles_still_returns_a_report(
    client: TestClient, db: Session
) -> None:
    seed_instruments(db, [instrument_record("EMPTY"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    days = _sessions(HISTORY_BARS)
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, _series(days, drift=0.0004))

    response = client.post(
        ENDPOINT, json={"symbols": ["EMPTY"], "sync": False, "includeFundamentals": False}
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert report["score"] == 0
    assert report["availablePoints"] == 0.0
    assert report["tradePlan"]["viable"] is False
    assert "no_stop" in {flag["code"] for flag in report["flags"]}


def test_analysis_ignores_provisional_daily_and_weekly_tails(
    client: TestClient, db: Session
) -> None:
    from dataclasses import replace
    from datetime import UTC, datetime

    days = _seed_universe(db)
    before = client.post(ENDPOINT, json={"symbols": ["ACME"], "sync": False}).json()
    seed_candles(db, ACME_KEY, "ACME", _series([date(2099, 1, 5)], start=999))
    weekly = to_normalized(ACME_KEY, "ACME", _series([days[-1]], start=999))
    weekly = [
        replace(c, fetched_at=datetime.combine(c.session_date, datetime.min.time(), tzinfo=UTC))
        for c in weekly
    ]
    CandleRepo(db, "week").upsert_many(weekly)
    db.commit()
    after = client.post(ENDPOINT, json={"symbols": ["ACME"], "sync": False}).json()
    assert after["reports"] == before["reports"]


def test_analysis_rejects_a_benchmark_behind_finalized_market_data(
    client: TestClient, db: Session
) -> None:
    days = _seed_universe(db)
    seed_candles(db, ACME_KEY, "ACME", _series([days[-1] + timedelta(days=1)]))
    response = client.post(ENDPOINT, json={"symbols": ["ACME"], "sync": False})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "DATA_NOT_READY"


def test_analysis_waits_for_active_candle_sync(client: TestClient, db: Session) -> None:
    from app.db.repositories import SyncRunRepo

    _seed_universe(db)
    SyncRunRepo(db).create(
        watchlist_id=None, instrument_keys=[ACME_KEY], full=False, timeframe="day"
    )
    db.commit()
    response = client.post(ENDPOINT, json={"symbols": ["ACME"], "sync": False})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DATA_NOT_READY"
