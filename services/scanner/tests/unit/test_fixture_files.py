"""The committed CSV fixtures must still be what the builders produce.

If a builder is edited without regenerating the CSVs the fixtures stop proving
what ``docs/PARITY.md`` claims they prove, so this test fails loudly instead.
"""

from __future__ import annotations

import json
from datetime import date

from app.core.config import ScannerSettings
from app.scans.engine import scan_symbol
from app.scans.types import Candle

from tests.fixtures import builders


def assert_same_candles(actual: list[Candle], expected: list[Candle]) -> None:
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected, strict=True):
        assert got.session_date == want.session_date
        assert got.open == want.open
        assert got.high == want.high
        assert got.low == want.low
        assert got.close == want.close
        assert got.volume == want.volume


def test_purple_setup_stock_csv_matches_its_builder(fixture_stock: list[Candle]) -> None:
    assert_same_candles(fixture_stock, builders.purple_setup_stock())
    assert len(fixture_stock) == builders.DEFAULT_BARS


def test_nifty_benchmark_csv_matches_its_builder(fixture_nifty: list[Candle]) -> None:
    assert_same_candles(fixture_nifty, builders.purple_setup_benchmark())


def test_ema_reference_csv_matches_its_builder(ema_reference_closes: list[float]) -> None:
    expected = [candle.close for candle in builders.ema_reference_series()]
    assert ema_reference_closes == expected
    assert len(expected) == 60


def test_manifest_lists_every_csv() -> None:
    manifest = json.loads((builders.FIXTURE_DIR / "manifest.json").read_text("utf-8"))
    csv_names = {path.name for path in builders.FIXTURE_DIR.glob("*.csv")}

    assert set(manifest) == csv_names
    for entry in manifest.values():
        assert entry["builder"].startswith("tests.fixtures.builders.")
        assert entry["proves"]


def test_committed_fixture_pair_produces_the_documented_match(
    fixture_stock: list[Candle], fixture_nifty: list[Candle]
) -> None:
    """The headline claim of ``purple_setup_stock.csv``: its newest session is a
    bearish setup with all three fast lanes outside and positive alpha."""
    settings = ScannerSettings()
    sessions: list[date] = [candle.session_date for candle in fixture_stock[-3:]][::-1]

    result = scan_symbol("NSE_EQ|FIX", "FIX", fixture_stock, fixture_nifty, sessions, settings)

    assert result.matched is True
    assert len(result.setups) == 1
    setup = result.setups[0]
    assert setup.date == fixture_stock[-1].session_date
    assert setup.bearish is True
    assert setup.fast_count == 3
    assert setup.alpha > 0.0
    assert str(setup.lane_mix) == "LOWER"


def test_benchmark_covers_every_stock_session(
    fixture_stock: list[Candle], fixture_nifty: list[Candle]
) -> None:
    stock_dates = {candle.session_date for candle in fixture_stock}
    nifty_dates = {candle.session_date for candle in fixture_nifty}
    assert stock_dates == nifty_dates
