"""End-to-end acceptance: seven engineered symbols, one expected match.

Everything here goes through the public API (``POST /api/v1/scans/csv``) and the
real engine. The fixtures are closed-form functions of the bar index, so the
expected answer is fixed on every machine, and each rejected symbol is
*otherwise identical* to the accepted one - it fails on exactly one rule:

======================  ==================================================
Symbol                  Why it must NOT match
======================  ==================================================
``GOODSETUP``           (it must match: the reference setup)
``BULLISH``             the candle closes up, so it is not a purple setup
``ONELANE``             only one fast lane is outside its band, 2 required
``NEGALPHA``            248-bar alpha versus the index is negative
``SHORTHIST``           400 bars: no EMA 800 at all -> diagnostic only
``OLDSETUP``            a perfect setup, but four sessions old
``BELOWSLOW``           the close sits below the EMA 200 and the EMA 800
======================  ==================================================

``NEGALPHA`` deserves a note: its negative alpha is produced by lifting the
single bar 248 sessions *before* the setup (the comparison anchor) by 25%. A bar
that far back carries ~0.08% of an EMA 200 and ~0.13% of an EMA 800, so the slow
distances move by hundredths of a percent while the comparison return flips
sign. The symbol therefore fails on alpha and on nothing else, which is what
makes the assertion meaningful.

``OLDSETUP`` is checked twice: rejected with the default three-session window,
and matched when the same upload is scanned with ``lookbackSessions=4``. Without
the second half, "rejected" could just mean "the fixture never qualified".
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import BENCHMARK_SYMBOL, candles_csv
from tests.fixtures import builders

pytestmark = pytest.mark.e2e

#: Comfortably more than the 800 bars EMA 800 needs, plus the 248-bar window.
BARS = 1100

#: The index rises gently, so alpha is a real comparison rather than a
#: restatement of the stock's own return.
BENCHMARK_DRIFT = 0.0005

#: Index of the comparison anchor for a setup on the newest bar.
ANCHOR_OFFSET = -249

EXPECTED_MATCHES = ["GOODSETUP"]
EXPECTED_DIAGNOSTICS = {
    "BULLISH": "NO_MATCH",
    "ONELANE": "NO_MATCH",
    "NEGALPHA": "NO_MATCH",
    "SHORTHIST": "INSUFFICIENT_HISTORY_EMA800",
    "OLDSETUP": "NO_MATCH",
    "BELOWSLOW": "NO_MATCH",
}


@pytest.fixture(scope="module")
def sessions() -> list:
    return builders.trading_dates(BARS)


@pytest.fixture(scope="module")
def upload(sessions: list) -> bytes:
    """One CSV holding the benchmark and all seven engineered symbols."""
    return candles_csv(
        {
            "GOODSETUP": builders.stock_candles(
                dates=sessions, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
            ),
            "BULLISH": builders.stock_candles(
                dates=sessions, shocks={-1: builders.SHOCK_THREE_LANES}
            ),
            "ONELANE": builders.stock_candles(
                dates=sessions, shocks={-1: builders.SHOCK_ONE_LANE}, bearish_at=(-1,)
            ),
            "NEGALPHA": builders.stock_candles(
                dates=sessions,
                shocks={ANCHOR_OFFSET: 1.25, -1: builders.SHOCK_THREE_LANES},
                bearish_at=(-1,),
            ),
            "SHORTHIST": builders.stock_candles(
                dates=sessions[-400:],
                shocks={-1: builders.SHOCK_THREE_LANES},
                bearish_at=(-1,),
            ),
            "OLDSETUP": builders.stock_candles(
                dates=sessions, shocks={-4: builders.SHOCK_THREE_LANES}, bearish_at=(-4,)
            ),
            "BELOWSLOW": builders.stock_candles(
                dates=sessions,
                shocks={-1: builders.SHOCK_BELOW_BOTH_SLOW},
                bearish_at=(-1,),
            ),
            BENCHMARK_SYMBOL: builders.benchmark_candles(sessions, drift=BENCHMARK_DRIFT),
        }
    )


def _scan(client: TestClient, upload: bytes, **extra: str) -> dict:
    response = client.post(
        "/api/v1/scans/csv",
        files={"file": ("acceptance.csv", upload, "text/csv")},
        data={"benchmarkSymbol": BENCHMARK_SYMBOL, **extra},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_scan_returns_exactly_the_expected_match_set(
    client: TestClient, upload: bytes, sessions: list
) -> None:
    body = _scan(client, upload)

    assert [match["symbol"] for match in body["matches"]] == EXPECTED_MATCHES
    assert body["asOfSession"] == sessions[-1].isoformat()
    assert body["sessionsChecked"] == [day.isoformat() for day in reversed(sessions[-3:])]
    assert body["summary"] == {"requested": 7, "scanned": 6, "matched": 1, "invalid": 1}
    # One symbol could not be evaluated at all, so this is explicitly not a
    # clean success.
    assert body["status"] == "PARTIAL"
    assert body["errorSummary"]


def test_every_rejected_symbol_is_reported_with_a_reason(client: TestClient, upload: bytes) -> None:
    body = _scan(client, upload)

    diagnostics = {item["symbol"]: item["code"] for item in body["diagnostics"]}
    assert diagnostics == EXPECTED_DIAGNOSTICS
    assert all(item["message"] for item in body["diagnostics"])


def test_the_match_carries_the_values_it_was_decided_on(
    client: TestClient, upload: bytes, sessions: list
) -> None:
    body = _scan(client, upload)

    match = body["matches"][0]
    assert match["symbol"] == "GOODSETUP"
    assert match["latestDataDate"] == sessions[-1].isoformat()
    assert len(match["setups"]) == 1

    setup = match["setups"][0]
    assert setup["date"] == sessions[-1].isoformat()
    assert setup["close"] < setup["open"], "a setup candle is bearish"
    assert setup["fastCount"] >= 2
    assert len(setup["outsideLanes"]) == setup["fastCount"]
    assert setup["laneMix"] in {"UPPER", "LOWER", "MIXED"}
    assert setup["ema200Distance"] > 0, "the close must sit above the EMA 200"
    assert setup["ema800Distance"] > 0, "the close must sit above the EMA 800"
    assert setup["alpha"] > 0
    assert setup["alpha"] == pytest.approx(setup["stockReturn"] - setup["niftyReturn"], rel=1e-9)
    assert setup["comparisonAnchorDate"] == sessions[ANCHOR_OFFSET].isoformat()
    assert {lane["ema"] for lane in setup["lanes"]} == {10, 20, 50}
    for lane in setup["lanes"]:
        assert lane["upperBand"] > lane["basis"] > lane["lowerBand"]
        if lane["outside"]:
            assert lane["direction"] in {"UPPER", "LOWER"}


def test_a_setup_four_sessions_old_is_only_found_with_a_wider_window(
    client: TestClient, upload: bytes, sessions: list
) -> None:
    default_window = _scan(client, upload)
    wider_window = _scan(client, upload, lookbackSessions="4")

    assert "OLDSETUP" not in [match["symbol"] for match in default_window["matches"]]
    assert [match["symbol"] for match in wider_window["matches"]] == [
        "GOODSETUP",
        "OLDSETUP",
    ]
    old = next(m for m in wider_window["matches"] if m["symbol"] == "OLDSETUP")
    assert old["setups"][0]["date"] == sessions[-4].isoformat()


def test_the_result_survives_a_round_trip_through_the_database(
    client: TestClient, upload: bytes
) -> None:
    body = _scan(client, upload)

    stored = client.get(f"/api/v1/scans/{body['id']}").json()

    assert stored["matches"] == body["matches"]
    assert stored["diagnostics"] == body["diagnostics"]
    assert stored["summary"] == body["summary"]
    assert stored["status"] == body["status"]
