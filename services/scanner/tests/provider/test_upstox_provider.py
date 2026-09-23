"""Upstox provider: V3 candle normalisation, path encoding, chunking, master parsing."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, date, datetime

import httpx
import pytest
import respx
from app.core.config import IST
from app.core.errors import ErrorCode, NotConnectedError, ProviderError, ValidationError
from app.data_providers.base import DailyCandleRequest
from app.data_providers.instruments import is_supported_instrument, resolve_benchmark
from app.data_providers.upstox import (
    UpstoxProvider,
    normalize_candle_rows,
    normalize_ohlc_quote,
    parse_income_statement,
    parse_instrument_master,
    parse_key_ratios,
    parse_share_holdings,
)

INSTRUMENT_KEY = "NSE_EQ|INE848E01016"
SYMBOL = "NHPC"
FETCHED_AT = datetime(2026, 8, 14, 10, 0, tzinfo=UTC)
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"


def candle(day: str, *, close: float = 100.0, oi: float | None = 0.0) -> list:
    row = [f"{day}T00:00:00+05:30", 99.0, 101.0, 98.0, close, 1_000.0]
    if oi is not None:
        row.append(oi)
    return row


def candle_payload(*rows: list) -> dict:
    return {"status": "success", "data": {"candles": list(rows)}}


def ohlc(day: str, *, close: float = 100.0) -> dict:
    timestamp = datetime.fromisoformat(f"{day}T00:00:00+05:30")
    return {
        "open": 99.0,
        "high": 101.0,
        "low": 98.0,
        "close": close,
        "volume": 1_000.0,
        "ts": int(timestamp.timestamp() * 1000),
    }


def provider(settings, token: str | None = "secret-access-token") -> UpstoxProvider:
    return UpstoxProvider(access_token=token, settings=settings)


def test_fundamental_payloads_are_normalized() -> None:
    income = parse_income_statement(
        {
            "status": "success",
            "data": {
                "income_statement": [
                    {
                        "category": "revenue",
                        "history": [{"period": "Jun 2026", "value": 120, "change": "+12.5%"}],
                    },
                    {
                        "category": "net_profit",
                        "history": [{"period": "Jun 2026", "value": 20, "change": "8%"}],
                    },
                ]
            },
        },
        isin="INE001",
    )
    holdings = parse_share_holdings(
        {
            "status": "success",
            "data": [
                {
                    "category": "fii",
                    "history": [{"period": "Jun 2026", "value": 18.5}],
                }
            ],
        },
        isin="INE001",
    )
    ratios = parse_key_ratios(
        {
            "status": "success",
            "data": [{"name": "ROE", "company_value": "18.4%", "sector_value": "16%"}],
        },
        isin="INE001",
    )

    assert income.revenue[0].change_pct == 12.5
    assert income.net_profit[0].value == 20
    assert holdings[0].history[0].value == 18.5
    assert ratios[0].company_value == 18.4


@pytest.mark.asyncio
async def test_fundamental_methods_use_authenticated_isin_routes(settings) -> None:
    upstox = provider(settings)
    waits = []

    class RecordingPacer:
        async def wait(self, cancelled) -> None:
            waits.append(cancelled)

    upstox._pacer = RecordingPacer()
    income_url = "https://api.upstox.com/v2/fundamentals/INE001/income-statement"
    holdings_url = "https://api.upstox.com/v2/fundamentals/INE001/share-holdings"
    ratios_url = "https://api.upstox.com/v2/fundamentals/INE001/key-ratios"
    with respx.mock:
        income_route = respx.get(income_url).mock(
            return_value=httpx.Response(
                200,
                json={"status": "success", "data": {"income_statement": []}},
            )
        )
        holdings_route = respx.get(holdings_url).mock(
            return_value=httpx.Response(200, json={"status": "success", "data": []})
        )
        ratios_route = respx.get(ratios_url).mock(
            return_value=httpx.Response(200, json={"status": "success", "data": []})
        )
        await upstox.fetch_income_statement("INE001")
        await upstox.fetch_share_holdings("INE001")
        await upstox.fetch_key_ratios("INE001")
    await upstox.aclose()

    assert dict(income_route.calls[0].request.url.params) == {
        "type": "consolidated",
        "time_period": "quarterly",
    }
    assert len(waits) == 3
    assert all(
        route.calls[0].request.headers["Authorization"] == "Bearer secret-access-token"
        for route in (income_route, holdings_route, ratios_route)
    )


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------


def test_newest_first_input_becomes_ascending_output():
    rows = [candle("2024-03-08"), candle("2024-03-07"), candle("2024-03-06")]
    candles = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert [c.session_date for c in candles] == [
        date(2024, 3, 6),
        date(2024, 3, 7),
        date(2024, 3, 8),
    ]
    assert all(c.provider == "UPSTOX" for c in candles)
    assert all(c.fetched_at == FETCHED_AT for c in candles)
    assert all(c.instrument_key == INSTRUMENT_KEY and c.symbol == SYMBOL for c in candles)


def test_session_date_uses_ist_across_the_utc_day_boundary():
    # Midnight IST on 1 Jan is 18:30 UTC on 31 Dec - the session is still 1 Jan.
    [c] = normalize_candle_rows(
        [candle("2024-01-01")],
        instrument_key=INSTRUMENT_KEY,
        symbol=SYMBOL,
        fetched_at=FETCHED_AT,
    )
    assert c.timestamp.astimezone(UTC) == datetime(2023, 12, 31, 18, 30, tzinfo=UTC)
    assert c.session_date == date(2024, 1, 1)
    assert c.timestamp.tzinfo is not None


def test_utc_timestamps_are_converted_to_the_ist_session():
    rows = [["2024-01-01T18:30:00Z", 99.0, 101.0, 98.0, 100.0, 1000.0]]
    [c] = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert c.session_date == date(2024, 1, 2)


def test_naive_timestamps_are_treated_as_ist():
    rows = [["2024-01-01 00:00:00", 99.0, 101.0, 98.0, 100.0, 1000.0]]
    [c] = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert c.session_date == date(2024, 1, 1)
    assert c.timestamp.utcoffset() == IST.utcoffset(c.timestamp.replace(tzinfo=None))


def test_open_interest_present_and_absent():
    rows = [candle("2024-03-06", oi=1234.0), candle("2024-03-07", oi=None)]
    first, second = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert first.open_interest == 1234.0
    assert second.open_interest is None


def test_duplicate_session_dates_collapse_last_write_wins():
    rows = [candle("2024-03-06", close=100.0), candle("2024-03-06", close=111.0)]
    rows[1][2] = 112.0  # The corrected close must remain inside its OHLC range.
    candles = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert len(candles) == 1
    assert candles[0].close == 111.0


def test_empty_rows_normalise_to_nothing():
    assert (
        normalize_candle_rows(
            [], instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
        )
        == []
    )


@pytest.mark.parametrize(
    "row",
    [
        ["2024-03-06T00:00:00+05:30", 1.0, 2.0, 0.5],  # too short
        "not-a-row",
        ["2024-03-06T00:00:00+05:30", "abc", 2.0, 0.5, 1.0, 10.0],  # non-numeric price
        ["not-a-timestamp", 1.0, 2.0, 0.5, 1.0, 10.0],
        [None, 1.0, 2.0, 0.5, 1.0, 10.0],
    ],
)
def test_malformed_rows_raise_bad_response(row):
    with pytest.raises(ProviderError) as excinfo:
        normalize_candle_rows(
            [row], instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
        )
    assert excinfo.value.code == ErrorCode.PROVIDER_BAD_RESPONSE
    assert excinfo.value.retryable is False


@pytest.mark.parametrize(
    "row",
    [
        ["2024-03-06T00:00:00+05:30", 0.0, 101.0, 98.0, 100.0, 10.0],  # zero open
        ["2024-03-06T00:00:00+05:30", 99.0, 101.0, -1.0, 100.0, 10.0],  # negative low
        ["2024-03-06T00:00:00+05:30", 99.0, float("nan"), 98.0, 100.0, 10.0],  # non-finite
        ["2024-03-06T00:00:00+05:30", 99.0, float("inf"), 98.0, 100.0, 10.0],
        ["2024-03-06T00:00:00+05:30", 99.0, 90.0, 98.0, 100.0, 10.0],  # high below low
        ["2024-03-06T00:00:00+05:30", 99.0, 101.0, 98.0, 100.0, -5.0],  # negative volume
    ],
)
def test_invalid_prices_raise_invalid_candle_data(row):
    with pytest.raises(ProviderError) as excinfo:
        normalize_candle_rows(
            [row], instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
        )
    assert excinfo.value.code == ErrorCode.INVALID_CANDLE_DATA
    assert excinfo.value.retryable is False


def test_missing_volume_defaults_to_zero():
    rows = [["2024-03-06T00:00:00+05:30", 99.0, 101.0, 98.0, 100.0, None]]
    [c] = normalize_candle_rows(
        rows, instrument_key=INSTRUMENT_KEY, symbol=SYMBOL, fetched_at=FETCHED_AT
    )
    assert c.volume == 0.0


def test_daily_ohlc_quote_normalizes_previous_and_live_sessions():
    candles = normalize_ohlc_quote(
        {"prev_ohlc": ohlc("2026-09-16"), "live_ohlc": ohlc("2026-09-17", close=101)},
        instrument_key=INSTRUMENT_KEY,
        symbol=SYMBOL,
        fetched_at=FETCHED_AT,
    )

    assert [row.session_date for row in candles] == [date(2026, 9, 16), date(2026, 9, 17)]
    assert candles[-1].close == 101
    assert candles[-1].timestamp.tzinfo is not None


# --------------------------------------------------------------------------
# Request shape
# --------------------------------------------------------------------------


async def test_bulk_daily_quotes_use_canonical_instrument_tokens(settings):
    second_key = "NSE_EQ|INE002A01018"
    upstox = provider(settings)
    requests = [
        DailyCandleRequest(INSTRUMENT_KEY, SYMBOL, date(2026, 9, 16), date(2026, 9, 17)),
        DailyCandleRequest(second_key, "RELIANCE", date(2026, 9, 17), date(2026, 9, 17)),
    ]
    payload = {
        "status": "success",
        "data": {
            "NSE_EQ:NHPC": {
                "instrument_token": INSTRUMENT_KEY,
                "prev_ohlc": ohlc("2026-09-16"),
                "live_ohlc": ohlc("2026-09-17"),
            },
            "NSE_EQ:RELIANCE": {
                "instrument_token": second_key,
                "prev_ohlc": ohlc("2026-09-16"),
                "live_ohlc": ohlc("2026-09-17", close=100.5),
            },
        },
    }

    with respx.mock:
        route = respx.get("https://api.upstox.com/v3/market-quote/ohlc").mock(
            return_value=httpx.Response(200, json=payload)
        )
        results = await upstox.fetch_daily_candles_many(requests, max_concurrency=6)
    await upstox.aclose()

    assert route.call_count == 1
    assert dict(route.calls[0].request.url.params) == {
        "instrument_key": f"{INSTRUMENT_KEY},{second_key}",
        "interval": "1d",
    }
    assert [result.instrument_key for result in results] == [INSTRUMENT_KEY, second_key]
    assert [row.session_date for row in results[0].candles] == [
        date(2026, 9, 16),
        date(2026, 9, 17),
    ]
    assert [row.session_date for row in results[1].candles] == [date(2026, 9, 17)]


async def test_one_bad_bulk_quote_does_not_discard_other_instruments(settings):
    second_key = "NSE_EQ|INE002A01018"
    upstox = provider(settings)
    requests = [
        DailyCandleRequest(INSTRUMENT_KEY, SYMBOL, date(2026, 9, 17), date(2026, 9, 17)),
        DailyCandleRequest(second_key, "RELIANCE", date(2026, 9, 17), date(2026, 9, 17)),
    ]
    bad = ohlc("2026-09-17")
    bad["high"] = 1
    payload = {
        "status": "success",
        "data": {
            "NSE_EQ:NHPC": {
                "instrument_token": INSTRUMENT_KEY,
                "live_ohlc": bad,
            },
            "NSE_EQ:RELIANCE": {
                "instrument_token": second_key,
                "live_ohlc": ohlc("2026-09-17"),
            },
        },
    }

    with respx.mock:
        respx.get("https://api.upstox.com/v3/market-quote/ohlc").mock(
            return_value=httpx.Response(200, json=payload)
        )
        results = await upstox.fetch_daily_candles_many(requests, max_concurrency=6)
    await upstox.aclose()

    assert isinstance(results[0].error, ProviderError)
    assert results[0].error.code == ErrorCode.INVALID_CANDLE_DATA
    assert results[1].error is None
    assert len(results[1].candles) == 1


async def test_instrument_key_is_percent_encoded_in_the_path(settings):
    upstox = provider(settings)
    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=candle_payload(candle("2024-03-06")))
        )
        await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8))
    await upstox.aclose()

    url = str(route.calls[0].request.url)
    assert "NSE_EQ%7CINE848E01016" in url
    assert "|" not in url
    assert url.endswith("/days/1/2024-03-08/2024-03-01")


async def test_weekly_candles_use_the_upstox_weeks_route(settings):
    upstox = provider(settings)
    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=candle_payload(candle("2024-03-04")))
        )
        rows = await upstox.fetch_weekly_candles(
            INSTRUMENT_KEY, SYMBOL, date(2024, 1, 1), date(2024, 3, 8)
        )
    await upstox.aclose()

    assert route.call_count == 1
    assert str(route.calls[0].request.url).endswith("/weeks/1/2024-03-08/2024-01-01")
    assert rows[0].session_date == date(2024, 3, 4)


async def test_index_key_with_a_space_is_encoded(settings):
    upstox = provider(settings)
    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=candle_payload())
        )
        await upstox.fetch_daily_candles(
            "NSE_INDEX|Nifty 50", "NIFTY 50", date(2024, 3, 1), date(2024, 3, 8)
        )
    await upstox.aclose()

    url = str(route.calls[0].request.url)
    assert "NSE_INDEX%7CNifty%2050" in url


async def test_bearer_token_is_sent_as_a_header_only(settings):
    upstox = provider(settings, token="super-secret-token")
    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=candle_payload(candle("2024-03-06")))
        )
        await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8))
    await upstox.aclose()

    request = route.calls[0].request
    assert request.headers["authorization"] == "Bearer super-secret-token"
    assert "super-secret-token" not in str(request.url)
    assert "super-secret-token" not in repr(upstox)


async def test_fetch_without_a_token_raises_not_connected(settings):
    upstox = provider(settings, token=None)
    with pytest.raises(NotConnectedError):
        await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8))
    await upstox.aclose()


async def test_inverted_date_range_is_rejected(settings):
    upstox = provider(settings)
    with pytest.raises(ValidationError):
        await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, date(2024, 3, 8), date(2024, 3, 1))
    await upstox.aclose()


# --------------------------------------------------------------------------
# Chunking
# --------------------------------------------------------------------------


async def test_six_year_backfill_uses_one_v3_request(settings):
    upstox = provider(settings)
    from_date, to_date = date(2019, 1, 1), date(2024, 12, 31)

    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            # The single V3 request answers newest first.
            return_value=httpx.Response(
                200,
                json=candle_payload(candle("2024-03-08"), candle("2024-03-07")),
            )
        )
        candles = await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, from_date, to_date)
    await upstox.aclose()

    assert route.call_count == 1
    assert [c.session_date for c in candles] == [date(2024, 3, 7), date(2024, 3, 8)]
    assert str(route.calls[0].request.url).endswith("/2024-12-31/2019-01-01")


async def test_a_short_range_issues_one_request(settings):
    upstox = provider(settings)
    with respx.mock:
        route = respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=candle_payload(candle("2024-03-06")))
        )
        await upstox.fetch_daily_candles(INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8))
    await upstox.aclose()
    assert route.call_count == 1


async def test_candles_outside_the_requested_window_are_dropped(settings):
    upstox = provider(settings)
    with respx.mock:
        respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(
                200, json=candle_payload(candle("2024-03-06"), candle("2020-01-02"))
            )
        )
        candles = await upstox.fetch_daily_candles(
            INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8)
        )
    await upstox.aclose()
    assert [c.session_date for c in candles] == [date(2024, 3, 6)]


# --------------------------------------------------------------------------
# Response envelope
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "error", "data": {"candles": []}},
        {"status": "success", "data": {"candles": "nope"}},
        {"status": "success", "data": []},
        ["not", "an", "object"],
    ],
)
async def test_unexpected_envelopes_raise_bad_response(settings, payload):
    upstox = provider(settings)
    with respx.mock:
        respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=payload)
        )
        with pytest.raises(ProviderError) as excinfo:
            await upstox.fetch_daily_candles(
                INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8)
            )
    await upstox.aclose()
    assert excinfo.value.code == ErrorCode.PROVIDER_BAD_RESPONSE


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "success", "data": None},
        {"status": "success", "data": {"candles": None}},
        {"status": "success", "data": {"candles": []}},
    ],
)
async def test_empty_payloads_return_no_candles(settings, payload):
    upstox = provider(settings)
    with respx.mock:
        respx.get(url__startswith="https://api.upstox.com/v3/historical-candle/").mock(
            return_value=httpx.Response(200, json=payload)
        )
        assert (
            await upstox.fetch_daily_candles(
                INSTRUMENT_KEY, SYMBOL, date(2024, 3, 1), date(2024, 3, 8)
            )
            == []
        )
    await upstox.aclose()


# --------------------------------------------------------------------------
# Instrument master
# --------------------------------------------------------------------------

EQUITY_ROW = {
    "segment": "NSE_EQ",
    "name": "RELIANCE INDUSTRIES LTD",
    "exchange": "NSE",
    "isin": "INE002A01018",
    "instrument_type": "EQ",
    "instrument_key": "NSE_EQ|INE002A01018",
    "lot_size": 1,
    "freeze_quantity": 100000.0,
    "exchange_token": "2885",
    "tick_size": 5.0,
    "trading_symbol": "RELIANCE",
    "short_name": "Reliance",
    "security_type": "NORMAL",
}

INDEX_ROW = {
    "segment": "NSE_INDEX",
    "name": "Nifty 50",
    "exchange": "NSE",
    "instrument_type": "INDEX",
    "instrument_key": "NSE_INDEX|Nifty 50",
    "exchange_token": "26000",
    "trading_symbol": "Nifty 50",
}

FUTURES_ROW = {
    "segment": "NSE_FO",
    "name": "RELIANCE",
    "exchange": "NSE",
    "instrument_type": "FUT",
    "instrument_key": "NSE_FO|53821",
    "trading_symbol": "RELIANCE 24APR FUT",
    "expiry": 1714415400000,
}

BSE_ROW = {
    "segment": "BSE_EQ",
    "name": "RELIANCE INDUSTRIES LTD",
    "exchange": "BSE",
    "instrument_type": "EQ",
    "instrument_key": "BSE_EQ|INE002A01018",
    "trading_symbol": "RELIANCE",
}

#: An index row missing every optional key - must not crash the parser.
SPARSE_INDEX_ROW = {
    "instrument_key": "NSE_INDEX|Nifty Bank",
    "segment": "NSE_INDEX",
    "name": "Nifty Bank",
}

#: A camelCase variant, as seen in some Upstox dumps.
CAMEL_ROW = {
    "instrumentKey": "NSE_EQ|INE467B01029",
    "segment": "NSE_EQ",
    "exchange": "NSE",
    "tradingSymbol": "TCS",
    "name": "TATA CONSULTANCY SERVICES LTD",
    "instrumentType": "EQ",
}

MASTER = [EQUITY_ROW, INDEX_ROW, FUTURES_ROW, BSE_ROW, SPARSE_INDEX_ROW, CAMEL_ROW]


def gzipped_master(rows: list) -> bytes:
    return gzip.compress(json.dumps(rows).encode("utf-8"))


async def test_fetch_instruments_decodes_gzipped_json(settings):
    upstox = provider(settings)
    with respx.mock:
        route = respx.get(INSTRUMENTS_URL).mock(
            return_value=httpx.Response(200, content=gzipped_master(MASTER))
        )
        records = await upstox.fetch_instruments()
    await upstox.aclose()

    assert len(records) == len(MASTER)
    assert "authorization" not in route.calls[0].request.headers

    by_key = {r.instrument_key: r for r in records}
    equity = by_key["NSE_EQ|INE002A01018"]
    assert equity.symbol == "RELIANCE"
    assert equity.segment == "NSE_EQ"
    assert equity.isin == "INE002A01018"
    assert equity.provider == "UPSTOX"
    assert equity.raw_metadata["security_type"] == "NORMAL"

    index = by_key["NSE_INDEX|Nifty 50"]
    assert index.symbol == "NIFTY 50"
    assert index.instrument_type == "INDEX"
    assert index.isin is None


def test_master_tolerates_missing_optional_fields_and_junk_rows():
    records = parse_instrument_master(
        gzipped_master(
            [
                SPARSE_INDEX_ROW,
                {"no_instrument_key": True},
                "junk",
                None,
                {"instrument_key": "NSE_EQ|X", "segment": "NSE_EQ"},  # no symbol or name
            ]
        )
    )
    assert len(records) == 1
    sparse = records[0]
    assert sparse.symbol == "NIFTY BANK"
    assert sparse.exchange == "NSE"
    assert sparse.instrument_type == ""
    assert sparse.raw_metadata == {}


def test_master_accepts_uncompressed_json():
    records = parse_instrument_master(json.dumps([EQUITY_ROW]).encode("utf-8"))
    assert records[0].symbol == "RELIANCE"


def test_master_accepts_a_data_wrapped_object():
    records = parse_instrument_master(gzipped_master({"data": [EQUITY_ROW]}))
    assert len(records) == 1


@pytest.mark.parametrize("payload", [b"", b"not json at all", gzip.compress(b"{]")])
def test_unreadable_master_raises_bad_response(payload):
    with pytest.raises(ProviderError) as excinfo:
        parse_instrument_master(payload)
    assert excinfo.value.code == ErrorCode.PROVIDER_BAD_RESPONSE


def test_supported_filter_keeps_only_nse_cash_and_index():
    records = parse_instrument_master(gzipped_master(MASTER))
    supported = [r.instrument_key for r in records if is_supported_instrument(r)]
    assert supported == [
        "NSE_EQ|INE002A01018",
        "NSE_INDEX|Nifty 50",
        "NSE_INDEX|Nifty Bank",
        "NSE_EQ|INE467B01029",
    ]


def test_benchmark_resolves_from_the_master(settings):
    records = parse_instrument_master(gzipped_master(MASTER))
    resolved = resolve_benchmark(
        records, settings.benchmark_instrument_key, settings.benchmark_symbol
    )
    assert resolved is not None
    assert resolved.instrument_key == "NSE_INDEX|Nifty 50"


def test_benchmark_returns_none_when_absent(settings):
    records = parse_instrument_master(gzipped_master([EQUITY_ROW, FUTURES_ROW]))
    assert (
        resolve_benchmark(records, settings.benchmark_instrument_key, settings.benchmark_symbol)
        is None
    )
